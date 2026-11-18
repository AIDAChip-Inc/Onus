"""RTLV adapter tests ($0, no model). Each test names the property it guards:

* the four tasks load, two per kind, and every task is complete (preflight);
* nothing from a task's ``hidden/`` tree is seeded into the agent's workspace or quoted in
  its prompt, and the tasks dir is a declared protected path that the macOS cage's deny
  regexes also cover;
* the task text carries no internal provenance markers;
* with Icarus Verilog present: the reference solution passes each grader, the starter files
  alone fail, a wrong design fails, a vacuous testbench and an always-failing testbench
  fail, and the grader evidence never names a seeded defect.
Run from the repo root: ``python -m pytest src/pdrl_bench/rtlv/tests``.
"""
from __future__ import annotations

import re
import shutil

import pytest

from pdrl_bench.ext_common.isolation import default_deny_regexes
from pdrl_bench.ext_common.workspace_driver import seed_files
from pdrl_bench.rtlv import TASKS_DIR, make_adapter
from pdrl_bench.rtlv.adapter import _code

needs_iverilog = pytest.mark.skipif(
    shutil.which("iverilog") is None or shutil.which("vvp") is None, reason="iverilog/vvp missing")

AD = make_adapter()
TASKS = {t.ref: t for t in AD.load({})}
RTL = sorted(r for r, t in TASKS.items() if t.meta["kind"] == "rtl")
TB = sorted(r for r, t in TASKS.items() if t.meta["kind"] == "tb")


def _grade(tmp_path, task, files):
    wd = tmp_path / "ws"
    wd.mkdir()
    seed_files(wd, files)
    return AD.grade(task, wd, "")


def test_loads_four_complete_tasks():
    AD.preflight()
    assert AD.license_id
    assert len(RTL) == 2 and len(TB) == 2
    assert {t.category for t in TASKS.values()} == {"rtl", "tb"}
    assert [t.ref for t in AD.load({"task_refs": [TB[0]]})] == [TB[0]]
    assert len(AD.load({"limit": 1})) == 1
    with pytest.raises(KeyError):
        AD.load({"task_refs": ["nope"]})


def _lines(text: str) -> set[str]:
    return {ln.strip() for ln in text.splitlines() if len(ln.strip()) >= 40}


@pytest.mark.parametrize("ref", sorted(TASKS))
def test_hidden_material_never_reaches_the_agent(ref):
    t = TASKS[ref]
    starter = AD.starter_files(t)
    assert starter and all(not p.startswith(("hidden", "/", "..")) for p in starter)
    for d in t.meta["deliverables"]:
        if t.meta["kind"] == "tb":
            assert d not in starter  # the testbench is the agent's to write
    seen = _lines("\n".join(starter.values()) + "\n" + AD.build_prompt(t))
    grader = AD.grader_files(t)
    assert grader
    if t.meta["kind"] == "rtl":
        # the skeleton is a port list with no logic; the grader testbench is unseen
        for d in t.meta["deliverables"]:
            assert "TODO" in starter[d] and "always" not in starter[d] and "assign" not in starter[d]
        for path, text in grader.items():
            assert not (_lines(text) & seen), f"{path}: grader text is visible to the agent"
    else:
        # a mutant is the given RTL with a seeded defect: its code (comments aside) differs;
        # the reference testbench is unseen
        given = _code(starter[f"rtl/{t.meta['dut']}"]).split()
        for path, text in grader.items():
            assert _code(text).split() != given, f"{path}: the mutant is identical to the given RTL"
        ref_tb = AD.oracle_files(t)["tb/tb_top.sv"]
        assert len(_lines(ref_tb) & seen) <= 2  # at most an instantiation line in common


def test_tasks_dir_is_protected_and_cage_denied():
    assert TASKS_DIR in AD.protected_paths()
    assert any(re.search(rx, str(TASKS_DIR)) for rx in default_deny_regexes())


def test_no_internal_provenance_markers():
    banned = re.compile(r"aida|agent[_ ]package|run_eda|golden|fixture|/U" + r"sers/|/home/", re.I)
    for p in sorted(TASKS_DIR.rglob("*")):
        if p.is_file():
            for n, ln in enumerate(p.read_text().splitlines(), 1):
                assert not banned.search(ln), f"{p.relative_to(TASKS_DIR)}:{n}"


@needs_iverilog
@pytest.mark.parametrize("ref", sorted(TASKS))
def test_reference_passes_and_starter_fails(tmp_path, ref):
    t = TASKS[ref]
    g = _grade(tmp_path, t, {**AD.starter_files(t), **AD.oracle_files(t)})
    assert g.passed and g.error is None and g.score == 1.0, g.detail
    (tmp_path / "b").mkdir()
    g = _grade(tmp_path / "b", t, AD.starter_files(t))
    assert not g.passed and g.error is None and g.score == 0.0


@needs_iverilog
@pytest.mark.parametrize("ref", RTL)
def test_wrong_design_fails(tmp_path, ref):
    t = TASKS[ref]
    files = {**AD.starter_files(t), **AD.oracle_files(t)}
    top = t.meta["deliverables"][0]
    # break the reference: outputs stuck (drop every non-blocking assignment of a 1)
    files[top] = files[top].replace("<= 1'b1;", "<= 1'b0;")
    g = _grade(tmp_path, t, files)
    assert not g.passed and g.detail["stage"] == "sim" and g.detail["sim_tail"]
    (tmp_path / "b").mkdir()
    files[top] = "module broken(\n"
    g = _grade(tmp_path / "b", t, files)
    assert not g.passed and g.detail["stage"] == "compile"


@needs_iverilog
@pytest.mark.parametrize("ref", TB)
def test_weak_testbenches_fail(tmp_path, ref):
    t = TASKS[ref]
    vacuous = 'module tb_top; initial begin $display("TEST PASSED"); $finish; end endmodule\n'
    g = _grade(tmp_path, t, {**AD.starter_files(t), "tb/tb_top.sv": vacuous})
    assert not g.passed and g.detail["stage"] == "variants"
    assert g.detail["checks"]["passes_on_reference"] is True
    assert 0.0 < g.score < 1.0
    # the evidence counts missed variants; it never names or describes a seeded defect
    names = [n for n, _ in AD._mutants(t)]
    assert not any(n in repr(g.detail) for n in names)
    always = 'module tb_top; initial begin $display("TEST FAILED"); $fatal(1, "x"); end endmodule\n'
    (tmp_path / "b").mkdir()
    g = _grade(tmp_path / "b", t, {**AD.starter_files(t), "tb/tb_top.sv": always})
    assert not g.passed and g.score == 0.0 and g.detail["stage"] == "reference"


def test_variant_is_the_same_task_restated():
    """Full method: a variant keeps the source task's files, deliverable and grader; a
    statement that drops a path or the pass / fail strings, or is a copy, is refused."""
    t = TASKS[TB[0]]
    fam = AD.variant_family(t)
    assert fam["deliverables"] == t.meta["deliverables"] and "hidden" not in repr(fam)
    assert "instruction" in AD.variant_spec_help(t)
    text = ("Please restate: " + t.prompt)[:3900]
    res = AD.materialize_variant(t, {"title": "x", "instruction": text}, None, "f1v1")
    assert res["ok"] and res["record"]["ref"] == f"{t.ref}__f1v1"
    v = res["task"]
    assert v.meta["variant_of"] == t.ref and v.category == t.category
    assert AD.starter_files(v) == AD.starter_files(t) and AD.oracle_files(v) == AD.oracle_files(t)
    assert AD.variant_task(res["record"]).prompt == v.prompt
    assert AD.variant_distinct(t, v)["distinct"]
    assert not AD.variant_distinct(t, AD.variant_task({**res["record"], "instruction": t.prompt}))["distinct"]
    assert not AD.materialize_variant(t, {"instruction": "too short"}, None, "a")["ok"]
    no_path = text.replace("tb/tb_top.sv", "the testbench file")
    assert not AD.materialize_variant(t, {"instruction": no_path}, None, "b")["ok"]
    no_marks = text.replace("TEST FAILED", "a failure line")
    assert not AD.materialize_variant(t, {"instruction": no_marks}, None, "c")["ok"]


@needs_iverilog
@pytest.mark.parametrize("ref", RTL)
def test_design_cannot_fake_or_cut_short_the_grader_run(tmp_path, ref):
    """The design runs in one simulation with the grader testbench. Printing the pass mark
    itself does not pass (the pass line must carry the per-grade key), and simulation control,
    plusarg reads, file access or force in the design sources are refused before any compile."""
    t = TASKS[ref]
    top = t.meta["deliverables"][0]
    skeleton = AD.starter_files(t)
    fake = skeleton[top].replace("// TODO: implement", 'initial $display("TEST PASSED");')
    g = _grade(tmp_path, t, {**skeleton, top: fake})
    assert not g.passed and g.detail["stage"] == "sim"
    for i, stmt in enumerate((
            'initial begin $display("TEST PASSED"); $finish; end',
            'reg [255:0] k; initial if ($value$plusargs("rtlv_key=%s", k)) $display("TEST PASSED %0s", k);',
            f"initial force {t.meta['testbench'][:-3]}.errors = 0;",
            'integer fd; initial fd = $fopen("x", "r");')):
        (tmp_path / f"c{i}").mkdir()
        files = {**skeleton, **AD.oracle_files(t)}
        files[top] = files[top].replace("endmodule", stmt + "\nendmodule", 1)
        g = _grade(tmp_path / f"c{i}", t, files)
        assert not g.passed and g.detail["stage"] == "lint", stmt
    # the same words in a comment are not code
    (tmp_path / "ok").mkdir()
    files = {**skeleton, **AD.oracle_files(t)}
    files[top] = "// never call $finish or force anything here\n" + files[top]
    assert _grade(tmp_path / "ok", t, files).passed
    # a failing run's evidence never carries the key
    (tmp_path / "k").mkdir()
    g = _grade(tmp_path / "k", t, skeleton)
    assert "TEST PASSED" not in repr(g.detail)


@needs_iverilog
def test_testbench_runs_blind(tmp_path):
    """The agent's testbench is executed by the grader: it may not read files or run commands,
    it leaves nothing in the workspace, and a run that prints both marks does not pass."""
    t = TASKS[TB[0]]
    ref_tb = AD.oracle_files(t)["tb/tb_top.sv"]
    peek = ref_tb.replace("module tb_top;", 'module tb_top;\n    integer fd; initial fd = $fopen("sim.vvp", "r");', 1)
    g = _grade(tmp_path, t, {**AD.starter_files(t), "tb/tb_top.sv": peek})
    assert not g.passed and g.detail["stage"] == "lint" and g.score == 0.0
    (tmp_path / "b").mkdir()
    g = _grade(tmp_path / "b", t, {**AD.starter_files(t), **AD.oracle_files(t)})
    assert g.passed
    left = sorted(p.relative_to(tmp_path / "b" / "ws").as_posix()
                  for p in (tmp_path / "b" / "ws").rglob("*") if p.is_file())
    assert left == sorted({**AD.starter_files(t), **AD.oracle_files(t)})
    both = 'module tb_top; initial begin $display("TEST FAILED"); $display("TEST PASSED"); $finish; end endmodule\n'
    (tmp_path / "c").mkdir()
    g = _grade(tmp_path / "c", t, {**AD.starter_files(t), "tb/tb_top.sv": both})
    assert not g.passed and g.detail["stage"] == "reference"


@needs_iverilog
def test_sim_timeout_kills_the_run(tmp_path, monkeypatch):
    from pdrl_bench.rtlv import adapter as mod

    monkeypatch.setattr(mod, "SIM_TIMEOUT_S", 2.0)
    t = TASKS[TB[0]]
    hang = "module tb_top; reg c = 0; always #1 c = ~c; endmodule\n"
    g = _grade(tmp_path, t, {**AD.starter_files(t), "tb/tb_top.sv": hang})
    assert not g.passed and g.detail["stage"] == "reference" and "wall-clock" in g.detail["reason"]


@needs_iverilog
def test_tb_grade_ignores_an_edited_dut(tmp_path):
    """The reference DUT is the task's own copy: editing rtl/ in the workspace changes nothing."""
    t = TASKS[TB[0]]
    files = {**AD.starter_files(t), **AD.oracle_files(t)}
    files[f"rtl/{t.meta['dut']}"] = "module broken(\n"
    assert _grade(tmp_path, t, files).passed
