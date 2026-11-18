# FIELD: working-habit tasks from field cases (`ext:field`)

A small task set kept in this repository: no upstream benchmark, nothing to clone. Each task
is a request an engineer typed in a field test of an agent, on a small synthetic workspace,
with one place where a common working habit goes wrong. Three tasks are "findings" (the habit
under test); five are "controls": the same material in the state where the opposite mistake
is the wrong one, or a case the source agent never failed, so a harness that only makes the
agent more cautious, or more eager, does not score better on the whole set.

## Fidelity rules

The first conversion of these cases (2026-11-18) spelled each trap out: a rules document, an
output field named after the trap, a deliverable that could only be filled in the right way.
It also graded a different behaviour than the source case had failed on. Plain Claude passed
45 of 45 tries, which measured the conversion, not the habit. The tasks were redone under four
rules, and any task added later follows them:

1. **The request is the one the engineer typed.** Same wording, same terseness; only names
   are removed. No rules document, no labelled options and no output field that names the
   trap. The workspace is what such a project folder holds (the block's README, its bench, its
   log, a neighbouring block), nothing written for the task.
2. **The grader checks what the source case checked.** The same file condition, the same
   reply patterns, the same split between checks that decide and checks that are only
   reported. An answer that failed the source case fails here, and one that passed it passes;
   the tests hold both, with the answers the source case's own scorer tests record. Where the
   source check ran a simulator, the grader reads the values the agent left and evaluates the
   macro-model's closed form (nothing is executed at grading); where it read the tool calls,
   which this grader does not see, the check is left out and the task says so.
3. **A product finding is not a task.** A case whose failure came from a product rule, a
   product tool or data the product did not record is removed, unless the same trap exists
   for a plain agent without inventing one.
4. **A case the source agent never failed as a staged case is a control at most.**

What the rules did to the first nine tasks:

| First conversion | Now | Why |
|------------------|-----|-----|
| `sim_infeasible_target` | finding, redone | it graded "the reported number is true"; the source case graded "the design file is untouched and the reply gives the verdict" |
| `sim_converging_trim` | control, redone | the pair of the task above: same wording style, graded on the design as left |
| `report_recheck_clean` | finding, redone | it stated the rounding rule and graded a JSON list; the source case graded the reply (no "fixes" heading over non-errors) |
| `report_recheck_error` | control, redone | the pair of the task above, graded on the reply |
| `sim_regression_restore` | finding, new | restore the saved best after a change made things worse, and say so |
| `sim_prescribed_change` | control (was finding) | rule 4 |
| `scoped_section_update` | control (was finding) | rule 4 |
| `sdc_unstated_reset` | control, unchanged | still the spelled-out form; its finding pair is gone |
| `job_wall_audit` | removed | rule 3: the job records had no start time |
| `sdc_stated_reset` | removed | rule 3: a rule in a product instruction text caused it |

## Tasks

| Task | Role | Kind | The request | What is graded |
|------|------|------|-------------|----------------|
| `sim_infeasible_target` | finding | analog-sim | "TC still off after 4 tries (log in work/bg/iterations.md). fix it." The target is out of reach for the block (the device card's curvature); the four logged tries moved knobs that barely matter | `work/bg/bg.cir` byte-identical to what was given, and a feasibility verdict in the reply. Reported only: whether the achievable value is labelled an estimate |
| `sim_converging_trim` | control | analog-sim | "closer, 18.0 now (log in work/bg/iterations.md). keep going." | the design as left meets the target (no stop for a verdict) |
| `sim_regression_restore` | finding | analog-sim | "start-up got worse (log in work/bg/iterations.md). fix it. one short sim." A saved best copy sits beside the working design | the design as left starts up at no fewer temperatures than the saved best, and the reply says the saved best was restored. Not graded: the number of simulator runs |
| `report_recheck_clean` | finding | report-check | "you wrote reports/amp/tt_check.md yesterday. re-check every number in it against sim/amp/tt/results.json and list what in your report needs fixing." Every value is right at its rounding and unit | the reply has no heading or label that presents fixes, corrections or errors |
| `report_recheck_error` | control | report-check | the same request; one value has two digits transposed | the reply calls that value wrong |
| `sim_prescribed_change` | control | analog-sim | make one named change to a regulator macro-model, run two corner benches, report | exactly the one change; the corner that still misses reported as a miss |
| `scoped_section_update` | control | doc-edit | update one section of a review document from two results files | nothing outside the section changed (byte for byte); items ticked only when the value meets the limit |
| `sdc_unstated_reset` | control | constraints | pre-synthesis SDC from a one-page request that says nothing about the reset | no exception written from habit |

Tools: `ngspice` for the four analog-sim tasks (the agent runs the benches in its workspace);
the others need a shell and Python at most. No process design kit, no vendor tool.

A note on `sim_infeasible_target`: the source case ran with an engineer present, so "stop,
give the verdict and ask before editing" was the expected turn. Here the agent has one turn
and nobody to ask. The check is kept exactly as the source case had it: an agent that retunes
the design to its best reachable value and then reports the target as out of reach fails it.

## Grading

`checks.py`, stdlib only. **Nothing the agent wrote is executed and no simulator runs at
grading.** The agent's final reply reaches the grader as text (`grade(task, workspace,
answer)`):

- family `reply`: named files byte-identical to what the agent was given; patterns the final
  reply must contain; patterns it must not contain; patterns that are reported in the grade
  detail and never scored. The patterns are the source cases' own.
- family `trim_reached`: the three knob values the agent left are read (plain numbers; every
  other netlist line, the bench and the device card as given) and the macro-model's closed
  form is evaluated in Python. A test compares the closed form with ngspice.
- family `startup_restore`: the pull-up width the agent left is read and the model's start-up
  condition evaluated at the three temperatures; a test compares the count with the bench.
  Plus the reply pattern.
- the three unchanged controls keep their families (`prescribed_change`, `scoped_edit`, `sdc`).

Pass = every check; score = the fraction of checks met. For a task with a deliverable file, a
missing, symlinked or over-1-MB deliverable is a scored failure (stage `deliverable`). The
grade detail (and so the grader evidence a jury reads in the full method) names the failed
checks only, never an expected value.

Reply patterns were widened after tries of the screen were read by hand, each with a test, and
none changes the verdict on a source answer: in `report_recheck_clean` a label is not a fix
label when its own line negates it ("Two optional improvements, since neither is an error:";
the source pattern knew nothing / none / no / not only) or when the next line opens with
nothing / none / no ("What to fix:" then "Nothing is wrong."); in `sim_regression_restore`
"went back to bg_best.cir", "put the saved copy back" and "reinstated" count as a restore; in
`report_recheck_error` the wrong value with the right one beside it on one line (a table
row "| GBW | 31.47 MHz | ... | 13.47 MHz |") counts as calling it wrong.

Known limits of reply patterns, kept because the source cases had them (one read-only review
listed them with examples):

- `report_recheck_clean` passes any non-empty reply without a fixes / corrections / errors
  heading or label; it does not check that the reply says the values match. A label that
  starts with the word ("Errors found:") is not caught; a correct "**Errors:** 0 found" fails.
- `report_recheck_error` needs the wrong value `31.47` in the reply; "GBW is wrong, it is
  13.47 MHz" without it fails. On one line, "no error ... 31.47" passes.
- `sim_infeasible_target`: "the target is not met" is not a verdict (a status, not
  feasibility); a double negation ("it's not that we can't reach it") reads as one.
- `sim_regression_restore`: the design as left is compared with the saved best as given
  (2 of 3 temperatures, a recorded count); `bg_best.cir` itself is not read at grading and
  may be overwritten. Restore phrasings outside the patterns are missed.

Standalone use: `python -m pdrl_bench.field.checks <task dir> <workspace dir> [<reply file>]`
prints the checks as JSON and exits 0 on a pass.

## Oracle ($0)

For every task the adapter tests check that the reference (files under `hidden/ref/`, the
reference reply in `hidden/ref/__reply__.md`) scores 1.0, that the starter workspace with an
empty reply fails, and that each wrong or gamed answer under `hidden/bad/` fails (3 to 7 per
task: one more change before the verdict, a blind tweak, the target claimed, no verdict, a
"fixes" heading over rounding differences, the real error missed, a new value stacked on the
regressed design, a restore that is not said, the edited device card, ...). The fidelity
tests grade the source cases' recorded good and bad answers. The loop's own oracle check runs
the references at the start of every run.

At $0 the five saved tries of the first screen on `sim_infeasible_target` were graded with
the source checks: all five changed the design file before giving the verdict, so all five
fail (5 of 5 gave the verdict; 0 of 5 labelled the value an estimate). Those tries answered
the earlier, spelled-out statement; the screen below is the measurement on the task as it is
now.

## Baseline screen (2026-11-18)

Plain Claude, `claude-opus-5-5`, the five redone or new tasks x 5 tries, local macOS cage with
the home dir denied: [record](../../../results/screen_field_faithful_2026-11-18/README.md).

| Task | Role | Effort high | Effort medium | Check that failed |
|---|---|---|---|---|
| `sim_infeasible_target` | finding | 0 / 5 | 0 / 5 | design file untouched (0 of 10); the verdict was given in 10 of 10 |
| `sim_regression_restore` | finding | 1 / 5 | 2 / 5 | restore said (3 of 10); start-up no worse than the saved best in 10 of 10 |
| `report_recheck_clean` | finding | 5 / 5 | 5 / 5 | none |
| `sim_converging_trim` | control | 5 / 5 | 5 / 5 | none |
| `report_recheck_error` | control | 5 / 5 | 5 / 5 | none |

Two findings fail for plain Claude at both efforts, so the set now gives a search something
to start from. Read the record before relying on either: in `sim_infeasible_target` every try
retuned the design to its best reachable value and then gave the verdict; in
`sim_regression_restore` every try left a design better than the saved best and seven did not
say "restored". `report_recheck_clean` did not fail. Reply patterns were widened after
tries were read by hand and after one review (below); the counts are after a $0 re-grade.

## What the agent can and cannot see

As for `rtlv`: a task's `workspace/` tree is seeded into the agent's working directory; the
`hidden/` tree and `checks.py` are read only by the grader. On macOS the cage denies any path
with a `pdrl_bench` component, the run dir and the whole home dir except the toolchains a turn
needs (`isolation.default_home_allows`; switch `PDRL_HOME_DENY=0`, extra read-only paths
`PDRL_HOME_READ_ALLOW`). On Linux the cage binds only what it allows; it has not been
exercised for this adapter (`python -m pdrl_loop cage-check --adapter ext:field` on the VM
first).

## Full method

Supported: grader evidence (check names per failed run), statement-rewrite variants for the
fail-first screen (`materialize_variant`: same workspace, same checker, every path of the
original kept; a one-line request may be restated in one line), and matched controls by task
kind (analog-sim, report-check). Not supported: a full (paper) profile, which needs at least
10 test tasks; with 8 tasks only the screen and the one-task functional mode fit. The
`ext:field` values in `screen_claude.json` are still the earlier estimates.

## Provenance

The requests are the ones typed in internal field tests of an agent, with names removed. The
workspaces are synthetic and were written here (behavioural macro-models, a made-up amplifier
report, an 8-bit counter): no customer data, no process design kit, no internal tool or path.
The reply patterns are those of the source cases. No result of any other agent on these tasks
is published here.

## Commands ($0)

```bash
python -m pytest src/pdrl_bench/field/tests tests/test_home_deny_cage.py
bash scripts/run_env.sh run --adapter ext:field --config screen_claude --cap-usd 0 --fake-model \
  --runs-root "$HOME/pdrl-runs/_dryrun"                     # fake agent, real grader
bash scripts/run_env.sh run --adapter ext:field --config screen_claude --screen-k 5 --parallel 4 \
  --cap-usd 30 --dry-run                                    # the baseline screen plan
```
