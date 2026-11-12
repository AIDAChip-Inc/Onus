# SGAnalog adapter (ACustom)

SGAnalog ("silicon-grade analog") is an analog IC benchmark built from human-designed,
fabricated Tiny Tapeout circuits, using sky130 and ngspice. This adapter runs its two
frozen upstream task lists through the **production ACustom agent**, using the
external-leg gate. Rules for this leg live in [`/ext-bench`](../../../.claude/skills/ext-bench/SKILL.md),
and the registry is [`docs/eval/external_benchmarks.md`](../../../docs/eval/external_benchmarks.md).

| | |
|---|---|
| Upstream | https://github.com/Li-Yueting/SGAnalog |
| Pinned commit | `ebd7e694b79cbe8475c42bd41cf4620c5d537a0f` (2026-10-01; the repo's only commit) |
| License @ pin | **Apache-2.0** covers both code and dataset. `LICENSE` is the stock Apache License, Version 2.0 text. The README states "Benchmark code and dataset: Apache-2.0". `ATTRIBUTION.md` lists all 144 redistributed design repos as Apache-2.0, each verified from its own LICENSE at its pinned commit. `CITATION.cff` also says `license: Apache-2.0`. The gate re-checks the license on every invocation. |
| Canary | `CANARY.md` carries the BIG-bench canary GUID (read it there; it is never copied into this repo), and it is stamped into every upstream netlist. |
| Checkout | `$EXT_BENCH_ROOT/src/sganalog` (outside the repo) |
| Tasks | 83 in total: 17 sizing (`sz000`–`sz016`) and 66 transcription (`vlm000`–`vlm065`). |

## Canary and contamination

- **Nothing from upstream is committed.** This directory holds only loader and grader code. Task text, schematics, netlists, decks, human sizes and recorded model responses are all read at runtime from the pinned checkout. Graded workspaces, simulation runs and validation reports go under `$EXT_BENCH_ROOT/runs/sganalog/`.
- **Agent outputs are not reused.** Nothing the agent produces on these tasks may go into a KB, team memory or the golden set.
- **The agent is never given solution material.** The prompt and seeded files never contain the ground-truth netlists, the human sizes, the full testbench deck with its sized DUT, or upstream's recorded model responses. `tests/test_sganalog.py` asserts this. That is what the agent is *given*, not what it *can reach*. The agent workspaces (`$EXT_BENCH_ROOT/workspaces/`) sit beside the upstream checkout (`$EXT_BENCH_ROOT/src/sganalog`), the reference cache and the graded copies. In the v1 reading (2026-10-13) nothing enforced isolation: on macOS the agent CLI ran uncaged (Landlock needs Linux) and the unattended Bash allowlist still permitted reads (`cat`, `grep`, `find`). All ten v1 transcripts were audited and show only the seeded PNG being read and the deliverable being written: no reads outside the workspace and no network commands. The v2 protocol (panel decision 2026-10-13) requires the ext-bench `sandbox-exec` profile, which denies the whole `$EXT_BENCH_ROOT` except the task's own workspace and the read-only PDK/toolchain, plus a mandatory transcript audit. That isolation lives in the shared driver, not in this adapter. **Audit the agent transcripts after every paid run.**
- **Why the canary is stripped from the sizing prompt.** Upstream's frozen sizing runs read the pipeline decks *before* `scripts/stamp_canary.py` stamped them. So `_grader.py` removes the two stamped comment lines before calling the upstream prompt builder. This reproduces the exact upstream prompt, including where the 2000-character testbench excerpt is cut. The canary stays in every file of the checkout.
- **Closed-book is an instruction plus, from v2, a sandbox for files and an audit for network.** Upstream is closed-book by construction: it sends no tools. The product agent has tools. The driver denies the web tools. In v1 the driver ran the turn unattended without execution rights, so the product's unattended Bash allowlist (`app/services/sdk_agent/unattended_bash.py`) refused `curl`, `ngspice` and every other program that is not read-only. Those v1 rows still record `network_via_bash_possible=true`, which overstates the risk: it is a lexical guard, not a sandbox. v2 runs with execution enabled, so the agent can run ngspice and scripts. Upstream checkout access is then bounded by the driver's sandbox profile, not by the prompt. Network is not: the profile allows outbound HTTPS (TCP 443) to any host, so a turn could fetch the public upstream repository or the original designs. Closed-book in v2 is therefore enforced by the mandatory transcript audit (any network command or URL marks the row invalid), not by the sandbox. Every task prompt still asks the agent to work closed-book. Every design was public on GitHub before the benchmark existed, so treat each upstream era label as an exposure stratum.

## Rubric: upstream metrics, how this adapter computes them, deviations

The founder rule is that each dataset is reported under its **own** metrics. SGAnalog's are in its README ("Baselines" tables), paper Table 1 (`tab:matrix`) and the scoring code (`scripts/vlm_eval.py cmd_score`, `scripts/sizing_eval.py cmd_score`, `scripts/sizing_regurgitation.py`, `scripts/audit_stats.py`). All of them are at the pin.

**Where the numbers live.** Every graded task carries `grade_detail.upstream_metrics`: one row under upstream's own CSV column names (`data/vlm_eval_<model>.csv` and `data/sizing_eval_<model>.csv`), built by `rubric.py`. `report.py` aggregates those rows into the upstream table. It can also put an upstream baseline model beside it, computed from that model's committed per-task rows on the **same task ids**. Tests pin `rubric.summarize` to upstream's published numbers, which it reproduces exactly from upstream's own CSVs:
- opus-5 51.5% / 0.711 / 0.929 and sizing 74.3;
- the post/pre split, e.g. gemini 38.9% / 40.0%;
- the decomposition: opus 86.4 vs gemini 85.1 on the 10 metric-bearing tasks, and gemini 91.2 → 73.6 with copies zeroed.

### Upstream protocol (what a baseline number means)

| | upstream (`eval.py`, `scripts/*_eval.py run`) |
|---|---|
| Calls per task | **one** API request, no tools declared ("closed book by construction"), `max_tokens=16000`, provider-default sampling (no temperature set) |
| Retries | transport errors only (≤3 retries of the *same* request on 429/5xx/timeouts). There is no feedback round, no second attempt, no pass@k and no best-of-n |
| Repeats | `__r2`, `__r3` and `__rerun` are independent full runs, published as variance (e.g. opus-5 sizing 74.3 → 90.7 across three runs, as refusals fall from 4 to 1). The headline is the first run |
| Answer | the response text: first ```` ```spice ```` fence (`FENCE`), else the whole text |
| Tracks | the paper says systems with search or repository access "belong to a separate open-book track and must be labeled as such". It defines no track for tool use without retrieval |

### Task 1: transcription (headline: exact iso)

| upstream metric (name as published) | this adapter | deviation, and why |
|---|---|---|
| **exact iso** (%): README "exact iso", paper "Iso", CSV `isomorphic` | `upstream_metrics.isomorphic` from upstream `vlm_compare.compare`, unchanged (VF2 labelled multigraph; on `ISO_TIMEOUT`=30 s, the same fallback as upstream). The task-level `passed` = `isomorphic`. `report.py`: `exact_iso_pct` | none in scoring. **Answer source:** `netlist.spice` if it parses, else the final reply. Upstream grades the reply only. Both are graded and kept in `grade_detail.answer_sources` (v1: identical on 5/5) |
| **struct F1**: CSV `structural` = 0.5 device F1 + 0.5 net-signature F1, mean over tasks | `upstream_metrics.structural`, which is also `Grade.score`. `report.py`: `struct_f1` | none |
| **W/L**: CSV `param_acc`, mean over the rows that have a value (graph-isomorphic and ≥1 MOSFET) | `upstream_metrics.param_acc`. `report.py`: `wl_acc` (+`wl_n`) | none |
| by difficulty tier / by shuttle era (`cmd_score` aggregates) | `tier` and `era` per row; `by_tier` and `by_era` | none |
| **post / pre iso** vs the model's training cutoff (`--cutoff`, `data/commit_dates.csv`) | `commit_date` per row; `report.py --cutoff YYYY-MM-DD` | we assert no vendor cutoff for `claude-opus-5-5`; pass one only from vendor documentation |
| Wilson 95% on iso (`audit_stats.py`) | `wilson95_exact_iso_pct`, same formula | none |
| **Blinded** condition (`--blinded`, `__blinded` CSVs) | `--slice-json '{"task":"transcription","blinded":true}'`; rows `condition="blinded"`, summarised separately | none |

### Task 2: sizing (headline: score /100)

| upstream metric | this adapter | deviation, and why |
|---|---|---|
| **score /100**: mean over tasks of the per-task score (0 for no sizes, 0 for a dead circuit, `min(r,1/r)` vs the human design's swing or AC gain, 1 for survival-only), ×100 | `upstream_metrics.score`: a line-for-line copy of the `cmd_score` row body (`_grader.score_row`), which is also `Grade.score`. `report.py`: `sizing_score_100` | **native ngspice-46 + volare sky130A** instead of the pinned container (ngspice 45.2). Validated: 17/17 within 0.01 on opus-5's and gemini's recorded answers and 16/17 on sol's (see $0 checks; `sz004` is solver-sensitive) |
| **No ans.**: CSV `sized == 0` (refusal or unparseable) | `upstream_metrics.no_answer` | **Answer source:** `sizing.spice` if it has sizes, else the final reply. `grade_detail.reply_sizes_match` records whether the reply proposes the same sizes (v1: 5/5 match) |
| **sized decks converge**: CSV `model_ok` | `model_ok`; `sized_decks_converge` | none |
| **median swing ratio**: `sr[len(sr)//2]`, the upper median | `swing_ratio` per row; `median_swing_ratio` | none |
| metric-bearing vs survival-only decomposition ("on the 10 metric-bearing tasks …") | `metric_bearing`, derived from the human reference run (transient swing > 10 mV, or an AC-only anchor). It equals upstream's `fig_model_curves.py` classification on all 17 tasks (checked on the oracle run). `metric_bearing_score_100`, `survival_only_score_100` | none |
| regurgitation `full_copy`, copies-zeroed and copies-excluded (`sizing_regurgitation.py`, `audit_stats.py REGURG`) | `full_copy` / `n_exact`: a faithful copy of `device_sizes`, which keys every `x*` line of the whole deck by name. `copies_zeroed_score_100`, `copies_excluded_score_100` | none in the upstream-named field. `validate_upstream.py --task regurgitation` reproduces 100/103 upstream rows. The 3 misses are all claude-fable-5 rows that fable's own recorded responses do not reproduce: stale upstream scratch decks. **Upstream artefact:** the deck-wide name keying lets other sub-circuits' `XM1`/`XM3` overwrite the DUT's, so `sz004` is flagged a full copy for **every** model and for our v1 answer, which is not a copy. Hence a separately named adapter diagnostic, `dut_full_copy` (DUT devices only, numeric), with `dut_copies_zeroed_score_100`. It is never reported under the upstream name |
| (no pass bit) | `passed = score >= 0.9` (`SIZING_PASS_SCORE`) | **adapter convention**, not upstream. It is reported only as `adapter_convention_pass`, never as an upstream number. The sizing headline is the mean score ×100 |

**Combined numbers are not upstream metrics.** The run JSON's `pass_rate` and `mean_score` mix sizing with transcription. Quote the two tasks separately, from `report.py`.

### Execution-enabled agent turns vs upstream's single call (the label a reading must carry)

Upstream gives one closed-book sample per task with no feedback round and no retry. This adapter runs **one product chat turn per task, 1 rep**, so there is never a second attempt, best-of-n or grader feedback. Within that turn, though, the agent may self-iterate with its tools:
- **v1 (read-only):** it could read the PNG and write files, but not execute.
- **v2 (execution-enabled):** it can also run scripts and ngspice against the read-only sky130A. For sizing that means simulate-and-iterate on a testbench it **rebuilds from the prompt's 2000-character excerpt**: the author's full deck and the human sizes are not in the workspace, and v2's sandbox denies the upstream checkout.

That is in-turn self-feedback, so it is a different protocol from upstream's. It is not the open-book track either: the prompt forbids retrieval and the transcript audit invalidates any row that retrieved. The sandbox itself leaves HTTPS egress to any host open.

Every SGAnalog number from this adapter carries this label:
- v1: *"SGAnalog (adapted): ACustom agent, one turn/task, closed-book by instruction, tools without execution (v1 read-only, audited, uncaged), reading slice n=5+5, 1 rep"*;
- v2: *"… tools with execution, ngspice in the loop, closed-book by instruction and transcript audit, upstream checkout denied by sandbox, HTTPS egress open (v2 execution-enabled, isolated) …"*.

Upstream baselines on the same tasks are shown **as reference rows, not as a leaderboard comparison**: they are single closed-book API calls of other models. Differences between v1 and v2 also mix isolation with execution, so they are not a controlled execution-only comparison.

### v1 reading under the upstream names ($0 regrade, 2026-10-13)

The adapter change above adds fields only. It moves no pass bit and no score: the v1 regrade is identical on all ten tasks (`passed` and `score` byte-equal; the original grades are kept in `reading-20261013.pre-rubric-regrade.json.bak` beside the run). Report: `$EXT_BENCH_ROOT/runs/sganalog/reading-20261013.upstream_rubric.json`.

| upstream metric | v1 ACustom (opus-5.5, medium) | upstream claude-opus-5, same tasks |
|---|---|---|
| transcription exact iso | **4/5 (80.0%)**, Wilson95 37.6–96.4 | 3/5 (60.0%) |
| struct F1 / W/L | 0.980 / 1.000 (n=4) | 0.779 / 0.963 (n=3) |
| sizing score /100 | **90.1** | 92.7 |
| no ans. / sized decks converge | 0 / 5 of 5 | 0 / 5 of 5 |
| median swing ratio | 1.018 (n=5) | 1.018 (n=5) |
| full_copy (upstream diagnostic), copies-zeroed | 1 (`sz004`, the upstream false positive), 70.1 | 1 (`sz004`, same artefact), 73.1 |
| dut_full_copy (adapter diagnostic) | 0 | n/a |
| adapter convention: sizing score ≥ 0.9 | 4/5 | (4/5) |

All five sizing tasks in the slice are metric-bearing, so the slice's score /100 equals its metric-bearing score. It compares to upstream's metric-bearing decomposition, not to the 17-task headline (which averages in 7 survival-only tasks).

## Tasks, prompts, grading

**Transcription (`vlm*`, 66 tasks).**
- *Input:* the upstream rendered schematic PNG, seeded as `schematic.png`, with no filename hints.
- *Prompt:* upstream `PROMPT_V1`, read verbatim from the pinned `scripts/vlm_eval.py`. A one-line header points at the image and asks for closed-book work. A one-line footer asks for the fenced netlist in `netlist.spice` and as the final reply.
- *Grader:* upstream `vlm_eval.FENCE` plus `vlm_compare.compare`, unchanged and run in the grader venv as a subprocess. That subprocess is needed because the comparator uses SIGALRM and networkx.
- *Pass and score:* `passed` = exact labelled device-net graph isomorphism, which is upstream's headline "exact iso". `score` = upstream `structural`, i.e. 0.5 device F1 + 0.5 net-signature F1. `param_acc` (W/L accuracy) is in the detail. The upstream-named row is in `upstream_metrics` (see Rubric).
- *Source of the answer:* `netlist.spice` if it parses, otherwise the final reply. Upstream grades the reply.
- *Blinded condition:* upstream's second condition, the text-blinded renders, is available with `--slice-json '{"task":"transcription","blinded":true}'`. Those task refs are suffixed `_blind`.

**Sizing (`sz*`, 17 tasks).**
- *Prompt:* upstream `PROMPT_S1`, built by upstream `parse_subckt` / `unsized_topology` / `tb_context`. It contains the sizes-stripped DUT and an excerpt of the author's testbench. A closed-book header line and a delivery footer (`sizing.spice` plus the final reply) are added.
- *Grader:* upstream `parse_sizes` → `patch_deck` → simulate both the human-sized and the agent-sized deck in the author's unmodified testbench → upstream `metrics_from_raw` / `anchor_metrics`. The per-task score is a line-for-line copy of the per-row body of `sizing_eval.cmd_score`:
  - 0 if no sizes are given;
  - 0 if the circuit is dead;
  - otherwise `min(r, 1/r)` against the human design's swing or AC gain;
  - 1 for survival-only tasks.
- *Pass and score:* upstream has no pass bit for sizing. This adapter sets `passed = score >= 0.9` (an adapter convention). The headline is upstream's mean score ×100, from `report.py`.
- *Reference simulation:* the human-sized deck is simulated once per deck hash and cached in `$EXT_BENCH_ROOT/cache/sganalog/`. If the reference does not converge, the result is a grader `error` (the harness is broken), not a model failure.

**One deliberate deviation: native ngspice.** Upstream runs ngspice 45.2 in the pinned IIC-OSIC-TOOLS container. Here ngspice-46 runs natively against sky130A from volare (open_pdks `c6d73a3`), with these adjustments:
- container PDK paths (`/foss/pdks/`, `/home/ttuser/pdk/`, `$PDK_ROOT/`) are rewritten to `$PDK_ROOT`;
- a per-run `.spiceinit` sets `ngbehavior=hsa` and `ng_nomodcheck`;
- the same limits apply: a 300 s timeout and a 100 MiB file cap.

The decks are the committed `circuits/<slug>/<stem>.cir`, which are byte-identical to upstream's `out/sim_ui/netlists/...` apart from the canary.

## $0 checks (2026-10-13)

**Oracle, gold run through this grader: 83/83 pass.**
- Transcription, ground-truth netlist as the answer: 66/66 isomorphic, W/L 1.0.
- Sizing, human sizes as the answer: 17/17 have both decks converged, score 1.0.
- Run file: `$EXT_BENCH_ROOT/runs/sganalog/20261013T191549-efd542.oracle.json`.

**Fidelity on wrong answers** (`validate_upstream.py`). This re-scores upstream's *own recorded* model responses and compares against upstream's committed per-task tables:

| check | result |
|---|---|
| transcription, claude-opus-5 / gemini-3.1-pro-preview / gpt-5 | 66/66, 66/66 and 66/66 identical (iso, structural, W/L). Iso counts 34 / 26 / 9 equal upstream's 51.5% / 39.4% / 13.6%. |
| sizing, claude-opus-5 | 17/17 within 0.01; mean 74.3 vs upstream 74.3 |
| sizing, gemini-3.1-pro-preview | 17/17 within 0.01; mean 91.3 vs 91.2 |
| sizing, gpt-5.6-sol | 16/17 within 0.01; mean 78.4 vs 78.2 |
| human-reference metrics, native vs container | all 15 recorded reference metrics match (swing to ≤0.01%, static ones to ≤1e-8 V) |

**Known sizing deviations from native vs container ngspice.**
- **`sz004`, gpt-5.6-sol's sizing:** it scores 0.998 here vs 0.957 upstream. The agent-sized deck's output swing is solver-sensitive. It moves from 0.618 to 0.662 V with ngspice options such as KLU, while the human reference is stable to 1e-11. Expect up to ±0.05 on that task for marginal sizings.
- **`sz003` / `sz009`, anchor vector:** the anchor vector name can differ from upstream when several vectors tie on swing (`sz003` is static; `sz009` has rail-to-rail inverter nodes). The score effect is ≤0.001.

## Reading slice (first paid reading)

`READING_SLICE` in `adapter.py`. Select it with `--slice-json '{"slice":"reading"}'`. All ten tasks pass gold.

**Sizing.** Only metric-bearing tasks are used. Upstream's 7 survival-only tasks are excluded because they score 1.0 for any converging answer: `sz005` and `sz014` have no anchor, and `sz000`, `sz003` and `sz006`–`sz008` are `ref_static`. `sz013` is metric-bearing upstream but is also excluded, because its anchor is a clock stimulus.

| task | class | devices | note |
|---|---|---|---|
| `sz001` | passive | 2 | inverter |
| `sz004` | opamp | 5 | solver-sensitive on marginal sizings (see above) |
| `sz002` | opamp | 7 | differential amplifier |
| `sz016` | adc | 7 | sample-and-hold |
| `sz012` | dac | 10 | R2R driver |

**Transcription.** Every task in the slice splits upstream's five strongest baselines: none is all-solved or all-failed.

| task | tier | era | GT devices |
|---|---|---|---|
| `vlm017` | trivial | 2026 | 5 |
| `vlm026` | small | 2023-24 | 7 |
| `vlm043` | small | 2025 | 10 |
| `vlm016` | small | 2026 | 14 |
| `vlm041` | medium | 2023-24 | 15 |

The estimate is $4.00 per task, so $40 for the 10-task slice. The trivial foundation smoke cost $0.37, and a simulate-and-iterate sizing loop was expected to cost several times that. The 2026-10-13 reading actually cost $0.156 to $0.241 per task (mean $0.19, $1.90 in total), with execution blocked. `est_task_usd` was left at $4.00. Over-estimating is safe under the hard cap, and recalibrating it is the owner's decision.

## First reading (2026-10-13)

ACustom on `claude-opus-5-5`, effort medium, run `reading-20261013`, $1.90 against a $40 cap. This is the **v1 read-only, audited, uncaged** column. Quote sizing and transcription **separately**. The run JSON's combined `mean_score` (0.9405) mixes the sizing score with transcription structural F1, so it is not an upstream metric. For the upstream-named readout, see "v1 reading under the upstream names" above.

| subtask | result | upstream claude-opus-5, same 5 tasks |
|---|---|---|
| sizing (5) | mean score 0.901, 4/5 at ≥0.9 (`sz002` 0.570) | 0.927, 4/5 |
| transcription (5) | 4/5 exact isomorphism, mean structural F1 0.980 (`vlm016` net-signature F1 0.8) | 3/5, F1 0.779 |

n=5 per subtask with 1 rep, on a hand-picked slice: this is a first reading, not a full-set number. The panel verdict (3 judges) was trust_with_caveats.

## Commands

```bash
source $EXT_BENCH_ROOT/env.sh && cd $AIDA_BACKEND
uv run python -m pdrl_bench.ext_common --benchmark sganalog --slice-json '{"slice":"reading"}'  # v1-style dry run, $0 (read_only)
uv run python -m pdrl_bench.ext_common --benchmark sganalog --slice-json '{"slice":"reading"}' \
    --allow-execution --benchmark-budget-usd 40 --task-ceiling-usd 1                           # v2 dry run, $0 -> show the user
uv run python -m pdrl_bench.ext_common --benchmark sganalog --oracle                            # gold, $0 (~4 min)
uv run python -m pdrl_bench.sganalog.validate_upstream --task transcription --model claude-opus-5  # $0
uv run python -m pdrl_bench.sganalog.validate_upstream --task sizing --model claude-opus-5         # $0 (~2 min)
uv run python -m pdrl_bench.sganalog.validate_upstream --task regurgitation                        # $0, no sim
uv run python -m pdrl_bench.ext_common --benchmark sganalog --slice-json '{"slice":"reading"}' --regrade --run-id <id>  # $0
uv run python -m pdrl_bench.sganalog.report --run-id <id> --baseline claude-opus-5               # upstream-named table, $0
$EXT_BENCH_PYTHON -m pytest src/pdrl_bench/sganalog/tests -p no:cacheprovider
# paid (v2 canonical: execution-enabled, caged): only with an explicit go in chat for THIS invocation.
# Smoke first (--limit 1, its own go), then the slice (fresh --run-id, its own go). Without
# --allow-execution the run is read_only (the v1 column), not a v2 reading.
(set -a; . ./.env; set +a; source $EXT_BENCH_ROOT/env.sh; cd $AIDA_BACKEND; \
 uv run python -m pdrl_bench.ext_common --benchmark sganalog --slice-json '{"slice":"reading"}' \
    --allow-execution --benchmark-budget-usd 40 --task-ceiling-usd 1 --limit 1 \
    --run-id <fresh> --confirm-spend <cap>)
```

The grader venv needs **networkx**, which the upstream comparator requires. It was installed into `$EXT_BENCH_PYTHON` with `uv pip install networkx` (3.7).

## PD-RL full method: controls and synthesized variants

`variants.py` (mixed into the adapter) serves the full method (`docs/protocol.md`, "Full method"):

- **Control features.** Category (transcription or sizing), circuit family (`FAMILY_RULES` on the design repo and schematic path; sizing: upstream's `klass`) and size (devices), so negative controls are chosen near the change.
- **Transcription variants.** The synthesizer gets an abstract family descriptor (family, tier, device count, a coarse device-type histogram, PDK models), never the source task's netlist. Its netlist is the variant's reference answer; `render.py` draws the schematic from it (grader venv, matplotlib, `_grader.py render`), labelling every device pin with its net (label-pin style, upstream's colours); the prompt is the unchanged transcription prompt. The reference is graded by upstream's comparator before use ($0 oracle), and a variant isomorphic to, or within structural F1 0.9 of, the source task's ground truth is dropped.
- **Limits.** A rendered variant uses net labels where upstream's xschem renders draw wires, so it tests reading a labelled schematic, not wire tracing; variants are development cases (expert status pending). Sizing variants are not supported (a new spec needs a new human design to score against): a sizing finding is staged with no fixture.

## Comparability notes

- **Not leaderboard-comparable.** Upstream's leaderboards are single closed-book API calls. Here the production agent runs its own system prompt, tools and memory recall (see the Rubric's protocol label). In v1 the turn was unattended without execution rights, so the agent **could not run ngspice**: every sizing answer was one-shot (2 turns, a single heredoc write), so read the v1 sizing numbers as the agent's judgement, not as agentic tuning. v2 grants execution under the sandbox (panel decision 2026-10-13), so a v2 sizing number can include in-turn simulate-and-iterate against a testbench the agent rebuilt from the excerpt.
- **Upstream's sizing set is small.** It has 17 tasks, and 7 of them are survival-only. Upstream reports opus-class refusals on sizing prompts as the largest source of variance. If the product agent refuses, the reply has no sizes and the task scores 0, exactly as upstream scores it.
