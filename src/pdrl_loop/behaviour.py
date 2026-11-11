"""Followed-change measure: did the agent ACT on the harness change, not only see it.

``candidate_in_context`` (skill_audit) proves the candidate's text was in front of the agent.
It does not prove the agent did what the text says: in the 2026-11-08 round-2 smoke the change
was in context in every A/B run, yet the agent never ran the sweep it asked for. So every fixer
candidate carries an ``expected_behaviour`` spec: the actions a transcript must show when the
agent acted on the change. Each scored run of the candidate (A/B arm B, final arm H-PD) gets
``followed_change`` true / false; H0 and the A/B control arm get null. The A arm is matched too,
as a negative control (``control_rate``: how often the behaviour shows WITHOUT the change), but
its records keep ``followed_change`` null.

Spec shape (validated like the fixer's reply shape; a bad spec is a rejected fixer attempt)::

    {"summary": "<one sentence: what the agent does when it acts on the change>",
     "all_of": [<pattern>, ...],      # every pattern must match somewhere in the transcript
     "any_of": [<pattern>, ...]}      # and (when given) at least one of these

    <pattern> = {"tool": "<regex on the tool name>", "input": "<regex on the tool input>"}
                (one or both keys; both must match the SAME tool call)
              | {"text": "<regex on the agent's own text>"}

Matching reads only what the agent did: its tool calls (name + JSON input: commands, files it
wrote) and its own text. Tool OUTPUT is never matched (it can carry grader text), and the spec
is never shown to the agent or the jury. The leak check runs on the summary and every regex
(no task id, module name, testbench string or graded value).
"""

from __future__ import annotations

import json
import re
from pathlib import Path

#: Limits of one spec (a spec is a marker, not a second harness).
MAX_PATTERNS = 6
MAX_REGEX_CHARS = 200
MAX_SUMMARY_CHARS = 240
#: Tool-call keys and the text key a pattern may use.
CALL_KEYS = ("tool", "input")
TEXT_KEY = "text"
#: Neutral probes a regex must NOT match: one that matches these matches about any run, so it
#: says nothing about the change ("everything follows"). A tool-name regex only has to miss
#: the empty name (a specific tool is a legitimate marker).
_BROAD_PROBES = ("", " ", "x", "ok", "{}", '{"command": "ls"}')
_BROAD_TOOL_PROBES = ("",)
#: A quantified group that is itself quantified, e.g. (a+)+ or (\w*x)*: refused.
_NESTED_QUANTIFIER = re.compile(r"\((?:[^()\\]|\\.)*[+*}](?:[^()\\]|\\.)*\)\s*[+*{]")
#: A quantified group holding an alternation, e.g. (a|aa)+ or (\w|\d)*x: refused
#: (exponential backtracking when the branches overlap).
_QUANTIFIED_ALTERNATION = re.compile(r"\((?:[^()\\]|\\.)*\|(?:[^()\\]|\\.)*\)\s*[+*{]")
#: An unbounded wildcard (.* / .+ / .{n,}); more than one in a regex (.*x.*y) backtracks
#: polynomially on a long single-line tool input: refused. Counted after dropping escapes
#: (\. is a literal dot, \\.* still a wildcard) and character classes ([.*] is literal).
_UNBOUNDED_WILDCARD = re.compile(r"\.(?:[*+]|\{\d*,\})")
_ESCAPE = re.compile(r"\\.")
_CHAR_CLASS = re.compile(r"\[\^?\]?[^\]]*\]")


def _n_unbounded_wildcards(rx: str) -> int:
    return len(_UNBOUNDED_WILDCARD.findall(_CHAR_CLASS.sub("", _ESCAPE.sub("", rx))))


#: Hard limit (seconds) of matching one run's transcript against its specs; past it the run's
#: followed_change is null ("match_timeout"), never a stalled loop.
MATCH_TIMEOUT_S = 20.0
#: Each tool input / text block is matched on at most this many characters.
MAX_MATCH_CHARS = 20000
#: A B-arm follow rate below this, with the change in context, gets the fixer a direct note.
IGNORED_BELOW = 0.5


class SpecError(ValueError):
    """A malformed expected_behaviour spec (a rejected fixer attempt, retried with the reason)."""


def _compile(where: str, rx: object, probes=_BROAD_PROBES) -> re.Pattern:
    if not isinstance(rx, str) or not rx.strip():
        raise SpecError(f"{where}: regex must be a non-empty string")
    if len(rx) > MAX_REGEX_CHARS:
        raise SpecError(f"{where}: regex longer than {MAX_REGEX_CHARS} chars")
    if _NESTED_QUANTIFIER.search(rx):
        # a fixer-written regex runs over whole transcripts: (a+)+ style nesting can
        # backtrack for hours, and Python's re has no timeout
        raise SpecError(
            f"{where}: nested quantifier in {rx!r} (catastrophic backtracking)"
        )
    if _QUANTIFIED_ALTERNATION.search(rx):
        raise SpecError(
            f"{where}: quantified group with an alternation in {rx!r} (catastrophic "
            "backtracking); use one pattern per alternative in any_of"
        )
    if _n_unbounded_wildcards(rx) > 1:
        raise SpecError(
            f"{where}: more than one unbounded wildcard in {rx!r} (slow backtracking on a "
            "long line); split it into separate all_of patterns"
        )
    try:
        pat = re.compile(rx, re.IGNORECASE | re.MULTILINE)
    except re.error as exc:
        raise SpecError(f"{where}: regex does not compile: {exc}") from None
    broad = [p for p in probes if pat.search(p)]
    if broad:
        raise SpecError(
            f"{where}: regex {rx!r} matches the neutral probe {broad[0]!r}: too broad to "
            "tell a run that acted on the change from one that did not"
        )
    return pat


def validate_spec(spec: object) -> dict:
    """The normalized spec, or SpecError. Shape in the module doc."""
    if not isinstance(spec, dict):
        raise SpecError("expected_behaviour must be a JSON object")
    extra = sorted(set(spec) - {"summary", "all_of", "any_of"})
    if extra:
        raise SpecError(f"expected_behaviour: unknown key(s) {extra}")
    summary = spec.get("summary")
    if not isinstance(summary, str) or not summary.strip():
        raise SpecError("expected_behaviour.summary must be a non-empty string")
    if len(summary) > MAX_SUMMARY_CHARS:
        raise SpecError(f"expected_behaviour.summary longer than {MAX_SUMMARY_CHARS}")
    out = {"summary": summary.strip(), "all_of": [], "any_of": []}
    for group in ("all_of", "any_of"):
        pats = spec.get(group, [])
        if not isinstance(pats, list):
            raise SpecError(f"expected_behaviour.{group} must be a list")
        for i, p in enumerate(pats):
            where = f"expected_behaviour.{group}[{i}]"
            if not isinstance(p, dict) or not p:
                raise SpecError(f"{where} must be a non-empty object")
            keys = set(p)
            if keys == {TEXT_KEY}:
                _compile(f"{where}.text", p[TEXT_KEY])
            elif keys and keys <= set(CALL_KEYS):
                for k in sorted(keys):
                    _compile(
                        f"{where}.{k}",
                        p[k],
                        _BROAD_TOOL_PROBES if k == "tool" else _BROAD_PROBES,
                    )
            else:
                raise SpecError(
                    f"{where}: keys must be 'tool' and/or 'input' (one tool call), or "
                    f"only 'text'; got {sorted(keys)}"
                )
            out[group].append({k: p[k] for k in sorted(keys)})
    n = len(out["all_of"]) + len(out["any_of"])
    if n == 0:
        raise SpecError("expected_behaviour needs at least one pattern")
    if n > MAX_PATTERNS:
        raise SpecError(f"expected_behaviour: {n} patterns > {MAX_PATTERNS}")
    return out


def spec_texts(spec: dict | None) -> list[str]:
    """Every string of a spec, for the leak check."""
    if not spec:
        return []
    out = [str(spec.get("summary") or "")]
    for group in ("all_of", "any_of"):
        for p in spec.get(group) or []:
            out += [str(v) for v in p.values()]
    return out


def spec_leak(leak: dict, spec: dict | None, terms) -> dict:
    """The leak check of a spec's regexes by what they MATCH, merged into ``leak`` (the
    literal check of leak.check): a regex can name a task without spelling it (``p(?:12)``,
    ``p\\d+``). Refused: a regex that matches a task id standing alone (" p12 "), or that
    matches a whole module name or graded spec value."""
    hits = []
    for group in ("all_of", "any_of"):
        for p in (spec or {}).get(group) or []:
            for rx in p.values():
                pat = re.compile(rx, re.IGNORECASE | re.MULTILINE)
                for t in sorted(terms.ids):
                    if pat.search(f" {t} "):
                        hits.append({"kind": "spec_regex_task_id", "term": t})
                for kind, ts in (
                    ("module_name", terms.modules),
                    ("spec_value", terms.specs),
                ):
                    for t in sorted(ts):
                        if pat.fullmatch(t):
                            hits.append({"kind": f"spec_regex_{kind}", "term": t})
    if not hits:
        return leak
    return {
        **leak,
        "clean": False,
        "hits": (list(leak.get("hits") or []) + hits)[:50],
        "n_hits": int(leak.get("n_hits") or 0) + len(hits),
    }


def actions_from_lines(lines: list[str]) -> dict:
    """The agent's own actions in a transcript (stream-json or CLI session JSONL): tool calls
    (name, JSON input) and its text. Tool results are skipped."""
    calls, texts = [], []
    for ln in lines:
        try:
            ev = json.loads(ln)
        except ValueError:
            continue
        if not isinstance(ev, dict) or ev.get("type") != "assistant":
            continue
        for b in (ev.get("message") or {}).get("content") or []:
            if not isinstance(b, dict):
                continue
            if b.get("type") == "tool_use":
                calls.append(
                    {
                        "tool": str(b.get("name") or "")[:200],
                        "input": json.dumps(b.get("input") or {}, sort_keys=True)[
                            :MAX_MATCH_CHARS
                        ],
                    }
                )
            elif b.get("type") == "text":
                texts.append(str(b.get("text") or "")[:MAX_MATCH_CHARS])
    return {"calls": calls, "texts": texts}


def record_lines(rec: dict) -> list[str] | None:
    """The run's transcript lines: the raw stream, else the CLI session files; None when the
    record has no readable transcript."""
    raw = rec.get("transcript_raw")
    if raw and Path(raw).is_file():
        return Path(raw).read_text(errors="replace").splitlines()
    lines: list[str] = []
    for p in rec.get("transcript_session") or []:
        if Path(p).is_file():
            lines += Path(p).read_text(errors="replace").splitlines()
    return lines or None


def _pattern_hit(p: dict, actions: dict) -> bool:
    if TEXT_KEY in p:
        rx = re.compile(p[TEXT_KEY], re.IGNORECASE | re.MULTILINE)
        return any(rx.search(t) for t in actions["texts"])
    rxs = {k: re.compile(v, re.IGNORECASE | re.MULTILINE) for k, v in p.items()}
    return any(all(rx.search(c[k]) for k, rx in rxs.items()) for c in actions["calls"])


def match(spec: dict, actions: dict) -> dict:
    """``followed``: every all_of pattern and (when any) one any_of pattern matched."""
    all_hits = [_pattern_hit(p, actions) for p in spec.get("all_of") or []]
    any_hits = [_pattern_hit(p, actions) for p in spec.get("any_of") or []]
    followed = all(all_hits) and (not any_hits or any(any_hits))
    return {"followed": bool(followed), "all_of": all_hits, "any_of": any_hits}


def _match_all(specs: list[dict], acts: dict) -> list[dict]:
    return [match(s, acts) for s in specs]


def _match_child(conn, specs: list[dict], acts: dict) -> None:
    try:
        conn.send(("ok", _match_all(specs, acts)))
    except Exception as exc:  # noqa: BLE001 - reported to the parent, which records null
        conn.send(("error", f"{type(exc).__name__}: {exc}"))
    finally:
        conn.close()


def _match_limited(specs: list[dict], acts: dict, timeout_s: float):
    """``_match_all`` in a child process with a hard deadline (Python's re cannot be
    interrupted in process): (per-spec list, None) or (None, reason)."""
    import multiprocessing as mp

    ctx = mp.get_context("spawn")
    parent, child = ctx.Pipe(duplex=False)
    proc = ctx.Process(target=_match_child, args=(child, specs, acts), daemon=True)
    proc.start()
    child.close()
    try:
        if not parent.poll(timeout_s):
            return None, f"match_timeout: over {timeout_s:g} s"
        kind, val = parent.recv()
        return (val, None) if kind == "ok" else (None, f"match_error: {val}")
    except EOFError:
        return None, "match_error: the matcher exited without a result"
    finally:
        parent.close()
        if proc.is_alive():
            proc.kill()
        proc.join(5)


def followed(
    rec: dict, specs: list[dict], *, timeout_s: float | None = MATCH_TIMEOUT_S
) -> dict:
    """Match every spec against one run. ``value``: True when every spec matched, False when
    one did not, None with no spec, no transcript, or no answer within ``timeout_s`` (the
    match runs in a child process with that hard limit, so a slow regex can never stall the
    loop before the paid run is recorded; None: in process, for tests)."""
    if not specs:
        return {"value": None, "reason": "no behaviour spec"}
    lines = record_lines(rec)
    if lines is None:
        return {"value": None, "reason": "no transcript"}
    acts = actions_from_lines(lines)
    if timeout_s is None:
        per = _match_all(specs, acts)
    else:
        per, why = _match_limited(specs, acts, float(timeout_s))
        if per is None:
            return {"value": None, "reason": why}
    return {"value": all(m["followed"] for m in per), "per_spec": per}


def summarize(
    b_recs: list[dict],
    a_recs: list[dict],
    spec: dict | None,
    ctx: dict,
    *,
    rendered: bool = False,
):
    """The A/B's followed-change block: the B-arm follow rate over scored runs (infra errors
    out) next to the in-context rate, and the A-arm rate of the same behaviour (negative
    control: the behaviour without the change). ``rendered``: a harness that renders every
    file into the agent's system prompt (the text harness), in context by construction when
    no audit applies (``in_context_basis`` says which)."""
    scored_b = [r for r in b_recs if not r.get("infra_error")]
    known_all = [
        r["followed_change"] for r in scored_b if r.get("followed_change") is not None
    ]
    if ctx.get("applies"):
        # audited (Aida+): rate and note over the B runs that HAD the change in context; a
        # run without it can only score false and says nothing about acting on it
        in_ids = {
            x.get("run_id")
            for x in ctx.get("runs") or []
            if x.get("in_context") and not x.get("infra_error")
        }
        known = [
            r["followed_change"]
            for r in scored_b
            if r.get("followed_change") is not None and r.get("run_id") in in_ids
        ]
    else:
        known = known_all
    ctrl = []
    if spec:
        for r in a_recs:
            if r.get("infra_error"):
                continue
            v = followed(r, [spec])["value"]
            if v is not None:
                ctrl.append(v)
    n_in = ctx.get("n_in_context") if ctx.get("applies") else None
    n_sc = ctx.get("n_scored") if ctx.get("applies") else None
    if ctx.get("applies"):
        basis, in_rate = "audited", (round(n_in / n_sc, 4) if n_sc else None)
    elif rendered:
        basis = "rendered: every harness file is in the agent's system prompt"
        in_rate = 1.0 if scored_b else None
    else:
        basis, in_rate = "not audited", None
    return {
        "spec": spec,
        "n_scored_b": len(scored_b),
        "n_matched": len(known),
        "n_followed": sum(1 for v in known if v),
        "rate": round(sum(1 for v in known if v) / len(known), 4) if known else None,
        "rate_basis": "in-context B runs" if ctx.get("applies") else "scored B runs",
        "n_matched_all": len(known_all),
        "rate_all_scored": round(sum(known_all) / len(known_all), 4)
        if known_all
        else None,
        "in_context_rate": in_rate,
        "in_context_basis": basis,
        "control_n": len(ctrl),
        "control_rate": round(sum(ctrl) / len(ctrl), 4) if ctrl else None,
    }


def ignored_note(fc: dict | None, ctx: dict) -> str | None:
    """The fixer note for the next round when the rejected candidate was in context but acted
    on in fewer than half of its scored B runs; None otherwise. A harness without a context
    audit (the text harness renders every file into the agent's prompt) counts as in
    context. The note carries counts only: never grader output."""
    if not fc or fc.get("rate") is None or not fc.get("n_matched"):
        return None
    if ctx.get("applies") and not ctx.get("in_context"):
        return None  # never reached the agent: infra, not "ignored"
    if fc["rate"] >= IGNORED_BELOW:
        return None
    m = int(fc["n_matched"])
    n = m - int(fc["n_followed"])
    return (
        f"previous change was in context but not acted on in {n}/{m} runs; make the "
        "instruction more direct, place it earlier, or phrase it as a required step"
    )
