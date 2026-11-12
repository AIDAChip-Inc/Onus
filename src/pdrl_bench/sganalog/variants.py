"""PD-RL full method on SGAnalog: control features and synthesized TRANSCRIPTION variants.

* ``control_features``: category (transcription | sizing, the benchmark's two analysis types),
  circuit family (``FAMILY_RULES`` on the design repo and schematic path; sizing: upstream's
  ``klass``) and size (devices), for choosing negative controls near a change.
* ``variant_family``: the abstract family descriptor the variant synthesizer gets (family,
  tier, device count, coarse device-type histogram, PDK models), never the source answer.
* ``materialize_variant``: a synthesizer's netlist becomes a task: the netlist is the reference
  answer, the schematic image is drawn from it (``render.py`` in the grader venv), the prompt
  is upstream's transcription prompt unchanged. The caller then grades the reference with the
  benchmark's own grader ($0 oracle) and drops it on failure.
* ``variant_distinct``: a variant isomorphic to, or within structural F1 0.9 of, the source
  task's ground truth is a copy and is dropped.

Sizing variants are not supported (a new spec would need a new human design to score
against); a sizing finding is staged with "no fixture".
"""

from __future__ import annotations

import re
from pathlib import Path

from pdrl_bench.contracts import Task
from pdrl_bench.ext_common.env import assert_outside_repo

#: Circuit family of a transcription task, from its design repo and schematic path (first match).
FAMILY_RULES = (
    ("amplifier", r"opamp|op_amp|\bota|ota\d|diff_amp|amplif"),
    ("comparator", r"comparator"),
    ("charge_pump", r"charge-pump|charge_pump|dickson|/cp/"),
    ("oscillator", r"osc|vco"),
    ("bias_reference", r"bias|bandgap|ldo|reference"),
    ("mixer", r"mixer"),
    ("dac", r"dac"),
    ("switch", r"switch|tgate|/tg\.sch"),
    ("timing", r"pfd|delay|phase|tdc"),
    ("pad", r"pad_model"),
    ("rectifier", r"rectif"),
    ("logic", r"inv|/or\.sch|level_shift|lv2hv|driver"),
)
_MODEL = re.compile(r"\b(sky130_fd_pr__[a-z0-9_]+)", re.I)
VARIANT_MAX_CHARS = 20000
#: a variant at or above this structural F1 against the source ground truth is a near copy
NEAR_COPY_F1 = 0.9


def family_of(up: dict) -> str | None:
    text = f"{up.get('repo_slug', '')} /{up.get('sch_path', '')}".lower()
    for fam, rx in FAMILY_RULES:
        if re.search(rx, text):
            return fam
    return None


def device_types(netlist: str) -> dict:
    """Coarse device histogram of a netlist (nfet / pfet / res / cap / other)."""
    out: dict[str, int] = {}
    for ln in netlist.splitlines():
        s = ln.strip()
        if not s or s[0] not in "XMRCxmrc":
            continue
        low = s.lower()
        if "pfet" in low:
            k = "pfet"
        elif "nfet" in low:
            k = "nfet"
        elif s[0] in "Cc" or "cap" in low:
            k = "cap"
        elif s[0] in "Rr" or "res" in low:
            k = "res"
        else:
            k = "other"
        out[k] = out.get(k, 0) + 1
    return out


def variant_band(n: int) -> tuple[int, int]:
    return max(2, n - 3), n + 4


class VariantMixin:
    """Mixed into SGAnalogAdapter (needs ``upstream``, ``_grader`` and
    ``transcription_prompt``)."""

    def control_features(self, task: Task) -> dict:
        m = task.meta
        if m.get("kind") == "transcription":
            up = m.get("upstream") or {}
            return {"category": "transcription", "family": m.get("family") or family_of(up),
                    "size": up.get("n_gt_devices")}
        return {"category": "sizing", "family": m.get("klass"), "size": m.get("n_devices")}

    def variant_family(self, task: Task) -> dict | None:
        if task.meta.get("kind") != "transcription" or task.meta.get("synthetic"):
            return None
        up = task.meta["upstream"]
        gt = (self.upstream / up["gt_netlist"]).read_text(errors="ignore")
        return {
            "benchmark": "SGAnalog transcription: a schematic image of an analog circuit -> its flat "
            "SPICE netlist, graded by exact labelled device-net graph isomorphism (sky130)",
            "family": family_of(up),
            "tier": up.get("tier"),
            "n_devices": up.get("n_gt_devices"),
            "device_types": device_types(gt),
            "pdk_models": sorted({m.lower() for m in _MODEL.findall(gt)}),
        }

    def variant_spec_help(self, task: Task) -> str:
        fam = self.variant_family(task) or {}
        lo, hi = variant_band(int(fam.get("n_devices") or 6))
        models = ", ".join(fam.get("pdk_models") or ["sky130_fd_pr__nfet_01v8", "sky130_fd_pr__pfet_01v8"])
        return (
            '{"title": "<one line: what the circuit is>", "netlist": "<flat SPICE netlist>"}. The netlist '
            "is the reference answer and the schematic the agent sees is drawn from it:\n"
            f"- {lo} to {hi} devices, one per line, no .subckt, no .include, no comments, ending with .end;\n"
            "- MOSFETs as X<name> <drain> <gate> <source> <body> <model> L=<um> W=<um> nf=<int>, models "
            f"only from: {models};\n"
            "- resistors / capacitors as R<name> <a> <b> <value> and C<name> <a> <b> <value> (or a PDK "
            "model from that list);\n"
            "- upper-case net names; supplies VDD and VSS; every device connected; a real, working circuit "
            "of the family with its own topology or sizes (not a published design)."
        )

    def variant_task(self, rec: dict) -> Task:
        return Task(ref=rec["ref"], category="transcription", prompt=self.transcription_prompt(),
                    meta=dict(rec["meta"]))

    def materialize_variant(self, task: Task, spec: dict, out_dir: Path, vid: str) -> dict:
        net = spec.get("netlist")
        if not isinstance(net, str) or not net.strip() or len(net) > VARIANT_MAX_CHARS:
            return {"ok": False, "why": "netlist missing, empty or too long"}
        fam = self.variant_family(task) or {}
        lo, hi = variant_band(int(fam.get("n_devices") or 6))
        d = assert_outside_repo(Path(out_dir) / vid)
        d.mkdir(parents=True, exist_ok=True)
        npath, png = d / "reference.spice", d / "schematic.png"
        npath.write_text(net.strip() + "\n")
        res = self._grader("render", {"netlist_path": str(npath), "out_png": str(png)})
        if not res.get("ok"):
            return {"ok": False, "why": f"render: {res.get('why')}", "render": res}
        n = int(res.get("n_devices") or 0)
        if not lo <= n <= hi:
            return {"ok": False, "why": f"{n} devices outside the family band {lo}-{hi}", "render": res}
        ref = f"syn_{vid}"
        up = {**task.meta["upstream"], "task_id": ref, "gt_netlist": str(npath), "image": str(png),
              "n_gt_devices": n, "repo_slug": "synthetic", "sch_path": "synthetic", "era": "synthetic"}
        meta = {"kind": "transcription", "upstream": up, "image": str(png), "tier": up.get("tier"),
                "era": "synthetic", "blinded": False, "synthetic": True, "source_task": task.ref,
                "family": fam.get("family")}
        rec = {"ref": ref, "vid": vid, "source_task": task.ref, "title": str(spec.get("title") or "")[:200],
               "netlist_path": str(npath), "image_path": str(png), "n_devices": n, "render": res, "meta": meta}
        return {"ok": True, "task": self.variant_task(rec), "record": rec}

    def variant_distinct(self, task: Task, variant: Task) -> dict:
        text = Path(variant.meta["upstream"]["gt_netlist"]).read_text(errors="ignore")
        res = self._grader("transcription", {"gt_path": task.meta["upstream"]["gt_netlist"], "text": text})
        s = float(res.get("structural") or 0.0)
        ok = not res.get("isomorphic") and s < NEAR_COPY_F1
        return {"distinct": ok, "isomorphic_to_source": bool(res.get("isomorphic")), "structural_vs_source": s,
                "why": None if ok else f"isomorphic={res.get('isomorphic')} structural={s:.2f} vs the source task"}
