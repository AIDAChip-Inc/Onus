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

Per-dataset profiles (``HARBOR_DATASETS``): the same runner serves other harbor datasets. A
profile sets the task-id prefix harbor needs, the pin file (``tb_pin.json`` /
``swe_pin.json``) and how its recorded ref is checked, the licence string and the extra
transcript strip patterns. ``tb`` (or ``tb:<terminal-bench spec>``) is Terminal-Bench 2.1;
``tb:swebench-verified`` is SWE-bench Verified from harbor's dataset registry (bare instance ids,
pinned by name@version plus the harbor-datasets git commit every trial records).

Parallel tries (Loop ``parallel``): every harbor run is its own process with its own job dir (a
unique job name), its own Docker compose project and its own reservation in the thread-safe
CostGuard, so the runner is ``parallel_safe``. Tries of one task share that task's image. harbor
0.25 deletes a trial's environment, images included, when the trial ends (its default
``--delete``; the 2026-11-13 SWE oracle VMs listed no Docker image after their oracle runs,
``docker_images.txt``), so disk use stays at the tries in flight and does not grow over a run.
Docker refuses that delete while another try's container still uses the image, and a try whose
image went away before its container started fails before any model call (settled at $0,
retried as an infra failure). ``host_try_slots`` caps how many tries the host holds at once
(CPU, RAM and free Docker disk per try: ``TRY_CPUS``, ``TRY_MEM_GB``, ``TRY_DISK_GB``, decimal
GB); the loop runs ``min(parallel, slots)``, read once at start (disk use does not grow, see
above). fleet/verify_tb.sh runs min(N, slots) concurrent oracle tries of one task on the VM
before a parallel run launches.
"""

from __future__ import annotations

import json
import os
import random
import shutil
import subprocess
import time
import uuid
from dataclasses import dataclass
from pathlib import Path

from pdrl_loop.adapters import empty_tokens, route_for, save_transcripts
from pdrl_loop.cost import CostGuard, call_bound_usd
from pdrl_loop.leak import LeakTerms, add_task_id
from pdrl_loop.util import hash01, safe

TB_BASE_PROMPT = ""  # stock claude-code system prompt; harness text is APPENDED
TB_EXTRA_STRIP = [r"/tests/", r"run-tests\.sh", r"\bverifier\b", r"reward"]
#: SWE-bench Verified: the verifier's /tests/test.sh applies the hidden test patch and prints the
#: FAIL_TO_PASS / PASS_TO_PASS verdicts; an agent command naming any of these is stripped whole
SWE_EXTRA_STRIP = TB_EXTRA_STRIP + [
    r"\btest\.sh\b",
    r"FAIL_TO_PASS",
    r"PASS_TO_PASS",
    r"\bswebench\b",
]


DEFAULT_CLI_VERSION = "2.1.280"

#: what one concurrent harbor try holds on the host (sized for SWE-bench Verified, the larger
#: images: a repo checkout with its conda env, ~2-8 GB unpacked, plus the test run and the
#: Claude Code CLI in the container; Terminal-Bench tasks are smaller)
TRY_CPUS = 2
TRY_MEM_GB = 6.0
TRY_DISK_GB = 15.0
#: RAM kept for the OS, Docker and the loop itself
HOST_RESERVE_MEM_GB = 4.0


def _host_mem_gb() -> float:
    try:
        return os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") / 1e9
    except (ValueError, OSError, AttributeError):
        return 0.0


def _docker_free_gb() -> float:
    root = "/var/lib/docker" if os.path.isdir("/var/lib/docker") else "/"
    try:
        return shutil.disk_usage(root).free / 1e9
    except OSError:
        return 0.0


def host_try_slots(
    cpus: int | None = None, mem_gb: float | None = None, free_gb: float | None = None
) -> int:
    """How many harbor tries this host holds at once: min over CPU (``TRY_CPUS`` each), RAM
    (``TRY_MEM_GB`` each after ``HOST_RESERVE_MEM_GB``) and free Docker disk (``TRY_DISK_GB``
    each); at least 1. An n2-standard-16 with a 200 GB disk gives 8; an n2-standard-8, 4."""
    cpus = (os.cpu_count() or 1) if cpus is None else cpus
    mem_gb = _host_mem_gb() if mem_gb is None else mem_gb
    free_gb = _docker_free_gb() if free_gb is None else free_gb
    by_cpu = int(cpus) // TRY_CPUS
    by_mem = int(max(0.0, mem_gb - HOST_RESERVE_MEM_GB) // TRY_MEM_GB)
    by_disk = int(max(0.0, free_gb) // TRY_DISK_GB)
    return max(1, min(by_cpu, by_mem, by_disk))
TB_ORG = "terminal-bench"


@dataclass(frozen=True)
class HarborDataset:
    """What differs between harbor datasets run through this adapter.

    ``task_org``: the prefix harbor needs on a task id (``<org>/<task>``; None = bare ids, as
    a legacy-registry dataset such as ``swebench-verified@1.0`` takes them). ``pin_file``: the
    pin record in the package (dataset, spec, ref, harbor_version, licence). ``ref_field``:
    where harbor records the pinned ref in a job / trial ``config.json`` (``dataset_ref`` =
    ``datasets[].ref``, a package dataset's digest; ``task_git_commit`` = ``task.git_commit_id``,
    the registry dataset's git commit). ``slug``: the run-dir name stem."""

    key: str
    slug: str
    task_org: str | None
    pin_file: str
    ref_field: str
    license: str
    strip: tuple[str, ...]


HARBOR_DATASETS = {
    "terminal-bench": HarborDataset(
        key="terminal-bench",
        slug="terminal-bench",
        task_org=TB_ORG,
        pin_file="tb_pin.json",
        ref_field="dataset_ref",
        license="Apache-2.0 (terminal-bench); harbor Apache-2.0",
        strip=tuple(TB_EXTRA_STRIP),
    ),
    "swebench-verified": HarborDataset(
        key="swebench-verified",
        slug="swebench-verified",
        task_org=None,
        pin_file="swe_pin.json",
        ref_field="task_git_commit",
        license=(
            "MIT (SWE-bench / SWE-bench Verified); harbor Apache-2.0 (harbor-datasets: no "
            "licence file; tasks generated by harbor's Apache-2.0 adapter); task repositories: "
            "their upstream permissive licences (swe_pin.json task_repo_licences)"
        ),
        strip=tuple(SWE_EXTRA_STRIP),
    ),
}


def harbor_dataset(spec: str | None) -> HarborDataset:
    """The profile of a dataset spec: ``terminal-bench/...`` (or empty) -> Terminal-Bench,
    ``swebench-verified[@version]`` -> SWE-bench Verified. Unknown names are refused."""
    name = (spec or "").split("@", 1)[0].strip()
    if name in ("", TB_ORG) or name.startswith(f"{TB_ORG}/"):
        return HARBOR_DATASETS["terminal-bench"]
    if name in HARBOR_DATASETS:
        return HARBOR_DATASETS[name]
    raise ValueError(
        f"unknown harbor dataset {spec!r}: known {sorted(HARBOR_DATASETS)} (adapters/tb.py)"
    )


def swe_repo(instance_id: str) -> str:
    """``django__django-15503`` -> ``django/django``; ``scikit-learn__scikit-learn-25102`` ->
    ``scikit-learn/scikit-learn`` (SWE-bench ids are ``<owner>__<repo>-<number>``)."""
    owner, sep, rest = instance_id.partition("__")
    repo, dash, num = rest.rpartition("-")
    if not (sep and dash and owner and repo and num.isdigit()):
        raise ValueError(f"not a SWE-bench instance id: {instance_id!r}")
    return f"{owner}/{repo}"


def check_swe_licences(ids: list[str]) -> None:
    """Refuse SWE-bench instances whose repository has no permissive licence recorded in
    swe_pin.json (task_repo_licences), so a run's licence record can never be false."""
    from pdrl_loop.results import load_tb_pin

    ok = load_tb_pin("swebench-verified").get("task_repo_licences") or {}
    bad = sorted({i for i in ids if swe_repo(i) not in ok})
    if bad:
        raise ValueError(
            f"SWE-bench instances from repositories without a recorded permissive licence "
            f"(swe_pin.json task_repo_licences): {bad}"
        )


def harbor_bin() -> str:
    return os.environ.get("HARBOR_BIN") or shutil.which("harbor") or "harbor"


def tb_id(ref: str, org: str | None = TB_ORG) -> str:
    """harbor 0.25 needs ``<org>/<task>`` for a package dataset; bare ids get the dataset's org
    prefix (terminal-bench by default). ``org=None`` (registry datasets) keeps the id bare."""
    return ref if "/" in ref or not org else f"{org}/{ref}"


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

    def __init__(self, dataset: str) -> None:
        self.dataset = dataset
        self.name = f"tb:{dataset}"
        self.profile = harbor_dataset(dataset)
        # same stripping as save_transcripts (jury_snippets)
        self.strip_cmd_patterns = list(self.profile.strip)
        self._ids: list[str] = []
        #: registered SWE-bench variants (full method): ref -> record (swe_full.materialize)
        self._variants: dict[str, dict] = {}
        #: set by runner(): a fake run never starts harbor (the variant oracle is not run)
        self._fake = False
        self._work: Path | None = None

    @property
    def is_swe(self) -> bool:
        return self.profile.key == "swebench-verified"

    def variant(self, ref: str) -> dict | None:
        return self._variants.get(ref)

    def source_of(self, ref: str) -> str:
        v = self._variants.get(ref)
        return v["src"] if v else ref

    def task_id(self, ref: str) -> str:
        return tb_id(self.source_of(ref), self.profile.task_org)

    def set_pool(self, ids: list[str]) -> None:
        if self.profile.key == "swebench-verified":
            check_swe_licences(ids)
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
        return self.profile.license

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
                self.task_id(t),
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
            add_task_id(terms, self.task_id(t))
        return terms

    # ---- full method (full_loop.py; SWE-bench Verified only: swe_full.py) -------------------
    def control_features(self, ref: str) -> dict:
        """Controls are drawn from the same benchmark, same repository first (``family``)."""
        if not self.is_swe:
            return {"category": None, "family": None, "size": None}
        return {"category": "swebench", "family": swe_repo(self.source_of(ref)), "size": 0}

    def grader_evidence(self, detail) -> str | None:
        from pdrl_loop import evidence
        from pdrl_loop.adapters import swe_full

        return swe_full.render_evidence(detail) if self.is_swe else evidence.generic(detail)

    def _task_dir(self, src: str) -> Path:
        from pdrl_loop.adapters import swe_full
        from pdrl_loop.results import load_tb_pin

        commit = load_tb_pin("swebench-verified")["ref"]
        cache = (self._work or Path(os.environ.get("PDRL_STORE") or Path.home() / "pdrl-runs")) / "_swe_tasks"
        return swe_full.swe_task_dir(src, commit, cache)

    def variant_family(self, ref: str) -> dict | None:
        if not self.is_swe or ref in self._variants:
            return None
        from pdrl_loop.adapters import swe_full

        return swe_full.family(ref, self._task_dir(ref), swe_repo(ref))

    def variant_spec_help(self, ref: str) -> str:
        from pdrl_loop.adapters import swe_full

        return swe_full.SPEC_HELP

    def materialize_variant(self, src_ref: str, spec: dict, root: Path, vid: str) -> dict:
        from pdrl_loop.adapters import swe_full
        from pdrl_loop.results import load_tb_pin

        rec = swe_full.materialize(src_ref, self._task_dir(src_ref), spec, Path(root), vid,
                                   commit=load_tb_pin("swebench-verified")["ref"])  # fmt: skip
        if rec.get("ok"):
            self.register_variant(rec)
        return rec

    def register_variant(self, rec: dict) -> None:
        self._variants[rec["ref"]] = {k: rec[k] for k in ("ref", "src", "dir", "vid") if k in rec}

    def unregister_variant(self, ref: str) -> None:
        self._variants.pop(ref, None)

    def variant_distinct(self, src_ref: str, ref: str) -> dict:
        from pdrl_loop.adapters import swe_full

        return swe_full.distinct(self._task_dir(src_ref), Path(self._variants[ref]["dir"]))

    def oracle_check(self, ref: str, root: Path) -> dict:
        """harbor's oracle agent (the gold patch) on a task or variant dir, graded by its hidden
        tests ($0 model spend)."""
        if self._fake:
            return {"task": ref, "passed": True, "error": None, "source": "fake: oracle not run"}
        job = safe(f"oracle-{ref}-{uuid.uuid4().hex[:6]}")
        jobs = Path(root) / "jobs"
        v = self._variants.get(ref)
        src = ["-p", v["dir"]] if v else ["-d", self.dataset, "-i", self.task_id(ref)]
        cmd = [harbor_bin(), "run", *src, "-a", "oracle", "-k", "1", "-n", "1", "-o", str(jobs),
               "--job-name", job, "-y", "-q"]  # fmt: skip
        try:
            r = subprocess.run(cmd, capture_output=True, text=True, timeout=3600, stdin=subprocess.DEVNULL)
        except (OSError, subprocess.SubprocessError) as exc:
            return {"task": ref, "passed": False, "error": f"{type(exc).__name__}: {exc}"}
        reward = _job_reward(jobs / job)
        ok = r.returncode == 0 and reward is not None and reward >= 1.0
        return {"task": ref, "passed": ok, "reward": reward,
                "error": None if ok else f"harbor rc={r.returncode} reward={reward}"}

    def runner(self, *, fake: bool, out: Path, guard: CostGuard, cfg: dict):
        self._fake = bool(fake)
        self._work = Path(cfg["work_root"]) if cfg.get("work_root") else None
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
    #: runs may overlap (Loop ``parallel``): pure function of its arguments, per-run files
    parallel_safe = True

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
            json.dumps({"type": "result", "result": "done" if good else "I could not finish."}),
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
            "harbor_task_id": self.ds.task_id(ref),
            "model_actual": "fake-agent",
            "effort": None,
            "driver": "fake",
            "start_harness": harness.manifest.get("start_harness"),
            "workspace": None,
            "error": None,
        }
        if self.ds.is_swe:
            rec["grade_detail"] = {
                "patch_applied": True, "resolved": good, "n_passing_hidden_tests": 1 if good else 0,
                "failing_hidden_test_ids": [] if good else [f"test_fake_{rep} (fake.tests.FakeTests)"],
                "n_failing_hidden_tests": 0 if good else 1, "broken_existing_test_ids": [],
                "n_broken_existing_tests": 0,
                "traceback_tails": {} if good else {
                    f"test_fake_{rep} (fake.tests.FakeTests)": "AssertionError: fake hidden check"},
            }
        _with_context(rec, harness, lines)
        return save_transcripts(
            self.out, rec, lines, extra_cmd_patterns=self.ds.strip_cmd_patterns
        )


class HarborRunner:
    driver = "harbor-claude-code"
    #: runs may overlap (Loop ``parallel``): one harbor process, job dir and reservation per run
    parallel_safe = True

    def __init__(
        self, ds: TerminalBench, out: Path, guard: CostGuard, cfg: dict
    ) -> None:
        self.ds, self.out, self.guard, self.cfg = ds, Path(out), guard, cfg
        self.ceiling = float(cfg["run_ceiling_usd"])
        #: set by the loop before the final stage: the FIXED per-run ceiling of every final
        #: run, both arms (Loop._final_budget; cost.run_budget)
        self.final_run_budget_usd: float | None = None

    def max_parallel(self) -> int:
        """Tries this host holds at once (the loop runs min(parallel, this))."""
        return host_try_slots()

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
        v = self.ds.variant(ref) if hasattr(self.ds, "variant") else None
        src = ["-p", v["dir"]] if v else ["-d", self.ds.dataset, "-i", self.ds.task_id(ref)]
        cmd = [
            harbor_bin(),
            "run",
            *src,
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
        # unique per try: overlapping tries (and an infra retry in the same second) never share a job dir
        # (the suffix after safe()'s 120-char cut, so a long task id never truncates it away)
        job = safe(f"{stage}-{arm}-{ref}-r{rep}-{int(time.time())}")[:100] + f"-{uuid.uuid4().hex[:8]}"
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
            "harbor_task_id": self.ds.task_id(ref),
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
        if self.ds.is_swe:  # the jury's grader evidence (swe_full.grade_detail); never the agent's
            from pdrl_loop.adapters import swe_full

            rec["grade_detail"] = swe_full.grade_detail(jobs / job)
        _with_context(rec, harness, info["stream"])
        _copy_grader_logs(jobs / job, self.out, rec)
        return save_transcripts(
            self.out, rec, info["stream"], extra_cmd_patterns=self.ds.strip_cmd_patterns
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
