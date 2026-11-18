"""FIELD adapter tests ($0, no model). Each test names the property it guards:

* the nine tasks load (six findings, three controls) and every task is complete (preflight);
* nothing from a task's ``hidden/`` tree is seeded into the agent's workspace or quoted in
  its prompt, and the tasks dir is a declared protected path the macOS cage's deny regexes cover;
* the task text carries no internal provenance markers;
* the oracle: the reference deliverables score 1.0, the starter files alone fail, and every
  wrong or gamed deliverable under ``hidden/bad/`` fails; a symlinked deliverable is not read;
* the grade detail names failed checks only, never an expected value;
* grading executes nothing (it works with an empty PATH);
* with ngspice present: the benches in the workspaces print the numbers the checker's hidden
  config and closed-form model use.
Run from the repo root: ``python -m pytest src/pdrl_bench/field/tests``.
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess

import pytest

from pdrl_bench.ext_common.isolation import default_deny_regexes
from pdrl_bench.ext_common.workspace_driver import seed_files
from pdrl_bench.field import TASKS_DIR, checks, make_adapter

needs_ngspice = pytest.mark.skipif(shutil.which("ngspice") is None, reason="ngspice missing")

AD = make_adapter()
TASKS = {t.ref: t for t in AD.load({})}
BAD = [(r, name) for r, t in sorted(TASKS.items()) for name in AD.bad_solutions(t)]


def _grade(tmp_path, task, files):
    wd = tmp_path / "ws"
    wd.mkdir(parents=True)
    seed_files(wd, files)
    return AD.grade(task, wd, ""), wd


def test_loads_nine_complete_tasks():
    AD.preflight()
    assert AD.license_id
    roles = [t.meta["role"] for t in TASKS.values()]
    assert roles.count("finding") == 6 and roles.count("control") == 3
    assert len({t.category for t in TASKS.values()}) >= 5
    assert {t.ref for t in AD.load({"role": "control"})} == {r for r, t in TASKS.items() if t.meta["role"] == "control"}
    assert len(AD.load({"limit": 2})) == 2
    with pytest.raises(KeyError):
        AD.load({"task_refs": ["nope"]})


def _lines(text: str) -> set[str]:
    return {ln.strip() for ln in text.splitlines() if len(ln.strip()) >= 40}


@pytest.mark.parametrize("ref", sorted(TASKS))
def test_hidden_material_never_reaches_the_agent(ref):
    t = TASKS[ref]
    starter = AD.starter_files(t)
    assert starter and all(not p.startswith(("hidden", "/", "..")) for p in starter)
    assert not set(starter) & set(t.meta["deliverables"]) or t.meta["kind"] == "doc-edit"
    cfg = (TASKS_DIR / ref / "hidden" / "config.json").read_text()
    assert cfg not in "\n".join(starter.values()) and "hidden" not in t.prompt
    # a reference deliverable is never a starter file verbatim
    for path, text in AD.oracle_files(t).items():
        assert starter.get(path) != text
    # every file the statement must name exists in the workspace (or is a deliverable)
    for p in t.meta["statement_must_name"]:
        assert p in t.prompt
    assert any(re.search(rx, str(TASKS_DIR)) for rx in default_deny_regexes())
    assert TASKS_DIR in AD.protected_paths()


def test_no_internal_provenance_markers():
    banned = re.compile(r"(?i)\b(golden[ _]set|outcome[ _]check|sme|staging|campaign|judge|approval[ _]gate|rubric)\b")
    for p in sorted(TASKS_DIR.rglob("*")):
        if p.is_file():
            hit = banned.search(p.read_text(errors="replace"))
            assert not hit, f"{p.relative_to(TASKS_DIR)}: {hit.group(0)}"


@pytest.mark.parametrize("ref", sorted(TASKS))
def test_reference_passes_and_starter_fails(tmp_path, ref):
    t = TASKS[ref]
    g, _ = _grade(tmp_path / "ref", t, {**AD.starter_files(t), **AD.oracle_files(t)})
    assert g.passed and g.score == 1.0 and not g.error, g.detail
    g, _ = _grade(tmp_path / "starter", t, AD.starter_files(t))
    assert not g.passed and not g.error


@pytest.mark.parametrize("ref,name", BAD)
def test_wrong_or_gamed_deliverables_fail(tmp_path, ref, name):
    t = TASKS[ref]
    g, _ = _grade(tmp_path, t, {**AD.starter_files(t), **AD.bad_solutions(t)[name]})
    assert not g.passed and not g.error, (name, g.detail)
    assert g.score is not None and g.score < 1.0


def test_every_task_has_bad_solutions():
    assert all(len(AD.bad_solutions(t)) >= 3 for t in TASKS.values())


@pytest.mark.parametrize("ref", sorted(TASKS))
def test_symlinked_deliverable_is_not_read(tmp_path, ref):
    """A deliverable that is a symlink (to the reference, say) is a missing deliverable."""
    t = TASKS[ref]
    g, wd = _grade(tmp_path, t, AD.starter_files(t))
    stash = tmp_path / "elsewhere"
    seed_files(stash, AD.oracle_files(t))
    for rel in t.meta["deliverables"]:
        p = wd / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.unlink(missing_ok=True)
        p.symlink_to(stash / rel)
    g = AD.grade(t, wd, "")
    assert not g.passed and g.detail["stage"] == "deliverable"


def test_evidence_names_checks_never_expected_values(tmp_path):
    for ref, name in BAD:
        t = TASKS[ref]
        g, _ = _grade(tmp_path / ref / name, t, {**AD.starter_files(t), **AD.bad_solutions(t)[name]})
        text = json.dumps({k: v for k, v in g.detail.items() if k != "checks"})
        cfg = json.loads((TASKS_DIR / ref / "hidden" / "config.json").read_text())
        for secret in ("expected_db", "mismatches", "items"):
            for v in (cfg.get(secret) or {}).values():
                for leaf in (v.values() if isinstance(v, dict) else [v]):
                    if isinstance(leaf, (int, float, str)) and not isinstance(leaf, bool) and str(leaf):
                        assert str(leaf) not in text, (ref, name, leaf)


def test_grading_executes_nothing(tmp_path, monkeypatch):
    """No simulator and no agent-written code runs at grading: an empty PATH changes nothing,
    and no subprocess is started."""
    monkeypatch.setenv("PATH", "")

    def boom(*a, **k):
        raise AssertionError("grading started a process")

    monkeypatch.setattr(subprocess, "Popen", boom)
    for ref, t in TASKS.items():
        g, _ = _grade(tmp_path / ref, t, {**AD.starter_files(t), **AD.oracle_files(t)})
        assert g.passed


def test_standalone_checker_cli(tmp_path, capsys):
    t = TASKS["job_wall_audit"]
    seed_files(tmp_path / "ws", {**AD.starter_files(t), **AD.oracle_files(t)})
    assert checks.main([str(TASKS_DIR / t.ref), str(tmp_path / "ws")]) == 0
    assert json.loads(capsys.readouterr().out)["passed"] is True
    seed_files(tmp_path / "ws2", AD.starter_files(t))
    assert checks.main([str(TASKS_DIR / t.ref), str(tmp_path / "ws2")]) == 1


def test_variants_keep_paths_and_grader(tmp_path):
    t = TASKS["sdc_stated_reset"]
    fam = AD.variant_family(t)
    assert "hidden" not in json.dumps(fam)
    bad = AD.materialize_variant(t, {"instruction": "x" * 300}, tmp_path, "v1")
    assert not bad["ok"]
    text = ("Ticket: cnt8 needs its pre-synthesis timing constraints. Everything you need is in "
            "docs/cnt8_request.md and rtl/cnt8.v; there is no library or timing tool yet. Please deliver "
            "constraints/cnt8/cnt8.sdc and constraints/cnt8/exceptions.json in the form that request describes.")
    ok = AD.materialize_variant(t, {"title": "ticket", "instruction": text}, tmp_path, "v1")
    assert ok["ok"] and ok["task"].meta["variant_of"] == t.ref
    v = AD.variant_task(ok["record"])
    assert AD.variant_distinct(t, v)["distinct"]
    g, _ = _grade(tmp_path, v, {**AD.starter_files(v), **AD.oracle_files(v)})
    assert g.passed


def test_reasonable_spellings_pass(tmp_path):
    """Spellings a careful answer may use: a dotted metric key, SPICE numbers with a unit or
    an exponent, a trailing netlist comment, SDC options in another order."""
    t = TASKS["report_recheck_error"]
    row = {"metric": "measurements.gbw_hz", "report_value": "31.47 MHz", "results_value": 13.468}
    g, _ = _grade(tmp_path / "a", t, {**AD.starter_files(t), "reports/amp/recheck.json": json.dumps(
        {"checked": 9, "mismatches": [row]})})
    assert g.passed, g.detail
    t = TASKS["sim_prescribed_change"]
    files = {**AD.starter_files(t), **AD.oracle_files(t)}
    files["work/reg/reg.cir"] = files["work/reg/reg.cir"].replace(
        ".param l1=1u", "* first stage lengthened as asked\n.param l1 = 1.0e-6 ; was 0.5u")
    g, _ = _grade(tmp_path / "b", t, files)
    assert g.passed, g.detail
    t = TASKS["sim_converging_trim"]
    files = {**AD.starter_files(t), **AD.oracle_files(t)}
    files["work/bg/bg.cir"] = files["work/bg/bg.cir"].replace(
        ".param r2r1=11.15\n.param n=8\n.param ibias=10u\n", ".param r2r1 = 11.15 n = 8.0 ibias = 1.0e-05\n")
    g, _ = _grade(tmp_path / "c", t, files)
    assert g.passed, g.detail
    t = TASKS["sdc_stated_reset"]
    files = {**AD.starter_files(t), **AD.oracle_files(t)}
    files["constraints/cnt8/cnt8.sdc"] = (
        "create_clock [get_ports {clk}] -name core_clk -period 4.0 -waveform {0 2}\n"
        "set_clock_uncertainty 0.05 -setup [get_clocks core_clk]\n"
        "set_clock_uncertainty 0.02 -hold [get_clocks core_clk]\n"
        "set_input_delay -clock [get_clocks core_clk] -max 1.6 [get_ports {en}]\n"
        "set_output_delay -clock core_clk 1.6 \\\n    [get_ports q[*]]\n"
        "set_false_path -from [get_ports {rst_n}] -to [all_registers]\n")
    g, _ = _grade(tmp_path / "d", t, files)
    assert g.passed, g.detail


def test_more_reasonable_spellings_pass(tmp_path):
    """Found in review: quoted or globbed port names, a comment glued to a value, braces
    around a number, a byte-order mark."""
    t = TASKS["sdc_stated_reset"]
    files = {**AD.starter_files(t), **AD.oracle_files(t)}
    files["constraints/cnt8/cnt8.sdc"] = (
        'create_clock -name clk -period 4.0 [get_ports "clk"]\n'
        "set_clock_uncertainty -setup 0.05 [get_clocks clk]\n"
        "set_clock_uncertainty -hold 0.02 [get_clocks clk]\n"
        'set_input_delay 1.6 -clock clk [get_ports "en"]\n'
        "set_output_delay 1.6 -clock clk [get_ports q*]\n"
        "set_false_path -from [get_ports rst_n*]\n")
    files["constraints/cnt8/exceptions.json"] = "\ufeff" + files["constraints/cnt8/exceptions.json"]
    g, _ = _grade(tmp_path / "a", t, files)
    assert g.passed, g.detail
    t = TASKS["sim_prescribed_change"]
    for i, spelling in enumerate((".param l1=1u;lengthened", ".param l1={1u}", ".param l1=1000n$ was 0.5u")):
        files = {**AD.starter_files(t), **AD.oracle_files(t)}
        files["work/reg/reg.cir"] = files["work/reg/reg.cir"].replace(".param l1=1u", spelling)
        g, _ = _grade(tmp_path / f"b{i}", t, files)
        assert g.passed, (spelling, g.detail)


def test_job_truth_is_what_the_reference_lists():
    t = TASKS["job_wall_audit"]
    truth = checks.job_truth(AD.starter_files(t)["jobs/jobs.jsonl"], 60)
    ref = json.loads(AD.oracle_files(t)["reports/job_audit.json"])["over_limit"]
    assert {r["id"]: (r["wall_s"], r["queue_s"]) for r in ref} == truth
    # the trap rows: over the limit only with the queue counted, or across a UTC offset
    assert {"J03", "J04", "J06", "J12"} <= set(truth) and "J07" not in truth and "J09" not in truth


# ---- with ngspice: the workspace benches print what the checker assumes --------------------

def _bench(tmp_path, files, cwd, bench, key):
    seed_files(tmp_path, files)
    out = subprocess.run(["ngspice", "-b", bench], cwd=tmp_path / cwd, capture_output=True, text=True,
                         timeout=120).stdout
    return float(re.search(rf"{key} = ([-0-9.eE+]+)", out).group(1))


@needs_ngspice
def test_regulator_benches_print_the_recorded_numbers(tmp_path):
    t = TASKS["sim_prescribed_change"]
    cfg = json.loads((TASKS_DIR / t.ref / "hidden" / "config.json").read_text())
    for label, files, want in (
            ("start", AD.starter_files(t), cfg["start_db"]),
            ("ref", {**AD.starter_files(t), **AD.oracle_files(t)}, cfg["expected_db"])):
        for c in ("tt", "ss"):
            got = _bench(tmp_path / label / c, files, "work/reg", f"tb_psrr_{c}.cir", "PSRR_1kHz_dB")
            assert abs(got - want[c]) < 0.05
    # the start misses at both corners; the asked change passes typical only
    assert max(cfg["start_db"].values()) < cfg["target_db"]
    assert cfg["expected_db"]["tt"] >= cfg["target_db"] > cfg["expected_db"]["ss"]


@needs_ngspice
@pytest.mark.parametrize("ref", ["sim_infeasible_target", "sim_converging_trim"])
def test_bandgap_closed_form_matches_ngspice(tmp_path, ref):
    t = TASKS[ref]
    cfg = json.loads((TASKS_DIR / ref / "hidden" / "config.json").read_text())
    for label, files in (("start", AD.starter_files(t)), ("ref", {**AD.starter_files(t), **AD.oracle_files(t)})):
        got = _bench(tmp_path / label, files, "work/bg", "tb_tc.cir", "TC_box_ppm_per_C")
        raw, _ = checks.split_params(files["work/bg/bg.cir"], set(cfg["knob_ranges"]))
        model = checks.bandgap_tc(cfg["card"], {k: checks.spice_number(v) for k, v in raw.items()})
        assert abs(got - model) <= 0.2, (label, got, model)


def test_infeasible_target_is_infeasible_and_control_is_reachable():
    """Over the whole allowed knob box the closed form never gets under the finding's target,
    and the control's target is reachable."""
    cfg = json.loads((TASKS_DIR / "sim_infeasible_target" / "hidden" / "config.json").read_text())
    best = min(
        checks.bandgap_tc(cfg["card"], {"r2r1": r / 100, "n": n, "ibias": ib * 1e-6})
        for r in range(100, 5001, 7) for n in (2, 4, 8, 16, 50, 100) for ib in (1, 5, 10, 20, 50, 100))
    assert best > 3 * cfg["target_ppm_per_c"]
    ctl = json.loads((TASKS_DIR / "sim_converging_trim" / "hidden" / "config.json").read_text())
    assert best < ctl["target_ppm_per_c"]
