"""RTLV: a small in-repo set of synthetic RTL-design and verification tasks.

Unlike the other ``ext:`` adapters there is no upstream clone: the tasks live next to this
file under ``tasks/<ref>/`` and were written for this repository (see README.md).

Two task kinds, both graded with Icarus Verilog only (``iverilog -g2012`` + ``vvp``):

``rtl``  the agent completes a module skeleton from a specification. Grade: the agent's
         ``rtl/`` sources are compiled with a grader testbench the agent never sees; pass =
         the simulation exits 0, prints ``TEST PASSED`` and prints no failure line.
``tb``   the agent writes a self-checking testbench ``tb/tb_top.sv`` for a given module.
         Grade: the testbench must pass (exit 0, ``TEST PASSED``) on the reference RTL and
         must fail (non-zero exit, ``TEST FAILED``) on every seeded-defect variant of the
         RTL ("mutant") the agent never sees. Score = the fraction of those checks met.

Layout of one task::

    tasks/<ref>/task.json          kind, tier, prompt, deliverables
    tasks/<ref>/workspace/...      what the agent gets (specification, skeleton or given RTL)
    tasks/<ref>/hidden/...         grader side only: reference solution, grader testbench,
                                   mutants. Never seeded into a workspace; read only by
                                   ``grade`` / ``oracle_files`` after the agent has finished.

Hiding the grader side from the agent: every agent run is caged, and the macOS cage denies
any path with a ``pdrl_bench`` component (``isolation.default_deny_regexes``), which covers
this directory in every checkout; ``protected_paths`` declares it as well.

Standalone: stdlib only.
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

from pdrl_bench.contracts import Task
from pdrl_bench.ext_common.adapter import ExtBenchmarkAdapter, Grade, OracleUnavailable
from pdrl_bench.ext_common.env import runs_root

TASKS_DIR = Path(__file__).resolve().parent / "tasks"
LICENSE_ID = "in-repo synthetic tasks (project licence pending)"
#: Wall-clock limits. A testbench watchdog counts simulated time only, so a design looping at
#: zero delay never trips it; the grader kills the simulator instead.
COMPILE_TIMEOUT_S = 120.0
SIM_TIMEOUT_S = 120.0
PASS_MARK = "TEST PASSED"
FAIL_MARK = "TEST FAILED"
#: A grader-testbench log with any of these is a failure even when it also prints the pass mark.
_BAD_LOG = re.compile(r"FAIL|FATAL|\$fatal|timeout")
_GRADE_DIR = "_rtlv_grade"
_LOG_TAIL = 1500
_LOG_READ_MAX = 2_000_000
_SRC_SUFFIXES = (".sv", ".v")
#: A full-method variant is ``<source ref>__<variant id>``: the source task, statement rewritten.
VARIANT_SEP = "__"
VARIANT_MIN_CHARS = 200
VARIANT_MAX_CHARS = 4000


def _run(cmd: list[str], *, cwd: Path, timeout: float, log: Path) -> tuple[int | None, str, bool]:
    """Run ``cmd`` with its output in ``log``; returns (returncode, output tail, timed_out)."""
    timed_out = False
    with open(log, "wb") as fh:
        try:
            rc: int | None = subprocess.run(
                cmd, cwd=cwd, stdout=fh, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                timeout=timeout).returncode
        except subprocess.TimeoutExpired:
            rc, timed_out = None, True
    size = log.stat().st_size
    with open(log, "rb") as fh:
        if size > _LOG_READ_MAX:
            fh.seek(size - _LOG_READ_MAX)
        out = fh.read().decode(errors="replace")
    return rc, out, timed_out


def _sim(gdir: Path, name: str, sources: list[Path], top: str, *, include: Path | None = None) -> dict:
    """Compile ``sources`` with root module ``top`` and simulate; one check record."""
    simv = gdir / f"{name}.vvp"
    cmd = ["iverilog", "-g2012", "-s", top, "-o", str(simv)]
    if include is not None:
        cmd += ["-I", str(include)]
    rc, out, to = _run(cmd + [str(s) for s in sources], cwd=gdir, timeout=COMPILE_TIMEOUT_S,
                       log=gdir / f"{name}.compile.log")
    if rc != 0 or not simv.is_file():
        return {"compiled": False, "compile_timed_out": to, "compile_log": out[-_LOG_TAIL:]}
    rc, out, to = _run(["vvp", "-n", str(simv)], cwd=gdir, timeout=SIM_TIMEOUT_S,
                       log=gdir / f"{name}.sim.log")
    return {"compiled": True, "returncode": rc, "timed_out": to, "says_pass": PASS_MARK in out,
            "says_fail": FAIL_MARK in out, "bad_log": bool(_BAD_LOG.search(out)),
            "sim_tail": out[-_LOG_TAIL:]}


class RTLVAdapter(ExtBenchmarkAdapter):
    name = "rtlv"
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
            self._check_complete(t)

    def _dir(self, task: Task) -> Path:
        # a variant (full method) is its source task with a rewritten statement
        return self.tasks_dir / (task.meta.get("variant_of") or task.ref)

    # ---- full method: variants (the same task, statement rewritten) -----------

    def variant_family(self, task: Task) -> dict:
        """What a synthesizer needs to restate the task; never the reference solution, the
        grader testbench or a seeded defect."""
        return {"family": f"rtlv/{task.meta['kind']}", "tier": task.meta.get("tier"),
                "kind": task.meta["kind"], "task_statement": task.prompt,
                "workspace_files": sorted(self.starter_files(task)),
                "deliverables": list(task.meta["deliverables"])}

    def variant_spec_help(self, task: Task) -> str:
        return (
            'Each variant is {"title": <short label>, "instruction": <the task statement, rewritten>}.\n'
            "A variant is the SAME engineering task (same workspace files, same deliverable, same "
            "grader) stated differently: reorder it, change the wording and the emphasis, state the "
            "requirements as a colleague would in a ticket. Rules: keep every requirement and every "
            "file path of the original statement, including the deliverable path(s) "
            f"{', '.join(task.meta['deliverables'])} and the exact pass / fail strings and exit codes "
            "if the original names them; add no hint about how to solve it, no advice and no "
            f"requirement the original lacks; {VARIANT_MIN_CHARS}-{VARIANT_MAX_CHARS} characters.")

    def materialize_variant(self, task: Task, spec: dict, root: Path, vid: str) -> dict:
        text = spec.get("instruction") if isinstance(spec, dict) else None
        if not isinstance(text, str) or not VARIANT_MIN_CHARS <= len(text.strip()) <= VARIANT_MAX_CHARS:
            return {"ok": False, "why": f"instruction must be {VARIANT_MIN_CHARS}-{VARIANT_MAX_CHARS} characters"}
        text = text.strip()
        need = [*task.meta["deliverables"], *(p for p in self.starter_files(task) if p.startswith("specs/"))]
        missing = [p for p in need if p not in text]
        if missing:
            return {"ok": False, "why": f"instruction does not name {missing}"}
        if task.meta["kind"] == "tb" and not (PASS_MARK in text and FAIL_MARK in text):
            return {"ok": False, "why": "instruction dropped the pass / fail strings"}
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
                "why": "the statement is a verbatim copy" if same else "restated (same task, same grader)"}

    def _check_complete(self, task: Task) -> None:
        d = self._dir(task)
        need = [d / "workspace"]
        if task.meta["kind"] == "rtl":
            need += [d / "hidden" / "ref" / "rtl", d / "hidden" / "tb" / task.meta["testbench"]]
        else:
            need += [d / "workspace" / "rtl" / task.meta["dut"],
                     d / "hidden" / "ref" / "tb" / "tb_top.sv", d / "hidden" / "mutants"]
        missing = [str(p.relative_to(self.tasks_dir)) for p in need if not p.exists()]
        if missing:
            raise FileNotFoundError(f"rtlv task {task.ref} is incomplete: missing {missing}")
        if task.meta["kind"] == "tb" and not self._mutants(task):
            raise FileNotFoundError(f"rtlv task {task.ref} has no mutant")

    # ---- loading ------------------------------------------------------------

    def all_tasks(self) -> list[Task]:
        tasks = []
        for tj in sorted(self.tasks_dir.glob("*/task.json")):
            d = json.loads(tj.read_text())
            if d["ref"] != tj.parent.name:
                raise ValueError(f"rtlv: {tj} has ref {d['ref']!r}, expected {tj.parent.name!r}")
            if d["kind"] not in ("rtl", "tb"):
                raise ValueError(f"rtlv: {tj} has unknown kind {d['kind']!r}")
            meta = {k: v for k, v in d.items() if k not in ("ref", "prompt")}
            tasks.append(Task(ref=d["ref"], prompt=d["prompt"], category=d["kind"], meta=meta))
        return tasks

    def load(self, slice_spec: dict) -> list[Task]:
        tasks = self.all_tasks()
        if refs := slice_spec.get("task_refs"):
            by_ref = {t.ref: t for t in tasks}
            missing = [r for r in refs if r not in by_ref]
            if missing:
                raise KeyError(f"rtlv: unknown task refs {missing}")
            tasks = [by_ref[r] for r in refs]
        if (limit := slice_spec.get("limit")) is not None:
            tasks = tasks[: int(limit)]
        return tasks

    def control_features(self, task: Task) -> dict:
        return {"category": task.category, "family": task.meta.get("tier"), "size": None}

    # ---- what the agent gets --------------------------------------------------

    def starter_files(self, task: Task) -> dict[str, bytes | str]:
        root = self._dir(task) / "workspace"
        return {p.relative_to(root).as_posix(): p.read_text()
                for p in sorted(root.rglob("*")) if p.is_file()}

    # ---- grader side ----------------------------------------------------------

    def _mutants(self, task: Task) -> list[tuple[str, Path]]:
        root = self._dir(task) / "hidden" / "mutants"
        out = []
        for d in sorted(p for p in root.iterdir() if p.is_dir()):
            f = d / task.meta["dut"]
            if f.is_file():
                out.append((d.name, f))
        return out

    def oracle_files(self, task: Task) -> dict[str, bytes | str]:
        hidden = self._dir(task) / "hidden" / "ref"
        if task.meta["kind"] == "rtl":
            files = {f"rtl/{p.name}": p.read_text() for p in sorted((hidden / "rtl").iterdir())
                     if p.suffix in _SRC_SUFFIXES}
        else:
            files = {"tb/tb_top.sv": (hidden / "tb" / "tb_top.sv").read_text()}
        if not files:
            raise OracleUnavailable(f"rtlv ships no reference solution for {task.ref}")
        return files

    def grader_files(self, task: Task) -> dict[str, bytes | str]:
        d = self._dir(task) / "hidden"
        if task.meta["kind"] == "rtl":
            tb = d / "tb" / task.meta["testbench"]
            return {f"hidden/tb/{tb.name}": tb.read_text()}
        return {f"hidden/mutants/{name}/{f.name}": f.read_text() for name, f in self._mutants(task)}

    def protected_paths(self) -> list[Path]:
        return [self.tasks_dir, runs_root() / self.name]

    # ---- grading --------------------------------------------------------------

    def grade(self, task: Task, workspace: Path, answer: str) -> Grade:
        for tool in ("iverilog", "vvp"):
            if shutil.which(tool) is None:
                return Grade(passed=False, error=f"{tool} not on PATH")
        workspace = Path(workspace)
        missing = [f for f in task.meta["deliverables"] if not (workspace / f).is_file()]
        if missing:
            return Grade(passed=False, score=0.0, detail={
                "kind": task.meta["kind"], "stage": "deliverable",
                "reason": "deliverable not found in the workspace", "missing_outputs": missing})
        gdir = workspace / _GRADE_DIR
        if gdir.exists():
            shutil.rmtree(gdir)
        gdir.mkdir(parents=True)
        return (self._grade_rtl if task.meta["kind"] == "rtl" else self._grade_tb)(task, workspace, gdir)

    def _grade_rtl(self, task: Task, workspace: Path, gdir: Path) -> Grade:
        tb = self._dir(task) / "hidden" / "tb" / task.meta["testbench"]
        sources = sorted(
            p for d in task.meta["rtl_dirs"] for p in (workspace / d).rglob("*")
            if p.is_file() and p.suffix in _SRC_SUFFIXES and _GRADE_DIR not in p.parts)
        chk = _sim(gdir, "hidden_tb", [*sources, tb], tb.stem)
        detail: dict = {"kind": "rtl", "n_sources": len(sources)}
        if not chk["compiled"]:
            detail.update(stage="compile", reason="the design does not compile with the grader testbench",
                          compile_log=chk["compile_log"])
            return Grade(passed=False, score=0.0, detail=detail)
        ok = (chk["returncode"] == 0 and not chk["timed_out"] and chk["says_pass"] and not chk["bad_log"])
        detail.update(stage="sim", returncode=chk["returncode"], timed_out=chk["timed_out"])
        if not ok:
            detail.update(
                reason=("simulation hit the wall-clock limit" if chk["timed_out"]
                        else "the grader testbench reported failures"),
                sim_tail=chk["sim_tail"])
        return Grade(passed=ok, score=1.0 if ok else 0.0, detail=detail)

    def _grade_tb(self, task: Task, workspace: Path, gdir: Path) -> Grade:
        tb = workspace / "tb" / "tb_top.sv"
        # the reference DUT is the task's own copy, never the (possibly edited) workspace file
        ref = self._dir(task) / "workspace" / "rtl" / task.meta["dut"]
        inc = workspace / "tb"
        r = _sim(gdir, "ref", [ref, tb], "tb_top", include=inc)
        ref_ok = bool(r["compiled"] and r["returncode"] == 0 and not r["timed_out"] and r["says_pass"])
        checks = {"passes_on_reference": ref_ok}
        detail: dict = {"kind": "tb", "checks": checks}
        if not r["compiled"]:
            detail.update(stage="compile", reason="the testbench does not compile with the reference RTL",
                          compile_log=r["compile_log"])
        elif not ref_ok:
            detail.update(
                stage="reference",
                reason=("the testbench hit the wall-clock limit on the reference RTL" if r["timed_out"]
                        else "the testbench does not pass on the reference RTL "
                             f"(exit code {r['returncode']}, pass mark printed: {r['says_pass']})"),
                sim_tail=r["sim_tail"])
        survived = []
        mutants = self._mutants(task)
        for i, (name, src) in enumerate(mutants, 1):
            if not ref_ok:  # a testbench that fails the reference too detects nothing
                checks[f"fails_on_variant_{i}"] = False
                continue
            m = _sim(gdir, f"variant_{i}", [src, tb], "tb_top", include=inc)
            killed = bool(m["compiled"] and not m["timed_out"] and m["returncode"] not in (0, None)
                          and m["says_fail"])
            checks[f"fails_on_variant_{i}"] = killed
            if not killed:
                survived.append(i)
        if survived:
            # variants are numbered, never named: the evidence must not describe the seeded defect
            detail.update(stage="variants", reason=(
                f"the testbench passes on the reference RTL but did not fail (non-zero exit and "
                f"'{FAIL_MARK}') on {len(survived)} of {len(mutants)} seeded-defect variants of the RTL"))
        n_ok = sum(1 for v in checks.values() if v)
        passed = n_ok == len(checks)
        if passed:
            detail["stage"] = "done"
        return Grade(passed=passed, score=n_ok / len(checks), detail=detail)
