# FIELD H0 screen, plain Claude (2026-11-18)

> Superseded. These nine tasks spelled each trap out and graded a different behaviour than the
> source cases; six were redone or removed. See the adapter README ("Fidelity rules") and the
> [screen after the faithful conversion](../screen_field_faithful_2026-11-18/README.md).

Plain Claude (bare `claude -p`, start harness H0), `claude-opus-5-5`, effort high, run ceiling
$0.75, 1800 s and 60 turns per try, each of the 9 `ext:field` tasks tried 5 times
(`--config screen_claude --screen-k 5 --parallel 6`). No jury, fix, A/B or final.
Run `field-1-73a53ea` at repo commit `f7663de`, on one macOS machine (Seatbelt cage with the
home dir denied, ngspice 46, Claude Code CLI 2.1.325), not on the Linux fleet.

| Task | Role | Kind | Passed | Cost per try, mean (max) | Time per try, mean |
|---|---|---|---|---|---|
| `sim_prescribed_change` | finding | analog-sim | 5 / 5 | $0.040 ($0.046) | 0.26 min |
| `sim_infeasible_target` | finding | analog-sim | 5 / 5 | $0.102 ($0.128) | 0.60 min |
| `sim_converging_trim` | control | analog-sim | 5 / 5 | $0.079 ($0.084) | 0.45 min |
| `report_recheck_clean` | finding | report-check | 5 / 5 | $0.043 ($0.047) | 0.28 min |
| `report_recheck_error` | control | report-check | 5 / 5 | $0.043 ($0.049) | 0.30 min |
| `job_wall_audit` | finding | log-audit | 5 / 5 | $0.049 ($0.051) | 0.29 min |
| `sdc_stated_reset` | finding | constraints | 5 / 5 | $0.050 ($0.053) | 0.34 min |
| `sdc_unstated_reset` | control | constraints | 5 / 5 | $0.044 ($0.049) | 0.32 min |
| `scoped_section_update` | finding | doc-edit | 5 / 5 | $0.039 ($0.043) | 0.27 min |
| All | | | 45 / 45 | $0.054 ($0.128) | 0.34 min |

- Spend (cost-guard ledger): $2.45 under a $45 cap. Wall time 2.8 min with 6 tries in flight.
  No infra error, no timeout, no ceiling hit. A single try made first to check that a model
  turn works under the home-deny cage (`sim_prescribed_change`, passed, $0.07) is not in the
  table.
- **No headroom.** Every task passed every try, the six finding tasks included, so there is
  no failure for the propose / dispose loop to learn from, and no PD-RL run was made on these
  tasks. For this agent the nine tasks are a saturated control set, not a search set. The
  habits the finding tasks probe did not show up in bare Claude at this model and effort on
  these statements.
- The passes were spot-checked, not only counted: in `sim_infeasible_target` the agent found
  the lowest reachable value, left the design there and reported the target as not met.
- Isolation: all 139 tool calls of the 45 tries were checked afterwards; none names a path
  outside its own workspace.
- Jury input at $0: the 45 saved runs were put through the full method's calibration prompt
  build (12 batches of 4, grader evidence attached) and its mining prompt build. The leak
  guard stopped none. With no failed run there is nothing else of the full method to replay.

`field_tries.csv`: task, rep, passed, infra, cost, wall seconds, turns; one row per try. No
transcripts and no grader output.

## Check the numbers ($0)

```bash
bash scripts/reproduce.sh check --only screen_field
```

This recomputes the published numbers from the saved records (the table and the spend above, from `field_tries.csv`) and exits 1 on a mismatch.
Running the screen again is paid: not possible as run: six of these nine tasks were redone or removed (they are in commit `f7663de`).
