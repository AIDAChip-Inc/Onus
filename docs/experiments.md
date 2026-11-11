# Experiment catalogue (plain Claude)

Every experiment this repository can run with the bare Claude agent (`claude -p` in the Linux
cage, text harness), on every supported benchmark: what it is, its config, the command, how big
a cap to pass, what it costs and how long it takes, and what it writes. For the one published
paper result, the step-by-step reproduction is
[`docs/reproduce/analogcoder_2026-11-11.md`](reproduce/analogcoder_2026-11-11.md); the
protocol itself is [`docs/protocol.md`](protocol.md).

## One entry point

```bash
bash scripts/run_experiment.sh BENCHMARK KIND [--cap USD --yes-spend] [--task-list FILE] \
     [--vm NAME] [--keep-vm] [--print-only] [-- extra pdrl_loop run args]
```

| KIND | Cost | Config | What runs |
|---|---|---|---|
| `plan` | $0, local | `--for screen\|smoke\|full\|paper` (default full) | the dry run: split, runs per stage, the cap each round count needs; no cloud, no key |
| `verify` | $0 model; VM time | none | create + provision a VM, then the oracle and cage checks (`fleet/verify_eda.sh` / `verify_tb.sh`), then teardown |
| `screen` | paid | `screen_claude` | H0 on every eligible task, k = 2, then stop |
| `smoke` | paid | `smoke_v2` | the whole loop at toy sizes (3/3/3, k 1-2): a pipeline check, labelled SMOKE |
| `full` | paid | `full_claude` | the full loop (5/4/10, up to 4 rounds x 2 candidates, k_ab 5, k_final 3), not pre-registered |
| `paper` | paid | `paper_<benchmark>_claude` | a pre-registered run; refused unless its config pins a prereg (`prereg_path` + `prereg_sha256`) |

BENCHMARK is `verilogeval`, `rtllm`, `cvdp`, `sganalog`, `analogcoder` (EDA VM,
n2-standard-16) or `tb` (Terminal-Bench 2.1, Docker VM, n2-standard-8).

A paid kind is refused without `--cap USD` (no default cap exists) and without `--yes-spend`.
The paid path is: `net_fw` -> `create_vm` (with a dead-man limit of 6 h smoke, 12 h screen,
36 h full / paper) -> `provision_vm` -> `$0 verify` -> `push_keys` -> `api_preflight` (< $0.01)
-> a local dry run against the oracle the VM just produced (EDA) -> `launch_run` -> `follow_run`
(re-followed up to 3 times when the stream drops) -> `teardown_sync` -> `teardown_all <vm>` ->
`teardown_verify`. Any failure once the VM exists still syncs and tears down (`--keep-vm` keeps
it). `--print-only` prints every command and exits without any cloud call. Extra arguments after
`--` go to `pdrl_loop run` (and to the dry run), e.g. `-- --exclude sz008,sz009`.

Prerequisites (GCP project and service account in `fleet/fleet.env`, quota, `PDRL_KEYS_CMD`,
the pinned benchmark clones under `$PDRL_EXT_SRC/src/`): README and the reproduce doc,
sections 1-2. Terminal-Bench needs `--task-list` (one task name per line);
`src/pdrl_loop/configs/tb_pool_smoke_v2.txt` is the 10-task smoke pool. The full list of the
pinned dataset's 89 task names is not shipped: take it from the pinned dataset on the TB VM.

## $0 checks (no cloud, no key)

| Check | Command |
|---|---|
| Unit and integration tests, incl. every config's dry run and the published result | `uv run pytest -q` |
| Offline self-checks of the loop | `uv run python -m pdrl_loop selftest` |
| A published result re-derived from its per-run table | `uv run python -m pdrl_loop rebuild-results --published results/analogcoder_2026-11-11` |
| Pre-registration hash and A/B power | `uv run python -m pdrl_loop prereg-check --config paper_analogcoder_claude --repo .` |
| Plan of any experiment | `bash scripts/run_experiment.sh <benchmark> plan --for <kind> --cap <USD>` |
| Plan, by hand | `python -m pdrl_loop run --adapter ext:<b> --config <cfg> --cap-usd <USD> --dry-run --oracle-run results/oracle_2026-11-11/oracle_<b>.json` (TB: `--task-pool ... --fake-model`) |
| Whole launch / follow path with a fake model, on a VM ($0 model; VM time) | `bash fleet/dryrun_vm.sh eda\|tb` |

The oracle records in [`results/oracle_2026-11-11/`](../results/oracle_2026-11-11/README.md)
let every EDA config dry-run from a checkout with no clone. A paid run always uses the oracle
its own VM produced.

## Benchmarks: measured costs and sizes

Per-run costs are measured agent-run costs (cost-guard ledger) of plain Claude, effort high.
"Run" = one agent try at one task. Times are wall time per run on one VM, runs serial within a
stage. Judges and fixer add about $0.5 per call, about 5 calls per round.

| Benchmark | Adapter | Licence | Oracle pool (2026-11-11) | Model | Cost per run, mean (max) | Time per run | Source |
|---|---|---|---|---|---|---|---|
| VerilogEval | `ext:verilogeval` | MIT | 152 of 156 | Opus 5.5 | ~$0.03-0.05 ($0.09) | < 1 min | smoke v2 (verilogeval-6) |
| RTLLM | `ext:rtllm` | MIT | 49 of 50 | Opus 5.5 | ~$0.07-0.10 ($0.20) | ~1 min | smoke v2 (rtllm-5) |
| CVDP | `ext:cvdp` | Apache-2.0 / CC-BY-4.0 | 31 screened targets (proxy slice) | Opus 5.5 | $0.10 ($0.26) | ~0.6 min | screen cvdp-11 |
| SGAnalog | `ext:sganalog` | Apache-2.0 | 81 of 81 (sz008/9 excluded) | Opus 5.5 | $0.08 ($0.37) | ~1.65 min (grading serialised) | screen sganalog-12 |
| AnalogCoder | `ext:analogcoder` | MIT | 19 of 22 (p23/24 excluded) | Opus 5.5 | $0.11 ($0.39 final; $0.675 once) | ~0.75 min | paper run analogcoder-14 |
| Terminal-Bench 2.1 | `tb` | Apache-2.0 | harbor oracle per task, on the VM | Opus 4.8 | ~$0.5 ($1.37) | several min | smoke v2 (terminal-bench-5/6) |

## Experiments per benchmark

The caps below are what to pass as `--cap`. Each comes from the dry run's `cap needed` at the
high per-run estimate (the cost guard reserves every run's ceiling plus one worst-case call,
and the final stage's whole reserve from the start, so the cap is well above the expected
spend). Always run `plan` first: it prints the arithmetic for your pool.

### Screen (`screen_claude`)

| Benchmark | Runs (tasks x 2) | Expected spend | Cap | Time |
|---|---|---|---|---|
| VerilogEval | 304 | ~$10-18 | 35 | ~4 h |
| RTLLM | 98 | ~$7-12 | 25 | ~1.5 h |
| CVDP | 62-78 | $6.07 measured | 30 | 37 min measured |
| SGAnalog | 162 | $13.36 measured | 45 | 4.5 h measured |
| AnalogCoder | 38 | ~$4.2 | 20 | ~30 min |
| Terminal-Bench (89 tasks) | 178 | ~$90 | 250 | ~12 h+ |

Output: `split.json` (per-task H0 pass rate, headroom vs saturated), `runs.jsonl`, the spend.
A screen is the prior H0 record a later `prior`, `full_benchmark` or `held_out` run registers
(see the SGAnalog draft). Published screens: [`results/screen_cvdp_sganalog_2026-11-11/`](../results/screen_cvdp_sganalog_2026-11-11/README.md).

### Smoke (`smoke_v2`)

About 27-36 runs (3/3/3 split, k_ab 2, k_final 2) and 5 judge/fixer calls. Caps (measured smoke
v2 spend in brackets, plus the per-call bound): VerilogEval 5 ($0.95), RTLLM 6 ($2.34), CVDP 8
($2.13), SGAnalog 9 (~$4.5), AnalogCoder 9 ($4.43), Terminal-Bench 50 ($15.4; dry run cap
needed $36-49). Time: 30-90 min EDA, a few hours TB. Output: a run dir whose `results.md` is
labelled SMOKE (no claim).

### Full (`full_claude`)

240 runs at 1 candidate per round, up to 400 at 2; 4 rounds; final 2 arms x 10 tasks x 3.
Dry-run `cap needed` at 4 rounds (high estimate) and expected spend:

| Benchmark | Expected spend (4 rounds) | Cap | Time |
|---|---|---|---|
| VerilogEval | $22-32 | 40 | ~4 h |
| RTLLM | $34-58 | 65 | ~5 h |
| CVDP | $34-72 | 85 | ~4 h |
| SGAnalog | $29-99 | 110 | ~7 h |
| AnalogCoder | $36-92 | 105 | ~4 h |
| Terminal-Bench | $118-339 | 370 | 12-24 h |

The run stops a round that would not fit (budget stop) and the final always runs from its
reserve. Output: run dir with `results.md` / `results.json` (H0 vs H-PD on the held-out test
split), `ab_report.json`, `rounds.json`, the harness diffs. Not pre-registered: a paper claim
needs a pinned prereg.

### Paper (`paper_<benchmark>_claude`)

| Config | Status | Design | Cap | Spend | Time |
|---|---|---|---|---|---|
| `paper_analogcoder_claude` | registered (`prereg/analogcoder_2026-11-10.md`, sha256 pinned); run 2026-11-11 | full benchmark, in-sample: 19 tasks, check = 4 headroom, 3 protected, 2 rounds, k_ab = k_final = 5 | 120 | $50.32 | ~5.5 h |
| `paper_sganalog_claude` | **DRAFT** (`prereg/DRAFT_sganalog_held_out.md`, not pinned; `paper` refuses it) | held out: check 11 headroom + 3 protected, test 10 headroom + 10 always-pass, 2 rounds, k_ab = k_final = 5 | 155 | ~$47-84 | ~14-15 h |

The held-out design is split mode `held_out` (`loop.HELD_OUT_RULE`): from the prior H0 record
(the SGAnalog screen), the headroom tasks are dealt to check and test stratified by prior pass
rate, the always-pass tasks to test and protected by a seeded shuffle, and no test task is
ever searched, checked or protected. `--held-out-test 10/10` sets the test mix, `--sizes
11/11/20` the check and test sizes. To register the SGAnalog run: settle the draft's open
points, pin it, `prereg-check`, then `run_experiment.sh sganalog paper --cap 155 --yes-spend`.

## Outputs, results and comparison

- **Run dir** (`$PDRL_STORE/<run id>/`, pulled by `follow_run.sh`): `manifest.json` (identity,
  models, cap history, code commit, prereg), `split.json`, `runs.jsonl`, `calls.jsonl`,
  `ledger.jsonl`, `ab_report.json` and `rounds/`, `harness/`, `results.json`,
  `final_results.json`, `results.md`; transcripts and grader logs (never published).
- **Results** are written by the loop's last stage on the VM from the run's own files;
  `python -m pdrl_loop rebuild-results --run DIR` regenerates them at $0.
- **Publishable copy:** `python -m pdrl_loop publish-results --run DIR --out results/<name>
  --oracle <oracle file>` (aggregates, per-run pass/fail table, harness diffs; machine paths,
  VM host and GCP project scrubbed; no transcripts, task text or grader output), then
  `rebuild-results --published results/<name>` re-derives every number from the table.
- **Across runs:** `python -m pdrl_loop summarize --runs $PDRL_STORE --out FILE.md`.
- **Live tracker:** `PDRL_TRACKER_OUT=<file.json>` with `follow_run.sh`.

## Rules that hold for every experiment

- Infra errors are retried (`--infra-retries`, 2) and never count as task failures.
- Every paid call reserves its worst case against the one hard cap before it starts; an
  unpriced model is refused; a cap raised on a resume is recorded.
- A halted run continues under a new id with `--seed-from <halted run dir>` (finished stages
  and agent runs reused), within the same cap.
- No research-only licences: every benchmark's licence is re-checked from the pinned clone and
  recorded in the manifest.
- Teardown always ends with `teardown_verify.sh` showing every fleet list empty.
