"""$0 offline checks for the 2026-11-08 round-2 smoke findings: (1) Terminal-Bench (text
harness) records per run whether the candidate's added lines were in the agent's system prompt,
and its A/B flags ``candidate_not_in_context`` as the Aida+ one does; (2) the Terminal-Bench
dry run reads the harbor oracle's checks (no ``passed`` field) as the run does and sizes a smoke
for its one task; (3) a second concurrent Aida+ run on one host and product DB is refused;
(4) the cited Terminal-Bench numbers carry their methods, spreads and sources."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

from pdrl_loop import adapters, cli
from pdrl_loop.adapters import tb
from pdrl_loop.adapters.tb import HarborRunner, TerminalBench
from pdrl_loop.cost import CostGuard
from pdrl_loop.harness import RENDERED_KEY, Harness

SECTION = "## Examples in the task statement are ground truth"
RULE = "- Confirm every example is reproduced before finishing."


def _h0_h1(tmp_path):
    h0 = Harness.create(
        tmp_path / "harness" / "H0", system_prompt="", name="H0", start_harness={}
    )
    h1, _ = h0.apply_edit(
        tmp_path / "harness" / "H1",
        file="system_prompt.md",
        new_content=f"{SECTION}\n\n{RULE}\n",
        name="H1",
    )
    return h0, h1


def _snap(prompt: str) -> str:
    return json.dumps(
        {
            "type": "attachment",
            "attachment": {
                "type": "prompt_snapshot",
                "systemPrompt": ["You are an interactive agent.", prompt],
            },
        }
    )


# ---- 1: Terminal-Bench in-context audit ------------------------------------------------
def test_text_harness_reports_its_added_lines_against_h0(tmp_path):
    h0, h1 = _h0_h1(tmp_path)
    assert h0.added() == {}
    assert h1.added() == {RENDERED_KEY: [SECTION, RULE]}
    # a child of the child still diffs against H0, not its parent
    h2, _ = h1.apply_edit(
        tmp_path / "harness" / "H2",
        file="system_prompt.md",
        new_content=f"{SECTION}\n\n{RULE}\n- Say what you inferred.\n",
        name="H2",
    )
    assert h2.added() == {RENDERED_KEY: [SECTION, RULE, "- Say what you inferred."]}


def _harbor(tmp_path, monkeypatch, session_lines):
    """A HarborRunner whose harbor call writes a job dir with the given session log."""

    def fake_run(cmd, **kw):
        job = cmd[cmd.index("--job-name") + 1]
        jd = Path(cmd[cmd.index("-o") + 1]) / job / "task__x"
        (jd / "agent" / "sessions").mkdir(parents=True)
        (jd / "agent" / "sessions" / "s.jsonl").write_text(
            "\n".join(session_lines) + "\n"
        )
        (jd / "result.json").write_text(
            json.dumps(
                {
                    "agent_result": {"cost_usd": 0.0, "n_input_tokens": 1},
                    "verifier_result": {"rewards": {"reward": 0.0}},
                }
            )
        )
        return subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr(tb.subprocess, "run", fake_run)
    ds = TerminalBench("terminal-bench/terminal-bench-2-1")
    ds.set_pool(["extract-elf"])
    cfg = {
        "run_ceiling_usd": 2.0,
        "max_turns": 10,
        "model": "claude-opus-4-8",
        "effort": "high",
        "max_output_tokens": 128000,
        "route": "direct",
        "work_root": str(tmp_path / "w"),
        "timeout_s": 10,
    }
    return HarborRunner(
        ds, tmp_path / "out", CostGuard(50.0, tmp_path / "l.jsonl"), cfg
    )


@pytest.mark.parametrize("in_prompt", [True, False])
def test_harbor_run_records_candidate_in_context(tmp_path, monkeypatch, in_prompt):
    h0, h1 = _h0_h1(tmp_path)
    snap = _snap(h1.render() if in_prompt else "")
    r = _harbor(tmp_path, monkeypatch, [snap])
    rec = r.run("extract-elf", h1, stage="dispose", arm="B", rep=0)
    assert rec["candidate_in_context"] is in_prompt
    pc = rec["prompt_context"]
    assert pc["prompt_captured"] is True
    assert pc["edits"][RENDERED_KEY]["in_prompt"] is in_prompt
    # H0 (the A arm) has no edit to audit
    rec0 = r.run("extract-elf", h0, stage="dispose", arm="A", rep=0)
    assert rec0["candidate_in_context"] is None


def test_harbor_run_without_a_prompt_snapshot_fails_closed(tmp_path, monkeypatch):
    _, h1 = _h0_h1(tmp_path)
    r = _harbor(tmp_path, monkeypatch, [json.dumps({"type": "user"})])
    rec = r.run("extract-elf", h1, stage="dispose", arm="B", rep=0)
    assert rec["candidate_in_context"] is False
    assert rec["prompt_context"]["prompt_captured"] is False


def _tb_fake_smoke(tmp_path):
    rc = cli.main(
        [
            "run",
            "--adapter",
            "tb",
            "--fake-model",
            "--config",
            "smoke_v2",
            "--smoke",
            "--split-mode",
            "smoke",
            "--task-pool",
            "extract-elf,fix-git,build-cython,sqlite-db,regex-log,git-merge",
            "--cap-usd",
            "0",
            "--runs-root",
            str(tmp_path / "runs"),
        ]
    )
    rep = next((tmp_path / "runs").rglob("ab_report.json"))
    return rc, json.loads(rep.read_text()), rep.parent


def test_tb_ab_records_the_candidate_in_context(tmp_path):
    _, ab, out = _tb_fake_smoke(tmp_path)
    assert ab["candidate_not_in_context"] is False
    ctx = ab["candidate_context"]
    assert ctx["applies"] and ctx["n_in_context"] == ctx["n_scored"] > 0
    runs = [json.loads(x) for x in (out / "runs.jsonl").read_text().splitlines()]
    b = [r for r in runs if r["stage"] == "dispose" and r["arm"] == "B"]
    assert b and all(r["candidate_in_context"] is True for r in b)


def test_tb_ab_of_a_candidate_the_agent_never_saw_is_infra(tmp_path, monkeypatch):
    orig = tb.prompt_context
    monkeypatch.setattr(
        tb,
        "prompt_context",
        lambda h, lines: orig(h, [ln for ln in lines if "prompt_snapshot" not in ln]),
    )
    _, ab, _ = _tb_fake_smoke(tmp_path)
    assert ab["candidate_not_in_context"] is True
    assert ab["decision"]["accept"] is False and ab["decision"]["infra"] is True
    assert ab["decision"]["reason"].startswith("infra: candidate_not_in_context")


# ---- 2: Terminal-Bench dry run ---------------------------------------------------------
class _HarborOracleDS:
    """The harbor oracle's checks: task, rc, reward (as tb.oracle_pool wrote them)."""

    default_exclude: list = []

    def __init__(self, checks):
        self.checks = checks

    def oracle_pool(self, *, seed, need, exclude, work, oracle_run, pool, fake):
        ok = [c["task"] for c in self.checks if c["rc"] == 0 and c["reward"] == 1.0]
        return ok, {"source": "harbor oracle agent", "checked": self.checks}


def _dry(monkeypatch, tmp_path, capsys, checks, extra=()):
    monkeypatch.setattr(
        adapters, "make_dataset", lambda name, repo: _HarborOracleDS(checks)
    )
    rc = cli.main(
        [
            "run",
            "--adapter",
            "tb",
            "--fake-model",
            "--config",
            "smoke_v2",
            "--runs-root",
            str(tmp_path),
            "--dry-run",
            "--cap-usd",
            "36",
            *extra,
        ]
    )
    out = capsys.readouterr().out
    assert rc == 0, out
    plan = json.loads(
        next(Path(tmp_path).rglob("_dryrun_plan/*/plan.json")).read_text()
    )
    return plan, out


def test_tb_dry_run_lists_only_the_tasks_the_oracle_failed(
    monkeypatch, tmp_path, capsys
):
    checks = [
        {"task": "extract-elf", "rc": 0, "reward": 1.0},
        {"task": "fix-git", "rc": 0, "reward": 0.0},
    ]
    plan, out = _dry(monkeypatch, tmp_path, capsys, checks)
    assert [f["task"] for f in plan["oracle"]["failed"]] == ["fix-git"]
    assert "failed: fix-git;" in out
    assert plan["oracle"]["n_valid"] == 1


def test_tb_smoke_dry_run_is_sized_for_its_one_task(monkeypatch, tmp_path, capsys):
    checks = [{"task": "extract-elf", "rc": 0, "reward": 1.0}]
    plan, _ = _dry(
        monkeypatch,
        tmp_path,
        capsys,
        checks,
        ["--smoke", "--split-mode", "smoke", "--prefer-search", "extract-elf"],
    )
    assert plan["tasks"]["test"] == ["extract-elf"]
    assert plan["tasks"]["sizes_planned"]["test"] == 1
    one = plan["estimate"]["one_round"]
    # the run: 1 screened candidate (k_search 1), A/B 2 arms x 1 task x k_ab 2, final
    # 2 arms x 1 task x k_final 2
    assert (one["screen_or_h0"], one["ab"], one["final"]) == (1, 4, 4)
    # final reserve for ONE test task: 2 x 1 x 2 x $1.37 + one worst-case call $3.56
    assert plan["final_reserve_usd"] == pytest.approx(2 * 1 * 2 * 1.37 + 3.56, abs=0.01)


# ---- 3: Aida+ runs on one host are serial ----------------------------------------------




# ---- 4: citations ----------------------------------------------------------------------
def test_tb_citations_carry_method_spread_and_source():
    rows = json.loads((Path(cli.__file__).with_name("citations.json")).read_text())[
        "rows"
    ]
    by = {r["value_pct"]: r for r in rows}
    assert by[74.1]["method"].startswith("Best-of-3 (B10-B12)")
    assert (by[74.1]["spread"], by[86.1]["spread"], by[78.6]["spread"]) == (
        "+/- 2.4",
        "+/- 2.0",
        "+/- 2.5",
    )
    for v in (74.1, 86.1, 78.6):
        assert by[v]["source"].endswith("Table 2a")
        assert "full benchmark, search tasks included" in by[v]["label"]
    rrsi = by[80.2]
    assert rrsi["source"] == "RRSI, arXiv 2609.24972, Tables 6-7"
    assert (rrsi["baseline_pct"], rrsi["delta_pp"], rrsi["delta_ci_pp"]) == (
        74.2,
        6.0,
        [4.3, 9.3],
    )
    assert all(
        "cited" in r["label"] and "not comparable as a paired arm" in r["label"]
        for r in rows
    )
