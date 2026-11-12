# VerilogEval v2 (spec-to-rtl) — external benchmark adapter

Runs NVIDIA's VerilogEval v2 **spec-to-rtl** task through the production **ARtl**
agent on the real product chat path, graded with the upstream Icarus testbench
semantics. Rules, spend gate and commands: [`/ext-bench`](../../../.claude/skills/ext-bench/SKILL.md);
registry: [`docs/eval/external_benchmarks.md`](../../../docs/eval/external_benchmarks.md).

No benchmark content lives in this directory. Problem specs, testbenches and
reference solutions are read at run time from the pinned clone under
`$EXT_BENCH_ROOT/src/verilogeval` and must never be copied into the repo, a KB
or team memory.

## Upstream pin and license

| | |
|---|---|
| Upstream | https://github.com/NVlabs/verilog-eval |
| Pinned commit | `c498220d0a52248f8e3fdffe279075215bde2da6` (main, 2025-02-07, "Fixing small typo in sv-generate reporting") |
| Dataset | `dataset_spec-to-rtl/` — 156 problems (`problems.txt`), each `<id>_prompt.txt` / `<id>_test.sv` / `<id>_ref.sv` |
| License @ pin | **MIT**. `LICENSE` reads "MIT License — Copyright (c) 2023-2024 NVIDIA Research Projects" followed by the standard MIT permission grant ("Permission is hereby granted, free of charge, …"), plus the MIT license of the bundled OpenAI human-eval code. The scripts carry `SPDX-License-Identifier: MIT`. There is no separate data license: the dataset is covered by the repository's MIT `LICENSE`. GitHub shows NOASSERTION only because the file has two concatenated MIT notices. Commercial use is allowed. |

The gate re-checks the license on every invocation (`preflight` → `classify_license`).

## Rubric (upstream metric -> this adapter -> deviations)

Sources read at the pin: `README.md`, `Makefile.in`, `configure.ac`,
`scripts/sv-generate`, `scripts/sv-iv-analyze`, `count_failures.py`,
`pass_rate_to_csv.py`, and the paper (Pinckney et al., "Revisiting VerilogEval",
arXiv 2408.11053, Table 2 and the failure analysis).

**What upstream reports**

- **Headline: `pass@1` on spec-to-rtl, 156 problems,** with the unbiased estimator
  `1 - C(n-c, k) / C(n, k)` at k=1, which is the mean over problems of `c/n`. It is
  reported at two settings: low temperature (n=1, T=0.0, top_p=0.01) and high
  temperature (n=20, T=0.8, top_p=0.95). The paper uses T=0.8; `configure.ac`
  defaults to T=0.85. Pass@10 is no longer reported.
- **Table 2** has 0-shot and 1-shot columns. Upstream's defaults are `--examples=0`
  and no `--rules`.
- **`summary.txt`** prints `pass_rate`: the mean over problems of
  `int(npass/nsamples*100)`, so each problem's percent is truncated to an integer.
  It also prints `avg_gini_simpson_idx` (outcome diversity per problem, where an R
  sample's outcome is its mismatch count) and token and cost totals.
- **`summary.csv`** has one row per problem: `problem, npass, nsamples,
  pass_rate, code per sample`.
- **Failure classes** come from `count_failures.py`: `.` No Mismatches, `S` Syntax
  Error, `e` Explicit Cast Required, `0` Sized Numeric Constant Error, `n` No
  Sensitivities Warning, `w` Declared as Wire, `m` Unknown Module Type, `p` Unable
  to Bind Wire/Reg, `c` Unable to Bind Wire/Reg `clk`, `C` Compiler error, `T`
  Timeout, `r` Async reset found, `R` Runtime error. The paper groups them into
  compile-time and runtime (r, R, T).
- **Feedback/retries: none.** Upstream is "single query and response". The only
  retry in `sv-generate` repeats a failed *API call* up to 10 times; it never
  feeds a compile or simulation result back. Responses are capped at
  `max_tokens=1024`.
- **Per-category pass rates:** none. VerilogEval reports one pass@1 over all 156
  problems plus the failure-class counts.

**How this adapter computes it**

| Upstream name | Where it is in our output | How |
|---|---|---|
| per-sample `passfail` code | `extra.grade_detail.passfail` and `extra.grade_detail.upstream_metrics.passfail` | Port of `analyze_result` on the compile+sim log of the upstream command (see Grader). |
| `pass@1` per problem (n=1) | `extra.grade_detail.upstream_metrics["pass@1"]` (also `npass`, `nsamples`, `pass_rate`, `failure_reason`, `failure_stage`) | 1.0 iff `passfail == "."`. |
| `pass_rate` (`summary.txt`) | `upstream_metrics.pass_rate` in the run JSON (`python -m pdrl_bench.verilogeval.upstream_metrics <run.json> --write`) | Mean over problems of the int-truncated per-problem percent, as upstream computes it. |
| `pass@1` (paper) | `upstream_metrics["pass@1"]` | Mean over problems of `c/n`. Equal to `pass_rate/100` at n=1. |
| `avg_gini_simpson_idx` | `upstream_metrics.avg_gini_simpson_idx` | Same formula, with an R sample keyed by its mismatch count. Always 0 at n=1. |
| `summary.csv` rows | `upstream_metrics.rows` | `problem, npass, nsamples, pass_rate, codes`. |
| failure counts | `upstream_metrics.failure_counts` (+ `compile_time_failures`, `runtime_failures`) | `count_failures.py` names. |

The runner's own `pass_rate` (`n_passed/n_scored`) leaves unscored tasks out of
the denominator. The upstream-named summary keeps every planned sample in it
(see deviation 6), so quote the `upstream_metrics` numbers under upstream names.

**Deviations, with the reason for each**

1. **One agent turn, not one LLM call.** Each sample is one ARtl product chat
   turn: production system prompt, tools, many model calls, no `max_tokens=1024`
   cap. This is the point of the measurement, the product rather than the bare
   model. Read it as **agentic pass@1** and keep it in its own column.
2. **Sampling is not controlled.** The product runs `claude-opus-5-5` at effort
   medium with its default sampling. That matches neither upstream setting
   (T=0/n=1 or T=0.8/n=20). We run n=1 per problem. With `--reps R`, the summary
   computes upstream's per-problem `c/n` over the R reps.
3. **Self-iteration inside the turn (execution-enabled runs).** Upstream allows
   zero feedback rounds. In an execution-enabled run the agent may compile and
   simulate its own design, and its own testbenches, inside the same turn before
   it finishes. It never sees upstream's `_test.sv`/`_ref.sv` (prompt hygiene,
   plus the v2 isolation profile), and the grader runs once after the turn ends.
   There is no grader feedback and no second attempt. The reading must carry the
   label **"agentic pass@1 (n=1, one ARtl turn, self-verified with tools, no
   grader feedback)"** plus the execution mode. `upstream_metrics.protocol_label`
   builds this from the `bash_execution_allowed` value the driver recorded for
   each attempt. It says "MIXED" if attempts differ, and "not recorded" for v1,
   which predates the field and is documented as read-only. It also names the
   isolation state per attempt: "isolated" only when the driver recorded the
   cage as applied (`extra.isolation.applied`) and the transcript audit ran
   (`extra.audit.audited`); otherwise "uncaged", "MIXED isolation" or
   "isolation not recorded" (v1), so "isolated" is never assumed. Column names:
   **"v1 read-only, audited, uncaged"** and **"v2 execution-enabled,
   isolated"**. Neither is like-for-like with Table 2.
4. **Prompt.** We keep the spec verbatim, 0-shot with no rules, and replace
   `[BEGIN]/[DONE]` with a file deliverable plus two hints (`iverilog -g2012`, no
   testbench). See "Agent-facing prompt" below.
5. **Sample source.** Upstream extracts the sample from a chat response. We grade
   `TopModule.sv` from the workspace, or any `.sv`/`.v` file that defines
   `TopModule`. Only when no file exists do we use upstream's extraction on the
   final answer. That fallback now writes **the exact file `sv-generate` would
   write**: the leading blank line, the extracted lines, and upstream's trailing
   `// VERILOG-EVAL: ...` comment when there are no markers. It is compiled even
   when it holds no `module TopModule`, so the failure code (S, m, ...) is
   upstream's. *Fixed 2026-10-13:* before, an answer whose extracted text lacked
   the literal `module TopModule` was failed as `?` without compiling. That
   bypassed upstream's code taxonomy and failed a sample such as
   `module  TopModule` (two spaces), which upstream passes. Tests:
   `test_answer_sample_graded_like_upstream_even_without_literal_module_topmodule`
   and `test_missing_file_falls_back_to_answer_then_fails`. No v1 attempt used
   the answer path (all 10 graded `workspace:TopModule.sv`), so no v1 verdict
   changed.
6. **Unscored and invalid samples.** A planned sample with no scored attempt
   (driver or grader error) is code `?`, upstream's `ResultRecord` default, and
   counts as not passed in the upstream-named summary. The same holds for an
   attempt the transcript audit marks invalid (`extra.invalid` or
   `extra.audit.invalid`). Upstream has no such case, because its generation step
   either completes or aborts `make`.
7. **Slice.** The 10-problem reading slice is not the 156-problem set, and n=10
   has a wide CI. The full set includes 4 problems that upstream's own gold fails
   (`GOLD_FAILS_UPSTREAM`). Report those inside the denominator, as upstream
   does, and also show the count excluding them as a diagnostic
   (`gold_defect_problems_in_set`).
8. **Grader execution details:** relative paths, a Python-enforced timeout, and a
   120 s compile limit. They cannot flip a normal verdict; see Grader.

**$0 regrade, 2026-10-13.** `reading-r1` was regraded with the grader above.
A backup is at `runs/verilogeval/reading-r1.pre-rubric-regrade.json`. All 10
verdicts and codes are unchanged: 6/10, `pass_rate = 60.00`, `pass@1 = 0.6`,
failures `e` x3 (compile-time) and `R` x1 (runtime). The summary is stored
under `upstream_metrics` in that run JSON. The full oracle
(`oracle-full-rubric`) is still 152/156, with the same four gold defects
(T, C, T, T).

## Agent-facing prompt

`Task.prompt` = the upstream `<id>_prompt.txt` text, verbatim (`.strip()`, the same
way `scripts/sv-generate` inserts it), followed by one fixed deliverable paragraph.
That paragraph asks for `TopModule` in `TopModule.sv` at the project root, says to
keep the port names and widths as specified, says the file must compile with
`iverilog -g2012`, and says to put no testbench in it.
This replaces upstream's chat-only response format (`Enclose your code with
[BEGIN] and [DONE]`), which does not fit an agent that writes files.
Upstream defaults are kept: no in-context examples (`--examples=0`) and no `--rules`
suffix. No starter files are seeded. The prompt and the seeded workspace carry no
testbench, `RefModule` or golden outputs; the test
`test_prompt_is_verbatim_spec_and_leaks_no_grader_material` checks the prompt for
all 156 problems. The testbench and reference are copied only into the *graded
copy* of the workspace (`_verilogeval_grade/`) after the agent's turn ends.

**This is prompt/workspace hygiene, not filesystem isolation.** The agent's live
workspace sits under `$EXT_BENCH_ROOT/workspaces/`, beside the upstream clone
(`src/verilogeval`, which holds every `_ref.sv`/`_test.sv`) and earlier graded
copies (`runs/verilogeval/<run>/*/workspace/_verilogeval_grade/`). On macOS the
agent CLI runs without the Landlock sandbox, the native Read tool is not
path-confined, and the unattended Bash guard restricts execution and writes, not
reads (`cat`/`grep` of an absolute path outside the workspace is allowed). Every
scored run must therefore be cleared by reading the agent transcripts
(`~/.claude/projects/<slug of $EXT_BENCH_ROOT>-workspaces-eval-extbench-prob*/`)
for any access to `src/`, `runs/`, `_ref.sv`, `_test.sv` or `RefModule`.

## Grader (upstream semantics)

The grader reproduces `Makefile.in` together with `scripts/sv-iv-analyze`:

1. **Candidate:** `TopModule.sv` from the workspace. If it is missing, any `.sv`/`.v` file that defines `module TopModule` is used. If there is none, the sample is the exact file upstream's `sv-generate` would write from the final chat answer (`[BEGIN]`/`[DONE]`, else the first fenced block, else bare text up to `endmodule`, plus upstream's framing lines). It is compiled even if it defines no `TopModule`. The source used is recorded as `sample_source`; `sample_defines_TopModule` is recorded as well.
2. **Compile:** `iverilog -Wall -Winfloop -Wno-timescale -g2012 -s tb -o <bin> <sample>.sv <id>_test.sv <id>_ref.sv`, with the same flags and file order as upstream.
3. **Simulate:** run `vvp <bin>` with a 30 s wall-clock limit (upstream `timeout 30`). `TIMEOUT` is appended when the limit is hit.
4. **Classify:** the combined log goes through a port of `analyze_result`. The codes are S, e, 0, n, w, m, c, p, C, T, r and R. **Pass = `.`**: no compile-error marker, and a `Mismatches: 0 in N samples` line. This is the same criterion upstream uses for pass@1.

**Icarus version: v12 is required.** Upstream's README states "iverilog v13
(development release) is not supported". Measured here, iverilog 13.0 rejects the
testbenches' forward reference to `tb_mismatch` in `$dumpvars`, and **all 156
golds fail** with it. The adapter therefore uses iverilog **12.0**, built from
`steveicarus/iverilog` tag `v12_0` (`4fd5291632232fbe1ba49b2c26bb6b2bf1c6c9cf`)
into `$EXT_BENCH_ROOT/tools/iverilog12`. The build needed one macOS-only patch,
`#include <mach-o/dyld.h>` in `driver/main.c`, which does not change semantics.
The adapter refuses to grade (a grader `error`, not a fail) unless the binary
reports major version 12.

Execution details that differ from upstream's Makefile but cannot turn a fail into
a pass (or the reverse) for a normal candidate: compile and simulation run with
file names relative to the grade directory, so the log, which the classifier
substring-matches for `error`/`TIMEOUT`, never contains the run path;
stdout and stderr are merged in order, like upstream's `&>`; the simulation timeout is
enforced by Python rather than `timeout 30`; and a compile that takes more than
120 s is a grader error (unscored), where upstream has no compile limit. To point it at another build, set
`VERILOGEVAL_IVERILOG_BIN=<dir with iverilog and vvp>`.

Rebuild recipe:

```bash
cd $EXT_BENCH_ROOT/tools && git clone https://github.com/steveicarus/iverilog.git iverilog-src
cd iverilog-src && git checkout v12_0
# macOS: add  #ifdef __APPLE__ / #include <mach-o/dyld.h> / #endif  after the includes in driver/main.c
PATH=/opt/homebrew/opt/bison/bin:/opt/homebrew/opt/flex/bin:$PATH \
  sh ./autoconf.sh && ./configure --prefix=$EXT_BENCH_ROOT/tools/iverilog12 && make -j8 && make install
```

## $0 oracle check (2026-10-13)

`--oracle` grades each `<id>_ref.sv` with `RefModule` renamed to `TopModule`.

| Set | Gold pass |
|---|---|
| Full (156) | **152 / 156** |
| Reading slice (10) | **10 / 10** |

The 4 gold failures come from defects in the upstream dataset at the pin, not from
this harness. Upstream's own grader fails them the same way, so no candidate can
pass them. They stay in the full set so scores stay comparable with upstream, and
they are listed in `GOLD_FAILS_UPSTREAM`:

- **`Prob082_lfsr32`, `Prob141_count_clock` and `Prob156_review2015_fancytimer`:** the stimulus runs 200k cycles (2,000,000 ps). The testbench's own watchdog prints `TIMEOUT` at `#1000000` even though `Mismatches: 0`, and `sv-iv-analyze` classifies that as T.
- **`Prob099_m2014_q6c`:** the prompt and the reference declare outputs `Y1`/`Y3`, but the testbench binds `Y2`/`Y4`, so elaboration fails.

## Reading slice (10 problems)

The slice takes the problems at 1-based positions 8, 24, 40, … 152 of `problems.txt`
(every 16th problem). It covers combinational logic, counters, muxed flip-flops and
FSMs, and all ten pass the gold check. Select it with `--slice-json '{"slice":"reading"}'`.

`Prob008_m2014_q4h`, `Prob024_hadd`, `Prob040_count10`, `Prob056_ece241_2013_q7`,
`Prob072_thermostat`, `Prob088_ece241_2014_q5b`, `Prob104_mt2015_muxdff`,
`Prob120_fsm3s`, `Prob136_m2014_q6`, `Prob152_lemmings3`

## Commands

```bash
source $EXT_BENCH_ROOT/env.sh && cd $AIDA_BACKEND
uv run python -m pdrl_bench.ext_common --benchmark verilogeval --oracle                       # $0, all 156
uv run python -m pdrl_bench.ext_common --benchmark verilogeval --slice-json '{"slice":"reading"}'   # dry run, $0
uv run python -m pdrl_bench.ext_common --benchmark verilogeval --slice-json '{"slice":"reading"}' --regrade --run-id <id>   # $0
uv run python -m pdrl_bench.verilogeval.upstream_metrics $EXT_BENCH_ROOT/runs/verilogeval/<id>.json --write   # $0, upstream-named summary
# paid: only with an explicit go in chat, hard cap
(set -a; . ./.env; set +a; source $EXT_BENCH_ROOT/env.sh; \
 uv run python -m pdrl_bench.ext_common --benchmark verilogeval --slice-json '{"slice":"reading"}' \
   --concurrency 1 --confirm-spend <cap_usd>)
$EXT_BENCH_PYTHON -m pytest src/pdrl_bench/verilogeval/tests
```

The dry run for the reading slice shows ARtl, `claude-opus-5-5`, effort medium,
10 task-runs at an estimated $2.00 each, **$20.00 in total**.

## Caveats

- **pass@1 only, agentic:** each task gets one agent turn (n=1). Upstream reports pass@1 at n=1 (T=0) and at n=20 (T=0.8, top_p 0.95) from single LLM calls, so the numbers are not directly comparable. See Rubric, deviations 1 to 3.
- **Execution mode.** v1 (`reading-r1`) ran with the unattended Bash guard blocking `iverilog`, so the agent never compiled. All 8 of its compile/simulate attempts were blocked, and the three `e` (explicit-cast) failures are exactly what one compile would have caught. Report it as **"v1 read-only, audited, uncaged"**. Per the v2 panel decision (2026-10-13), the canonical reading is execution-enabled under the `sandbox-exec` isolation profile: **"v2 execution-enabled, isolated"**. The two columns also differ in isolation, so the comparison is not controlled for execution alone.
- **Prompt delta:** besides replacing `[BEGIN]/[DONE]`, the deliverable paragraph tells the agent the file must compile with `iverilog -g2012` and must hold no testbench. Upstream gives neither hint. The agent also gets the production ARtl system prompt instead of upstream's one-line system message and `Question:`/`Answer:` framing.
- **Contamination and network:** VerilogEval is public, and isolation fixes access, not memorisation. WebSearch/WebFetch are denied per turn. v1 recorded `network_via_bash_possible=true` statically. v2 must record the network exposure the driver actually applied (shared harness work, not this adapter). Clear every run from its transcripts (see the isolation note above).
- **Toolchain:** the grader requires Icarus v12. In v1 the agent's PATH had iverilog 13, so its self-checks, where any were possible, used a different compiler from the grader. A design that compiles under 13 almost always compiles under 12, but the two versions can differ on language features (v13 rejects all 156 upstream testbenches). For v2 the panel requires `$EXT_BENCH_ROOT/tools/iverilog12` to be readable inside the sandbox. Record which iverilog the agent invoked when reading its self-checks.
