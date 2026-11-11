"""CVDP datapoints: fetch at the pinned revision (scratch only) and normalise.

Two sources, both read from ``EXT_BENCH_ROOT/src`` (never the repo):

* ``dataset`` -- the HF ``nvidia/cvdp-benchmark-dataset`` non-agentic,
  no-commercial code-generation JSONL at the pinned HF revision. The public
  release ships **no reference solutions** (``output.context`` values are empty),
  so these tasks have no oracle.
* ``example`` -- the upstream repo's ``example_dataset/*_no_commercial_with_solutions``
  files at the pinned commit: the only public gold, used for the $0 oracle.

Download of the HF file was approved by the founder in chat on 2026-10-13.
"""
from __future__ import annotations

import hashlib
import json
import re
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path

from pdrl_bench.ext_common.env import assert_outside_repo, src_root

HF_DATASET = "nvidia/cvdp-benchmark-dataset"
#: HF dataset revision pinned for the 2026-10-13 first reading.
HF_REVISION = "5b807d945f6a99aa645f7e43a64a2115e281b4bf"
NONAGENTIC_NC_FILE = "cvdp_v1.1.0_nonagentic_code_generation_no_commercial.jsonl"
#: sha256 of the pinned files (fail closed on drift).
PINNED_SHA256 = {
    NONAGENTIC_NC_FILE: "cbcd81295561ebb16e4d857e096f4d9908d042c33aff3b58abf236e868411857",
    "LICENSE": "cedcd612607018ad841d87d7f1c877630778a50c71692610fe76acdc22700719",
    "NOTICE": "3d8753e57eab52910ccb61a1ee09113c43e9382ccd98d5860b5621aff8d932dd",
}
EXAMPLE_FILES = (
    "example_dataset/cvdp_v1.1.0_example_nonagentic_code_generation_no_commercial_with_solutions.jsonl",
    "example_dataset/cvdp_v1.1.0_example_agentic_code_generation_no_commercial_with_solutions.jsonl",
)
#: Families the dataset NOTICE lists as "License not specified" -- never loaded.
EXCLUDED_FAMILIES = ("cvdp_copilot_vga_controller", "cvdp_copilot_32_bit_Brent_Kung_PP_adder")


def dataset_dir() -> Path:
    return assert_outside_repo(src_root() / "cvdp_dataset")


def repo_dir() -> Path:
    return src_root() / "cvdp"


def _sha256(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def ensure_dataset_file(name: str) -> Path:
    """Fetch ``name`` at the pinned HF revision into scratch (if absent), verify sha256.

    A download is hashed BEFORE it lands at ``dest``: a drifted payload is never cached,
    so the next call fetches again instead of re-reading the bad file. Files without a
    pinned hash rely on the commit-pinned ``HF_REVISION`` URL (immutable)."""
    dest = dataset_dir() / name
    want = PINNED_SHA256.get(name)
    if not dest.is_file():
        dest.parent.mkdir(parents=True, exist_ok=True)
        url = f"https://huggingface.co/datasets/{HF_DATASET}/resolve/{HF_REVISION}/{name}"
        with urllib.request.urlopen(url, timeout=120) as resp:  # noqa: S310 - pinned HF URL
            raw = resp.read()
        if want and hashlib.sha256(raw).hexdigest() != want:
            raise RuntimeError(f"download of {name} sha256 drifted from the pinned value; not cached, refusing")
        tmp = dest.with_suffix(dest.suffix + ".tmp")
        tmp.write_bytes(raw)
        tmp.replace(dest)
        return dest
    if want and _sha256(dest) != want:
        raise RuntimeError(f"{dest} sha256 drifted from the pinned value; refusing")
    return dest


def family(task_id: str) -> str:
    return re.sub(r"_\d+$", "", task_id)


@dataclass
class Datapoint:
    id: str
    category: str  # cidNNN
    difficulty: str
    kind: str  # nonagentic | agentic
    prompt: str
    context: dict[str, str]  # input files shown to the agent
    outputs: list[str]  # files the harness reads from the candidate
    harness: dict[str, str]  # test infra -- NEVER shown to the agent
    gold: dict[str, str] | None = None  # reference outputs (example source only)
    system_message: str | None = None
    meta: dict = field(default_factory=dict)


def _new_file_from_hunk(diff: str) -> str | None:
    """Reconstruct a file from a create-only hunk (``@@ -0,0 +1,N @@``)."""
    lines = diff.splitlines()
    if not lines or not re.match(r"@@ -0,0 \+1(,\d+)? @@", lines[0]):
        return None
    body = [ln[1:] for ln in lines[1:] if ln.startswith("+")]
    return "\n".join(body) + "\n"


def _normalise(row: dict, source: str) -> Datapoint:
    cat, diff = (row.get("categories") or [None, None])[:2]
    if "input" in row:  # non-agentic schema
        outs = list((row.get("output") or {}).get("context", {}).keys())
        gold_vals = (row.get("output") or {}).get("context", {})
        gold = {k: v for k, v in gold_vals.items() if v} or None
        harness = (row.get("harness") or {}).get("files", {})
        return Datapoint(row["id"], cat, diff, "nonagentic", row["input"]["prompt"],
                         dict(row["input"].get("context") or {}), outs, harness,
                         gold if gold and len(gold) == len(outs) else None,
                         meta={"source": source})
    # agentic schema: prompt + context + patch (hunks) + harness
    patch = row.get("patch") or {}
    gold: dict[str, str] | None = {}
    for f, d in patch.items():
        txt = _new_file_from_hunk(d or "")
        if txt is None:
            gold = None
            break
        gold[f] = txt
    return Datapoint(row["id"], cat, diff, "agentic", row["prompt"], dict(row.get("context") or {}),
                     list(patch.keys()), dict(row.get("harness") or {}), gold or None,
                     system_message=row.get("system_message"), meta={"source": source})


def load_datapoints(source: str = "dataset") -> list[Datapoint]:
    if source == "dataset":
        paths = [ensure_dataset_file(NONAGENTIC_NC_FILE)]
    elif source == "example":
        paths = [repo_dir() / f for f in EXAMPLE_FILES]
    else:
        raise ValueError(f"unknown cvdp source {source!r} (dataset|example)")
    out: list[Datapoint] = []
    for p in paths:
        with open(p, encoding="utf-8") as fh:
            for line in fh:
                if line.strip():
                    dp = _normalise(json.loads(line), source)
                    if family(dp.id) not in EXCLUDED_FAMILIES:
                        out.append(dp)
    return out
