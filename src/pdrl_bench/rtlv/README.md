# RTLV: synthetic RTL-design and verification tasks (`ext:rtlv`)

A small task set written for this repository: no upstream benchmark, nothing to clone. The
tasks, their grader testbenches, reference solutions and seeded-defect RTL variants are all
under `tasks/`. Everything is graded with Icarus Verilog (`iverilog -g2012` + `vvp`) and
nothing else.

## Tasks

| Task | Kind | Tier | What the agent is asked for | How it is graded |
|------|------|------|-----------------------------|------------------|
| `rtl_uart_rx` | `rtl` | medium | implement a UART receiver (8N1, 16x oversampling, false-start rejection, framing error) from a one-page specification and a port-list skeleton | a grader testbench the agent never sees |
| `rtl_crc16_uart_tx` | `rtl` | high | implement a CRC-16/CCITT-FALSE engine feeding a UART transmitter, with a flush that appends the CRC bytes | a grader testbench the agent never sees |
| `tb_spi_master` | `tb` | medium | write a self-checking testbench for a given SPI master (mode 0) | must pass on the reference RTL and fail on 1 seeded-defect variant |
| `tb_async_fifo` | `tb` | high | write a self-checking, clock-domain-crossing aware testbench for a given asynchronous FIFO | must pass on the reference RTL and fail on 2 seeded-defect variants |

## Grading

`rtl` tasks: the agent's sources under `rtl/` are compiled with the task's grader testbench
(root module fixed with `-s`, so a stray testbench of the agent's cannot end the simulation).
Pass = exit code 0, the testbench's pass line printed, and no line with `FAIL`, `FATAL` or
`timeout`. Score 1 or 0. The design and the grader testbench share one simulation, so:

- the grader gives the testbench a fresh random key per grade (`+rtlv_key=`) and the pass line
  must carry it: a design that prints `TEST PASSED` itself does not pass;
- design sources that contain simulation control (`$finish`, `$stop`, `$fatal`), plusarg
  reads, file access, `force` / `release` or the grader testbench's module name are a scored
  failure (stage `lint`) and are never compiled. Comments are ignored.

`tb` tasks: the agent's `tb/tb_top.sv` (top module `tb_top`) is compiled against the task's own
copy of the RTL (an edited `rtl/` in the workspace is ignored) and against each seeded-defect
variant ("mutant"). It must end with exit code 0 and `TEST PASSED` on the reference, and with a
non-zero exit code and `TEST FAILED` on every mutant. A testbench that fails the reference gets
no credit for the mutants, and one that prints both marks on the reference does not pass it.
Pass = every check; score = the fraction of checks met. A testbench that reads files or runs
commands (`$fopen`, `$readmemh`, `$system`, ...) is a scored failure (stage `lint`): it is
executed by the grader. Plusargs and waveform dumps are allowed.

Every compile and simulation runs in fresh temp dirs with random names (one for the compiled
image and logs, an empty one as the simulator's working directory), removed afterwards:
nothing is written into the workspace, and no file or name tells a reference run from a
mutant run.

Both: compile and simulation have a 120 s wall-clock limit each (a testbench watchdog counts
simulated time only). A missing deliverable is a scored failure; a missing `iverilog` is a
grader error (an infra error, not a task failure).

The grade detail a failed run carries (and that the full method's jury reads as grader
evidence) is the compile log or the simulation log tail, plus, for `tb` tasks, how many
variants the testbench missed. Variants are counted, never named: the evidence does not say
what the seeded defect is.

## What the agent can and cannot see

A task's `workspace/` tree is seeded into the agent's working directory: the specification, and
the module skeleton (`rtl`) or the given RTL (`tb`). The `hidden/` tree (reference solution,
grader testbench, mutants) is read only by the grader and the $0 oracle check, after the agent
has finished, on a copy of its workspace.

Because the hidden material is committed here rather than kept in a clone under
`EXT_BENCH_ROOT`, the cage has to deny it explicitly:

- macOS (Seatbelt): any path with a `pdrl_bench` component is denied by
  `isolation.default_deny_regexes`, in every checkout; `protected_paths()` also names
  `tasks/`. The run dir and the work root are denied as well (`BareExtRunner._protected`),
  because the $0 oracle check writes the reference solutions to `<run>/oracle/`, next to the
  agent's workspace. Keep the run store itself out of reach too:
  `PDRL_EXTRA_HOME_DENIES=<runs root>` denies sibling run dirs. The whole home dir is denied by
  default as well (other checkouts, documents), except the toolchains a turn needs
  (`isolation.default_home_allows`; `PDRL_HOME_READ_ALLOW` adds a read-only path,
  `PDRL_HOME_DENY=0` switches the rule off).
- Linux (bubblewrap): the cage binds only what it allows. Not exercised for this adapter yet:
  run `python -m pdrl_loop cage-check --adapter ext:rtlv` on the VM before a paid run there.

Residual: at grading time the agent's code is executed by `vvp` on the grading host, outside
the agent's cage (the grader is not caged). The static checks above and the blind working
directory close the file and key channels found in review; they are pattern checks, not a
sandbox. A design that reaches into the grader testbench by a hierarchical name it guessed is
caught only through the testbench module name. That every mutant compiles and is killed by the
reference testbench is checked by the $0 oracle check at the start of every run (a task whose
reference does not score 1.0 never enters a split) and by the adapter tests.

## Provenance

The four tasks are a clean-room conversion of synthetic cases from an internal evaluation
pack: the task statements and specifications were rewritten as plain engineering requests, and
every reference to internal tooling was removed. The RTL, testbenches and mutants are
synthetic (written for that pack, no third-party source). No results of any other agent on
these tasks are published here.

## Commands ($0)

```bash
python -m pytest src/pdrl_bench/rtlv/tests                 # needs iverilog on PATH (else the grading tests skip)
bash scripts/run_env.sh run --adapter ext:rtlv --config screen_claude --cap-usd 0 --fake-model \
  --runs-root "$HOME/pdrl-runs/_dryrun"                     # fake agent, real grader
bash scripts/run_env.sh run --adapter ext:rtlv --config screen_claude --screen-k 5 --cap-usd 10 --dry-run
```

The bare driver needs the neutral tools venv (`$EXT_BENCH_ROOT/venv_tools`: numpy, scipy,
matplotlib, pandas, no pip) even though these tasks do not use Python.
