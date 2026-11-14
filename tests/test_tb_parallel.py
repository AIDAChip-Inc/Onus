"""$0 offline checks for parallel tries on the harbor runner (Terminal-Bench / SWE-bench Verified):
the runners are parallel-safe, every try gets its own job dir, the host bound (CPU / RAM / Docker
disk per try) caps the loop's parallel with an event, overlapping harbor tries keep the cost
guard hard, and the entry script sizes the VM and gates the launch on the concurrent oracle
check. No harbor, no Docker, no model."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

from pdrl_loop.adapters import tb as tbmod
from pdrl_loop.adapters.tb import FakeTBRunner, HarborRunner, TerminalBench, host_try_slots
from pdrl_loop.cost import CostGuard
from pdrl_loop.harness import Harness
from pdrl_loop.loop import Loop
from pdrl_loop.tracking import Tracker
from pdrl_loop.util import read_jsonl

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "tests"))
from test_parallel_tries import FULL, _ParStub  # noqa: E402

from pdrl_loop.tests.selftest_v2 import _cfg  # noqa: E402

BASH = shutil.which("bash")


@pytest.fixture(autouse=True)
def _no_vm_pin_status(tmp_path, monkeypatch):
    monkeypatch.setenv("PDRL_TB_PIN_STATUS", str(tmp_path / "absent.json"))


def test_harbor_runners_are_parallel_safe():
    assert HarborRunner.parallel_safe is True and FakeTBRunner.parallel_safe is True


@pytest.mark.parametrize(
    "cpus,mem,disk,want",
    [
        (16, 64.0, 190.0, 8),  # n2-standard-16, 200 GB disk: CPU-bound
        (8, 32.0, 90.0, 4),  # n2-standard-8, 100 GB disk
        (32, 128.0, 40.0, 2),  # disk-bound
        (16, 16.0, 500.0, 2),  # RAM-bound (16 - 4 reserved) // 6
        (1, 2.0, 1.0, 1),  # never below 1
    ],
)
def test_host_try_slots(cpus, mem, disk, want):
    assert host_try_slots(cpus, mem, disk) == want


def _harbor_runner(tmp: Path, cap: float = 50.0) -> HarborRunner:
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
    return HarborRunner(
        TerminalBench("swebench-verified@1.0"), tmp / "o", CostGuard(cap, tmp / "l.jsonl"), cfg
    )


def test_overlapping_harbor_tries_get_their_own_jobs_and_keep_the_cap(tmp_path, monkeypatch):
    """Four tries of the same (stage, arm, task, rep) in the same second: four job dirs, and
    the ledger never holds more than the cap (each reserves ceiling + one call bound)."""
    r = _harbor_runner(tmp_path, cap=50.0)
    h = Harness.create(tmp_path / "H0", system_prompt="", name="H0", start_harness={})
    jobs, lock, active, peak = [], threading.Lock(), [0], [0]

    def fake_run(cmd, **kw):
        job = cmd[cmd.index("--job-name") + 1]
        with lock:
            jobs.append(job)
            active[0] += 1
            peak[0] = max(peak[0], active[0])
        time.sleep(0.05)
        with lock:
            active[0] -= 1
        d = Path(cmd[cmd.index("-o") + 1]) / job / "trial"
        d.mkdir(parents=True)
        (d / "result.json").write_text(
            json.dumps({"verifier_result": {"rewards": {"reward": 1.0}},
                        "agent_result": {"cost_usd": 0.5}})  # fmt: skip
        )
        return subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr(tbmod.subprocess, "run", fake_run)
    monkeypatch.setattr(tbmod.time, "time", lambda: 1_700_000_000.0)
    recs: list = []
    ts = [
        threading.Thread(target=lambda: recs.append(
            r.run("django__django-13344", h, stage="search", arm="A", rep=0)))  # fmt: skip
        for _ in range(4)
    ]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    assert len(set(jobs)) == 4 and peak[0] > 1
    assert all(x["passed"] and x["cost_usd"] == 0.5 for x in recs)
    assert r.guard.spent == pytest.approx(2.0) and not r.guard.open
    spent, open_, top = 0.0, {}, 0.0
    for ev in read_jsonl(tmp_path / "l.jsonl"):
        if ev["event"] == "reserve":
            open_[ev["rid"]] = ev["max_usd"]
        elif ev["event"] == "settle":
            open_.pop(ev["rid"])
            spent += ev["actual_usd"]
        top = max(top, spent + sum(open_.values()))
    assert top <= 50.0


def test_overlapping_tries_refused_past_the_cap(tmp_path, monkeypatch):
    """A cap that holds one try's reservation: of two overlapping tries, one is refused before
    harbor starts (no paid call), whatever the timing."""
    from pdrl_loop.cost import CapExceeded, call_bound_usd

    one = 2.0 + call_bound_usd("claude-opus-5-5", 64000)
    r = _harbor_runner(tmp_path, cap=one * 1.5)
    h = Harness.create(tmp_path / "H0", system_prompt="", name="H0", start_harness={})
    gate, started = threading.Event(), []

    def fake_run(cmd, **kw):
        started.append(cmd)
        gate.wait(5)
        return subprocess.CompletedProcess(cmd, 1, "", "boom")

    monkeypatch.setattr(tbmod.subprocess, "run", fake_run)
    errs: list = []

    def go(rep):
        try:
            r.run("django__django-13344", h, stage="search", arm="A", rep=rep)
        except CapExceeded as e:
            errs.append(e)
            gate.set()

    ts = [threading.Thread(target=go, args=(i,)) for i in range(2)]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    assert len(started) == 1 and len(errs) == 1


class _Capped(_ParStub):
    def __init__(self, slots, **kw):
        super().__init__(**kw)
        self.slots = slots

    def runner(self, *, fake, out, guard, cfg):
        r = super().runner(fake=fake, out=out, guard=guard, cfg=cfg)
        type(r).max_parallel = lambda _self: self.slots
        return r


def test_loop_clamps_parallel_to_the_host_slots(tmp_path):
    ds = _Capped(2)
    out = tmp_path / "run"
    lp = Loop(ds, _cfg(out, **{**FULL, "parallel": 6, "cap_usd": 50.0}),
              tracker=Tracker(out, "stub-1-abcdef0", echo_markers=False))
    assert lp.parallel == 2
    res = lp.run()
    assert res["status"] == "complete" and ds.peak <= 2
    ev = [e for e in read_jsonl(out / "events.jsonl") if e.get("phase") == "parallel"]
    assert ev and ev[0]["status"] == "clamped" and ev[0]["parallel"] == 2
    assert ev[0]["parallel_requested"] == 6


def test_loop_keeps_parallel_within_the_host_slots(tmp_path):
    out = tmp_path / "run"
    lp = Loop(_Capped(8), _cfg(out, **{**FULL, "parallel": 4}))
    assert lp.parallel == 4


@pytest.mark.skipif(BASH is None, reason="bash not installed")
def test_entry_script_sizes_the_tb_vm_and_gates_parallel_on_the_oracle_check(tmp_path):
    env = {**os.environ, "PDRL_PY_LOCAL": sys.executable, "PDRL_STORE": str(tmp_path)}
    env.pop("PDRL_MACHINE_TYPE", None)
    pool = REPO / "src" / "pdrl_loop" / "configs" / "swe_pool_screen.txt"

    def out(*extra):
        p = subprocess.run(
            [BASH, str(REPO / "scripts" / "run_experiment.sh"), "swebench", "screen", "--cap", "40",
             "--yes-spend", "--print-only", "--task-list", str(pool), *extra],
            capture_output=True, text=True, env=env, cwd=REPO, timeout=120,
        )  # fmt: skip
        assert p.returncode == 0, p.stderr
        return p.stdout

    serial = out()
    vm = next(ln for ln in serial.splitlines() if "create_vm.sh" in ln)
    assert "n2-standard-8" in vm and vm.rstrip().endswith(" 100")
    assert "PDRL_ORACLE_PARALLEL=1" in serial
    par = out("--", "--parallel", "4")
    vm = next(ln for ln in par.splitlines() if "create_vm.sh" in ln)
    assert "n2-standard-16" in vm and vm.rstrip().endswith(" 200")
    assert "PDRL_ORACLE_PARALLEL=4" in par
    gate = (REPO / "scripts" / "run_experiment.sh").read_text()
    assert 'grep -q "^tb_parallel n=$PAR all_passed=true" "$VERIFY_LOG"' in gate


@pytest.mark.skipif(BASH is None, reason="bash not installed")
def test_verify_tb_fails_without_a_passing_parallel_oracle_line(tmp_path):
    from test_fleet_scripts import _env

    stub = tmp_path / "stub" / "bin"
    stub.mkdir(parents=True)
    (stub / "ssh").write_text(
        '#!/bin/bash\nprintf "%s\\n" "${@: -1}" >> "$STUB_LOG"\n'
        'case "${@: -1}" in *tb_oracle.sh*) echo "tb_parallel n=3 all_passed=false passed=2 task=t";; esac\nexit 0\n'
    )
    (stub / "rsync").write_text("#!/bin/bash\nexit 0\n")
    for f in ("ssh", "rsync"):
        (stub / f).chmod(0o755)
    env = _env(tmp_path)
    env.update(PATH=f"{stub}:{env['PATH']}", STUB_LOG=str(tmp_path / "ssh.log"),
               PDRL_TB_PIN="swe_pin.json", PDRL_ORACLE_PARALLEL="3")  # fmt: skip
    vms = tmp_path / "store" / "_fleet_state" / "vms"
    vms.mkdir(parents=True)
    (vms / "pdrl-swe.ip").write_text("10.0.0.9\n")
    (vms / "pdrl-swe.json").write_text('{"name":"pdrl-swe","zone":"us-west1-b"}\n')
    p = subprocess.run([BASH, str(REPO / "fleet" / "verify_tb.sh"), "pdrl-swe", "t"],
                       capture_output=True, text=True, env=env, timeout=60)  # fmt: skip
    assert "PDRL_ORACLE_PARALLEL=3 PDRL_TB_PIN=swe_pin.json" in (tmp_path / "ssh.log").read_text()
    assert p.returncode == 1 and "tb_parallel: tb_parallel n=3 all_passed=false" in p.stdout
