# RTLLM v2 adapter (ARtl)

Adapter for [RTLLM](https://github.com/hkust-zhiyao/RTLLM) (Lu et al., ASP-DAC 2024; v2 = OpenLLM-RTL, ICCAD 2024): 50 natural-language RTL design specs, each with a testbench and a designer reference. It runs through the external-benchmark leg (`benchmarks.ext_common`: gate, runner and `ProductWorkspaceDriver`). Rules are in [`/ext-bench`](../../../.claude/skills/ext-bench/SKILL.md).

**This directory holds code only.** Specs, testbenches, data files and reference RTL stay in the upstream clone at `$EXT_BENCH_ROOT/src/rtllm` (outside the repo). They never go into a KB, team memory or the golden set.

## Pin and license

| | |
|---|---|
| Upstream | https://github.com/hkust-zhiyao/RTLLM |
| Pinned commit | `51ed553d0ffd32797a1a0a13e051656bf302c81f` ("v2.1", 2026-08-16) |
| License @ pin | **MIT**. It is the repo's only license file and covers code and data (specs, testbenches, references). The repo has no separate data terms and no non-commercial wording. |

The LICENSE at the pin reads "MIT License / Copyright (c) 2024 Nora Lu". It begins "Permission is hereby granted, free of charge, to any person obtaining a copy…" and grants rights to "use, copy, modify, merge, publish, distribute, sublicense, and/or sell". `preflight()` re-reads and re-classifies it on every gate invocation.

v2.1 is the upstream maintenance release of RTLLM 2.0. It has the same 50 designs, with corrected descriptions and testbenches for radix2_div, sequence_detector, LFSR, barrel_shifter, freq_divby*, serial2parallel, alu and signal_generator. The v2.0 tag is `41b26896`.

## Rubric (upstream metric -> our computation -> deviations)

Sources read at the pin: `README.md`, `auto_run.py`, the per-design `makefile`s, and the RTLLM-2.0 paper (Liu et al., ICCAD 2024, §2.3.2 and §5.1). The RTLLM paper (ASP-DAC 2024) reports on v1.0 only, as the upstream README notes.

**What upstream reports.**

- **Three goals**: syntax, functionality and design quality (PPA after Design Compiler synthesis). A design counts as successful when it meets both syntax and functionality.
- **Paper headline**: "Syntax-VCS (%)" and "Func (%)". A design counts if *any of 5 trials* passes, which the ICCAD paper calls "pass@5". For each model it reports the best of temperatures {0.2, 0.5, 0.8}. The ICCAD Table 5 numbers are on RTLLM v1.1, not on 2.0 or 2.1. No paper reports a headline on v2.x. The v2 pass@1 figures in [external_benchmarks.md](../../../docs/eval/external_benchmarks.md) are third-party (VeriPrefer).
- **Script (`auto_run.py`)**: grades every sample folder `t1..tn` and prints two kinds of number.
  - `syntax pass@1` and `func pass@1`, from `cal_atk`. Each design contributes `1 - C(n-c,k)/C(n,k)`, and the terms are averaged.
  - `total_syntax_success: x/50` and `total_func_success: x/50`. These count designs with at least one success out of n, so with n = 5 they are the paper's any-of-5 count.
- **Per-sample rule**:
  - syntax success means `simv` exists after `vcs -sverilog +v2k -timescale=1ns/1ns <design>.v testbench.v`;
  - functional success means `make sim` finished within the 8 s watchdog and stdout contains `Pass` or `pass`.
- **Feedback or retries**: none. The script grades whatever files sit in `t1..tn`. The workflow (README §3) explicitly allows extra prompt techniques (𝒱 = 𝓕(𝓛𝓟)) and even human effort (ℍ(𝓕(𝓛𝓟))) before grading, and the v1 paper proposes "self-planning". The published baseline rows themselves are single LLM calls with no tool execution.

| Upstream metric (upstream name) | Our adapter | Deviation and reason |
|---|---|---|
| per-sample `syntax_success` | `detail.upstream_metrics.syntax_success` (0/1): the simulator executable exists after the compile (upstream's existence test, not the exit status, which is kept as `compile_returncode`) | Icarus 13 `-g2012` instead of VCS, because there is no VCS licence. Three designs are graded on Verilator (see below). Not cross-checked against VCS. The paper's prose says "synthesized into netlist", but its table column is "Syntax-VCS" and the script uses VCS compile, which we follow. |
| per-sample `func_success` | `detail.upstream_metrics.func_success` (0/1) = the verdict. The sim must finish within **8 s** (`UPSTREAM_SIM_TIMEOUT_S`, upstream's watchdog) and stdout must contain `Pass` or `pass` | Different simulator, as above. The process is killed only at `RTLLM_SIM_TIMEOUT_S` (60 s). A pass that took between 8 and 60 s shows only as the diagnostic `func_success_extended_timeout`, because Icarus can be slower than VCS. The slowest reference sim takes 0.29 s. |
| `syntax pass@1`, `func pass@1` (cal_atk) | `upstream_summary(results)["syntax_pass@1" / "func_pass@1"]`: the same per-design estimator, averaged over the designs | `cal_atk` appends an extra 0 term, so it divides by N+1. That under-reads by 2% on all 50 designs and by 9% on our 10-design slice. We headline the unbiased mean and report the script's printed value as `auto_run_printed`. |
| audit-invalid attempts | `upstream_summary` counts each one as a failed sample (syntax 0, func 0) **in the denominator** (`n_invalid_counted_as_fail`). This matches the runner's `pass_rate`. Turns stopped by the wall clock or the spend ceiling are graded on what they left and reported as `n_stopped_turns` / `n_stopped_turns_func_pass` | Upstream has no audit. Until the 2026-10-14 panel, invalid attempts were dropped, which shrank N and inflated the rate. |
| `total_syntax_success`, `total_func_success` (any of n) | `upstream_summary(...)["total_*_success"]` ("x/N") | With reps = 1 this equals pass@1. It is the paper's pass@5 headline only when reps ≥ 5 (`paper_headline_pass@5_available`). |
| paper "pass@5", best of 3 temperatures | not produced | We run n = 1 at the product's own sampling (Opus 5.5, effort medium). There are no temperature sweeps, and reps = 5 would cost five times as much. |
| design quality (PPA after DC synthesis; WNS, power, area against the reference) | not produced | No Design Compiler. A yosys proxy would not be the upstream metric. |
| task set (`auto_run.py` `design_name`, 50) | the same 50 designs (a test checks this) | The reading uses a 10-design slice (below), so it is not the full-benchmark denominator. |
| candidate file `<sample_dir>/<design>.v` | only `<design>.v` at the workspace root is graded. Same-named files deeper in the tree are listed as `nested_candidates` and never graded | none (aligned 2026-10-13; earlier the adapter accepted the shallowest nested match) |

**Execution-enabled agent turns compared with upstream (label the reading accordingly).**

- **What one sample is.** Each sample is one product chat turn by ARtl. Inside that turn the agent may self-iterate: it can write its own testbench and run Icarus or Verilator on it (v2, execution-enabled). It can never see the upstream testbench, data files or reference, and no grader result is ever fed back. Upstream defines no feedback rounds, so every self-iteration falls under upstream's "additional prompt techniques 𝓟" (an agentic 𝓕). That is permitted by the benchmark's workflow, but it is not the single-call baselines' setting.
- **Labels.** Report the number as **"RTLLM v2.1 func pass@1 (n=1, agentic: one ARtl turn, self-verification allowed, hidden testbench; Icarus-adapted grading)"** and give syntax pass@1 next to it.
  - The v1 reading's column is "v1 read-only, audited, uncaged". There the agent could not execute anything, so it is closer to a single call plus product context.
  - The v2 reading's column is "v2 execution-enabled, isolated".
- **What not to say.** Never call it pass@5 or compare it as like-for-like with the paper rows.

**Regrade of v1 under this rubric ($0, 2026-10-13).**

- `20261013-reading-r1` was regraded with the aligned grader: 8 s verdict bound, fixed candidate path, upstream syntax rule.
- No verdict changed. Every slice sim ran in 0.01 s and every candidate was at the root.
- Upstream-named results: `syntax_pass@1` 0.9, `func_pass@1` 0.9 (9/10); `auto_run_printed` 0.818 / 0.818; `total_syntax_success` 9/10, `total_func_success` 9/10.
- The miss, `adder_pipe_64bit`, fails syntax under Icarus (hidden parameter name, see below).
- These figures are stored as `upstream_metrics` in the run JSON. The file from before the regrade is kept beside it as `*.pre-rubric-regrade.bak.json`.

## Task, prompt, starter files

- **Tasks.** There is one task per design folder that has a `makefile` under `Arithmetic/`, `Memory/`, `Control/` and `Miscellaneous/`: 50 in total. The ref is the folder name. The category is `<class>/<subclass>`, as in `File_list.md`.
- **Prompt.** It is `design_description.txt` verbatim, followed by one harness line: write the code to `<design>.v` at the workspace root as a single self-contained file, which will be compiled with a separate testbench under the named simulator. Upstream compiles exactly `${TEST_DESIGN}.v testbench.v`, so the filename is part of the contract.
- **Starter files.** None. The testbench, data files (`*.txt` / `*.dat` expected outputs), makefile and `verified_*.v` are never shown to or seeded for the agent. A test checks this for all 50 tasks.

## Grader (upstream semantics, native tools)

Upstream grading is `auto_run.py` plus the per-design `makefile`:

1. `vcs -sverilog +v2k -timescale=1ns/1ns <design>.v testbench.v`. A `simv` must be produced. This is *syntax success*.
2. `./simv > output.txt` with an 8 s wall clock. *Functional success* requires that the sim finished and that `"Pass" in output or "pass" in output`.

Every grade carries both bits under upstream's names in `detail.upstream_metrics` (`syntax_success`, `func_success`, `n_samples`). The run-level metrics come from `upstream_summary(payload["results"])` (see Rubric).

We have no VCS, so the adapter adapts this to Icarus. The pass rule is the same, but the simulator is different, and nobody has compared outcomes with VCS. Simulator-semantics edge cases (event ordering, error versus warning on elaboration, X handling) can grade differently. The adaptation:

- **Simulator.** Icarus Verilog 13 `iverilog -g2012` with `+timescale+1ns/1ns`. That is the default timescale before any `` `timescale``, the same thing VCS `-timescale` sets. Compile order is the same.
- **Run.** `vvp -n` runs in a grade dir (`<workspace>/_rtllm_grade/`) holding the testbench and its data files. Stdout is the `output.txt`.
- **Pass rule.** The same bare substring rule. Syntax success means the executable exists, as upstream checks it.
- **Wall clock.** The verdict uses upstream's 8 s. The process is killed at `RTLLM_SIM_TIMEOUT_S` (default 60 s), and that headroom feeds only the diagnostic `func_success_extended_timeout`. The longest reference sim takes 0.29 s.
- **Candidate file.** Only `<design>.v` at the workspace root is graded, the fixed path upstream uses.
- **Grade cage (panel, 2026-10-14).** Grading runs after the agent's cage is gone, in the harness process. Without a cage, a candidate that `` `include``s an upstream reference under `$EXT_BENCH_ROOT/src` would read it with the harness's rights. A test shows that such a candidate passes when uncaged. So compile, sim and the strict recheck now run under `sandbox-exec`:
  - it denies all of `$EXT_BENCH_ROOT`, the home credential and transcript dirs, and the repo's benchmark code;
  - it re-allows only the grade dir (the candidate plus the copied testbench and its data, which is upstream's sim dir);
  - it denies the network.

  `detail.grade_caged` records whether the cage applied. It is false only where `sandbox-exec` is missing. `detail.design_includes` and `detail.design_file_io` flag file-reaching constructs, for transparency.
- **Symlinked candidate.** A `<design>.v` that is a symlink, or that resolves outside the workspace, is refused rather than followed. It counts as a failed sample (`detail.candidate_rejected`).

### Deviations, each needed for the designer reference to pass

| Design | What | Why |
|---|---|---|
| `radix2_div` | graded with **Verilator 5 `--binary --timing`** | The testbench drives stimulus on the same posedge the DUT samples (a race). Under Icarus's event order the reference fails 3/8; under Verilator it passes. Upstream's VCS passes it. |
| `clkgenerator` | Verilator | The testbench samples `clk` at the same `#5` at which the DUT toggles it. Icarus fails the reference 20/20. |
| `ring_counter` | Verilator | The testbench initialises an unpacked array with a bare `{...}`, and Icarus 13 hits an internal elaboration error. |
| `freq_divbyeven` | testbench copy patched: the instance named `checker` becomes `checker_inst` | `checker` is an SV keyword under `-g2012`, and VCS accepted it. The patch has no effect on semantics, and the upstream file is untouched. |
| oracle only | `module verified_<x>` is renamed to the spec's module name | Upstream reference files name their top `verified_<x>` (e.g. `verified_accu`), while the spec and testbench use `<x>`. The agent is graded on the spec's name. |

Verilator is 2-state (X becomes 0), so on those three designs a candidate that relies on X behaviour may grade differently than under VCS or Icarus. None of the three is in the reading slice.

### Weak upstream testbenches (graded as upstream, flagged)

A $0 negative control used yosys to strip every gold design down to constant-0 outputs. Those stubs **pass** on `ring_counter`, `edge_detect` and `square_wave`, because their testbenches print the pass banner regardless of their own checks. This is an upstream defect, and grading stays faithful. `detail.weak_upstream_testbench` marks these tasks, and `detail.output_mentions_failure` flags any output that also contains fail/error. All three are kept out of the reading slice. `detail.design_prints_pass` flags a candidate that itself `$display`s "pass", which would game the substring rule.

### X-blind upstream testbenches (graded as upstream, flagged)

The constant-0 control above does not catch a design whose outputs float. A second $0 sweep (judge panel, 2026-10-13) graded a ports-only, empty-body stub of every design whose header could be extracted (37 of 50). The stub **passes** on `comparator_3bit`, `comparator_4bit` and `sequence_detector`, as well as `ring_counter` and `square_wave` (already weak). Their checks test the output with `if (!out)` / `if (out)`, which an X or Z value never trips. VCS is 4-state too, so upstream behaves the same and grading stays faithful. `detail.x_blind_upstream_testbench` marks these tasks. A pass on one of them counts as evidence only after a strict 4-state recheck (`!==` comparisons). `sequence_detector` is in the reading slice, so the grader also runs a strict copy of its testbench, diagnostic only, and records the result as `detail.strict_4state_recheck`. The reading-r1 pass holds under the strict recheck (the $0 regrade on 2026-10-13 records it in the run file), while the empty-body stub fails it 3 of 3.

### Hidden interface in the spec (graded as upstream, flagged)

The `adder_pipe_64bit` testbench overrides a module parameter by name, and `design_description.txt` never gives that name. A design that follows the spec but picks a different parameter name fails elaboration under Icarus. Whether VCS treats an unknown named parameter override as an error or as a warning has not been checked. The grade stays FAIL, faithful to upstream, and `detail.upstream_hidden_interface` records the mismatch.

## $0 oracle (2026-10-13)

The designer reference passes on **50/50** tasks: run `20261013T191758-c55751.oracle.json`, 47 on Icarus and 3 on Verilator. The rerun under the aligned rubric, `20261013T231603-960f29.oracle.json`, also scores 50/50, with `func_pass@1` 1.0 and `auto_run_printed` 0.980. Under the grade cage, `v2-oracle-caged-20261014.oracle.json` still scores 50/50, including the 3 Verilator designs. The $0 regrade of `20261013-reading-r1` under the cage changed no verdict (9/10). The first run, before the fixes above, scored 20/50:

- 26 failures were the `verified_` top-module naming;
- 2 were testbench races;
- 1 was an Icarus elaboration bug;
- 1 was the `checker` keyword.

The constant-0 negative control fails on 45 of the 48 tasks it could build; yosys could not process float_multi or synchronizer. The 2 that did not fail are listed above.

## Reading slice (10 designs, all gold-passing, all on Icarus, constant-0 control fails; `sequence_detector` is X-blind, see above)

| Design | Class / subclass |
|---|---|
| `adder_pipe_64bit` | Arithmetic / Adder (pipelined) |
| `multi_booth_8bit` | Arithmetic / Multiplier (sequential Booth) |
| `div_16bit` | Arithmetic / Divider |
| `asyn_fifo` | Memory / FIFO (dual-clock) |
| `LIFObuffer` | Memory / LIFO |
| `sequence_detector` | Control / FSM |
| `up_down_counter` | Control / Counter |
| `freq_divbyfrac` | Misc / Frequency divider |
| `traffic_light` | Misc / Others |
| `alu` | Misc / RISC-V |

Select the slice with `--slice-json '{"slice": "reading"}'`. Other selectors are `--task-refs a,b`, `--limit N` and `{"categories": ["Memory"]}`.

## Commands

```bash
source $EXT_BENCH_ROOT/env.sh && cd $AIDA_BACKEND
uv run python -m pdrl_bench.ext_common --benchmark rtllm --oracle --concurrency 4          # $0
uv run python -m pdrl_bench.ext_common --benchmark rtllm --slice-json '{"slice":"reading"}' # dry run, $0
# paid: only after an explicit go in chat for THIS invocation (est $2.50/task, $25 for the slice)
$EXT_BENCH_PYTHON -m pytest src/pdrl_bench/rtllm/tests -q      # 17 tests
```

Upstream-named metrics for a run ($0):

```bash
$EXT_BENCH_PYTHON -c "import json,sys; from pdrl_bench.rtllm.adapter import upstream_summary as u; \
print(json.dumps(u(json.load(open(sys.argv[1]))['results']), indent=1))" $EXT_BENCH_ROOT/runs/rtllm/<run_id>.json
```
