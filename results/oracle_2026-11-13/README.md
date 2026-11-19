# $0 reference-oracle record, SWE-bench Verified (2026-11-13)

`fleet/verify_tb.sh` on a GCE Docker VM: the harbor oracle agent applied each instance's gold
patch and the instance's own tests graded it, on the pinned dataset
(`swebench-verified@1.0`, harbor-datasets commit in `src/pdrl_loop/swe_pin.json`). No model
call. The VM host is not recorded.

`oracle_swebench.jsonl`: one line per instance (task, exit code, reward, seconds, dataset
spec and commit, whether the commit matched the pin). 14 checked, 14 passed. The 10 instances
of the screen pool (`src/pdrl_loop/configs/swe_pool_screen.txt`) are among them.

Regenerate ($0 model; VM time; needs a GCP project, see the README):

```bash
bash scripts/run_experiment.sh swebench verify --task-list src/pdrl_loop/configs/swe_pool_screen.txt
```

`bash scripts/reproduce.sh check --only oracle_records` checks the counts above against the
record and that every screen-pool instance has a passing line.
