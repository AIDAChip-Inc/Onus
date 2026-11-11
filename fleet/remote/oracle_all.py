"""(VM, $0, no model call) Reference-solution oracle on EVERY candidate task of one ext-bench
dataset (all refs minus the dataset's default exclusions) through the loop's own
``ExtDataset.oracle_check`` (the check the split stage runs). Writes OUT/oracle_<bench>.json in
the ``--oracle-run`` format ({"attempts": [{"task_ref", "passed", "error"}]}) plus counts.

    $PDRL_PY ~/pdrl/fleet/remote/oracle_all.py ext:verilogeval OUT [--workers 8]

Benchmarks whose grading must run one at a time (adapters/ext.py GRADE_CONCURRENCY: SGAnalog's
OpenMP ngspice decks time out under parallel load, AnalogCoder) use 1 worker whatever
--workers says.
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

# ~/pdrl/fleet/remote/oracle_all.py -> ~/pdrl/loop (the same layout as pdrl/ in the repo)
for _p in ("loop", "src"):  # VM: ~/pdrl/loop; a checkout: src/
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / _p))


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("adapter")
    p.add_argument("out")
    p.add_argument("--repo", default=os.environ.get("PDRL_REPO"))
    p.add_argument("--workers", type=int, default=8)
    a = p.parse_args()
    from pdrl_loop.adapters import make_dataset

    ds = make_dataset(a.adapter, Path(a.repo))
    excl = set(ds.default_exclude)
    ids = [i for i in ds.all_ids() if i not in excl]
    out = Path(a.out)
    work = out / f"work_{ds.benchmark}"
    work.mkdir(parents=True, exist_ok=True)
    serial = getattr(ds, "grade_concurrency", None) == 1
    workers = 1 if serial else max(1, a.workers)
    t0 = time.time()

    def one(ref):
        s = time.time()
        try:  # setup (rmtree, seed files, lock) can raise outside the grader: one failed task
            r = ds.oracle_check(ref, work)
        except Exception as exc:  # noqa: BLE001
            r = {
                "passed": False,
                "error": f"oracle_exception: {type(exc).__name__}: {exc}",
            }
        return {
            "task_ref": ref,
            "passed": r["passed"],
            "error": r["error"],
            "secs": round(time.time() - s, 2),
        }

    with ThreadPoolExecutor(max_workers=workers) as ex:
        attempts = list(ex.map(one, ids))
    rec = {
        "adapter": a.adapter,
        "benchmark": ds.benchmark,
        "host": platform.node(),
        "slice_spec": ds.slice_spec,
        "default_exclude": sorted(excl),
        "n_candidates": len(ids),
        "n_pass": sum(x["passed"] for x in attempts),
        "failed": [x["task_ref"] for x in attempts if not x["passed"]],
        "wall_s": round(time.time() - t0, 1),
        "workers": workers,
        "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "attempts": attempts,
    }
    (out / f"oracle_{ds.benchmark}.json").write_text(json.dumps(rec, indent=1))
    print(
        json.dumps(
            {
                k: rec[k]
                for k in ("adapter", "n_candidates", "n_pass", "failed", "wall_s")
            }
        )
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
