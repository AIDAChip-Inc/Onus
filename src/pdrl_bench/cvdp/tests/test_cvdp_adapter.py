"""CVDP adapter tests ($0, no model).

Pure-logic tests always run. Tests that need the pinned upstream clone / HF file
under ``EXT_BENCH_ROOT/src`` (never vendored into the repo) or the CVDP grader
venv skip cleanly when those are absent (e.g. CI).

Run from the repo root: ``$EXT_BENCH_PYTHON -m pytest src/pdrl_bench/cvdp/tests``.
"""
from __future__ import annotations

import re
import shutil
from pathlib import Path

import pytest

from pdrl_bench.cvdp import data as cvdp_data
from pdrl_bench.cvdp.adapter import READING_SLICE, CvdpAdapter
from pdrl_bench.cvdp.harness import _relocate, cvdp_python, native_support
from pdrl_bench.cvdp.metrics import KNOWN_UPSTREAM_DEFECTS, task_metrics, upstream_report
from pdrl_bench.ext_common.adapter import OracleUnavailable
from pdrl_bench.ext_common.env import ext_bench_root

_HAVE_DATASET = (cvdp_data.dataset_dir() / cvdp_data.NONAGENTIC_NC_FILE).is_file()
_HAVE_REPO = (cvdp_data.repo_dir() / cvdp_data.EXAMPLE_FILES[0]).is_file()
_HAVE_SIM = cvdp_python().exists() and shutil.which("iverilog") is not None

needs_dataset = pytest.mark.skipif(not _HAVE_DATASET, reason="pinned CVDP HF file not in EXT_BENCH_ROOT")
needs_repo = pytest.mark.skipif(not _HAVE_REPO, reason="pinned cvdp_benchmark clone not in EXT_BENCH_ROOT")
needs_sim = pytest.mark.skipif(not _HAVE_SIM, reason="CVDP grader venv / iverilog missing")


# ---------------------------------------------------------------- pure logic


def test_relocate_rewrites_only_absolute_container_paths():
    issue = Path("/x/issue")
    s = "VERILOG_SOURCES = /code/rtl/a.sv; PYTHONPATH=/src; cache=/rundir/harness/.cache ./src/ a/src/b"
    out = _relocate(s, issue)
    assert "/x/issue/rtl/a.sv" in out
    assert "PYTHONPATH=/x/issue/src" in out
    assert "/x/issue/_rundir/harness/.cache" in out
    assert "./src/" in out and "a/src/b" in out  # relative paths untouched


def test_native_support_rejects_custom_images_and_runtime_installs():
    stock = "services:\n  direct:\n    image: __OSS_SIM_IMAGE__\n    command: pytest /src/test_runner.py\n"
    assert native_support({"docker-compose.yml": stock})[0]
    built = "services:\n  direct:\n    build: .\n    command: pytest /src/test_runner.py\n"
    assert native_support({"docker-compose.yml": built, "Dockerfile": "FROM __OSS_SIM_IMAGE__\n"})[0]
    assert not native_support({"docker-compose.yml": built, "Dockerfile": "FROM __OSS_SIM_IMAGE__\nRUN pip install x\n"})[0]
    pip = stock.replace("pytest", "sh -c 'pip install aes && pytest")
    assert not native_support({"docker-compose.yml": pip})[0]
    assert not native_support({"docker-compose.yml": stock.replace("__OSS_SIM_IMAGE__", "__VERIF_EDA_IMAGE__")})[0]
    assert not native_support({})[0]


def test_answer_fallback_matches_upstream_parse_model_response():
    # Upstream single-file rule: the FIRST fenced block, else the whole stripped text.
    ans = "Here:\n```systemverilog\nmodule m(); endmodule\n```\n```text\nnotes\n```\n"
    assert CvdpAdapter._from_answer(ans).strip() == "module m(); endmodule"
    first_not_module = "```text\nnotes\n```\n```systemverilog\nmodule m(); endmodule\n```\n"
    assert CvdpAdapter._from_answer(first_not_module).strip() == "notes"
    assert CvdpAdapter._from_answer("  module raw(); endmodule \n") == "module raw(); endmodule"
    assert CvdpAdapter._from_answer("") is None and CvdpAdapter._from_answer("   ") is None


def test_task_metrics_follow_upstream_test_and_problem_rules():
    # One harness compose service = one upstream "test"; a problem passes iff every test exits 0.
    ok = task_metrics(task_ref="x", category="cid003", difficulty="easy", service_rcs=[0, 0], n_services=2)
    assert ok["problem_passed"] and (ok["passed_tests"], ok["total_tests"]) == (2, 2)
    bad = task_metrics(task_ref="x", category="cid003", difficulty="easy", service_rcs=[0, 1], n_services=2)
    assert not bad["problem_passed"] and (bad["passed_tests"], bad["total_tests"]) == (1, 2)
    # No candidate: upstream still runs every service on the missing file -> all fail.
    none = task_metrics(task_ref="x", category="cid002", difficulty="hard", service_rcs=None, n_services=3)
    assert not none["problem_passed"] and (none["passed_tests"], none["total_tests"]) == (0, 3)
    # Harness never produced a service result (infra error): never a pass.
    assert not task_metrics(task_ref="x", category=None, difficulty=None, service_rcs=[], n_services=1)["problem_passed"]
    defect = next(iter(KNOWN_UPSTREAM_DEFECTS))
    assert task_metrics(task_ref=defect, category="cid003", difficulty="medium",
                        service_rcs=[1], n_services=1)["known_upstream_defect"]


def _att(ref, rep, passed, cat="cid003", diff="easy", rcs=(0,), error=None):
    tm = task_metrics(task_ref=ref, category=cat, difficulty=diff,
                      service_rcs=list(rcs) if passed else [1] * len(rcs), n_services=len(rcs))
    return {"task_ref": ref, "category": cat, "passed": passed, "error": error,
            "extra": {"rep": rep, "grade_detail": {"upstream": tm}}}


def test_upstream_report_pass_at_k_and_category_rows():
    defect = next(iter(KNOWN_UPSTREAM_DEFECTS))
    atts = [
        _att("a", 0, True), _att("a", 1, False), _att("a", 2, True), _att("a", 3, True), _att("a", 4, False),
        *[_att("b", r, False, cat="cid002", diff="medium") for r in range(5)],
        *[_att(defect, r, False, diff="medium") for r in range(5)],
        _att("c", 0, True, error="grader: boom"),  # errored attempts are unscored, as in runner.summarize
    ]
    rep = upstream_report(atts)
    assert rep["n_samples"] == 5 and rep["paper_sampling"] == {"n": 5, "k": 1}
    assert rep["problems"]["a"]["pass@1"] == pytest.approx(3 / 5)  # 1-(1-c/n)^1 == c/n
    assert "c" not in rep["problems"]
    assert rep["categories"]["cid003"]["easy"]["Passed Problems (%)"] == pytest.approx(60.0)
    assert rep["categories"]["cid003"]["all"]["Total Problems"] == 2
    assert rep["categories"]["cid002"]["medium"]["Passed Problems"] == 0
    assert rep["overall"]["Total Problems"] == 3
    assert rep["overall"]["Pass@1 (%)"] == pytest.approx(20.0)
    ex = rep["excluding_known_upstream_defects"]
    assert ex["excluded"] == [defect] and ex["Total Problems"] == 2
    assert ex["Passed Problems (%)"] == pytest.approx(30.0)
    assert rep["overall"]["Passed Tests"] == 3 and rep["overall"]["Total Tests"] == 15
    # upstream run_reporter formula at k=2: 1 - (1 - c/n)^2
    assert upstream_report(atts, k=2)["problems"]["a"]["pass@2"] == pytest.approx(1 - (2 / 5) ** 2)


def test_upstream_report_rebuilds_block_for_runs_graded_before_it_existed():
    legacy = {"task_ref": "a", "category": "cid002", "passed": True, "error": None,
              "extra": {"rep": 0, "grade_detail": {"services": [{"name": "direct", "rc": 0}]}}}
    rep = upstream_report([legacy])
    assert rep["overall"]["Passed Problems"] == 1 and rep["categories"]["cid002"]["unknown"]["Total Tests"] == 1


# ---------------------------------------------------------------- loader


@needs_dataset
def test_loader_counts_and_license_exclusions():
    pts = cvdp_data.load_datapoints("dataset")
    assert len(pts) == 298  # 302 rows minus the 4 "License not specified" family rows
    assert not any(cvdp_data.family(p.id) in cvdp_data.EXCLUDED_FAMILIES for p in pts)
    a = CvdpAdapter()
    assert [t.ref for t in a.load({})] == list(READING_SLICE)
    eligible = a.load({"set": "all"})
    assert len(eligible) == 159
    assert {t.category for t in eligible} == {"cid002", "cid003"}
    assert len(a.load({"set": "all", "limit": 3})) == 3


def _harness_lines(dp) -> set[str]:
    lines: set[str] = set()
    for rel, txt in dp.harness.items():
        if rel.endswith(".py"):
            lines |= {ln.strip() for ln in txt.splitlines() if len(ln.strip()) >= 30}
    return lines


@needs_dataset
def test_prompt_and_starters_never_contain_harness_or_gold():
    a = CvdpAdapter()
    for t in a.load({}):
        dp = a._point(t)
        assert dp.prompt in t.prompt, "task prompt must be the datapoint's own text, verbatim"
        starters = a.starter_files(t)
        assert set(starters) == set(dp.context)
        assert not any(k.startswith("src/") or k.endswith(("docker-compose.yml", ".env")) for k in starters)
        blob = t.prompt + "".join(starters.values())
        leaked = [ln for ln in _harness_lines(dp) if ln in blob and ln not in dp.prompt]
        assert not leaked, f"{t.ref}: harness lines leaked into the agent view: {leaked[:2]}"
        for name in dp.harness:
            if name.startswith("src/test_"):
                assert Path(name).name not in t.prompt
        with pytest.raises(OracleUnavailable):
            a.oracle_files(t)


@needs_repo
def test_example_gold_not_in_prompt():
    a = CvdpAdapter()
    for t in a.load({"set": "example"}):
        gold = a.oracle_files(t)
        body = [ln.strip() for g in gold.values() for ln in g.splitlines() if len(ln.strip()) >= 25]
        assert body and not any(ln in t.prompt for ln in body if "module" not in ln)
        assert not set(gold) & set(a.starter_files(t))


# ---------------------------------------------------------------- grader


@needs_repo
@needs_sim
def test_grader_gold_passes_and_empty_fails():
    root = ext_bench_root() / "test_tmp_cvdp"
    a = CvdpAdapter()
    t = next(t for t in a.load({"set": "example"}) if t.ref == "cvdp_copilot_lfsr_0001")
    ws = root / "gold" / "ws"
    if ws.exists():
        shutil.rmtree(ws)
    for rel, txt in {**a.starter_files(t), **a.oracle_files(t)}.items():
        (ws / rel).parent.mkdir(parents=True, exist_ok=True)
        (ws / rel).write_text(txt)
    g = a.grade(t, ws, "")
    assert g.error is None and g.passed, g.detail
    assert re.search(r"\d+ passed", g.detail["services"][0]["summary"])
    up = g.detail["upstream"]
    assert up["problem_passed"] is True and up["passed_tests"] == up["total_tests"] >= 1
    assert (up["category"], up["difficulty"]) == ("cid003", "easy")

    bad = root / "neg" / "ws"
    if bad.exists():
        shutil.rmtree(bad)
    (bad / "rtl").mkdir(parents=True)
    (bad / "rtl" / "lfsr_8bit.sv").write_text("// empty\n")
    g2 = a.grade(t, bad, "")
    assert g2.error is None and not g2.passed
    assert g2.detail["upstream"]["problem_passed"] is False

    none = root / "none" / "ws"
    none.mkdir(parents=True, exist_ok=True)
    g3 = a.grade(t, none, "")
    assert not g3.passed and g3.detail.get("missing_outputs") == ["rtl/lfsr_8bit.sv"]
    assert g3.detail["upstream"]["passed_tests"] == 0 and g3.detail["upstream"]["total_tests"] >= 1
    # Upstream writes a prose-only response verbatim as the file; it is graded and fails.
    g4 = a.grade(t, none, "I could not do it.")
    assert not g4.passed and g4.detail["found"] == {"rtl/lfsr_8bit.sv": "<answer text>"}


@needs_sim
def test_timeout_kills_the_whole_process_tree():
    import subprocess

    from pdrl_bench.cvdp.harness import run_harness

    root = ext_bench_root()
    compose = ("services:\n  direct:\n    image: __OSS_SIM_IMAGE__\n"
               "    command: sh -c 'sleep 37.25; true'\n")
    res = run_harness(root / "test_tmp_cvdp" / "timeout", context={}, candidate={},
                      harness={"docker-compose.yml": compose}, timeout_s=1)
    assert not res.passed and res.services[0].returncode == 124
    left = subprocess.run(["pgrep", "-f", "sleep 37.25"], capture_output=True, text=True).stdout
    assert not left.strip(), f"orphaned child survived the timeout: {left}"


def test_drifted_download_is_never_cached(tmp_path, monkeypatch):
    import hashlib
    import io

    good = b"pinned bytes"
    monkeypatch.setattr(cvdp_data, "dataset_dir", lambda: tmp_path)
    monkeypatch.setitem(cvdp_data.PINNED_SHA256, "f.jsonl", hashlib.sha256(good).hexdigest())
    payload = {"body": b"drifted bytes", "calls": 0}

    def fake_urlopen(url, timeout=None):
        payload["calls"] += 1
        return io.BytesIO(payload["body"])

    monkeypatch.setattr(cvdp_data.urllib.request, "urlopen", fake_urlopen)
    with pytest.raises(RuntimeError, match="not cached"):
        cvdp_data.ensure_dataset_file("f.jsonl")
    assert not (tmp_path / "f.jsonl").exists()
    payload["body"] = good  # the next call re-fetches instead of re-reading a bad cache
    assert cvdp_data.ensure_dataset_file("f.jsonl").read_bytes() == good
    assert payload["calls"] == 2


def test_upstream_report_counts_audit_invalid_attempts_as_failures():
    ok = _att("a", 0, True)
    bad = _att("b", 0, True)
    bad["extra"]["invalid"] = True
    rep = upstream_report([ok, bad])
    assert rep["problems"]["b"]["pass@1"] == 0.0 and rep["overall"]["Total Problems"] == 2
    assert rep["overall"]["Passed Problems"] == 1
