# $0 reference-oracle records, 2026-11-11

`fleet/remote/oracle_all.py` on a GCE EDA VM (Ubuntu 24.04, ngspice-46, sky130A, pinned grader
venvs, the pinned benchmark clones of `src/pdrl_bench/PROVENANCE.md`): each candidate task's
reference solution graded by the benchmark's own grader. No model call. The VM host is dropped
and any error text is replaced by a placeholder (none occurred).

| File | Candidates | Pass | Fail |
|---|---|---|---|
| `oracle_verilogeval.json` | 156 | 152 | 4 |
| `oracle_rtllm.json` | 50 | 49 | 1 |
| `oracle_cvdp.json` | 40 | 39 | 1 |
| `oracle_sganalog.json` | 81 | 81 | 0 |
| `oracle_analogcoder.json` | 22 | 19 | p18, p19, p20 |

Use them for `--dry-run --oracle-run <file>` from a checkout with no clone (every config in
`docs/experiments.md` dry-runs this way, see `tests/test_experiments.py`). A paid run uses
the oracle file its own VM produced (`fleet/verify_eda.sh`); compare it with these.
Terminal-Bench has no oracle file: the loop runs the harbor oracle agent itself on the VM.

`bash scripts/reproduce.sh check --only oracle_records` checks the table above against the five
files. Producing the files again needs the pinned clones and graders on a VM ($0 model, VM
time): `bash scripts/run_experiment.sh <benchmark> verify`. The SWE-bench Verified record is in
[`../oracle_2026-11-13/`](../oracle_2026-11-13/README.md).
