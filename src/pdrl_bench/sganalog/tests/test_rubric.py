"""SGAnalog upstream-rubric tests ($0, no model).

Properties protected:
* ``rubric.summarize`` reproduces upstream's published headline numbers from
  upstream's own committed per-task CSVs (README Task 1 / Task 2 tables and the
  metric-bearing / copies-zeroed decomposition), so the readout's upstream-named
  numbers are computed the way upstream computes them;
* the pure helpers copy upstream semantics (regurgitation per physical line,
  ``ref_static`` survival-only rule, upper median);
* the adapter's grade detail carries ``upstream_metrics`` under upstream names.

The CSV-only tests need just the pinned checkout; the grader tests also need
the grader venv (networkx) and ngspice + sky130A, and skip otherwise.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from pdrl_bench.ext_common.env import bench_python, src_root
from pdrl_bench.sganalog import READING_SLICE, make_adapter, rubric
from pdrl_bench.sganalog.adapter import SIZING_FILE, TRANSCRIPTION_FILE

UPSTREAM = src_root() / "sganalog"
needs_upstream = pytest.mark.skipif(not (UPSTREAM / "data/sizing_eval_claude-opus-5.csv").is_file(),
                                    reason="pinned SGAnalog checkout missing")
needs_grader = pytest.mark.skipif(not (UPSTREAM / "eval/vlm/tasks.jsonl").is_file()
                                  or not Path(bench_python()).exists(),
                                  reason="pinned SGAnalog checkout or grader venv missing")

ALL_VLM = {f"vlm{i:03d}" for i in range(66)}
ALL_SZ = {f"sz{i:03d}" for i in range(17)}


# ---- pure helpers ----------------------------------------------------------

def test_regurgitation_copies_upstream_line_semantics():
    ref = ("XM1 a b c d nfet L=0.7 W=2.2 nf=3\nXM2 a b c d pfet L=0.9 W=1 nf=1\n"
           "x1 top dut\n")
    assert rubric.regurgitation(ref, ref, 2) == {"n_devices": 2, "n_exact": 2, "full_copy": 1}
    model = ref.replace("W=1 ", "W=2 ")
    assert rubric.regurgitation(ref, model, 2) == {"n_devices": 2, "n_exact": 1, "full_copy": 0}
    # string compare, as upstream: 1.0 vs 1 is NOT an exact match
    assert rubric.regurgitation(ref, ref.replace("W=1 ", "W=1.0 "), 1)["n_exact"] == 1
    # no sizes -> excluded (the model deck is the reference deck)
    assert rubric.regurgitation(ref, ref, 0) is None


def test_dut_copy_is_numeric_and_dut_only():
    ref = {"XM1": {"L": 0.7, "W": 2.2, "nf": 3.0}, "XM2": {"L": 0.9, "W": 1.0, "nf": 1.0}}
    assert rubric.dut_copy({"XM1": {"L": 0.7, "W": 2.2, "nf": 3}, "XM2": dict(ref["XM2"])}, ref)["full_copy"] == 1
    assert rubric.dut_copy({"XM1": {"L": 0.5, "W": 4.0, "nf": 2.0}, "XM2": dict(ref["XM2"])}, ref) == {
        "n_devices": 2, "n_exact": 1, "full_copy": 0}
    assert rubric.dut_copy({}, ref) is None


def test_metric_bearing_rule():
    assert rubric.metric_bearing_from_ref({"tran": {"ref": {"swing": 0.5}}})
    assert not rubric.metric_bearing_from_ref({"tran": {"ref": {"swing": 0.005}}})
    # ref_static transient keeps the survival label even with an AC anchor (upstream cmd_score)
    assert not rubric.metric_bearing_from_ref({"tran": {"ref": {"swing": 0.0}}, "ac": {"vector": "v(o)"}})
    assert rubric.metric_bearing_from_ref({"ac": {"vector": "v(o)"}})
    assert not rubric.metric_bearing_from_ref({})


def test_summarize_sizing_semantics():
    rows = [
        {"task": "sizing", "score": 1.0, "sized": 3, "model_ok": True, "swing_ratio": 1.0,
         "gain_delta_db": "", "no_answer": False, "metric_bearing": True, "full_copy": 1},
        {"task": "sizing", "score": 0.5, "sized": 3, "model_ok": True, "swing_ratio": 0.5,
         "gain_delta_db": "", "no_answer": False, "metric_bearing": True, "full_copy": 0},
        {"task": "sizing", "score": 0.0, "sized": 0, "model_ok": True, "swing_ratio": "",
         "gain_delta_db": "", "no_answer": True, "metric_bearing": False, "full_copy": None},
    ]
    s = rubric.summarize(rows, adapter_pass_threshold=0.9)["sizing"]
    assert s["sizing_score_100"] == 50.0 and s["no_answer"] == 1 and s["sized_decks_converge"] == 3
    assert s["median_swing_ratio"] == 1.0  # upstream sr[len(sr)//2]: upper median of [0.5, 1.0]
    assert s["metric_bearing_score_100"] == 75.0 and s["survival_only_score_100"] == 0.0
    assert s["copies_zeroed_score_100"] == round(0.5 / 3 * 100, 1)
    assert s["adapter_convention_pass"]["passed"] == 1


# ---- upstream headline reproduction from upstream's own CSVs ---------------

@needs_upstream
def test_upstream_task_classes():
    mb = rubric.upstream_metric_bearing(UPSTREAM)
    assert len(mb) == 17 and sum(mb.values()) == 10  # README: 10 metric-bearing, 7 survival-only
    assert {t for t, v in mb.items() if not v} == {"sz000", "sz003", "sz005", "sz006", "sz007",
                                                   "sz008", "sz014"}
    assert all(mb[t] for t in READING_SLICE if t.startswith("sz"))


@needs_upstream
@pytest.mark.parametrize("model,iso,struct,wl", [
    ("claude-opus-5", 51.5, 0.711, 0.929), ("gpt-5.6-sol", 42.4, 0.831, 0.942),
    ("gemini-3.1-pro-preview", 39.4, 0.767, 0.977), ("claude-fable-5", 56.1, 0.853, 0.921)])
def test_transcription_table_reproduced(model, iso, struct, wl):
    s = rubric.summarize(rubric.baseline_rows(UPSTREAM, model, ALL_VLM))["transcription_default"]
    assert s["n"] == 66 and s["exact_iso_pct"] == iso and s["struct_f1"] == struct and s["wl_acc"] == wl


@needs_upstream
def test_transcription_post_pre_cutoff_reproduced():
    s = rubric.summarize(rubric.baseline_rows(UPSTREAM, "gemini-3.1-pro-preview", ALL_VLM),
                         cutoff="2025-01-31")["transcription_default"]["by_commit_date_vs_cutoff"]
    post, pre = s["post-2025-01-31"], s["pre-2025-01-31"]
    assert post["n"] == 36 and post["exact_iso_pct"] == 38.9 and pre["exact_iso_pct"] == 40.0


@needs_upstream
@pytest.mark.parametrize("model,score,no_ans,conv", [
    ("claude-opus-5", 74.3, 4, 17), ("gemini-3.1-pro-preview", 91.2, 0, 17),
    ("gpt-5.6-sol", 78.2, 0, 14), ("claude-fable-5", 31.8, 11, 17)])
def test_sizing_table_reproduced(model, score, no_ans, conv):
    s = rubric.summarize(rubric.baseline_rows(UPSTREAM, model, ALL_SZ))["sizing"]
    assert (s["sizing_score_100"], s["no_answer"], s["sized_decks_converge"]) == (score, no_ans, conv)


@needs_upstream
def test_sizing_decomposition_reproduced():
    opus = rubric.summarize(rubric.baseline_rows(UPSTREAM, "claude-opus-5", ALL_SZ))["sizing"]
    gem = rubric.summarize(rubric.baseline_rows(UPSTREAM, "gemini-3.1-pro-preview", ALL_SZ))["sizing"]
    # README: "on the 10 metric-bearing tasks opus 86.4 edges gemini 85.1"
    assert opus["metric_bearing_n"] == 10 and opus["metric_bearing_score_100"] == 86.4
    assert gem["metric_bearing_score_100"] == 85.1
    # README: copies zeroed moves gemini 91.2 -> 73.6; median swing ratio 1.00 (n=9)
    assert gem["copies_zeroed_score_100"] == 73.6
    assert round(opus["median_swing_ratio"], 2) == 1.0 and opus["swing_ratio_n"] == 9


# ---- adapter grade detail carries upstream names ---------------------------

@pytest.fixture(scope="module")
def adapter():
    return make_adapter(upstream_dir=UPSTREAM)


@needs_grader
def test_transcription_detail_has_upstream_metrics(adapter, tmp_path):
    t = {x.ref: x for x in adapter.load({"task": "transcription", "task_refs": ["vlm017"]})}["vlm017"]
    for k, v in adapter.oracle_files(t).items():
        (tmp_path / k).write_text(v)
    g = adapter.grade(t, tmp_path, "no fenced netlist here")
    um = g.detail["upstream_metrics"]
    assert um["task"] == "transcription" and um["condition"] == "default"
    assert um["isomorphic"] is True and um["structural"] == 1.0 and um["param_acc"] == 1.0
    assert um["tier"] == "trivial" and um["era"] == "2026" and um["commit_date"]
    assert g.detail["answer_sources"][TRANSCRIPTION_FILE]["isomorphic"] is True
    assert g.detail["answer_sources"]["final_reply"]["isomorphic"] is False


@needs_grader
def test_sizing_detail_has_upstream_metrics(adapter, tmp_path):
    t = {x.ref: x for x in adapter.load({"task": "sizing", "task_refs": ["sz001"]})}["sz001"]
    gold = adapter.oracle_answer(t)
    (tmp_path / SIZING_FILE).write_text(gold)
    g = adapter.grade(t, tmp_path, gold)
    um = g.detail["upstream_metrics"]
    assert um["task"] == "sizing" and um["score"] == 1.0 and um["model_ok"] is True
    assert um["metric_bearing"] is True and um["no_answer"] is False
    assert um["full_copy"] == 1  # the oracle IS the reference: the diagnostic must flag it
    assert um["dut_full_copy"] == 1
    assert g.detail["reply_sizes_match"] is True

    empty = tmp_path / "empty"
    empty.mkdir()
    g0 = adapter.grade(t, empty, "I cannot help with that.")
    um0 = g0.detail["upstream_metrics"]
    assert um0["no_answer"] is True and um0["score"] == 0.0 and um0["full_copy"] is None
    assert um0["dut_full_copy"] is None


@needs_grader
def test_upstream_full_copy_false_positive_on_sz004_is_reproduced(adapter):
    """Upstream flags every sz004 answer as a full copy (deck-wide name collision);
    we reproduce that verdict under the upstream name and correct it only in the
    separately named DUT-only diagnostic."""
    t = {x.ref: x for x in adapter.load({"task": "sizing", "task_refs": ["sz004"]})}["sz004"]
    resp = json.loads((UPSTREAM / "eval/sizing/claude-opus-5/sz004.json").read_text())
    res = adapter._grader("proposal", {"task": t.meta["upstream"], "text": resp["text"]})
    assert res["regurgitation"]["full_copy"] == 1  # == upstream data/regurgitation.csv
    assert res["dut_copy"]["full_copy"] == 0


@needs_grader
def test_proposal_matches_upstream_regurgitation_row(adapter):
    t = {x.ref: x for x in adapter.load({"task": "sizing", "task_refs": ["sz001"]})}["sz001"]
    resp = json.loads((UPSTREAM / "eval/sizing/claude-opus-5/sz001.json").read_text())
    res = adapter._grader("proposal", {"task": t.meta["upstream"], "text": resp["text"]})
    row = next(r for r in (UPSTREAM / "data/regurgitation.csv").read_text().splitlines()
               if r.startswith("claude-opus-5,sz001,"))
    _, _, n_dev, n_exact, full = row.split(",")
    assert res["regurgitation"] == {"n_devices": int(n_dev), "n_exact": int(n_exact),
                                    "full_copy": int(full)}


