#!/usr/bin/env python3
"""Reproduce the published PD-RL results at $0 (no model call, no VM, no key).

  check   regenerate every published number under results/ from its saved records and compare
          it with the published files; verify every pinned pre-registration hash; dry-run the
          plan of every shipped config; run the $0 oracle checks the local toolchain supports
          (skipped with a message when a tool such as iverilog is missing). Exit 1 on any
          mismatch.
  list    every experiment with its config, pre-registration hash, expected cost and cap, and
          whether it is $0 or paid.

Use through ``bash scripts/reproduce.sh check|list``. Standard library + this repository only.
"""

from __future__ import annotations

import argparse
import collections
import contextlib
import csv
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "src"))

RESULTS = REPO / "results"
CONFIGS = REPO / "src" / "pdrl_loop" / "configs"
ORACLES = RESULTS / "oracle_2026-11-11"
EXT = ("verilogeval", "rtllm", "cvdp", "sganalog", "analogcoder")

#: (config, adapters, cap for the dry run): every shipped config must be here (a test checks).
PLAN_MATRIX = [
    ("screen_claude", [f"ext:{b}" for b in EXT] + ["tb"], 200),
    ("smoke_v2", [f"ext:{b}" for b in EXT] + ["tb"], 50),
    ("full_claude", [f"ext:{b}" for b in EXT] + ["tb"], 400),
    ("full_analogcoder", ["ext:analogcoder"], 120),
    ("paper_analogcoder_claude", ["ext:analogcoder"], 120),
    ("paper_sganalog_claude", ["ext:sganalog"], 210),
    ("functional_sganalog_one", ["ext:sganalog"], 160),
    ("functional_swebench", ["tb:swebench-verified"], 360),
]
#: Text a plan must still print (the numbers a reproduce doc quotes).
PLAN_MUST_PRINT = {
    ("paper_analogcoder_claude", "ext:analogcoder"): [
        "screen 8 + search 8 + A/B 140 + final 190 = 346 runs",
        "cap needed $108.98-$119.83",
    ],
}
#: In-repo task sets whose reference solutions can be graded here: adapter -> (tools, tasks).
LOCAL_ORACLES = {"ext:rtlv": (("iverilog", "vvp"), 4), "ext:field": ((), 8)}


class Report:
    def __init__(self) -> None:
        self.rows: list[tuple[str, str, str]] = []

    def add(self, status: str, where: str, msg: str) -> None:
        self.rows.append((status, where, msg))
        print(f"{status:4}  {where}: {msg}", flush=True)

    def eq(self, where: str, what: str, got, want) -> None:
        ok = got == want
        self.add("PASS" if ok else "FAIL", where, f"{what} = {got}" if ok else f"{what}: regenerated {got}, published {want}")

    def has(self, where: str, what: str, text: str, needle: str) -> None:
        ok = needle in text
        self.add("PASS" if ok else "FAIL", where, f"{what}: '{needle}'" if ok else f"{what}: regenerated '{needle}' is not in the published text")

    def count(self, status: str) -> int:
        return sum(1 for s, _w, _m in self.rows if s == status)


def _rows(path: Path) -> list[dict]:
    with open(path, newline="") as fh:
        return list(csv.DictReader(fh))


def _row_of(readme: str, first_cell: str) -> str:
    """The markdown table row whose first cell is ``first_cell`` ('' when absent)."""
    for line in readme.splitlines():
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if line.lstrip().startswith("|") and cells and cells[0] == first_cell:
            return line
    return ""


def _tries(xs: list[dict], cost_dp: int, min_dp: int) -> dict:
    cost = [float(x["cost_usd"]) for x in xs]
    wall = [float(x["wall_s"]) for x in xs]
    return {
        "passed": f"{sum(int(x['passed']) for x in xs)} / {len(xs)}",
        "cost": f"${sum(cost) / len(cost):.{cost_dp}f} (${max(cost):.{cost_dp}f})",
        "time": f"{sum(wall) / len(wall) / 60:.{min_dp}f} min",
        "spend": sum(cost),
    }


def _by(xs: list[dict], *keys: str) -> dict:
    out: dict = collections.OrderedDict()
    for x in xs:
        out.setdefault(tuple(x[k] for k in keys) if len(keys) > 1 else x[keys[0]], []).append(x)
    return out


# ---- published records ---------------------------------------------------------------------
def check_analogcoder(rep: Report) -> None:
    """results/analogcoder_2026-11-11: every number from runs.csv and model_calls.csv."""
    from pdrl_loop import cli

    where = "results/analogcoder_2026-11-11"
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = cli.main(["rebuild-results", "--published", str(RESULTS / "analogcoder_2026-11-11")])
    out = buf.getvalue()
    tail = out.strip().splitlines()[-1] if out.strip() else "(no output)"
    rep.add("PASS" if rc == 0 else "FAIL", where, f"rebuild-results --published: {tail}")
    if rc != 0:
        print(out)
        return
    # the prose that quotes the run: the regenerated headline must be what the docs say
    line = next((ln for ln in out.splitlines() if ln.startswith("final:")), "")
    spend = next((ln for ln in out.splitlines() if ln.startswith("spend:")), "")
    for doc in ("docs/results/analogcoder_2026-11-11.md", "docs/reproduce/analogcoder_2026-11-11.md",
                "results/analogcoder_2026-11-11/README.md", "README.md"):  # fmt: skip
        text = " ".join((REPO / doc).read_text().split())
        m = re.search(r"H0 ([\d.]+%)\s+H-PD ([\d.]+%)\s+delta ([+-][\d.]+) pp\s+95% CI \[([-\d.]+), ([-\d.]+)\]", line)
        if not m:
            rep.add("FAIL", where, f"cannot read the regenerated final line: {line!r}")
            return
        delta, lo, hi = (float(x) for x in m.groups()[2:])
        rates = [] if doc == "README.md" else [m.group(1), m.group(2)]  # the README quotes the delta only
        for needle in (*rates, f"{delta:+.1f} points", f"{lo:.1f} to {hi:+.1f}"):
            rep.has(doc, "headline", text, needle)
    total = re.search(r"= (\$[\d.]+)\s*$", spend)
    for doc in ("docs/results/analogcoder_2026-11-11.md", "docs/reproduce/analogcoder_2026-11-11.md", "docs/experiments.md"):
        rep.has(doc, "spend", (REPO / doc).read_text(), total.group(1) if total else "(no regenerated spend line)")


def check_screen_cvdp_sganalog(rep: Report) -> None:
    """results/screen_cvdp_sganalog_2026-11-11: summary.json and the README table from the
    per-try tables."""
    d = RESULTS / "screen_cvdp_sganalog_2026-11-11"
    summ = json.loads((d / "summary.json").read_text())["datasets"]
    readme = (d / "README.md").read_text()
    col = {"cvdp": 1, "sganalog": 2}
    for ds in ("cvdp", "sganalog"):
        where = f"results/{d.name}/{ds}_tries.csv"
        xs = _rows(d / f"{ds}_tries.csv")
        by = {t: [int(x["passed"]) for x in v] for t, v in _by(xs, "task").items()}
        cost = [float(x["cost_usd"]) for x in xs]
        groups = {
            "always_pass": sorted(t for t, v in by.items() if all(v)),
            "sometimes_fail": sorted(t for t, v in by.items() if any(v) and not all(v)),
            "always_fail": sorted(t for t, v in by.items() if not any(v)),
        }
        got = {
            "n_tasks": len(by),
            "n_tries": len(xs),
            "tries_passed": sum(int(x["passed"]) for x in xs),
            "infra_errors": sum(int(x["infra"]) for x in xs),
            "spent_usd": round(sum(cost), 2),
            "mean_try_usd": round(sum(cost) / len(cost), 3),
            "max_try_usd": round(max(cost), 3),
            "n_headroom": len(groups["sometimes_fail"]) + len(groups["always_fail"]),
        }
        pub = summ[ds]
        for k, v in got.items():
            rep.eq(where, f"summary.json {ds}.{k}", v, pub[k])
        rep.eq(where, f"summary.json {ds}.groups", groups, {k: sorted(v) for k, v in pub["groups"].items()})

        def cell(first, _c=col[ds]):
            row = _row_of(readme, first)
            return [c.strip() for c in row.strip().strip("|").split("|")][_c] if row else ""

        n, t, p = got["n_tasks"], got["n_tries"], got["tries_passed"]
        rep.has(where, "README tasks x tries", cell("Tasks x tries"), f"{n} x 2 = {t}")
        rep.has(where, "README tries passed", cell("Tries passed"), f"{p} ({100 * p / t:.0f}%)")
        g = " / ".join(str(len(groups[k])) for k in ("always_pass", "sometimes_fail", "always_fail"))
        rep.eq(where, "README always / sometimes / never", cell("Always pass / sometimes fail / always fail"), g)
        rep.eq(where, "README headroom", cell("Headroom tasks (any failure)"), str(got["n_headroom"]))
        rep.has(where, "README spend", cell("Spend (cost-guard ledger) / cap"), f"${sum(cost):.2f} / ${pub['cap_usd']}")
        rep.has(where, "README cost per try", cell("Cost per try, mean / max"),
                f"${sum(cost) / len(cost):.3f} / ${max(cost):.3f}")  # fmt: skip


def _screen_table(rep: Report, name: str, csv_name: str, cost_dp: int, min_dp: int, spend_text: str) -> None:
    d = RESULTS / name
    where = f"results/{name}/{csv_name}"
    readme = (d / "README.md").read_text()
    xs = _rows(d / csv_name)
    for task, rows in list(_by(xs, "task").items()) + [("All", xs)]:
        t = _tries(rows, cost_dp, min_dp)
        row = _row_of(readme, task if task == "All" else f"`{task}`")
        for what in ("passed", "cost", "time"):
            rep.has(where, f"README row {task}, {what}", row, f"| {t[what]} |")
    rep.has(where, "README spend", readme, spend_text.format(spend=sum(float(x["cost_usd"]) for x in xs)))
    rep.eq(where, "infra errors", sum(int(x["infra"]) for x in xs), 0)


def check_screen_rtlv(rep: Report) -> None:
    """results/screen_rtlv_2026-11-18: the README table from rtlv_tries.csv."""
    _screen_table(rep, "screen_rtlv_2026-11-18", "rtlv_tries.csv", 2, 1, "Spend (cost-guard ledger): ${spend:.2f} under")


def check_screen_field(rep: Report) -> None:
    """results/screen_field_2026-11-18 (superseded): the README table from field_tries.csv."""
    _screen_table(rep, "screen_field_2026-11-18", "field_tries.csv", 3, 2, "Spend (cost-guard ledger): ${spend:.2f} under")


def check_screen_field_faithful(rep: Report) -> None:
    """results/screen_field_faithful_2026-11-18: the README table and counts from the per-try
    table (verdicts after the $0 re-grade; re-grading itself needs the unpublished replies)."""
    d = RESULTS / "screen_field_faithful_2026-11-18"
    where = f"results/{d.name}/field_faithful_tries.csv"
    readme = (d / "README.md").read_text()
    xs = _rows(d / "field_faithful_tries.csv")
    by = _by(xs, "task", "effort")
    for task in sorted({t for t, _e in by}):
        row = _row_of(readme, f"`{task}`")
        cells = [c.strip() for c in row.strip().strip("|").split("|")] if row else [""] * 5
        for i, effort in ((2, "high"), (3, "medium")):
            rs = by[(task, effort)]
            rep.eq(where, f"README {task}, effort {effort}", cells[i], f"{sum(int(x['passed']) for x in rs)} / {len(rs)}")
    cost = [float(x["cost_usd"]) for x in xs]
    hi = sum(float(x["cost_usd"]) for x in xs if x["effort"] == "high")
    med = sum(float(x["cost_usd"]) for x in xs if x["effort"] == "medium")
    rep.has(where, "README spend", readme, f"${hi:.2f} (high) + ${med:.2f} (medium)")
    rep.has(where, "README mean per try", readme, f"{len(xs)} tries ${sum(cost) / len(cost):.3f} (max ${max(cost):.3f})")
    regraded = [x for x in xs if x["passed"] != x["passed_in_run"]]
    rep.eq(where, "tries whose verdict the re-grade changed",
           sorted({(x["task"], x["effort"]) for x in regraded}) + [len(regraded)],
           [("report_recheck_clean", "high"), 2])  # fmt: skip
    rep.has("docs/experiments.md", "FIELD cost per run", (REPO / "docs/experiments.md").read_text(),
            f"${sum(cost) / len(cost):.3f} (${max(cost):.3f})")  # fmt: skip


def check_oracle_records(rep: Report) -> None:
    """results/oracle_2026-11-11 and oracle_2026-11-13: the README counts from the records.
    Regenerating the records themselves needs the pinned clones and graders (a VM, $0 model)."""
    readme = (ORACLES / "README.md").read_text()
    for b in EXT:
        where = f"results/oracle_2026-11-11/oracle_{b}.json"
        d = json.loads((ORACLES / f"oracle_{b}.json").read_text())
        n, ok = len(d["attempts"]), sum(1 for a in d["attempts"] if a["passed"])
        failed = sorted(a["task_ref"] for a in d["attempts"] if not a["passed"])
        rep.eq(where, "n_candidates / n_pass / failed", [n, ok, failed], [d["n_candidates"], d["n_pass"], sorted(d["failed"])])
        cells = [c.strip() for c in _row_of(readme, f"`oracle_{b}.json`").strip().strip("|").split("|")]
        fail_cell = ", ".join(failed) if b == "analogcoder" else str(len(failed))
        rep.eq(where, "README row", cells[1:], [str(n), str(ok), fail_cell])
    run_copy = json.loads((RESULTS / "analogcoder_2026-11-11" / "oracle_analogcoder.json").read_text())
    pub = json.loads((ORACLES / "oracle_analogcoder.json").read_text())
    rep.eq("results/analogcoder_2026-11-11/oracle_analogcoder.json", "pool of the paper run (pass / failed)",
           [run_copy["n_pass"], sorted(run_copy["failed"])], [pub["n_pass"], sorted(pub["failed"])])  # fmt: skip
    where = "results/oracle_2026-11-13/oracle_swebench.jsonl"
    sw = [json.loads(x) for x in (RESULTS / "oracle_2026-11-13" / "oracle_swebench.jsonl").read_text().splitlines() if x.strip()]
    pin = json.loads((REPO / "src/pdrl_loop/swe_pin.json").read_text())
    ok = sum(1 for x in sw if x["rc"] == 0 and x["reward"] == 1.0 and x["pin_ok"] and x["dataset_ref"] == pin["ref"])
    text = (RESULTS / "oracle_2026-11-13" / "README.md").read_text()
    rep.has(where, "README counts", text, f"{len(sw)} checked, {ok} passed")
    pool = [ln.split("#")[0].strip() for ln in (CONFIGS / "swe_pool_screen.txt").read_text().splitlines()]
    missing = sorted(set(p for p in pool if p) - {x["task"] for x in sw if x["reward"] == 1.0})
    rep.eq(where, "screen-pool instances without a passing oracle record", missing, [])


def check_preregs(rep: Report) -> None:
    """Every config that pins a pre-registration: the document still has the pinned sha256."""
    from pdrl_loop import cli

    for cfg in sorted(CONFIGS.glob("*.json")):
        c = json.loads(cfg.read_text())
        where = f"src/pdrl_loop/configs/{cfg.name}"
        if "prereg_sha256" not in c:
            continue
        got = hashlib.sha256((REPO / c["prereg_path"]).read_bytes()).hexdigest()
        rep.eq(where, f"sha256 of {c['prereg_path']}", got, c["prereg_sha256"])
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
            rc = cli.main(["prereg-check", "--config", cfg.stem, "--repo", str(REPO)])
        rep.add("PASS" if rc == 0 else "FAIL", where, f"prereg-check exit {rc}")


def _plan(config: str, adapter: str, cap: float, store: Path, extra: tuple = (), real_dataset: bool = False):
    argv = [sys.executable, "-m", "pdrl_loop", "run", "--adapter", adapter, "--config", config,
            "--cap-usd", str(cap), "--dry-run", "--runs-root", str(store / f"{config}-{adapter.replace(':', '_')}"), *extra]  # fmt: skip
    if real_dataset:
        pass
    elif adapter.startswith("ext:"):
        argv += ["--oracle-run", str(ORACLES / f"oracle_{adapter[4:]}.json")]
    else:
        pool_file = "tb_pool_smoke_v2.txt" if adapter == "tb" else "swe_pool_screen.txt"
        names = [ln.split("#")[0].strip() for ln in (CONFIGS / pool_file).read_text().splitlines()]
        argv += ["--task-pool", ",".join(n for n in names if n), "--fake-model"]
    if config == "smoke_v2":
        argv += ["--model", "claude-opus-4-8" if adapter == "tb" else "claude-opus-5-5"]
    env = {**os.environ, "PYTHONPATH": str(REPO / "src"), "PDRL_REPO": str(REPO)}
    if not real_dataset:  # plan from the published oracle record, never from a clone on this machine
        env["EXT_BENCH_ROOT"] = str(store / "_no_clone")
    p = subprocess.run(argv, capture_output=True, text=True, env=env, cwd=REPO, timeout=600)
    return p.returncode, p.stdout, p.stderr


def check_plans(rep: Report) -> None:
    """The $0 plan (dry run) of every shipped config on every benchmark it is meant for."""
    shipped = {p.stem for p in CONFIGS.glob("*.json")}
    rep.eq("src/pdrl_loop/configs", "configs without a plan check", sorted(shipped - {c for c, _a, _k in PLAN_MATRIX}), [])
    jobs = [(c, a, cap) for c, ads, cap in PLAN_MATRIX for a in ads]
    with tempfile.TemporaryDirectory(prefix="pdrl-repro-") as tmp:
        with ThreadPoolExecutor(max_workers=min(4, os.cpu_count() or 1)) as ex:
            results = list(ex.map(lambda j: _plan(*j, Path(tmp)), jobs))
    for (config, adapter, cap), (rc, out, err) in zip(jobs, results):
        where = f"plan {config} {adapter}"
        ok = rc == 0 and "DRY RUN ($0, no agent run, no model call)" in out and f"dataset={adapter}" in out
        line = next((ln for ln in out.splitlines() if ln.startswith("expected :")), "")
        rep.add("PASS" if ok else "FAIL", where, (line or "dry run ok") if ok else f"exit {rc}: {(err or out).strip()[-300:]}")
        for needle in PLAN_MUST_PRINT.get((config, adapter), []) if ok else []:
            rep.has(where, "documented plan numbers", out, needle)


def check_local_oracles(rep: Report) -> None:
    """The $0 oracle check of the in-repo task sets: every reference solution graded here."""
    with tempfile.TemporaryDirectory(prefix="pdrl-repro-") as tmp:
        for adapter, (tools, n) in LOCAL_ORACLES.items():
            where = f"oracle {adapter}"
            missing = [t for t in tools if shutil.which(t) is None]
            if missing:
                rep.add("SKIP", where, f"{', '.join(missing)} not installed: the reference solutions were not graded here")
                continue
            rc, out, err = _plan("screen_claude", adapter, 100, Path(tmp), ("--screen-k", "5"), real_dataset=True)
            line = next((ln for ln in out.splitlines() if ln.startswith("oracle:")), "")
            ok = rc == 0 and line.startswith(f"oracle: {n} valid (oracle_check_now); failed: none")
            rep.add("PASS" if ok else "FAIL", where, line if ok else f"exit {rc}: {(line or err or out).strip()[-300:]}")
    for b in (*EXT, "tb", "swebench"):
        rep.add("SKIP", f"oracle {b}", "needs the pinned benchmark clone and graders on a VM ($0 model, VM time): "
                f"bash scripts/run_experiment.sh {b} verify")  # fmt: skip


def check_analysis_example(rep: Report) -> None:
    """src/pdrl_analysis: the synthetic example regenerates (seeded generator, then analysis)."""
    from pdrl_analysis import synthetic

    bad = synthetic.check()
    where = "src/pdrl_analysis/examples"
    for b in bad:
        rep.add("FAIL", where, b)
    if not bad:
        rep.add("PASS", where, "synthetic_pairs.csv and synthetic_expected.json regenerate")


CHECKS = collections.OrderedDict(
    analogcoder=check_analogcoder,
    screen_cvdp_sganalog=check_screen_cvdp_sganalog,
    screen_rtlv=check_screen_rtlv,
    screen_field=check_screen_field,
    screen_field_faithful=check_screen_field_faithful,
    oracle_records=check_oracle_records,
    preregs=check_preregs,
    plans=check_plans,
    local_oracles=check_local_oracles,
    analysis_example=check_analysis_example,
)
#: results/<dir> -> the check that regenerates its numbers (a test: no directory is left out).
RECORD_CHECKS = {
    "analogcoder_2026-11-11": "analogcoder",
    "screen_cvdp_sganalog_2026-11-11": "screen_cvdp_sganalog",
    "screen_rtlv_2026-11-18": "screen_rtlv",
    "screen_field_2026-11-18": "screen_field",
    "screen_field_faithful_2026-11-18": "screen_field_faithful",
    "oracle_2026-11-11": "oracle_records",
    "oracle_2026-11-13": "oracle_records",
}


def cmd_check(only: list[str]) -> int:
    unknown = [o for o in only if o not in CHECKS]
    if unknown:
        print(f"unknown check(s) {', '.join(unknown)}; one of: {', '.join(CHECKS)}", file=sys.stderr)
        return 2
    rep = Report()
    uncovered = sorted(p.name for p in RESULTS.iterdir() if p.is_dir() and p.name not in RECORD_CHECKS)
    if uncovered:
        rep.add("FAIL", "results/", f"no regeneration check registered for {', '.join(uncovered)}")
    for name, fn in CHECKS.items():
        if only and name not in only:
            continue
        print(f"== {name}: {((fn.__doc__ or '').strip().splitlines() or [''])[0]}")
        try:
            fn(rep)
        except Exception as err:  # a crashed check is a failed check, and the rest still run
            rep.add("FAIL", name, f"{type(err).__name__}: {err}")
    n_fail, n_skip = rep.count("FAIL"), rep.count("SKIP")
    print(f"\nreproduce check: {rep.count('PASS')} passed, {n_fail} failed, {n_skip} skipped ($0, no model call)")
    for s, w, m in rep.rows:
        if s != "PASS":
            print(f"  {s}  {w}: {m}")
    return 1 if n_fail else 0


# ---- list ----------------------------------------------------------------------------------
def _exp(id_, benchmark, kind, config, cost, spend, cap, record, command, status=""):
    return {"id": id_, "benchmark": benchmark, "kind": kind, "config": config, "cost": cost,
            "expected_spend": spend, "cap_usd": cap, "record": record, "command": command, "status": status}  # fmt: skip


def experiments() -> list[dict]:
    """Every experiment of docs/experiments.md, plus the $0 regenerations of published records.
    Spend and caps are the documented ones; ``plan`` prints the arithmetic for your pool."""
    run = "bash scripts/run_experiment.sh"
    out = [
        _exp("regenerate-published", "all", "regenerate", "-", "$0", "$0", "-", "results/*", "bash scripts/reproduce.sh check",
             "every published number from its saved records"),
        _exp("oracle-records", "verilogeval, rtllm, cvdp, sganalog, analogcoder", "oracle", "-", "$0 model; VM time", "$0", "-",
             "results/oracle_2026-11-11", f"{run} <benchmark> verify", "published; regenerating needs a VM"),
        _exp("oracle-swebench", "swebench", "oracle", "-", "$0 model; VM time", "$0", "-", "results/oracle_2026-11-13",
             f"{run} swebench verify --task-list src/pdrl_loop/configs/swe_pool_screen.txt", "published; regenerating needs a VM"),
        _exp("oracle-rtlv", "rtlv", "oracle", "screen_claude", "$0", "$0", "-", "-",
             "bash scripts/reproduce.sh check --only local_oracles", "local (iverilog)"),
        _exp("oracle-field", "field", "oracle", "screen_claude", "$0", "$0", "-", "-",
             "bash scripts/reproduce.sh check --only local_oracles", "local"),
    ]  # fmt: skip
    screen = {
        "verilogeval": ("~$10-18", 35, "-", "not run"),
        "rtllm": ("~$7-12", 25, "-", "not run"),
        "cvdp": ("$6.07 measured", 30, "results/screen_cvdp_sganalog_2026-11-11", "run 2026-11-11"),
        "sganalog": ("$13.36 measured", 45, "results/screen_cvdp_sganalog_2026-11-11", "run 2026-11-11"),
        "analogcoder": ("~$4.2", 20, "-", "not run as a screen"),
        "tb": ("~$90", 250, "-", "not run"),
    }
    for b, (spend, cap, rec, status) in screen.items():
        tl = " --task-list <89 task names>" if b == "tb" else ""
        out.append(_exp(f"screen-{b}", b, "screen", "screen_claude", "paid", spend, cap, rec, f"{run} {b} screen --cap {cap} --yes-spend{tl}", status))
    env = "bash scripts/run_env.sh run"
    out += [
        _exp("screen-rtlv", "rtlv", "screen", "screen_claude", "paid", "$7.07 measured (k = 5)", 19, "results/screen_rtlv_2026-11-18",
             f"{env} --adapter ext:rtlv --config screen_claude --screen-k 5 --cap-usd 19",
             "run 2026-11-18 on macOS; Linux cage not verified for this adapter"),
        _exp("screen-field", "field", "screen", "screen_claude", "paid", "$2.45 measured (9 tasks, k = 5; superseded)", 45,
             "results/screen_field_2026-11-18", "(not reproducible as run: six of its nine tasks were redone or removed after commit f7663de)",
             "run 2026-11-18 on macOS; superseded by screen-field-faithful"),
        _exp("screen-field-faithful", "field", "screen", "screen_claude", "paid", "$3.54 measured (5 tasks, k = 5, two efforts)", 13,
             "results/screen_field_faithful_2026-11-18",
             f"{env} --adapter ext:field --config screen_claude --screen-k 5 --parallel 2 --effort <high|medium> --task-pool <the five> --cap-usd 13",
             "run 2026-11-18 on macOS; Linux cage not verified for this adapter"),
    ]  # fmt: skip
    smoke = {"verilogeval": ("$0.95", 5), "rtllm": ("$2.34", 6), "cvdp": ("$2.13", 8), "sganalog": ("~$4.5", 9),
             "analogcoder": ("$4.43", 9), "tb": ("$15.4", 50)}  # fmt: skip
    for b, (spend, cap) in smoke.items():
        tl = " --task-list src/pdrl_loop/configs/tb_pool_smoke_v2.txt" if b == "tb" else ""
        out.append(_exp(f"smoke-{b}", b, "smoke", "smoke_v2", "paid", f"{spend} measured", cap, "-",
                        f"{run} {b} smoke --cap {cap} --yes-spend{tl}", "pipeline check, no claim; not published"))  # fmt: skip
    full = {"verilogeval": ("$22-32", 40), "rtllm": ("$34-58", 65), "cvdp": ("$34-72", 85), "sganalog": ("$29-99", 110),
            "analogcoder": ("$36-92", 105), "tb": ("$118-339", 370)}  # fmt: skip
    for b, (spend, cap) in full.items():
        tl = " --task-list <task names>" if b == "tb" else ""
        out.append(_exp(f"full-{b}", b, "full", "full_claude", "paid", spend, cap, "-", f"{run} {b} full --cap {cap} --yes-spend{tl}",
                        "not pre-registered; not run"))  # fmt: skip
    out += [
        _exp("paper-analogcoder", "analogcoder", "paper", "paper_analogcoder_claude", "paid", "$50.32 measured (plan $49.98-$74.20)", 120,
             "results/analogcoder_2026-11-11", f"{run} analogcoder paper --cap 120 --yes-spend", "run 2026-11-11"),
        _exp("paper-sganalog", "sganalog", "paper", "paper_sganalog_claude", "paid", "~$47-84", 210, "-",
             f"{run} sganalog paper --cap 210 --yes-spend", "DRAFT: refused until its pre-registration is pinned"),
        _exp("functional-sganalog", "sganalog", "functional", "functional_sganalog_one", "paid", "~$56-102", 160, "-",
             f"{run} sganalog functional --cap 160 --yes-spend", "registered functional check; not run"),
        _exp("functional-swebench", "swebench", "functional", "functional_swebench", "paid", "$129-284 (worst $195-437)", "212-355 (worst 508)",
             "-", f"{run} swebench functional --cap <USD> --yes-spend --task-list src/pdrl_loop/configs/swe_pool_screen.txt",
             "registered functional check; not run"),
    ]  # fmt: skip
    for e in out:
        cfg = CONFIGS / f"{e['config']}.json"
        c = json.loads(cfg.read_text()) if cfg.is_file() else {}
        e["prereg_path"] = c.get("prereg_path")
        e["prereg_sha256"] = c.get("prereg_sha256")
        if e["kind"] in ("paper", "functional") and not e["prereg_sha256"]:
            e["prereg"] = "DRAFT, not pinned"
        else:
            e["prereg"] = e["prereg_sha256"] or "none"
        e["plan_command"] = None
        if e["cost"] == "paid" and e["benchmark"] not in ("rtlv", "field"):
            tl = ""
            if e["benchmark"] == "tb":
                tl = " --task-list src/pdrl_loop/configs/tb_pool_smoke_v2.txt"
            if e["benchmark"] == "swebench":
                tl = " --task-list src/pdrl_loop/configs/swe_pool_screen.txt"
            cap = f" --cap {e['cap_usd']}" if isinstance(e["cap_usd"], int) else ""
            e["plan_command"] = f"{run} {e['benchmark']} plan --for {e['kind']}{cap}{tl}"
        elif e["cost"] == "paid" and e["command"].startswith("bash "):
            e["plan_command"] = e["command"].split(" --cap-usd")[0].replace(" --parallel 2", "") + " --cap-usd 30 --dry-run"
    return out


def cmd_list(as_json: bool) -> int:
    exps = experiments()
    if as_json:
        print(json.dumps(exps, indent=1))
        return 0
    cols = [("id", "experiment"), ("config", "config"), ("prereg", "prereg sha256"), ("cost", "cost"),
            ("expected_spend", "expected spend"), ("cap_usd", "cap (USD)"), ("record", "published record")]  # fmt: skip
    table = [[h for _k, h in cols]] + [
        [(str(e[k])[:12] if k == "prereg" and e["prereg_sha256"] else str(e[k])) for k, _h in cols] for e in exps
    ]
    width = [max(len(r[i]) for r in table) for i in range(len(cols))]
    for i, r in enumerate(table):
        print("  ".join(c.ljust(w) for c, w in zip(r, width)).rstrip())
        if i == 0:
            print("  ".join("-" * w for w in width))
    print("\nCommands (paid ones need the cap shown and --yes-spend; run the $0 plan first):")
    for e in exps:
        print(f"  {e['id']}: {e['command']}" + (f"    [{e['status']}]" if e["status"] else ""))
        if e["plan_command"]:
            print(f"      $0 plan: {e['plan_command']}")
    print("\nFull sha256 of each pre-registration: `list --json`. Details: docs/experiments.md.")
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="reproduce", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("check", help="regenerate and compare every published number ($0)")
    c.add_argument("--only", action="append", default=[], help=f"run one check (repeatable): {', '.join(CHECKS)}")
    ls = sub.add_parser("list", help="every experiment: config, prereg hash, cost, $0 or paid")
    ls.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    return cmd_check(a.only) if a.cmd == "check" else cmd_list(a.json)


if __name__ == "__main__":
    raise SystemExit(main())
