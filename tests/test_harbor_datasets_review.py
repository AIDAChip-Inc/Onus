"""Review round 1 of the SWE-bench Verified support ($0, offline): clean refusal of an unknown
harbor dataset, no Terminal-Bench provision status in a SWE-bench resolve, licence-checked SWE
pools, per-adapter keys without the version, bare ids in the oracle pool, tb_oracle.sh run
against a stub harbor, and verify_tb.sh enforcing the recorded pin."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

from pdrl_loop import cli
from pdrl_loop.adapters.tb import TerminalBench
from pdrl_loop.results import load_tb_pin

REPO = Path(__file__).resolve().parents[1]
BASH = shutil.which("bash")
JQ = shutil.which("jq")
TB_SPEC = load_tb_pin()["spec"]


@pytest.fixture(autouse=True)
def _no_vm_pin_status(tmp_path, monkeypatch):
    monkeypatch.setenv("PDRL_TB_PIN_STATUS", str(tmp_path / "absent.json"))


def test_unknown_harbor_dataset_is_a_clean_refusal():
    adapter, rec, err = cli.resolve_tb(
        "tb:swe-lancer-diamond@all", allow_unpinned=False, fake=False, detected="0.25.0"
    )
    assert rec["pinned"] is False and "unknown harbor dataset" in err
    assert adapter == "tb:swe-lancer-diamond@all"


def test_tb_provision_status_never_reaches_a_swebench_resolve(tmp_path, monkeypatch):
    tb_pin = load_tb_pin()
    status = tmp_path / "status.json"
    status.write_text(
        json.dumps({"spec_accepted": False, "ref": tb_pin["ref"], "use": tb_pin["dataset"]})
    )
    monkeypatch.setenv("PDRL_TB_PIN_STATUS", str(status))
    adapter, rec, err = cli.resolve_tb(
        "tb:swebench-verified", allow_unpinned=False, fake=False, detected="0.25.0"
    )
    assert err is None and rec["pinned_via"] == "spec" and rec["pin_status_file"] is None
    assert adapter == "tb:swebench-verified@1.0"
    # Terminal-Bench still takes the digest-check fallback from the same status file
    adapter, rec, err = cli.resolve_tb("tb", allow_unpinned=False, fake=False, detected="0.25.0")
    assert err is None and rec["pinned_via"] == "digest-check"
    assert adapter == f"tb:{tb_pin['dataset']}"
    _a, _rec, err = cli.resolve_tb(
        "tb:swebench-verified@2.0", allow_unpinned=False, fake=False, detected="0.25.0"
    )
    assert "(swe_pin.json)" in err


def test_swebench_pool_refuses_repos_without_a_recorded_licence():
    ds = TerminalBench("swebench-verified@1.0")
    ds.set_pool(["django__django-15503", "scikit-learn__scikit-learn-25102"])
    with pytest.raises(ValueError, match="pylint-dev__pylint-7080"):
        ds.set_pool(["django__django-15503", "pylint-dev__pylint-7080"])
    with pytest.raises(ValueError, match="not a SWE-bench instance id"):
        ds.set_pool(["fix-git"])
    TerminalBench(TB_SPEC).set_pool(["fix-git"])  # Terminal-Bench has no such check


def test_per_adapter_keys_match_the_spec_without_its_version():
    v = {"tb": "claude-opus-4-8", "tb:swebench-verified": "claude-opus-5-5"}
    assert cli.per_adapter("model", v, "tb:swebench-verified@1.0") == "claude-opus-5-5"
    assert cli.per_adapter("model", v, "tb:swebench-verified") == "claude-opus-5-5"
    assert cli.per_adapter("model", v, f"tb:{TB_SPEC}") == "claude-opus-4-8"


def test_oracle_pool_runs_bare_swebench_ids(tmp_path, monkeypatch):
    import pdrl_loop.adapters.tb as tbmod

    seen = []

    def fake_run(cmd, **_kw):
        seen.append(cmd)
        job = Path(cmd[cmd.index("-o") + 1]) / cmd[cmd.index("--job-name") + 1] / "t"
        job.mkdir(parents=True)
        (job / "result.json").write_text(
            json.dumps({"verifier_result": {"rewards": {"reward": 1.0}}})
        )
        return subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr(tbmod.subprocess, "run", fake_run)
    ds = TerminalBench("swebench-verified@1.0")
    ds.set_pool(["django__django-15503"])
    passed, rec = ds.oracle_pool(seed=1, need=1, exclude=[], work=tmp_path)
    assert passed == ["django__django-15503"] and rec["checked"][0]["passed"] is True
    cmd = seen[0]
    assert cmd[cmd.index("-d") + 1] == "swebench-verified@1.0"
    assert cmd[cmd.index("-i") + 1] == "django__django-15503"


def _oracle_box(tmp: Path, harbor_body: str) -> tuple[dict, Path]:
    """A fake VM home for fleet/remote/tb_oracle.sh: the shipped loop, a stub harbor, box_env."""
    home = tmp / "home"
    (home / "pdrl" / "fleet").mkdir(parents=True)
    shutil.copytree(REPO / "src", home / "pdrl" / "loop")
    shutil.copytree(REPO / "fleet" / "remote", home / "pdrl" / "fleet" / "remote")
    bin_ = tmp / "bin"
    bin_.mkdir()
    (bin_ / "harbor").write_text("#!/bin/bash\n" + harbor_body)
    (bin_ / "docker").write_text("#!/bin/bash\nexit 0\n")
    for f in ("harbor", "docker"):
        (bin_ / f).chmod(0o755)
    (home / "pdrl" / "box_env.sh").write_text(f"export PDRL_PY={os.sys.executable}\n")
    env = {**os.environ, "HOME": str(home), "PATH": f"{bin_}:{os.environ['PATH']}"}
    return env, home / "pdrl" / "fleet" / "remote" / "tb_oracle.sh"


# stub harbor: logs the -i id, writes a trial config with the given git commit and a reward 1
_HARBOR = r"""
o=""; j=""; i=""
while [[ $# -gt 0 ]]; do case "$1" in -o) o="$2"; shift ;; --job-name) j="$2"; shift ;; -i) i="$2"; shift ;; esac; shift; done
echo "$i" >> "$o/../ids.log"
mkdir -p "$o/$j/trial"
echo '{"task": {"path": "datasets/swebench-verified/x", "git_commit_id": "COMMIT"}}' > "$o/$j/trial/config.json"
echo '{"verifier_result": {"rewards": {"reward": 1.0}}}' > "$o/$j/trial/result.json"
"""


@pytest.mark.skipif(BASH is None or JQ is None, reason="bash/jq not installed")
@pytest.mark.parametrize("on_pin", [True, False])
def test_tb_oracle_script_runs_swebench_ids_and_checks_the_commit(tmp_path, on_pin):
    commit = load_tb_pin("swebench-verified")["ref"] if on_pin else "f" * 40
    env, script = _oracle_box(tmp_path, _HARBOR.replace("COMMIT", commit))
    env["PDRL_TB_PIN"] = "swe_pin.json"
    out = tmp_path / "out"
    p = subprocess.run([BASH, str(script), str(out), "django__django-15503"], capture_output=True,
                       text=True, env=env, timeout=120)  # fmt: skip
    assert p.returncode == 0, p.stdout + p.stderr
    assert (out / "ids.log").read_text().split() == ["django__django-15503"]
    row = json.loads((out / "oracle.jsonl").read_text())
    assert row["dataset_spec"] == "swebench-verified@1.0" and row["reward"] == 1.0
    assert row["pin_ok"] is on_pin and row["dataset_ref"] == commit


@pytest.mark.skipif(BASH is None or JQ is None, reason="bash/jq not installed")
def test_tb_oracle_script_fails_fast_on_a_bad_task_id_or_pin_file(tmp_path):
    env, script = _oracle_box(tmp_path, "exit 0\n")
    env["PDRL_TB_PIN"] = "swe_pin.json"
    env["PDRL_TB_SPEC"] = "nosuch-dataset@1"
    p = subprocess.run([BASH, str(script), str(tmp_path / "out"), "x"], capture_output=True,
                       text=True, env=env, timeout=120)  # fmt: skip
    assert p.returncode == 2 and "task-id resolution failed" in p.stderr
    env["PDRL_TB_PIN"] = "other.json"
    p = subprocess.run([BASH, str(script), str(tmp_path / "out"), "x"], capture_output=True,
                       text=True, env=env, timeout=120)  # fmt: skip
    assert p.returncode == 2 and "unknown pin file" in p.stderr


def _verify_with_rows(tmp: Path, rows: list[dict], pool: str) -> subprocess.CompletedProcess:
    """verify_tb.sh with ssh / rsync stubs; rsync plants oracle.jsonl with the given rows."""
    from test_fleet_scripts import _env

    stub = tmp / "stub" / "bin"
    stub.mkdir(parents=True)
    rows_f = tmp / "rows.jsonl"
    rows_f.write_text("".join(json.dumps(r) + "\n" for r in rows))
    (stub / "ssh").write_text("#!/bin/bash\nexit 0\n")
    (stub / "rsync").write_text(
        f'#!/bin/bash\nmkdir -p "${{@: -1}}"; cp {rows_f} "${{@: -1}}/oracle.jsonl"\n'
    )
    for f in ("ssh", "rsync"):
        (stub / f).chmod(0o755)
    env = _env(tmp)
    env["PATH"] = f"{stub}:{env['PATH']}"
    vms = tmp / "store" / "_fleet_state" / "vms"
    vms.mkdir(parents=True)
    (vms / "pdrl-swe.ip").write_text("10.0.0.9\n")
    (vms / "pdrl-swe.json").write_text('{"name":"pdrl-swe","zone":"us-west1-b"}\n')
    return subprocess.run([BASH, str(REPO / "fleet" / "verify_tb.sh"), "pdrl-swe", pool],
                          capture_output=True, text=True, env=env, timeout=60)  # fmt: skip


@pytest.mark.skipif(BASH is None or JQ is None, reason="bash/jq not installed")
def test_verify_tb_enforces_the_pin_and_one_row_per_task(tmp_path):
    ok = {"task": "a", "rc": 0, "reward": 1.0, "pin_ok": True}
    failed_oracle = {"task": "b", "rc": 0, "reward": 0.0, "pin_ok": True}
    p = _verify_with_rows(tmp_path / "1", [ok, failed_oracle], "a,b")
    assert p.returncode == 0, p.stdout + p.stderr
    assert "oracle_failed: b" in p.stdout and "verify_tb: all steps passed" in p.stdout
    p = _verify_with_rows(tmp_path / "2", [ok, {**failed_oracle, "pin_ok": False}], "a,b")
    assert p.returncode == 1 and "pin_ok false: b" in p.stdout
    p = _verify_with_rows(tmp_path / "3", [ok], "a,b")
    assert p.returncode == 1 and "oracle rows 1 != 2 tasks" in p.stdout


def test_shipped_swe_pool_passed_the_oracle_on_the_pinned_commit():
    rows = [
        json.loads(ln)
        for ln in (REPO / "results" / "oracle_2026-11-13" / "oracle_swebench.jsonl")
        .read_text()
        .splitlines()
        if ln.strip()
    ]
    ok = {
        r["task"]
        for r in rows
        if r["rc"] == 0 and r["reward"] == 1.0 and r["pin_ok"] is True
        and r["dataset_ref"] == load_tb_pin("swebench-verified")["ref"]
    }  # fmt: skip
    pool = [
        ln.split("#", 1)[0].strip()
        for ln in (REPO / "src" / "pdrl_loop" / "configs" / "swe_pool_screen.txt")
        .read_text()
        .splitlines()
    ]
    pool = [t for t in pool if t]
    assert len(pool) == 10 and set(pool) <= ok
