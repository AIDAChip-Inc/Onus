"""Propose: a 3-vendor jury reads the STRIPPED search transcripts and returns findings.

Judges (HTTP, each with a hard output-token cap under the cost guard):
  claude  claude-opus-5-5 (Anthropic API, direct or OpenRouter route), thinking adaptive + effort
  gpt     gpt-6-sol       (OpenAI chat completions, max_completion_tokens)
  kimi    kimi-k3         (Moonshot chat completions, max_tokens)
The CLI forms used for the plan review (``codex exec -m gpt-6-sol``, ``kimi -p`` with
kimi-k3) have no hard budget flag, so they are refused here (cost.CapUnenforceable).

Agreement rule (2 of 3 SEATS): each finding carries one category from a FIXED taxonomy; a
category is AGREED when at least 2 of the 3 seats (claude, gpt, kimi) flagged it. A seat
that did not answer (error, unparseable reply) is a missing vote, never a "no". "other"
never counts toward agreement. Quorum: at least 2 seats answered; the loop retries the
silent seats once, and a jury still short of quorum is recorded as ``jury_quorum_failed``
and the round is skipped (no fixer). The jury is NOT called when the search runs have no
failure (``no_failures``, loop.Loop._jury).
"""

from __future__ import annotations

import json

from pdrl_loop.llm import parse_json_obj
from pdrl_loop.transcript import assert_clean

TAXONOMY = (
    "spec-misread",
    "no-self-verification",
    "interface-mismatch",
    "tool-misuse",
    "incomplete-deliverable",
    "premature-stop",
    "environment-handling",
    "other",
)
JUDGE_MODELS = {"claude": "claude-opus-5-5", "gpt": "gpt-6-sol", "kimi": "kimi-k3"}
SEATS = tuple(JUDGE_MODELS)
#: Agreeing seats needed for a class, and answering seats needed for a valid jury.
QUORUM = 2

PROMPT = """You are one of three independent judges improving an AI coding agent's HARNESS
(its system prompt, skills and tool notes), not the model. Below are transcripts of the
agent on held-in search tasks. Test and grader output has been removed; you only see the
agent's own actions and whether each run passed or failed.

Current harness text:
<<<HARNESS
{harness}
HARNESS>>>

Transcripts:
{transcripts}

Return ONLY a JSON object:
{{"findings": [{{"category": one of {taxonomy},
                "summary": "one sentence: the behaviour that cost the run",
                "evidence": "which run(s) and what the agent did (no task-specific secrets)",
                "general_fix": "a harness change that would help on ANY task of this kind"}}]}}
Rules: at most 3 findings, most important first; a general_fix must not name any task,
module, file name or test from these transcripts; if nothing generalisable, return
{{"findings": []}}.
"""


def build_prompt(
    harness_text: str, views: list[tuple[str, str]], snippets: list[str]
) -> str:
    blocks = []
    for i, (label, text) in enumerate(views, 1):
        blocks.append(f"=== run {i} ({label}) ===\n{text}")
    body = "\n\n".join(blocks)
    assert_clean(body, snippets)  # fail closed if any grader output survived stripping
    return PROMPT.format(
        harness=harness_text or "(empty: stock agent prompt)",
        transcripts=body,
        taxonomy=json.dumps(list(TAXONOMY)),
    )


def call_judges(
    llm,
    prompt: str,
    *,
    judges=("claude", "gpt", "kimi"),
    max_tokens: int = 8000,
    effort: str = "high",
) -> dict:
    out = {}
    for j in judges:
        try:
            r = llm.call(
                f"judge-{j}",
                JUDGE_MODELS[j],
                prompt,
                max_tokens=max_tokens,
                effort=effort,
            )
            try:
                parsed = parse_json_obj(r.text)
                findings = [
                    f for f in parsed.get("findings") or [] if isinstance(f, dict)
                ]
                for f in findings:
                    if f.get("category") not in TAXONOMY:
                        f["category"] = "other"
                err = None
            except ValueError as exc:
                findings, err = [], f"unparseable reply: {exc}"
            out[j] = {
                "findings": findings,
                "error": err,
                "model": r.model,
                "route": r.route,
                "cost_usd": r.cost_usd,
                "tokens": r.tokens,
                "wall_s": r.wall_s,
                "request_id": r.request_id,
                "raw_text": r.text,
            }
        except Exception as exc:  # noqa: BLE001 - CapExceeded / HTTP / unpriced: recorded, judge absent
            out[j] = {
                "findings": [],
                "error": f"{type(exc).__name__}: {exc}",
                "error_class": type(exc).__name__,
                "request_id": getattr(exc, "request_id", None),
                "raw_text": None,
            }
    return out


def agree(verdicts: dict) -> dict:
    seats = sorted(set(SEATS) | set(verdicts))
    answered = [j for j, v in verdicts.items() if not v.get("error")]
    votes: dict[str, list[str]] = {}
    for j in answered:
        for cat in {f["category"] for f in verdicts[j]["findings"]}:
            if cat != "other":
                votes.setdefault(cat, []).append(j)
    agreed = sorted(
        ((c, js) for c, js in votes.items() if len(js) >= QUORUM),
        key=lambda x: (-len(x[1]), TAXONOMY.index(x[0])),
    )
    findings = (
        [
            {
                "category": cat,
                "judges": sorted(js),
                "supporting": [
                    f
                    for j in js
                    for f in verdicts[j]["findings"]
                    if f["category"] == cat
                ],
            }
            for cat, js in agreed
        ]
        if len(answered) >= QUORUM
        else []
    )
    return {
        "rule": f"{QUORUM} of {len(seats)} seats on a fixed taxonomy category; 'other' "
        f"excluded; quorum {QUORUM} answering seats",
        "seats": seats,
        "quorum": len(answered) >= QUORUM,
        "answered": answered,
        "votes": votes,
        "agreed_categories": [c for c, _ in agreed],
        "top": findings[0] if findings else None,
        # every agreed class, most votes first (multi-candidate rounds take up to N of them)
        "agreed": findings,
    }


def fake_judge_reply(role: str, prompt: str) -> str:
    """Deterministic $0 judges: claude + gpt agree on self-verification; kimi differs."""
    if role == "judge-kimi":
        f = [
            {
                "category": "spec-misread",
                "summary": "Agent skimmed the spec.",
                "evidence": "run 1",
                "general_fix": "Restate the requirements before coding.",
            }
        ]
    else:
        f = [
            {
                "category": "no-self-verification",
                "summary": "Agent did not check its output against the spec.",
                "evidence": "run 1",
                "general_fix": "Before finishing, re-read the specification and check "
                "every required behaviour.",
            }
        ]
    return json.dumps({"findings": f})
