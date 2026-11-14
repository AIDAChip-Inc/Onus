"""$0 checks of the experiment catalogue (docs/experiments.md): every shipped config loads and
dry-runs from the repository's own paths (published oracle files, the TB smoke pool), the
held-out split of the SGAnalog paper draft, and scripts/run_experiment.sh argument handling
(paid kinds refused without --cap and --yes-spend; --print-only never calls the cloud)."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

from pdrl_loop import cli
from pdrl_loop.loop import Halt, held_out_split, parse_held_out_test

REPO = Path(__file__).resolve().parents[1]
CONFIGS = REPO / "src" / "pdrl_loop" / "configs"
ORACLES = REPO / "results" / "oracle_2026-11-11"
TB_POOL = CONFIGS / "tb_pool_smoke_v2.txt"
SCRIPT = REPO / "scripts" / "run_experiment.sh"
EXT = ("verilogeval", "rtllm", "cvdp", "sganalog", "analogcoder")

#: (config, adapters it is meant for, cap for the dry run)
MATRIX = [
    ("screen_claude", [f"ext:{b}" for b in EXT] + ["tb"], 200),
    ("smoke_v2", [f"ext:{b}" for b in EXT] + ["tb"], 50),
    ("full_claude", [f"ext:{b}" for b in EXT] + ["tb"], 400),
    ("full_analogcoder", ["ext:analogcoder"], 120),
    ("paper_analogcoder_claude", ["ext:analogcoder"], 120),
    ("paper_sganalog_claude", ["ext:sganalog"], 210),
    ("functional_sganalog_one", ["ext:sganalog"], 160),
    ("functional_swebench", ["tb:swebench-verified"], 360),
]


def test_every_shipped_config_is_in_the_matrix():
    shipped = {p.stem for p in CONFIGS.glob("*.json")}
    assert shipped == {c for c, _a, _cap in MATRIX}


def _tb_pool() -> str:
    names = [ln.strip() for ln in TB_POOL.read_text().splitlines()]
    return ",".join(n for n in names if n and not n.startswith("#"))


def _dry(config, adapter, cap, tmp_path, monkeypatch, capsys, extra=()):
    def no_dataset(*_a, **_k):
        raise FileNotFoundError("no benchmark clone here")

    if adapter.startswith("ext:"):  # no clone here: the plan falls back to the oracle file
        monkeypatch.setattr("pdrl_loop.adapters.make_dataset", no_dataset)
    argv = ["run", "--adapter", adapter, "--config", config, "--cap-usd", str(cap),
            "--dry-run", "--runs-root", str(tmp_path / "store"), *extra]  # fmt: skip
    if adapter.startswith("ext:"):
        argv += ["--oracle-run", str(ORACLES / f"oracle_{adapter[4:]}.json")]
    else:  # harbor and Docker are not here: the plan lists the pool without its oracle
        pool = _tb_pool() if adapter == "tb" else ",".join(
            n.split("#")[0].strip() for n in (CONFIGS / "swe_pool_screen.txt").read_text().splitlines()
            if n.split("#")[0].strip())  # fmt: skip
        argv += ["--task-pool", pool, "--fake-model"]
    if config == "smoke_v2":
        argv += ["--model", "claude-opus-4-8" if adapter == "tb" else "claude-opus-5-5"]
    rc = cli.main(argv)
    return rc, capsys.readouterr()


@pytest.mark.parametrize(
    "config, adapter, cap", [(c, a, cap) for c, ads, cap in MATRIX for a in ads]
)
def test_config_dry_runs_from_repo_paths(config, adapter, cap, tmp_path, monkeypatch, capsys):
    rc, io = _dry(config, adapter, cap, tmp_path, monkeypatch, capsys)
    assert rc == 0, io.err
    assert "DRY RUN ($0, no agent run, no model call)" in io.out
    assert f"dataset={adapter}" in io.out


def test_paper_sganalog_draft_held_out_split(tmp_path, monkeypatch, capsys):
    rc, io = _dry("paper_sganalog_claude", "ext:sganalog", 210, tmp_path, monkeypatch, capsys)
    assert rc == 0, io.err
    o = io.out
    assert "split_mode=held_out" in o and "HELD OUT" in o
    assert "check = search, headroom (11)" in o
    assert "test headroom (10)" in o and "test always-pass (10)" in o
    assert "registered pool matches: True" in o and "a real fix CAN be accepted" in o
    assert "rounds=2:" in o and "fits low/high: True/True" in o.split("rounds=2: ")[1]
    cfg = json.loads((CONFIGS / "paper_sganalog_claude.json").read_text())
    # a DRAFT: not pinned, so the entry script refuses a paid paper run
    assert "prereg_sha256" not in cfg and "prereg_path" not in cfg
    draft = REPO / "prereg" / "DRAFT_sganalog_held_out.md"
    assert draft.is_file() and "DRAFT" in draft.read_text().splitlines()[0]
    # the prior record is the published screen
    summ = json.loads(
        (REPO / "results/screen_cvdp_sganalog_2026-11-11/summary.json").read_text()
    )["datasets"]["sganalog"]
    bt = cfg["prior_h0"]["ext:sganalog"]["by_task"]
    head = sorted(t for t, v in bt.items() if v["passes"] < v["n"])
    assert head == sorted(summ["groups"]["sometimes_fail"] + summ["groups"]["always_fail"])
    assert len(head) == 21 and len(bt) == 81


def _by_task(n_head=21, n_pass=60):
    bt = {f"h{i}": {"n": 2, "passes": i % 2} for i in range(n_head)}
    bt.update({f"a{i}": {"n": 2, "passes": 2} for i in range(n_pass)})
    return bt


def test_held_out_split_shape_and_determinism():
    bt = _by_task()
    sp = held_out_split(sorted(bt), 11, 10, 10, 3, 7, bt)
    assert sp == held_out_split(sorted(bt, reverse=True), 11, 10, 10, 3, 7, bt)
    assert sp["search"] == sp["val"] and len(sp["val"]) == 11
    assert len(sp["test"]) == 20 and len(sp["protected"]) == 3
    assert set(sp["val"]) | set(sp["test_groups"]["headroom"]) == {t for t in bt if t[0] == "h"}
    assert all(t.startswith("a") for t in sp["test_groups"]["always_pass"] + sp["protected"])
    assert not set(sp["test"]) & (set(sp["val"]) | set(sp["protected"]))
    # the headroom deal is stratified by prior pass rate (0/2 and 1/2 in both splits)
    rates = {t: bt[t]["passes"] for t in sp["val"]}
    assert set(rates.values()) == {0, 1}
    assert held_out_split(sorted(bt), 11, 10, 10, 3, 8, bt)["val"] != sp["val"]


def test_held_out_split_never_shrinks():
    bt = _by_task(n_head=15)
    with pytest.raises(Halt):
        held_out_split(sorted(bt), 11, 10, 10, 3, 7, bt)
    bt = _by_task(n_pass=12)
    with pytest.raises(Halt):
        held_out_split(sorted(bt), 11, 10, 10, 3, 7, bt)
    assert parse_held_out_test("10/10") == (10, 10)
    for bad in ("10", "a/b", "0/10"):
        with pytest.raises(ValueError):
            parse_held_out_test(bad)


def test_held_out_sizes_must_match(tmp_path, monkeypatch, capsys):
    rc, io = _dry("paper_sganalog_claude", "ext:sganalog", 210, tmp_path, monkeypatch, capsys,
                  extra=("--sizes", "11/11/19"))  # fmt: skip
    assert rc == 2 and "must be CHECK/CHECK/20" in io.err


# ---- scripts/run_experiment.sh ---------------------------------------------------------------
BASH = shutil.which("bash")


def _sh(*args, env=None):
    e = {**os.environ, "PDRL_PY_LOCAL": str(Path(os.sys.executable)), **(env or {})}
    return subprocess.run([BASH, str(SCRIPT), *args], capture_output=True, text=True, env=e,
                          cwd=REPO, timeout=120)  # fmt: skip


@pytest.mark.skipif(BASH is None, reason="bash not installed")
@pytest.mark.parametrize(
    "args, why",
    [
        ((), "usage"),
        (("sganalog",), "usage"),
        (("nosuch", "screen"), "unknown benchmark"),
        (("sganalog", "nosuch"), "unknown kind"),
        (("sganalog", "screen"), "pass --cap USD"),
        (("sganalog", "full", "--yes-spend"), "pass --cap USD"),
        (("sganalog", "screen", "--cap", "45"), "add --yes-spend"),
        (("sganalog", "screen", "--cap", "abc", "--yes-spend"), "--cap must be a number"),
        (("sganalog", "screen", "--cap", "0", "--yes-spend"), "must be > 0"),
        (("sganalog", "paper", "--cap", "210", "--yes-spend"), "pins no pre-registration"),
        (("tb", "smoke", "--cap", "36", "--yes-spend"), "tb needs --task-list"),
        (("sganalog", "screen", "--bogus"), "unknown option"),
        (("sganalog", "plan", "--for", "nosuch"), "--for must be"),
    ],
)
def test_entry_script_refusals(args, why):
    p = _sh(*args, "--print-only") if len(args) >= 2 else _sh(*args)
    assert p.returncode == 2, (p.stdout, p.stderr)
    assert why in p.stderr
    assert "gcloud" not in p.stdout


@pytest.mark.skipif(BASH is None, reason="bash not installed")
def test_entry_script_print_only_paid_path():
    p = _sh("sganalog", "screen", "--cap", "45", "--yes-spend", "--print-only",
            "--", "--exclude", "sz008,sz009")  # fmt: skip
    assert p.returncode == 0, p.stderr
    out = p.stdout
    order = ["net_fw.sh", "create_vm.sh", "provision_vm.sh", "verify_eda.sh", "push_keys.sh",
             "api_preflight.sh", "--dry-run", "launch_run.sh", "follow_run.sh", "teardown_sync.sh",
             "teardown_all.sh", "teardown_verify.sh"]  # fmt: skip
    pos = [out.find(s) for s in order]
    assert all(i >= 0 for i in pos) and pos == sorted(pos), list(zip(order, pos))
    launch = next(ln for ln in out.splitlines() if "launch_run.sh" in ln)
    for s in ("pdrl-sganalog-screen", "ext:sganalog", "--config screen_claude", "--cap-usd 45",
              "--oracle-run", "--exclude sz008\\,sz009"):  # fmt: skip
        assert s in launch, (s, launch)
    p = _sh("tb", "smoke", "--cap", "36", "--yes-spend", "--print-only", "--task-list", str(TB_POOL))
    assert p.returncode == 0, p.stderr
    launch = next(ln for ln in p.stdout.splitlines() if "launch_run.sh" in ln)
    assert "--config smoke_v2" in launch and "claude-opus-4-8" in launch
    assert "--task-pool cobol-modernization\\,extract-elf" in launch
    assert "verify_tb.sh" in p.stdout and "--oracle-run" not in launch
    p = _sh("analogcoder", "paper", "--cap", "120", "--yes-spend", "--print-only")
    assert p.returncode == 0 and "--config paper_analogcoder_claude" in p.stdout


@pytest.mark.skipif(BASH is None, reason="bash not installed")
def test_entry_script_plan_runs_the_dry_run(tmp_path):
    p = _sh("cvdp", "plan", "--for", "full", "--cap", "120",
            env={"PDRL_STORE": str(tmp_path), "EXT_BENCH_ROOT": str(tmp_path / "none")})  # fmt: skip
    assert p.returncode == 0, p.stderr
    assert "DRY RUN ($0" in p.stdout and "dataset=ext:cvdp" in p.stdout
    assert "rounds=4:" in p.stdout


def test_published_screens_match_their_summary():
    import csv

    d = REPO / "results" / "screen_cvdp_sganalog_2026-11-11"
    summ = json.loads((d / "summary.json").read_text())["datasets"]
    for ds, s in summ.items():
        rows = list(csv.DictReader((d / f"{ds}_tries.csv").open()))
        assert len(rows) == s["n_tries"] and sum(int(r["passed"]) for r in rows) == s["tries_passed"]
        assert round(sum(float(r["cost_usd"]) for r in rows), 2) == s["spent_usd"]
    assert (summ["cvdp"]["n_headroom"], summ["sganalog"]["n_headroom"]) == (10, 21)
