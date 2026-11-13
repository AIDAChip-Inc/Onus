"""$0 checks of the jury's grader evidence (pdrl_loop.evidence, full method default on): the
SGAnalog diagnosis, the evidence in calibration / mining / confirm prompts, cause-agreement
calibration, the finding scrub, and the functional config + prereg amendment. No model, no
network. Motivation: run sganalog-15-3faf476, where every seat failed calibration on transcripts
alone because a wrong connection is invisible there."""

from __future__ import annotations

import json
import sys
import types
from collections import Counter
from pathlib import Path

import pytest
from test_full_method import BY_TASK, FM, _FullStub

from pdrl_bench.sganalog import diagnose
from pdrl_loop import calibration, evidence, findings
from pdrl_loop.loop import Loop
from pdrl_loop.tests.selftest_v2 import _cfg

REPO = Path(__file__).resolve().parents[1]


def _is_ground(n):
    return n.lower() in ("0", "gnd")


def _dev(name, typ, model, nodes):
    return {"name": name, "type": typ, "model": model, "nodes": nodes, "params": {}}


# an inverter driving a second inverter; the answer wires the second gate to the input instead
GT = [
    _dev("XREF_A", "M", "pfet_01v8", [("REF_MID_NET", "ds"), ("REF_IN_NET", "g"), ("VDD", "ds"), ("VDD", "b")]),
    _dev("XREF_B", "M", "nfet_01v8", [("REF_MID_NET", "ds"), ("REF_IN_NET", "g"), ("0", "ds"), ("0", "b")]),
    _dev("XREF_C", "M", "pfet_01v8", [("REF_OUT_NET", "ds"), ("REF_MID_NET", "g"), ("VDD", "ds"), ("VDD", "b")]),
    _dev("XREF_D", "M", "nfet_01v8", [("REF_OUT_NET", "ds"), ("REF_MID_NET", "g"), ("0", "ds"), ("0", "b")]),
]
CAND = [
    _dev("XM1", "M", "pfet_01v8", [("mid", "ds"), ("in", "g"), ("vdd", "ds"), ("vdd", "b")]),
    _dev("XM2", "M", "nfet_01v8", [("mid", "ds"), ("in", "g"), ("gnd", "ds"), ("gnd", "b")]),
    _dev("XM3", "M", "pfet_01v8", [("out", "ds"), ("in", "g"), ("vdd", "ds"), ("vdd", "b")]),
    _dev("XM4", "M", "nfet_01v8", [("out", "ds"), ("mid", "g"), ("gnd", "ds"), ("gnd", "b")]),
    _dev("XR9", "R", "r", [("out", "t"), ("gnd", "t")]),
]


# ---- 1. SGAnalog diagnosis -------------------------------------------------------------------------
def test_diagnosis_names_the_wrong_connection_in_the_answers_terms_only():
    d = diagnose.transcription_diagnosis(GT, CAND, _is_ground)
    assert d["n_dev"] == [4, 5]
    assert d["devices_extra"] == [{"label": "r (R)", "n": 1, "answer_devices": ["XR9"]}]
    assert d["devices_missing"] == []
    # the reference's inner net (pfet+nfet drains, 2 gates) is not reproduced; the answer's "mid"
    # is the closest and lacks the pfet gate the answer put on "in"
    inner = next(x for x in d["nets_ref_unmatched"] if "1x pfet_01v8 gate" in x["terminals"]
                 and "1x nfet_01v8 gate" in x["terminals"] and "d/s" in x["terminals"])
    assert inner["closest_answer_net"] == "mid" and inner["answer_net_lacks"] == "1x pfet_01v8 gate"
    names = {n for x in d["nets_answer_unmatched"] for n in x["answer_nets"]}
    assert {"in", "mid"} <= names
    # reference net and device names never appear: only anonymous terminal signatures
    blob = json.dumps(d)
    assert "REF_" not in blob and "XREF" not in blob


def test_diagnosis_signatures_are_upstreams_exactly_on_the_checkout():
    up = Path.home() / "pdrl-ext-bench/src/sganalog/scripts"
    if not (up / "vlm_compare.py").is_file():
        pytest.skip("no SGAnalog checkout")
    stub = types.ModuleType("networkx")  # parse / net_signatures are pure python
    stub.algorithms = types.ModuleType("networkx.algorithms")
    stub.algorithms.isomorphism = types.ModuleType("networkx.algorithms.isomorphism")
    saved = {k: sys.modules.get(k) for k in ("networkx", "networkx.algorithms",
                                             "networkx.algorithms.isomorphism", "vlm_compare")}
    sys.modules.setdefault("networkx", stub)
    sys.modules.setdefault("networkx.algorithms", stub.algorithms)
    sys.modules.setdefault("networkx.algorithms.isomorphism", stub.algorithms.isomorphism)
    sys.path.insert(0, str(up))
    try:
        import vlm_compare

        n = 0
        for f in sorted((up.parent / "circuits").rglob("*.spice"))[:40]:
            devs = vlm_compare.parse(f.read_text(errors="ignore"))
            ours = Counter(diagnose._net_sigs(devs, vlm_compare.is_ground).values())
            assert ours == Counter(vlm_compare.net_signatures(devs)), f
            n += 1
        assert n > 0
    finally:
        sys.path.remove(str(up))
        for k, v in saved.items():
            if v is None:
                sys.modules.pop(k, None)
            else:
                sys.modules[k] = v


def _shim(monkeypatch, tmp_path, diagnose_mod):
    import importlib.util

    sg = REPO / "src/pdrl_bench/sganalog"
    vc = types.ModuleType("vlm_compare")
    vc.compare = lambda gt, cand: {"isomorphic": False, "structural": 0.5, "n_dev_cand": 5}
    vc.parse = lambda text: GT if "REF" in text else CAND
    vc.is_ground = _is_ground
    ve = types.ModuleType("vlm_eval")
    ve.FENCE = __import__("re").compile(r"```spice\n(.*?)```", __import__("re").S)
    for name, mod in (("rubric", types.ModuleType("rubric")), ("vlm_compare", vc), ("vlm_eval", ve),
                      ("diagnose", diagnose_mod)):
        monkeypatch.setitem(sys.modules, name, mod)
    spec = importlib.util.spec_from_file_location("_sg_grader_ev", sg / "_grader.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    monkeypatch.setattr(mod, "UPSTREAM", tmp_path)
    (tmp_path / "gt.spice").write_text("REF netlist")
    return mod


def test_grader_shim_adds_the_diagnosis_and_never_fails_a_grade_on_it(monkeypatch, tmp_path):
    g = _shim(monkeypatch, tmp_path, diagnose)
    res = g.cmd_transcription({"gt_path": "gt.spice", "text": "```spice\nanswer\n```"})
    assert res["isomorphic"] is False and res["diagnosis"]["n_dev"] == [4, 5]
    broken = types.ModuleType("diagnose")

    def boom(*a):
        raise KeyError("x")

    broken.transcription_diagnosis = boom
    g2 = _shim(monkeypatch, tmp_path, broken)
    res2 = g2.cmd_transcription({"gt_path": "gt.spice", "text": "answer"})
    assert res2["structural"] == 0.5 and res2["diagnosis"] == {"error": "KeyError: 'x'"}


def test_render_transcription_with_and_without_a_diagnosis():
    base = {"parse_ok": True, "n_dev_gt": 4, "n_dev_cand": 5, "device_f1": 0.89, "net_sig_f1": 0.5,
            "isomorphic": False, "iso_timeout": False, "param_acc": None, "structural": 0.69,
            "source": "netlist.spice",
            "answer_sources": {"netlist.spice": {"isomorphic": False, "structural": 0.69, "n_dev_cand": 5},
                               "final_reply": {"isomorphic": False, "structural": 0.4, "n_dev_cand": 3}}}
    old = diagnose.render_transcription(base)  # a run graded before the diagnosis existed
    assert "isomorphic: no" in old and "No per-net detail" in old and "scores DIFFERENTLY" in old
    new = diagnose.render_transcription({**base, "diagnosis": diagnose.transcription_diagnosis(GT, CAND, _is_ground)})
    assert "closest answer net mid lacks [1x pfet_01v8 gate]" in new and "XR9" in new
    ok = diagnose.render_transcription({**base, "isomorphic": True, "param_acc": 1.0})
    assert "matches the reference" in ok
    assert "No answer netlist" in diagnose.render_transcription({"reason": "no netlist", "source": None})


def test_adapter_and_dataset_route_evidence():
    from pdrl_bench.sganalog.adapter import SGAnalogAdapter
    from pdrl_loop.adapters.ext import ExtDataset

    assert SGAnalogAdapter.grader_evidence({}) is None
    assert "sizing" in SGAnalogAdapter.grader_evidence({"row": {"score": 0.2}, "sized_devices": 1, "n_devices": 4})
    ds = object.__new__(ExtDataset)
    ds.ad = SGAnalogAdapter.__new__(SGAnalogAdapter)
    assert "transcription" in ds.grader_evidence({"isomorphic": True, "source": "netlist.spice", "n_dev_cand": 2})
    ds.ad = object()  # an adapter without a renderer: the grader's failure output
    assert "log_tail" in ds.grader_evidence({"log_tail": "Mismatches: 3 in 20 samples\n" * 3})


def test_generic_evidence_and_default_on():
    assert evidence.generic({}) is None and evidence.generic(None) is None
    g = evidence.generic({"stage": "simulation", "execution_error_info": "x" * 3000, "upstream_metrics": {"a": 1}})
    assert "stage: simulation" in g and "last 1500 chars" in g and "upstream_metrics" not in g
    assert evidence.enabled({"full_method": {"task": "T"}}) is True
    assert evidence.enabled({"full_method": {"task": "T", "jury": {"grader_evidence": False}}}) is False
    assert evidence.enabled({}) is False  # the core loop (pinned configs) never changes

    class Boom:
        def grader_evidence(self, d):
            raise RuntimeError("x")

    assert "could not be rendered" in evidence.for_run(Boom(), {"grade_detail": {}})
    assert evidence.for_run(object(), {"grade_detail": {}, "grade_error": None}) == evidence.NONE


# ---- 2. prompts --------------------------------------------------------------------------------------
def test_calibration_prompt_carries_evidence_after_the_leak_check():
    views = ["[assistant] wrote it\nOUTCOME: fail", "[assistant] done\nOUTCOME: pass"]
    ev = ["Devices: reference 4, answer 5. GRADER-ONLY-SNIPPET-XYZ", "isomorphic: yes"]
    p = calibration.build_prompt(views, ["GRADER-ONLY-SNIPPET-XYZ"], ev)
    assert p.count(evidence.HEADER) == 2 and "GRADER-ONLY-SNIPPET-XYZ" in p
    assert "OUTCOME: (hidden)" in p and "OUTCOME: fail" not in p and '"cause"' in p
    # a grader snippet inside a TRANSCRIPT still fails closed
    with pytest.raises(RuntimeError, match="survived stripping"):
        calibration.build_prompt(["leak GRADER-ONLY-SNIPPET-XYZ"], ["GRADER-ONLY-SNIPPET-XYZ"], ["e"])
    with pytest.raises(ValueError):
        calibration.build_prompt(views, [], ["only one"])
    assert evidence.HEADER not in calibration.build_prompt(views, [])  # evidence off: as before


def test_mining_and_confirm_prompts_carry_evidence():
    views = [("fail", "[assistant] a"), ("pass", "[assistant] b"), ("fail", "[assistant] c")]
    ev = ["EVID-ONE wrong gate", "EVID-TWO fine", "EVID-THREE missing device"]
    p = findings.build_prompt("H", views, [], ev)
    assert all(e in p for e in ev) and "WHY" in p and "never copy the grader evidence" in p
    assert evidence.HEADER not in findings.build_prompt("H", views, [])
    cp = findings.confirm_prompt({"runs": [3], "category": "spec-misread"}, views, [], ev)
    assert "EVID-THREE" in cp and "EVID-ONE" not in cp and "=== run 3 (fail)" in cp


# ---- 3. cause-agreement calibration --------------------------------------------------------------------
LABELS = [False, False, False, False, True, True, True, True]


def test_cause_agreement_scores_and_floor():
    a = {1: "no-self-verification", 2: "spec-misread", 3: "no-self-verification", 4: "tool-misuse"}
    b = {1: "no-self-verification", 2: "spec-misread", 3: "premature-stop", 4: "other"}
    c = {1: "no-self-verification", 2: "spec-misread", 3: "no-self-verification", 4: "other"}
    s = calibration.score_causes(LABELS, {"claude": a, "gpt": b, "kimi": c}, {})
    assert s["claude"]["cause_agreement"] == 0.75 and s["claude"]["cause_ok"]
    assert s["gpt"]["cause_agreement"] == 0.5 and not s["gpt"]["cause_ok"]
    assert "cause agreement 0.50 < floor 0.6" in s["gpt"]["cause_reason"]
    assert s["kimi"]["cause_agreement"] == 0.75  # "other" never agrees, even with "other"
    assert 0 <= s["claude"]["cause_chance"] < 0.75 and s["claude"]["cause_kappa"] > 0
    # a seat that did not answer, and a lone seat with nobody to agree with
    s2 = calibration.score_causes(LABELS, {"claude": a, "gpt": None, "kimi": None}, {})
    assert s2["gpt"]["cause_ok"] is False and "no other answering seat" in s2["claude"]["cause_reason"]


def test_constant_labellers_agree_but_chance_level_is_reported():
    same = {i: "no-self-verification" for i in range(1, 5)}
    s = calibration.score_causes(LABELS, {"claude": same, "gpt": dict(same), "kimi": None}, {})
    assert s["claude"]["cause_agreement"] == 1.0 and s["claude"]["cause_chance"] == 1.0
    assert s["claude"]["cause_kappa"] is None  # chance-corrected value undefined: visible in the record


def test_calibrated_needs_evidence_reading_and_cause_agreement():
    out_ok = calibration.score(LABELS, {i: ("fail" if i <= 4 else "pass") for i in range(1, 9)}, {})
    out_bad = calibration.score(LABELS, {i: "pass" for i in range(1, 9)}, {})
    good = {"cause_ok": True, "cause_reason": None, "cause_agreement": 1.0}
    bad = {"cause_ok": False, "cause_reason": "cause agreement 0.25 < floor 0.6", "cause_agreement": 0.25}
    assert calibration.combine(out_ok, good)["calibrated"] is True
    assert calibration.combine(out_ok, bad)["calibrated"] is False
    r = calibration.combine(out_bad, good)
    assert r["calibrated"] is False and "catch rate" in r["reason"]
    assert calibration.combine(out_ok, None) == out_ok  # evidence off: the old rule


def test_parse_reply_reads_causes():
    v, c = calibration.parse_reply(json.dumps({"verdicts": [
        {"run": 1, "verdict": "fail", "cause": "spec-misread"},
        {"run": 2, "verdict": "fail", "cause": "made-up-class"},
        {"run": 3, "verdict": "pass", "cause": None}]}))
    assert v == {1: "fail", 2: "fail", 3: "pass"} and c == {1: "spec-misread", 2: "other"}
    assert calibration.parse_verdicts('{"verdicts": [{"run": 1, "verdict": "pass"}]}') == {1: "pass"}


# ---- 4. scrub ---------------------------------------------------------------------------------------
def test_findings_that_quote_the_evidence_are_scrubbed():
    ev = ["Reference connections no answer net reproduces:\n"
          "  - 1x net with [2x nfet_01v8 d/s, 1x pfet_01v8 gate]; closest answer net mid lacks [1x pfet_01v8 gate]"]
    verdicts = {"gpt": {"findings": [{"what_happened": "It wired [2x nfet_01v8 d/s, 1x pfet_01v8 gate] wrong.",
                                      "root_cause": "no check", "general_fix": "re-check every gate",
                                      "expected": "x"}]}}
    n = evidence.scrub_findings(verdicts, evidence.terms(ev))
    f = verdicts["gpt"]["findings"][0]
    assert n == 1 and "nfet_01v8 d/s" not in f["what_happened"] and evidence.SCRUB_MARK in f["what_happened"]
    assert f["general_fix"] == "re-check every gate"


# ---- 5. end to end (fake models) ----------------------------------------------------------------------
class _EvStub(_FullStub):
    def grader_evidence(self, detail):
        return "EVIDENCE-MARK: connection list differs"


def _run(tmp_path, fm):
    out = tmp_path / "run"
    cfg = _cfg(out, split_mode="functional", search_from_h0_fails=False, k_search=2, k_ab=3, k_final=2,
               rounds=1, max_candidates=1, fixer_attempts=3, n_boot=200, prior_h0={"by_task": BY_TASK},
               full_method=fm, profile="functional-v1")
    lp = Loop(_EvStub(), cfg)
    return lp, lp.run(), out


def test_full_method_jury_reads_grader_evidence_in_calibration_and_mining(tmp_path):
    lp, res, out = _run(tmp_path, json.loads(json.dumps(FM)))
    assert res["status"] == "complete", res.get("halted")
    cal = json.loads((out / "calibration.json").read_text())
    assert cal["grader_evidence"] is True and cal["floors"]["cause_floor"] == 0.6
    assert cal["counted"] == ["claude", "gpt", "kimi"]
    assert cal["seats"]["claude"]["cause_agreement"] == 1.0 and "rule_with_evidence" in cal
    cp = (out / "jury" / "calibration_prompt_batch0.txt").read_text()
    assert "EVIDENCE-MARK" in cp and evidence.HEADER in cp
    mp = (out / "jury" / "prompt.txt").read_text()
    assert "EVIDENCE-MARK" in mp and evidence.HEADER in mp
    j = json.loads((out / "jury.json").read_text())
    assert j["grader_evidence"] is True and j["evidence_lines_scrubbed"] == 0
    md = (out / "results.md").read_text()
    assert "cause agreement" in md and "evidence-reading check" in md
    # the evidence never reaches the fixer
    assert all("EVIDENCE-MARK" not in json.dumps(c) for c in lp.llm.calls if c["role"].startswith("fixer"))


def test_grader_evidence_off_keeps_the_transcript_only_jury(tmp_path):
    fm = json.loads(json.dumps(FM))
    fm["jury"] = {"grader_evidence": False}
    _, res, out = _run(tmp_path, fm)
    assert res["status"] == "complete"
    assert "EVIDENCE-MARK" not in (out / "jury" / "prompt.txt").read_text()
    cal = json.loads((out / "calibration.json").read_text())
    assert cal["grader_evidence"] is False and "cause_agreement" not in cal["seats"]["claude"]


# ---- 6. the functional config and its pre-registration amendment ------------------------------------
def test_functional_config_registers_grader_evidence_and_the_amendment():
    import hashlib

    d = json.loads((REPO / "src/pdrl_loop/configs/functional_sganalog_one.json").read_text())
    assert d["full_method"]["jury"] == {"grader_evidence": True}
    assert d["full_method"]["calibration"]["cause_floor"] == 0.6
    # the existing floors are unchanged (not lowered)
    c = d["full_method"]["calibration"]
    assert (c["catch_floor"], c["kept_pass_floor"], c["min_fail"], c["min_pass"]) == (0.6, 0.6, 4, 4)
    text = (REPO / d["prereg_path"]).read_text()
    assert hashlib.sha256(text.encode()).hexdigest() == d["prereg_sha256"]
    assert "sganalog-15-3faf476" in text and "the jury reads the grader's evidence" in text.lower()
    assert "cause agreement" in text.lower() and "no floor was lowered" in text.lower()
    assert "6b1c03fc5b83380ba6bc464afc11243c47ca9772b80972aeff76d371b2ca8f66" in text  # the superseded hash
