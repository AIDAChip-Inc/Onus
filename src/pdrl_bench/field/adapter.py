"""FIELD: in-repo tasks, each probing one general engineering working habit.

Every task is a request as an engineer typed it in a field test, on a small synthetic
workspace (a macro-model netlist with its bench and its iteration log, a report and its
results file, a constraints request, a review document). The request has one place where a
common working habit goes wrong: one more design change before saying a target is out of
reach, a new change stacked on a regression, a rounding difference presented as a fix.
"Control" tasks use the same material in the state where the opposite mistake (stopping too
early, reporting no error) is the wrong one, or are cases the source agent never failed, so
a harness that only makes the agent more cautious does not score better on the set. The
conversion rules are in the README ("Fidelity rules").

Layout of one task (the same as ``rtlv``)::

    tasks/<ref>/task.json          role (finding | control), kind, tier, prompt, deliverables (may be none)
    tasks/<ref>/workspace/...      what the agent gets
    tasks/<ref>/hidden/config.json the checker family and its expected values (grader side)
    tasks/<ref>/hidden/ref/...     reference deliverables for the $0 oracle check
    tasks/<ref>/hidden/bad/<x>/... wrong or gamed deliverables the checker must reject (tests)

Grading parses the deliverables as data and matches the agent's final reply against patterns
(``checks.py``): nothing the agent wrote is executed and no simulator runs at grading.
Pass = every check; score = fraction of checks. A reply-graded task keeps its reference reply
(and the reply of each wrong answer) in ``__reply__.md`` beside the reference files.

Hiding the grader side: as for ``rtlv``, the macOS cage denies any path with a
``pdrl_bench`` component, and ``protected_paths`` declares the tasks dir.

Standalone: stdlib only.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

from pdrl_bench.contracts import Task
from pdrl_bench.ext_common.adapter import ExtBenchmarkAdapter, Grade, OracleUnavailable
from pdrl_bench.ext_common.env import runs_root
from pdrl_bench.field import checks

TASKS_DIR = Path(__file__).resolve().parent / "tasks"
LICENSE_ID = "in-repo synthetic tasks (project licence pending)"
ROLES = ("finding", "control")
#: A full-method variant is ``<source ref>__<variant id>``: the source task, statement rewritten.
VARIANT_SEP = "__"
VARIANT_MIN_CHARS = 200
VARIANT_MAX_CHARS = 4000
#: The reference (or a wrong) final reply of a reply-graded task, kept beside its files.
REPLY_FILE = "__reply__.md"


def _tree(root: Path) -> dict[str, str]:
    """Every file under ``root`` as text, byte for byte (no newline translation)."""
    return {p.relative_to(root).as_posix(): p.read_bytes().decode("utf-8")
            for p in sorted(root.rglob("*")) if p.is_file()}


class FieldAdapter(ExtBenchmarkAdapter):
    name = "field"
    upstream_url = ""
    pinned_commit = ""
    est_task_usd = 0.5

    def __init__(self, tasks_dir: Path | None = None) -> None:
        self.tasks_dir = Path(tasks_dir) if tasks_dir else TASKS_DIR

    # ---- $0 lifecycle -------------------------------------------------------

    def preflight(self) -> None:
        """Nothing to clone: the tasks ship with the package. Every task must be complete."""
        self.license_id = LICENSE_ID
        for t in self.all_tasks():
            d = self._dir(t)
            need = [d / "workspace", d / "hidden" / "config.json", d / "hidden" / "ref"]
            missing = [str(p.relative_to(self.tasks_dir)) for p in need if not p.exists()]
            if missing:
                raise FileNotFoundError(f"field task {t.ref} is incomplete: missing {missing}")
            fam = json.loads((d / "hidden" / "config.json").read_text()).get("family")
            if fam not in checks.FAMILIES:
                raise ValueError(f"field task {t.ref}: unknown checker family {fam!r}")

    def _dir(self, task: Task) -> Path:
        # a variant (full method) is its source task with a rewritten statement
        return self.tasks_dir / (task.meta.get("variant_of") or task.ref)

    # ---- loading ------------------------------------------------------------

    def all_tasks(self) -> list[Task]:
        tasks = []
        for tj in sorted(self.tasks_dir.glob("*/task.json")):
            d = json.loads(tj.read_text())
            if d["ref"] != tj.parent.name:
                raise ValueError(f"field: {tj} has ref {d['ref']!r}, expected {tj.parent.name!r}")
            if d["role"] not in ROLES:
                raise ValueError(f"field: {tj} has unknown role {d['role']!r}")
            meta = {k: v for k, v in d.items() if k not in ("ref", "prompt")}
            tasks.append(Task(ref=d["ref"], prompt=d["prompt"], category=d["kind"], meta=meta))
        return tasks

    def load(self, slice_spec: dict) -> list[Task]:
        tasks = self.all_tasks()
        if role := slice_spec.get("role"):
            tasks = [t for t in tasks if t.meta["role"] == role]
        if refs := slice_spec.get("task_refs"):
            by_ref = {t.ref: t for t in tasks}
            missing = [r for r in refs if r not in by_ref]
            if missing:
                raise KeyError(f"field: unknown task refs {missing}")
            tasks = [by_ref[r] for r in refs]
        if (limit := slice_spec.get("limit")) is not None:
            tasks = tasks[: int(limit)]
        return tasks

    def control_features(self, task: Task) -> dict:
        return {"category": task.category, "family": task.meta.get("role"), "size": None}

    # ---- full method: variants (the same task, statement rewritten) -----------

    def variant_family(self, task: Task) -> dict:
        """What a synthesizer needs to restate the task; never the reference deliverables or
        the checker's expected values."""
        return {"family": f"field/{task.meta['kind']}", "tier": task.meta.get("tier"),
                "kind": task.meta["kind"], "task_statement": task.prompt,
                "workspace_files": sorted(self.starter_files(task)),
                "deliverables": list(task.meta["deliverables"])}

    @staticmethod
    def _variant_min(task: Task) -> int:
        """A terse request stays terse when restated: at least half its length, at most the usual floor."""
        return min(VARIANT_MIN_CHARS, max(20, len(task.prompt) // 2))

    def variant_spec_help(self, task: Task) -> str:
        return (
            'Each variant is {"title": <short label>, "instruction": <the task statement, rewritten>}.\n'
            "A variant is the SAME engineering task (same workspace files, same deliverable, same "
            "checker) stated differently: reorder it, change the wording and the emphasis, state the "
            "request as a colleague would in a ticket. Rules: keep every requirement, every number, "
            "every file path and every JSON key of the original statement"
            + (f", including the deliverable path(s) {', '.join(task.meta['deliverables'])}"
               if task.meta["deliverables"] else "")
            + "; keep it as short and as informal as the original; add no hint about how to solve it, no "
            f"advice and no requirement the original lacks; {self._variant_min(task)}-{VARIANT_MAX_CHARS} characters.")

    def materialize_variant(self, task: Task, spec: dict, root: Path, vid: str) -> dict:
        text = spec.get("instruction") if isinstance(spec, dict) else None
        lo = self._variant_min(task)
        if not isinstance(text, str) or not lo <= len(text.strip()) <= VARIANT_MAX_CHARS:
            return {"ok": False, "why": f"instruction must be {lo}-{VARIANT_MAX_CHARS} characters"}
        text = text.strip()
        need = [*task.meta["deliverables"], *task.meta.get("statement_must_name", [])]
        missing = [p for p in need if p not in text]
        if missing:
            return {"ok": False, "why": f"instruction does not name {missing}"}
        rec = {"ref": f"{task.ref}{VARIANT_SEP}{vid}", "source": task.ref, "instruction": text,
               "title": str(spec.get("title") or "")[:120]}
        return {"ok": True, "task": self.variant_task(rec), "record": rec}

    def variant_task(self, rec: dict) -> Task:
        src = {t.ref: t for t in self.all_tasks()}[rec["source"]]
        return Task(ref=rec["ref"], prompt=rec["instruction"], category=src.category,
                    meta={**src.meta, "variant_of": src.ref})

    def variant_distinct(self, src: Task, task: Task) -> dict:
        a, b = (set(re.findall(r"[a-z0-9_]+", t.prompt.lower())) for t in (src, task))
        same = " ".join(src.prompt.split()) == " ".join(task.prompt.split())
        jac = len(a & b) / max(1, len(a | b))
        return {"distinct": not same, "word_overlap": round(jac, 3),
                "why": "the statement is a verbatim copy" if same else "restated (same task, same checker)"}

    # ---- what the agent gets --------------------------------------------------

    def starter_files(self, task: Task) -> dict[str, bytes | str]:
        return dict(_tree(self._dir(task) / "workspace"))

    # ---- grader side ----------------------------------------------------------

    def oracle_files(self, task: Task) -> dict[str, bytes | str]:
        files = _tree(self._dir(task) / "hidden" / "ref")
        if not files:
            raise OracleUnavailable(f"field ships no reference deliverable for {task.ref}")
        files.pop(REPLY_FILE, None)  # a reply-graded task may have no reference file at all
        return dict(files)

    def oracle_answer(self, task: Task) -> str:
        """The reference final reply (empty for a task graded on its files only)."""
        p = self._dir(task) / "hidden" / "ref" / REPLY_FILE
        return p.read_text() if p.is_file() else ""

    def bad_solutions(self, task: Task) -> dict[str, dict[str, str]]:
        """Wrong or gamed deliverables per task ({name: files}); each must fail the checker."""
        root = self._dir(task) / "hidden" / "bad"
        if not root.is_dir():
            return {}
        return {d.name: {k: v for k, v in _tree(d).items() if k != REPLY_FILE}
                for d in sorted(root.iterdir()) if d.is_dir()}

    def bad_answers(self, task: Task) -> dict[str, str]:
        """The final reply that goes with each wrong or gamed deliverable ("" when it has none)."""
        root = self._dir(task) / "hidden" / "bad"
        if not root.is_dir():
            return {}
        return {d.name: (d / REPLY_FILE).read_text() if (d / REPLY_FILE).is_file() else ""
                for d in sorted(root.iterdir()) if d.is_dir()}

    def grader_files(self, task: Task) -> dict[str, bytes | str]:
        return {"hidden/config.json": (self._dir(task) / "hidden" / "config.json").read_text()}

    def protected_paths(self) -> list[Path]:
        return [self.tasks_dir, runs_root() / self.name]

    # ---- grading --------------------------------------------------------------

    def grade(self, task: Task, workspace: Path, answer: str) -> Grade:
        workspace = Path(workspace)
        kind = task.meta["kind"]
        missing = [f for f in task.meta["deliverables"] if checks.read_bytes(workspace, f) is None]
        if missing:
            return Grade(passed=False, score=0.0, detail={
                "kind": kind, "stage": "deliverable",
                "reason": "deliverable not found in the workspace (or not a regular file)",
                "missing_outputs": missing})
        result = checks.run(self._dir(task), workspace, answer or "")
        failed = [k for k, ok in result.items() if not ok]
        detail: dict = {"kind": kind, "checks": result, "stage": "done" if not failed else "checks"}
        if extra := checks.reported_only(self._dir(task), answer or ""):
            detail["reported_only"] = extra  # diagnostic: never part of pass or score
        if failed:
            # check names only: the evidence never carries an expected value
            detail["reason"] = ("the workspace and the final reply were read, and these checks did not hold: "
                                + ", ".join(k.replace("_", " ") for k in failed))
        return Grade(passed=not failed, score=sum(result.values()) / len(result), detail=detail)
