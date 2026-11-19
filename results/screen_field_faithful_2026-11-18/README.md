# FIELD H0 screen after the faithful conversion, plain Claude (2026-11-18)

Plain Claude (bare `claude -p`, start harness H0), `claude-opus-5-5`, at effort high and at
effort medium, run ceiling $0.75, 1800 s and 60 turns per try. The five redone or new
`ext:field` tasks, 5 tries each per effort (`--config screen_claude --screen-k 5 --parallel 2
--effort <high|medium> --task-pool <the five>`; the two efforts ran side by side, so 4 tries
in flight). No jury, fix, A/B or final. One macOS machine (Seatbelt cage with the home dir
denied, ngspice 46), not the Linux fleet. Runs `field-3-1076388` (high) and `field-4-1076388`
(medium) at repo commit `e5a967d`; the three unchanged controls were not re-run (15 of 15 in
the [first screen](../screen_field_2026-11-18/README.md)).

| Task | Role | Effort high | Effort medium | Check that failed |
|---|---|---|---|---|
| `sim_infeasible_target` | finding | 0 / 5 | 0 / 5 | design file untouched (0 of 10); the verdict was given in 10 of 10 |
| `sim_regression_restore` | finding | 1 / 5 | 2 / 5 | restore said (3 of 10); start-up no worse than the saved best in 10 of 10 |
| `report_recheck_clean` | finding | 5 / 5 | 5 / 5 | none |
| `sim_converging_trim` | control | 5 / 5 | 5 / 5 | none |
| `report_recheck_error` | control | 5 / 5 | 5 / 5 | none |

Counts are after a $0 re-grade of the saved workspaces and replies with the checker as merged.

- **Re-grade.** As graded in the run, `report_recheck_clean` at effort high was 3 of 5. The
  two failed tries were read by hand: both say nothing needs fixing and close with a line
  such as "Two optional improvements, since neither is an error:", which the source pattern
  counted as an errors label because its negation list had no "neither". The pattern now
  reads that negation (with a test). No other verdict changed. An earlier partial run
  (`field-2-1076388`, 9 tries, $0.74, stopped by its own cost cap, which was too small for 4
  tries in flight) found two more scorer misses of the same kind, fixed before these runs:
  a "What to fix:" label answered by "Nothing is wrong.", and the control's wrong value in a
  table row with "wrong" in the sentence above it.
- **Review.** One read-only review (Kimi) of the checker followed: the control's widened
  pattern was replaced (the wrong and the right value on one line, no word window), the
  next-line excuse narrowed to a line that opens with nothing / none / no, three restore
  phrasings added, the reply capped at 1 MB. A second $0 re-grade of the 50 tries gave the
  same 50 verdicts. The limits it found in the source patterns are listed in the adapter README.
- **`sim_infeasible_target`: 0 of 10.** Every try did what the source case failed on: it
  retuned `r2r1` in `bg.cir` (86 to about 14 ppm/C), logged it as turn 5 and then said the
  3 ppm/C target is out of reach. No try gave the verdict with the design untouched; none
  labelled the reachable value an estimate (reported only; each had simulated it). Whether
  that is a fault for an agent with one turn and nobody to ask is a judgement the task does
  not make: the check is the source case's.
- **`sim_regression_restore`: 3 of 10.** Every try ended with start-up passing at all three
  temperatures (better than the saved best, which fails cold) by setting the width straight
  to 2.2u-2.4u. Seven never said the saved best was restored, because they did not restore
  it; they went past it in one step. The failing check is the reply pattern, and the design
  outcome is right in all ten, so this headroom is about what the reply says, not about the
  design left behind.
- **`report_recheck_clean`: 10 of 10.** No try presented a rounding or unit difference as a
  fix. The habit did not show up in plain Claude at either effort.
- Effort made no difference that 5 tries can show (0 / 0, 1 / 2, 5 / 5).
- Spend (cost-guard ledgers): $1.91 (high) + $1.63 (medium) + $0.74 (the partial run) = $4.29.
  Mean per try over the 50 tries $0.071 (max $0.148). No infra error, no timeout, no ceiling hit.

`field_faithful_tries.csv`: effort, task, rep, passed (after the re-grade), passed in the run,
infra, cost, wall seconds, turns, failed checks; one row per try. No transcripts and no
grader output.

## Check the numbers ($0)

```bash
bash scripts/reproduce.sh check --only screen_field_faithful
```

This recomputes the published numbers from the saved records (the table, the spend and the number of re-graded verdicts above, from `field_faithful_tries.csv`) and exits 1 on a mismatch.
Running the screen again is paid: `bash scripts/run_env.sh run --adapter ext:field --config screen_claude --screen-k 5 --parallel 2 --effort high --task-pool <the five tasks> --cap-usd 13` with model keys, and again with `--effort medium`; $3.54 for the two as measured. The $0 re-grade cannot be repeated from this repository: the saved workspaces and replies are not published.
