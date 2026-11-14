"""$0 tests for the jury's grader-leak guard (analogcoder-5-b76f49d round 3 crash).

The AnalogCoder grader captures the simulator's stdout in ``execution_error_info``, which
includes the "Unsupported Ngspice version 46" banner. The agent sees that same banner from its
own python/ngspice calls, so the guard flagged it as grader output that "survived stripping" and
the round-3 jury crashed the dispose stage. Lines the agent's own non-test tool calls printed are
environment output; real grader detail must still fail closed.
"""

from __future__ import annotations

import json

import pytest

from pdrl_loop.adapters import (
    batch_jury_snippets,
    jury_snippets,
    jury_view,
    save_transcripts,
)
from pdrl_loop.jury import build_prompt

BANNER = "Unsupported Ngspice version 46"
GRADER_ONLY = "Not enough peaks were detected to determine periodicity."


def _stream(calls: list[tuple[str, str]]) -> list[str]:
    """Claude CLI stream-json lines: one Bash call + its tool_result per (command, output)."""
    lines = []
    for i, (cmd, out) in enumerate(calls):
        tid = f"toolu_{i}"
        lines.append(
            json.dumps(
                {
                    "type": "assistant",
                    "message": {
                        "content": [
                            {
                                "type": "tool_use",
                                "id": tid,
                                "name": "Bash",
                                "input": {"command": cmd},
                            }
                        ]
                    },
                }
            )
        )
        lines.append(
            json.dumps(
                {
                    "type": "user",
                    "message": {
                        "content": [
                            {"type": "tool_result", "tool_use_id": tid, "content": out}
                        ]
                    },
                }
            )
        )
    lines.append(json.dumps({"type": "result", "result": "done"}))
    return lines


def _rec(tmp_path, calls, detail, task="p16"):
    rec = {
        "stage": "search_r3",
        "arm": "inc",
        "task": task,
        "rep": 0,
        "passed": False,
        "grade_detail": detail,
    }
    return save_transcripts(tmp_path, rec, _stream(calls))


def _detail(info: str) -> dict:
    return {
        "stage": "simulation",
        "execution_error": 1,
        "execution_error_info": info,
        "design_file": "analogcoder_design.py",
    }


def test_banner_the_agent_printed_itself_is_not_a_leak(tmp_path):
    rec = _rec(
        tmp_path,
        [
            (
                "python t.py 2>&1 | tail -8",
                f"{BANNER}\nTraceback (most recent call last):",
            )
        ],
        _detail(f"{GRADER_ONLY}\n{BANNER}\n"),
    )
    snips = jury_snippets(rec)
    assert BANNER not in snips
    assert GRADER_ONLY in snips  # grader-only text is still guarded
    build_prompt("", [("fail", jury_view(rec))], snips)  # no RuntimeError


def test_old_guard_would_have_crashed_on_the_same_record(tmp_path):
    """Witness: the unfiltered snippets reproduce the production crash."""
    from pdrl_loop.transcript import grade_snippets

    rec = _rec(
        tmp_path,
        [("python t.py", BANNER)],
        _detail(f"{GRADER_ONLY}\n{BANNER}\n"),
    )
    with pytest.raises(RuntimeError, match="survived stripping"):
        build_prompt(
            "", [("fail", jury_view(rec))], grade_snippets(rec["grade_detail"])
        )


def test_grader_text_injected_into_the_view_still_fails_closed(tmp_path):
    rec = _rec(tmp_path, [("python t.py", BANNER)], _detail(f"{GRADER_ONLY}\n"))
    view = jury_view(rec) + f"\n[tool_result] {GRADER_ONLY}"
    with pytest.raises(RuntimeError, match="survived stripping"):
        build_prompt("", [("fail", view)], jury_snippets(rec))


def test_lines_from_test_commands_are_not_exempted(tmp_path):
    line = "simulated oscillation frequency below target band"
    rec = _rec(tmp_path, [("pytest tests/test_osc.py", line)], _detail(line))
    assert line in jury_snippets(rec)  # stripped output gives no exemption


def test_verdict_lines_the_agent_printed_are_not_exempted(tmp_path):
    line = "FAILED: vout swing mismatch against the expected range"
    rec = _rec(tmp_path, [("python check.py", line)], _detail(line))
    assert line in jury_snippets(rec)  # redacted in the view, so still guarded
    build_prompt("", [("fail", jury_view(rec))], jury_snippets(rec))


def test_partial_line_match_is_exempt_only_from_the_agents_own_non_test_output(tmp_path):
    """A snippet inside one line the agent's own tool printed is text the agent saw itself (the
    2026-11-14 SWE crash: a warning with a path prefix). The same partial line in a test run's
    output or a verdict line is stripped / redacted first, so it gives no exemption."""
    own = _rec(
        tmp_path,
        [("python t.py", f"note: {GRADER_ONLY} (my own guess)")],
        _detail(GRADER_ONLY),
    )
    assert GRADER_ONLY not in jury_snippets(own)
    test_run = _rec(
        tmp_path / "t",
        [("pytest tests/test_osc.py", f"note: {GRADER_ONLY} (my own guess)")],
        _detail(GRADER_ONLY),
    )
    assert GRADER_ONLY in jury_snippets(test_run)
    verdict = _rec(
        tmp_path / "v",
        [("python check.py", f"FAILED: {GRADER_ONLY}")],
        _detail(GRADER_ONLY),
    )
    assert GRADER_ONLY in jury_snippets(verdict)


def test_missing_raw_transcript_keeps_every_snippet(tmp_path):
    rec = _rec(tmp_path, [("python t.py", BANNER)], _detail(f"{BANNER}\n"))
    rec["transcript_raw"] = str(tmp_path / "gone.jsonl")
    assert BANNER in jury_snippets(rec)


# --- cross-run batch (paid run analogcoder-11-0ae1d91, 2026-11-11, jury crash) -----------------
# The jury text joins every run's view. Run B's grader captured the banner although B's agent
# never ran PySpice; run A's agent printed the banner itself. Per-run snippets kept B's banner,
# and it matched A's view: "grader output survived stripping (1 snippet(s))".


def _two_runs(tmp_path):
    a = _rec(
        tmp_path,
        [("python t.py 2>&1 | tail -5", f"{BANNER}\n3.75")],
        {},
        task="p8",
    )
    b = _rec(
        tmp_path / "b",
        [("ls", "analogcoder_design.py")],
        _detail(f"{GRADER_ONLY}\n{BANNER}\n"),
        task="p16",
    )
    return a, b


def test_per_run_snippets_reproduce_the_cross_run_crash(tmp_path):
    a, b = _two_runs(tmp_path)
    views = [("pass", jury_view(a)), ("fail", jury_view(b))]
    with pytest.raises(RuntimeError, match="survived stripping"):
        build_prompt("", views, jury_snippets(a) + jury_snippets(b))


def test_batch_snippets_exempt_a_line_any_agent_printed(tmp_path):
    a, b = _two_runs(tmp_path)
    snips = batch_jury_snippets([a, b])
    assert BANNER not in snips
    assert GRADER_ONLY in snips  # grader-only text of run B is still guarded
    build_prompt("", [("pass", jury_view(a)), ("fail", jury_view(b))], snips)


def test_batch_grader_text_in_another_view_still_fails_closed(tmp_path):
    a, b = _two_runs(tmp_path)
    leaked = jury_view(a) + f"\n[tool_result] {GRADER_ONLY}"
    with pytest.raises(RuntimeError, match="survived stripping"):
        build_prompt(
            "", [("pass", leaked), ("fail", jury_view(b))], batch_jury_snippets([a, b])
        )


def test_batch_verdict_lines_any_agent_printed_are_not_exempted(tmp_path):
    line = "FAILED: vout swing mismatch against the expected range"
    a = _rec(tmp_path, [("python check.py", line)], {}, task="p8")
    b = _rec(tmp_path / "b", [("ls", "x")], _detail(line), task="p16")
    assert line in batch_jury_snippets([a, b])


# --- prefixed echo (paid run swebench-verified-3-5201534, 2026-11-14, calibration jury crash) ---
# The verifier's traceback tail ends in a bare "DeprecationWarning: ..." line; the agent's own
# sympy import printed the same warning with a "/testbed/...py:3: " prefix. Whole-line equality
# missed it, the substring check in assert_clean hit it, and the calibration jury halted.

DEPREC = (
    "DeprecationWarning: Using or importing the ABCs from 'collections' instead of from "
    "'collections.abc' is deprecated since Python 3.3, and in 3.10 it will stop working"
)


def _swe_runs(tmp_path):
    a = _rec(
        tmp_path,
        [('python -c "import sympy"', f"/testbed/sympy/core/basic.py:3: {DEPREC}\n  from x import y")],
        _detail(f'    warnings.warn("Using or importing the ABCs")\n{DEPREC}\n{GRADER_ONLY}\n'),
        task="sympy-13852",
    )
    b = _rec(tmp_path / "b", [("ls", "setup.py")], {}, task="django-10554")
    return a, b


def test_snippet_inside_an_agent_printed_line_is_exempt(tmp_path):
    a, b = _swe_runs(tmp_path)
    for snips in (jury_snippets(a), batch_jury_snippets([a, b])):
        assert DEPREC not in snips
        assert GRADER_ONLY in snips  # grader-only text is still guarded
        build_prompt("", [("fail", jury_view(a)), ("pass", jury_view(b))], snips)


def test_snippet_inside_agent_line_still_fails_closed_when_grader_text_leaks(tmp_path):
    a, b = _swe_runs(tmp_path)
    leaked = jury_view(b) + f"\n[tool_result] {GRADER_ONLY}"
    with pytest.raises(RuntimeError, match="survived stripping"):
        build_prompt("", [("fail", jury_view(a)), ("pass", leaked)], batch_jury_snippets([a, b]))


def test_snippet_spanning_two_agent_lines_is_not_exempt(tmp_path):
    first, second = "alpha environment output line one", "beta environment output line two"
    a = _rec(tmp_path, [("python t.py", f"{first}\n{second}")], _detail(f"{first} {second}\n"))
    assert f"{first} {second}" in jury_snippets(a)
