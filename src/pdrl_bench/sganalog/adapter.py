"""SGAnalog adapter -- silicon-grade analog benchmark from Tiny Tapeout tapeouts.

Upstream: https://github.com/Li-Yueting/SGAnalog (Apache-2.0, code AND dataset;
every redistributed design repository is Apache-2.0 per its ATTRIBUTION.md).
Agent under test: ACustom.

Two upstream tasks, both with frozen upstream task lists:

* **transcription** (``vlm000``-``vlm065``, ``eval/vlm/tasks.jsonl``, 66 tasks):
  rendered schematic PNG -> flat SPICE netlist. Upstream prompt ``PROMPT_V1``
  verbatim. Graded by upstream ``vlm_compare.compare``: ``passed`` = exact
  labeled device-net graph isomorphism (the upstream headline), ``score`` =
  structural F1 (0.5 device F1 + 0.5 net-signature F1), W/L accuracy in detail.
* **sizing** (``sz000``-``sz016``, ``eval/sizing/tasks.jsonl``, 17 tasks):
  sizes-stripped DUT topology + author testbench excerpt -> device sizes.
  Upstream prompt ``PROMPT_S1`` via upstream ``build_prompt``. Graded by
  simulating the human-sized and the agent-sized deck in the author's own
  testbench (ngspice + sky130A) with upstream metric extraction and the upstream
  per-task score (0..1: min(r, 1/r) vs the human design's metric; 0 for no sizes
  or a dead circuit; 1 for survival-only tasks). Upstream defines no pass/fail;
  this adapter sets ``passed = score >= SIZING_PASS_SCORE`` and the README reports
  the upstream-style mean score as the headline.

The agent is GIVEN only: the upstream prompt text (+ a short delivery note naming
the file to write) and, for transcription, the schematic PNG seeded as
``schematic.png``. It is never given the ground-truth netlist, the human sizes,
the full deck or upstream's recorded model responses. Isolation is not this
adapter's job: the upstream checkout sits beside the agent workspaces, v1 ran
uncaged with a read-only Bash allowlist, and v2 relies on the shared driver's
sandbox profile, so audit transcripts after paid runs (README "Canary and
contamination"). Each grade's ``detail["upstream_metrics"]`` carries the row under
upstream's own metric names (``rubric.py``; README "Rubric"). All grading runs in the grader venv via
``_grader.py`` (subprocess), against the pinned upstream checkout outside the repo.
"""
from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

from pdrl_bench.contracts import Task
from pdrl_bench.ext_common.adapter import ExtBenchmarkAdapter, Grade, clone_pinned
from pdrl_bench.ext_common.env import (
    assert_outside_repo,
    bench_python,
    environ_snapshot,
    ext_bench_root,
    pdk_root,
)
from pdrl_bench.sganalog import diagnose, rubric
from pdrl_bench.sganalog.variants import VariantMixin

UPSTREAM_URL = "https://github.com/Li-Yueting/SGAnalog"
PINNED_COMMIT = "ebd7e694b79cbe8475c42bd41cf4620c5d537a0f"
GRADER = Path(__file__).with_name("_grader.py")

#: First reading: 5 sizing + 5 transcription tasks, spread across difficulty, all
#: gold-passing (README "Reading slice" explains each pick).
READING_SLICE = (
    # sizing: metric-bearing tasks only (no survival-only, no static-reference), 2..10 devices
    "sz001", "sz004", "sz002", "sz016", "sz012",
    # transcription: trivial / small x3 / medium, all three eras, each discriminating
    # (upstream baselines split on every one: none is all-solved or all-failed)
    "vlm017", "vlm026", "vlm043", "vlm016", "vlm041",
)

#: Adapter convention (upstream has no pass bit for sizing): within 10% of the
#: human design's metric, converged and actually sized. Never reported as an
#: upstream metric: the upstream sizing headline is the mean score x100
#: (``detail["upstream_metrics"]["score"]``, aggregated by ``rubric.summarize``).
SIZING_PASS_SCORE = 0.9

TRANSCRIPTION_FILE = "netlist.spice"
SIZING_FILE = "sizing.spice"
SCHEMATIC_FILE = "schematic.png"

_CLOSED_BOOK = ("This is a closed-book benchmark task: work only from what is given here "
                "(do not search for or download the design online).")

_TRANSCRIPTION_HEAD = (
    f"The schematic for this task is the image `{SCHEMATIC_FILE}` in the project root. "
    f"Open it and follow the instructions below exactly. {_CLOSED_BOOK}\n\n"
)
_TRANSCRIPTION_TAIL = (
    f"\n\nDelivery: write that same ```spice fenced netlist to `{TRANSCRIPTION_FILE}` in the "
    "project root, and give it as your final reply."
)
_SIZING_HEAD = f"{_CLOSED_BOOK}\n\n"
_SIZING_TAIL = (
    f"\n\nDelivery: write those same ```spice fenced device lines to `{SIZING_FILE}` in the "
    "project root, and give them as your final reply."
)


def _read_jsonl(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


class SGAnalogAdapter(VariantMixin, ExtBenchmarkAdapter):
    name = "sganalog"
    agent_type = "ACustom"
    upstream_url = UPSTREAM_URL
    pinned_commit = PINNED_COMMIT
    #: The trivial smoke cost $0.37; a vision read or a simulate-and-iterate sizing
    #: loop on the production agent is several times that.
    est_task_usd = 4.0

    def __init__(self, upstream_dir: Path | None = None) -> None:
        self._upstream = Path(upstream_dir) if upstream_dir else None

    # ---- upstream checkout --------------------------------------------------

    @property
    def upstream(self) -> Path:
        if self._upstream is None:
            self._upstream = clone_pinned(self.upstream_url, self.pinned_commit, self.name)
        return self._upstream

    @property
    def _commit_dates(self) -> dict[str, str]:
        if not hasattr(self, "_dates"):
            self._dates = rubric.commit_dates(self.upstream)
        return self._dates

    def preflight(self) -> None:
        super().preflight()  # clone at the pin + LICENSE classification
        if not (self.upstream / "CANARY.md").is_file():
            raise RuntimeError("SGAnalog checkout has no CANARY.md: wrong commit?")

    def canary_markers(self) -> list[str]:
        """The canary GUID(s) from upstream ``CANARY.md`` (read at run time; the literal
        never lives in a repo file). Missing file or GUID -> RuntimeError: the ecosystem
        arm's ingest guard must not run blind on the one benchmark that ships a canary."""
        import re

        text = (self.upstream / "CANARY.md").read_text(errors="replace")
        guids = sorted(set(re.findall(
            r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", text)))
        if not guids:
            raise RuntimeError("SGAnalog CANARY.md carries no canary GUID: wrong commit?")
        return guids

    def _grader(self, command: str, request: dict, timeout: int = 900) -> dict:
        # grader_env: set by the loop when several workspaces grade at once (one OpenMP thread)
        env = dict(environ_snapshot(), **(getattr(self, "grader_env", None) or {}),
                   PDK_ROOT=str(pdk_root()), ISO_TIMEOUT=os.environ.get("ISO_TIMEOUT", "30"))
        p = subprocess.run([str(bench_python()), str(GRADER), command], input=json.dumps(request),
                           capture_output=True, text=True, cwd=self.upstream, env=env, timeout=timeout)
        if p.returncode != 0:
            raise RuntimeError(f"sganalog grader {command} failed: {p.stderr[-1500:]}")
        return json.loads(p.stdout)

    # ---- tasks --------------------------------------------------------------

    def _raw_tasks(self) -> tuple[list[dict], list[dict]]:
        return (_read_jsonl(self.upstream / "eval/sizing/tasks.jsonl"),
                _read_jsonl(self.upstream / "eval/vlm/tasks.jsonl"))

    def load(self, slice_spec: dict) -> list[Task]:
        """``slice_spec`` keys: ``limit``, ``task_refs`` (gate), plus ``slice``
        (``"reading"`` -> READING_SLICE), ``task`` (``sizing`` | ``transcription``
        | ``all``, default all) and ``blinded`` (transcription on the text-blinded
        renders, upstream's second condition). Default: all 83 tasks."""
        want = slice_spec.get("task", "all")
        blinded = bool(slice_spec.get("blinded"))
        refs = slice_spec.get("task_refs") or (
            list(READING_SLICE) if slice_spec.get("slice") == "reading" else None)
        sizing, vlm = self._raw_tasks()
        tasks: list[Task] = []
        if want in ("all", "sizing"):
            sel = [t for t in sizing if refs is None or t["task_id"] in refs]
            prompts = self._grader("sizing-prompts", {"tasks": sel})["prompts"] if sel else {}
            for t in sel:
                tasks.append(Task(
                    ref=t["task_id"], category="sizing",
                    prompt=_SIZING_HEAD + prompts[t["task_id"]] + _SIZING_TAIL,
                    meta={"kind": "sizing", "upstream": t, "klass": t["klass"],
                          "n_devices": t["n_devices"]}))
        if want in ("all", "transcription"):
            for t in vlm:
                ref = t["task_id"] + ("_blind" if blinded else "")
                # Match the upstream id OR the recorded Task.ref (``vlm017_blind``), so a
                # replay/regrade with recorded refs keeps its blinded tasks.
                if refs is not None and t["task_id"] not in refs and ref not in refs:
                    continue
                image = t["image"][:-4] + ".blind.png" if blinded else t["image"]
                tasks.append(Task(
                    ref=ref, category="transcription",
                    prompt=_TRANSCRIPTION_HEAD + self._prompt_v1() + _TRANSCRIPTION_TAIL,
                    meta={"kind": "transcription", "upstream": t, "image": image,
                          "tier": t["tier"], "era": t["era"], "blinded": blinded}))
        if refs is not None:
            order = {r: i for i, r in enumerate(refs)}
            tasks.sort(key=lambda x: order.get(x.ref, order.get(x.ref.removesuffix("_blind"), 1 << 30)))
        limit = slice_spec.get("limit")
        return tasks[:limit] if limit else tasks

    def transcription_prompt(self) -> str:
        """The full transcription task prompt (every transcription task's, unchanged)."""
        return _TRANSCRIPTION_HEAD + self._prompt_v1() + _TRANSCRIPTION_TAIL

    def _prompt_v1(self) -> str:
        """Upstream PROMPT_V1, read from the pinned ``scripts/vlm_eval.py`` source
        (no import: the backend venv has no networkx)."""
        src = (self.upstream / "scripts/vlm_eval.py").read_text()
        start = src.index('PROMPT_V1 = """') + len('PROMPT_V1 = """')
        return src[start:src.index('"""', start)]

    def starter_files(self, task: Task) -> dict[str, bytes | str]:
        if task.meta["kind"] == "transcription":
            return {SCHEMATIC_FILE: (self.upstream / task.meta["image"]).read_bytes()}
        return {}

    # ---- grading ------------------------------------------------------------

    @staticmethod
    def _find(workspace: Path, name: str) -> Path | None:
        direct = workspace / name
        if direct.is_file():
            return direct
        hits = sorted(workspace.rglob(name), key=lambda p: (len(p.parts), str(p)))
        return hits[0] if hits else None

    def _candidates(self, workspace: Path, answer: str, fname: str) -> list[tuple[str, str]]:
        """Deliverable file first (what the prompt asks to write), then the final reply."""
        out = []
        f = self._find(Path(workspace), fname)
        if f is not None:
            out.append((str(f.relative_to(workspace)), f.read_text(errors="replace")))
        if answer and answer.strip():
            out.append(("final_reply", answer))
        return out

    def grade(self, task: Task, workspace: Path, answer: str) -> Grade:
        workspace = Path(workspace)
        if task.meta["kind"] == "transcription":
            return self._grade_transcription(task, workspace, answer)
        return self._grade_sizing(task, workspace, answer)

    def _grade_transcription(self, task: Task, workspace: Path, answer: str) -> Grade:
        up = task.meta["upstream"]
        cands = self._candidates(workspace, answer, TRANSCRIPTION_FILE)
        if not cands:
            empty = {"parse_ok": True, "n_dev_gt": up.get("n_gt_devices"), "n_dev_cand": 0,
                     "device_f1": 0.0, "net_sig_f1": 0.0, "isomorphic": False,
                     "iso_timeout": False, "param_acc": None, "structural": 0.0}
            return Grade(passed=False, score=0.0, detail={
                "source": None, "reason": "no netlist",
                "upstream_metrics": rubric.transcription_row(
                    empty, up, blinded=task.meta["blinded"],
                    commit_date=self._commit_dates.get(up["repo_slug"], ""))})
        gt = up["gt_netlist"]
        graded = []
        for source, text in cands:  # every candidate is graded (comparator only, cheap)
            res = self._grader("transcription", {"gt_path": gt, "text": text})
            res["source"] = source
            graded.append(res)
        # first candidate that parses wins (deliverable file before the reply)
        best = next((r for r in graded if r["n_dev_cand"] > 0), graded[0])
        best = dict(best)
        best["answer_sources"] = {r["source"]: {k: r[k] for k in ("isomorphic", "structural", "n_dev_cand")}
                                  for r in graded}
        best["upstream_metrics"] = rubric.transcription_row(
            best, up, blinded=task.meta["blinded"],
            commit_date=self._commit_dates.get(up["repo_slug"], ""))
        return Grade(passed=bool(best["isomorphic"]), score=float(best["structural"]), detail=best)

    def _grade_sizing(self, task: Task, workspace: Path, answer: str) -> Grade:
        t = task.meta["upstream"]
        cands = self._candidates(workspace, answer, SIZING_FILE) or [("none", "")]
        simdir = assert_outside_repo(workspace / "_sganalog_sim")
        cache = ext_bench_root() / "cache" / "sganalog"
        rec = None
        for source, text in cands:
            rec = self._grader("sizing", {"task": t, "text": text, "workdir": str(simdir),
                                          "cache_dir": str(cache)})
            rec["source"] = source
            if rec["sized_devices"] > 0:
                break
        row = rec["row"]
        if not rec["ref"]["converged"]:
            # The human design must converge in its own testbench; if it does not
            # here, the harness (not the agent) is broken.
            return Grade(passed=False, score=None, detail=rec,
                         error=f"reference deck did not converge (rc={rec['ref']['rc']})")
        # Upstream grades the reply alone; record whether the reply proposes the
        # same sizes as the deliverable file the score came from.
        reply = next((txt for src, txt in cands if src == "final_reply"), None)
        if rec["source"] != "final_reply" and reply is not None:
            rp = self._grader("proposal", {"task": t, "text": reply})
            rec["reply_sized_devices"] = rp["sized_devices"]
            rec["reply_sizes_match"] = rp["sizes"] == rec["sizes"]
        rec["upstream_metrics"] = rubric.sizing_row(
            rec, t, commit_date=self._commit_dates.get(t["repo"], ""))
        score = float(row["score"])
        return Grade(passed=score >= SIZING_PASS_SCORE, score=score, detail=rec)

    # ---- jury evidence (PD-RL full method) ----------------------------------

    @staticmethod
    def grader_evidence(detail: dict) -> str | None:
        """What the grader found wrong, for the PD-RL jury only (``diagnose.py``): never shown
        to the agent under test or to the fixer."""
        if not isinstance(detail, dict) or not detail:
            return None
        if "row" in detail or "sized_devices" in detail:
            return diagnose.render_sizing(detail)
        return diagnose.render_transcription(detail)

    # ---- $0 oracle ----------------------------------------------------------

    def oracle_files(self, task: Task) -> dict[str, bytes | str]:
        if task.meta["kind"] == "transcription":
            gt = (self.upstream / task.meta["upstream"]["gt_netlist"]).read_text(errors="ignore")
            return {TRANSCRIPTION_FILE: "```spice\n" + gt + "```\n"}
        return {SIZING_FILE: self.oracle_answer(task)}

    def oracle_answer(self, task: Task) -> str:
        if task.meta["kind"] != "sizing":
            return ""
        lines = []
        for dev, params in task.meta["upstream"]["reference"].items():
            lines.append(" ".join([dev] + [f"{k}={v:g}" for k, v in params.items()]))
        return "```spice\n" + "\n".join(lines) + "\n```\n"
