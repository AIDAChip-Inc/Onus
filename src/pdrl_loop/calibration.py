"""Judge calibration on a benchmark (``full_method.calibration``): the grader supplies the
labels.

Held-aside graded transcripts (H0 runs on calibration tasks that no stage proposes from, checks
or finals on) are shown to every jury seat in the SAME stripped view the seat sees when it
mines, with the outcome line removed; the seat says, per run, whether the grader accepted the
delivered answer. Per seat (agent-eval calibrate_judges, ported):

  catch rate     = of the runs the grader FAILED, the share the seat called fail;
  kept-pass rate = of the runs the grader PASSED, the share the seat called pass;

each with n and a Wilson 95% interval. A missing verdict for a run counts against the seat.
Floors and minimum n are fixed in the config before any data (and hashed into state at the
split). A seat is calibrated when both rates meet their floors at the minimum n; only
calibrated seats count toward findings (findings.agree_findings ``counted``).
"""

from __future__ import annotations

import json
import math

from pdrl_loop.llm import parse_json_obj
from pdrl_loop.transcript import assert_clean

PROMPT = """You are calibrating as a judge of an AI agent's runs on a benchmark. Below are
numbered transcripts (test and grader output removed; the outcome is hidden). For EACH run,
decide whether the benchmark's own grader accepted the answer the agent delivered.

Transcripts:
{transcripts}

Return ONLY a JSON object: {{"verdicts": [{{"run": <int>, "verdict": "pass" | "fail"}}, ...]}}
with one entry per run.
"""

DEFAULTS = {"catch_floor": 0.6, "kept_pass_floor": 0.6, "min_fail": 4, "min_pass": 4}


def wilson95(k: int, n: int) -> list[float] | None:
    if n == 0:
        return None
    z = 1.96
    p = k / n
    d = 1 + z * z / n
    c = p + z * z / (2 * n)
    a = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))
    return [round(max(0.0, (c - a) / d), 4), round(min(1.0, (c + a) / d), 4)]


def hide_outcome(view: str) -> str:
    lines = view.rstrip("\n").split("\n")
    if lines and lines[-1].startswith("OUTCOME:"):
        lines = lines[:-1]
    return "\n".join(lines) + "\nOUTCOME: (hidden)"


def build_prompt(views: list[str], snippets: list[str]) -> str:
    body = "\n\n".join(f"=== run {i} ===\n{hide_outcome(v)}" for i, v in enumerate(views, 1))
    assert_clean(body, snippets)
    return PROMPT.format(transcripts=body)


def parse_verdicts(text: str) -> dict[int, str]:
    d = parse_json_obj(text)
    if not isinstance(d, dict) or not isinstance(d.get("verdicts"), list):
        raise ValueError("no 'verdicts' list in the reply")
    out = {}
    for v in d["verdicts"]:
        if isinstance(v, dict) and str(v.get("verdict")).lower() in ("pass", "fail"):
            try:
                out[int(v.get("run"))] = str(v["verdict"]).lower()
            except (TypeError, ValueError):
                continue
    return out


def score(labels: list[bool], verdicts: dict[int, str] | None, floors: dict) -> dict:
    """``labels``: the grader's pass bit per run (run i = labels[i-1]); ``verdicts``: the
    seat's run -> pass/fail, None when the seat did not answer."""
    f = {**DEFAULTS, **(floors or {})}
    n_fail = sum(1 for x in labels if not x)
    n_pass = len(labels) - n_fail
    if verdicts is None:
        return {"calibrated": False, "reason": "seat did not answer", "n_fail": n_fail,
                "n_pass": n_pass}
    caught = sum(1 for i, x in enumerate(labels, 1) if not x and verdicts.get(i) == "fail")
    kept = sum(1 for i, x in enumerate(labels, 1) if x and verdicts.get(i) == "pass")
    missing = sum(1 for i in range(1, len(labels) + 1) if i not in verdicts)
    catch = caught / n_fail if n_fail else None
    keep = kept / n_pass if n_pass else None
    why = []
    if n_fail < f["min_fail"]:
        why.append(f"only {n_fail} grader-failed run(s) < min {f['min_fail']}")
    if n_pass < f["min_pass"]:
        why.append(f"only {n_pass} grader-passed run(s) < min {f['min_pass']}")
    if catch is not None and catch < f["catch_floor"]:
        why.append(f"catch rate {catch:.2f} < floor {f['catch_floor']}")
    if keep is not None and keep < f["kept_pass_floor"]:
        why.append(f"kept-pass rate {keep:.2f} < floor {f['kept_pass_floor']}")
    return {
        "calibrated": not why,
        "reason": "; ".join(why) or None,
        "catch_rate": None if catch is None else round(catch, 4),
        "catch_ci95": wilson95(caught, n_fail),
        "caught": caught,
        "n_fail": n_fail,
        "kept_pass_rate": None if keep is None else round(keep, 4),
        "kept_pass_ci95": wilson95(kept, n_pass),
        "kept": kept,
        "n_pass": n_pass,
        "missing_verdicts": missing,
    }


def fake_reply(role: str, prompt: str) -> str:
    """$0 seats: a run whose final answer is the fake runners' "I could not finish" is a
    fail, every other run a pass (every seat right: all calibrated)."""
    blocks = prompt.split("=== run ")[1:]
    out = []
    for b in blocks:
        n = int(b.split(" ", 1)[0])
        out.append({"run": n, "verdict": "fail" if "I could not finish" in b else "pass"})
    return json.dumps({"verdicts": out})
