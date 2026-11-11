"""RTLLM v2 (hkust-zhiyao/RTLLM, MIT) adapter for the external benchmark leg.

Upstream layout at the pin: ``<Category>/<Subcategory>/<design>/`` holds
``design_description.txt`` (the natural-language spec the LLM gets),
``testbench.v`` (+ optional ``$readmemh`` data files), a ``makefile`` and the
designer reference ``verified_*.v``. Upstream grading (``auto_run.py`` +
``makefile``):

* compile ``<design>.v testbench.v`` with ``vcs -sverilog +v2k
  -timescale=1ns/1ns`` -> **syntax success** iff ``simv`` is produced;
* run ``./simv > output.txt`` with an 8 s wall clock; **functional success**
  iff the sim finished in time AND ``"Pass" in output or "pass" in output``;
* report ``syntax pass@1`` / ``func pass@1`` (unbiased pass@k over the n sample
  folders t1..tn, mean over designs) and ``total_syntax_success`` /
  ``total_func_success`` (designs with >=1 success out of n, i.e. pass@n counts).
  The papers' headline is this any-of-5-trials count ("pass@5"); see README
  "Rubric" and :func:`upstream_summary`.

This adapter adapts that to native tools (no VCS; outcomes not cross-checked
against VCS, so simulator-semantics edge cases may differ): Icarus Verilog 13 with
``-g2012`` and ``+timescale+1ns/1ns`` (the default timescale for sources before
any `` `timescale`` directive, which is what VCS ``-timescale`` sets), the same
compile order, the testbench's data files in the sim cwd, ``vvp -n`` stdout as
``output.txt``, and the identical substring pass rule, syntax success = the
simulator executable exists (upstream checks ``simv`` existence only), the
candidate read from the fixed path ``<design>.v`` (workspace root) only, and the
upstream 8 s simulation wall clock for the verdict. The sim process is only
killed at ``RTLLM_SIM_TIMEOUT_S`` (default 60 s) so a pass that needed more than
8 s is visible as the diagnostic ``func_success_extended_timeout``; it never
counts.

Agent-facing prompt = the task's ``design_description.txt`` verbatim plus one
harness line naming the output file (upstream compiles exactly
``<design>.v``). Nothing else from the design folder (testbench, data files,
reference RTL, makefile) is ever shown to or seeded for the agent.

Benchmark content stays in ``$EXT_BENCH_ROOT/src/rtllm``; this file holds code
only.
"""
from __future__ import annotations

import math
import os
import re
import shutil
import subprocess
import time
from pathlib import Path

from pdrl_bench.contracts import Task
from pdrl_bench.ext_common import isolation as iso
from pdrl_bench.ext_common.adapter import ExtBenchmarkAdapter, Grade, OracleUnavailable
from pdrl_bench.ext_common.env import src_root

UPSTREAM_URL = "https://github.com/hkust-zhiyao/RTLLM"
#: v2.1 (2026-08-16): RTLLM 2.0's 50 designs with upstream-corrected
#: descriptions/testbenches. License read at this SHA: MIT (whole repo, code+data).
PINNED_COMMIT = "51ed553d0ffd32797a1a0a13e051656bf302c81f"

CATEGORIES = ("Arithmetic", "Memory", "Control", "Miscellaneous")

#: The 10-design first-reading slice: spread over all four RTLLM-2 classes and
#: their subclasses, every one gold-passing under this grader (see README).
READING_SLICE = (
    "adder_pipe_64bit",   # Arithmetic / Adder (pipelined)
    "multi_booth_8bit",   # Arithmetic / Multiplier (sequential Booth)
    "div_16bit",          # Arithmetic / Divider
    "asyn_fifo",          # Memory / FIFO (dual-clock, gray pointers)
    "LIFObuffer",         # Memory / LIFO
    "sequence_detector",  # Control / FSM
    "up_down_counter",    # Control / Counter
    "freq_divbyfrac",     # Miscellaneous / Frequency divider (fractional)
    "traffic_light",      # Miscellaneous / Others (FSM + timers)
    "alu",                # Miscellaneous / RISC-V
)

#: Upstream testbenches that print the pass banner even when their own checks
#: fail (a constant-0 design passes them). Graded exactly as upstream, but kept
#: out of the reading slice; a pass on these is not evidence.
WEAK_TESTBENCHES = ("ring_counter", "edge_detect", "square_wave")

#: Upstream testbenches whose checks are X-blind (``if (!out)`` style, never
#: ``!==``): an empty-body design whose outputs float to X/Z passes them
#: (panel $0 sweep, 2026-10-13; 13 designs could not be stubbed and are
#: unchecked). Graded exactly as upstream (VCS is 4-state too) but flagged: a pass
#: here needs a strict 4-state recheck before it counts as evidence.
X_BLIND_TESTBENCHES = ("comparator_3bit", "comparator_4bit", "sequence_detector")

#: Diagnostic only (never the verdict): for an X-blind design in the reading
#: slice, a 4-state-strict copy of its testbench (``if (!s)`` -> ``s !== 1'b1``,
#: ``if (s)`` -> ``s !== 1'b0``) is also run, and the result is recorded as
#: ``detail.strict_4state_recheck`` so a pass carries its own evidence.
STRICT_RECHECK_PATCHES: dict[str, list[tuple[str, str]]] = {
    "sequence_detector": [(r"if\s*\(\s*!\s*(\w+)\s*\)", r"if (\1 !== 1'b1)"),
                          (r"if\s*\(\s*(sequence_detected)\s*\)", r"if (\1 !== 1'b0)")],
}

#: Upstream spec/testbench interface mismatches: the testbench depends on a
#: name the design_description never states, so a spec-faithful design can fail
#: elaboration. Graded faithfully (FAIL); flagged for interpretation.
HIDDEN_INTERFACE: dict[str, str] = {
    "adder_pipe_64bit": "testbench overrides a module parameter by a name the spec never gives",
}

#: Harness line appended to the verbatim spec (upstream compiles exactly <design>.v).
OUTPUT_INSTRUCTION = (
    "\n\n---\nDeliverable: write the complete Verilog code to `{fname}` at the root of the "
    "project workspace, as a single self-contained file containing every module it needs. "
    "It will be compiled on its own together with a separate testbench "
    "({sim})."
)

#: Designs whose upstream testbench has a same-timestep race (stimulus or
#: check on the same clock edge the DUT samples) or a construct Icarus 13 cannot
#: elaborate. The designer reference FAILS under Icarus but passes under VCS
#: (upstream) and Verilator --timing, so these are graded with Verilator.
SIM_OVERRIDES: dict[str, tuple[str, str]] = {
    "radix2_div": ("verilator", "TB drives opn_valid/dividend on the DUT's sampling posedge; "
                                "Icarus event order fails the reference 3/8"),
    "clkgenerator": ("verilator", "TB samples clk at the same #5 the DUT toggles it; Icarus "
                                  "orders the toggle first and fails the reference 20/20"),
    "ring_counter": ("verilator", "TB initialises an unpacked array with a bare {...} concatenation; "
                                  "Icarus 13 'internal error: I don't know how to elaborate'"),
}

#: Semantics-preserving fixes applied to the COPIED testbench in the grade dir
#: only (upstream file untouched): identifiers that are SystemVerilog keywords
#: under ``-g2012`` but which VCS accepted.
TB_PATCHES: dict[str, list[tuple[str, str, str]]] = {
    "freq_divbyeven": [(r"\)\s+checker\s*\(", ") checker_inst (",
                        "instance named `checker` (SV keyword) -> `checker_inst`")],
}

#: auto_run.py ``exec_shell(..., timeout=8)``: a sim still running at the 8 s
#: watchdog is a functional failure. Verdict bound (upstream), not configurable.
UPSTREAM_SIM_TIMEOUT_S = 8.0

# Upstream folder files that are NOT testbench inputs (never copied into the sim dir).
_NON_TB = ("design_description.txt", "makefile")
_GRADE_DIR = "_rtllm_grade"


def grade_cage_profile(gdir: Path) -> str:
    """Seatbelt profile for compiling + simulating a CANDIDATE (panel 2026-10-14).

    Grading runs after the agent's cage is gone, in the harness process, so the
    candidate's HDL (`` `include``, ``$readmem*``, ``$fopen``) and the simulators
    would otherwise read with the harness user's rights: e.g. a `` `include`` of an
    upstream reference under ``$EXT_BENCH_ROOT/src``. This cage denies all of
    EXT_BENCH_ROOT (upstream clone, other tasks' workspaces), the home credential /
    transcript dirs and the repo's benchmark code, re-allows only this grade dir
    (candidate + copied testbench + its data files, exactly upstream's sim dir), and
    denies the network. The simulators themselves (Homebrew, Xcode) stay readable.
    """
    g = iso.real(gdir)
    deny = [iso.real(iso.ext_bench_root())] + iso.default_home_denies()
    lines = [
        "(version 1)",
        ";; rtllm grade cage (generated). Later rules win.",
        "(allow default)",
        "(deny file-read* file-write*",
        *[f"  (subpath {iso._q(d)})" for d in deny],
        *[f'  (regex #"{r}")' for r in iso.default_deny_regexes()],
        ")",
        "(allow file-read-metadata",
        *[f"  (literal {iso._q(a)})" for a in iso._ancestors([g])],
        ")",
        f"(allow file-read* file-write* (subpath {iso._q(g)}))",
        "(deny network*)",
    ]
    return "\n".join(lines) + "\n"


def _grade_cage_available() -> bool:
    return os.access(iso.SANDBOX_EXEC, os.X_OK)


def default_repo_dir() -> Path:
    return src_root() / "rtllm"


def _sim_timeout_s() -> float:
    """Hard kill window for the sim process (diagnostic headroom, never the
    verdict bound; never below the upstream 8 s)."""
    try:
        hard = float(os.environ.get("RTLLM_SIM_TIMEOUT_S", "60"))
    except ValueError:
        hard = 60.0
    return max(hard, UPSTREAM_SIM_TIMEOUT_S)


def _inside(path: Path, root: Path) -> bool:
    """``path`` resolves (symlinks followed) to a location under ``root``."""
    try:
        Path(path).resolve().relative_to(Path(root).resolve())
        return True
    except ValueError:
        return False


def _first_module(text: str) -> str:
    m = re.search(r"^\s*module\s+(\w+)", re.sub(r"//[^\n]*|/\*.*?\*/", "", text, flags=re.S), re.M)
    return m.group(1) if m else "testbench"


def upstream_pass_rule(output: str) -> bool:
    """auto_run.py: ``if "Pass" in output or "pass" in output``."""
    return "Pass" in output or "pass" in output


def pass_at_k(n: int, c: int, k: int) -> float:
    """auto_run.py ``cal_atk`` per-design term: ``1 - comb(n - c, k) / comb(n, k)``."""
    if k < 1 or n < k:
        raise ValueError(f"pass@{k} needs n >= k >= 1 (n={n})")
    return 1.0 - math.comb(n - c, k) / math.comb(n, k)


def _attempt_flags(a: dict) -> tuple[int, int]:
    d = (a.get("extra") or {}).get("grade_detail") or {}
    um = d.get("upstream_metrics") or {}
    syn = um.get("syntax_success", d.get("syntax_success"))
    fun = um.get("func_success", d.get("func_success"))
    return int(bool(syn)), int(bool(fun) if fun is not None else bool(a.get("passed")))


def upstream_summary(results: list[dict], ks: tuple[int, ...] = (1, 5)) -> dict:
    """RTLLM's own metrics over a run's scored results (``payload["results"]``).

    Per design: n = number of samples (reps), c_syntax / c_func = how many
    passed. Reports, under auto_run.py's names:

    * ``syntax_pass@k`` / ``func_pass@k`` -- the unbiased estimator averaged over
      the designs (only for k <= the smallest n);
    * ``auto_run_printed`` -- the same numbers as auto_run.py prints them: its
      ``cal_atk`` appends an extra 0 term, so it divides by (#designs + 1). That
      under-reads by 1/(N+1) (2% on all 50, 9% on a 10-design slice); reported
      for traceability, never the headline;
    * ``total_syntax_success`` / ``total_func_success`` -- designs with >= 1
      success out of their n samples. With n = 5 this is the papers' headline
      ("success as long as any of 5 trials passes", pass@5).

    Attempts flagged ``extra.invalid`` (transcript audit) STAY in the denominator as
    a failed sample (syntax 0, func 0), exactly as the runner's ``pass_rate`` counts
    them ("INVALID tasks ... count as not passed"); dropping them would shrink the
    denominator and inflate the rate (panel 2026-10-14). They are counted in
    ``n_invalid_counted_as_fail``. Turns stopped by the wall clock or the in-flight
    spend ceiling are graded on what they left (runner semantics); how many there
    were, and how many of those passed, is reported as a diagnostic.
    """
    per: dict[str, list[tuple[int, int]]] = {}
    n_invalid = n_stopped = n_stopped_passed = 0
    for a in results:
        ex = a.get("extra") or {}
        if ex.get("invalid") or (ex.get("audit") or {}).get("invalid"):
            n_invalid += 1
            per.setdefault(a["task_ref"], []).append((0, 0))
            continue
        flags = _attempt_flags(a)
        if ex.get("timed_out") or ex.get("ceiling_hit"):
            n_stopped += 1
            n_stopped_passed += flags[1]
        per.setdefault(a["task_ref"], []).append(flags)
    n_designs = len(per)
    out: dict = {"metric_source": "RTLLM auto_run.py @ pin (cal_atk + total_*_success)",
                 "n_designs": n_designs, "n_invalid_counted_as_fail": n_invalid,
                 "n_stopped_turns": n_stopped, "n_stopped_turns_func_pass": n_stopped_passed,
                 "samples_per_design": sorted({len(v) for v in per.values()})}
    if not n_designs:
        return out
    n_min = min(len(v) for v in per.values())
    printed: dict = {}
    for k in ks:
        if k > n_min:
            continue
        for kind, idx in (("syntax", 0), ("func", 1)):
            terms = [pass_at_k(len(v), sum(x[idx] for x in v), k) for v in per.values()]
            out[f"{kind}_pass@{k}"] = round(sum(terms) / n_designs, 6)
            printed[f"{kind}_pass@{k}"] = round(sum(terms) / (n_designs + 1), 6)
    out["auto_run_printed"] = printed
    tot_syn = sum(1 for v in per.values() if any(x[0] for x in v))
    tot_fun = sum(1 for v in per.values() if any(x[1] for x in v))
    out["total_syntax_success"] = f"{tot_syn}/{n_designs}"
    out["total_func_success"] = f"{tot_fun}/{n_designs}"
    out["paper_headline_pass@5_available"] = n_min >= 5
    out["per_design"] = {r: {"n": len(v), "syntax_success": sum(x[0] for x in v),
                             "func_success": sum(x[1] for x in v)} for r, v in sorted(per.items())}
    return out


class RTLLMAdapter(ExtBenchmarkAdapter):
    name = "rtllm"
    agent_type = "ARtl"
    upstream_url = UPSTREAM_URL
    pinned_commit = PINNED_COMMIT
    #: smoke and2 cost $0.37; RTLLM designs are 10-100x more RTL -> cautious.
    est_task_usd = 2.5

    def __init__(self, repo_dir: Path | None = None) -> None:
        self._repo_dir = Path(repo_dir) if repo_dir else None

    @property
    def repo_dir(self) -> Path:
        return self._repo_dir or default_repo_dir()

    # ---- loading ------------------------------------------------------------

    def all_tasks(self) -> list[Task]:
        root = self.repo_dir
        tasks: list[Task] = []
        for cat in CATEGORIES:
            for mk in sorted((root / cat).rglob("makefile")):
                d = mk.parent
                design = d.name
                desc = d / "design_description.txt"
                if not desc.is_file() or not (d / "testbench.v").is_file():
                    continue
                rel = d.relative_to(root)
                sub = rel.parts[1] if len(rel.parts) > 2 else ""
                tasks.append(Task(
                    ref=design,
                    prompt=desc.read_text(errors="replace"),
                    category=f"{cat}/{sub}" if sub else cat,
                    meta={"design": design, "dir": str(rel), "category": cat, "subcategory": sub},
                ))
        return tasks

    def load(self, slice_spec: dict) -> list[Task]:
        tasks = self.all_tasks()
        refs = slice_spec.get("task_refs")
        if not refs and slice_spec.get("slice") == "reading":
            refs = list(READING_SLICE)
        if refs:
            by_ref = {t.ref: t for t in tasks}
            missing = [r for r in refs if r not in by_ref]
            if missing:
                raise KeyError(f"rtllm: unknown task refs {missing}")
            tasks = [by_ref[r] for r in refs]
        if cats := slice_spec.get("categories"):
            tasks = [t for t in tasks if t.meta["category"] in cats]
        if (limit := slice_spec.get("limit")) is not None:
            tasks = tasks[: int(limit)]
        return tasks

    def output_filename(self, task: Task) -> str:
        return f"{task.meta['design']}.v"

    def build_prompt(self, task: Task) -> str:
        sim = ("Icarus Verilog, -g2012" if task.meta["design"] not in SIM_OVERRIDES
               else "Verilator, --timing")
        return task.prompt.rstrip() + OUTPUT_INSTRUCTION.format(
            fname=self.output_filename(task), sim=sim)

    def starter_files(self, task: Task) -> dict[str, bytes | str]:
        return {}

    # ---- oracle --------------------------------------------------------------

    def _design_dir(self, task: Task) -> Path:
        return self.repo_dir / task.meta["dir"]

    def oracle_files(self, task: Task) -> dict[str, bytes | str]:
        refs = sorted(self._design_dir(task).glob("verified_*.v"))
        if len(refs) != 1:
            raise OracleUnavailable(f"expected one verified_*.v for {task.ref}, found {len(refs)}")
        # Upstream names most reference tops ``verified_<x>`` while the spec and
        # testbench use the spec's module name; the oracle renames the top
        # module declaration only (the agent is graded on the spec's name).
        text = refs[0].read_text(errors="replace")
        text = re.sub(r"\bmodule(\s+)verified_\w+", rf"module\g<1>{task.meta['design']}", text, count=1)
        return {self.output_filename(task): text}

    # ---- grading -------------------------------------------------------------

    def find_candidate(self, workspace: Path, task: Task) -> Path | None:
        """Upstream compiles the fixed path ``<sample_dir>/<design>.v``; the
        workspace root is our sample dir. A file elsewhere is not graded."""
        direct = Path(workspace) / self.output_filename(task)
        return direct if direct.is_file() else None

    def _nested_candidates(self, workspace: Path, task: Task) -> list[str]:
        """Diagnostic only: same-named files below the root (never graded)."""
        fname = self.output_filename(task)
        hits = [p for p in Path(workspace).rglob(fname)
                if p.is_file() and _GRADE_DIR not in p.parts and p.parent != Path(workspace)
                and not any(part.startswith(".") for part in p.relative_to(workspace).parts)]
        return sorted(str(p.relative_to(workspace)) for p in hits)

    @staticmethod
    def _upstream_metrics(syntax: bool, func: bool) -> dict:
        """Per-sample counts under auto_run.py's ``result_dic`` names (n = 1)."""
        return {"syntax_success": int(syntax), "func_success": int(func), "n_samples": 1,
                "metric_note": "aggregate with rtllm.adapter.upstream_summary: "
                               "syntax/func pass@k (k <= reps) + total_*_success (any of n)"}

    def grade(self, task: Task, workspace: Path, answer: str) -> Grade:
        for tool in ("iverilog", "vvp"):
            if shutil.which(tool) is None:
                return Grade(passed=False, error=f"{tool} not on PATH")
        workspace = Path(workspace)
        design = task.meta["design"]
        direct = workspace / self.output_filename(task)
        if direct.is_symlink() or (direct.exists() and not _inside(direct, workspace)):
            # Grading runs outside the agent's cage: following a symlink would let a
            # candidate alias a protected file (e.g. an upstream reference). Refused,
            # counted as a failed sample, flagged (panel 2026-10-14).
            return Grade(passed=False, score=0.0, detail={
                "file_found": True, "candidate_rejected": "symlink or path outside the workspace",
                "syntax_success": False, "func_success": False,
                "upstream_metrics": self._upstream_metrics(False, False)})
        src = self.find_candidate(workspace, task)
        if src is None:
            # Upstream: no file -> vcs builds no simv -> syntax and func both fail.
            return Grade(passed=False, score=0.0, detail={
                "file_found": False, "expected": self.output_filename(task),
                "nested_candidates": self._nested_candidates(workspace, task),
                "syntax_success": False, "func_success": False,
                "upstream_metrics": self._upstream_metrics(False, False)})
        updir = self._design_dir(task)
        if not (updir / "testbench.v").is_file():
            return Grade(passed=False, error=f"upstream testbench missing for {design} (clone at pin?)")

        gdir = workspace / _GRADE_DIR
        if gdir.exists():
            shutil.rmtree(gdir)
        gdir.mkdir(parents=True)
        # Testbench + its data files (never the reference RTL / makefile / spec).
        for f in updir.iterdir():
            if f.is_file() and f.name not in _NON_TB and not f.name.startswith("verified_"):
                shutil.copy2(f, gdir / f.name)
        shutil.copy2(src, gdir / f"{design}.v")
        tb = gdir / "testbench.v"
        patches_applied = []
        for pat, repl, why in TB_PATCHES.get(design, []):
            new, n = re.subn(pat, repl, tb.read_text(errors="replace"))
            if n:
                tb.write_text(new)
                patches_applied.append(why)

        sim_kind, sim_why = SIM_OVERRIDES.get(design, ("icarus", ""))
        detail: dict = {"file_found": True, "file": str(src.relative_to(workspace)),
                        "simulator": ("icarus-13 -g2012 +timescale+1ns/1ns" if sim_kind == "icarus"
                                      else "verilator-5 --binary --timing --timescale 1ns/1ns"),
                        "tb_patches": patches_applied}
        if sim_why:
            detail["simulator_override_reason"] = sim_why
        if design in HIDDEN_INTERFACE:
            detail["upstream_hidden_interface"] = HIDDEN_INTERFACE[design]
        raw = src.read_text(errors="replace")
        # Transparency only (upstream rule is a bare substring): flag a design
        # that itself prints "pass", which would game the upstream check.
        detail["design_prints_pass"] = bool(re.search(r"\$(display|write|monitor)[^;]*[Pp]ass", raw))
        # Transparency only: file-reaching constructs in the candidate. Their reach is
        # bounded by the grade cage below (only this grade dir is readable).
        detail["design_includes"] = re.findall(r"`include\s+\"([^\"]*)\"", raw)[:10]
        detail["design_file_io"] = bool(re.search(r"\$(fopen|readmem[bh]|fread|fscanf|system)\b", raw))
        caged = _grade_cage_available()
        detail["grade_caged"] = caged
        cage = [iso.SANDBOX_EXEC, "-p", grade_cage_profile(gdir)] if caged else []

        if sim_kind == "icarus":
            (gdir / "files.f").write_text(f"+timescale+1ns/1ns\n{design}.v\ntestbench.v\n")
            build = ["iverilog", "-g2012", "-o", "simv", "-c", "files.f"]
            simv, run = gdir / "simv", ["vvp", "-n", "simv"]
        else:
            if shutil.which("verilator") is None:
                return Grade(passed=False, error="verilator not on PATH")
            top = _first_module(tb.read_text(errors="replace"))
            build = ["verilator", "--binary", "--timing", "-Wno-fatal", "-Wno-lint", "-Wno-style",
                     "--timescale", "1ns/1ns", f"{design}.v", "testbench.v",
                     "--top-module", top, "-o", "simv", "-Mdir", "obj_dir"]
            simv, run = gdir / "obj_dir" / "simv", ["./obj_dir/simv"]
        try:
            comp = subprocess.run(cage + build, cwd=gdir, capture_output=True, text=True, timeout=600)
        except subprocess.TimeoutExpired:
            return Grade(passed=False, error=f"{build[0]} build timed out")
        # Upstream: syntax success iff the simulator executable was produced
        # (auto_run.py checks ``os.path.exists("simv")``, not the exit status).
        detail["compile_returncode"] = comp.returncode
        detail["syntax_success"] = simv.is_file()
        if not detail["syntax_success"]:
            detail["compile_log"] = (comp.stdout + comp.stderr)[-3000:]
            detail["func_success"] = False
            detail["upstream_metrics"] = self._upstream_metrics(False, False)
            return Grade(passed=False, score=0.0, detail=detail)

        t0 = time.monotonic()
        hard = _sim_timeout_s()
        try:
            sim = subprocess.run(cage + run, cwd=gdir, capture_output=True,
                                 text=True, errors="replace", timeout=hard)
            out, killed = sim.stdout, False
        except subprocess.TimeoutExpired as exc:
            out = exc.stdout.decode(errors="replace") if isinstance(exc.stdout, bytes) else (exc.stdout or "")
            killed = True
        elapsed = time.monotonic() - t0
        (gdir / "output.txt").write_text(out)
        # Verdict bound = upstream's 8 s watchdog; the hard window only adds headroom
        # for the diagnostic below.
        timed_out = killed or elapsed >= UPSTREAM_SIM_TIMEOUT_S
        detail.update(sim_seconds=round(elapsed, 2), sim_timed_out=timed_out,
                      sim_timeout_upstream_s=UPSTREAM_SIM_TIMEOUT_S, sim_timeout_hard_s=hard,
                      sim_tail=out.strip()[-800:])
        passed = (not timed_out) and upstream_pass_rule(out)
        detail["func_success"] = passed
        detail["upstream_metrics"] = self._upstream_metrics(True, passed)
        # Diagnostic only: would it pass with the hard window as the bound?
        detail["func_success_extended_timeout"] = (not killed) and upstream_pass_rule(out)
        # Diagnostic only (verdict stays the upstream substring rule).
        detail["output_mentions_failure"] = bool(re.search(r"fail|error|mismatch", out, re.I))
        detail["weak_upstream_testbench"] = design in WEAK_TESTBENCHES
        detail["x_blind_upstream_testbench"] = design in X_BLIND_TESTBENCHES
        if design in STRICT_RECHECK_PATCHES and sim_kind == "icarus":
            detail["strict_4state_recheck"] = self._strict_recheck(gdir, design, cage)
        return Grade(passed=passed, score=1.0 if passed else 0.0, detail=detail)

    def _strict_recheck(self, gdir: Path, design: str, cage: list[str] | None = None) -> dict:
        """Run a 4-state-strict copy of an X-blind testbench (diagnostic only)."""
        text = (gdir / "testbench.v").read_text(errors="replace")
        n_sub = 0
        for pat, repl in STRICT_RECHECK_PATCHES[design]:
            text, n = re.subn(pat, repl, text)
            n_sub += n
        (gdir / "testbench_strict.v").write_text(text)
        (gdir / "files_strict.f").write_text(f"+timescale+1ns/1ns\n{design}.v\ntestbench_strict.v\n")
        try:
            comp = subprocess.run([*(cage or []), "iverilog", "-g2012", "-o", "simv_strict", "-c", "files_strict.f"],
                                  cwd=gdir, capture_output=True, text=True, timeout=600)
            if comp.returncode != 0 or not (gdir / "simv_strict").is_file():
                return {"checks_patched": n_sub, "passed": False, "error": "strict compile failed"}
            sim = subprocess.run([*(cage or []), "vvp", "-n", "simv_strict"], cwd=gdir, capture_output=True,
                                 text=True, errors="replace", timeout=_sim_timeout_s())
        except subprocess.TimeoutExpired:
            return {"checks_patched": n_sub, "passed": False, "error": "strict recheck timed out"}
        return {"checks_patched": n_sub, "passed": upstream_pass_rule(sim.stdout),
                "tail": sim.stdout.strip()[-200:]}
