"""VerilogEval adapter tests ($0, no model).

* loader enumerates all 156 spec-to-rtl problems and the 10-problem reading slice;
* the agent prompt carries the upstream spec verbatim and NO grader material
  (no RefModule, no testbench, no golden body);
* the upstream log classifier reproduces sv-iv-analyze on synthetic logs;
* the real grader passes the gold on one task and fails a broken candidate
  (needs the pinned clone + iverilog v12; skipped otherwise).

Run from the repo root: ``python -m pytest src/pdrl_bench/verilogeval/tests``.
"""
from __future__ import annotations

from pathlib import Path

import pytest

from pdrl_bench.verilogeval.adapter import (
    GOLD_FAILS_UPSTREAM,
    READING_SLICE,
    SAMPLE_FILE,
    VerilogEvalAdapter,
    classify_log,
    extract_code_from_answer,
    resolve_tools,
    upstream_sample_metrics,
    upstream_sample_text,
)
from pdrl_bench.verilogeval.upstream_metrics import summarize_run

A = VerilogEvalAdapter()
HAVE_CLONE = (A.dataset_dir / "problems.txt").is_file()
try:
    resolve_tools()
    HAVE_IV12 = True
except RuntimeError:
    HAVE_IV12 = False

needs_clone = pytest.mark.skipif(not HAVE_CLONE, reason="pinned upstream clone missing (run the gate once)")
needs_iv12 = pytest.mark.skipif(not (HAVE_CLONE and HAVE_IV12), reason="clone or iverilog v12 missing")


# ---- classifier (pure) ----------------------------------------------------


def test_classify_pass_needs_zero_mismatch_line():
    assert classify_log("Hint: ok\nMismatches: 0 in 120 samples\n", "")[0] == "."
    assert classify_log("Mismatches: 3 in 120 samples\n", "") == ("R", 3)
    assert classify_log("", "") == ("R", 0)  # no mismatch line -> runtime failure


def test_classify_compile_error_and_timeout_beat_mismatch_zero():
    assert classify_log("x.sv:3: syntax error\nMismatches: 0 in 1 samples\n", "")[0] == "S"
    assert classify_log("x.sv:3: error: foo\nMismatches: 0 in 1 samples\n", "")[0] == "C"
    assert classify_log("TIMEOUT\nMismatches: 0 in 1 samples\n", "")[0] == "T"
    assert classify_log("x: error: Unable to bind wire/reg/memory `clk' in `tb'\n", "")[0] == "c"
    assert classify_log("x: error: Unable to bind wire/reg/memory `q' in `tb'\n", "")[0] == "p"


def test_classify_reset_in_sensitivity_is_r():
    assert classify_log("Mismatches: 2 in 9 samples\n", "always @(posedge clk, posedge reset)")[0] == "r"


def test_extract_from_answer_begin_done_and_fence():
    code = "module TopModule(input a, output y); assign y=a; endmodule"
    assert "TopModule" in extract_code_from_answer(f"blah\n[BEGIN]\n{code}\n[DONE]\n")
    assert "TopModule" in extract_code_from_answer(f"Here:\n```verilog\n{code}\n```\n")
    assert extract_code_from_answer("no code here") is None


def test_extract_matches_upstream_fallbacks():
    code = "module TopModule(input a, output y);\n  assign y=a;\nendmodule"
    # bare text (no fences, no markers): from `module TopModule` through `endmodule`
    got = extract_code_from_answer(f"Here it is:\n{code}\nHope that helps.")
    assert got.startswith("module TopModule") and got.rstrip().endswith("endmodule")
    assert "Hope" not in got and "Here it is" not in got
    # upstream takes the FIRST fenced block, even if TopModule is in a later one
    two = f"```bash\niverilog -g2012 x.sv\n```\n```verilog\n{code}\n```\n"
    assert extract_code_from_answer(two) is None
    # a half-delimited response yields an empty sample upstream
    assert extract_code_from_answer(f"[BEGIN]\n{code}\n") is None


def test_upstream_sample_text_is_sv_generate_file_content():
    code = "module TopModule(input a, output y);\n  assign y=a;\nendmodule"
    # [BEGIN]/[DONE]: leading blank line, the code, trailing blank line.
    assert upstream_sample_text(f"x\n[BEGIN]\n{code}\n[DONE]\n") == f"\n{code}\n\n"
    # no markers: upstream's fallback appends its marker comment.
    fb = upstream_sample_text(f"```verilog\n{code}\n```\n")
    assert fb.startswith(f"\n{code}\n") and "// VERILOG-EVAL: response did not use" in fb
    # [BEGIN] without [DONE]: empty sample (two blank lines).
    assert upstream_sample_text(f"[BEGIN]\n{code}\n") == "\n\n"


def test_upstream_sample_metrics_names_and_stages():
    assert upstream_sample_metrics("e")["failure_reason"] == "Explicit Cast Required"
    assert upstream_sample_metrics("e")["failure_stage"] == "compile"
    assert upstream_sample_metrics("R")["failure_stage"] == "runtime"
    assert upstream_sample_metrics("R")["pass@1"] == 0.0


# ---- run summary under upstream names (pure) ---------------------------------


def _att(ref, rep, code, *, err=None, nmis=0, execd=True, **extra):
    return {"task_ref": ref, "passed": code == ".", "error": err,
            "extra": {"rep": rep, "bash_execution_allowed": execd, "workspace_copy": "/x",
                      "grade_detail": {"passfail": code, "num_mismatch": nmis}, **extra}}


def test_summary_matches_sv_iv_analyze_arithmetic():
    planned = [{"task_ref": r, "rep": k} for r in ("ProbA", "ProbB") for k in range(3)]
    atts = [_att("ProbA", 0, "."), _att("ProbA", 1, "R", nmis=3), _att("ProbA", 2, "R", nmis=5),
            _att("ProbB", 0, "."), _att("ProbB", 1, "."),
            _att("ProbB", 2, "?", err="driver: boom")]  # unscored -> '?' not-pass
    s = summarize_run({"run_id": "t", "planned": planned, "attempts": atts})
    rows = {r["problem"]: r for r in s["rows"]}
    assert rows["ProbA"]["codes"] == [".", "R", "R"] and rows["ProbA"]["pass_rate"] == 0.33  # int(33.3)
    assert rows["ProbB"]["codes"] == [".", ".", "?"] and rows["ProbB"]["pass_rate"] == 0.66  # int(66.6)
    assert s["pass_rate"] == 49.5            # summary.txt: mean of truncated percents
    assert s["pass@1"] == round(0.5, 4)      # paper: mean c/n = (1/3 + 2/3) / 2
    # Gini-Simpson: A outcomes {., 3, 5} -> 1 - 3/9; B {., ., ?} -> 1 - 5/9
    assert s["avg_gini_simpson_idx"] == round(((1 - 3 / 9) + (1 - 5 / 9)) / 2, 2)
    assert s["unscored_samples"] == 1 and s["runtime_failures"] == 2
    assert "execution-enabled" in s["protocol_label"] and "Not upstream" in s["protocol_label"]


def test_summary_invalid_attempt_never_counts_as_pass_and_labels_modes():
    planned = [{"task_ref": "ProbA", "rep": 0}, {"task_ref": "ProbB", "rep": 0}]
    atts = [_att("ProbA", 0, ".", invalid=True, invalid_reason="read src/"),
            _att("ProbB", 0, ".", execd=False)]
    s = summarize_run({"planned": planned, "attempts": atts})
    assert s["npass"] == 1 and s["rows"][0]["codes"] == ["?"]
    assert s["invalid"] == [{"task_ref": "ProbA", "rep": 0, "reason": "read src/"}]
    assert "MIXED" in s["protocol_label"]
    v1 = summarize_run({"planned": planned[1:], "attempts": [
        {"task_ref": "ProbB", "error": None, "extra": {"rep": 0, "workspace_copy": "/x",
                                                       "grade_detail": {"passfail": "e"}}}]})
    assert "not recorded" in v1["protocol_label"] and v1["failure_counts"] == {"e (Explicit Cast Required)": 1}
    assert "isolation not recorded" in v1["protocol_label"]


def test_protocol_label_names_isolation_from_the_audit_record():
    planned = [{"task_ref": "ProbA", "rep": 0}, {"task_ref": "ProbB", "rep": 0}]
    caged = {"audit": {"audited": True, "invalid": False, "reasons": []}, "isolation": {"applied": True}}
    s = summarize_run({"planned": planned, "attempts": [
        _att("ProbA", 0, ".", **caged), _att("ProbB", 0, "e", **caged)]})
    assert "execution-enabled" in s["protocol_label"] and "; isolated (" in s["protocol_label"]
    s = summarize_run({"planned": planned, "attempts": [
        _att("ProbA", 0, ".", **caged), _att("ProbB", 0, ".", audit={"audited": False, "invalid": False})]})
    assert "MIXED isolation" in s["protocol_label"]
    # audited but the cage was not applied (runner marks it invalid): never "isolated"
    s = summarize_run({"planned": planned[:1], "attempts": [
        _att("ProbA", 0, ".", audit={"audited": True, "invalid": True}, isolation={"applied": False})]})
    assert "uncaged" in s["protocol_label"] and "isolated (" not in s["protocol_label"]
    s = summarize_run({"planned": planned[:1], "attempts": [
        _att("ProbA", 0, ".", audit={"audited": False, "invalid": False})]})
    assert "uncaged" in s["protocol_label"] and "isolated (" not in s["protocol_label"]


# ---- loader / prompt -------------------------------------------------------


@needs_clone
def test_loader_counts():
    assert len(A.load({})) == 156
    sl = A.load({"slice": "reading"})
    assert [t.ref for t in sl] == READING_SLICE and len(sl) == 10
    assert not set(READING_SLICE) & set(GOLD_FAILS_UPSTREAM)
    assert len(A.load({"limit": 3})) == 3


@needs_clone
def test_prompt_is_verbatim_spec_and_leaks_no_grader_material():
    for t in A.load({}):
        spec = (A.dataset_dir / f"{t.ref}_prompt.txt").read_text().strip()
        p = A.build_prompt(t)
        assert p.startswith(spec), t.ref
        assert "RefModule" not in p and "stimulus_gen" not in p and "Mismatches" not in p, t.ref
        ref_body = Path(t.meta["ref_sv"]).read_text()
        # The golden implementation body (after the port list) must not appear.
        body = ref_body.split(");", 1)[-1].replace("endmodule", "").strip()
        if len(body) > 40:
            assert body not in p, t.ref
        assert SAMPLE_FILE in p
        assert A.starter_files(t) == {}


# ---- real grader -----------------------------------------------------------


def _seed(tmp: Path, files: dict[str, str]) -> Path:
    for k, v in files.items():
        (tmp / k).write_text(v)
    return tmp


@needs_iv12
def test_gold_passes_one_task(tmp_path):
    t = A.load({"task_refs": ["Prob024_hadd"]})[0]
    g = A.grade(t, _seed(tmp_path, A.oracle_files(t)), "")
    assert g.error is None and g.passed and g.detail["passfail"] == "."


@needs_iv12
def test_broken_candidate_fails(tmp_path):
    t = A.load({"task_refs": ["Prob024_hadd"]})[0]
    # Right interface, wrong function (sum should be a^b) -> functional mismatch.
    broken = ("module TopModule(input a, input b, output sum, output cout);\n"
              "  assign sum = a | b;\n  assign cout = a & b;\nendmodule\n")
    g = A.grade(t, _seed(tmp_path, {SAMPLE_FILE: broken}), "")
    assert g.error is None and not g.passed and g.detail["passfail"] == "R"


@needs_iv12
def test_missing_file_falls_back_to_answer_then_fails(tmp_path):
    t = A.load({"task_refs": ["Prob024_hadd"]})[0]
    gold = A.oracle_files(t)[SAMPLE_FILE]
    g = A.grade(t, tmp_path, f"[BEGIN]\n{gold}\n[DONE]")
    assert g.passed and g.detail["sample_source"] == "answer"
    empty = tmp_path / "empty"
    empty.mkdir()
    # Upstream compiles whatever it extracted, so a code-free answer gets
    # upstream's own failure code (here a syntax error), never a harness-only "?".
    g2 = A.grade(t, empty, "sorry, no code")
    assert not g2.passed and g2.error is None and g2.detail["sample_source"] == "answer"
    assert g2.detail["passfail"] == "S" and g2.detail["sample_defines_TopModule"] is False
    assert g2.detail["upstream_metrics"]["failure_stage"] == "compile"


@needs_iv12
def test_answer_sample_graded_like_upstream_even_without_literal_module_topmodule(tmp_path):
    """Upstream compiles the extracted text as-is; a `module  TopModule` (two
    spaces) defines TopModule and passes upstream, so it must pass here too."""
    t = A.load({"task_refs": ["Prob024_hadd"]})[0]
    gold = A.oracle_files(t)[SAMPLE_FILE].replace("module TopModule", "module  TopModule", 1)
    g = A.grade(t, tmp_path, f"[BEGIN]\n{gold}\n[DONE]")
    assert g.error is None and g.passed and g.detail["sample_source"] == "answer"


@needs_iv12
def test_grade_carries_upstream_named_metrics(tmp_path):
    t = A.load({"task_refs": ["Prob024_hadd"]})[0]
    g = A.grade(t, _seed(tmp_path, A.oracle_files(t)), "")
    um = g.detail["upstream_metrics"]
    assert um == {"metric": "pass@1", "npass": 1, "nsamples": 1, "pass_rate": 1.0, "pass@1": 1.0,
                  "passfail": ".", "failure_reason": "No Mismatches", "failure_stage": "pass"}


@needs_iv12
def test_grade_independent_of_run_path(tmp_path):
    """Run paths are user-chosen (--run-id); a path holding a classifier keyword
    ("error", "TIMEOUT") must not change the verdict -- the gold still passes."""
    t = A.load({"task_refs": ["Prob104_mt2015_muxdff"]})[0]
    ws = tmp_path / "run-error-TIMEOUT" / "workspace"
    ws.mkdir(parents=True)
    g = A.grade(t, _seed(ws, A.oracle_files(t)), "")
    assert g.error is None and g.passed and g.detail["passfail"] == "."
