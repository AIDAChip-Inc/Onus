"""$0 harness-fidelity check: re-score UPSTREAM's own recorded model responses with
this adapter's grader and compare against upstream's committed per-task tables.

The oracle (gold through our grader) proves the gold passes; this proves the
grader reproduces upstream's verdicts on WRONG answers too, including the native
ngspice run standing in for upstream's pinned container.

    source $EXT_BENCH_ROOT/env.sh; cd $AIDA_BACKEND
    uv run python -m pdrl_bench.sganalog.validate_upstream --task transcription --model claude-opus-5
    uv run python -m pdrl_bench.sganalog.validate_upstream --task sizing --model claude-opus-5
    uv run python -m pdrl_bench.sganalog.validate_upstream --task regurgitation   # all models, no sim

No model is called. Reads ``eval/<task>/<model>/`` responses and
``data/{vlm,sizing}_eval_<model>.csv`` from the pinned checkout; writes a JSON
report under ``$EXT_BENCH_ROOT/runs/sganalog/validate/`` (outside the repo).
"""
from __future__ import annotations

import argparse
import csv
import json
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from pdrl_bench.ext_common.env import assert_outside_repo, ext_bench_root
from pdrl_bench.sganalog.adapter import SGAnalogAdapter


def _f(x: str) -> float | None:
    return None if x in ("", None) else float(x)


def validate_transcription(ad: SGAnalogAdapter, model: str) -> dict:
    up = ad.upstream
    table = {r["task_id"]: r for r in csv.DictReader(open(up / f"data/vlm_eval_{model}.csv"))}
    tasks = {t.ref: t for t in ad.load({"task": "transcription"})}

    def one(tid: str) -> dict:
        resp = json.loads((up / f"eval/vlm/{model}/{tid}.json").read_text())
        res = ad._grader("transcription", {"gt_path": tasks[tid].meta["upstream"]["gt_netlist"],
                                           "text": resp["text"]})
        exp = table[tid]
        same = (str(res["isomorphic"]) == exp["isomorphic"]
                and abs(res["structural"] - float(exp["structural"])) < 1e-4
                and (res["param_acc"] is None) == (exp["param_acc"] == "")
                and (res["param_acc"] is None or abs(res["param_acc"] - float(exp["param_acc"])) < 1e-4))
        return {"task_id": tid, "match": same, "ours": {k: res[k] for k in ("isomorphic", "structural", "param_acc")},
                "upstream": {k: exp[k] for k in ("isomorphic", "structural", "param_acc")}}

    with ThreadPoolExecutor(max_workers=6) as pool:
        rows = list(pool.map(one, sorted(table)))
    return {"n": len(rows), "matches": sum(r["match"] for r in rows),
            "iso_ours": sum(bool(r["ours"]["isomorphic"]) for r in rows),
            "iso_upstream": sum(r["upstream"]["isomorphic"] == "True" for r in rows),
            "mismatches": [r for r in rows if not r["match"]]}


def validate_sizing(ad: SGAnalogAdapter, model: str) -> dict:
    up = ad.upstream
    table = {r["task_id"]: r for r in csv.DictReader(open(up / f"data/sizing_eval_{model}.csv"))}
    tasks = {t.ref: t for t in ad.load({"task": "sizing"})}
    scratch = assert_outside_repo(ext_bench_root() / "runs" / "sganalog" / "validate" / "sim")
    scratch.mkdir(parents=True, exist_ok=True)

    def one(tid: str) -> dict:
        resp = json.loads((up / f"eval/sizing/{model}/{tid}.json").read_text())
        sim_up = json.loads((up / f"eval/sizing/{model}/{tid}.sim.json").read_text())
        wd = Path(tempfile.mkdtemp(prefix=f"{tid}-", dir=scratch))
        rec = ad._grader("sizing", {"task": tasks[tid].meta["upstream"], "text": resp["text"],
                                    "workdir": str(wd), "cache_dir": str(ext_bench_root() / "cache" / "sganalog")})
        exp = table[tid]
        ours = rec["row"]["score"]
        ref_m = {k: v.get("ref") for k, v in (rec.get("metrics") or {}).items()}
        up_m = {k: v.get("ref") for k, v in (sim_up.get("metrics") or {}).items()}
        return {"task_id": tid, "score_ours": ours, "score_upstream": float(exp["score"]),
                "match": abs(ours - float(exp["score"])) <= 0.01,
                "vector_ours": rec["row"]["out_vector"], "vector_upstream": exp["out_vector"],
                "ref_metrics_ours": ref_m, "ref_metrics_upstream": up_m,
                "model_converged_ours": rec["model"]["converged"],
                "model_converged_upstream": exp["model_ok"] == "True"}

    with ThreadPoolExecutor(max_workers=4) as pool:
        rows = list(pool.map(one, sorted(table)))
    mean_o = sum(r["score_ours"] for r in rows) / len(rows) * 100
    mean_u = sum(r["score_upstream"] for r in rows) / len(rows) * 100
    return {"n": len(rows), "matches": sum(r["match"] for r in rows),
            "mean_score_ours": round(mean_o, 1), "mean_score_upstream": round(mean_u, 1),
            "mismatches": [r for r in rows if not r["match"]], "rows": rows}


#: Upstream ``data/regurgitation.csv`` rows that its own recorded responses do not
#: reproduce. All three are claude-fable-5, and both recorded fable runs
#: (``claude-fable-5`` and ``__r3``) propose sizes that differ from the
#: reference on these tasks (their simulated model swing also differs from the
#: reference's). The likeliest cause is stale
#: ``out/sizing/claude-fable-5/*/model.cir`` scratch decks left from before the
#: no-sizes scoring correction, when an unanswered prompt left the human sizes in
#: the deck. They are reported, not counted as grader mismatches.
KNOWN_STALE_UPSTREAM_REGURG = {("claude-fable-5", "sz001"), ("claude-fable-5", "sz013"),
                               ("claude-fable-5", "sz016")}


def validate_regurgitation(ad: SGAnalogAdapter, model: str | None = None) -> dict:
    """Recompute upstream ``data/regurgitation.csv`` (every model, or one) from the
    recorded responses with our ``proposal`` grader command (no simulation)."""
    up = ad.upstream
    tasks = {t.ref: t for t in ad.load({"task": "sizing"})}
    table = [r for r in csv.DictReader(open(up / "data/regurgitation.csv"))
             if model in (None, "all") or r["model"] == model]

    def one(r: dict) -> dict:
        resp = json.loads((up / f"eval/sizing/{r['model']}/{r['task_id']}.json").read_text())
        res = ad._grader("proposal", {"task": tasks[r["task_id"]].meta["upstream"], "text": resp["text"]})
        ours = res["regurgitation"] or {}
        same = (ours.get("n_devices") == int(r["n_devices"]) and ours.get("n_exact") == int(r["n_exact"])
                and ours.get("full_copy") == int(r["full_copy"]))
        return {"model": r["model"], "task_id": r["task_id"], "match": same, "ours": ours,
                "upstream": {k: r[k] for k in ("n_devices", "n_exact", "full_copy")}}

    with ThreadPoolExecutor(max_workers=6) as pool:
        rows = list(pool.map(one, table))
    stale = [r for r in rows if not r["match"] and (r["model"], r["task_id"]) in KNOWN_STALE_UPSTREAM_REGURG]
    return {"n": len(rows), "matches": sum(r["match"] for r in rows),
            "full_copy_ours": sum(int(r["ours"].get("full_copy") or 0) for r in rows),
            "full_copy_upstream": sum(int(r["upstream"]["full_copy"]) for r in rows),
            "known_stale_upstream_rows": stale,
            "mismatches": [r for r in rows if not r["match"] and r not in stale]}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--task", choices=["transcription", "sizing", "regurgitation"], required=True)
    ap.add_argument("--model", default=None,
                    help="default claude-opus-5 (regurgitation: all models)")
    a = ap.parse_args(argv)
    ad = SGAnalogAdapter()
    if a.task == "regurgitation":
        a.model = a.model or "all"
        rep = validate_regurgitation(ad, a.model)
    else:
        a.model = a.model or "claude-opus-5"
        rep = (validate_transcription if a.task == "transcription" else validate_sizing)(ad, a.model)
    out = assert_outside_repo(ext_bench_root() / "runs" / "sganalog" / "validate" / f"{a.task}_{a.model}.json")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(rep, indent=1, default=str))
    summary = {k: v for k, v in rep.items() if k not in ("rows",)}
    summary["mismatches"] = [m["task_id"] for m in rep["mismatches"]]
    if "known_stale_upstream_rows" in summary:
        summary["known_stale_upstream_rows"] = [f"{m['model']}/{m['task_id']}"
                                                for m in rep["known_stale_upstream_rows"]]
    print(json.dumps(summary, indent=1))
    print(f"report -> {out}")
    return 0 if not rep["mismatches"] else 1


if __name__ == "__main__":
    sys.exit(main())
