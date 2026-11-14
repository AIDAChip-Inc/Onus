"""$0 offline checks of the full PD-RL method on SWE-bench Verified (``tb:swebench-verified``):
the jury's grader evidence from the hidden test run, issue-rewrite fail-first variants (guards,
oracle on the variant dir, ``harbor run -p``), controls from the SWE pool, the pinned
``functional_swebench`` config + prereg, and a fake end-to-end run of that config. No harbor,
no Docker, no model."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from pdrl_loop import cli, evidence
from pdrl_loop.adapters import swe_full
from pdrl_loop.adapters import tb as tbmod
from pdrl_loop.adapters.tb import HarborRunner, TerminalBench
from pdrl_loop.cost import CostGuard
from pdrl_loop.full_loop import fm_tasks, functional_counts, functional_split
from pdrl_loop.harness import Harness

REPO = Path(__file__).resolve().parents[1]
CFG = REPO / "src" / "pdrl_loop" / "configs" / "functional_swebench.json"
POOL = [
    ln.split("#")[0].strip()
    for ln in (REPO / "src/pdrl_loop/configs/swe_pool_screen.txt").read_text().splitlines()
    if ln.split("#")[0].strip()
]
BASH = shutil.which("bash")

ISSUE = (
    "Coroutine passed to the first middleware's process_response() instead of HttpResponse.\n"
    "Like the title says, using ASGI (+ uvicorn in my case), the first middleware (according to "
    "the list in settings.py) receives a coroutine as its response parameter, while all other "
    "middlewares down the line receive a django.http.response.HttpResponse object.\n"
)
DJANGO_OUT = """Ran 487 tests
======================================================================
FAIL: test_coroutine (deprecation.test_middleware_mixin.MiddlewareMixinTests) (middleware='CacheMiddleware')
----------------------------------------------------------------------
Traceback (most recent call last):
  File "/testbed/tests/deprecation/test_middleware_mixin.py", line 85, in test_coroutine
    self.assertIs(asyncio.iscoroutinefunction(middleware_instance), True)
AssertionError: False is not True

======================================================================
FAILED (failures=1)
"""
PYTEST_OUT = """\x1b[1m=================================== FAILURES ===================================\x1b[0m
______________________ test_cds_grammar_fail[km/s.Mpc-1] _______________________
    def test_cds_grammar_fail(string):
>       with pytest.raises(ValueError):
E       Failed: DID NOT RAISE <class 'ValueError'>
astropy/units/tests/test_format.py:178: Failed
=========================== short test summary info ============================
FAILED astropy/units/tests/test_format.py::test_cds_grammar_fail[km/s.Mpc-1]
"""


@pytest.fixture(autouse=True)
def _no_vm_pin_status(tmp_path, monkeypatch):
    monkeypatch.setenv("PDRL_TB_PIN_STATUS", str(tmp_path / "absent.json"))


def _verifier(job: Path, inst: str, f2p_fail, p2p_fail, stdout: str, f2p_ok=()) -> None:
    v = job / f"{inst}__abc" / "verifier"
    v.mkdir(parents=True)
    (v / "report.json").write_text(json.dumps({inst: {
        "patch_successfully_applied": True, "resolved": not (f2p_fail or p2p_fail),
        "tests_status": {"FAIL_TO_PASS": {"success": list(f2p_ok), "failure": list(f2p_fail)},
                         "PASS_TO_PASS": {"success": ["a"], "failure": list(p2p_fail)}}}}))  # fmt: skip
    (v / "test-stdout.txt").write_text(stdout)


def _task_dir(root: Path, inst: str, text: str = ISSUE) -> Path:
    d = root / inst
    (d / "tests").mkdir(parents=True)
    (d / "solution").mkdir()
    (d / "instruction.md").write_text(text)
    (d / "tests" / "config.json").write_text(json.dumps({
        "instance_id": inst,
        "FAIL_TO_PASS": json.dumps(["test_coroutine (deprecation.test_middleware_mixin.MiddlewareMixinTests)"]),
        "PASS_TO_PASS": json.dumps(["test_passing_explicit_none (deprecation.test_middleware_mixin.T)"]),
    }))  # fmt: skip
    (d / "solution" / "solve.sh").write_text(
        "+++ b/django/utils/deprecation.py\n+        self._async_check()\n"
        "+        if asyncio.iscoroutinefunction(self.get_response):\n"
    )
    return d


# ---- 1. grader evidence ---------------------------------------------------------------------
def test_grade_detail_django_failing_hidden_test_and_traceback(tmp_path):
    _verifier(tmp_path, "django__django-13344",
              ["test_coroutine (deprecation.test_middleware_mixin.MiddlewareMixinTests)"], [], DJANGO_OUT)  # fmt: skip
    d = swe_full.grade_detail(tmp_path)
    assert d["failing_hidden_test_ids"] == ["test_coroutine (deprecation.test_middleware_mixin.MiddlewareMixinTests)"]
    tail = d["traceback_tails"]["test_coroutine (deprecation.test_middleware_mixin.MiddlewareMixinTests)"]
    assert "AssertionError: False is not True" in tail and "test_middleware_mixin.py" in tail
    text = swe_full.render_evidence(d)
    assert "resolved: False" in text and "failing hidden tests:" in text and "AssertionError" in text


def test_grade_detail_pytest_block_with_dotted_parameters(tmp_path):
    name = "astropy/units/tests/test_format.py::test_cds_grammar_fail[km/s.Mpc-1]"
    _verifier(tmp_path, "astropy__astropy-14369", [], [name], PYTEST_OUT)
    d = swe_full.grade_detail(tmp_path)
    assert d["broken_existing_test_ids"] == [name] and d["n_failing_hidden_tests"] == 0
    assert "DID NOT RAISE" in d["traceback_tails"][name]
    assert "existing tests now failing:" in swe_full.render_evidence(d)


def test_grade_detail_none_without_a_report_and_log_tail_without_blocks(tmp_path):
    assert swe_full.grade_detail(tmp_path) is None
    _verifier(tmp_path, "x__y-1", ["t1"], [], "some crash\nImportError: nope\n")
    d = swe_full.grade_detail(tmp_path)
    assert d["traceback_tails"] == {} and "ImportError: nope" in d["log_tail"]


def test_leak_check_keeps_traceback_tails_but_not_repository_test_ids(tmp_path):
    from pdrl_loop.transcript import grade_snippets

    name = "test_passing_explicit_none (deprecation.test_middleware_mixin.MiddlewareMixinTests)"
    _verifier(tmp_path, "django__django-13344", [], [name], DJANGO_OUT.replace(
        "test_coroutine (deprecation.test_middleware_mixin.MiddlewareMixinTests)", name).replace(
        "test_coroutine", "test_passing_explicit_none"))  # fmt: skip
    snips = grade_snippets(swe_full.grade_detail(tmp_path))
    # the agent's own `runtests.py -v` prints "<id> ... ok": an id is not grader output
    assert not any(name in s for s in snips)
    assert any("AssertionError: False is not True" in s for s in snips)


def test_evidence_for_a_swe_run_goes_through_the_dataset_renderer(tmp_path):
    ds = TerminalBench("swebench-verified@1.0")
    _verifier(tmp_path, "d__d-1", ["test_coroutine (m.C)"], [], DJANGO_OUT)
    rec = {"grade_detail": swe_full.grade_detail(tmp_path), "grade_error": None}
    assert "test_coroutine (m.C)" in evidence.for_run(ds, rec)
    tb = TerminalBench("terminal-bench/terminal-bench-2-1")
    assert evidence.for_run(tb, {"grade_detail": {"log_tail": "boom"}}).startswith("log_tail")


def _runner(tmp: Path, ds: TerminalBench) -> HarborRunner:
    cfg = {"run_ceiling_usd": 2.0, "max_turns": 60, "model": "claude-opus-5-5", "effort": "high",
           "claude_cli_version": "2.1.280", "max_output_tokens": 64000, "max_thinking_tokens": None,
           "route": "direct", "stage_routes": {}, "work_root": str(tmp / "w"), "timeout_s": 10}  # fmt: skip
    return HarborRunner(ds, tmp / "o", CostGuard(50, tmp / "l.jsonl"), cfg)


def test_harbor_run_records_the_hidden_test_detail_for_swe_only(tmp_path, monkeypatch):
    h = Harness.create(tmp_path / "H0", system_prompt="", name="H0", start_harness={})

    def fake_run(cmd, **kw):
        job = Path(cmd[cmd.index("-o") + 1]) / cmd[cmd.index("--job-name") + 1]
        _verifier(job, "django__django-13344", ["test_coroutine (m.C)"], [], DJANGO_OUT)
        (job / "django__django-13344__abc" / "result.json").write_text(
            json.dumps({"verifier_result": {"rewards": {"reward": 0.0}}, "agent_result": {"cost_usd": 0.2}}))
        return subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr(tbmod.subprocess, "run", fake_run)
    rec = _runner(tmp_path, TerminalBench("swebench-verified@1.0")).run(
        "django__django-13344", h, stage="search", arm="A", rep=0)
    assert not rec["passed"] and rec["grade_detail"]["failing_hidden_test_ids"] == ["test_coroutine (m.C)"]
    tb = _runner(tmp_path / "tb", TerminalBench("terminal-bench/terminal-bench-2-1"))
    assert "grade_detail" not in tb.run("fix-git", h, stage="search", arm="A", rep=0)


# ---- 2. variants ----------------------------------------------------------------------------
def _ds(tmp_path, monkeypatch, fake=False) -> TerminalBench:
    tasks = tmp_path / "tasks"
    for t in POOL:
        _task_dir(tasks, t)
    monkeypatch.setenv("PDRL_SWE_TASKS_DIR", str(tasks))
    ds = TerminalBench("swebench-verified@1.0")
    ds.set_pool(POOL)
    ds._fake = fake
    return ds


GOOD = ("Using ASGI, the outermost middleware sees an awaitable where every other middleware gets a "
        "finished response object. I expected all middlewares to get the same kind of object; I have "
        "not looked at the code.")  # fmt: skip


def test_variant_guards(tmp_path, monkeypatch):
    ds = _ds(tmp_path, monkeypatch)
    src = "django__django-13344"
    root = tmp_path / "staged"
    assert ds.materialize_variant(src, {"instruction": "too short"}, root, "F1v1")["ok"] is False
    leak = GOOD + " The check test_coroutine must pass."
    assert "hidden test" in ds.materialize_variant(src, {"instruction": leak}, root, "F1v2")["why"]
    gold = GOOD + "\nif asyncio.iscoroutinefunction(self.get_response):"
    assert "gold patch" in ds.materialize_variant(src, {"instruction": gold}, root, "F1v3")["why"]
    assert ds.materialize_variant(src, {"instruction": GOOD * 40}, root, "F1v4")["ok"] is False
    ok = ds.materialize_variant(src, {"title": "terse", "instruction": GOOD}, root, "F1v5")
    assert ok["ok"] and ok["ref"] == f"{src}~F1v5" and ok["n_hidden_test_names_checked"] == 2
    vdir = Path(ok["dir"])
    assert (vdir / "instruction.md").read_text().strip() == GOOD
    assert (vdir / "tests" / "config.json").is_file() and (vdir / "solution" / "solve.sh").is_file()
    assert ds.variant_distinct(src, ok["ref"])["distinct"] is True
    near = ISSUE.replace("instead of", "rather than")
    cp = ds.materialize_variant(src, {"instruction": near}, root, "F1v6")
    assert ds.variant_distinct(src, cp["ref"])["distinct"] is False
    # a variant runs from its own dir; its task id and controls resolve to the source instance
    assert ds.task_id(ok["ref"]) == src
    assert ds.control_features(ok["ref"])["family"] == "django/django"
    h = Harness.create(tmp_path / "H0", system_prompt="", name="H0", start_harness={})
    cmd = _runner(tmp_path, ds).build_cmd(ok["ref"], h, job="j", jobs=tmp_path, route="direct")
    assert cmd[2:4] == ["-p", str(vdir)] and "-d" not in cmd and "-i" not in cmd
    ds.unregister_variant(ok["ref"])
    assert ds.variant(ok["ref"]) is None


def test_variant_refused_without_hidden_test_names_to_check(tmp_path, monkeypatch):
    ds = _ds(tmp_path, monkeypatch)
    (tmp_path / "tasks" / "django__django-13344" / "tests" / "config.json").unlink()
    r = ds.materialize_variant("django__django-13344", {"instruction": GOOD}, tmp_path / "s", "F1v1")
    assert r["ok"] is False and "no hidden test names" in r["why"]


def test_variant_refused_without_gold_patch_lines_to_check(tmp_path, monkeypatch):
    ds = _ds(tmp_path, monkeypatch)
    (tmp_path / "tasks" / "django__django-13344" / "solution" / "solve.sh").write_text("echo nothing\n")
    r = ds.materialize_variant("django__django-13344", {"instruction": GOOD}, tmp_path / "s", "F1v1")
    assert r["ok"] is False and "no gold-patch lines" in r["why"]


def test_short_hidden_test_name_is_refused_by_word_and_scrubbed_from_findings(tmp_path, monkeypatch):
    ds = _ds(tmp_path, monkeypatch)
    cfgp = tmp_path / "tasks" / "django__django-13344" / "tests" / "config.json"
    cfgp.write_text(json.dumps({"FAIL_TO_PASS": ["test_ab (m.C)"], "PASS_TO_PASS": []}))
    r = ds.materialize_variant("django__django-13344", {"instruction": GOOD + " see test_ab."},
                               tmp_path / "s", "F1v1")  # fmt: skip
    assert r["ok"] is False and "hidden test" in r["why"]
    assert "test_ab" in evidence.terms(["- test_ab (m.C)"])


def test_variant_family_failure_is_a_recorded_no_fixture(tmp_path):
    from pdrl_loop import staging

    class DS:
        def variant_family(self, ref):
            raise OSError("git clone failed")

    rec = staging.synthesize(None, DS(), {"finding_id": "F1"}, "t", tmp_path, n=4)
    assert "variant family unavailable: OSError: git clone failed" in rec["no_fixture"]
    assert rec["variants"] == []


def test_variant_family_never_carries_tests_or_the_gold_patch(tmp_path, monkeypatch):
    ds = _ds(tmp_path, monkeypatch)
    fam = ds.variant_family("django__django-13344")
    blob = json.dumps(fam)
    assert fam["issue_text"] == ISSUE and "not a new task" in fam["variant_kind"]
    assert "test_coroutine" not in blob and "get_response" not in blob
    assert TerminalBench("terminal-bench/terminal-bench-2-1").variant_family("fix-git") is None


def test_variant_oracle_runs_the_gold_patch_on_the_variant_dir(tmp_path, monkeypatch):
    ds = _ds(tmp_path, monkeypatch)
    v = ds.materialize_variant("django__django-13344", {"instruction": GOOD}, tmp_path / "s", "F1v1")
    seen = []

    def fake_run(cmd, **kw):
        seen.append(cmd)
        job = Path(cmd[cmd.index("-o") + 1]) / cmd[cmd.index("--job-name") + 1] / "t"
        job.mkdir(parents=True)
        (job / "result.json").write_text(json.dumps({"verifier_result": {"rewards": {"reward": 1.0}}}))
        return subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr(tbmod.subprocess, "run", fake_run)
    oc = ds.oracle_check(v["ref"], tmp_path / "oracle")
    assert oc["passed"] and seen[0][2:4] == ["-p", v["dir"]] and "oracle" in seen[0]


# ---- 3. controls, config, prereg ------------------------------------------------------------
def test_functional_swebench_config_is_pinned_and_disjoint():
    c = json.loads(CFG.read_text())
    pre = REPO / c["prereg_path"]
    assert hashlib.sha256(pre.read_bytes()).hexdigest() == c["prereg_sha256"]
    fm = c["full_method"]
    tasks = fm_tasks(c)
    assert tasks == ["django__django-13344", "scikit-learn__scikit-learn-25102", "astropy__astropy-14369"]
    cal, ctl = fm["calibration"]["tasks"], fm["controls"]["expect_candidates"]
    assert ctl == ["django__django-15503", "django__django-15957", "pytest-dev__pytest-6197"]
    assert not (set(tasks) & set(cal)) and not (set(tasks) & set(ctl)) and not (set(cal) & set(ctl))
    assert set(tasks) | set(cal) | set(ctl) == set(POOL)
    by = c["prior_h0"]["tb:swebench-verified"]["by_task"]
    for t in tasks:  # searched tasks both pass and fail in the screen
        assert 0 < by[t]["passes"] < by[t]["n"]
    k = fm["calibration"]["k"]
    n_fail = sum(k for t in cal if by[t]["passes"] == 0)
    n_pass = sum(k for t in cal if by[t]["passes"] == by[t]["n"])
    assert n_fail >= fm["calibration"]["min_fail"] and n_pass >= fm["calibration"]["min_pass"]
    for p in [VARIANT_TEXT for VARIANT_TEXT in ("issue text rewritten", "not a new task")]:
        assert p in pre.read_text()


def test_functional_split_draws_the_registered_controls(tmp_path, monkeypatch):
    c = json.loads(CFG.read_text())
    ds = _ds(tmp_path, monkeypatch)
    by = c["prior_h0"]["tb:swebench-verified"]["by_task"]
    fm = c["full_method"]
    sp = functional_split(ds, POOL, fm_tasks(c), by, fm["calibration"]["tasks"], 3,
                          fm["controls"]["expect_candidates"])  # fmt: skip
    assert sp["split"]["search"] == sp["split"]["test"] == fm_tasks(c)
    cnt = functional_counts({**c, "k_search": 4}, n_cal=4, n_ctrl_cand=3)["expected"]["agent_runs"]
    assert cnt["search (H0 / incumbent on the task)"] == 2 * 4 * 3
    assert cnt["final (H0 vs H-PD on the task)"] == 2 * 5 * 3


def test_cli_allows_the_full_method_on_swebench_only(tmp_path, capsys):
    rc = cli.main(["run", "--adapter", "tb", "--full-method", '{"task": "x"}', "--no-search-from-h0-fails",
                   "--cap-usd", "1", "--dry-run", "--runs-root", str(tmp_path)])  # fmt: skip
    assert rc == 2 and "tb:swebench-verified" in capsys.readouterr().err


@pytest.mark.skipif(BASH is None, reason="bash not installed")
def test_entry_script_runs_the_swebench_functional_config(tmp_path):
    env = {**os.environ, "PDRL_PY_LOCAL": sys.executable, "PDRL_STORE": str(tmp_path)}
    env.pop("PDRL_MACHINE_TYPE", None)
    p = subprocess.run(
        [BASH, str(REPO / "scripts/run_experiment.sh"), "swebench", "functional", "--cap", "360",
         "--yes-spend", "--print-only", "--task-list", str(REPO / "src/pdrl_loop/configs/swe_pool_screen.txt")],
        capture_output=True, text=True, env=env, cwd=REPO, timeout=120,
    )  # fmt: skip
    assert p.returncode == 0, p.stderr
    launch = next(ln for ln in p.stdout.splitlines() if "launch_run.sh" in ln)
    assert "--config functional_swebench --cap-usd 360" in launch
    vm = next(ln for ln in p.stdout.splitlines() if "create_vm.sh" in ln)
    assert "n2-standard-16" in vm and "PDRL_ORACLE_PARALLEL=6" in p.stdout


@pytest.mark.skipif(BASH is None, reason="bash not installed")
def test_dry_run_of_the_swebench_functional_config(tmp_path):
    env = {**os.environ, "PDRL_PY_LOCAL": sys.executable, "PDRL_STORE": str(tmp_path)}
    p = subprocess.run(
        [BASH, str(REPO / "scripts/run_experiment.sh"), "swebench", "plan", "--for", "functional",
         "--task-list", str(REPO / "src/pdrl_loop/configs/swe_pool_screen.txt")],
        capture_output=True, text=True, env=env, cwd=REPO, timeout=300,
    )  # fmt: skip
    assert p.returncode == 0, p.stdout + p.stderr
    assert "functional (3 tasks)" in p.stdout and "parallel 6" in p.stdout
    assert "django__django-15503 (django/django" in p.stdout


# ---- 4. end to end, fake model --------------------------------------------------------------
def test_functional_swebench_end_to_end_fake(tmp_path, monkeypatch):
    tasks = tmp_path / "tasks"
    for t in POOL:
        _task_dir(tasks, t)
    monkeypatch.setenv("PDRL_SWE_TASKS_DIR", str(tasks))
    # the registered config, with more calibration reps so the fake runner's coin flips give the
    # seats enough passed and failed runs to calibrate on (the prereg pins the real k)
    c = json.loads(CFG.read_text())
    c["full_method"]["calibration"]["k"] = 4
    for k in ("prereg_path", "prereg_sha256"):
        c.pop(k)
    cfg = tmp_path / "functional_swebench_test.json"
    cfg.write_text(json.dumps(c))
    rc = cli.main(["run", "--adapter", "tb:swebench-verified", "--config", str(cfg),
                   "--fake-model", "--cap-usd", "1000", "--runs-root", str(tmp_path / "runs"),
                   "--task-pool", ",".join(POOL)])  # fmt: skip
    assert rc == 0
    out = next(p for p in (tmp_path / "runs").iterdir() if p.is_dir() and not p.name.startswith("_"))
    res = json.loads((out / "results.json").read_text())
    assert res.get("halted") in (None, "") or "budget" in str(res.get("halted")), res.get("halted")
    split = json.loads((out / "split.json").read_text())
    assert split["split"]["search"] == fm_tasks(json.loads(CFG.read_text()))
    prompts = list((out / "jury").rglob("prompt.txt"))
    assert prompts and any(evidence.HEADER in p.read_text() for p in prompts)
    staged = list((out / "staged").glob("*.json"))
    assert staged
    variants = [v for p in staged for v in (json.loads(p.read_text()).get("variants") or [])
                if isinstance(v, dict) and v.get("ref")]  # fmt: skip
    assert variants and all("~" in v["ref"] and Path(v["dir"]).is_dir() for v in variants)
    runs = [json.loads(ln) for ln in (out / "runs.jsonl").read_text().splitlines() if ln.strip()]
    assert any(r["stage"].startswith("screen_") and "~" in r["task"] for r in runs)  # fail-first
    assert any("~" in r["task"] and r["stage"] == "dispose" for r in runs)  # A/B on variants
    assert {r["task"] for r in runs if r["stage"] == "final"} == set(fm_tasks(c))
