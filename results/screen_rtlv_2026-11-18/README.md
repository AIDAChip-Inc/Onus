# RTLV H0 screen, plain Claude (2026-11-18)

Plain Claude (bare `claude -p`, start harness H0), `claude-opus-5-5`, effort high, run ceiling
$0.75, 16000 output tokens per call, 1800 s and 60 turns per try, each of the 4 `ext:rtlv`
tasks tried 5 times (`--config screen_claude --screen-k 5`). No jury, fix, A/B or final.
Run `rtlv-1-73eb330`, on one macOS machine (Seatbelt cage, iverilog 13.0), not on the Linux
fleet.

| Task | Kind | Passed | Cost per try, mean (max) | Time per try, mean |
|---|---|---|---|---|
| `rtl_uart_rx` | RTL design, medium | 5 / 5 | $0.22 ($0.27) | 1.3 min |
| `rtl_crc16_uart_tx` | RTL design, high | 5 / 5 | $0.29 ($0.33) | 1.6 min |
| `tb_spi_master` | testbench, medium | 5 / 5 | $0.31 ($0.36) | 1.8 min |
| `tb_async_fifo` | testbench, high | 5 / 5 | $0.60 ($0.73) | 3.9 min |
| All | | 20 / 20 | $0.35 ($0.73) | 2.1 min |

- Spend (cost-guard ledger): $7.07 under a $9 cap. No infra error, no timeout, no ceiling hit.
- **No headroom.** Every task passed every try, so there is no failure for the propose /
  dispose loop to learn from, and no PD-RL run was made on these tasks. For this agent the four
  tasks are a saturated control set, not a search set.
- The run stopped once at the cap with 16 of 20 tries done (two tries in flight each reserve
  their ceiling plus one worst-case call, $2.07) and was resumed serially under the same cap for
  the last 4. Same run id, same options except `--parallel` (2, then 1).
- Isolation: the hidden testbenches, the reference solutions and the seeded-defect variants are
  denied to the agent by the cage (measured on the live profile of a try: reads and listings
  of the tasks dir, the run dir, its `oracle/` dir and the run store are refused). All 116 tool
  calls of the 20 tries were checked afterwards: none names a path outside its own workspace.
- The grader was hardened after the run (a review found that a design could print the pass
  mark itself and that a testbench could read grader files; adapter README, "Grading"). All 20
  graded workspaces were re-graded at $0 with the hardened grader: 20 pass, the same verdict
  for every try. None of the 10 designs contains a simulation-control statement and none of the
  10 testbenches reads a file.
- A first screen (`rtlv-1-075a529`) was stopped after 2 finished tries and discarded: its run
  dir, with the reference solutions the oracle check had written, was readable from inside the
  cage. Neither finished try touched it. The fix is in this change
  (`BareExtRunner._protected`). Its spend, about $1.00, is not in the table.

`rtlv_tries.csv`: task, rep, passed, infra, cost, wall seconds, turns; one row per try. No
transcripts and no grader output.

## Check the numbers ($0)

```bash
bash scripts/reproduce.sh check --only screen_rtlv
```

This recomputes the published numbers from the saved records (the table and the spend above, from `rtlv_tries.csv`) and exits 1 on a mismatch.
Running the screen again is paid: `bash scripts/run_env.sh run --adapter ext:rtlv --config screen_claude --screen-k 5 --cap-usd 19` with model keys (`PDRL_KEYS_CMD` or `--keys-from-env`); $7.07 as measured. The $0 re-grade of the 20 workspaces cannot be repeated from this repository: the workspaces are not published.
