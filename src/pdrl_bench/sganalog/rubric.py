"""SGAnalog upstream rubric: per-task metric rows under upstream names, and the
upstream aggregate table computed from them.

Pure stdlib, no upstream import, so the backend venv (adapter), the grader venv
(``_grader.py`` imports it as ``rubric``) and the tests can all use it.

Field names are upstream's own CSV columns:

* transcription rows follow ``data/vlm_eval_<model>.csv`` (``isomorphic``,
  ``structural``, ``param_acc``, ``device_f1``, ``net_sig_f1``, ...), aggregated
  as upstream ``vlm_eval.cmd_score`` + README/paper Table 1 (exact iso %,
  struct F1, W/L, by tier, by era, post/pre cutoff, Wilson 95%);
* sizing rows follow ``data/sizing_eval_<model>.csv`` (``sized``, ``model_ok``,
  ``swing_ratio``, ``gain_delta_db``, ``score``, ...), aggregated as upstream
  ``sizing_eval.cmd_score`` + README Task 2 table (score /100, no answer, sized
  decks converge, median swing ratio) + the README decomposition
  (metric-bearing vs survival-only, copies-zeroed via the regurgitation
  diagnostic of ``scripts/sizing_regurgitation.py``).

Nothing here decides a pass bit; the adapter's sizing ``passed`` (score >= 0.9)
is an adapter convention and is reported separately, never as an upstream metric.
"""
from __future__ import annotations

import csv
import json
import math
import re
from pathlib import Path

#: Upstream ``sizing_eval.cmd_score``: below 10 mV of reference swing a ratio is
#: noise, the task is recorded ``ref_static`` and contributes no ratio.
REF_STATIC_SWING_V = 0.010

TRANSCRIPTION_FIELDS = ("parse_ok", "n_dev_gt", "n_dev_cand", "device_f1", "net_sig_f1",
                        "isomorphic", "iso_timeout", "param_acc", "structural")
SIZING_FIELDS = ("sized", "n_devices", "ref_ok", "model_ok", "out_vector", "swing_ratio",
                 "gain_delta_db", "score")


# --------------------------------------------------------------------------- #
# per-task helpers (faithful copies of upstream logic)
# --------------------------------------------------------------------------- #

def device_sizes(deck_text: str) -> dict[str, tuple]:
    """Line-for-line copy of upstream ``sizing_regurgitation.device_sizes``
    (reads physical lines, lower-cased string values, like upstream)."""
    out = {}
    for line in deck_text.splitlines():
        m = re.match(r"^(x\S+)", line.strip(), re.I)
        if m and ("w=" in line.lower() or "l=" in line.lower()):
            params = dict(re.findall(r"(\w+)=([\w.\-+]+)", line.lower()))
            out[m.group(1).lower()] = tuple(params.get(k) for k in ("w", "l", "nf"))
    return out


def regurgitation(ref_deck: str, model_deck: str, sized_devices: int) -> dict | None:
    """Upstream regurgitation row (``n_devices``, ``n_exact``, ``full_copy``) for one
    answered proposal; ``None`` when no sizes were given (upstream excludes those:
    the model deck IS the reference deck) or no device is comparable."""
    if sized_devices <= 0:
        return None
    ms, rs = device_sizes(model_deck), device_sizes(ref_deck)
    common = [d for d in rs if d in ms]
    if not common:
        return None
    exact = sum(ms[d] == rs[d] for d in common)
    return {"n_devices": len(common), "n_exact": exact, "full_copy": int(exact == len(common))}


def dut_copy(sizes: dict, reference: dict) -> dict | None:
    """Adapter diagnostic (NOT upstream): exact reuse of the human sizes on the DUT
    devices only, compared numerically on the parsed proposal. Upstream's
    ``full_copy`` keys every ``x*`` line of the WHOLE deck by instance name, so
    same-named devices in other subcircuits overwrite the DUT's (sz004's deck
    repeats XM1/XM3 across subcircuits and every answer is flagged). ``None`` for
    no sizes, like upstream."""
    if not sizes:
        return None
    exact = sum(1 for dev, ref in reference.items()
                if dev in sizes and all(k in sizes[dev] and math.isclose(float(sizes[dev][k]), float(v),
                                                                         rel_tol=1e-9, abs_tol=1e-12)
                                        for k, v in ref.items()))
    return {"n_devices": len(reference), "n_exact": exact, "full_copy": int(exact == len(reference))}


def metric_bearing_from_ref(metrics: dict) -> bool:
    """Whether the task's anchor (chosen from the HUMAN reference run) yields a
    fidelity ratio. Mirrors upstream: a transient anchor with reference swing
    <= 10 mV is ``ref_static`` (survival-only, and an AC anchor does not
    override that label in ``cmd_score``); no anchor at all is survival-only."""
    tr = (metrics or {}).get("tran")
    if tr:
        return float(tr["ref"]["swing"]) > REF_STATIC_SWING_V
    return bool((metrics or {}).get("ac"))


def upstream_metric_bearing(upstream: Path) -> dict[str, bool]:
    """Upstream's own task classification (``scripts/fig_model_curves.py``): a task
    is survival-only when no model row names a real reporting vector or the
    vector is ``(ref_static)``. Read from the committed per-model CSVs."""
    vector: dict[str, str] = {}
    tids: set[str] = set()
    for f in sorted(Path(upstream, "data").glob("sizing_eval_*.csv")):
        for r in csv.DictReader(open(f)):
            tids.add(r["task_id"])
            if r["out_vector"] and "no sizes" not in r["out_vector"] and r["task_id"] not in vector:
                vector[r["task_id"]] = r["out_vector"]
    return {t: (t in vector and "(ref_static)" not in vector[t]) for t in sorted(tids)}


def commit_dates(upstream: Path) -> dict[str, str]:
    """``data/commit_dates.csv`` keyed the way task lists name repos (``a__b``)."""
    p = Path(upstream, "data/commit_dates.csv")
    if not p.is_file():
        return {}
    return {d["repo"].replace("/", "__"): d["commit_date"] for d in csv.DictReader(open(p))}


# --------------------------------------------------------------------------- #
# per-task rows under upstream names
# --------------------------------------------------------------------------- #

def transcription_row(res: dict, upstream_task: dict, *, blinded: bool, commit_date: str = "") -> dict:
    row = {"task": "transcription", "condition": "blinded" if blinded else "default",
           "task_id": upstream_task["task_id"], "era": upstream_task.get("era"),
           "tier": upstream_task.get("tier"), "n_gt_devices": upstream_task.get("n_gt_devices"),
           "commit_date": commit_date}
    row.update({k: res.get(k) for k in TRANSCRIPTION_FIELDS})
    return row


def sizing_row(rec: dict, upstream_task: dict, *, commit_date: str = "") -> dict:
    r = rec["row"]
    row = {"task": "sizing", "task_id": upstream_task["task_id"], "klass": upstream_task.get("klass"),
           "repo": upstream_task.get("repo"), "commit_date": commit_date}
    row.update({k: r.get(k) for k in SIZING_FIELDS})
    row["no_answer"] = r.get("sized") == 0
    row["metric_bearing"] = rec.get("metric_bearing")
    reg = rec.get("regurgitation")
    row["full_copy"] = None if reg is None else reg["full_copy"]
    row["n_exact"] = None if reg is None else reg["n_exact"]
    dc = rec.get("dut_copy")
    row["dut_full_copy"] = None if dc is None else dc["full_copy"]  # adapter diagnostic, not upstream
    return row


# --------------------------------------------------------------------------- #
# aggregate table (upstream names)
# --------------------------------------------------------------------------- #

def wilson(k: int, n: int, z: float = 1.96) -> tuple[float, float]:
    """Upstream ``audit_stats.wilson`` (percent)."""
    if n == 0:
        return (float("nan"), float("nan"))
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return (round(100 * (c - h), 1), round(100 * (c + h), 1))


def _num(x):
    return x if isinstance(x, (int, float)) and not isinstance(x, bool) else None


def _transcription_group(rows: list[dict]) -> dict:
    n = len(rows)
    iso = sum(bool(r["isomorphic"]) for r in rows)
    pa = [r["param_acc"] for r in rows if _num(r.get("param_acc")) is not None]
    return {"n": n, "exact_iso": iso,
            "exact_iso_pct": round(100 * iso / n, 1) if n else None,
            "struct_f1": round(sum(float(r["structural"]) for r in rows) / n, 3) if n else None,
            # upstream: mean over rows with a param_acc (graph-isomorphic, >=1 MOSFET)
            "wl_acc": round(sum(pa) / len(pa), 3) if pa else None, "wl_n": len(pa)}


def summarize_transcription(rows: list[dict], cutoff: str | None = None) -> dict:
    out = _transcription_group(rows)
    out["wilson95_exact_iso_pct"] = wilson(out["exact_iso"], out["n"])
    for key in ("tier", "era"):
        groups: dict[str, list] = {}
        for r in rows:
            groups.setdefault(str(r.get(key)), []).append(r)
        out[f"by_{key}"] = {k: _transcription_group(v) for k, v in sorted(groups.items())}
    if cutoff:
        sides: dict[str, list] = {}
        for r in rows:
            d = r.get("commit_date") or ""
            side = "unknown" if not d else (f"post-{cutoff}" if d > cutoff else f"pre-{cutoff}")
            sides.setdefault(side, []).append(r)
        out["by_commit_date_vs_cutoff"] = {k: _transcription_group(v) for k, v in sorted(sides.items())}
    return out


def _mean100(xs: list[float]) -> float | None:
    return round(sum(xs) / len(xs) * 100, 1) if xs else None


def summarize_sizing(rows: list[dict]) -> dict:
    n = len(rows)
    scores = [float(r["score"]) for r in rows]
    sr = sorted(r["swing_ratio"] for r in rows if _num(r.get("swing_ratio")) is not None)
    gd = sorted(r["gain_delta_db"] for r in rows if _num(r.get("gain_delta_db")) is not None)
    mb = [float(r["score"]) for r in rows if r.get("metric_bearing")]
    so = [float(r["score"]) for r in rows if r.get("metric_bearing") is False]
    copies = [r for r in rows if r.get("full_copy") == 1]
    kept = [float(r["score"]) for r in rows if r.get("full_copy") != 1]
    answered = [float(r["score"]) for r in rows if not r.get("no_answer")]
    return {
        "n": n,
        "sizing_score_100": _mean100(scores),          # upstream headline: mean x100
        "no_answer": sum(bool(r.get("no_answer")) for r in rows),
        "sized_decks_converge": sum(bool(r.get("model_ok")) for r in rows),
        # upstream prints sr[len(sr)//2] (upper median), so do we
        "median_swing_ratio": sr[len(sr) // 2] if sr else None, "swing_ratio_n": len(sr),
        "median_gain_delta_db": gd[len(gd) // 2] if gd else None, "gain_delta_n": len(gd),
        "metric_bearing_score_100": _mean100(mb), "metric_bearing_n": len(mb),
        "survival_only_score_100": _mean100(so), "survival_only_n": len(so),
        "answered_score_100": _mean100(answered), "answered_n": len(answered),
        "full_copy": len(copies),
        "copies_zeroed_score_100": _mean100([0.0 if r.get("full_copy") == 1 else float(r["score"])
                                             for r in rows]),
        "copies_excluded_score_100": _mean100(kept),
        # adapter diagnostic (not upstream): DUT-only numeric copy check
        "dut_full_copy": sum(r.get("dut_full_copy") == 1 for r in rows),
        "dut_copies_zeroed_score_100": _mean100([0.0 if r.get("dut_full_copy") == 1 else float(r["score"])
                                                 for r in rows]),
    }


def summarize(rows: list[dict], cutoff: str | None = None,
              adapter_pass_threshold: float | None = None) -> dict:
    """Upstream table for any mix of rows. Transcription conditions (default /
    blinded) are summarised separately, as upstream reports them."""
    out: dict = {}
    for cond in ("default", "blinded"):
        tr = [r for r in rows if r.get("task") == "transcription" and r.get("condition") == cond]
        if tr:
            out[f"transcription_{cond}"] = summarize_transcription(tr, cutoff)
    sz = [r for r in rows if r.get("task") == "sizing"]
    if sz:
        out["sizing"] = summarize_sizing(sz)
        if adapter_pass_threshold is not None:
            out["sizing"]["adapter_convention_pass"] = {
                "threshold": adapter_pass_threshold,
                "passed": sum(float(r["score"]) >= adapter_pass_threshold for r in sz),
                "note": "not an upstream metric: upstream defines no sizing pass bit"}
    return out


# --------------------------------------------------------------------------- #
# upstream baselines on the same tasks (from the committed CSVs, $0)
# --------------------------------------------------------------------------- #

def _b(x: str) -> bool:
    return x == "True"


def _f(x: str):
    return None if x in ("", None) else float(x)


def baseline_rows(upstream: Path, model: str, task_ids: set[str], *, blinded: bool = False) -> list[dict]:
    """Upstream's committed per-task rows for ``model`` restricted to ``task_ids``,
    typed like our rows, so ``summarize`` yields the same-slice baseline."""
    upstream = Path(upstream)
    rows: list[dict] = []
    dates = commit_dates(upstream)
    vlm_tasks = {t["task_id"]: t for t in map(json.loads, open(upstream / "eval/vlm/tasks.jsonl"))}
    vp = upstream / f"data/vlm_eval_{model}{'__blinded' if blinded else ''}.csv"
    if vp.is_file():
        for r in csv.DictReader(open(vp)):
            if r["task_id"] not in task_ids:
                continue
            t = vlm_tasks[r["task_id"]]
            res = {"parse_ok": _b(r["parse_ok"]), "n_dev_gt": int(r["n_dev_gt"]),
                   "n_dev_cand": int(r["n_dev_cand"]), "device_f1": float(r["device_f1"]),
                   "net_sig_f1": float(r["net_sig_f1"]), "isomorphic": _b(r["isomorphic"]),
                   "iso_timeout": _b(r["iso_timeout"]), "param_acc": _f(r["param_acc"]),
                   "structural": float(r["structural"])}
            rows.append(transcription_row(res, t, blinded=blinded,
                                          commit_date=dates.get(t["repo_slug"], "")))
    sp = upstream / f"data/sizing_eval_{model}.csv"
    if sp.is_file() and not blinded:
        mb = upstream_metric_bearing(upstream)
        reg = {}
        rp = upstream / "data/regurgitation.csv"
        if rp.is_file():
            reg = {r["task_id"]: r for r in csv.DictReader(open(rp)) if r["model"] == model}
        for r in csv.DictReader(open(sp)):
            if r["task_id"] not in task_ids:
                continue
            g = reg.get(r["task_id"])
            rows.append({"task": "sizing", "task_id": r["task_id"], "klass": r["klass"],
                         "repo": r["repo"], "commit_date": dates.get(r["repo"], ""),
                         "sized": int(r["sized"]), "n_devices": int(r["n_devices"]),
                         "ref_ok": _b(r["ref_ok"]), "model_ok": _b(r["model_ok"]),
                         "out_vector": r["out_vector"], "swing_ratio": _f(r["swing_ratio"]),
                         "gain_delta_db": _f(r["gain_delta_db"]), "score": float(r["score"]),
                         "no_answer": r["sized"] == "0", "metric_bearing": mb.get(r["task_id"]),
                         "full_copy": None if g is None else int(g["full_copy"]),
                         "n_exact": None if g is None else int(g["n_exact"])})
    return rows
