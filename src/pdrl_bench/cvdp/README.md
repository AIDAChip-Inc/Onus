# CVDP adapter (ext-bench leg, ARtl)

NVIDIA **CVDP** (Comprehensive Verilog Design Problems) run through the production
ARtl agent under the ext-bench spend gate. Rules: [`/ext-bench`](../../../.claude/skills/ext-bench/SKILL.md).
Registry: [`docs/eval/external_benchmarks.md`](../../../docs/eval/external_benchmarks.md).

**No CVDP content lives in this repo.** The harness repo and the dataset JSONL are
fetched at the pinned revisions into `$EXT_BENCH_ROOT/src/{cvdp,cvdp_dataset}`;
this directory holds loader/grader code, pins and aggregate numbers only.

## Pins

| What | Pin |
|---|---|
| Harness repo `NVlabs/cvdp_benchmark` | `8e894cf74414ab1eaea1e2b4e80a02f123df07b6` (2026-06-08) |
| Dataset `nvidia/cvdp-benchmark-dataset` (HF) | revision `5b807d945f6a99aa645f7e43a64a2115e281b4bf` (2026-07-21) |
| Task file | `cvdp_v1.1.0_nonagentic_code_generation_no_commercial.jsonl`, sha256 `cbcd8129…8411857` (checked on every load) |
| Simulator stack | Icarus Verilog 13, cocotb **2.0.1**, pytest **8.3.2** in `$EXT_BENCH_ROOT/venv_cvdp` (the upstream `docker/requirements.in` pins) |

The founder approved downloading the CVDP dataset in chat on 2026-10-13 for this
first reading.

## Licence (re-read at the pins, 2026-10-13)

- **Harness code:** `LICENSE` is the Apache License, Version 2.0. `NOTICE` says
  `example_dataset/` is CC BY 4.0 (non-code) and Apache-2.0 (code), Copyright
  2025 NVIDIA.
- **Dataset:** `LICENSE` has two parts. "Dataset Non-Code" is CC BY 4.0, quoted
  as allowing use "for any purpose, even commercially". "Dataset Code" is
  Apache License 2.0.
- **Dataset NOTICE:**
  - Some families contain derivative code under MIT, Apache-2.0 or BSD-2-Clause
    (spelled "BSD-2-Claude"). The heavy bundles, which are not used here, also
    include BSD-3-Clause and SHL-0.51.
  - `cvdp_copilot_vga_controller` and `cvdp_copilot_32_bit_Brent_Kung_PP_adder`
    are "License not specified". The loader **excludes** them: 4 rows of the
    302.

Verdict: commercially usable with attribution (`classify_license`: code Apache-2.0,
dataset CC-BY-4.0). **Attribution is required on every surface that shows CVDP results:**

> CVDP: Pinckney et al., "Comprehensive Verilog Design Problems (CVDP)", arXiv:2506.14074;
> dataset `nvidia/cvdp-benchmark-dataset` (CC BY 4.0), v1.1.0, HF rev `5b807d9`; harness
> `NVlabs/cvdp_benchmark` (Apache-2.0) @ `8e894cf`. Derivative code licences per the dataset NOTICE.

## What the agent sees

The prompt follows upstream's non-agentic structure (`src/dataset_processor.py`,
`src/model_helpers.py`):

1. the upstream folder-structure preamble and category guidance sentence (verbatim);
2. the paths of the input-context files, which are seeded into the workspace
   (cid002 / cid003 tasks have none, so their partial code or spec is in the
   prompt itself);
3. `Provide me one answer for this request:` plus the datapoint prompt
   **verbatim**;
4. one delivery line: write the full file to `<output path>`.

That line replaces upstream's "plain text … saved directly to `<file>`", because
our agent writes files rather than replying with raw text.

The harness (`docker-compose.yml`, `src/.env`, `src/test_*.py`, `harness_library.py`)
and any reference are never seeded or quoted. `tests/` checks this.

## Rubric (upstream metric -> our computation -> deviations)

Read at the pins on 2026-10-13: the paper (arXiv:2506.14074, §Evaluation and
Table 2), `README_NON_AGENTIC.md`, `src/repository.py` (`obj_harness`,
`log_docker`), `src/report.py`, `run_samples.py` and `run_reporter.py`.

### What upstream reports

- **Headline: pass@1, estimated over n = 5 samples per datapoint.** The paper
  reports "a pass@1 with n=5 samples as the pass rate". Decoding is the API
  default temperature/top-p, except Llama 3.1 (T = 0.2, top-p = 0.7).
  `run_reporter.py` computes it per problem as `1 - (1 - c/n)^k` (c passing
  samples of n). At k = 1 that is `c/n`, which equals the unbiased Chen et al.
  estimator. A category's value is the mean over its problems.
- **Per category.** Table 2, "Non-Agentic Code Generation Problems: Pass Rates
  Across Categories and Models", has one column per category plus Overall.
  Overall is pooled over datapoints, not the mean of the columns: for Claude 3.7
  Sonnet the column mean is 34.25 %, but Overall is 33.56 %. The paper's cid02
  and cid03 columns (transcribed 2026-10-13): Claude 3.7 Sonnet 34 / 48, GPT 4.1
  37 / 44, o4-mini 35 / 47, Claude 3.5 Haiku 28 / 40.
- **Single-run report** (`report.py`), per category and difficulty:
  - `Passed Problems` / `Total Problems` / `Passed Problems (%)`;
  - `Passed Tests` / `Total Tests` / `Passed Tests (%)`;
  - a pooled row across categories.
- **Test.** One service of the datapoint's harness `docker-compose.yml`. Its
  result is the service's exit code (`log_docker`: `result = returncode`), and
  it passes iff that is 0. A test is **not** a single cocotb case.
- **Problem.** A problem passes iff every test passes (`all_tests_pass`). cid002
  and cid003 are binary categories, with no BLEU or LLM-judge scores.
- **Retries and feedback.** None. The non-agentic workflow is one model call per
  sample. `LLM_RETRY_COUNT` (default 3) re-asks only when the API call fails or
  its JSON cannot be parsed; harness results are never fed back to the model.
  Upstream's agentic mode (a Docker agent with the `cvdp-sim` tools and network)
  lets an agent iterate freely within one run. Harness and golden access there
  are opt-in (`--force-agentic-include-harness` / `-golden`, off by default).
  The paper did not run that mode: agentic datapoints were "converted to
  Non-Agentic format", and cid02 is non-agentic only.

### Our computation

`metrics.py` holds the upstream-named metrics. Every grade carries
`Grade.detail["upstream"]` (persisted as `extra.grade_detail.upstream`) with these fields:

| Field | Upstream name |
|---|---|
| `problem_passed` | problem counted in `Passed Problems`; always equal to `Grade.passed` |
| `passed_tests` / `total_tests` | `Passed Tests` / `Total Tests`, one per compose service |
| `category` / `difficulty` | `cidNNN` / easy, medium, hard |
| `known_upstream_defect` | ours: set only for the defective datapoint below |

`upstream_report(attempts)` (CLI: `python -m pdrl_bench.cvdp.metrics <run.json>`)
aggregates the latest scored attempt per (task, rep), the same selection as the
runner, into upstream's report shape:

- per-category × difficulty rows, a pooled `by_difficulty` and `overall`;
- `pass@1 = 1 - (1 - c/n)^1` per problem with n = the reps actually run, plus `Pass@1 (%)`;
- an `excluding_known_upstream_defects` row **next to** the raw one.

**Pass rule: identical to upstream; no change was needed.** Both rules pass a
problem iff every service exits 0, and a harness that produced no service result
is never a pass. An attempt with no candidate file gets `Passed Tests = 0` and
`Total Tests` = the service count. Upstream would run every service on the
missing file, and each would fail.

### Deviations (each with its reason)

| Deviation | Reason | Effect |
|---|---|---|
| **1 sample per datapoint, not n = 5** | spend cap; the founder authorised one rep | our pass@1 is a single Bernoulli draw per problem, so the variance is far higher than the paper's |
| **Agent, not one model call** | the product under test is the ARtl agent: many turns, file tools, and in the execution-enabled arm its own compile/simulate loop | not comparable to Table 2 (see the label below) |
| **Delivery line replaces "plain text … saved to `<file>`"** | the agent writes files | if no file is written, upstream's own parse rule grades the answer |
| **Hand-picked 6-task slice of the v1.1.0 no-commercial file** (paper: v1.0 pool, all categories) | cost; native runnability; proxy-oracle selection | per-category n is 2 (cid002) and 4 (cid003), and the slice is not a random sample |
| **Native macOS grader, not the `cvdp-sim` container** | no Docker daemon on the run host | same tool versions; the full list is under Grader |
| **Defect-excluded count reported** | the harness contradicts its prompt (below) | shown only next to the raw upstream count, never in its place |
| **Model and decoding**: claude-opus-5-5, effort medium, product defaults | product fidelity (the panel's rule) | — |

### Feedback/retry semantics and the label a reading must carry

Upstream non-agentic CVDP allows **no** feedback rounds. Our execution-enabled
arm (the canonical arm per the v2 panel, Q3) lets the agent **self-iterate
within its single turn**. It may write its own testbench and run
iverilog/cocotb on it any number of times. It never sees the hidden harness,
its result or any gold, and nothing is fed back between turns or samples. So
this is one sample of an agentic solver, not k attempts and not pass@k with
feedback. It is closest to upstream's agentic mode without harness access, but
run on non-agentic datapoints.

The read-only arm (v1 arm 1) cannot execute, so it is closer to a single
upstream call. It is still multi-turn with file tools.

Every surface that shows a CVDP number must carry `metrics.READING_LABEL`, the
CVDP attribution and the column label:

- "v1 read-only, audited, uncaged";
- "v2 execution-enabled, isolated".

Report it as "upstream-graded problem pass rate (pass@1, n = 1)" and never as
"pass@1 comparable to CVDP Table 2".

## Grader (native, upstream semantics)

`harness.py` rebuilds upstream's issue directory (`src/repository.py`) in the same
order:

1. the input context;
2. the candidate output files;
3. the harness files, last, so a candidate can never overwrite a test.

It then runs each `docker-compose.yml` service's own command with its own
`env_file`, natively. The container paths `/code/…`, `/src` and `/rundir/…` are
rewritten to the issue dir; no test logic changes.

- **Pass rule:** identical to upstream `obj_harness`. The task passes iff every
  service exits 0 (pytest exit code). The per-service timeout is 600 s
  (upstream `DOCKER_TIMEOUT`).
- **Candidate lookup:** the grader uses `<workspace>/<output path>` first, then
  a file with the same basename anywhere in the workspace (a product-workspace
  adaptation with no upstream counterpart; not exercised on the 2026-10-13
  reading, where every graded file was at the exact path). If no file was
  written, it applies upstream's single-file rule
  (`ModelHelpers.parse_model_response`): the **first** fenced code block of the
  final answer, else the whole stripped answer text, is the file. The detail
  records which source was graded (`<answer code block>` / `<answer text>`).

**Known divergences from upstream execution** (judge panel 2026-10-13; none
changed a verdict on the reading slice):

- native macOS processes instead of the Linux `nvidia/cvdp-sim` container: same
  tool versions, but not proven bit-identical behaviour;
- the service env is a scrubbed host env (`HOME`, `USER`, `LANG`, `TMPDIR`,
  `PATH` with the grader venv first) plus the compose `env_file`/`environment`;
  upstream's container env, XDG-cache setup and read-only `/src` mount are not
  reproduced, and only simple compose `command`/`environment` forms are parsed;
- the 600 s timeout covers the service process only (upstream's also covers
  container start-up/teardown); timeouts kill the process group (rc 124);
- upstream's default 200 MB directory-size kill (`dir_monitor.py`) is not
  implemented; the reading workspaces were under 0.2 MiB.
- **Natively runnable:** a service qualifies only if it uses the stock simulator
  image (`__OSS_SIM_IMAGE__`, or a `build:` whose Dockerfile is only `FROM
  __OSS_SIM_IMAGE__`), adds no extra volumes and installs nothing at run time.
  Everything else (custom synth/lint images, `pip install` at run time) is
  excluded rather than approximated.
- **Excluded tasks:**
  - In cid002/003, 7 tasks fail the native check.
  - All of cid007 (lint/QoR, yosys/verilator custom images) is out of scope.

**Why not Docker:** there is no Docker daemon on the run host, and the upstream
image (`nvidia/cvdp-sim`) is only a build of Icarus 13, yosys 0.40, Verilator
5.038, cocotb 2.0.1 and pytest 8.3.2. The native path uses the same Icarus major
version and the same Python pins.

## $0 oracle

**The public dataset ships no reference solutions:** `output.context` is empty in
every v1.0.x and v1.1.0 file. So:

| Oracle | Command (`--oracle`, from `$AIDA_BACKEND`) | Result |
|---|---|---|
| Upstream gold examples (`example_dataset/*no_commercial_with_solutions`: `cvdp_copilot_lfsr_0001` non-agentic, `cvdp_agentic_fixed_arbiter_0001` agentic) | `--slice-json '{"set":"example"}'` | **2/2 pass** |
| **Proxy gold:** a later datapoint of the same family often ships the earlier design as its input context. All 85 (task, donor) pairs over the 159 eligible cid002/cid003 tasks. | `--slice-json '{"set":"proxy"}'` | **54/85 pairs; 43/54 tasks have ≥1 passing donor** |
| Proxy gold on the reading slice | `--slice-json '{"set":"proxy","task_refs":[…6 ids…]}'` | **13/14 pairs; 6/6 tasks pass** (only `gcd_0045`, a cid007 lint variant, fails) |
| Negative control: empty RTL on 10 candidates, plus the tests | — | 10/10 fail |

**Proxy failures are donor mismatches, not harness faults.** Every one of the 31
failing pairs has a donor that cannot be a correct design for the task:

- a cid016 donor, which is deliberately buggy;
- a cid004 donor, which is pre-modification RTL for a different spec;
- a cid007 donor, which is a lint/QoR variant.

Every failing harness ran pytest to completion; none had an infrastructure
error.

## Reading slice (6, non-agentic, no-commercial, natively runnable)

All 6 are NVIDIA-original families (CC BY 4.0 + Apache-2.0), single output file,
Icarus + cocotb only, and each passes on at least one same-family proxy gold.

| id | category | difficulty |
|---|---|---|
| `cvdp_copilot_fsm_seq_detector_0001` | cid003 spec→RTL | easy |
| `cvdp_copilot_gcd_0001` | cid003 spec→RTL | easy |
| `cvdp_copilot_apb_gpio_0001` | cid003 spec→RTL | medium |
| `cvdp_copilot_sync_serial_communication_0001` | cid003 spec→RTL | medium |
| `cvdp_copilot_binary_to_BCD_0001` | cid002 completion | easy |
| `cvdp_copilot_fan_controller_0001` | cid002 completion | medium |

**Selection caveat:** the slice was chosen from tasks whose harness passes a
proxy gold, so it is not a random sample, and a proxy pass does not prove the
prompt is consistent with the harness (see the known defect below).

### Known upstream defect: `cvdp_copilot_sync_serial_communication_0001`

The harness `src/.env` sets `TOPLEVEL = sync_serial_communication_tx_rx`, but the
datapoint prompt names only `sync_serial_communication_top` (the output file is
`rtl/sync_serial_communication_top.sv`). A prompt-faithful answer fails
`iverilog -s` on all 20 tests. The proxy gold passes only because the later donor
already uses the harness name. The score is kept **as upstream grades it** (fail).
Report it separately, and replace it in future slices.

## First reading (2026-10-13, ARtl, claude-opus-5-5, effort medium, 1 rep)

| Arm | Bash | Upstream-graded | Cost (persisted rows) |
|---|---|---|---|
| `reading-20261013` | unattended, read-only (no simulators) | **3/6** | $1.864139 |
| `reading-exec-20261013` | `--allow-execution` (closer to an attended chat) | **3/6** | $1.538841 |

- Combined spend is $3.402980, against a $30 cap.
- Both arms pass and fail the same tasks:
  - **Pass:** gcd, binary_to_BCD, fan_controller.
  - **Fail:** fsm_seq_detector (Icarus 13 rejects an enum ternary without a cast; upstream's image pins the same Icarus), apb_gpio (functional mismatch, 5/10 cocotb cases) and sync_serial (the defect above).
- **$0 rename diagnostic** (`runs/cvdp/diag_sync_serial_rename/summary.json`): the agent's own RTL was regraded with only the top-module name changed to the harness TOPLEVEL.
  - Arm 1 hangs the testbench (rc 124 at 600 s).
  - Arm 2 **passes 20/20**.
  - So arm 2's only sync_serial failure is the upstream naming defect.
  - This is diagnostic only, not a score. Defect-excluded, both arms are 3/5.
- **$0 regrade** after aligning the answer fallback with upstream: unchanged at 3/6 and 3/6 (`runs/cvdp/regrade-20261013-panel/summary.json`).
- **$0 regrade with upstream-named metrics** (rubric alignment, 2026-10-13; pass
  rule unchanged): verdicts unchanged in both arms. In upstream report terms,
  per arm:
  - cid002: `Passed Problems` 2/2 (easy 1/1, medium 1/1);
  - cid003: 1/4 (easy 1/2, medium 0/2);
  - overall: 3/6 problems and `Passed Tests` 3/6, with one compose service per task;
  - excluding the known defect: 3/5.

  Source: `runs/cvdp/regrade-20261013-rubric/summary.json`. The v1 run JSONs were not modified.
- **Judge panel** (Claude, Kimi K3, GPT-6 Astra): unanimous `trust_with_caveats`.
- **Canonical arm:** not decided here. The founder decides.
- **Not comparable** to the paper's non-agentic pass@1: n=6, 1 rep, an agentic product workspace and a proxy-selected slice.

## Commands

```bash
source $EXT_BENCH_ROOT/env.sh && cd $AIDA_BACKEND
uv run python -m pdrl_bench.ext_common --benchmark cvdp                       # dry run ($0): the 6-task slice, $3/task, $18 total
uv run python -m pdrl_bench.ext_common --benchmark cvdp --oracle --slice-json '{"set":"example"}'
uv run python -m pdrl_bench.ext_common --benchmark cvdp --oracle --slice-json '{"set":"proxy"}' --concurrency 4
uv run python -m pdrl_bench.ext_common --benchmark cvdp --slice-json '{"set":"all"}'   # dry run over all 159 eligible
uv run python -m pdrl_bench.cvdp.metrics $EXT_BENCH_ROOT/runs/cvdp/<run_id>.json   # upstream-named report ($0)
# tests ($0; data-dependent tests skip when the pinned files are absent)
$EXT_BENCH_PYTHON -m pytest src/pdrl_bench/cvdp/tests
```

Paid runs follow the gate (`--confirm-spend <cap>`, explicit go per invocation).

## Caveats

- **Grader stack:**
  - Native macOS execution differs from the upstream Linux container (same tool
    versions, different OS).
  - `cocotbext-pcie` from upstream's requirements is not installed, and no
    eligible task needs it.
- **Prompt delivery:**
  - The agent works in a full product workspace (chip scaffold, tools, many
    turns). Upstream non-agentic mode is a single LLM call, so scores are not
    directly comparable to the paper's non-agentic pass@1.
  - Some harnesses parametrize with `random`, so a verdict can vary between
    regrades, as it does upstream.
- **Per-task estimate:** $3.00, conservative. The smoke task cost $0.37, and CVDP
  specs run 3–8 kB.
