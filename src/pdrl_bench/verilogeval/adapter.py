"""VerilogEval v2 (spec-to-rtl) adapter for the external-benchmark leg (ARtl).

Upstream: https://github.com/NVlabs/verilog-eval, pinned below. 156 problems in
``dataset_spec-to-rtl/``; each has ``<id>_prompt.txt`` (the spec the agent sees),
``<id>_test.sv`` (testbench, module ``tb``) and ``<id>_ref.sv`` (golden
``RefModule``). Testbench and reference are grader-only: they are never seeded
into the agent workspace nor quoted in the prompt.

Grading reproduces upstream ``Makefile.in`` + ``scripts/sv-iv-analyze`` exactly:

* compile ``iverilog -Wall -Winfloop -Wno-timescale -g2012 -s tb -o <bin>
  <sample>.sv <id>_test.sv <id>_ref.sv`` (same flags, same file order);
* run the binary with a 30 s wall-clock limit (upstream ``timeout 30``), append
  ``TIMEOUT`` to the log on expiry;
* classify the combined compile+sim log with the same rules and order as
  ``analyze_result``: pass (``.``) iff no compile-error marker fired and the log
  has ``Mismatches: 0 in N samples``.

The agent's deliverable is the file ``TopModule.sv`` in its workspace. If no
workspace file defines ``module TopModule``, the grader falls back to extracting
code from the final chat answer with the upstream spec-to-rtl extraction rules
(``[BEGIN]``/``[DONE]``, else the first fenced block, else bare text) -- recorded
as ``sample_source``.

No benchmark content is stored in the repo: everything is read at run time from
the pinned clone under ``EXT_BENCH_ROOT/src/verilogeval``.
"""
from __future__ import annotations

import functools
import os
import re
import shutil
import subprocess
from pathlib import Path

from pdrl_bench.contracts import Task
from pdrl_bench.ext_common.adapter import ExtBenchmarkAdapter, Grade
from pdrl_bench.ext_common.env import ext_bench_root, src_root

UPSTREAM_URL = "https://github.com/NVlabs/verilog-eval"
#: main @ 2025-02-07 "Fixing small typo in sv-generate reporting" (v2 dataset).
PINNED_COMMIT = "c498220d0a52248f8e3fdffe279075215bde2da6"
DATASET_DIR = "dataset_spec-to-rtl"

#: Upstream compile command (Makefile.in IVERILOG_COMPILE) and sim timeout.
IVERILOG_FLAGS = ["-Wall", "-Winfloop", "-Wno-timescale", "-g2012", "-s", "tb"]
SIM_TIMEOUT_S = 30
COMPILE_TIMEOUT_S = 120

#: Upstream README: "iverilog (v12)" -- "iverilog v13 (development release) is not
#: supported". v13 rejects the testbenches' forward reference to ``tb_mismatch``
#: in ``$dumpvars`` (all 156 golds fail), so the grader REQUIRES v12. Built from
#: steveicarus/iverilog tag v12_0 into the scratch dir (see README.md).
REQUIRED_IVERILOG_MAJOR = "12"


def iverilog_bin_dir() -> Path:
    env = os.environ.get("VERILOGEVAL_IVERILOG_BIN")
    return Path(env) if env else ext_bench_root() / "tools" / "iverilog12" / "bin"


@functools.lru_cache(maxsize=4)
def _iverilog_version(iverilog: str) -> str:
    out = subprocess.run([iverilog, "-V"], capture_output=True, text=True, timeout=30)
    m = re.search(r"Icarus Verilog version (\S+)", (out.stdout or "") + (out.stderr or ""))
    return m.group(1) if m else "unknown"


def resolve_tools() -> tuple[str, str, str]:
    """(iverilog, vvp, version); raises RuntimeError unless iverilog v12."""
    d = iverilog_bin_dir()
    iverilog, vvp = d / "iverilog", d / "vvp"
    if not (iverilog.is_file() and vvp.is_file()):
        raise RuntimeError(f"iverilog v12 not found at {d} (set VERILOGEVAL_IVERILOG_BIN; upstream does not support v13)")
    ver = _iverilog_version(str(iverilog))
    if ver.split(".")[0] != REQUIRED_IVERILOG_MAJOR:
        raise RuntimeError(f"{iverilog} is version {ver}; VerilogEval requires iverilog v12")
    return str(iverilog), str(vvp), ver

#: 10-problem reading slice: problems at 1-based positions 8, 24, ..., 152 of
#: ``problems.txt`` (every 16th), spread across combinational, sequential and FSM
#: problems; all ten pass the $0 gold/oracle check. See README.md.
READING_SLICE = [
    "Prob008_m2014_q4h",
    "Prob024_hadd",
    "Prob040_count10",
    "Prob056_ece241_2013_q7",
    "Prob072_thermostat",
    "Prob088_ece241_2014_q5b",
    "Prob104_mt2015_muxdff",
    "Prob120_fsm3s",
    "Prob136_m2014_q6",
    "Prob152_lemmings3",
]

#: Problems whose upstream GOLD fails the upstream grader at the pin (dataset
#: defects, not harness bugs) -- unpassable for any candidate; reported, kept in
#: the full set for parity with upstream scoring, never chosen for a slice.
#:   Prob082_lfsr32, Prob141_count_clock, Prob156_review2015_fancytimer: the
#:     stimulus runs 200k cycles (2,000,000 ps) but the testbench's own watchdog
#:     prints "TIMEOUT" at #1000000, which sv-iv-analyze classifies as T.
#:   Prob099_m2014_q6c: prompt/ref declare Y1/Y3 but the testbench binds Y2/Y4.
GOLD_FAILS_UPSTREAM = (
    "Prob082_lfsr32",
    "Prob099_m2014_q6c",
    "Prob141_count_clock",
    "Prob156_review2015_fancytimer",
)

SAMPLE_FILE = "TopModule.sv"

AGENT_INSTRUCTIONS = (
    "Deliverable: write the complete SystemVerilog implementation of the module "
    f"`TopModule` to the file `{SAMPLE_FILE}` in the project root. Keep the module "
    "name and the port names, directions and widths exactly as specified. The file "
    "must compile with Icarus Verilog (`iverilog -g2012`). Put only `TopModule` "
    "(and any helper submodules it instantiates) in that file; no testbench."
)


# --------------------------------------------------------------------------- #
# upstream semantics (ported verbatim in behaviour)
# --------------------------------------------------------------------------- #

#: Upstream failure-code names, verbatim from ``count_failures.py`` at the pin
#: (its dict lists ``'.'`` twice; the later ``'No Mismatches'`` wins, as in Python).
#: ``'?'`` is ours: a planned sample that was never graded (upstream's own
#: ``ResultRecord`` default, counted as not-passed by ``sv-iv-analyze``).
CODE_TO_REASON = {
    ".": "No Mismatches",
    "S": "Syntax Error",
    "e": "Explicit Cast Required",
    "0": "Sized Numeric Constant Error",
    "n": "No Sensitivities Warning",
    "w": "Declared as Wire",
    "m": "Unknown Module Type",
    "p": "Unable to Bind Wire/Reg",
    "c": "Unable to Bind Wire/Reg `clk`",
    "T": "Timeout",
    "r": "Async reset found",
    "C": "Compiler error",
    "R": "Runtime error",
    "?": "Unscored (no graded sample)",
}
#: Paper (arXiv 2408.11053, failure analysis) splits failures into compile-time
#: and runtime classes; ``count_failures.py`` lists r, R, T last as the runtime set.
COMPILE_TIME_CODES = frozenset("Se0nwmpcC")
RUNTIME_CODES = frozenset("TrR")


def failure_stage(code: str) -> str:
    if code == ".":
        return "pass"
    if code in COMPILE_TIME_CODES:
        return "compile"
    if code in RUNTIME_CODES:
        return "runtime"
    return "unscored"


def upstream_sample_metrics(passfail: str) -> dict:
    """Per-sample record under upstream names (``summary.csv`` row for n=1:
    ``npass``, ``nsamples``, ``pass_rate``; paper metric ``pass@1``)."""
    ok = passfail == "."
    return {
        "metric": "pass@1",
        "npass": int(ok),
        "nsamples": 1,
        "pass_rate": 1.0 if ok else 0.0,
        "pass@1": 1.0 if ok else 0.0,
        "passfail": passfail,
        "failure_reason": CODE_TO_REASON.get(passfail, "Unknown Reason"),
        "failure_stage": failure_stage(passfail),
    }


_MISMATCH_RE = re.compile(r"^Mismatches: (\d+) in \d+ samples$")


def classify_log(log_text: str, sample_text: str) -> tuple[str, int]:
    """Port of ``sv-iv-analyze.analyze_result`` (compile log + verilog parts).

    Returns ``(passfail, num_mismatch)``; ``passfail == '.'`` is a pass. Codes:
    S syntax, e explicit-cast, 0 zero-width const, n no sensitivities, w wire
    assigned procedurally, m unknown module, c clk binding, p port binding,
    C other compile error, T timeout, r reset in sensitivity list, R runtime
    mismatch.
    """
    passfail = "?"
    num_mismatch = 0
    error_c = error_p = no_mismatch = False
    for raw in log_text.splitlines():
        line = raw  # upstream iterates file lines (with "\n"); re.match on ^...$ is equivalent
        if "syntax error" in line:
            passfail = "S"
            break
        if "error" in line:
            error_c = True
        if "error: This assignment requires an explicit cast" in line:
            passfail = "e"
            break
        if "error: Sized numeric constant must have a size greater than zero" in line:
            passfail = "0"
            break
        if "warning: always_comb process has no sensitivities" in line:
            passfail = "n"
            break
        if "found no sensitivities so it will never trigger" in line:
            passfail = "n"
            break
        if "is declared here as wire" in line:
            passfail = "w"
            break
        if "Unknown module type" in line:
            passfail = "m"
            break
        if "Unable to bind wire/reg" in line:
            error_p = True
        if "Unable to bind wire/reg/memory `clk'" in line:
            passfail = "c"
            break
        if "TIMEOUT" in line:
            passfail = "T"
            break
        m = _MISMATCH_RE.match(line)
        if m:
            n = int(m.group(1))
            if n == 0:
                no_mismatch = True
            else:
                num_mismatch = n
    if passfail == "?" and error_p:
        passfail = "p"
    if passfail == "?" and error_c:
        passfail = "C"
    if passfail == "?" and no_mismatch:
        passfail = "."
    if passfail == "?":
        for line in sample_text.splitlines():
            if "posedge reset" in line or "negedge reset" in line or "posedge r)" in line:
                passfail = "r"
                break
        if passfail == "?":
            passfail = "R"
    return passfail, num_mismatch


#: Comment upstream ``sv-generate`` appends when a spec-to-rtl response did not
#: use ``[BEGIN]``/``[DONE]`` (it still names the old ``<CODE>`` markers).
_UPSTREAM_NO_MARKERS_COMMENT = "// VERILOG-EVAL: response did not use <CODE></CODE> correctly"


def _extract_upstream(answer: str) -> tuple[str, list[str]]:
    """Port of upstream spec-to-rtl response extraction (``sv-generate`` main,
    ``task == "spec-to-rtl"``). Returns ``(mode, lines)``:

    * ``"delimited"``: ``[BEGIN]`` and ``[DONE]`` both found -> the lines between;
    * ``"half"``: only ``[BEGIN]`` found -> upstream writes an empty sample;
    * ``"fallback"``: no ``[BEGIN]`` -> upstream's backtick pass: with >= 2 lines
      starting with ```` ``` ```` the text between the FIRST two such lines
      (whatever it holds); otherwise every line up to and including the first
      ``endmodule``, skipping lines before ``module TopModule`` when that module
      line precedes any ``endmodule``.
    """
    lines = (answer or "").splitlines()
    out: list[str] = []
    start = end = False
    for line in lines:
        if not start:
            if line.strip() == "[BEGIN]":
                start = True
            elif line.lstrip().startswith("[BEGIN]"):
                out.append(line.lstrip().replace("[BEGIN]", ""))
                start = True
        elif not end:
            if line.strip() == "[DONE]":
                end = True
            elif line.rstrip().endswith("[DONE]"):
                out.append(line.rstrip().replace("[DONE]", ""))
                end = True
            else:
                out.append(line)
    if start and end:
        return "delimited", out
    if start or end:
        return "half", []
    backticks = 0
    endmodule_first = module_exists = False
    for line in lines:
        if line.startswith("```"):
            backticks += 1
        elif line.startswith("endmodule"):
            if not module_exists:
                endmodule_first = True
        elif line.startswith("module TopModule"):
            module_exists = True
    if endmodule_first:
        module_exists = False
    out = []
    first_bt = second_bt = found_module = found_endmodule = False
    for line in lines:
        echo = True
        if line.strip().startswith("module TopModule"):
            found_module = True
        if backticks >= 2:
            if (not first_bt) or second_bt:
                echo = False
        else:
            if found_endmodule:
                echo = False
            if module_exists and not found_module:
                echo = False
        if line.startswith("```"):
            if not first_bt:
                first_bt = True
            else:
                second_bt = True
            echo = False
        elif line.strip().startswith("endmodule"):
            found_endmodule = True
        if echo:
            out.append(line)
    return "fallback", out


def upstream_sample_text(answer: str) -> str:
    """The exact ``<id>_sample01.sv`` content upstream ``sv-generate`` writes for a
    spec-to-rtl response: a leading blank line, the extracted lines, and (for a
    response without ``[BEGIN]``/``[DONE]``) upstream's trailing marker comment.

    Graded as-is even when it holds no ``module TopModule``: upstream compiles
    whatever was extracted, so the failure code (S, m, ...) is upstream's own.
    """
    mode, lines = _extract_upstream(answer)
    body = "".join(f"{ln}\n" for ln in lines)
    if mode == "fallback":
        body += f"\n{_UPSTREAM_NO_MARKERS_COMMENT}\n"
    return f"\n{body}\n"


def extract_code_from_answer(answer: str) -> str | None:
    """The code part of :func:`upstream_sample_text` (no upstream framing lines),
    or ``None`` when it holds no ``module TopModule`` (such a sample cannot pass
    upstream: ``tb`` instantiates ``TopModule``). Diagnostic helper; the grader
    compiles :func:`upstream_sample_text` itself.
    """
    if not answer:
        return None
    _mode, lines = _extract_upstream(answer)
    text = "\n".join(lines)
    return text if re.search(r"\bmodule\s+TopModule\b", text) else None


# --------------------------------------------------------------------------- #
# adapter
# --------------------------------------------------------------------------- #


class VerilogEvalAdapter(ExtBenchmarkAdapter):
    name = "verilogeval"
    agent_type = "ARtl"
    upstream_url = UPSTREAM_URL
    pinned_commit = PINNED_COMMIT
    #: Smoke (trivial and2) cost $0.37; VerilogEval problems range from one-line
    #: assigns to FSMs/branch predictors, so budget conservatively.
    est_task_usd = 2.0

    def __init__(self, repo_dir: Path | None = None) -> None:
        self._repo_dir = Path(repo_dir) if repo_dir else None

    # ---- data -------------------------------------------------------------

    @property
    def repo_dir(self) -> Path:
        return self._repo_dir or (src_root() / self.name)

    @property
    def dataset_dir(self) -> Path:
        return self.repo_dir / DATASET_DIR

    def problem_ids(self) -> list[str]:
        listing = self.dataset_dir / "problems.txt"
        if not listing.is_file():
            raise FileNotFoundError(
                f"{listing} missing: run the gate (preflight clones {UPSTREAM_URL} @ {PINNED_COMMIT})"
            )
        return [ln.strip() for ln in listing.read_text().splitlines() if ln.strip()]

    def _task(self, pid: str) -> Task:
        d = self.dataset_dir
        spec = (d / f"{pid}_prompt.txt").read_text()
        return Task(
            ref=pid,
            prompt=self.compose_prompt(spec),
            category="spec-to-rtl",
            meta={
                "test_sv": str(d / f"{pid}_test.sv"),
                "ref_sv": str(d / f"{pid}_ref.sv"),
            },
        )

    @staticmethod
    def compose_prompt(spec: str) -> str:
        """Upstream spec text verbatim (``prompt.strip()`` as sv-generate does),
        plus the agentic deliverable in place of the chat-only ``[BEGIN]/[DONE]``
        response format. No testbench, reference or example content."""
        return f"{spec.strip()}\n\n{AGENT_INSTRUCTIONS}\n"

    def load(self, slice_spec: dict) -> list[Task]:
        ids = self.problem_ids()
        if (slice_spec or {}).get("slice") == "reading":
            wanted = set(READING_SLICE)
            ids = [p for p in ids if p in wanted]
        refs = (slice_spec or {}).get("task_refs")
        if refs:
            wanted = set(refs)
            ids = [p for p in ids if p in wanted]
        limit = (slice_spec or {}).get("limit")
        if limit is not None:
            ids = ids[: max(0, int(limit))]
        return [self._task(p) for p in ids]

    # ---- oracle -----------------------------------------------------------

    def oracle_files(self, task: Task) -> dict[str, str]:
        ref = Path(task.meta["ref_sv"]).read_text()
        # The golden module is RefModule; as a candidate it must be TopModule.
        return {SAMPLE_FILE: re.sub(r"\bmodule\s+RefModule\b", "module TopModule", ref, count=1)}

    # ---- grading ----------------------------------------------------------

    @staticmethod
    def find_sample(workspace: Path) -> Path | None:
        ws = Path(workspace)
        direct = ws / SAMPLE_FILE
        if direct.is_file():
            return direct
        cands = []
        for p in sorted(ws.rglob("*")):
            rel = p.relative_to(ws)
            if any(part.startswith(".") or part.startswith("_verilogeval") for part in rel.parts):
                continue
            if p.is_file() and p.suffix in (".sv", ".v"):
                try:
                    txt = p.read_text(errors="replace")
                except OSError:
                    continue
                if re.search(r"^\s*module\s+TopModule\b", txt, flags=re.M):
                    cands.append(p)
        # Prefer files named TopModule.*, then the shortest path.
        cands.sort(key=lambda p: (p.stem != "TopModule", len(p.relative_to(ws).parts), str(p)))
        return cands[0] if cands else None

    def grade(self, task: Task, workspace: Path, answer: str) -> Grade:
        try:
            iverilog, vvp, iv_ver = resolve_tools()
        except RuntimeError as exc:
            return Grade(passed=False, error=str(exc))
        ws = Path(workspace)
        gdir = ws / "_verilogeval_grade"
        if gdir.exists():
            shutil.rmtree(gdir)
        gdir.mkdir(parents=True)

        src = self.find_sample(ws)
        if src is not None:
            sample_text = src.read_text(errors="replace")
            source = f"workspace:{src.relative_to(ws)}"
        else:
            # No workspace file defines TopModule: grade what upstream would have
            # extracted from the chat answer, byte for byte, even if it holds no
            # TopModule -- upstream compiles it anyway, so the failure code
            # (S, m, ...) is upstream's own rather than a harness-only "?".
            sample_text = upstream_sample_text(answer)
            source = "answer"

        pid = task.ref
        sample = gdir / f"{pid}_sample01.sv"
        sample.write_text(sample_text)
        test = gdir / f"{pid}_test.sv"
        ref = gdir / f"{pid}_ref.sv"
        shutil.copyfile(task.meta["test_sv"], test)
        shutil.copyfile(task.meta["ref_sv"], ref)
        binp = gdir / f"{pid}_sample01"

        # File names are passed RELATIVE to gdir (cwd), as in upstream's build
        # directory: the classifier substring-matches "error"/"TIMEOUT" on every
        # log line, and iverilog/vvp echo the file paths they were given, so an
        # absolute run path containing e.g. "error" (a --run-id) would turn every
        # task into C. stdout and stderr are merged in order (upstream ``&>``).
        try:
            comp = subprocess.run(
                [iverilog, *IVERILOG_FLAGS, "-o", binp.name, sample.name, test.name, ref.name],
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                timeout=COMPILE_TIMEOUT_S, cwd=gdir,
            )
        except subprocess.TimeoutExpired:
            return Grade(passed=False, error="iverilog compile exceeded grader timeout")
        log = comp.stdout or ""
        sim_rc = None
        if binp.is_file():
            try:
                sim = subprocess.run([vvp, binp.name], stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                     text=True, stdin=subprocess.DEVNULL, timeout=SIM_TIMEOUT_S, cwd=gdir)
                log += sim.stdout or ""
                sim_rc = sim.returncode
            except subprocess.TimeoutExpired as exc:
                out = exc.stdout.decode(errors="replace") if isinstance(exc.stdout, bytes) else (exc.stdout or "")
                log += out + ("" if out.endswith("\n") or not out else "\n") + "TIMEOUT\n"
                sim_rc = 124
        (gdir / f"{pid}_sample01-sv-iv-test.log").write_text(log)

        passfail, nmis = classify_log(log, sample_text)
        ok = passfail == "."
        mism = re.findall(r"^Mismatches: \d+ in \d+ samples$", log, flags=re.M)
        return Grade(
            passed=ok, score=1.0 if ok else 0.0,
            detail={
                "upstream_metrics": upstream_sample_metrics(passfail),
                "sample_source": source,
                "sample_defines_TopModule": bool(re.search(r"^\s*module\s+TopModule\b", sample_text, flags=re.MULTILINE)),
                "iverilog": iv_ver,
                "passfail": passfail,
                "num_mismatch": nmis,
                "mismatch_line": mism[-1] if mism else None,
                "compile_rc": comp.returncode,
                "sim_rc": sim_rc,
                "log_tail": log[-800:] if not ok else "",
            },
        )


def make_adapter(**kw) -> VerilogEvalAdapter:
    return VerilogEvalAdapter(**kw)
