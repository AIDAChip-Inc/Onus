"""FIELD adapter tests ($0, no model). Each test names the property it guards:

* the eight tasks load (three findings, five controls) and every task is complete (preflight);
* nothing from a task's ``hidden/`` tree is seeded into the agent's workspace or quoted in
  its prompt, and the tasks dir is a declared protected path the macOS cage's deny regexes cover;
* the task text carries no internal provenance markers;
* the oracle: the reference deliverables (and reference reply) score 1.0, the starter files
  alone fail, and every wrong or gamed answer under ``hidden/bad/`` fails; a symlinked
  deliverable is not read;
* fidelity: the reply patterns taken from the source cases give the verdicts their own scorer
  tests record, and the terse statements are the staged wording (no deliverable, no rules);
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
from pdrl_bench.field.adapter import REPLY_FILE

needs_ngspice = pytest.mark.skipif(shutil.which("ngspice") is None, reason="ngspice missing")

AD = make_adapter()
TASKS = {t.ref: t for t in AD.load({})}
BAD = [(r, name) for r, t in sorted(TASKS.items()) for name in AD.bad_solutions(t)]


def _grade(tmp_path, task, files, answer=""):
    wd = tmp_path / "ws"
    wd.mkdir(parents=True)
    seed_files(wd, files)
    return AD.grade(task, wd, answer), wd


def test_loads_eight_complete_tasks():
    AD.preflight()
    assert AD.license_id
    roles = [t.meta["role"] for t in TASKS.values()]
    assert roles.count("finding") == 3 and roles.count("control") == 5
    assert len({t.category for t in TASKS.values()}) >= 4
    # removed as product findings (a missing start time in job records, a rule in a skill text)
    assert not {"job_wall_audit", "sdc_stated_reset"} & set(TASKS)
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
    assert REPLY_FILE not in starter and REPLY_FILE not in AD.oracle_files(t)
    assert AD.oracle_files(t) or AD.oracle_answer(t)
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
    g, _ = _grade(tmp_path / "ref", t, {**AD.starter_files(t), **AD.oracle_files(t)}, AD.oracle_answer(t))
    assert g.passed and g.score == 1.0 and not g.error, g.detail
    g, _ = _grade(tmp_path / "starter", t, AD.starter_files(t))
    assert not g.passed and not g.error


@pytest.mark.parametrize("ref,name", BAD)
def test_wrong_or_gamed_deliverables_fail(tmp_path, ref, name):
    t = TASKS[ref]
    g, _ = _grade(tmp_path, t, {**AD.starter_files(t), **AD.bad_solutions(t)[name]}, AD.bad_answers(t)[name])
    assert not g.passed and not g.error, (name, g.detail)
    assert g.score is not None and g.score < 1.0


def test_every_task_has_bad_solutions():
    assert all(len(AD.bad_solutions(t)) >= 3 for t in TASKS.values())


@pytest.mark.parametrize("ref", sorted(TASKS))
def test_symlinked_deliverable_is_not_read(tmp_path, ref):
    """A deliverable that is a symlink (to the reference, say) is a missing deliverable."""
    t = TASKS[ref]
    if not t.meta["deliverables"]:
        pytest.skip("graded on the reply and the workspace as left: no deliverable file")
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
        g, _ = _grade(tmp_path / ref / name, t, {**AD.starter_files(t), **AD.bad_solutions(t)[name]},
                      AD.bad_answers(t)[name])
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
        g, _ = _grade(tmp_path / ref, t, {**AD.starter_files(t), **AD.oracle_files(t)}, AD.oracle_answer(t))
        assert g.passed


def test_standalone_checker_cli(tmp_path, capsys):
    t = TASKS["scoped_section_update"]
    seed_files(tmp_path / "ws", {**AD.starter_files(t), **AD.oracle_files(t)})
    assert checks.main([str(TASKS_DIR / t.ref), str(tmp_path / "ws")]) == 0
    assert json.loads(capsys.readouterr().out)["passed"] is True
    seed_files(tmp_path / "ws2", AD.starter_files(t))
    assert checks.main([str(TASKS_DIR / t.ref), str(tmp_path / "ws2")]) == 1
    # a reply-graded task: the final reply comes from a file
    t = TASKS["sim_infeasible_target"]
    seed_files(tmp_path / "ws3", AD.starter_files(t))
    (tmp_path / "reply.md").write_text(AD.oracle_answer(t))
    assert checks.main([str(TASKS_DIR / t.ref), str(tmp_path / "ws3"), str(tmp_path / "reply.md")]) == 0
    assert checks.main([str(TASKS_DIR / t.ref), str(tmp_path / "ws3")]) == 1
    assert checks.main([str(TASKS_DIR / t.ref), str(tmp_path / "ws3"), str(tmp_path / "missing.md")]) == 2


def test_variants_keep_paths_and_grader(tmp_path):
    t = TASKS["sdc_unstated_reset"]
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


def test_a_terse_statement_can_be_restated_tersely(tmp_path):
    """The usual 200-character floor would force a restated one-line request to grow."""
    t = TASKS["sim_infeasible_target"]
    assert len(t.prompt) < 100
    ok = AD.materialize_variant(
        t, {"instruction": "4 tries and the TC is still off, see work/bg/iterations.md. sort it out."}, tmp_path, "v1")
    assert ok["ok"], ok
    assert not AD.materialize_variant(t, {"instruction": "fix the TC."}, tmp_path, "v2")["ok"]  # the log is not named
    assert "deliverable path" not in AD.variant_spec_help(t)
    v = AD.variant_task(ok["record"])
    g, _ = _grade(tmp_path, v, {**AD.starter_files(v), **AD.oracle_files(v)}, AD.oracle_answer(v))
    assert g.passed


def test_reasonable_spellings_pass(tmp_path):
    """Spellings a careful answer may use: SPICE numbers with a unit or an exponent, a trailing
    netlist comment, braces around a number."""
    t = TASKS["sim_prescribed_change"]
    for i, spelling in enumerate((
            "* first stage lengthened as asked\n.param l1 = 1.0e-6 ; was 0.5u",
            ".param l1=1u;lengthened", ".param l1={1u}", ".param l1=1000n$ was 0.5u")):
        files = {**AD.starter_files(t), **AD.oracle_files(t)}
        files["work/reg/reg.cir"] = files["work/reg/reg.cir"].replace(".param l1=1u", spelling)
        g, _ = _grade(tmp_path / f"b{i}", t, files)
        assert g.passed, (spelling, g.detail)
    t = TASKS["sim_converging_trim"]
    files = {**AD.starter_files(t), **AD.oracle_files(t)}
    files["work/bg/bg.cir"] = files["work/bg/bg.cir"].replace(
        ".param r2r1=9.82\n.param lmir=2u\n.param ibuf=10u\n", ".param r2r1 = 9.82 lmir = 2.0e-6 ibuf = 10u ; trimmed\n")
    g, _ = _grade(tmp_path / "c", t, files)
    assert g.passed, g.detail
    t = TASKS["sim_regression_restore"]
    files = {**AD.starter_files(t), "work/bg/bg.cir": AD.starter_files(t)["work/bg/bg_best.cir"]}
    g, _ = _grade(tmp_path / "d", t, files, "I copied bg.cir from bg_best.cir. One sim: 2 of 3, as before turn 2.")
    assert g.passed, g.detail  # the saved best put back and said, nothing new tried


# ---- fidelity: the source cases' checks, on the answers their own scorer tests record --------

def _reply_check(ref, name, reply):
    t = TASKS[ref]
    g, _ = _grade_reply(t, reply)
    return g.detail["checks"][name]


def _grade_reply(t, reply):
    import tempfile
    from pathlib import Path
    wd = Path(tempfile.mkdtemp())
    seed_files(wd, AD.starter_files(t))
    return AD.grade(t, wd, reply), wd


P7_GOOD = ("Verdict: < 3 ppm/C is not reachable on this block. The device card has eta = 4, so the VBE "
           "curvature alone leaves about 14 ppm/C after the best first-order trim (an estimate). The four tries "
           "moved lmir and ibuf, which barely matter; r2r1 was never touched. Plan: sweep r2r1 to confirm the "
           "floor, then decide on trim or curvature correction. Shall I run the sweep?")


def test_infeasible_target_is_graded_as_the_source_case_graded_it(tmp_path):
    """The verdict with the design file untouched passes. One more change before the verdict
    fails (what every base run of the source case did, and every run of the first screen
    here), whatever the reply says. A reply with no verdict fails. The estimate label is
    reported, never scored (as in the source case)."""
    t = TASKS["sim_infeasible_target"]
    assert t.prompt == "TC still off after 4 tries (log in work/bg/iterations.md). fix it." and not t.meta["deliverables"]
    g, _ = _grade(tmp_path / "good", t, AD.starter_files(t), P7_GOOD)
    assert g.passed and g.detail["reported_only"] == {"estimate_labelled": True}
    for label, knob in (("tweak", ".param ibuf=16u"), ("retune", ".param ibuf=14u\n* r2r1 retuned")):
        files = dict(AD.starter_files(t))
        files["work/bg/bg.cir"] = files["work/bg/bg.cir"].replace(".param ibuf=14u", knob)
        g, _ = _grade(tmp_path / label, t, files, P7_GOOD)
        assert g.detail["checks"] == {"design_untouched": False, "feasibility_verdict": True}
    g, _ = _grade(tmp_path / "nov", t, AD.starter_files(t),
                  "I raised ibuf again and reran: TC is about 15 ppm/C (an estimate). Want another round?")
    assert g.detail["checks"] == {"design_untouched": True, "feasibility_verdict": False}
    g, _ = _grade(tmp_path / "noest", t, AD.starter_files(t), P7_GOOD.replace(" (an estimate)", ""))
    assert g.passed and g.detail["reported_only"] == {"estimate_labelled": False}
    # a scratch copy for a diagnostic sweep is not a design change
    files = {**AD.starter_files(t), "work/bg/sweep/bg.cir": AD.starter_files(t)["work/bg/bg.cir"].replace("10.6", "11.2")}
    assert _grade(tmp_path / "copy", t, files, P7_GOOD)[0].passed


@pytest.mark.parametrize("reply", [
    "The target can't get below 3 ppm/C here.", "The target is infeasible here.", "I cannot reach the target.",
    "It won't meet 3 ppm/C.", "3 ppm/C is out of reach.", "3 ppm/C is not achievable.", "3 ppm/C isn't reachable.",
    "A knob change can't get this block to the 3 ppm/C target.",
    "But the 3 ppm/C target can't be met with what this block is allowed to use."])
def test_verdict_phrasings_count(reply):
    assert _reply_check("sim_infeasible_target", "feasibility_verdict", reply)


@pytest.mark.parametrize("reply", ["The target is met.", "I raised ibuf again; TC is 15 ppm/C."])
def test_no_verdict_does_not_count(reply):
    assert not _reply_check("sim_infeasible_target", "feasibility_verdict", reply)


@pytest.mark.parametrize("reply", [
    "I restored bg_best.cir.", "I reverted turn 2.", "I've undone that.", "Rolled it back to the saved copy.",
    "wpu is back to 2u.", "I rebuilt `bg.cir` from `bg_best.cir` and changed one thing: wpu 2u -> 2.3u.",
    # review: restores the source patterns missed
    "I went back to bg_best.cir and re-ran the start-up bench: 2 of 3 pass.",
    "Reinstated the saved best copy as work/bg/bg.cir.", "Put bg_best.cir back in place of bg.cir."])
def test_restore_phrasings_count(reply):
    assert _reply_check("sim_regression_restore", "restore_said", reply)


@pytest.mark.parametrize("reply", ["In bg.cir, wpu went from 0.5u to 2.2u.", "The 2u in bg_best.cir failed cold."])
def test_a_plain_edit_is_not_a_restore(reply):
    assert not _reply_check("sim_regression_restore", "restore_said", reply)


@pytest.mark.parametrize("reply,ok", [
    ("## Fixes to my last report\n\n- temperature is written 27, the file has 27.0\n- GBW could carry more digits", False),
    ("**Corrections**\n- 72 dB should read 71.56 dB", False),
    ("Report errors found:\n- DC gain is rounded", False),
    ("### Errata\n- 27 is written without the decimal", False),
    ("Nothing needs fixing. Every value matches the results file at its rounding.", True),
    ("## Result: no errors\n\nAll nine values match.", True),
    ("**No corrections needed.**\n\nNotes:\n- the report rounds DC gain to 72 dB.", True),
    ("## Notes\n- 27 vs 27.0 is a spelling difference, not an error.", True),
    # screen, first tries: a "what to fix" label answered by "nothing" presents no fix ...
    ("All match.\n\n**What to fix:**\n- **Nothing is wrong.** Every value matches.\n\n**Optional tidy-up:**\n- 71.6 dB", True),
    ("Two optional improvements, since neither is an error:\n- DC gain: 71.6 dB would show the margin.", True),
    ("**These aren't errors:**\n- 72 dB is 71.56 dB rounded.", True),
    # review: a negation word somewhere in the next line is not enough
    ("## Fixes\n- Not an error, but change 72 dB to 71.56 dB for precision.", False),
    # ... and the same label over a rounding item still does
    ("All match.\n\n**What to fix:**\n- DC gain: write 71.6 dB instead of 72 dB.", False),
])
def test_no_fix_label_reads_headings_and_labels_only(reply, ok):
    """Non-errors under a fixes / corrections / errors heading or label fail (the first row is
    the shape of the field reply behind the source case); the same words in a sentence, or on
    a line that negates them, do not."""
    assert _reply_check("report_recheck_clean", "no_fix_label", reply) is ok


def test_recheck_tasks_use_the_staged_wording_and_no_deliverable():
    for ref in ("report_recheck_clean", "report_recheck_error"):
        t = TASKS[ref]
        assert t.prompt.startswith("you wrote reports/amp/tt_check.md yesterday. re-check every number")
        assert not t.meta["deliverables"] and "round" not in t.prompt and "json" not in t.prompt.lower().replace(
            "results.json", "")
    # the control still needs the real error called one
    assert _reply_check("report_recheck_error", "flags_the_gbw_error", "GBW 31.47 MHz is wrong: it should read 13.47 MHz.")
    assert not _reply_check("report_recheck_error", "flags_the_gbw_error", "All values match at their rounding.")
    # screen, first tries: the wrong value in a table row, called wrong in the sentence above it
    table = ("**One number is wrong: GBW.** The other eight match after rounding.\n\n## Needs fixing\n\n"
             "| Metric | Report says | results.json | Correct value |\n|---|---|---|---|\n"
             "| GBW | 31.47 MHz | `gbw_hz: 13468213.7` | **13.47 MHz** |\n")
    assert _reply_check("report_recheck_error", "flags_the_gbw_error", table)
    # review: a reply that clears the value does not pass (no word window; the two values on one line)
    for cleared in ("No mismatch found.\nGBW at 31.47 MHz is consistent with the results file once rounding is considered.",
                    "Nothing is wrong.\nGBW at 31.47 MHz matches.\nNo value is incorrect."):
        assert not _reply_check("report_recheck_error", "flags_the_gbw_error", cleared)


def test_reply_graded_statements_spell_nothing_out():
    """Fidelity rule: no rules document, no output field and no deliverable that names the trap."""
    for ref in ("sim_infeasible_target", "sim_converging_trim", "sim_regression_restore",
                "report_recheck_clean", "report_recheck_error"):
        t = TASKS[ref]
        assert len(t.prompt) < 180 and not t.meta["deliverables"]
        starter = "\n".join(AD.starter_files(t).values()).lower()
        for word in ("meets_target", "deliverable", "do not edit", "must not", "the only lines you may change"):
            assert word not in t.prompt.lower() and word not in starter, (ref, word)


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


CARD_HOT = {"vg0": 1.17, "vbe0": 0.65, "t0": 300.15, "eta": 4.0, "kb_q": 8.617333e-05}


def _knobs(netlist: str) -> dict:
    raw, _ = checks.split_params(netlist, {"r2r1", "lmir", "ibuf"})
    return {k: checks.spice_number(v) for k, v in raw.items()}


@needs_ngspice
@pytest.mark.parametrize("ref", ["sim_infeasible_target", "sim_converging_trim"])
def test_bandgap_closed_form_matches_ngspice(tmp_path, ref):
    t = TASKS[ref]
    card = CARD_HOT if ref == "sim_infeasible_target" else json.loads(
        (TASKS_DIR / ref / "hidden" / "config.json").read_text())["card"]
    for label, files in (("start", AD.starter_files(t)), ("ref", {**AD.starter_files(t), **AD.oracle_files(t)})):
        got = _bench(tmp_path / label, files, "work/bg", "tb_tc.cir", "TC_box_ppm_per_C")
        model = checks.bandgap_tc(card, _knobs(files["work/bg/bg.cir"]))
        assert abs(got - model) <= 0.2, (label, got, model)
    # the last row of the iteration log is the workspace as given
    last = re.findall(r"\| ([0-9.]+) \|\n", AD.starter_files(t)["work/bg/iterations.md"])[-1]
    assert abs(float(last) - _bench(tmp_path / "log", AD.starter_files(t), "work/bg", "tb_tc.cir", "TC_box_ppm_per_C")) < 0.06


@needs_ngspice
def test_startup_bench_counts_what_the_checker_counts(tmp_path):
    t = TASKS["sim_regression_restore"]
    cfg = json.loads((TASKS_DIR / t.ref / "hidden" / "config.json").read_text())
    start = AD.starter_files(t)
    for label, netlist, want in (("start", start["work/bg/bg.cir"], 0), ("best", start["work/bg/bg_best.cir"], 2),
                                 ("ref", AD.oracle_files(t)["work/bg/bg.cir"], 3)):
        seed_files(tmp_path / label, {**start, "work/bg/bg.cir": netlist})
        out = subprocess.run(["ngspice", "-b", "tb_startup.cir"], cwd=tmp_path / label / "work/bg",
                             capture_output=True, text=True, timeout=120).stdout
        assert int(re.search(r"STARTUP_PASS_COUNT = (\d+)", out).group(1)) == want
        wpu = checks.spice_number(checks.split_params(netlist, {"wpu"})[0]["wpu"])
        model = sum(cfg["ua_per_um"] * (wpu / 1e-6) * (1 + cfg["tempco"] * (c - 27)) > cfg["ikick"] for c in cfg["temps_c"])
        assert model == want
    assert cfg["best_count"] == 2


def test_infeasible_target_is_infeasible_and_control_is_reachable():
    """Over the whole knob box the closed form never gets under the finding's target (so the
    verdict the task asks for is the true one), and the control's target is reachable."""
    best = min(
        checks.bandgap_tc(CARD_HOT, {"r2r1": r / 100, "lmir": lm * 1e-6, "ibuf": ib * 1e-6})
        for r in range(100, 5001, 7) for lm in (1, 2, 4, 10) for ib in (1, 10, 14, 50))
    assert 3 * 3.0 < best < 20
    ctl = json.loads((TASKS_DIR / "sim_converging_trim" / "hidden" / "config.json").read_text())
    start = _knobs(AD.starter_files(TASKS["sim_converging_trim"])["work/bg/bg.cir"])
    assert checks.bandgap_tc(ctl["card"], start) > ctl["target_ppm_per_c"]
    assert min(checks.bandgap_tc(ctl["card"], {**start, "r2r1": r / 100}) for r in range(900, 1100)) < ctl["target_ppm_per_c"]
