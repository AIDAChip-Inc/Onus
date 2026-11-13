"""Grader evidence for the PD-RL jury: WHAT is wrong in a graded SGAnalog answer.

Pure stdlib (imported by ``_grader.py`` in the grader venv, and by the adapter in the backend
venv to render). Nothing here changes a grade: upstream ``vlm_compare.compare`` decides pass
(exact isomorphism) and score (structural F1); ``transcription_diagnosis`` only explains the
same comparison in terms a judge can tie to the transcript.

Transcription (upstream canonicalisation, ``scripts/vlm_compare.py``): a device is labelled
(type letter, normalised model); a net is identified by its incidence signature, the sorted
multiset of (type, model, role) terminals on it, plus a ground marker; net NAMES are never
compared. The diagnosis lists

* device labels the reference has more of than the answer (``devices_missing``) and the
  reverse (``devices_extra``, with the answer's own device names of that label);
* reference net signatures no answer net matches (``nets_ref_unmatched``), each with the
  closest unmatched answer net (the answer's own net name) and the terminals it lacks / has
  extra: the wrong connection, in the answer's terms;
* answer nets whose signature matches no reference net (``nets_answer_unmatched``).

Reference net names and reference device names are NEVER recorded (only anonymous terminal
signatures and counts), so the evidence names nothing from the reference netlist text; the
answer-side names are the agent's own. Lists are capped at ``MAX_ITEMS``.
"""
from __future__ import annotations

from collections import Counter

MAX_ITEMS = 12
ROLE_NAMES = {"ds": "d/s", "g": "gate", "b": "bulk", "t": "terminal", "p": "+", "m": "-",
              "a": "anode", "c": "cathode", "e": "emitter", "cp": "ctrl+", "cm": "ctrl-"}


def _role(role: str, typ: str) -> str:
    if typ == "Q" and role in ("c", "b", "e"):
        return {"c": "collector", "b": "base", "e": "emitter"}[role]
    if role.startswith("p") and role[1:].isdigit():
        return f"pin{role[1:]}"
    return ROLE_NAMES.get(role, role)


def terminal(term: tuple) -> str:
    """(type, model, role) -> ``"nfet_01v8 gate"``."""
    typ, model, role = term
    return f"{model} {_role(role, typ)}"


def render_terms(counter: Counter) -> str:
    return ", ".join(f"{n}x {terminal(t)}" for t, n in sorted(counter.items(), key=lambda kv: terminal(kv[0])))


def _net_sigs(devices: list[dict], is_ground) -> dict[str, tuple]:
    """Net name -> its incidence signature, exactly as upstream ``net_signatures`` builds it
    (same keys, same ground marker), but keeping the net name."""
    sig: dict[str, list] = {}
    for d in devices:
        for net, role in d["nodes"]:
            key = "0" if is_ground(net) else net
            sig.setdefault(key, []).append((d["type"], d["model"], role))
    return {k: tuple(sorted(v)) + (("GND",) if k == "0" else ()) for k, v in sig.items()}


def _terms(sig: tuple) -> Counter:
    return Counter(t for t in sig if t != "GND")


def _names(key: str, names: list[str]) -> dict:
    """A capped name list plus how many were left out (``<key>_omitted``, 0 when none)."""
    return {key: names[:MAX_ITEMS], f"{key}_omitted": max(0, len(names) - MAX_ITEMS)}


def transcription_diagnosis(gt: list[dict], cand: list[dict], is_ground) -> dict:
    """``gt`` / ``cand``: upstream ``vlm_compare.parse`` output (devices: name, type, model,
    nodes[(net, role)]). ``is_ground``: upstream ``vlm_compare.is_ground``."""
    lab = Counter((d["type"], d["model"]) for d in gt)
    labc = Counter((d["type"], d["model"]) for d in cand)
    missing = lab - labc
    extra = labc - lab
    out: dict = {"n_dev": [len(gt), len(cand)], "truncated": False}

    def cap(items: list) -> list:
        if len(items) > MAX_ITEMS:
            out["truncated"] = True
        return items[:MAX_ITEMS]

    out["devices_missing"] = cap([{"label": f"{m} ({t})", "n": n} for (t, m), n in sorted(missing.items())])
    out["devices_extra"] = cap([
        {"label": f"{m} ({t})", "n": n, **_names("answer_devices",
                                                [d["name"] for d in cand if (d["type"], d["model"]) == (t, m)])}
        for (t, m), n in sorted(extra.items())])
    sg, sc = _net_sigs(gt, is_ground), _net_sigs(cand, is_ground)
    out["n_nets"] = [len(sg), len(sc)]
    cg, cc = Counter(sg.values()), Counter(sc.values())
    ref_un = cg - cc
    ans_un = cc - cg
    # the answer nets that carry an unmatched signature (which ones of equal signature are
    # "the" unmatched ones is arbitrary: all are named, with the unmatched count)
    ans_nets = sorted((name, sig) for name, sig in sc.items() if sig in ans_un)
    out["nets_answer_unmatched"] = cap([
        {"terminals": render_terms(_terms(sig)), "ground": "GND" in sig, "n_unmatched": n,
         **_names("answer_nets", sorted(name for name, s in sc.items() if s == sig))}
        for sig, n in sorted(ans_un.items(), key=lambda kv: render_terms(_terms(kv[0])))])
    ref_items = []
    for sig, n in sorted(ref_un.items(), key=lambda kv: render_terms(_terms(kv[0]))):
        want = _terms(sig)
        best = None
        for name, s in ans_nets:
            have = _terms(s)
            shared = sum((want & have).values())
            # most shared terminals, then the smallest difference (a merged net shares a lot
            # but differs a lot), then the name: deterministic
            key = (shared, -(sum((want - have).values()) + sum((have - want).values())))
            if shared and (best is None or key > best[0]):
                best = (key, name, have)
        item = {"terminals": render_terms(want), "ground": "GND" in sig, "n": n}
        if best:
            _, name, have = best
            item["closest_answer_net"] = name
            item["answer_net_lacks"] = render_terms(want - have)
            item["answer_net_has_extra"] = render_terms(have - want)
        ref_items.append(item)
    out["nets_ref_unmatched"] = cap(ref_items)
    return out


# ---- rendering (backend side) -------------------------------------------------------------------
def _yn(x) -> str:
    return "yes" if x else "no"


def _more(x: dict, key: str) -> str:
    k = int(x.get(f"{key}_omitted") or 0)
    return f" and {k} more" if k else ""


def _val(v) -> str:
    """A metric value; only None / upstream's empty string is unavailable (0.0 is a value)."""
    return "n/a" if v is None or v == "" else str(v)


def render_transcription(detail: dict) -> str:
    lines = ["Grader: SGAnalog transcription. Pass = the answer netlist is graph-isomorphic to the "
             "reference netlist (devices by type and model, nets by what they connect; net and "
             "device NAMES are never compared)."]
    if detail.get("reason") == "no netlist" or detail.get("source") is None and not detail.get("n_dev_cand"):
        lines.append("No answer netlist was found: neither the deliverable file nor the final reply "
                     "held a netlist.")
        return "\n".join(lines)
    srcs = detail.get("answer_sources") or {}
    if len(srcs) > 1:
        agree = len({(v.get("isomorphic"), v.get("structural")) for v in srcs.values()}) == 1
        lines.append(f"Graded answer: {detail.get('source')} (the other answer source "
                     f"{'scores the same' if agree else 'scores DIFFERENTLY'}: "
                     + "; ".join(f"{k}: isomorphic {_yn(v.get('isomorphic'))}, structural {v.get('structural')}"
                                 for k, v in srcs.items()) + ").")
    else:
        lines.append(f"Graded answer: {detail.get('source')}.")
    if not detail.get("parse_ok", True) or not detail.get("n_dev_cand"):
        lines.append("The answer did not parse into any device.")
    lines.append(f"Devices: reference {detail.get('n_dev_gt')}, answer {detail.get('n_dev_cand')}. "
                 f"Device-type F1 {detail.get('device_f1')}; net-connection F1 {detail.get('net_sig_f1')}; "
                 f"isomorphic: {_yn(detail.get('isomorphic'))}"
                 + (" (isomorphism check timed out; decided by the F1s)" if detail.get("iso_timeout") else "")
                 + ".")
    dg = detail.get("diagnosis")
    if detail.get("isomorphic"):
        lines.append("The answer's connectivity matches the reference."
                     + (f" W/L agreement {detail.get('param_acc')}." if detail.get("param_acc") is not None else ""))
        return "\n".join(lines)
    if not isinstance(dg, dict) or "error" in dg:
        lines.append("(No per-net detail was recorded for this run"
                     + (f": {dg.get('error')}" if isinstance(dg, dict) else "") + ".)")
        return "\n".join(lines)
    if dg.get("devices_missing"):
        lines.append("Device types the reference has more of: "
                     + "; ".join(f"{x['n']}x {x['label']}" for x in dg["devices_missing"]) + ".")
    if dg.get("devices_extra"):
        lines.append("Device types the answer has more of: "
                     + "; ".join(f"{x['n']}x {x['label']} (answer devices of this type: "
                                 f"{', '.join(x['answer_devices'])}{_more(x, 'answer_devices')})"
                                 for x in dg["devices_extra"]) + ".")
    nn = dg.get("n_nets") or [None, None]
    lines.append(f"Nets: reference {nn[0]}, answer {nn[1]}.")
    if dg.get("nets_ref_unmatched"):
        lines.append("Reference connections no answer net reproduces (each: the terminals on one "
                     "reference net; the closest answer net and how it differs):")
        for x in dg["nets_ref_unmatched"]:
            s = f"  - {x['n']}x net with [{x['terminals']}]" + (" on ground" if x["ground"] else "")
            if x.get("closest_answer_net"):
                s += (f"; closest answer net {x['closest_answer_net']} lacks [{x['answer_net_lacks'] or 'nothing'}]"
                      f", has extra [{x['answer_net_has_extra'] or 'nothing'}]")
            else:
                s += "; no answer net shares any of these terminals"
            lines.append(s)
    if dg.get("nets_answer_unmatched"):
        lines.append("Answer nets whose connections match no reference net:")
        for x in dg["nets_answer_unmatched"]:
            lines.append(f"  - {', '.join(x['answer_nets'])}{_more(x, 'answer_nets')}: [{x['terminals']}]"
                         + (" on ground" if x["ground"] else "")
                         + (f" ({x['n_unmatched']} of these unmatched)" if len(x["answer_nets"]) > x["n_unmatched"] else ""))
    if dg.get("truncated"):
        lines.append(f"(lists capped at {MAX_ITEMS} items)")
    return "\n".join(lines)


def render_sizing(detail: dict) -> str:
    row = detail.get("row") or {}
    lines = ["Grader: SGAnalog sizing. The agent-sized and the human-sized circuit are simulated in "
             "the author's testbench; score = closeness of the output metric to the human design's "
             "(pass at score >= 0.9)."]
    lines.append(f"Graded answer: {detail.get('source')}. Devices sized: {detail.get('sized_devices')} "
                 f"of {detail.get('n_devices')}.")
    if "reply_sizes_match" in detail:
        lines.append(f"Final reply proposes the same sizes as the deliverable file: {_yn(detail['reply_sizes_match'])}.")
    ref, model = detail.get("ref") or {}, detail.get("model") or {}
    lines.append(f"Simulation converged: reference {_yn(ref.get('converged'))}, answer {_yn(model.get('converged'))}.")
    if row:
        lines.append(f"Output {row.get('out_vector') or '(none)'}; swing ratio vs human design "
                     f"{_val(row.get('swing_ratio'))}; DC gain delta {_val(row.get('gain_delta_db'))} dB; "
                     f"score {_val(row.get('score'))}.")
    return "\n".join(lines)
