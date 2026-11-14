"""SWE-bench Verified pieces of the full PD-RL method (``tb:swebench-verified``; full_loop.py).

1. GRADER EVIDENCE (jury only; ``evidence.py``). ``grade_detail`` reads the hidden test run of a
   trial: harbor's swebench verifier writes ``verifier/report.json`` (per instance: patch applied,
   resolved, ``tests_status`` FAIL_TO_PASS / PASS_TO_PASS success and failure lists) and
   ``verifier/test-stdout.txt`` (the test runner's output). The detail keeps the failing test
   names and, per failing test, the tail of its traceback / assertion block (django unittest
   ``FAIL:`` / ``ERROR:`` blocks, pytest ``____ name ____`` blocks). ``render_evidence`` turns it
   into the jury's evidence text. It is never shown to the agent (grading runs after the agent
   stops) or to the fixer and the variant synthesizer (findings are scrubbed of it,
   ``evidence.scrub_findings``); its lines also join the transcript leak check
   (``transcript.grade_snippets``), so a jury view that carried hidden-test output halts.

2. FAIL-FIRST VARIANTS (``staging.py``, ``full_method.fail_first``). A SWE-bench variant is the
   SAME instance (same repository snapshot, same hidden tests, same gold patch) with the issue
   text rewritten by the synthesizer: reworded, reordered, or with details (a reproduction
   snippet, a pointer to the code) described in prose or left out. Why this and not a "related
   task": a new SWE-bench task needs a new bug, a fix and tests that fail before and pass after,
   which a model cannot write and validate at $0; drawing other instances of the same repository
   from the pinned pool needs instances that are oracle-checked, licensed and that the incumbent
   fails sometimes, and the screened pool has none left over (every one is a searched task, a
   control or a calibration task). The rewrite keeps the grading exact and honest: the variant
   is graded by the instance's own hidden tests and the fail-first screen keeps only variants the
   incumbent sometimes fails. The gold patch (harbor's oracle agent) is run on each variant dir
   before use ($0, ``oracle_check``): the oracle ignores the issue text, so this checks that the
   copied task builds and grades under ``harbor run -p``, NOT that the rewrite still describes the
   same bug. Faithfulness of the rewrite rests on the synthesizer prompt (``SPEC_HELP``) and is not
   machine-checked; a drifted rewrite shows up as a variant the incumbent always fails (dropped by
   the screen unless keep_always_fail) or is kept and recorded with its text. What it measures is
   narrower than a new task: whether a harness change helps on the same bug reported differently.
   Reports say so (``VARIANT_KIND``). Guards: the rewrite must not name a hidden test (word match,
   6+ chars), must not carry a line of the gold patch, must differ from the original text
   (``variant_distinct``: similarity < 0.9), and its length is bounded; a task dir without hidden
   test names or gold-patch lines to check against refuses every variant (fail closed).

   The source task directory comes from the pinned harbor-datasets commit (sparse git checkout,
   ``swe_task_dir``; ``PDRL_SWE_TASKS_DIR`` points at a local copy instead). A variant is a copy
   of it with ``instruction.md`` replaced, run with ``harbor run -p <dir>``.
"""

from __future__ import annotations

import difflib
import hashlib
import json
import os
import re
import shutil
import subprocess
from pathlib import Path

from pdrl_loop.util import safe

HARBOR_DATASETS_GIT = "https://github.com/laude-institute/harbor-datasets.git"
SWE_TASK_PATH = "datasets/swebench-verified"
VARIANT_KIND = (
    "issue rewrite: the same SWE-bench instance (repository snapshot, hidden tests and gold patch) "
    "with the issue text reworded or partly left out; not a new task; the rewrite's faithfulness "
    "rests on the synthesizer prompt (the gold-patch oracle does not read the issue text)"
)
#: a variant within this similarity of the original issue text is a copy
MAX_SIMILARITY = 0.9
MIN_CHARS = 120
MAX_NAMES = 12
BLOCK_TAIL = 700
_ANSI = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")


# ---- 1. grader evidence ---------------------------------------------------------------------
def _short(name: str) -> str:
    """The key a failing test's output block is found by: django ``test_x (mod.Class)`` ->
    ``test_x``; pytest ``path::Class::test_x[p]`` -> ``test_x[p]``."""
    return name.split(" (", 1)[0].rsplit("::", 1)[-1].strip()


def _blocks(stdout: str) -> dict[str, str]:
    """Failure blocks of the test output by short test name (first one wins)."""
    out: dict[str, str] = {}
    lines = _ANSI.sub("", stdout).splitlines()
    i = 0
    while i < len(lines):
        ln = lines[i]
        m = re.match(r"^(FAIL|ERROR): (\S+)", ln)
        p = re.match(r"^_{3,} (.+?) _{3,}$", ln)
        if m or p:
            if m:
                key = m.group(2)
            else:  # pytest "Class.test_x[param.with.dots]" -> "test_x[param.with.dots]"
                base, brk, param = p.group(1).partition("[")
                key = base.rsplit(".", 1)[-1] + brk + param
            j = i + 1
            while j < len(lines) and not (
                re.match(r"^(={20,}|_{3,} .+ _{3,}$|-{20,} Captured|(FAIL|ERROR): )", lines[j])
                or re.match(r"^=+ .*(short test summary|passed|failed).*=+$", lines[j])
            ):
                j += 1
            body = "\n".join(x for x in lines[i + 1 : j] if x.strip() and not re.match(r"^-{20,}$", x))
            out.setdefault(key.strip(), body[-BLOCK_TAIL:])
            i = j
        else:
            i += 1
    return out


def grade_detail(job_dir: Path) -> dict | None:
    """The hidden test run of one harbor trial (module docstring), or None when the verifier
    wrote no report."""
    reps = sorted(Path(job_dir).rglob("verifier/report.json"))
    if not reps:
        return None
    try:
        rep = json.loads(reps[0].read_text())
    except (OSError, ValueError):
        return {"stage": "verifier report unreadable"}
    inst = next(iter(rep.values()), {}) if isinstance(rep, dict) and rep else {}
    ts = inst.get("tests_status") or {}
    f2p = list((ts.get("FAIL_TO_PASS") or {}).get("failure") or [])
    p2p = list((ts.get("PASS_TO_PASS") or {}).get("failure") or [])
    so = reps[0].parent / "test-stdout.txt"
    stdout = so.read_text(errors="replace") if so.is_file() else ""
    blocks = _blocks(stdout)
    tails = {}
    for n in (f2p + p2p)[:MAX_NAMES]:
        b = blocks.get(_short(n))
        if b:
            tails[n] = b
    det = {
        "patch_applied": inst.get("patch_successfully_applied"),
        "resolved": inst.get("resolved"),
        "failing_hidden_test_ids": f2p[:MAX_NAMES],
        "n_failing_hidden_tests": len(f2p),
        "broken_existing_test_ids": p2p[:MAX_NAMES],
        "n_broken_existing_tests": len(p2p),
        "n_passing_hidden_tests": len((ts.get("FAIL_TO_PASS") or {}).get("success") or []),
        "traceback_tails": tails,
    }
    if not tails and stdout and not inst.get("resolved"):
        det["log_tail"] = _ANSI.sub("", stdout)[-1500:]
    return det


def render_evidence(detail) -> str | None:
    """The jury's evidence text for one SWE-bench grade detail."""
    if not isinstance(detail, dict) or not detail:
        return None
    if "failing_hidden_test_ids" not in detail:
        return "\n".join(f"{k}: {v}" for k, v in detail.items()) or None
    out = []
    if detail.get("patch_applied") is False:
        out.append("the agent's change could not be applied to the repository (no test ran)")
    out.append(
        f"resolved: {bool(detail.get('resolved'))}; hidden tests that should pass after the fix: "
        f"{detail.get('n_passing_hidden_tests', 0)} passed, {detail.get('n_failing_hidden_tests', 0)} failed; "
        f"existing tests broken by the change: {detail.get('n_broken_existing_tests', 0)}"
    )
    for label, key in (("failing hidden tests", "failing_hidden_test_ids"),
                       ("existing tests now failing", "broken_existing_test_ids")):
        if detail.get(key):
            out.append(f"{label}:")
            out += [f"- {n}" for n in detail[key]]
    for n, tail in (detail.get("traceback_tails") or {}).items():
        out.append(f"output of {n} (tail):")
        out.append(tail)
    if detail.get("log_tail"):
        out.append("test log (tail):")
        out.append(detail["log_tail"])
    return "\n".join(out)


# ---- 2. variants ----------------------------------------------------------------------------
def swe_task_dir(instance: str, commit: str, cache: Path) -> Path:
    """The harbor task dir of one instance at the pinned harbor-datasets commit: a local copy
    (``PDRL_SWE_TASKS_DIR/<instance>``) or a sparse checkout under ``cache``."""
    local = os.environ.get("PDRL_SWE_TASKS_DIR")
    if local:
        d = Path(local) / instance
        if not (d / "instruction.md").is_file():
            raise FileNotFoundError(f"{d}/instruction.md (PDRL_SWE_TASKS_DIR)")
        return d
    repo = Path(cache) / f"harbor-datasets-{commit[:12]}"
    sub = f"{SWE_TASK_PATH}/{instance}"

    def git(*args):
        subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True,
                       text=True, timeout=600, stdin=subprocess.DEVNULL)  # fmt: skip

    if not (repo / ".git").is_dir():
        repo.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run(["git", "clone", "--filter=blob:none", "--no-checkout", "--sparse",
                        HARBOR_DATASETS_GIT, str(repo)], check=True, capture_output=True,
                       text=True, timeout=900, stdin=subprocess.DEVNULL)  # fmt: skip
        git("sparse-checkout", "set", "--no-cone", sub)
    else:
        git("sparse-checkout", "add", sub)
    git("checkout", "--detach", commit)
    d = repo / sub
    if not (d / "instruction.md").is_file():
        raise FileNotFoundError(f"{sub}/instruction.md at {commit[:12]}")
    return d


def _hidden_test_names(task_dir: Path) -> list[str]:
    names = set()
    for p in list(Path(task_dir).rglob("*.json")):
        if "solution" in p.parts:
            continue
        try:
            d = json.loads(p.read_text())
        except (OSError, ValueError):
            continue
        for k in ("FAIL_TO_PASS", "PASS_TO_PASS"):
            v = d.get(k) if isinstance(d, dict) else None
            if isinstance(v, str):
                try:
                    v = json.loads(v)
                except ValueError:
                    v = [v]
            for n in v or []:
                names.add(str(n))
    return sorted(names)


def _gold_lines(task_dir: Path) -> list[str]:
    """Added lines of the gold patch (solution/), at least 24 chars once stripped."""
    out = []
    for p in sorted(Path(task_dir, "solution").rglob("*")) if (Path(task_dir) / "solution").is_dir() else []:
        if not p.is_file():
            continue
        for ln in p.read_text(errors="replace").splitlines():
            if ln.startswith("+") and not ln.startswith("+++"):
                t = ln[1:].strip()
                if len(t) >= 24:
                    out.append(t)
    return out


def family(instance: str, task_dir: Path, repo: str) -> dict:
    """What the synthesizer gets: the issue text the agent sees anyway, the repository, and the
    rules. Never the hidden tests or the gold patch."""
    return {
        "benchmark": "SWE-bench Verified",
        "repository": repo,
        "instance": instance,
        "variant_kind": VARIANT_KIND,
        "issue_text": (Path(task_dir) / "instruction.md").read_text(errors="replace"),
    }


SPEC_HELP = """Each variant is {"title": "<short label>", "instruction": "<the full issue text>"}.
The instruction is the SAME bug report as the issue_text above, filed by a different user: reword
it, reorder it, describe a code snippet in prose or leave a detail out (a pointer to the code, the
reproduction script, the suggested fix), so the agent must work out more on its own. It must
still describe the same observable bug, so that the instance's own hidden tests remain a fair
check. Do not add hints about the fix, do not name or describe test functions, do not invent new
requirements, and do not copy the original text."""


def materialize(src: str, task_dir: Path, spec: dict, root: Path, vid: str, *, commit: str) -> dict:
    """A synthesizer's spec -> a variant task dir (``{"ok": False, "why"}`` when refused)."""
    text = spec.get("instruction") if isinstance(spec, dict) else None
    if not isinstance(text, str) or len(text.strip()) < MIN_CHARS:
        return {"ok": False, "why": f"no instruction text of at least {MIN_CHARS} chars"}
    orig = (Path(task_dir) / "instruction.md").read_text(errors="replace")
    if len(text) > 2 * len(orig) + 2000:
        return {"ok": False, "why": "instruction text far longer than the original"}
    low = text.lower()
    hidden = _hidden_test_names(task_dir)
    if not hidden:
        return {"ok": False, "why": "no hidden test names found in the task dir to check the text against"}
    gold = _gold_lines(task_dir)
    if not gold:  # fail closed: a guard with nothing to check against is no guard
        return {"ok": False, "why": "no gold-patch lines found in the task dir to check the text against"}
    for n in hidden:
        short = _short(n).split("[", 1)[0]
        if len(short) >= 6 and re.search(rf"(?<![\w]){re.escape(short.lower())}(?![\w])", low):
            return {"ok": False, "why": "names a hidden test"}
    for g in gold:
        if g in text and g not in orig:
            return {"ok": False, "why": "carries a line of the gold patch"}
    ref = f"{src}~{vid}"
    dest = Path(root) / "swe_variants" / safe(ref)
    if dest.exists():
        shutil.rmtree(dest)
    shutil.copytree(task_dir, dest, ignore=shutil.ignore_patterns(".git"))
    (dest / "instruction.md").write_text(text.rstrip() + "\n")
    return {
        "ok": True,
        "ref": ref,
        "vid": vid,
        "src": src,
        "dir": str(dest),
        "title": str(spec.get("title") or "")[:120],
        "kind": VARIANT_KIND,
        "harbor_datasets_commit": commit,
        "n_hidden_test_names_checked": len(hidden),
        "n_gold_lines_checked": len(gold),
        "instruction_sha256": hashlib.sha256(text.encode()).hexdigest(),
    }


def similarity(a: str, b: str) -> float:
    norm = lambda x: " ".join(x.split()).lower()  # noqa: E731
    return difflib.SequenceMatcher(None, norm(a), norm(b), autojunk=False).ratio()


def distinct(src_dir: Path, var_dir: Path) -> dict:
    a = (Path(src_dir) / "instruction.md").read_text(errors="replace")
    b = (Path(var_dir) / "instruction.md").read_text(errors="replace")
    r = round(similarity(a, b), 3)
    return {"distinct": r < MAX_SIMILARITY, "similarity": r,
            "why": None if r < MAX_SIMILARITY else f"issue text similarity {r} >= {MAX_SIMILARITY}"}
