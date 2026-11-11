"""RTLLM adapter tests ($0, no model, no DB).

Need the upstream clone at the pin in ``$EXT_BENCH_ROOT/src/rtllm`` (``--oracle``
or a dry run creates it); skipped otherwise. Each test names the property it
guards:
* the loader sees all 50 RTLLM-2 designs in the 4 classes and the reading slice
  resolves to 10 designs spanning all classes;
* the agent prompt is the verbatim spec + the output-file line and carries no
  reference RTL / testbench content, and no file is seeded;
* the grader passes the designer reference (Icarus path and a Verilator
  override) and fails a wrong design and a missing file;
* the upstream pass rule is the bare "Pass"/"pass" substring;
* an X-blind upstream testbench is flagged: an empty-body (floating-output)
  design passes it, faithfully to upstream, and the grade says so;
* upstream rubric alignment: the task set is auto_run.py's 50-design list, the
  verdict uses upstream's 8 s sim watchdog, only the fixed path ``<design>.v``
  is graded, every grade carries auto_run.py's syntax_success / func_success,
  and ``upstream_summary`` reproduces cal_atk's pass@k (and its +1 denominator
  as ``auto_run_printed``) and the any-of-n totals.
Run from the repo root: ``python -m pytest src/pdrl_bench/rtllm/tests``.
"""
from __future__ import annotations

import ast
import re
import shutil
import subprocess

import pytest

from pdrl_bench.rtllm import PINNED_COMMIT, READING_SLICE, WEAK_TESTBENCHES, make_adapter
from pdrl_bench.rtllm import adapter as adapter_mod
from pdrl_bench.rtllm.adapter import (
    CATEGORIES,
    UPSTREAM_SIM_TIMEOUT_S,
    X_BLIND_TESTBENCHES,
    default_repo_dir,
    pass_at_k,
    upstream_pass_rule,
    upstream_summary,
)

REPO = default_repo_dir()


def _at_pin() -> bool:
    if not (REPO / ".git").exists():
        return False
    try:
        head = subprocess.run(["git", "-C", str(REPO), "rev-parse", "HEAD"],
                              capture_output=True, text=True, timeout=30).stdout.strip()
    except subprocess.TimeoutExpired:
        return False  # a hung git (lock, stale mount) means "not at the pin": tests skip
    return head == PINNED_COMMIT


needs_upstream = pytest.mark.skipif(not _at_pin(), reason="RTLLM clone at the pin not present")
needs_iverilog = pytest.mark.skipif(shutil.which("iverilog") is None, reason="iverilog missing")
needs_verilator = pytest.mark.skipif(shutil.which("verilator") is None, reason="verilator missing")


@pytest.fixture(scope="module")
def adapter():
    return make_adapter()


@pytest.fixture(scope="module")
def tasks(adapter):
    return {t.ref: t for t in adapter.all_tasks()}


def test_pass_rule_is_upstream_substring():
    assert upstream_pass_rule("===========Your Design Passed===========\n")
    assert upstream_pass_rule("all tests pass")
    assert not upstream_pass_rule("=========== Test completed with 3/8 failures ===========")
    assert not upstream_pass_rule("===========Error===========")


@needs_upstream
def test_loader_counts_and_slice(adapter, tasks):
    assert len(tasks) == 50
    assert {t.meta["category"] for t in tasks.values()} == set(CATEGORIES)
    sl = adapter.load({"slice": "reading"})
    assert [t.ref for t in sl] == list(READING_SLICE) and len(sl) == 10
    assert {t.meta["category"] for t in sl} == set(CATEGORIES)
    assert not set(READING_SLICE) & set(WEAK_TESTBENCHES)
    assert [t.ref for t in adapter.load({"limit": 3})] == [t.ref for t in adapter.all_tasks()[:3]]
    with pytest.raises(KeyError):
        adapter.load({"task_refs": ["no_such_design"]})


@needs_upstream
def test_prompt_is_verbatim_spec_without_solution(adapter, tasks):
    for ref, t in tasks.items():
        d = REPO / t.meta["dir"]
        spec = (d / "design_description.txt").read_text(errors="replace")
        prompt = adapter.build_prompt(t)
        assert prompt.startswith(spec.rstrip()), ref
        assert f"`{ref}.v`" in prompt
        assert adapter.starter_files(t) == {}
        assert "endmodule" not in prompt and "verified_" not in prompt, ref
        # No distinctive line of the reference RTL or the testbench leaks in.
        for src in [*d.glob("verified_*.v"), d / "testbench.v"]:
            for line in src.read_text(errors="replace").splitlines():
                line = line.strip()
                if len(line) >= 40 and not line.startswith("//") and line not in spec:
                    assert line not in prompt, (ref, src.name, line)


def _grade(adapter, task, files, tmp_path):
    ws = tmp_path / task.ref
    ws.mkdir()
    for name, content in files.items():
        (ws / name).write_text(content if isinstance(content, str) else content.decode())
    return adapter.grade(task, ws, "")


@needs_upstream
@needs_iverilog
def test_gold_passes_icarus_and_wrong_design_fails(adapter, tasks, tmp_path):
    t = tasks["adder_8bit"]
    gold = adapter.oracle_files(t)
    g = _grade(adapter, t, gold, tmp_path)
    assert g.passed and g.error is None and g.detail["simulator"].startswith("icarus"), g.detail
    wrong = {"adder_8bit.v": "module adder_8bit(input [7:0] a, input [7:0] b, input cin,"
                             " output [7:0] sum, output cout);\n"
                             "  assign {cout, sum} = a - b;\nendmodule\n"}
    (tmp_path / "w").mkdir()
    g2 = _grade(adapter, t, wrong, tmp_path / "w")
    assert not g2.passed and g2.detail["syntax_success"], g2.detail
    (tmp_path / "m").mkdir()
    g3 = _grade(adapter, t, {"other.v": "module x; endmodule\n"}, tmp_path / "m")
    assert not g3.passed and g3.detail["file_found"] is False


@needs_upstream
@needs_iverilog
def test_x_blind_testbench_is_flagged(adapter, tasks, tmp_path):
    # Ports only, no body: every output floats. The upstream checks are X-blind,
    # so this passes (as it would under VCS); the grade must flag it.
    stub = ("module sequence_detector(input clk, input rst_n, input data_in,"
            " output sequence_detected);\nendmodule\n")
    g = _grade(adapter, tasks["sequence_detector"], {"sequence_detector.v": stub}, tmp_path)
    assert g.passed and g.detail["x_blind_upstream_testbench"], g.detail
    # ... and the strict 4-state recheck exposes it, while the gold passes it.
    assert g.detail["strict_4state_recheck"]["checks_patched"] == 3, g.detail
    assert g.detail["strict_4state_recheck"]["passed"] is False, g.detail
    (tmp_path / "o").mkdir()
    go = _grade(adapter, tasks["sequence_detector"],
                adapter.oracle_files(tasks["sequence_detector"]), tmp_path / "o")
    assert go.passed and go.detail["strict_4state_recheck"]["passed"] is True, go.detail
    assert "sequence_detector" in X_BLIND_TESTBENCHES
    (tmp_path / "g").mkdir()
    g2 = _grade(adapter, tasks["adder_8bit"], adapter.oracle_files(tasks["adder_8bit"]),
                tmp_path / "g")
    assert g2.detail["x_blind_upstream_testbench"] is False


@needs_upstream
@needs_iverilog
def test_oracle_renames_verified_top(adapter, tasks):
    text = adapter.oracle_files(tasks["accu"])["accu.v"]
    assert "module accu" in text and "module verified_accu" not in text


@needs_upstream
@needs_verilator
def test_gold_passes_on_verilator_override(adapter, tasks, tmp_path):
    t = tasks["clkgenerator"]
    g = _grade(adapter, t, adapter.oracle_files(t), tmp_path)
    assert g.passed and g.detail["simulator"].startswith("verilator"), g.detail




# ---- upstream rubric alignment --------------------------------------------


@needs_upstream
def test_task_set_is_auto_run_design_list(tasks):
    src = (REPO / "auto_run.py").read_text()
    m = re.search(r"^design_name\s*=\s*(\[.*?\])", src, re.S | re.M)
    assert m, "auto_run.py design_name list not found"
    assert set(tasks) == set(ast.literal_eval(m.group(1)))
    assert "timeout=8" in src and UPSTREAM_SIM_TIMEOUT_S == 8.0


@needs_upstream
@needs_iverilog
def test_gold_grade_carries_upstream_metrics(adapter, tasks, tmp_path):
    g = _grade(adapter, tasks["adder_8bit"], adapter.oracle_files(tasks["adder_8bit"]), tmp_path)
    um = g.detail["upstream_metrics"]
    assert g.passed and um["syntax_success"] == 1 and um["func_success"] == 1 and um["n_samples"] == 1
    assert g.detail["sim_timeout_upstream_s"] == 8.0 and g.detail["func_success_extended_timeout"]


@needs_upstream
@needs_iverilog
def test_upstream_sim_watchdog_is_the_verdict_bound(adapter, tasks, tmp_path, monkeypatch):
    # A sim that outlives upstream's watchdog fails even though it prints the
    # pass banner within the (diagnostic) hard window.
    monkeypatch.setattr(adapter_mod, "UPSTREAM_SIM_TIMEOUT_S", 0.0)
    g = _grade(adapter, tasks["adder_8bit"], adapter.oracle_files(tasks["adder_8bit"]), tmp_path)
    assert not g.passed and g.detail["sim_timed_out"] and g.detail["syntax_success"], g.detail
    assert g.detail["func_success_extended_timeout"] is True
    assert g.detail["upstream_metrics"]["func_success"] == 0


@needs_upstream
@needs_iverilog
def test_only_the_fixed_path_is_graded(adapter, tasks, tmp_path):
    t = tasks["adder_8bit"]
    ws = tmp_path / "ws"
    (ws / "rtl").mkdir(parents=True)
    (ws / "rtl" / "adder_8bit.v").write_text(adapter.oracle_files(t)["adder_8bit.v"])
    g = adapter.grade(t, ws, "")
    assert not g.passed and g.detail["file_found"] is False
    assert g.detail["nested_candidates"] == ["rtl/adder_8bit.v"]
    assert g.detail["upstream_metrics"] == {**g.detail["upstream_metrics"],
                                            "syntax_success": 0, "func_success": 0}


def _res(ref, syn, func, **extra):
    return {"task_ref": ref, "passed": bool(func),
            "extra": {"grade_detail": {"syntax_success": syn, "func_success": func,
                                       "upstream_metrics": {"syntax_success": int(syn),
                                                            "func_success": int(func)}},
                      **extra}}


def test_pass_at_k_is_cal_atk_term():
    assert pass_at_k(5, 2, 1) == pytest.approx(0.4)
    assert pass_at_k(5, 1, 5) == 1.0 and pass_at_k(5, 0, 5) == 0.0
    assert pass_at_k(1, 1, 1) == 1.0
    with pytest.raises(ValueError):
        pass_at_k(1, 1, 5)


def test_upstream_summary_matches_auto_run():
    # A: 5/5 syntax, 2/5 func; B: 3/5 syntax, 0/5 func (n = 5 samples each).
    rs = ([_res("A", 1, f) for f in (1, 1, 0, 0, 0)]
          + [_res("B", s, 0) for s in (1, 1, 1, 0, 0)]
          + [_res("C", 1, 1, invalid=True)])
    s = upstream_summary([r for r in rs if r["task_ref"] != "C"])
    assert s["n_designs"] == 2 and s["n_invalid_counted_as_fail"] == 0
    assert s["syntax_pass@1"] == pytest.approx(0.8) and s["func_pass@1"] == pytest.approx(0.2)
    assert s["syntax_pass@5"] == 1.0 and s["func_pass@5"] == 0.5
    # auto_run.py cal_atk appends an extra 0 term -> divides by N + 1.
    assert s["auto_run_printed"]["func_pass@1"] == pytest.approx(0.4 / 3, abs=1e-6)
    assert s["auto_run_printed"]["syntax_pass@1"] == pytest.approx(1.6 / 3, abs=1e-6)
    assert s["total_syntax_success"] == "2/2" and s["total_func_success"] == "1/2"
    assert s["paper_headline_pass@5_available"] is True
    one = upstream_summary([_res("A", 1, 1), _res("B", 0, 0)])
    assert one["func_pass@1"] == 0.5 and "func_pass@5" not in one
    assert one["paper_headline_pass@5_available"] is False


def test_upstream_summary_counts_invalid_as_failed_sample():
    """An audit-invalid attempt stays in the denominator as a failure (syntax 0,
    func 0), matching the runner's pass_rate; it never shrinks N (panel 2026-10-14)."""
    s = upstream_summary([_res("A", 1, 1), _res("B", 1, 1, invalid=True)])
    assert s["n_designs"] == 2 and s["n_invalid_counted_as_fail"] == 1
    assert s["func_pass@1"] == 0.5 and s["syntax_pass@1"] == 0.5
    assert s["total_func_success"] == "1/2"
    # An audit-level invalid flag counts the same way.
    s2 = upstream_summary([_res("A", 1, 1, audit={"invalid": True})])
    assert s2["func_pass@1"] == 0.0 and s2["n_invalid_counted_as_fail"] == 1
    # Stopped turns (wall clock / spend ceiling) are graded on what they left; reported.
    s3 = upstream_summary([_res("A", 1, 1, timed_out=True), _res("B", 1, 0, ceiling_hit=True)])
    assert s3["n_stopped_turns"] == 2 and s3["n_stopped_turns_func_pass"] == 1


@needs_upstream
@needs_iverilog
def test_grade_cage_blocks_include_of_upstream_reference(adapter, tasks, tmp_path, monkeypatch):
    """Grading runs outside the agent's cage, so a candidate that `include`s the
    upstream reference would pass by reading gold with the harness's rights. The
    grade cage (panel 2026-10-14) denies EXT_BENCH_ROOT except the grade dir."""
    t = tasks["multi_8bit"]
    ref = sorted(adapter._design_dir(t).glob("verified_*.v"))[0]
    cand = {"multi_8bit.v": f'`include "{ref}"\n'}
    if not adapter_mod._grade_cage_available():
        pytest.skip("sandbox-exec unavailable")
    g = _grade(adapter, t, cand, tmp_path)
    assert g.detail["grade_caged"] is True and g.detail["design_includes"] == [str(ref)]
    assert not g.passed and g.detail["syntax_success"] is False, g.detail
    # Control: the same candidate uncaged reads the reference and passes -- the hole is real.
    monkeypatch.setattr(adapter_mod, "_grade_cage_available", lambda: False)
    (tmp_path / "u").mkdir()
    gu = _grade(adapter, t, cand, tmp_path / "u")
    assert gu.passed and gu.detail["grade_caged"] is False, gu.detail
    # The reference itself still passes inside the cage (cage does not break grading).
    monkeypatch.undo()
    (tmp_path / "o").mkdir()
    go = _grade(adapter, t, adapter.oracle_files(t), tmp_path / "o")
    assert go.passed and go.detail["grade_caged"] is True, go.detail


@needs_upstream
@needs_iverilog
def test_symlinked_candidate_is_refused(adapter, tasks, tmp_path):
    """A candidate that is a symlink (e.g. aliasing a protected reference) is never
    followed by the out-of-cage grader: refused and counted as a failed sample."""
    t = tasks["multi_8bit"]
    ref = sorted(adapter._design_dir(t).glob("verified_*.v"))[0]
    ws = tmp_path / "ws"
    ws.mkdir()
    (ws / "multi_8bit.v").symlink_to(ref)
    g = adapter.grade(t, ws, "")
    assert not g.passed and g.detail["candidate_rejected"], g.detail
    assert g.detail["upstream_metrics"]["syntax_success"] == 0
