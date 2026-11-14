"""Per-dataset harbor profiles ($0, offline): the Terminal-Bench adapter also runs SWE-bench
Verified (``tb:swebench-verified``). A profile sets the task-id prefix, the pin file and the
config field its ref is recorded in, the licence string and the transcript strip patterns;
Terminal-Bench behaviour is unchanged."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from pdrl_loop import cli
from pdrl_loop.adapters import make_dataset
from pdrl_loop.adapters.tb import (
    HARBOR_DATASETS,
    HarborRunner,
    TerminalBench,
    harbor_dataset,
    tb_id,
)
from pdrl_loop.cost import CostGuard
from pdrl_loop.harness import Harness
from pdrl_loop.results import load_tb_pin, run_results, tb_refs_seen
from pdrl_loop.tracking import dataset_slug
from pdrl_loop.transcript import STRIP_MARK, strip

REPO = Path(__file__).resolve().parents[1]
PKG = REPO / "src" / "pdrl_loop"
SWE_POOL = PKG / "configs" / "swe_pool_screen.txt"
SCRIPT = REPO / "scripts" / "run_experiment.sh"
BASH = shutil.which("bash")
TB_SPEC = json.loads((PKG / "tb_pin.json").read_text())["spec"]


@pytest.fixture(autouse=True)
def _no_vm_pin_status(tmp_path, monkeypatch):
    # resolve_tb reads ~/pdrl/tb_pin_status.json on a VM; never this machine's
    monkeypatch.setenv("PDRL_TB_PIN_STATUS", str(tmp_path / "absent.json"))


def test_profiles_by_spec():
    tb, swe = HARBOR_DATASETS["terminal-bench"], HARBOR_DATASETS["swebench-verified"]
    assert harbor_dataset("") is tb and harbor_dataset(TB_SPEC) is tb
    assert harbor_dataset("terminal-bench/terminal-bench-2-1@latest") is tb
    assert harbor_dataset("swebench-verified") is swe
    assert harbor_dataset("swebench-verified@1.0") is swe
    with pytest.raises(ValueError, match="unknown harbor dataset"):
        harbor_dataset("swe-lancer-diamond@all")


def test_task_ids_prefix_per_dataset():
    assert tb_id("fix-git") == "terminal-bench/fix-git" and tb_id("org/x") == "org/x"
    assert tb_id("django__django-11099", None) == "django__django-11099"
    tb = TerminalBench("terminal-bench/terminal-bench-2-1")
    swe = make_dataset("tb:swebench-verified@1.0", REPO)
    assert tb.task_id("fix-git") == "terminal-bench/fix-git"
    assert swe.task_id("django__django-11099") == "django__django-11099"
    assert swe.name == "tb:swebench-verified@1.0"


def test_licence_and_strip_patterns_per_dataset():
    tb = TerminalBench("terminal-bench/terminal-bench-2-1")
    swe = TerminalBench("swebench-verified@1.0")
    assert tb.license() == "Apache-2.0 (terminal-bench); harbor Apache-2.0"
    assert swe.license().startswith("MIT (SWE-bench") and "task_repo_licences" in swe.license()
    assert set(tb.strip_cmd_patterns) < set(swe.strip_cmd_patterns)
    # a command that echoes the hidden FAIL_TO_PASS list is stripped for SWE-bench only
    events = [
        {"kind": "tool_use", "id": "t1", "tool": "Bash", "input": {"command": "grep FAIL_TO_PASS cfg"}},
        {"kind": "tool_result", "id": "t1", "text": "secret verdict list"},
    ]
    out_swe, _ = strip(events, extra_cmd_patterns=swe.strip_cmd_patterns)
    out_tb, _ = strip(events, extra_cmd_patterns=tb.strip_cmd_patterns)
    assert out_swe[1]["text"] == STRIP_MARK and out_tb[1]["text"] == "secret verdict list"


def _runner(tmp: Path, ds: TerminalBench) -> HarborRunner:
    cfg = {
        "run_ceiling_usd": 2.0,
        "max_turns": 60,
        "model": "claude-opus-5-5",
        "effort": "high",
        "claude_cli_version": "2.1.280",
        "max_output_tokens": 64000,
        "max_thinking_tokens": None,
        "route": "direct",
        "stage_routes": {},
        "work_root": str(tmp / "w"),
        "timeout_s": 10,
    }
    return HarborRunner(ds, tmp / "o", CostGuard(1, tmp / "l.jsonl"), cfg)


def test_harbor_cmd_uses_the_dataset_spec_and_bare_instance_id(tmp_path):
    h = Harness.create(tmp_path / "H0", system_prompt="", name="H0", start_harness={})
    swe = _runner(tmp_path, TerminalBench("swebench-verified@1.0"))
    j = " ".join(swe.build_cmd("django__django-11099", h, job="j", jobs=tmp_path, route="direct"))
    assert "-d swebench-verified@1.0 -i django__django-11099 -a claude-code" in j
    tb = _runner(tmp_path, TerminalBench(TB_SPEC))
    j = " ".join(tb.build_cmd("fix-git", h, job="j", jobs=tmp_path, route="direct"))
    assert f"-d {TB_SPEC} -i terminal-bench/fix-git -a claude-code" in j


def test_swe_pin_record_is_consistent():
    pin = load_tb_pin("tb:swebench-verified")
    assert pin is not None and pin["spec"] == f"{pin['dataset']}@{pin['version']}"
    assert re.fullmatch(r"[0-9a-f]{40}", pin["ref"]) and pin["ref_field"] == "task_git_commit"
    assert pin["ref_field"] == HARBOR_DATASETS["swebench-verified"].ref_field
    assert pin["harbor_version"] == load_tb_pin()["harbor_version"]
    # every instance in the shipped pool is from a repo with a recorded permissive licence
    repos = set(pin["task_repo_licences"])
    for ln in SWE_POOL.read_text().splitlines():
        t = ln.split("#", 1)[0].strip()
        if t:
            owner, _, rest = t.partition("__")
            assert f"{owner}/{rest.rsplit('-', 1)[0]}" in repos, t
    assert load_tb_pin()["spec"] == TB_SPEC and load_tb_pin("tb") == load_tb_pin()


def test_resolve_pins_swebench_and_refuses_another_version():
    pin = load_tb_pin("swebench-verified")
    adapter, rec, err = cli.resolve_tb(
        "tb:swebench-verified", allow_unpinned=False, fake=False, detected="0.25.0"
    )
    assert err is None and adapter == f"tb:{pin['spec']}" and rec["pinned"] is True
    _a, rec, err = cli.resolve_tb(
        "tb:swebench-verified@2.0", allow_unpinned=False, fake=False, detected="0.25.0"
    )
    assert rec["pinned"] is False and "not the pinned" in err
    adapter, _rec, err = cli.resolve_tb("tb", allow_unpinned=False, fake=False, detected="0.25.0")
    assert err is None and adapter == f"tb:{TB_SPEC}"


def _cfg(d: Path, rel: str, body: dict) -> None:
    p = d / rel / "config.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(body))


def test_refs_seen_reads_the_dataset_digest_or_the_task_commit(tmp_path):
    _cfg(tmp_path, "jobs/j1", {"datasets": [{"name": "terminal-bench/x", "ref": "sha256:aa"}]})
    _cfg(tmp_path, "jobs/j2", {"datasets": [{"name": "swebench-verified", "version": "1.0"}]})
    _cfg(tmp_path, "jobs/j2/t1", {"task": {"path": "datasets/x", "git_commit_id": "c0ffee"}})
    assert tb_refs_seen(tmp_path) == ["sha256:aa"]
    assert tb_refs_seen(tmp_path, "task_git_commit") == ["c0ffee"]
    with pytest.raises(ValueError):
        tb_refs_seen(tmp_path, "nope")


@pytest.mark.parametrize("commit, ok", [("PIN", True), ("deadbeef" * 5, False)])
def test_results_pin_check_for_swebench(tmp_path, commit, ok):
    pin = load_tb_pin("swebench-verified")
    _cfg(tmp_path, "jobs/j/t", {"task": {"git_commit_id": pin["ref"] if commit == "PIN" else commit}})
    (tmp_path / "runs.jsonl").write_text("")
    res = run_results(
        tmp_path,
        cfg={"n_boot": 10, "seed": 0},
        state={},
        dataset=f"tb:{pin['spec']}",
        spent_usd=0.0,
        fake=False,
        kind="tb",
    )
    chk = res["tb_pin_check"]
    assert chk["pinned_ref"] == pin["ref"] and chk["ok"] is ok


def test_run_dir_slug_per_dataset():
    assert dataset_slug("tb:terminal-bench/terminal-bench-2-1") == "terminal-bench"
    assert dataset_slug("tb") == "terminal-bench"
    assert dataset_slug("tb:swebench-verified@1.0") == "swebench-verified"


@pytest.mark.skipif(BASH is None, reason="bash not installed")
def test_run_experiment_swebench_print_only(tmp_path):
    env = {**os.environ, "PDRL_PY_LOCAL": str(Path(os.sys.executable)), "PDRL_STORE": str(tmp_path)}
    args = ["swebench", "screen", "--cap", "40", "--yes-spend", "--print-only", "--task-list", str(SWE_POOL)]
    p = subprocess.run([BASH, str(SCRIPT), *args], capture_output=True, text=True, env=env,
                       cwd=REPO, timeout=120)  # fmt: skip
    assert p.returncode == 0, p.stderr
    assert "verify_tb.sh pdrl-swebench-screen" in p.stdout
    launch = next(ln for ln in p.stdout.splitlines() if "launch_run.sh" in ln)
    assert "tb:swebench-verified --config screen_claude --cap-usd 40" in launch
    first = next(ln.split("#")[0].strip() for ln in SWE_POOL.read_text().splitlines() if ln.split("#")[0].strip())
    assert f"--task-pool {first}" in launch
    p = subprocess.run([BASH, str(SCRIPT), "swebench", "screen", "--cap", "1", "--yes-spend", "--print-only"],
                       capture_output=True, text=True, env=env, cwd=REPO, timeout=120)  # fmt: skip
    assert p.returncode == 2 and "swebench needs --task-list" in p.stderr
    # verify: swebench always needs its list (verify_tb.sh's default pool is Terminal-Bench);
    # tb verify keeps that default, or oracle-checks a list it is given
    p = subprocess.run([BASH, str(SCRIPT), "swebench", "verify", "--print-only"],
                       capture_output=True, text=True, env=env, cwd=REPO, timeout=120)  # fmt: skip
    assert p.returncode == 2 and "swebench needs --task-list" in p.stderr
    p = subprocess.run([BASH, str(SCRIPT), "swebench", "verify", "--print-only", "--task-list", str(SWE_POOL)],
                       capture_output=True, text=True, env=env, cwd=REPO, timeout=120)  # fmt: skip
    assert p.returncode == 0 and f"verify_tb.sh pdrl-swebench-verify {first}" in p.stdout
    p = subprocess.run([BASH, str(SCRIPT), "tb", "verify", "--print-only"],
                       capture_output=True, text=True, env=env, cwd=REPO, timeout=120)  # fmt: skip
    assert p.returncode == 0 and "verify_tb.sh pdrl-tb-verify ''" in p.stdout


@pytest.mark.skipif(BASH is None, reason="bash not installed")
def test_run_experiment_swebench_plan_is_a_local_dry_run(tmp_path):
    env = {**os.environ, "PDRL_PY_LOCAL": str(Path(os.sys.executable)), "PDRL_STORE": str(tmp_path)}
    p = subprocess.run(
        [BASH, str(SCRIPT), "swebench", "plan", "--for", "screen", "--cap", "40", "--task-list", str(SWE_POOL)],
        capture_output=True, text=True, env=env, cwd=REPO, timeout=300,
    )  # fmt: skip
    assert p.returncode == 0, p.stdout + p.stderr
    assert "DRY RUN" in p.stdout and "dataset=tb:swebench-verified" in p.stdout and "model=claude-opus-5-5" in p.stdout


@pytest.mark.skipif(BASH is None, reason="bash not installed")
def test_verify_tb_passes_the_pin_file_to_the_remote_oracle(tmp_path):
    from test_fleet_scripts import _env

    stub = tmp_path / "stub" / "bin"
    stub.mkdir(parents=True)
    (stub / "ssh").write_text('#!/bin/bash\nprintf "%s\\n" "${@: -1}" >> "$STUB_LOG"\nexit 0\n')
    (stub / "rsync").write_text("#!/bin/bash\nexit 0\n")
    for f in ("ssh", "rsync"):
        (stub / f).chmod(0o755)
    env = _env(tmp_path)
    env.update(PATH=f"{stub}:{env['PATH']}", STUB_LOG=str(tmp_path / "ssh.log"), PDRL_TB_PIN="swe_pin.json")
    vms = tmp_path / "store" / "_fleet_state" / "vms"
    vms.mkdir(parents=True)
    (vms / "pdrl-swe.ip").write_text("10.0.0.9\n")
    (vms / "pdrl-swe.json").write_text('{"name":"pdrl-swe","zone":"us-west1-b"}\n')
    subprocess.run([BASH, str(REPO / "fleet" / "verify_tb.sh"), "pdrl-swe", "django__django-11099"],
                   capture_output=True, text=True, env=env, timeout=60)  # fmt: skip
    log = (tmp_path / "ssh.log").read_text()
    assert "PDRL_TB_PIN=swe_pin.json bash ~/pdrl/fleet/remote/tb_oracle.sh" in log
    assert "django__django-11099" in log


def test_tb_oracle_script_reads_the_profile_and_refuses_unknown_pins():
    txt = (REPO / "fleet" / "remote" / "tb_oracle.sh").read_text()
    assert "tb_pin.json|swe_pin.json" in txt and "harbor_dataset" in txt and "ref_field" in txt
    assert '-i "terminal-bench/' not in txt
