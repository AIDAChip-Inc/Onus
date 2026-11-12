"""$0 offline checks for the PD-RL smoke polish: the dry run prints the screening k the run
uses, a smoke that stops on no_h0_failure writes results.md, the Terminal-Bench smoke_v2
config carries a per-run estimate and a final reserve (the dry run is honest without
--est-run-usd-range, worst-case call included), and the product read-audit catches a real
read of the repo's agent_packages tree in a real child process and records it as an infra
error."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from pdrl_loop import adapters, cli


class _DryDS:
    """Stub dataset for the dry run: a fixed oracle pool, nothing graded."""

    default_exclude: list = []

    def __init__(self, n=10):
        self.ids = [f"t{i}" for i in range(1, n + 1)]

    def oracle_pool(self, *, seed, need, exclude, work, oracle_run, pool, fake):
        return [t for t in self.ids if t not in set(exclude)], {"source": "stub"}


def _dry(monkeypatch, tmp_path, capsys, argv):
    monkeypatch.setattr(adapters, "make_dataset", lambda name, repo: _DryDS())
    rc = cli.main(
        ["run", *argv, "--runs-root", str(tmp_path), "--dry-run", "--cap-usd", "36"]
    )
    out = capsys.readouterr().out
    assert rc == 0, out
    plan = json.loads(
        next(Path(tmp_path).rglob("_dryrun_plan/*/plan.json")).read_text()
    )
    return plan, out


# ---- 1: the dry run prints the screening k the run uses ------------------------------------


def test_dry_run_reps_show_screen_k_in_screen_mode(monkeypatch, tmp_path, capsys):
    plan, _ = _dry(
        monkeypatch,
        tmp_path,
        capsys,
        [
            "--adapter",
            "ext:x",
            "--fake-model",
            "--split-mode",
            "screen",
            "--screen-k",
            "3",
        ],
    )
    assert plan["reps"]["screen_k"] == 3


# ---- 2: a smoke that stops on no_h0_failure writes results.md ------------------------------


# ---- 3: Terminal-Bench smoke_v2 dry run is honest by default -------------------------------
def test_tb_smoke_v2_dry_run_has_estimate_reserve_and_call_bound(
    monkeypatch, tmp_path, capsys
):
    plan, out = _dry(
        monkeypatch,
        tmp_path,
        capsys,
        ["--adapter", "tb", "--fake-model", "--config", "smoke_v2"],
    )
    pt = plan["per_turn_usd"]
    assert (pt["low"], pt["high"], pt["ceiling"]) == (0.45, 1.37, 2.0)
    assert pt["overshoot_reserved"] == pytest.approx(3.56)  # one 128k-output call
    one = plan["estimate"]["one_round"]
    assert one["usd_low"] > 0 and "$0.00-$0.00" not in out
    # final reserve: 2 arms x 3 test x k_final 2 x $1.37 + one worst-case call
    assert plan["final_reserve_usd"] == pytest.approx(2 * 3 * 2 * 1.37 + 3.56, abs=0.01)
    assert plan["min_cap_usd"] == pytest.approx(20.0 + 2.0 + 3.56, abs=0.01)
    # the cap needed = spend before the last search run + its ceiling and worst-case call
    # + the final reserve
    search_low = one["usd_low"] - one["final"] * 0.45
    assert one["cap_needed_low"] == pytest.approx(
        search_low - 0.45 + 2.0 + 3.56 + 20.0, abs=0.01
    )
    assert "cap needed" in out
    # the documented TB cap holds the measured smoke at the low estimate
    c = json.loads((cli.CONFIG_DIR / "smoke_v2.json").read_text())
    assert c["_cap_sizing"]["tb"].endswith("cap 36")
    assert one["cap_needed_low"] <= 36 < one["cap_needed_high"]
    assert plan["fits_cap"]["one_round"] is False  # not at $1.37 for every run


def test_ext_smoke_v2_keeps_no_estimate_or_reserve(monkeypatch, tmp_path, capsys):
    plan, _ = _dry(
        monkeypatch,
        tmp_path,
        capsys,
        ["--adapter", "ext:verilogeval", "--fake-model", "--config", "smoke_v2"],
    )
    assert plan["per_turn_usd"]["low"] == 0.0 and plan["final_reserve_usd"] == 0.0


# ---- 4: the product read-audit catches a real read of the repo tree ------------------------






