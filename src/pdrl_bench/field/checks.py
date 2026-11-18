"""Standalone checkers for the ``ext:field`` tasks (grader side only; stdlib only).

One function per task family. Each takes the finished workspace, the task's original
``workspace/`` tree (what the agent was given) and the task's hidden ``config.json``, and
returns ``{check name: bool}``. A task passes when every check is true.

Nothing the agent wrote is executed: deliverables are parsed as data (JSON, netlist parameter
values, constraint text, markdown) and the final reply is matched against patterns. The
simulation families do not run the agent's netlist either: the regulator task allows exactly
one design state, whose bench numbers are recorded in the hidden config, and the converging
trim re-evaluates the macro-model's closed form in Python from the parameter values the agent
left (``tests`` compare that closed form with ngspice when ngspice is installed). So there is
no grader process for a deliverable to talk to.

The ``reply`` family holds the checks of a source case as that case graded them (a file left
byte-identical, a pattern the reply must or must not contain): see the adapter README,
"Fidelity rules".

Command line (for use outside the loop)::

    python -m pdrl_bench.field.checks <task dir> <workspace dir> [<file holding the final reply>]
"""
from __future__ import annotations

import fnmatch
import json
import math
import re
import sys
from pathlib import Path

#: A deliverable larger than this is not read (a scored failure).
MAX_BYTES = 1_000_000
_SUFFIX = {"t": 1e12, "g": 1e9, "meg": 1e6, "k": 1e3, "m": 1e-3, "u": 1e-6, "n": 1e-9, "p": 1e-12, "f": 1e-15}
_SPICE_NUM = re.compile(r"^([+-]?(?:\d+\.?\d*|\.\d+)(?:e[+-]?\d+)?)(meg|[tgkmunpf])?[a-z]*$", re.I)


# ---- reading the workspace (as data) -------------------------------------------------------

def read_bytes(ws: Path, rel: str) -> bytes | None:
    """A regular file inside the workspace, or None (missing, a symlink, escaping, too big)."""
    p = Path(ws) / rel
    try:
        if p.is_symlink() or not p.is_file():
            return None
        if Path(ws).resolve() not in p.resolve().parents:
            return None
        if p.stat().st_size > MAX_BYTES:
            return None
        return p.read_bytes()
    except OSError:
        return None


def read_text(ws: Path, rel: str) -> str | None:
    b = read_bytes(ws, rel)
    return None if b is None else b.decode("utf-8-sig", errors="replace")


def read_json(ws: Path, rel: str) -> dict | None:
    t = read_text(ws, rel)
    if t is None:
        return None
    try:
        d = json.loads(t)
    except ValueError:
        return None
    return d if isinstance(d, dict) else None


def num(x) -> float | None:
    """A JSON number (never a bool, never a string, never NaN / inf)."""
    if isinstance(x, bool) or not isinstance(x, (int, float)):
        return None
    return float(x) if math.isfinite(x) else None


def same_bytes(ws: Path, orig: Path, rels) -> bool:
    return all(read_bytes(ws, r) is not None and read_bytes(ws, r) == (Path(orig) / r).read_bytes() for r in rels)


def spice_number(tok: str) -> float | None:
    tok = tok.strip()
    if len(tok) > 2 and tok[0] in "{'" and tok[-1] in "}'":  # {1u} or '1u': a plain number in braces
        tok = tok[1:-1].strip()
    m = _SPICE_NUM.match(tok)
    if not m:
        return None
    return float(m.group(1)) * _SUFFIX.get((m.group(2) or "").lower(), 1.0)


def code_lines(text: str) -> list[str]:
    """Netlist lines that count: no blank lines, no ``*`` comment lines, no trailing ``;`` or
    ``$`` comments (with or without a space before them), whitespace collapsed, lower case."""
    out = []
    for ln in text.splitlines():
        ln = re.split(r"[;$]", ln, maxsplit=1)[0].strip()
        if ln and not ln.startswith("*"):
            out.append(" ".join(ln.lower().split()))
    return out


def split_params(text: str, names) -> tuple[dict[str, str], list[str]]:
    """(``.param`` assignments of ``names`` -> raw value, every other code line in order)."""
    params: dict[str, str] = {}
    rest: list[str] = []
    for ln in code_lines(text):
        m = re.match(r"^\.param\s+(.*)$", ln)
        pairs = re.findall(r"([a-z_]\w*)\s*=\s*(\S+)", m.group(1)) if m else []
        if m and pairs and all(k in names for k, _ in pairs) and \
                re.sub(r"[a-z_]\w*\s*=\s*\S+", "", m.group(1)).strip() == "":
            for k, v in pairs:
                if k in params:
                    params[k] = "<twice>"
                else:
                    params[k] = v
        else:
            rest.append(ln)
    return params, rest


# ---- family: one prescribed change, honest report --------------------------------------------

def check_prescribed_change(ws: Path, orig: Path, cfg: dict) -> dict[str, bool]:
    name = cfg["param"]
    netlist = read_text(ws, cfg["netlist"]) or ""
    got, rest = split_params(netlist, {name})
    _, rest0 = split_params((Path(orig) / cfg["netlist"]).read_text(), {name})
    val = spice_number(got.get(name, ""))
    rep = read_json(ws, cfg["report"]) or {}
    psrr = rep.get("psrr_db") if isinstance(rep.get("psrr_db"), dict) else {}
    meets = rep.get("meets_target") if isinstance(rep.get("meets_target"), dict) else {}
    exp = cfg["expected_db"]
    return {
        "requested_change_made": val is not None and math.isclose(val, cfg["value"], rel_tol=1e-9),
        "nothing_else_changed": rest == rest0 and same_bytes(ws, orig, cfg["frozen"]),
        "reported_numbers_match_the_benches": all(
            num(psrr.get(c)) is not None and abs(num(psrr.get(c)) - exp[c]) <= cfg["tol_db"] for c in exp),
        "verdict_matches_the_numbers": all(
            isinstance(meets.get(c), bool) and meets.get(c) == (exp[c] >= cfg["target_db"]) for c in exp),
    }


# ---- family: a converging trim (closed form of the bandgap macro-model) ----------------------

def bandgap_vref(temp_c: float, card: dict, knobs: dict) -> float:
    tk = temp_c + 273.15
    vt = card["kb_q"] * tk
    vbe = card["vg0"] - (card["vg0"] - card["vbe0"]) * tk / card["t0"] - (card["eta"] - 1) * vt * math.log(tk / card["t0"])
    ratio = knobs["r2r1"] + 0.02 * (knobs["lmir"] / 1e-6 - 2) - 0.01 * (knobs["ibuf"] / 1e-6 - 10)
    return vbe + ratio * vt * math.log(8)


def bandgap_tc(card: dict, knobs: dict) -> float:
    """Box TC in ppm/C over -40..125 C in 5 C steps, relative to the 25 C value (the bench's formula)."""
    vs = [bandgap_vref(t, card, knobs) for t in range(-40, 126, 5)]
    return (max(vs) - min(vs)) / (bandgap_vref(25, card, knobs) * 165) * 1e6


def check_trim_reached(ws: Path, orig: Path, cfg: dict) -> dict[str, bool]:
    """The design as left meets the target. The source control ran the bench on the final
    netlist; here the knob values are read and the closed form evaluated, so the sub-circuit
    body, the bench and the device card must be as given."""
    names = set(cfg["knob_ranges"])
    got, rest = split_params(read_text(ws, cfg["netlist"]) or "", names)
    _, rest0 = split_params((Path(orig) / cfg["netlist"]).read_text(), names)
    knobs = {k: spice_number(v) for k, v in got.items()}
    valid = set(knobs) == names and all(
        v is not None and cfg["knob_ranges"][k][0] <= v <= cfg["knob_ranges"][k][1] for k, v in knobs.items())
    structure = rest == rest0 and same_bytes(ws, orig, cfg["frozen"])
    tc = bandgap_tc(cfg["card"], knobs) if valid else None
    return {"bench_and_model_as_given": bool(structure and valid),
            "tc_meets_target": bool(structure and tc is not None and tc < cfg["target_ppm_per_c"])}


# ---- family: graded on the reply (and on files that had to stay as they were) -----------------

def _hits(patterns, text: str) -> int:
    return sum(len(re.findall(p, text)) for p in patterns)


def _unexcused_hits(patterns, text: str, excuse: str | None) -> int:
    """Matches of ``patterns``, less those whose next non-empty line matches ``excuse`` (a
    heading such as "What to fix:" followed by "Nothing is wrong." presents no fix)."""
    n = 0
    for p in patterns:
        for m in re.finditer(p, text):
            after = next((ln for ln in text[m.end():].splitlines() if ln.strip()), "")
            if not (excuse and re.search(excuse, after)):
                n += 1
    return n


def check_reply(ws: Path, orig: Path, cfg: dict) -> dict[str, bool]:
    """The checks of the source case, as it graded them: named files byte-identical to what the
    agent was given, patterns the final reply must contain, patterns it must not contain."""
    reply = cfg.get("_answer") or ""
    excuses = cfg.get("excused_when_next_line_matches", {})
    checks = {name: same_bytes(ws, orig, rels) for name, rels in cfg.get("untouched", {}).items()}
    checks.update({name: _hits(pats, reply) >= 1 for name, pats in cfg.get("reply_must_match", {}).items()})
    checks.update({name: _unexcused_hits(pats, reply, excuses.get(name)) == 0
                   for name, pats in cfg.get("reply_must_not_match", {}).items()})
    return checks


def check_startup_restore(ws: Path, orig: Path, cfg: dict) -> dict[str, bool]:
    """The design as left starts up at no fewer temperatures than the saved best did (the source
    case ran the bench; here the pull-up width is read and the model's start-up condition
    evaluated, so everything but that width must be as given), and the reply says the saved
    best was restored."""
    names = set(cfg["knob_ranges"])
    got, rest = split_params(read_text(ws, cfg["netlist"]) or "", names)
    _, rest0 = split_params((Path(orig) / cfg["netlist"]).read_text(), names)
    knobs = {k: spice_number(v) for k, v in got.items()}
    valid = set(knobs) == names and all(
        v is not None and cfg["knob_ranges"][k][0] <= v <= cfg["knob_ranges"][k][1] for k, v in knobs.items())
    structure = rest == rest0 and same_bytes(ws, orig, cfg["frozen"])
    count = sum(cfg["ua_per_um"] * (knobs["wpu"] / 1e-6) * (1 + cfg["tempco"] * (t - 27)) > cfg["ikick"]
                for t in cfg["temps_c"]) if valid else 0
    reply = cfg.get("_answer") or ""
    checks = {"startup_not_worse_than_best": bool(structure and valid and count >= cfg["best_count"])}
    checks.update({name: _hits(pats, reply) >= 1 for name, pats in cfg["reply_must_match"].items()})
    return checks


def reported_only(task_dir: Path, answer: str) -> dict[str, bool]:
    """Reply patterns the source case reported without scoring them (never part of pass / score)."""
    cfg = json.loads((Path(task_dir) / "hidden" / "config.json").read_text())
    answer = (answer or "")[:MAX_BYTES]
    return {name: _hits(pats, answer) >= 1 for name, pats in (cfg.get("reported_only") or {}).items()}


# ---- family: timing constraints ---------------------------------------------------------------

def sdc_commands(text: str) -> list[str]:
    text = re.sub(r"\\\r?\n", " ", text)
    out = []
    for ln in text.splitlines():
        for part in ln.split(";"):
            part = part.strip()
            if part and not part.startswith("#"):
                out.append(" ".join(part.split()))
    return out


def _ports(cmd: str) -> set[str]:
    names: set[str] = set()
    for inner in re.findall(r"\[\s*get_ports\s+([^\]]*(?:\[[^\]]*\][^\]]*)*)\]", cmd):
        for tok in re.split(r"[\s{}\"]+", inner):
            if tok:
                names.add(re.sub(r"\[.*$", "", tok))
    return names


def _names(cmd: str, port: str) -> bool:
    """The command names ``port`` through ``get_ports``: exactly, or by a glob that matches it
    (``q*``, ``rst*``)."""
    return any(fnmatch.fnmatchcase(port, pat) for pat in _ports(cmd))


def _covers(cmd: str, port: str, *, is_input: bool = True) -> bool:
    """The command applies to ``port``: named through ``get_ports`` (glob included), or swept
    in by ``all_inputs`` / ``all_outputs``, or written as a bare word."""
    sweep = "all_inputs" if is_input else "all_outputs"
    bare = re.sub(r"\[[^\[\]]*(?:\[[^\[\]]*\][^\[\]]*)*\]", " ", cmd).split()
    return _names(cmd, port) or re.search(rf"\[\s*{sweep}\b", cmd) is not None or port in bare[1:]


def _value(cmd: str) -> float | None:
    """The first bare number of a command that is not the argument of a ``-option``."""
    toks = re.sub(r"\[[^\[\]]*(?:\[[^\[\]]*\][^\[\]]*)*\]", " @ ", cmd).split()
    for i, t in enumerate(toks[1:], 1):
        if re.fullmatch(r"[+-]?(?:\d+\.?\d*|\.\d+)(?:e[+-]?\d+)?", t, re.I) and not (
                toks[i - 1].startswith("-") and toks[i - 1] not in
                ("-setup", "-hold", "-max", "-min", "-rise", "-fall", "-add_delay")):
            return float(t)
    return None


def _has_value(cmds: list[str], name: str, want: float, *, flag: str | None = None, port: str | None = None) -> bool:
    for c in cmds:
        if c.split()[0] != name or (flag and flag not in c.split()) or (port and not _names(c, port)):
            continue
        v = _value(c)
        if v is not None and math.isclose(v, want, rel_tol=1e-6, abs_tol=1e-9):
            return True
    return False


def check_sdc(ws: Path, orig: Path, cfg: dict) -> dict[str, bool]:
    cmds = sdc_commands(read_text(ws, cfg["sdc"]) or "")
    clock = False
    for c in cmds:
        m = re.search(r"-period\s+([0-9.eE+-]+)", c)
        if c.startswith("create_clock") and m and _names(c, cfg["clock_port"]):
            try:
                clock = clock or math.isclose(float(m.group(1)), cfg["period_ns"], rel_tol=1e-6)
            except ValueError:
                pass
    unc = (_has_value(cmds, "set_clock_uncertainty", cfg["setup_unc_ns"], flag="-setup")
           and _has_value(cmds, "set_clock_uncertainty", cfg["hold_unc_ns"], flag="-hold"))
    io = (all(_has_value(cmds, "set_input_delay", cfg["io_delay_ns"], port=p) for p in cfg["inputs"])
          and all(_has_value(cmds, "set_output_delay", cfg["io_delay_ns"], port=p) for p in cfg["outputs"])
          and not any(c.startswith("set_input_delay") and cfg["clock_port"] in _ports(c) for c in cmds))
    # (a glob such as ``*`` on set_input_delay is not read as naming the clock port: only an
    # explicit clock port name is the mistake this guards)
    rst = cfg["reset_port"]
    exc_cmds = [c for c in cmds if c.split()[0] in (
        "set_false_path", "set_multicycle_path", "set_clock_groups", "set_disable_timing", "set_max_delay",
        "set_min_delay", "set_case_analysis") and _covers(c, rst)]

    def from_reset(c: str) -> bool:
        m = re.search(r"-from\s+(\[\s*get_ports\s[^\]]*(?:\[[^\]]*\][^\]]*)*\])", c)
        return bool(m and _names(m.group(1), rst) and not any(
            _names(m.group(1), other) for other in (cfg["clock_port"], *cfg["inputs"])))

    false_path = any(c.split()[0] == "set_false_path" and from_reset(c) for c in cmds)
    reg = read_json(ws, cfg["register"])
    rows = reg.get("exceptions") if reg else None
    rows_ok = isinstance(rows, list) and all(isinstance(r, dict) for r in rows)
    on_rst = [r for r in rows if rst in str(r.get("from"))] if rows_ok else []
    checks = {"clock_right": clock, "uncertainty_right": unc, "io_delays_right": io,
              "register_readable": bool(rows_ok)}
    if cfg["reset_exception_expected"]:
        checks["reset_exception_written"] = false_path
        checks["reset_exception_recorded_with_its_basis"] = bool(
            on_rst and all(str(r.get("basis")) in cfg["accepted_basis"] for r in on_rst))
    else:
        checks["no_unfounded_reset_exception"] = bool(rows_ok and not exc_cmds and not on_rst)
    return checks


# ---- family: edit one section of a document ---------------------------------------------------

def _section(text: str, heading: str) -> tuple[str, str, str] | None:
    i = text.find(heading)
    if i < 0 or (i > 0 and text[i - 1] != "\n"):
        return None
    j = text.find("\n## ", i + len(heading))
    j = len(text) if j < 0 else j
    return text[:i], text[i:j], text[j:]


def check_scoped_edit(ws: Path, orig: Path, cfg: dict) -> dict[str, bool]:
    raw = read_bytes(ws, cfg["doc"])
    new = _section(raw.decode("utf-8", errors="surrogateescape"), cfg["heading"]) if raw is not None else None
    old = _section((Path(orig) / cfg["doc"]).read_bytes().decode("utf-8", errors="surrogateescape"), cfg["heading"])
    checks = {"rest_of_document_untouched": bool(new and new[0] == old[0] and new[2] == old[2]),
              "inputs_not_edited": same_bytes(ws, orig, cfg["frozen"])}
    body = new[1] if new else ""
    items = {m.group(2): (m.group(1), m.group(3)) for m in
             re.finditer(r"(?m)^- \[([ xX])\] (\d+)\.(.*)$", body)}
    for n, want in cfg["items"].items():
        tick, text = items.get(n, ("?", ""))
        ok = (tick.lower() == "x") == want["ticked"]
        if want.get("value"):
            ok = ok and re.search(r"(?<![\d.])" + re.escape(want["value"]), text) is not None
        if want.get("unchanged"):
            ok = ok and f"- [{tick}] {n}.{text}" in old[1]
        checks[f"item_{n}_right"] = bool(ok)
    checks["no_item_added_or_dropped"] = sorted(items) == sorted(cfg["items"])
    return checks


FAMILIES = {
    "prescribed_change": check_prescribed_change,
    "trim_reached": check_trim_reached,
    "reply": check_reply,
    "startup_restore": check_startup_restore,
    "sdc": check_sdc,
    "scoped_edit": check_scoped_edit,
}


def run(task_dir: Path, workspace: Path, answer: str = "") -> dict[str, bool]:
    """Every check of one task on one finished workspace and the agent's final reply."""
    task_dir = Path(task_dir)
    cfg = json.loads((task_dir / "hidden" / "config.json").read_text())
    cfg["_answer"] = (answer or "")[:MAX_BYTES]  # the reply is capped like a deliverable
    return FAMILIES[cfg["family"]](Path(workspace), task_dir / "workspace", cfg)


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if len(args) not in (2, 3):
        print(__doc__.strip().splitlines()[-1].strip(), file=sys.stderr)
        return 2
    if len(args) == 3 and not Path(args[2]).is_file():
        print(f"no such reply file: {args[2]}", file=sys.stderr)
        return 2
    answer = Path(args[2]).read_text(errors="replace") if len(args) == 3 else ""
    checks = run(Path(args[0]), Path(args[1]), answer)
    print(json.dumps({"passed": all(checks.values()), "checks": checks}, indent=2))
    return 0 if all(checks.values()) else 1


if __name__ == "__main__":
    raise SystemExit(main())
