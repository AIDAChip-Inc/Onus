"""CVDP metrics under upstream's own names ($0, pure logic, no model, no harness).

Upstream definitions (``NVlabs/cvdp_benchmark`` @ ``8e894cf``; see README "Rubric"):

* **test** = one service of the datapoint's harness ``docker-compose.yml``; it
  passes iff its exit code is 0 (``repository.py`` ``obj_harness`` /
  ``log_docker``: ``result = returncode``).
* **problem** passes iff every one of its tests passes (``report.py``:
  ``all_tests_pass``). Reported per category (``cidNNN``) and per difficulty
  (easy/medium/hard) as ``Passed Problems`` / ``Total Problems`` /
  ``Passed Problems (%)`` and ``Passed Tests`` / ``Total Tests`` /
  ``Passed Tests (%)``; the overall row pools problems across categories.
* **pass@k** (``run_reporter.py`` composite, from ``run_samples.py -n N -k K``):
  per problem ``1 - (1 - c/n)^k`` with ``c`` passing samples of ``n``; the
  category value is the mean over its problems. At ``k = 1`` this is ``c/n``,
  which equals the unbiased Chen et al. estimator. The paper (arXiv:2506.14074)
  reports pass@1 estimated over **n = 5** samples per datapoint.

:func:`task_metrics` builds the per-attempt block the adapter puts in
``Grade.detail["upstream"]``; :func:`upstream_report` aggregates a run's scored
attempts into upstream's report shape. ``python -m pdrl_bench.cvdp.metrics
<run.json>`` prints it for a saved run.
"""
from __future__ import annotations

import json
import sys
from collections import defaultdict
from pathlib import Path

METRIC_SOURCE = "NVlabs/cvdp_benchmark@8e894cf src/report.py (problem/test pass) + run_reporter.py (pass@k)"
#: The paper's sampling for its headline pass@1 (Table 2, non-agentic code generation).
PAPER_N_SAMPLES = 5
PAPER_K = 1
DIFFICULTIES = ("easy", "medium", "hard")

#: Datapoints whose upstream harness contradicts its own prompt. They are graded exactly
#: as upstream grades them; reports add a defect-excluded count NEXT TO the raw one.
KNOWN_UPSTREAM_DEFECTS = {
    "cvdp_copilot_sync_serial_communication_0001": (
        "harness src/.env TOPLEVEL names a module the datapoint prompt never asks for; "
        "a prompt-faithful answer fails elaboration in every test (README, known defect)"
    ),
}

#: Label every CVDP reading from this adapter must carry next to its numbers.
READING_LABEL = (
    "CVDP v1.1.0 non-agentic no-commercial cid002/cid003 datapoints, solved by the AIDA "
    "ARtl agent in a product workspace (multi-turn; execution-enabled arms may compile and "
    "simulate their own testbenches within the single turn, with no access to the hidden "
    "harness), 1 sample per datapoint, graded by the upstream harness and pass rule. "
    "Upstream-graded problem pass rate; NOT the paper's non-agentic single-call pass@1 (n=5)."
)


def task_metrics(*, task_ref: str, category: str | None, difficulty: str | None,
                 service_rcs: list[int] | None, n_services: int | None) -> dict:
    """Per-attempt metrics under upstream names.

    ``service_rcs`` are the exit codes of the harness services that ran. ``None``
    means the harness did not run (no candidate file): upstream would still run
    every service on the empty/absent file and count each as a failed test, so
    ``Total Tests`` is the compose service count and ``Passed Tests`` is 0.
    """
    rcs = list(service_rcs or [])
    total = len(rcs) if service_rcs is not None else int(n_services or 0)
    passed_tests = sum(1 for rc in rcs if rc == 0)
    problem_passed = bool(rcs) and passed_tests == len(rcs)
    return {
        "metric_source": METRIC_SOURCE,
        "category": category,
        "difficulty": difficulty,
        "problem_passed": problem_passed,
        "passed_tests": passed_tests,
        "total_tests": total,
        "known_upstream_defect": KNOWN_UPSTREAM_DEFECTS.get(task_ref),
    }


def _latest_scored(attempts: list[dict]) -> list[dict]:
    """Same selection as ``ext_common.runner.summarize``: latest error-free attempt per (task, rep)."""
    latest: dict[tuple[str, int], dict] = {}
    for a in attempts:
        if a.get("error") is None:
            latest[(a["task_ref"], int(a.get("extra", {}).get("rep", 0)))] = a
    return list(latest.values())


def attempt_invalid(a: dict) -> bool:
    """Transcript-audit INVALID (same rule as ``ext_common.report.attempt_invalid``)."""
    extra = a.get("extra") or {}
    return bool(extra.get("invalid") or (extra.get("audit") or {}).get("invalid") or a.get("status") == "invalid")


def _block(a: dict) -> dict:
    """The attempt's upstream block; rebuilt from the grade detail for runs graded before it existed."""
    gd = (a.get("extra") or {}).get("grade_detail") or {}
    if isinstance(gd.get("upstream"), dict):
        return gd["upstream"]
    services = gd.get("services")
    rcs = [int(s["rc"]) for s in services] if services else None
    return task_metrics(task_ref=a["task_ref"], category=a.get("category"), difficulty=None,
                        service_rcs=rcs, n_services=0)


def _pct(num: float, den: float) -> float:
    return (num / den) * 100 if den else 0.0


def _row(probs: list[float], tests_passed: int, tests_total: int) -> dict:
    passed = sum(probs)
    return {
        "Passed Problems": round(passed, 4),
        "Failed Problems": round(len(probs) - passed, 4),
        "Total Problems": len(probs),
        "Passed Problems (%)": round(_pct(passed, len(probs)), 2),
        "Passed Tests": tests_passed,
        "Failed Tests": tests_total - tests_passed,
        "Total Tests": tests_total,
        "Passed Tests (%)": round(_pct(tests_passed, tests_total), 2),
    }


def upstream_report(attempts: list[dict], *, k: int = PAPER_K) -> dict:
    """Aggregate scored attempts into upstream's report shape.

    Per problem: ``c`` passing samples of ``n`` -> ``pass@k = 1 - (1 - c/n)^k``
    (``run_reporter.py``); with one sample this is the single-run
    ``Passed Problems`` bit. Category/difficulty rows sum those probabilities
    (upstream's fractional ``Passed Problems``); ``overall`` pools all problems
    (upstream ``format_difficulty`` pools across categories the same way). Tests
    are summed over every sample. A defect-excluded overall is added next to the
    raw one; it never replaces it.
    """
    problems: dict[str, dict] = {}
    for a in _latest_scored(attempts):
        b = _block(a)
        if attempt_invalid(a):  # audit-invalid: kept in the denominator as a failure
            b = {**b, "problem_passed": False, "passed_tests": 0}
        p = problems.setdefault(a["task_ref"], {
            "category": b.get("category") or a.get("category") or "unknown",
            "difficulty": b.get("difficulty") or "unknown",
            "n": 0, "c": 0, "passed_tests": 0, "total_tests": 0,
            "known_upstream_defect": b.get("known_upstream_defect"),
        })
        p["n"] += 1
        p["c"] += int(bool(b.get("problem_passed")))
        p["passed_tests"] += int(b.get("passed_tests") or 0)
        p["total_tests"] += int(b.get("total_tests") or 0)
    for p in problems.values():
        p[f"pass@{k}"] = 1.0 - (1.0 - p["c"] / p["n"]) ** k

    key = f"pass@{k}"
    cats: dict[str, dict[str, list[dict]]] = defaultdict(lambda: defaultdict(list))
    for p in problems.values():
        cats[p["category"]][p["difficulty"]].append(p)

    def row(ps: list[dict]) -> dict:
        return _row([p[key] for p in ps], sum(p["passed_tests"] for p in ps), sum(p["total_tests"] for p in ps))

    categories: dict[str, dict] = {}
    for cat in sorted(cats):
        by_diff = cats[cat]
        order = [d for d in DIFFICULTIES if d in by_diff] + sorted(set(by_diff) - set(DIFFICULTIES))
        categories[cat] = {d: row(by_diff[d]) for d in order}
        categories[cat]["all"] = row([p for ps in by_diff.values() for p in ps])
    diffs = {p["difficulty"] for p in problems.values()}
    by_difficulty = {d: row([p for p in problems.values() if p["difficulty"] == d])
                     for d in [d for d in DIFFICULTIES if d in diffs] + sorted(diffs - set(DIFFICULTIES))}
    all_ps = list(problems.values())
    clean = [p for p in all_ps if not p["known_upstream_defect"]]
    ns = sorted({p["n"] for p in all_ps})
    return {
        "metric_source": METRIC_SOURCE,
        "k": k,
        "n_samples": ns[0] if len(ns) == 1 else ns,
        "paper_sampling": {"n": PAPER_N_SAMPLES, "k": PAPER_K},
        "categories": categories,
        "by_difficulty": by_difficulty,
        "overall": {**row(all_ps), f"Pass@{k} (%)": round(_pct(sum(p[key] for p in all_ps), len(all_ps)), 2)},
        "excluding_known_upstream_defects": {
            **row(clean), "excluded": sorted(r for r, p in problems.items() if p["known_upstream_defect"]),
        },
        "problems": dict(sorted(problems.items())),
        "label": READING_LABEL,
    }


def main(argv: list[str] | None = None) -> int:
    args = argv if argv is not None else sys.argv[1:]
    if not args:
        print("usage: python -m pdrl_bench.cvdp.metrics <run.json> [...]", file=sys.stderr)
        return 2
    out = {}
    for path in args:
        payload = json.loads(Path(path).read_text())
        out[Path(path).stem] = upstream_report(payload.get("attempts", []))
    print(json.dumps(out, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
