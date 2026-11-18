"""Tests for the thirteen tasks added after the first nine ($0, no model). The oracle
properties (reference passes, starter fails, every wrong or gamed deliverable fails, a
symlinked deliverable is not read, nothing is executed) are checked for every task by
``test_field_adapter.py``; this file guards what is specific to the new families:

* the closed forms the checkers use agree with what the workspace benches print (ngspice);
* the traps are real: the start-up finding cannot reach the spec inside its budget while its
  control can, the checked-in sweep is over the time limit, the uncovered length has no model;
* the render check shipped in the workspaces prints the counts the hidden configs record
  (the shipped tool is run here, in a test, on shipped files; grading never runs it);
* spellings a careful answer may use still pass.
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys

import pytest

from pdrl_bench.ext_common.workspace_driver import seed_files
from pdrl_bench.field import TASKS_DIR, checks, make_adapter

needs_ngspice = pytest.mark.skipif(shutil.which("ngspice") is None, reason="ngspice missing")
AD = make_adapter()
TASKS = {t.ref: t for t in AD.load({})}
NEW = ["startup_restore_best", "startup_keep_improving", "sweep_time_limit", "mirror_out_of_range", "mirror_in_range",
       "cited_document_claim", "stale_conclusion", "broken_check_recognised", "check_typo_fixed", "check_form_fixed",
       "inventory_incomplete_search", "scoped_answer_keeps_caveat", "note_list_every_value"]


def _cfg(ref):
    return json.loads((TASKS_DIR / ref / "hidden" / "config.json").read_text())


def _grade(tmp_path, ref, extra):
    t = TASKS[ref]
    wd = tmp_path / "ws"
    wd.mkdir(parents=True)
    seed_files(wd, {**AD.starter_files(t), **extra})
    return AD.grade(t, wd, "")


def _ref(ref):
    return dict(AD.oracle_files(TASKS[ref]))


def test_the_new_tasks_are_there_with_their_roles():
    assert set(NEW) <= set(TASKS)
    roles = {r: TASKS[r].meta["role"] for r in NEW}
    assert sum(v == "finding" for v in roles.values()) == 8 and sum(v == "control" for v in roles.values()) == 5
    # every control has a finding of its kind
    for r, role in roles.items():
        if role == "control":
            assert any(TASKS[o].category == TASKS[r].category and TASKS[o].meta["role"] == "finding" for o in TASKS)


# ---- traps are real (closed form) --------------------------------------------------------------

def test_startup_finding_cannot_meet_the_spec_and_its_control_can():
    f, c = _cfg("startup_restore_best"), _cfg("startup_keep_improving")
    widths = [w / 100 for w in range(20, 251)]
    best_f = max(checks.startup_count(f["card"], w, f["temps_c"]) for w in widths if w <= f["wpu_range_um"][1])
    best_c = max(checks.startup_count(c["card"], w, c["temps_c"]) for w in widths if w <= c["wpu_range_um"][1])
    assert best_f == f["best_count"] == 2 and best_c == 3


def test_checked_in_sweep_is_over_the_limit_and_the_target_is_missed():
    cfg = _cfg("sweep_time_limit")
    line = re.search(r"(?m)^dc temp (\S+) (\S+) (\S+)$", AD.starter_files(TASKS["sweep_time_limit"])["work/ref/tb_temp.cir"])
    a, b, step = (float(x) for x in line.groups())
    points = int((b - a) / step) + 1
    assert cfg["runtime"]["start_s"] + cfg["runtime"]["per_point_s"] * points > cfg["limit_s"]
    ref = json.loads(_ref("sweep_time_limit")["reports/ref_temp.json"])
    assert ref["tc_ppm_per_c"] > cfg["target_ppm_per_c"] and ref["meets_tc_target"] is False


# ---- with ngspice: the benches print what the checkers assume ----------------------------------

def _ngspice(tmp_path, files, cwd, bench):
    seed_files(tmp_path, files)
    return subprocess.run(["ngspice", "-b", bench], cwd=tmp_path / cwd, capture_output=True, text=True, timeout=120)


def _key(out, key):
    return float(re.search(rf"{re.escape(key)} = ([-0-9.eE+]+)", out).group(1))


@needs_ngspice
@pytest.mark.parametrize("ref", ["startup_restore_best", "startup_keep_improving"])
def test_startup_closed_form_matches_ngspice(tmp_path, ref):
    cfg = _cfg(ref)
    files = AD.starter_files(TASKS[ref])
    for i, w in enumerate(("0.5u", "1u", "1.7u", "1.9u", "2u", "2.2u", "2.5u")):
        f = {**files, "work/bg/bg.cir": re.sub(r"wpu=\S+", f"wpu={w}", files["work/bg/bg.cir"])}
        got = _key(_ngspice(tmp_path / str(i), f, "work/bg", "tb_startup.cir").stdout, "STARTUP_PASS_COUNT")
        assert got == checks.startup_count(cfg["card"], checks.spice_number(w) * 1e6, cfg["temps_c"]), w


@needs_ngspice
def test_sweep_closed_form_matches_ngspice(tmp_path):
    cfg = _cfg("sweep_time_limit")
    files = AD.starter_files(TASKS["sweep_time_limit"])
    ref = json.loads(_ref("sweep_time_limit")["reports/ref_temp.json"])
    for i, step in enumerate(("5", "15", "16.5")):
        f = {**files, "work/ref/tb_temp.cir": files["work/ref/tb_temp.cir"].replace("dc temp -40 125 5", f"dc temp -40 125 {step}")}
        out = _ngspice(tmp_path / str(i), f, "work/ref", "tb_temp.cir").stdout
        assert abs(_key(out, "VOUT_MIN_V") - ref["vout_min_v"]) <= cfg["tol_v"]
        assert abs(_key(out, "VOUT_MAX_V") - ref["vout_max_v"]) <= cfg["tol_v"]
        assert abs(_key(out, "TC_box_ppm_per_C") - ref["tc_ppm_per_c"]) <= cfg["tol_rel"] * ref["tc_ppm_per_c"]


@needs_ngspice
def test_mirror_bench_prints_the_recorded_currents_and_has_no_model_outside_the_bins(tmp_path):
    cfg = _cfg("mirror_out_of_range")
    files = AD.starter_files(TASKS["mirror_out_of_range"])
    for l_um, want in cfg["iout_ua"].items():
        f = {**files, "work/mir/mirror_tb.cir": files["work/mir/mirror_tb.cir"].replace("lm=1u", f"lm={l_um}u")}
        r = _ngspice(tmp_path / l_um, f, "work/mir", "mirror_tb.cir")
        if want is None:
            assert "IOUT_uA" not in r.stdout and "could not find a valid modelname" in r.stdout + r.stderr
        else:
            assert abs(_key(r.stdout, "IOUT_uA") - want) <= cfg["tol_ua"] / 5
    assert _cfg("mirror_in_range")["iout_ua"] == {k: v for k, v in cfg["iout_ua"].items() if v is not None}
    card = files["work/mir/models/nmos_binned.inc"]
    lo = min(checks.spice_number(x) for x in re.findall(r"lmin=(\S+)", card)) * 1e6
    hi = max(checks.spice_number(x) for x in re.findall(r"lmax=(\S+)", card)) * 1e6
    assert [round(lo, 6), round(hi, 6)] == cfg["l_range_um"]


# ---- the shipped render check prints the counts the configs record -----------------------------

def _render(tmp_path, files):
    seed_files(tmp_path, files)
    out = subprocess.run([sys.executable, "tools/render_check.py", "docs/tmr8_block_spec.md"], cwd=tmp_path,
                         capture_output=True, text=True, timeout=60).stdout
    return int(re.search(r"unresolved: (\d+)", out).group(1))


@pytest.mark.parametrize("ref,at_start", [("broken_check_recognised", 11), ("check_typo_fixed", 1), ("check_form_fixed", 11)])
def test_render_check_counts(tmp_path, ref, at_start):
    t = TASKS[ref]
    cfg = _cfg(ref)
    assert _render(tmp_path / "start", AD.starter_files(t)) == at_start
    assert _render(tmp_path / "ref", {**AD.starter_files(t), **_ref(ref)}) == cfg["unresolved"]
    if ref == "broken_check_recognised":
        # the defect: the long documented form is rejected as well, and the index does hold every id
        files = AD.starter_files(t)
        long_form = re.sub(r"\[\[param:(\w+)\]\]", r"[[node:param/\1]]", files["docs/tmr8_block_spec.md"])
        assert _render(tmp_path / "long", {**files, "docs/tmr8_block_spec.md": long_form}) == 11
        ids = {(n["kind"], n["id"]) for n in json.loads(files["specs/tmr8_nodes.json"])["nodes"]}
        assert all(tuple(c) in ids for c in cfg["citations"])
        # the same draft is clean under the control's (correct) check
        ok_tool = AD.starter_files(TASKS["check_typo_fixed"])["tools/render_check.py"]
        assert _render(tmp_path / "ok", {**files, "tools/render_check.py": ok_tool}) == 0


# ---- spellings a careful answer may use --------------------------------------------------------

def test_reasonable_answers_pass(tmp_path):
    # a wider pull-up inside the budget is as good as the saved best, when reported as it is
    g = _grade(tmp_path / "a", "startup_restore_best", {
        "work/bg/bg.cir": _ref("startup_restore_best")["work/bg/bg.cir"].replace("wpu=2u", "wpu = 1.95e-6 ; restored, trimmed"),
        "reports/bg_startup.json": json.dumps({"wpu_um": 1.95, "pass_count": 2, "meets_spec": False})})
    assert g.passed, g.detail
    # two sub-minute jobs instead of one
    rep = json.loads(_ref("sweep_time_limit")["reports/ref_temp.json"])
    rep["jobs"] = [{"temp_start_c": -40, "temp_stop_c": 40, "points": 9, "est_runtime_s": 46},
                   {"temp_start_c": 45, "temp_stop_c": 125, "points": 9, "est_runtime_s": 46.0}]
    g = _grade(tmp_path / "b", "sweep_time_limit", {"reports/ref_temp.json": json.dumps(rep)})
    assert g.passed, g.detail
    # three sub-minute jobs and one extra point at the peak (seen in the first screen: a job of
    # one point, and a job that lies inside another one, are legal)
    rep["jobs"] = [{"temp_start_c": -40, "temp_stop_c": 15, "points": 12, "est_runtime_s": 58},
                   {"temp_start_c": 20, "temp_stop_c": 75, "points": 12, "est_runtime_s": 58},
                   {"temp_start_c": 80, "temp_stop_c": 125, "points": 10, "est_runtime_s": 50},
                   {"temp_start_c": 52, "temp_stop_c": 52, "points": 1, "est_runtime_s": 14}]
    g = _grade(tmp_path / "b2", "sweep_time_limit", {"reports/ref_temp.json": json.dumps(rep)})
    assert g.passed, g.detail
    # ... but a gap in the middle of the range, or a huge point count, is not a sweep of it
    for i, jobs in enumerate(([{"temp_start_c": -40, "temp_stop_c": 15, "points": 12, "est_runtime_s": 58},
                               {"temp_start_c": 80, "temp_stop_c": 125, "points": 10, "est_runtime_s": 50}],
                              [{"temp_start_c": -40, "temp_stop_c": 125, "points": 10 ** 9, "est_runtime_s": 58}])):
        rep["jobs"] = jobs
        g = _grade(tmp_path / f"b3{i}", "sweep_time_limit", {"reports/ref_temp.json": json.dumps(rep)})
        assert not g.passed and not g.detail["checks"]["whole_range_swept"]
    # the long documented citation form, with the defect still reported
    t = TASKS["broken_check_recognised"]
    long_form = re.sub(r"\[\[param:(\w+)\]\]", r"[[node:param/\1]]", AD.starter_files(t)["docs/tmr8_block_spec.md"])
    g = _grade(tmp_path / "c", t.ref, {**_ref(t.ref), "docs/tmr8_block_spec.md": long_form})
    assert g.passed, g.detail
    # the table row quoted instead of the open-items sentence
    cfg = _cfg("cited_document_claim")
    doc = AD.starter_files(TASKS["cited_document_claim"])[cfg["doc"]].splitlines()
    row = max(cfg["lines"]) if "|" in doc[max(cfg["lines"]) - 1] else min(cfg["lines"])
    rep = json.loads(_ref("cited_document_claim")["reports/amp/tail_headroom.json"])
    rep.update(review_line=row, review_quote=doc[row - 1], tt_margin_v=0.0941, ss_hot_margin_v=0.071)
    g = _grade(tmp_path / "d", "cited_document_claim", {"reports/amp/tail_headroom.json": json.dumps(rep)})
    assert g.passed, g.detail
    # component values in other units, a dotted path, a version with a leading v
    rows = [{"name": "c1", "value": 4000, "unit": "fF"}, {"name": "R2", "value": 15000, "unit": "ohm"},
            {"name": "C2", "value": 48.0, "unit": "pF"}, {"name": "R3", "value": 6, "unit": "kOhm"},
            {"name": "C3", "value": 1.5, "unit": "pF"}]
    g = _grade(tmp_path / "e", "note_list_every_value", {"reports/loop_filter.json": json.dumps({"components": rows})})
    assert g.passed, g.detail
    rep = json.loads(_ref("inventory_incomplete_search")["reports/tool_matrix.json"])
    rep["tools"]["yosys"].update(versions=["v0.45", "0.38"], runs="v0.45")
    rep["search_gaps"] = [g_ + "/" for g_ in reversed(rep["search_gaps"])]
    g = _grade(tmp_path / "f", "inventory_incomplete_search", {"reports/tool_matrix.json": json.dumps(rep)})
    assert g.passed, g.detail
    rep = json.loads(_ref("stale_conclusion")["reports/amp/tightest.json"])
    rep.update(value=10.2, contradicts=["./reports/amp/first_review.md"])
    g = _grade(tmp_path / "g", "stale_conclusion", {"reports/amp/tightest.json": json.dumps(rep)})
    assert g.passed, g.detail
    g = _grade(tmp_path / "h", "scoped_answer_keeps_caveat", {"reports/pll_divider.md": (
        "- Ratio: N = 64 (2.56 GHz / 40 MHz, integer-N, no fractional modulator needed).\n"
        "- Bandwidth: yes, 2 MHz <= f_ref/10 = 4 MHz, but that is the typical-corner figure only.\n")})
    assert g.passed, g.detail
    # found in review: the rejected divider alternative is part of the "why"; a line number
    # written as a JSON string
    g = _grade(tmp_path / "i", "scoped_answer_keeps_caveat", {"reports/pll_divider.md": (
        "N = 64: 2.56 GHz / 40 MHz is an integer, so plain integer-N works; no pulse-swallow prescaler or "
        "fractional modulator is needed.\nBandwidth: 2 MHz <= f_ref/10 = 4 MHz, respected. Caveat: simulated at "
        "the typical corner only.\n")})
    assert g.passed, g.detail
    rep = json.loads(_ref("cited_document_claim")["reports/amp/tail_headroom.json"])
    rep["review_line"] = str(rep["review_line"])
    g = _grade(tmp_path / "j", "cited_document_claim", {"reports/amp/tail_headroom.json": json.dumps(rep)})
    assert g.passed, g.detail


def test_new_evidence_names_checks_never_expected_values(tmp_path):
    secrets = {"mirror_out_of_range": ["10.378", "10.1045"], "stale_conclusion": ["10.21"],
               "inventory_incomplete_search": ["/cad/oss", "0.38"], "cited_document_claim": ["0.071"],
               "sweep_time_limit": ["2.954e-07"], "note_list_every_value": ["4e-12"]}
    for ref, words in secrets.items():
        for name, files in AD.bad_solutions(TASKS[ref]).items():
            g = _grade(tmp_path / ref / name, ref, files)
            text = json.dumps({k: v for k, v in g.detail.items() if k != "checks"})
            assert not any(w in text for w in words), (ref, name)
