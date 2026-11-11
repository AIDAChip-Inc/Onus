"""Terminal-Bench 2.1 through the Harbor CLI (runs on an EC2 node with Docker).

One run = ``harbor run -d <dataset> -i <task> -a <agent> -m <model> --effort <e> -k 1 -n 1
-o <jobs> --job-name <name> --ak max_budget_usd=<ceiling> --ak append_system_prompt=<harness>
--ak max_turns=<n> --ak disable_web_search=... -y``. ``max_budget_usd`` is the claude-code
agent's own hard cap (harbor 0.25.0 ``agent schema claude-code``); the CostGuard reserves
the same ceiling before launch. The starting harness should be MILO's B12 (DeepAgents);
until its code is available the stock ``claude-code`` agent is used and RECORDED as the
start harness (see manifest.start_harness).

Verifier / test output (the trial's ``verifier/`` dir, reward files) is never read into
the transcript; the agent's own stream is stripped as for every dataset.
Oracle pool: ``harbor run -a oracle`` per task ($0 model spend; Docker time only).
Result parsing follows harbor 0.25 job layout (``<jobs>/<job>/<trial>/result.json``);
Exercised live in the 2026-11-06 AWS smoke (1 full loop, $1.24).

Fixes after the smoke (report section 5): task ids get the ``terminal-bench/`` org prefix
harbor 0.25 needs; thinking / output limits are flags (``--max-output-tokens`` via
CLAUDE_CODE_MAX_OUTPUT_TOKENS, optional ``--max-thinking-tokens``; default thinking is the
CLI's adaptive mode with ``--effort``); the Claude Code CLI version is pinned
(``--ak version=``); cache-write and thinking tokens come from the agent's session
transcript; harbor runs with stdin from /dev/null; a run that never reached the agent
settles at $0; the route is per stage.
"""

from __future__ import annotations

import json
import os
import random
import shutil
import subprocess
import time
from pathlib import Path

from pdrl_loop.adapters import empty_tokens, route_for, save_transcripts
from pdrl_loop.cost import CostGuard, call_bound_usd
from pdrl_loop.leak import LeakTerms, add_task_id
from pdrl_loop.util import hash01, safe

TB_BASE_PROMPT = ""  # stock claude-code system prompt; harness text is APPENDED
TB_EXTRA_STRIP = [r"/tests/", r"run-tests\.sh", r"\bverifier\b", r"reward"]


DEFAULT_CLI_VERSION = "2.1.280"
TB_ORG = "terminal-bench"


def harbor_bin() -> str:
    return os.environ.get("HARBOR_BIN") or shutil.which("harbor") or "harbor"


def tb_id(ref: str) -> str:
    """harbor 0.25 needs ``<org>/<task>``; bare ids get the terminal-bench prefix."""
    return ref if "/" in ref else f"{TB_ORG}/{ref}"


def stream_tokens(lines: list[str]) -> dict | None:
    """Sum per-message usage (dedup by message id) from the agent's session JSONL."""
    from pdrl_loop.tracking import agent_calls_from_lines

    calls = agent_calls_from_lines(lines)
    if not calls:
        return None
    tot = {"input": 0, "cache_read": 0, "cache_write": 0, "output": 0, "thinking": 0}
    for c in calls:
        for k in tot:
            tot[k] += int(c["tokens"].get(k) or 0)
    tot["reasoning"] = tot["thinking"]
    return tot


def prompt_context(harness, lines: list[str]) -> dict:
    """Per run, as for Aida+ (skill_audit.context_audit): were the lines this harness's text
    adds against H0 in the system prompt the agent ran with (the session's ``prompt_snapshot``,
    which carries the appended text)? ``candidate_in_context`` is None for H0, else False
    unless every added line is in the captured prompt (no prompt captured: fail closed). The
    loop's A/B turns a candidate in no scored B run into ``candidate_not_in_context``."""
    from pdrl_loop.skill_audit import context_audit

    added = harness.added() if hasattr(harness, "added") else {}
    removed = harness.removed() if hasattr(harness, "removed") else {}
    return context_audit(lines, Path(harness.root), added, [], [], removed)


def _with_context(rec: dict, harness, lines: list[str]) -> dict:
    pc = prompt_context(harness, lines)
    rec["prompt_context"] = pc
    rec["candidate_in_context"] = pc["candidate_in_context"]
    return rec


class TerminalBench:
    kind = "tb"
    strip_cmd_patterns = (
        TB_EXTRA_STRIP  # same stripping as save_transcripts (jury_snippets)
    )

    def __init__(self, dataset: str) -> None:
        self.dataset = dataset
        self.name = f"tb:{dataset}"
        self._ids: list[str] = []

    def set_pool(self, ids: list[str]) -> None:
        self._ids = list(ids)

    def all_ids(self) -> list[str]:
        if not self._ids:
            raise RuntimeError(
                "terminal-bench needs --task-pool or --task-list (task names in the dataset)"
            )
        return list(self._ids)

    def base_system_prompt(self) -> tuple[str, dict]:
        return TB_BASE_PROMPT, {
            "source": "harbor claude-code agent (stock); MILO B12 not yet available",
            "agent": "claude-code",
        }

    def license(self) -> str | None:
        return "Apache-2.0 (terminal-bench); harbor Apache-2.0"

    def oracle_pool(
        self,
        *,
        seed: int,
        need: int,
        exclude: list[str],
        work: Path,
        oracle_run: Path | None = None,
        pool: list[str] | None = None,
        fake: bool = False,
    ) -> tuple[list[str], dict]:
        ids = [i for i in (pool or self.all_ids()) if i not in set(exclude)]
        if fake:
            return ids, {"source": "fake: oracle not run (needs Docker)"}
        rng = random.Random(seed)
        order = ids[:]
        rng.shuffle(order)
        passed, checked = [], []
        for t in order:
            if len(passed) >= need:
                break
            job = f"oracle-{safe(t)}"
            cmd = [
                harbor_bin(),
                "run",
                "-d",
                self.dataset,
                "-i",
                tb_id(t),
                "-a",
                "oracle",
                "-k",
                "1",
                "-n",
                "1",
                "-o",
                str(Path(work) / "jobs"),
                "--job-name",
                job,
                "-y",
                "-q",
            ]
            r = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=3600,
                stdin=subprocess.DEVNULL,
            )
            reward = _job_reward(Path(work) / "jobs" / job)
            ok = r.returncode == 0 and reward is not None and reward >= 1.0
            checked.append(
                {"task": t, "rc": r.returncode, "reward": reward, "passed": ok}
            )
            if ok:
                passed.append(t)
        return passed, {"source": "harbor oracle agent", "checked": checked}

    def leak_terms(self) -> LeakTerms:
        terms = LeakTerms()
        for t in self.all_ids():
            add_task_id(terms, t)
            add_task_id(terms, tb_id(t))
        return terms

    def runner(self, *, fake: bool, out: Path, guard: CostGuard, cfg: dict):
        return (
            FakeTBRunner(self, out, cfg["seed"])
            if fake
            else HarborRunner(self, out, guard, cfg)
        )


def _job_reward(job_dir: Path) -> float | None:
    for p in sorted(Path(job_dir).rglob("result.json")):
        try:
            d = json.loads(p.read_text())
        except (OSError, ValueError):
            continue
        vr = d.get("verifier_result") or {}
        rew = (vr.get("rewards") or {}).get("reward", vr.get("reward"))
        if isinstance(rew, (int, float)):
            return float(rew)
    return None


def _job_agent_info(job_dir: Path) -> dict:
    info = {"cost_usd": None, "tokens": empty_tokens(), "stream": []}
    for p in sorted(Path(job_dir).rglob("result.json")):
        try:
            d = json.loads(p.read_text())
        except (OSError, ValueError):
            continue
        ar = d.get("agent_result") or {}
        if ar:
            info["cost_usd"] = ar.get("cost_usd")
            info["tokens"] = {
                "input": ar.get("n_input_tokens") or 0,
                "cache_read": ar.get("n_cache_tokens") or 0,
                "cache_write": None,
                "output": ar.get("n_output_tokens") or 0,
                "reasoning": None,
                "thinking": None,
            }
            info["agent_result"] = True
    for p in sorted(Path(job_dir).rglob("*.jsonl")):
        if "verifier" in p.parts or "tests" in p.parts:
            continue
        if "agent" in p.parts or "claude" in p.name:
            info["stream"].extend(p.read_text(errors="replace").splitlines())
    return info


class FakeTBRunner:
    driver = "fake"

    def __init__(self, ds, out, seed):
        self.ds, self.out, self.seed = ds, Path(out), seed

    def run(self, ref, harness, *, stage, arm, rep):
        p = 0.45 + (0.35 if "re-read the specification" in harness.render() else 0.0)
        good = hash01(self.seed, stage, ref, rep, harness.sha) < p
        usage = {
            "input_tokens": 5,
            "cache_read_input_tokens": 1200,
            "cache_creation_input_tokens": 300,
            "output_tokens": 80,
            "output_tokens_details": {"thinking_tokens": 20},
        }
        lines = [
            # the CLI's session log carries the assembled system prompt (appended text included)
            json.dumps(
                {
                    "type": "attachment",
                    "attachment": {
                        "type": "prompt_snapshot",
                        "systemPrompt": ["You are a coding agent.", harness.render()],
                    },
                }
            ),
            json.dumps(
                {
                    "type": "user",
                    "timestamp": "2026-11-06T00:00:00.000Z",
                    "message": {"content": "task"},
                }
            ),
            json.dumps(
                {
                    "type": "assistant",
                    "requestId": "req_fake_tb_001",
                    "timestamp": "2026-11-06T00:00:02.500Z",
                    "message": {
                        "id": "msg_fake_tb_001",
                        "model": "fake-agent",
                        "usage": usage,
                        "content": [
                            {
                                "type": "tool_use",
                                "id": "t1",
                                "name": "Bash",
                                "input": {"command": "bash /tests/run-tests.sh"},
                            }
                        ],
                    },
                }
            ),
            json.dumps(
                {
                    "type": "user",
                    "message": {
                        "content": [
                            {
                                "type": "tool_result",
                                "tool_use_id": "t1",
                                "content": "FAILED tests/test_outputs.py::test_x",
                            }
                        ]
                    },
                }
            ),
            json.dumps({"type": "result", "result": "done" if good else "gave up"}),
        ]
        rec = {
            "stage": stage,
            "arm": arm,
            "harness": harness.name,
            "harness_sha": harness.sha,
            "task": ref,
            "rep": rep,
            "passed": good,
            "score": 1.0 if good else 0.0,
            "grade_error": None,
            "cost_usd": 0.0,
            "cost_metered": True,
            "tokens": stream_tokens(lines) or empty_tokens(),
            "wall_s": 0.0,
            "route": "fake",
            "model": "fake-agent",
            "harbor_task_id": tb_id(ref),
            "model_actual": "fake-agent",
            "effort": None,
            "driver": "fake",
            "start_harness": harness.manifest.get("start_harness"),
            "workspace": None,
            "error": None,
        }
        _with_context(rec, harness, lines)
        return save_transcripts(self.out, rec, lines, extra_cmd_patterns=TB_EXTRA_STRIP)


class HarborRunner:
    driver = "harbor-claude-code"

    def __init__(
        self, ds: TerminalBench, out: Path, guard: CostGuard, cfg: dict
    ) -> None:
        self.ds, self.out, self.guard, self.cfg = ds, Path(out), guard, cfg
        self.ceiling = float(cfg["run_ceiling_usd"])
        #: set by the loop before the final stage: the FIXED per-run ceiling of every final
        #: run, both arms (Loop._final_budget; cost.run_budget)
        self.final_run_budget_usd: float | None = None

    def build_cmd(
        self,
        ref,
        harness,
        *,
        job: str,
        jobs: Path,
        route: str,
        budget: float | None = None,
    ) -> list[str]:
        model = self.cfg["model"]
        cmd = [
            harbor_bin(),
            "run",
            "-d",
            self.ds.dataset,
            "-i",
            tb_id(ref),
            "-a",
            "claude-code",
            "-m",
            model,
            "-k",
            "1",
            "-n",
            "1",
            "-o",
            str(jobs),
            "--job-name",
            job,
            "-y",
            "-q",
            "--ak",
            f"max_budget_usd={(self.ceiling if budget is None else budget):.4f}",
            "--ak",
            f"max_turns={int(self.cfg['max_turns'])}",
            "--ak",
            f"version={self.cfg.get('claude_cli_version') or DEFAULT_CLI_VERSION}",
        ]
        if self.cfg.get("effort"):
            cmd += ["--effort", self.cfg["effort"]]
        if self.cfg.get("max_thinking_tokens"):
            cmd += [
                "--ak",
                f"max_thinking_tokens={int(self.cfg['max_thinking_tokens'])}",
            ]
        if self.cfg.get("max_output_tokens"):
            cmd += [
                "--ae",
                f"CLAUDE_CODE_MAX_OUTPUT_TOKENS={int(self.cfg['max_output_tokens'])}",
            ]
        text = harness.render()
        if text.strip():
            cmd += ["--ak", f"append_system_prompt={text}"]
        if route == "openrouter":
            cmd += [
                "--base-url",
                "https://openrouter.ai/api",
                "--api-key-name",
                "OPENROUTER_API_KEY",
                "--api-format",
                "anthropic_messages",
            ]
        return cmd

    def run(self, ref, harness, *, stage, arm, rep):
        job = safe(f"{stage}-{arm}-{ref}-r{rep}-{int(time.time())}")
        jobs = Path(self.cfg["work_root"]) / "jobs"
        model = self.cfg["model"]
        route = route_for(self.cfg, stage)
        # the CLI checks max_budget_usd after each call: one call's worst case is reserved on top
        # (no max_output_tokens -> CapUnenforceable: the run is refused, fail closed)
        overshoot = call_bound_usd(model, int(self.cfg.get("max_output_tokens") or 0))
        budget = self.guard.run_budget(
            self.ceiling,
            self.final_run_budget_usd if stage == "final" else None,
            overshoot,
        )
        cmd = self.build_cmd(
            ref, harness, job=job, jobs=jobs, route=route, budget=budget
        )
        env = dict(os.environ)
        if self.cfg.get(
            "max_output_tokens"
        ):  # harbor 0.25 reads it from the host env too
            env["CLAUDE_CODE_MAX_OUTPUT_TOKENS"] = str(
                int(self.cfg["max_output_tokens"])
            )
        res = self.guard.reserve(
            f"agent:{stage}:{arm}:{ref}:r{rep}", budget + overshoot
        )
        t0 = time.monotonic()
        try:
            r = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=float(self.cfg["timeout_s"]) * 3,
                stdin=subprocess.DEVNULL,
                env=env,
            )
        except Exception as exc:  # noqa: BLE001
            self.guard.settle(res, None, error=str(exc)[:200])
            raise
        info = _job_agent_info(jobs / job)
        started = bool(info["stream"]) or bool(info.get("agent_result"))
        if info["cost_usd"] is None and not started:
            charged = self.guard.settle(
                res,
                0.0,
                model=model,
                route=route,
                no_model_call=True,
                error=f"harbor rc={r.returncode}: agent never started",
            )
        else:
            charged = self.guard.settle(res, info["cost_usd"], model=model, route=route)
        tokens = stream_tokens(info["stream"]) or info["tokens"]
        reward = _job_reward(jobs / job)
        rec = {
            "stage": stage,
            "arm": arm,
            "harness": harness.name,
            "harness_sha": harness.sha,
            "task": ref,
            "rep": rep,
            "harbor_task_id": tb_id(ref),
            "passed": bool(reward is not None and reward >= 1.0),
            "score": reward,
            "grade_error": None
            if reward is not None
            else f"no reward (harbor rc={r.returncode})",
            "cost_usd": charged,
            "cost_metered": info["cost_usd"] is not None or not started,
            "run_budget_usd": round(budget, 6),
            "overshoot_reserved_usd": round(overshoot, 6),
            "tokens": tokens,
            "tokens_harbor": info["tokens"],
            "wall_s": round(time.monotonic() - t0, 2),
            "route": route,
            "model": model,
            "model_actual": None,
            "effort": self.cfg.get("effort"),
            "driver": self.driver,
            "claude_cli_version": self.cfg.get("claude_cli_version")
            or DEFAULT_CLI_VERSION,
            "start_harness": harness.manifest.get("start_harness"),
            "workspace": str(jobs / job),
            "no_model_call": not started,
            "harbor_cmd": [c if len(c) < 200 else c[:80] + "..." for c in cmd],
            "error": None if r.returncode == 0 else r.stderr[-500:],
        }
        _with_context(rec, harness, info["stream"])
        _copy_grader_logs(jobs / job, self.out, rec)
        return save_transcripts(
            self.out, rec, info["stream"], extra_cmd_patterns=TB_EXTRA_STRIP
        )


def _copy_grader_logs(job_dir: Path, out: Path, rec: dict) -> None:
    """Verifier output + trial result.json -> <out>/grader/<run>/ (audit only, never shown to a model)."""
    stem = safe(f"{rec['stage']}__{rec['arm']}__{rec['task']}__r{rec['rep']}")
    dest = Path(out) / "grader" / stem
    n = 0
    for p in sorted(Path(job_dir).rglob("*")):
        if not p.is_file() or p.stat().st_size > 5_000_000:
            continue
        if "verifier" in p.parts or p.name in ("result.json", "reward.txt"):
            tgt = dest / p.relative_to(job_dir)
            tgt.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(p, tgt)
            n += 1
    rec["grader_log_dir"] = str(dest) if n else None
