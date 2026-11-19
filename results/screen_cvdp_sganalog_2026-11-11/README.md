# CVDP and SGAnalog H0 screens, plain Claude (2026-11-11)

Plain Claude (bare `claude -p` in the Linux cage, start harness H0), `claude-opus-5-5`, effort
high, run ceiling $0.75, 1800 s and 60 turns per try, every eligible task tried twice
(`--split-mode screen --screen-only --screen-k 2 --full-pool`; today's config
`screen_claude`). No jury, fix, A/B or final. Code: the source monorepo at `9349e8dcd2` (this
repository's extraction source), loop hash `e34d752`. One GCE n2-standard-16 VM.

| | CVDP (`cvdp-11-e34d752`) | SGAnalog (`sganalog-12-e34d752`) |
|---|---|---|
| Tasks x tries | 31 x 2 = 62 | 81 x 2 = 162 (sz008, sz009 excluded) |
| Tries passed | 46 (74%) | 123 (76%) |
| Always pass / sometimes fail / always fail | 21 / 4 / 6 | 60 / 3 / 18 |
| Headroom tasks (any failure) | 10 | 21 |
| Infra errors, timeouts, cap stops | none | none |
| Spend (cost-guard ledger) / cap | $6.07 / $30 | $13.36 / $45 |
| Cost per try, mean / max | $0.098 / $0.261 | $0.082 / $0.372 |
| Wall time | 37 min | 4 h 27 min (grading serialised per host) |

Files: `summary.json` (the table above plus each task's group) and `cvdp_tries.csv`,
`sganalog_tries.csv` (task id, rep, passed, infra, cost; one row per try). No transcripts, task
text or grader output. CVDP is Apache-2.0 / CC-BY-4.0 per datapoint (rows without a licence
are excluded upstream of the screen); SGAnalog is Apache-2.0: task ids are publishable.

**Use.** The SGAnalog screen is the prior H0 record of the draft held-out paper run
(`paper_sganalog_claude`, `prereg/DRAFT_sganalog_held_out.md`): 11 headroom tasks to check,
10 headroom + 10 always-pass held out for the final. CVDP's 10 headroom tasks would all be
needed for a check split, leaving no held-out headroom, so CVDP fits a full-benchmark
(in-sample) design only.

## Check the numbers ($0)

```bash
bash scripts/reproduce.sh check --only screen_cvdp_sganalog
```

This recomputes the published numbers from the saved records (`summary.json` and the table above, from the two per-try tables) and exits 1 on a mismatch.
Running the screen again is paid: `bash scripts/run_experiment.sh cvdp screen --cap 30 --yes-spend` and `bash scripts/run_experiment.sh sganalog screen --cap 45 --yes-spend` (config `screen_claude`; a screen has no pre-registration; pass counts differ run to run).
