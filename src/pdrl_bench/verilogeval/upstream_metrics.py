"""VerilogEval run summary under upstream's own metric names ($0, no model).

Reads a run JSON written by ``pdrl_bench.ext_common.runner`` and recomputes what
upstream ``scripts/sv-iv-analyze`` prints in ``summary.txt`` / ``summary.csv``
and what the paper (Pinckney et al., arXiv 2408.11053, Table 2) reports:

* ``pass_rate`` -- ``summary.txt``: mean over problems of the per-problem
  ``int(npass / nsamples * 100)`` (integer-truncated percent, upstream quirk);
* ``pass@1`` -- the paper's unbiased estimator with k=1, i.e. mean over problems
  of ``c / n`` (identical to ``pass_rate / 100`` when n=1);
* ``avg_gini_simpson_idx`` -- ``summary.txt`` (0 for n=1 by construction);
* ``rows`` -- ``summary.csv``: ``problem, npass, nsamples, pass_rate, codes``;
* ``failure_counts`` -- ``count_failures.py``: code -> count with upstream names,
  split into the paper's compile-time / runtime classes.

Each problem's samples are its planned ``(task_ref, rep)`` pairs; the latest
scored attempt per pair counts. A planned sample with no scored attempt (driver
error, grader error, or an attempt the transcript audit marked invalid) is
code ``?`` -- upstream's own ``ResultRecord`` default, counted as not passed.

The ``protocol_label`` names what the number is, so a reading never puts an
agentic score in a column labelled like upstream's single-call pass@1.

CLI::

    python -m pdrl_bench.verilogeval.upstream_metrics $EXT_BENCH_ROOT/runs/verilogeval/<run>.json [--write]

``--write`` stores the summary under ``upstream_metrics`` in the run JSON
(scratch dir, outside the repo). Standalone: no ``app.*``.
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import OrderedDict
from pathlib import Path

from pdrl_bench.verilogeval.adapter import (
    CODE_TO_REASON,
    COMPILE_TIME_CODES,
    GOLD_FAILS_UPSTREAM,
    RUNTIME_CODES,
)

#: Upstream headline settings (README at the pin + paper Table 2), for the label.
UPSTREAM_SETTINGS = {
    "metric": "pass@1 (unbiased estimator, k=1)",
    "low_temperature": {"n": 1, "temperature": 0.0, "top_p": 0.01},
    "high_temperature": {"n": 20, "temperature": 0.8, "top_p": 0.95},
    "shots": "0-shot and 1-shot columns (Table 2); this adapter is 0-shot",
    "feedback_rounds": 0,
}


def _is_invalid(attempt: dict) -> bool:
    extra = attempt.get("extra") or {}
    audit = extra.get("audit") if isinstance(extra.get("audit"), dict) else {}
    return bool(extra.get("invalid") or audit.get("invalid") or attempt.get("status") == "invalid")


def _outcome(attempt: dict | None) -> tuple[str, int]:
    """(passfail code, num_mismatch) of one graded sample; ``("?", 0)`` if none."""
    if attempt is None:
        return "?", 0
    gd = (attempt.get("extra") or {}).get("grade_detail") or {}
    um = gd.get("upstream_metrics") or {}
    return str(um.get("passfail") or gd.get("passfail") or "?"), int(gd.get("num_mismatch") or 0)


def protocol_label(attempts: list[dict]) -> str:
    """Name for the column this run belongs in. Execution mode is taken from what
    the driver recorded per attempt (``bash_execution_allowed``), never assumed."""
    modes = {(a.get("extra") or {}).get("bash_execution_allowed") for a in attempts
             if (a.get("extra") or {}).get("workspace_copy") or (a.get("extra") or {}).get("message_id")}
    if modes == {True}:
        mode = "execution-enabled (agent may compile/simulate its own design)"
    elif modes == {False}:
        mode = "read-only (agent could not compile or simulate)"
    elif modes and modes <= {True, False}:
        mode = "MIXED execution modes (do not report as one number)"
    else:
        mode = "execution mode not recorded by the driver"
    # An attempt counts as isolated only when the driver recorded the cage as APPLIED
    # (``extra.isolation.applied``) AND the runner's transcript audit ran
    # (``extra.audit.audited``); the runner can audit a turn whose cage was not applied.
    def _caged(x: dict) -> bool | None:
        audited = (x.get("audit") or {}).get("audited")
        if audited is None:
            return None
        return bool(audited) and bool((x.get("isolation") or {}).get("applied"))

    cages = {_caged(a.get("extra") or {}) for a in attempts
             if (a.get("extra") or {}).get("workspace_copy") or (a.get("extra") or {}).get("message_id")}
    if cages == {True}:
        cage = "isolated (sandbox-exec cage, transcript audit on every attempt)"
    elif cages == {False}:
        cage = "uncaged (no isolation)"
    elif cages and cages <= {True, False}:
        cage = "MIXED isolation (do not report as one number)"
    else:
        cage = "isolation not recorded by the runner"
    return (f"agentic pass@1: n=1 ARtl product turn per problem, product-default sampling, "
            f"0-shot, no grader feedback; {mode}; {cage}. Not upstream's single-LLM-call pass@1.")


def summarize_run(payload: dict) -> dict:
    attempts = list(payload.get("attempts") or [])
    latest: dict[tuple[str, int], dict] = {}
    invalid: list[dict] = []
    for a in attempts:
        if a.get("extra", {}).get("oracle"):
            continue
        key = (a["task_ref"], int((a.get("extra") or {}).get("rep", 0)))
        if _is_invalid(a):
            invalid.append({"task_ref": key[0], "rep": key[1],
                            "reason": (a.get("extra") or {}).get("invalid_reason")
                            or ((a.get("extra") or {}).get("audit") or {}).get("reason")})
            latest.pop(key, None)
            continue
        if a.get("error") is None:
            latest[key] = a

    planned = [(p["task_ref"], int(p.get("rep", 0))) for p in payload.get("planned") or []]
    if not planned:
        planned = sorted(latest)
    invalid_keys = {(i["task_ref"], i["rep"]) for i in invalid}
    by_problem: OrderedDict[str, list[tuple[str, int]]] = OrderedDict()
    for ref, rep in sorted(planned):  # upstream iterates sorted(problems)
        a = None if (ref, rep) in invalid_keys else latest.get((ref, rep))
        by_problem.setdefault(ref, []).append(_outcome(a))

    rows, failure_counts = [], {}
    pass_rate_sum = 0
    pass_at_1_sum = 0.0
    gsidx_sum = 0.0
    for problem, outcomes in by_problem.items():
        codes = [c for c, _ in outcomes]
        npass = sum(1 for c in codes if c == ".")
        nsamples = len(codes)
        pr = int((npass / nsamples) * 100)
        pass_rate_sum += pr
        pass_at_1_sum += npass / nsamples
        # Gini-Simpson over outcomes; like upstream, an R sample's outcome is its
        # mismatch count so different runtime failures are told apart.
        counts: dict[object, int] = {}
        for c, nmis in outcomes:
            o: object = nmis if c == "R" else c
            counts[o] = counts.get(o, 0) + 1
            failure_counts[c] = failure_counts.get(c, 0) + 1
        gsidx_sum += 1 - sum((v / nsamples) ** 2 for v in counts.values())
        rows.append({"problem": problem, "npass": npass, "nsamples": nsamples,
                     "pass_rate": pr / 100.0, "codes": codes})

    nprob = len(rows)
    named = {f"{c} ({CODE_TO_REASON.get(c, 'Unknown Reason')})": n
             for c, n in sorted(failure_counts.items(), key=lambda kv: (kv[0] != ".", kv[0]))}
    gold_defects = [r["problem"] for r in rows if r["problem"] in GOLD_FAILS_UPSTREAM]
    return {
        "benchmark": "verilogeval",
        "run_id": payload.get("run_id"),
        "protocol_label": protocol_label(attempts),
        "upstream_settings": UPSTREAM_SETTINGS,
        "n_problems": nprob,
        "n_samples": sum(r["nsamples"] for r in rows),
        "npass": sum(r["npass"] for r in rows),
        "pass_rate": round(pass_rate_sum / nprob, 2) if nprob else None,
        "pass@1": round(pass_at_1_sum / nprob, 4) if nprob else None,
        "avg_gini_simpson_idx": round(gsidx_sum / nprob, 2) if nprob else None,
        "failure_counts": named,
        "compile_time_failures": sum(n for c, n in failure_counts.items() if c in COMPILE_TIME_CODES),
        "runtime_failures": sum(n for c, n in failure_counts.items() if c in RUNTIME_CODES),
        "unscored_samples": failure_counts.get("?", 0),
        "invalid": invalid,
        "gold_defect_problems_in_set": gold_defects,
        "rows": rows,
    }


def format_summary(s: dict) -> str:
    w = max([len(r["problem"]) for r in s["rows"]] + [8])
    out = [""]
    for r in s["rows"]:
        out.append(f"{r['problem']:{w}} [{r['npass']:02}/{r['nsamples']:02}]({int(r['pass_rate'] * 100):3}%) "
                   f"{''.join(r['codes'])}")
    pr = f"{s['pass_rate']:>10.2f}" if s["pass_rate"] is not None else "n/a"
    out += ["", f"pass_rate             = {pr}",
            f"pass@1                = {s['pass@1']}",
            f"avg_gini_simpson_idx  = {s['avg_gini_simpson_idx']}",
            f"failure_counts        = {s['failure_counts']}",
            (f"compile/runtime fails = {s['compile_time_failures']}/{s['runtime_failures']} "
             f"(unscored {s['unscored_samples']}, invalid {len(s['invalid'])})"),
            f"label                 = {s['protocol_label']}", ""]
    return "\n".join(out)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("run_json", type=Path)
    p.add_argument("--json", action="store_true", help="print the summary as JSON")
    p.add_argument("--write", action="store_true", help="store it under upstream_metrics in the run JSON")
    a = p.parse_args(argv)
    payload = json.loads(a.run_json.read_text())
    s = summarize_run(payload)
    print(json.dumps(s, indent=2) if a.json else format_summary(s))
    if a.write:
        from pdrl_bench.ext_common.runner import atomic_write_json

        payload["upstream_metrics"] = s
        atomic_write_json(a.run_json, payload)
    return 0


if __name__ == "__main__":
    sys.exit(main())
