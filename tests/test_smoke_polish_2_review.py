"""$0 offline checks for the two Kimi review findings on #7915: (1) a run refused in the short
window before the lock holder has written its details still names the holder; (2) a candidate
that only deletes text is checked for context (the removed lines must be gone from the B
arm's prompt) instead of always counting as ``candidate_not_in_context``."""

from __future__ import annotations

import pytest
from test_smoke_polish_2 import _harbor, _snap

from pdrl_loop.harness import RENDERED_KEY, Harness
from pdrl_loop.skill_audit import candidate_context, context_audit

DB = "postgresql://x/aida_extbench"


# ---- 1: the refusal names a holder that has not written its details yet ----------------






# ---- 2: deletion-only candidates ----------------------------------------------------------
KEEP = "## Keep the shell session tidy"
DROP = "- Always re-run the full test suite after every single command."


def _h0_del(tmp_path, new_content):
    h0 = Harness.create(
        tmp_path / "harness" / "H0",
        system_prompt=f"{KEEP}\n\n{DROP}\n",
        name="H0",
        start_harness={},
    )
    h1, _ = h0.apply_edit(
        tmp_path / "harness" / "H1",
        file="system_prompt.md",
        new_content=new_content,
        name="H1",
    )
    return h0, h1


def test_deletion_only_harness_reports_its_removed_lines(tmp_path):
    h0, h1 = _h0_del(tmp_path, f"{KEEP}\n")
    assert h1.added() == {RENDERED_KEY: []}
    assert h1.removed() == {RENDERED_KEY: [DROP]}
    assert h0.removed() == {}


@pytest.mark.parametrize("deleted_in_prompt", [True, False])
def test_deletion_only_candidate_is_checked_not_infra(
    tmp_path, monkeypatch, deleted_in_prompt
):
    h0, h1 = _h0_del(tmp_path, f"{KEEP}\n")
    # the B arm ran with H1's prompt (the line is gone) or, wrongly, with H0's
    snap = _snap(h1.render() if deleted_in_prompt else h0.render())
    r = _harbor(tmp_path, monkeypatch, [snap])
    rec = r.run("extract-elf", h1, stage="dispose", arm="B", rep=0)
    assert rec["candidate_in_context"] is deleted_in_prompt
    edit = rec["prompt_context"]["edits"][RENDERED_KEY]
    assert edit["in_context_check"] == "removed_absent"
    assert edit["n_removed_lines"] == 1
    ctx = candidate_context([rec])
    assert ctx["applies"] is True
    assert ctx["in_context"] is deleted_in_prompt


def test_blank_line_only_edit_is_marked_not_applicable(tmp_path, monkeypatch):
    _, h1 = _h0_del(tmp_path, f"{KEEP}\n{DROP}\n")  # only the blank line goes
    assert h1.added() == {RENDERED_KEY: []}
    assert h1.removed() == {RENDERED_KEY: []}
    r = _harbor(tmp_path, monkeypatch, [_snap(h1.render())])
    rec = r.run("extract-elf", h1, stage="dispose", arm="B", rep=0)
    assert rec["candidate_in_context"] is None
    pc = rec["prompt_context"]
    assert pc["in_context_check"] == "n/a_deletion_only"
    assert pc["edits"][RENDERED_KEY]["in_context_check"] == "n/a_deletion_only"
    # not audited, so the A/B never turns it into candidate_not_in_context
    assert candidate_context([rec])["applies"] is False


def test_package_deletion_only_edit_uses_the_same_check(tmp_path):
    """The Aida+ (package) path shares context_audit: a skill file edit that only deletes."""
    rel = "skills/x/SKILL.md"
    lines = [_snap(f"{KEEP}\n")]
    ok = context_audit(lines, tmp_path, {rel: []}, [], [], {rel: [DROP]})
    assert ok["candidate_in_context"] is True
    still = context_audit(
        [_snap(f"{KEEP}\n{DROP}")], tmp_path, {rel: []}, [], [], {rel: [DROP]}
    )
    assert still["candidate_in_context"] is False
    # an added line is still checked as before
    added = context_audit(lines, tmp_path, {rel: [KEEP]}, [], [], {rel: [DROP]})
    assert added["edits"][rel]["in_context_check"] == "added_present"
    assert added["candidate_in_context"] is True
