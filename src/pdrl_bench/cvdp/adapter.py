"""CVDP (NVIDIA Comprehensive Verilog Design Problems) adapter for the ext-bench leg.

Agent under test: ARtl. Tasks: the non-agentic, no-commercial code-generation
split (spec->RTL ``cid003`` and RTL completion ``cid002`` by default), graded by
each datapoint's own cocotb harness run natively (see ``harness.py``).

What the agent sees: the upstream system text for the category, the datapoint's
own prompt **verbatim**, and the datapoint's input-context files seeded into the
workspace. It never sees the harness (``src/*`` tests, ``.env``, compose file)
or any reference solution.
"""
from __future__ import annotations

import re
from pathlib import Path

from pdrl_bench.contracts import Task
from pdrl_bench.cvdp import data as cvdp_data
from pdrl_bench.cvdp.harness import _compose, native_support, run_harness
from pdrl_bench.cvdp.metrics import task_metrics
from pdrl_bench.ext_common.adapter import (
    ExtBenchmarkAdapter,
    Grade,
    LicenseBlocked,
    OracleUnavailable,
    classify_license,
)

#: The 6-task first-reading slice (2026-10-13): non-agentic, no-commercial,
#: natively runnable, single-file spec->RTL / completion, NVIDIA-original families,
#: each with a passing same-family proxy gold in the $0 oracle. See README.md.
READING_SLICE = (
    "cvdp_copilot_fsm_seq_detector_0001",  # cid003 easy
    "cvdp_copilot_gcd_0001",  # cid003 easy
    "cvdp_copilot_apb_gpio_0001",  # cid003 medium
    "cvdp_copilot_sync_serial_communication_0001",  # cid003 medium
    "cvdp_copilot_binary_to_BCD_0001",  # cid002 easy
    "cvdp_copilot_fan_controller_0001",  # cid002 medium
)
DEFAULT_CATEGORIES = ("cid002", "cid003")
#: Separator in proxy-oracle task refs: ``<task id>@proxy:<donor id>``.
PROXY_SEP = "@proxy:"

# Upstream src/model_helpers.py (Apache-2.0): the folder-structure preamble and the
# per-category guidance sentence, reproduced verbatim so the task framing matches.
_FOLDERS = """Consider that you have a folder structure like the following:

    - rtl/*   : Contains files which are RTL code.
    - verif/* : Contains files which are used to verify the correctness of the RTL code.
    - docs/*  : Contains files used to document the project, like Block Guides, RTL Plans and Verification Plans.

When generating files, return the file name in the correct place at the folder structure.
"""
_GUIDANCE = {
    "cid002": "You are solving an 'RTL Code Completion' problem. To solve this problem correctly, you should only respond with the RTL code generated according to the requirements.",
    "cid003": "You are solving a 'Specification to RTL Translation' problem. To solve this problem correctly, you should only respond with the RTL code translated from the specification.",
    "cid004": "You are solving an 'RTL Code Modification' problem. To solve this problem correctly, you should only respond with the modified RTL code according to the requirements.",
    "cid016": "You are solving an 'RTL Debugging and Bug Fixing' problem. To solve this problem correctly, you should only respond with the RTL code that is debugged and fixed to address the bug.",
}


class CvdpAdapter(ExtBenchmarkAdapter):
    name = "cvdp"
    agent_type = "ARtl"
    upstream_url = "https://github.com/NVlabs/cvdp_benchmark"
    pinned_commit = "8e894cf74414ab1eaea1e2b4e80a02f123df07b6"
    #: Smoke (and2) cost $0.37; CVDP specs are multi-page RTL tasks with sim loops.
    est_task_usd = 3.0

    def __init__(self) -> None:
        self._cache: dict[str, list[cvdp_data.Datapoint]] = {}

    # ---- $0 lifecycle -------------------------------------------------------

    def preflight(self) -> None:
        super().preflight()  # clones the harness repo at the pin; Apache-2.0 check
        lic = cvdp_data.ensure_dataset_file("LICENSE").read_text(errors="replace")
        cvdp_data.ensure_dataset_file("NOTICE")
        data_id = classify_license(lic)  # CC BY 4.0 (non-code) + Apache-2.0 (code)
        if "Creative Commons Attribution 4.0" not in lic:
            raise LicenseBlocked("dataset LICENSE no longer states CC BY 4.0 for non-code")
        self.license_id = f"code {self.license_id}; dataset {data_id} + CC-BY-4.0 (NOTICE)"

    def _points(self, source: str) -> list[cvdp_data.Datapoint]:
        if source not in self._cache:
            self._cache[source] = cvdp_data.load_datapoints(source)
        return self._cache[source]

    def load(self, slice_spec: dict) -> list[Task]:
        """Slice keys: ``set`` = ``reading`` (default, the 6 ids) | ``all`` (every
        eligible task) | ``example`` (upstream gold examples, for the oracle) |
        ``proxy`` (same-family donor RTL as a $0 proxy oracle, see ``_proxy_tasks``);
        ``categories`` (default cid002+cid003, ``all`` set only); ``task_refs``; ``limit``."""
        which = slice_spec.get("set") or "reading"
        if which == "proxy":
            return self._proxy_tasks(slice_spec)
        source = "example" if which == "example" else "dataset"
        points = self._points(source)
        if which == "reading":
            by_id = {p.id: p for p in points}
            missing = [i for i in READING_SLICE if i not in by_id]
            if missing:
                raise KeyError(f"reading-slice ids missing from the pinned dataset: {missing}")
            points = [by_id[i] for i in READING_SLICE]
        elif which == "all":
            points = self._eligible(slice_spec)
        refs = slice_spec.get("task_refs")
        if refs:
            want = set(refs)
            points = [p for p in points if p.id in want]
        if slice_spec.get("limit"):
            points = points[: int(slice_spec["limit"])]
        return [self._task(p) for p in points]

    def _eligible(self, slice_spec: dict) -> list[cvdp_data.Datapoint]:
        cats = set(slice_spec.get("categories") or DEFAULT_CATEGORIES)
        return [p for p in self._points("dataset") if p.category in cats and len(p.outputs) == 1
                and native_support(p.harness)[0]]

    def _proxy_tasks(self, slice_spec: dict) -> list[Task]:
        """$0 proxy-oracle tasks: the public dataset has no gold, but a later datapoint of the
        SAME family often ships the earlier design as its INPUT context (e.g. a modification
        or bug-fix task built on it). Each (task, donor) pair is one oracle task; a pass is
        strong evidence the native harness is sound. A fail is NOT conclusive (the donor may be
        deliberately buggy for a cid016 task, or already modified)."""
        points = self._points("dataset")
        targets = self._eligible(slice_spec)
        refs = slice_spec.get("task_refs")
        if refs:
            want = {r.split(PROXY_SEP)[0] for r in refs}
            targets = [p for p in targets if p.id in want]
        out: list[Task] = []
        for p in targets:
            rel = p.outputs[0]
            for d in points:
                if d.id != p.id and cvdp_data.family(d.id) == cvdp_data.family(p.id) and rel in d.context:
                    t = self._task(p)
                    t.ref = f"{p.id}{PROXY_SEP}{d.id}"
                    t.meta["proxy_donor"] = d.id
                    out.append(t)
        if slice_spec.get("limit"):
            out = out[: int(slice_spec["limit"])]
        return out

    def _task(self, p: cvdp_data.Datapoint) -> Task:
        return Task(ref=p.id, prompt=self._prompt(p), category=p.category,
                    meta={"difficulty": p.difficulty, "kind": p.kind, "outputs": list(p.outputs),
                          "source": p.meta.get("source")})

    def _prompt(self, p: cvdp_data.Datapoint) -> str:
        outs = ", ".join(f"`{o}`" for o in p.outputs)
        parts = []
        if p.kind == "nonagentic":
            parts.append(_FOLDERS)
            if p.category in _GUIDANCE:
                parts.append(_GUIDANCE[p.category])
        if p.context:
            files = "\n".join(f"- `{f}`" for f in p.context)
            parts.append("The following files are provided in the project workspace "
                         f"(read them before you start):\n{files}")
        parts.append("Provide me one answer for this request:\n\n" + p.prompt)
        parts.append(
            f"Deliverable: write the complete file content (not a diff) to {outs} in the project "
            "workspace root (create the folders if needed). That file is what will be graded."
        )
        return "\n\n".join(parts)

    def _point(self, task: Task) -> cvdp_data.Datapoint:
        src = task.meta.get("source") or "dataset"
        ref = task.ref.split(PROXY_SEP)[0]
        for p in self._points(src):
            if p.id == ref:
                return p
        raise KeyError(task.ref)

    def starter_files(self, task: Task) -> dict[str, str]:
        """Only the datapoint's INPUT context (spec docs, partial RTL); never harness/gold."""
        return dict(self._point(task).context)

    def grader_files(self, task: Task) -> dict[str, str]:
        """The datapoint's harness (test infra, never shown to the agent)."""
        return dict(self._point(task).harness)

    def oracle_files(self, task: Task) -> dict[str, str]:
        p = self._point(task)
        donor_id = task.meta.get("proxy_donor")
        if donor_id:
            donor = next(d for d in self._points("dataset") if d.id == donor_id)
            return {p.outputs[0]: donor.context[p.outputs[0]]}
        if not p.gold:
            raise OracleUnavailable(
                f"{task.ref}: the public CVDP dataset ships no reference solution "
                "(only the upstream example_dataset has gold; use --slice-json '{\"set\":\"example\"}')")
        return dict(p.gold)

    # ---- grading -------------------------------------------------------------

    @staticmethod
    def _find(workspace: Path, rel: str) -> Path | None:
        direct = workspace / rel
        if direct.is_file():
            return direct
        hits = [h for h in workspace.rglob(Path(rel).name)
                if h.is_file() and not any(part.startswith("_cvdp") for part in h.parts)]
        if not hits:
            return None
        tail = [h for h in hits if h.as_posix().endswith("/" + rel)]
        return sorted(tail or hits, key=lambda h: (len(h.parts), h.as_posix()))[0]

    #: Upstream ``ModelHelpers.parse_model_response`` single-file pattern (model_helpers.py).
    _UPSTREAM_BLOCK = re.compile(r"```(?:(\w+)\n)?(.*?)```", re.S)

    @classmethod
    def _from_answer(cls, answer: str) -> str | None:
        """Upstream single-file, no-schema semantics: the FIRST fenced code block of the
        response, else the whole stripped response text, is the file. ``None`` only for
        an empty answer (reported as a missing output)."""
        m = cls._UPSTREAM_BLOCK.search(answer or "")
        if m:
            return m.group(2)
        text = (answer or "").strip()
        return text or None

    def grade(self, task: Task, workspace: Path, answer: str) -> Grade:
        p = self._point(task)
        workspace = Path(workspace)
        candidate: dict[str, str | bytes] = {}
        sources: dict[str, str] = {}
        for rel in p.outputs:
            hit = self._find(workspace, rel)
            if hit is not None:
                candidate[rel] = hit.read_bytes()
                sources[rel] = str(hit.relative_to(workspace))
        if not candidate and len(p.outputs) == 1:
            # Upstream non-agentic semantics: the model's text response IS the file
            # (first fenced block, else the raw text -- model_helpers.parse_model_response).
            code = self._from_answer(answer)
            if code is not None:
                candidate[p.outputs[0]] = code
                has_block = self._UPSTREAM_BLOCK.search(answer or "") is not None
                sources[p.outputs[0]] = "<answer code block>" if has_block else "<answer text>"
        if len(candidate) != len(p.outputs):
            return Grade(passed=False, score=0.0,
                         detail={"missing_outputs": [o for o in p.outputs if o not in candidate],
                                 "found": sources,
                                 "upstream": self._upstream(task, p, None)})
        issue = workspace.parent / f"_cvdp_grade_{workspace.name}"
        res = run_harness(issue, context=p.context, candidate=candidate, harness=p.harness)
        detail = {"found": sources, **res.detail(), "issue_dir": str(issue),
                  "upstream": self._upstream(task, p, [s.returncode for s in res.services])}
        return Grade(passed=res.passed, score=1.0 if res.passed else 0.0, detail=detail, error=res.error)

    @staticmethod
    def _upstream(task: Task, p: cvdp_data.Datapoint, rcs: list[int] | None) -> dict:
        """Upstream-named metrics for the readout (``metrics.py``): problem pass, harness
        tests passed/total, category and difficulty. Same verdict as ``Grade.passed``."""
        try:
            n_services = len(_compose(p.harness)["services"])
        except ValueError:
            n_services = 0
        return task_metrics(task_ref=task.ref.split(PROXY_SEP)[0], category=p.category,
                            difficulty=p.difficulty, service_rcs=rcs, n_services=n_services)
