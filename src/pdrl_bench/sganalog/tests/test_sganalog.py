"""SGAnalog adapter tests ($0, no model).

Each test names the property it protects:
* the loader enumerates the frozen upstream task lists (83 = 17 sizing + 66
  transcription) and the reading slice is 5 + 5;
* no agent-visible text or starter file carries solution content (the human
  sizes, the ground-truth netlist, the deck's DUT block, the canary);
* the grader passes gold and fails a wrong answer, on one task of each kind.

Needs the pinned upstream checkout ($EXT_BENCH_ROOT/src/sganalog) and the grader
venv; skips otherwise. Run from the repo root:
``$EXT_BENCH_PYTHON -m pytest src/pdrl_bench/sganalog/tests``.
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest

from pdrl_bench.ext_common.env import bench_python, src_root
from pdrl_bench.sganalog import READING_SLICE, make_adapter
from pdrl_bench.sganalog.adapter import (
    PINNED_COMMIT,
    SCHEMATIC_FILE,
    SIZING_FILE,
    TRANSCRIPTION_FILE,
)

UPSTREAM = src_root() / "sganalog"
pytestmark = pytest.mark.skipif(
    not (UPSTREAM / "eval/vlm/tasks.jsonl").is_file() or not Path(bench_python()).exists(),
    reason="pinned SGAnalog checkout or grader venv missing",
)
# Read from upstream at test time: the canary GUID literal never lives in a repo file.
_UUID_RE = r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}"
_canary_md = UPSTREAM / "CANARY.md"
_m = re.search(rf"canary GUID ({_UUID_RE})", _canary_md.read_text()) if _canary_md.is_file() else None
CANARY_GUID = _m.group(1) if _m else "<canary GUID missing from upstream CANARY.md>"


@pytest.fixture(scope="module")
def adapter():
    return make_adapter(upstream_dir=UPSTREAM)


@pytest.fixture(scope="module")
def tasks(adapter):
    return {t.ref: t for t in adapter.load({})}


def test_pinned_checkout_and_license(adapter):
    import subprocess

    head = subprocess.run(["git", "-C", str(UPSTREAM), "rev-parse", "HEAD"],
                          capture_output=True, text=True, check=True).stdout.strip()
    assert head == PINNED_COMMIT
    adapter.preflight()
    assert adapter.license_id == "Apache-2.0"


def test_loader_counts(tasks, adapter):
    assert len(tasks) == 83
    assert sum(t.category == "sizing" for t in tasks.values()) == 17
    assert sum(t.category == "transcription" for t in tasks.values()) == 66
    reading = adapter.load({"slice": "reading"})
    assert [t.ref for t in reading] == list(READING_SLICE)
    assert sum(t.category == "sizing" for t in reading) == 5
    assert len(adapter.load({"task": "transcription", "blinded": True, "limit": 3})) == 3


def test_recorded_blinded_refs_reload(adapter):
    """Replay/regrade pass the recorded Task.ref (``<id>_blind``); it must still load."""
    first = adapter.load({"task": "transcription", "blinded": True, "limit": 2})
    refs = [t.ref for t in reversed(first)]
    assert all(r.endswith("_blind") for r in refs)
    again = adapter.load({"task": "transcription", "blinded": True, "task_refs": refs})
    assert [t.ref for t in again] == refs
    raw = adapter.load({"task": "transcription", "blinded": True, "task_refs": [r.removesuffix("_blind") for r in refs]})
    assert [t.ref for t in raw] == refs


def test_sizing_prompt_has_no_solution(tasks):
    for t in (t for t in tasks.values() if t.category == "sizing"):
        ref = t.meta["upstream"]["reference"]
        assert _m is not None, "upstream CANARY.md has no canary GUID line"
        assert CANARY_GUID not in t.prompt and "canary GUID" not in t.prompt
        assert "PROMPT_S1" not in t.prompt and "Size this analog circuit" in t.prompt
        for line in t.prompt.splitlines():
            name = line.split()[0] if line.split() else ""
            if name in ref:  # a DUT device line: topology only, never a size
                assert not re.search(r"\b(L|W|nf|MF|mult|m)=", line), (t.ref, line)
        assert SIZING_FILE in t.prompt


def test_transcription_prompt_and_starters_have_no_solution(tasks, adapter):
    prompts = {t.prompt for t in tasks.values() if t.category == "transcription"}
    assert len(prompts) == 1  # one fixed upstream prompt (PROMPT_V1) for all 66
    prompt = prompts.pop()
    assert "Transcribe this analog schematic into a SPICE netlist." in prompt
    assert SCHEMATIC_FILE in prompt and TRANSCRIPTION_FILE in prompt
    t = tasks["vlm002"]
    files = adapter.starter_files(t)
    assert set(files) == {SCHEMATIC_FILE}
    assert files[SCHEMATIC_FILE][:8] == b"\x89PNG\r\n\x1a\n"
    gt = (UPSTREAM / t.meta["upstream"]["gt_netlist"]).read_text(errors="ignore")
    for line in gt.splitlines():
        if line[:1] in "XxMm" and len(line.split()) > 3:
            assert line.strip() not in prompt


def test_transcription_grader_gold_pass_and_wrong_fail(tasks, adapter, tmp_path):
    t = tasks["vlm002"]
    gold = tmp_path / "gold"
    gold.mkdir()
    for k, v in adapter.oracle_files(t).items():
        (gold / k).write_text(v)
    g = adapter.grade(t, gold, "")
    assert g.passed and g.score == 1.0 and g.detail["source"] == TRANSCRIPTION_FILE

    # drop one device: the upstream comparator must reject it
    text = (gold / TRANSCRIPTION_FILE).read_text().splitlines()
    first_dev = next(i for i, ln in enumerate(text) if ln[:2].upper() == "XM")
    wrong = tmp_path / "wrong"
    wrong.mkdir()
    (wrong / TRANSCRIPTION_FILE).write_text("\n".join(text[:first_dev] + text[first_dev + 1:]))
    g2 = adapter.grade(t, wrong, "")
    assert not g2.passed and g2.score < 1.0

    # no file: falls back to the fenced final reply, as upstream grades it
    reply = tmp_path / "reply"
    reply.mkdir()
    g3 = adapter.grade(t, reply, (gold / TRANSCRIPTION_FILE).read_text())
    assert g3.passed and g3.detail["source"] == "final_reply"


def test_sizing_grader_gold_pass_and_no_answer_zero(tasks, adapter, tmp_path):
    t = tasks["sz001"]
    gold = tmp_path / "gold"
    gold.mkdir()
    for k, v in adapter.oracle_files(t).items():
        (gold / k).write_text(v)
    g = adapter.grade(t, gold, "")
    assert g.error is None and g.passed and g.score == 1.0
    assert g.detail["ref"]["converged"] and g.detail["model"]["converged"]

    empty = tmp_path / "empty"
    empty.mkdir()
    g0 = adapter.grade(t, empty, "I cannot help with that.")
    assert not g0.passed and g0.score == 0.0  # upstream: no sizes -> 0, never the human deck
