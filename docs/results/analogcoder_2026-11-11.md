# AnalogCoder paper run, 2026-11-11: result summary

Aggregate numbers only. No transcripts, no task text. Source: the run's own results files
(`results.json`, `ab_report.json`) for runs `analogcoder-14-d8caf4e` (plain Claude) and
`analogcoder-12-6d1a2e8` (product agent arm, run in the monorepo).

**In-sample, full-benchmark scoring as in MILO; held-out claims come from other benchmarks.**

## Headline

| Agent | H0 | H-PD | Change | 95% CI | Permutation p (gain) | Reading |
|---|---|---|---|---|---|---|
| Plain Claude (`claude -p`, Opus 5.5, effort high) | 78.9% | 82.1% | +3.2 points | -3.2 to +10.5 | 0.27 | not proven |
| Product agent arm (Opus 5.5, effort medium; not in this repo) | 81.1% | 82.1% | +1.1 points | -7.4 to +8.4 | 0.50 | not proven |

Pass rates over all 19 scorable tasks, 5 fresh runs per task per arm (190 runs per agent).

Neither agent's search found a harness change that passed the pre-registered acceptance test,
so for both agents H-PD is H0 and the deltas are run-to-run noise between two identical setups.
The loop did what it should: it did not accept changes that did not help.

## Protocol

As registered in `prereg/analogcoder_2026-11-10.md` (sha256
`42a148b822b3c51da537e86a64bbe6fb5bbf612c8874672849e8365ce749c489`), verified by the launch gate
before each launch:

- AnalogCoder, 24 tasks; p23/p24 excluded (upstream gold fails), p18-p20 fail the oracle: 19
  scorable tasks. The oracle was re-run on each VM the same day: 19 of 22 pass.
- Full benchmark, in-sample. Headroom tasks (at least one prior H0 failure) are both search and
  check set; 3 always-pass tasks are protected (margin 1 run in 5).
- Up to 2 rounds x 1 candidate; k_search 2, k_ab 5, k_final 5; hierarchical bootstrap (seed
  20261110, 2000 resamples) plus paired sign-flip permutation test.

## Plain Claude (run `analogcoder-14-d8caf4e`)

| Group | Tasks | H0 | H-PD | Change (points) | 95% CI | Reading |
|---|---|---|---|---|---|---|
| All tasks | 19 | 78.9% | 82.1% | +3.2 | [-3.2, 10.5] | not proven |
| Headroom tasks | 4 | 20.0% | 25.0% | +5.0 | [-15.0, 30.0] | not proven |
| Always-pass tasks | 11 | 94.5% | 96.4% | +1.8 | [-5.5, 10.9] | not proven |
| No prior record | 4 | 95.0% | 100.0% | +5.0 | [0.0, 20.0] | not proven |

| Round | Agreed finding class (seats) | Change | Followed B / A | A/B on headroom tasks | Lower bound / p | Accepted |
|---|---|---|---|---|---|---|
| 1 | no self-verification by sweeps (2 of 3) | separate testbench with DC/AC/transient sweeps (system prompt) | 0/35 / 0/35 (pattern too narrow, see caveats) | A 3/20, B 5/20 | -0.10 / 0.31 | no |
| 2 | same class (2 of 3) | a mandatory numbered sweep step; never ship after errors (system prompt) | 35/35 / 2/35 | A 7/20, B 5/20 | -0.30 / 1.0 | no (one protected task at the margin) |

Round 2 is the clearest negative: the agent did what the change asked in every run and the pass
rate did not rise.

## Product agent arm (run `analogcoder-12-6d1a2e8`, aggregate only)

| Group | Tasks | H0 | H-PD | Change (points) | 95% CI | Reading |
|---|---|---|---|---|---|---|
| All tasks | 19 | 81.1% | 82.1% | +1.1 | [-7.4, 8.4] | not proven |
| Headroom tasks | 5 | 32.0% | 32.0% | 0.0 | [-28.0, 28.0] | not proven |
| Always-pass tasks | 14 | 98.6% | 100.0% | +1.4 | [0.0, 5.7] | not proven |

Two rounds, one candidate each (both "read the provided material first" changes); A/B on the
headroom tasks A 10/25 vs B 12/25 (lower bound -0.12, p 0.36; a protected task at the margin)
and A 11/25 vs B 10/25 (lower bound -0.32, p 0.77). Neither accepted.

## Across both agents

- The same few tasks resist both agents; two of them were 0 of 5 in every final arm.
- The judges' explanations (verify by sweeping; read the provided material) did not move those
  tasks. The failures look like design errors the agent does not detect, not missing process
  steps a harness note can add.
- Always-pass tasks stayed at or near 100%.

## Cost

Model spend from the cost-guard ledger (equal to the `is_total=false` sum of `calls.jsonl`). GCE
is estimated at us-west1 on-demand list price, not a metered bill.

| Agent | Agent runs | Judges + fixer | Model total | Cap | VM-hours | GCE (est.) |
|---|---|---|---|---|---|---|
| Plain Claude (346 runs + 8 seed runs) | $48.42 | $1.90 | $50.32 | $120 | ~6.7 | ~$5.30 |
| Product agent arm (370 runs + 10 seed runs) | $132.28 | $1.73 | $134.01 | $255 | ~8.1 | ~$6.50 |

Mean agent run: Claude $0.11, product arm $0.36. No final run was cut by its ceiling. Infra-excluded
pairs: 0. Timeouts: 0. Each total includes the halted first attempt it was seeded from (counted
once, same cap; no cap raised).

## Deviations and caveats (reported; protocol unchanged)

1. Three infrastructure bugs were fixed mid-run without changing the protocol (a jury leak-guard
   false alarm on a simulator banner the agents printed themselves; a judge-call cost bound that
   was an estimate, not a bound; a refused fixer recorded as "no candidate"). Both runs were
   continued with `--seed-from` under new run ids within the same caps; no agent run was
   repeated and no stage changed. The fixes are in this extraction.
2. The Claude round-1 followed-change pattern measured the wrong thing (it required SPICE
   directives the agent does not use), so it scored 0/35 in both arms by construction. A scan
   of the agent's own tool calls shows it did act on the change. The stronger round-2 change was
   followed 35/35, so the conclusion stands.
3. The judge seat that ran Kimi returned no finding in either Claude-arm round (its output cap
   went to reasoning); the 2-of-3 quorum was still met.

## Limitations

In-sample (registered; nothing was accepted, so there is no selection effect to discount);
small check sets (4 and 5 headroom tasks); thin prior records for some tasks; one benchmark and
one model generation. No statistical comparison between the two agents was planned.
