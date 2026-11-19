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
     [--vm NAME] [--machine TYPE] [--keep-vm] [--print-only] [-- extra pdrl_loop run args]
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
n2-standard-16; n2-standard-32 when the run has parallel tries, see below) or `tb`
(Terminal-Bench 2.1, Docker VM, n2-standard-8; n2-standard-16 + 200 GB with parallel tries) or `swebench` (SWE-bench Verified through
harbor's `swebench-verified@1.0` registry dataset: adapter `tb:swebench-verified`, the same
Docker VM and runner, pin `src/pdrl_loop/swe_pin.json`). `--machine TYPE` (or
`PDRL_MACHINE_TYPE`) overrides the machine type. `ext:rtlv` (4 in-repo synthetic tasks) and
`ext:field` (8 in-repo working-habit tasks) are not wired into this entry script or the fleet:
run them with `scripts/run_env.sh` (the [rtlv](../src/pdrl_bench/rtlv/README.md) and
[field](../src/pdrl_bench/field/README.md) READMEs have the commands and the macOS cage notes).
**Not verified:** the Linux cage has never been exercised for `ext:rtlv` or `ext:field` (their
screens ran on macOS); run `python -m pdrl_loop cage-check --adapter ext:rtlv` (or `ext:field`)
on the VM before a paid run of them there.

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
`swebench` needs `--task-list` for every kind, verify included (instance ids such as
`django__django-15503`); `src/pdrl_loop/configs/swe_pool_screen.txt` is the screen pool, only
instances of repositories whose permissive licence is recorded in `swe_pin.json`.

## $0 checks (no cloud, no key)

| Check | Command |
|---|---|
| Every published number regenerated from its saved records and compared; prereg hashes; every config's plan; local oracle checks | `bash scripts/reproduce.sh check` |
| Every experiment with its config, prereg hash, expected spend, cap, $0 or paid | `bash scripts/reproduce.sh list` |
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
stage (with parallel tries a stage takes about runs / parallel x this; see "Parallel tries").
Judges and fixer add about $0.5 per call, about 5 calls per round.

| Benchmark | Adapter | Licence | Oracle pool (2026-11-11) | Model | Cost per run, mean (max) | Time per run | Source |
|---|---|---|---|---|---|---|---|
| VerilogEval | `ext:verilogeval` | MIT | 152 of 156 | Opus 5.5 | ~$0.03-0.05 ($0.09) | < 1 min | smoke v2 (verilogeval-6) |
| RTLLM | `ext:rtllm` | MIT | 49 of 50 | Opus 5.5 | ~$0.07-0.10 ($0.20) | ~1 min | smoke v2 (rtllm-5) |
| CVDP | `ext:cvdp` | Apache-2.0 / CC-BY-4.0 | 31 screened targets (proxy slice) | Opus 5.5 | $0.10 ($0.26) | ~0.6 min | screen cvdp-11 |
| SGAnalog | `ext:sganalog` | Apache-2.0 | 81 of 81 (sz008/9 excluded) | Opus 5.5 | $0.08 ($0.37) | ~1.65 min (grading serialised) | screen sganalog-12 |
| AnalogCoder | `ext:analogcoder` | MIT | 19 of 22 (p23/24 excluded) | Opus 5.5 | $0.11 ($0.39 final; $0.675 once) | ~0.75 min | paper run analogcoder-14 |
| RTLV (in-repo, synthetic) | `ext:rtlv` | in-repo tasks (project licence pending) | 4 of 4 (2026-11-18) | Opus 5.5 | $0.35 ($0.73) | ~2 min (macOS, local) | [screen rtlv-1](../results/screen_rtlv_2026-11-18/README.md): 20 / 20 passed, no headroom |
| FIELD (in-repo) | `ext:field` | in-repo tasks (project licence pending) | 8 of 8 (2026-11-18) | Opus 5.5 | $0.071 ($0.148) | ~0.5 min (macOS, local) | [screen after the faithful conversion](../results/screen_field_faithful_2026-11-18/README.md): two of three findings fail at effort high and medium (0 / 10 and 3 / 10 tries), controls 20 / 20; the [first screen](../results/screen_field_2026-11-18/README.md) (45 / 45) is superseded |
| Terminal-Bench 2.1 | `tb` | Apache-2.0 | harbor oracle per task, on the VM | Opus 4.8 | ~$0.5 ($1.37) | several min | smoke v2 (terminal-bench-5/6) |
| SWE-bench Verified | `tb:swebench-verified` | MIT; task repos BSD-3 / MIT / Apache-2.0 | harbor oracle per instance, on the VM | Opus 5.5 | estimate ~$0.6 (not yet measured) | several min | none yet |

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
| `paper_sganalog_claude` | **DRAFT** (`prereg/DRAFT_sganalog_held_out.md`, not pinned; `paper` refuses it) | held out: check 11 headroom + 3 protected, test 10 headroom + 10 always-pass, 2 rounds, k_ab = k_final = 5; `parallel` 16 | 210 | ~$47-84 | ~1.5-2 h (14-15 h serial) |

The held-out design is split mode `held_out` (`loop.HELD_OUT_RULE`): from the prior H0 record
(the SGAnalog screen), the headroom tasks are dealt to check and test stratified by prior pass
rate, the always-pass tasks to test and protected by a seeded shuffle, and no test task is
ever searched, checked or protected. `--held-out-test 10/10` sets the test mix, `--sizes
11/11/20` the check and test sizes. To register the SGAnalog run: settle the draft's open
points, pin it, `prereg-check`, then `run_experiment.sh sganalog paper --cap 210 --yes-spend`
(16 tries in flight on an n2-standard-32; the launch is refused unless the VM's grade-parallel
oracle re-check below shows identical verdicts).

### Functional (`functional_<benchmark>_one`): the full method on one task

The configs above run the propose/dispose core. A config with a `full_method` object runs the
full PD-RL method (`loop.full_loop`, protocol "Full method"): judge calibration on grader labels
(with the judges reading each run's grader evidence and calibrated on cause agreement; protocol
"Grader evidence"), RLNVR mining (same-issue 2-of-3, outside-high confirmed in-house, per-seat status), staged cases
with synthesized variants validated by the benchmark grader, nearby controls with the MOVED/HELD
rule, the failing-then-passing test enforced, a clustered A/B, the stopping rule, and A/A and
sham-harm checks. Without `full_method` none of it runs and every decision is unchanged, so the
pinned configs reproduce as before; the only new artifact field there is `seat_health` in each jury
file (each seat's answer status).

| Config | Status | Design | Cap | Spend | Time |
|---|---|---|---|---|---|
| `functional_sganalog_one` | registered as a functional check (`prereg/functional_sganalog_one.md`, sha256 pinned); retargeted from vlm043 to vlm040 (prereg section 6: vlm043 passed every try of `sganalog-13-4854c4d`, so nothing past the search ran); not run on vlm040 | task vlm040 (PFD, 3 passes in 7) searched and finaled (in-sample, no claim); 14 calibration tasks (8 always-fail, 6 always-pass); 5 registered control candidates (`controls.expect_candidates`: vlm021, vlm001 same family, then vlm012, vlm025, vlm018; a host drawing others refuses) -> 3 controls; 4 variants per finding; up to 2 candidates x 2 rounds; A/A + sham-harm; k_ab 3, k_final 5; `parallel` 16 | 160 (dry run: cap needed up to $155.40) | ~$56-102 | ~1-2.5 h + VM setup |

`bash scripts/run_experiment.sh sganalog plan --for functional --cap 160` prints the plan;
`bash scripts/run_experiment.sh sganalog functional --cap 160 --yes-spend` launches it.

| Config | Status | Design | Cap | Spend | Time |
|---|---|---|---|---|---|
| `functional_swebench` | registered as a functional check (`prereg/functional_swebench.md`, sha256 pinned); not run | SWE-bench Verified through harbor (`tb:swebench-verified`, the 10-instance screen pool): django-13344 (2 in 3), scikit-learn-25102 (2 in 3), astropy-14369 (1 in 3) searched and finaled (`full_method.tasks`, in-sample, no claim); calibration 2 always-fail sympy + 2 always-pass django instances at k 2; controls django-15503, django-15957, pytest-6197 (registered); grader evidence = failing hidden tests + traceback tails (`adapters/swe_full.py`); fail-first variants = the same instance with the issue text rewritten (not new tasks; gold patch checked on each at $0); k_ab 5, k_final 5; `parallel` 6 | dry run: cap needed $212-355 (expected), up to $508 (worst) | $129-284 expected, $195-437 worst | 4.4-11.8 h expected, 6.7-17.8 h worst, + VM setup |

`bash scripts/run_experiment.sh swebench plan --for functional --task-list
src/pdrl_loop/configs/swe_pool_screen.txt` prints the plan; `bash scripts/run_experiment.sh
swebench functional --cap <USD> --yes-spend --task-list src/pdrl_loop/configs/swe_pool_screen.txt`
launches it (the entry script uses `functional_<benchmark>.json` when it exists, else
`functional_<benchmark>_one.json`). Its variants are rewrites of the same instance's issue text;
the gold-patch oracle run on each checks the copied task, not the rewrite's faithfulness.

## Parallel tries

`parallel` (config key, or `--parallel N`; default 1 = serial) runs up to N agent tries of a
stage at once (a thread pool; each try is its own caged `claude -p`, API-bound). It changes the
wall time only:

- **Same run, same numbers.** The (rep, task, arm) slots, their order (an A/B alternates the
  arm order across reps), the run ids, the per-try records and their order in `runs.jsonl` and
  the agent rows of `calls.jsonl` are those of the serial run: each finished try is first
  written to `runs_unordered.jsonl` (crash safety) and committed in slot order. Stats, the jury's
  input, results and resume therefore match the serial run. A resume commits a try found only
  in `runs_unordered.jsonl` without paying for it again. On an error no new try starts; the
  tries already running finish and are kept, then the stage stops as the serial run would.
- **The cap stays hard.** Every try in flight holds its own reservation (its ceiling + one
  worst-case call), and a reservation that does not fit on top of all open ones is refused. The
  final reserve holds one call bound per final try in flight (min(N, final tries)), the search
  pre-check leaves room for N tries' full reservations, and the dry run's `cap needed`,
  `final-stage reserve` and `smallest workable cap` include the same terms (N = 1 gives the
  serial numbers). Expect a higher cap for the same expected spend: SGAnalog draft, N = 16,
  cap needed $188-210 vs $129-151 serial.
- **Grading.** SGAnalog and AnalogCoder grading is limited host-wide by lock files
  (`grade_slots`, `--grade-slots`; default one per CPU when N > 1, else 1 = the single lock of
  every recorded run). With more than one slot each grader runs with `OMP_NUM_THREADS=1`
  (and OpenBLAS / MKL / numexpr / vecLib at 1 thread), so concurrent ngspice decks no longer
  oversubscribe the CPU (the cause of the 300 s ngspice timeouts that made grading serial).
- **Before a paid parallel run ($0 oracle re-check).** `fleet/verify_eda.sh` (part of every
  paid EDA path and of `run_experiment.sh <benchmark> verify`) grades the SGAnalog and
  AnalogCoder oracle twice: serial, then with `--grade-slots $(nproc)` and one thread per
  grader, and prints `grade_parallel <benchmark> ... verdicts_identical=true|false`. A paid run
  with parallel tries on those benchmarks launches only when it is `true` for its benchmark.
  To check ahead of time: `bash scripts/run_experiment.sh sganalog verify --machine
  n2-standard-32` ($0 model; VM time). AnalogCoder already showed identical verdicts with
  `OMP_NUM_THREADS=1` (`adapters/exclusions.json`).
- **Machine.** An EDA run with N > 1 gets an n2-standard-32 VM (`--machine` overrides).
- The analog stage-0 cage tool probe runs once (under a lock). A failed probe now fails every
  later try at $0, serial runs included; before this change an infra retry after a failed probe
  went ahead without a verified cage.
- **Terminal-Bench / SWE-bench Verified (harbor).** The harbor runner is parallel-safe: each
  try is its own `harbor run` process with a unique job dir, Docker compose project and cost
  reservation. The host bounds N: 2 vCPU, 6 GB RAM (after 4 GB kept for the host) and 15 GB
  free Docker disk per try (`adapters/tb.py` `host_try_slots`); the loop runs min(N, slots)
  and records a `parallel` event with status `clamped` when it lowers N. A tb / swebench run
  with N > 1 gets an n2-standard-16 with a 200 GB disk (8 slots). Tries of one task share its
  image, which harbor deletes after each trial (its default; disk use stays at the tries in flight; Docker refuses while another try's container
  uses it; a try whose image vanished before its container started fails before any model
  call, settled at $0 and retried as an infra failure). `fleet/verify_tb.sh` with
  `PDRL_ORACLE_PARALLEL=N` (set by `run_experiment.sh`) runs min(N, slots) concurrent oracle tries of one
  task and prints `tb_parallel n=N all_passed=true|false`; a paid parallel run launches only
  when it is `true`.
- A runner that does not declare itself parallel-safe (product-agent plugins) runs serial
  whatever N says (recorded as a `parallel` event; the manifest records `parallel` and
  `grade_slots`).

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

## Reproducing each published record

`bash scripts/reproduce.sh check` runs every "$0 regeneration" below and exits 1 on a mismatch.
"From scratch" re-runs the agent: it is paid, its numbers will differ run to run, and it needs
the prerequisites of the [reproduce guide](reproduce/analogcoder_2026-11-11.md), sections 1-2.

| Record | $0 regeneration (what is recomputed) | From scratch | Spend / cap | Config; pre-registration |
|---|---|---|---|---|
| [`results/analogcoder_2026-11-11`](../results/analogcoder_2026-11-11/README.md) | `--only analogcoder`: final, breakdown, both A/B decisions and spend from `runs.csv` + `model_calls.csv` (39 checks), and the headline quoted in the docs | `bash scripts/run_experiment.sh analogcoder paper --cap 120 --yes-spend` | $50.32 measured / cap 120 | `paper_analogcoder_claude`; `prereg/analogcoder_2026-11-10.md`, sha256 `42a148b822b3c51da537e86a64bbe6fb5bbf612c8874672849e8365ce749c489` |
| [`results/screen_cvdp_sganalog_2026-11-11`](../results/screen_cvdp_sganalog_2026-11-11/README.md) | `--only screen_cvdp_sganalog`: `summary.json` and the README table from the two per-try tables | `bash scripts/run_experiment.sh cvdp screen --cap 30 --yes-spend`; `bash scripts/run_experiment.sh sganalog screen --cap 45 --yes-spend` | $6.07 / cap 30; $13.36 / cap 45 | `screen_claude`; none (a screen makes no claim) |
| [`results/screen_rtlv_2026-11-18`](../results/screen_rtlv_2026-11-18/README.md) | `--only screen_rtlv`: the README table from `rtlv_tries.csv` | `bash scripts/run_env.sh run --adapter ext:rtlv --config screen_claude --screen-k 5 --cap-usd 19` (local; keys through `PDRL_KEYS_CMD` or `--keys-from-env`) | $7.07 / cap 19 (the published run used 9 and was resumed once) | `screen_claude`; none |
| [`results/screen_field_2026-11-18`](../results/screen_field_2026-11-18/README.md) (superseded) | `--only screen_field`: the README table from `field_tries.csv` | not reproducible as run: six of its nine tasks were redone or removed (commit `f7663de` has them) | $2.45 / cap 45 | `screen_claude`; none |
| [`results/screen_field_faithful_2026-11-18`](../results/screen_field_faithful_2026-11-18/README.md) | `--only screen_field_faithful`: the README table, spend and re-grade count from `field_faithful_tries.csv` | `bash scripts/run_env.sh run --adapter ext:field --config screen_claude --screen-k 5 --parallel 2 --effort high --task-pool <the five tasks> --cap-usd 13`, again with `--effort medium` | $3.54 for the two runs / cap 13 each | `screen_claude`; none |
| [`results/oracle_2026-11-11`](../results/oracle_2026-11-11/README.md) | `--only oracle_records`: the README counts from the five records | `bash scripts/run_experiment.sh <benchmark> verify` | $0 model; VM time | none |
| [`results/oracle_2026-11-13`](../results/oracle_2026-11-13/README.md) | `--only oracle_records`: counts, pin and screen-pool coverage | `bash scripts/run_experiment.sh swebench verify --task-list src/pdrl_loop/configs/swe_pool_screen.txt` | $0 model; VM time | none |

Limits of the $0 path, stated once: the per-try verdicts of the RTLV and FIELD screens are
published, the graded workspaces and replies are not, so their $0 re-grades cannot be repeated
from this repository; the EDA and SWE-bench oracle records need the pinned clones and graders
(a VM); the reference solutions of the in-repo RTLV and FIELD tasks are graded locally by
`--only local_oracles` (RTLV needs `iverilog`). Smokes, full runs and the two functional checks
have no published record: `reproduce.sh list` gives their commands, caps and prereg hashes, and
`check` dry-runs each plan.

## Rules that hold for every experiment

- Infra errors are retried (`--infra-retries`, 2) and never count as task failures.
- Every paid call reserves its worst case against the one hard cap before it starts; an
  unpriced model is refused; a cap raised on a resume is recorded.
- A halted run continues under a new id with `--seed-from <halted run dir>` (finished stages
  and agent runs reused), within the same cap.
- No research-only licences: every benchmark's licence is re-checked from the pinned clone and
  recorded in the manifest.
- Teardown always ends with `teardown_verify.sh` showing every fleet list empty.
