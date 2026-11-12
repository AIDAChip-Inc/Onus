# DRAFT (not registered, not pinned): PD-RL on SGAnalog, plain Claude, held-out design

**Status: DRAFT.** No config pins this document (`paper_sganalog_claude` has no
`prereg_path` / `prereg_sha256`), and `scripts/run_experiment.sh sganalog paper` refuses to
launch until it is pinned. To register: settle the open points below, freeze the text, add
`prereg_path` and `prereg_sha256` (sha256 of this file once renamed without `DRAFT_`) to
`src/pdrl_loop/configs/paper_sganalog_claude.json`, run
`python -m pdrl_loop prereg-check --config paper_sganalog_claude --repo .`, commit, and only
then launch. After pinning, any byte change refuses the run.

## 1. Question

Can PD-RL improve the plain Claude agent's harness on SGAnalog, measured on held-out tasks that
the search never saw?

## 2. Agent and benchmark

- Agent: bare `claude -p` in the Linux cage (text harness), `claude-opus-5-5`, effort high,
  run ceiling $0.75, timeout 1800 s, 60 turns. Start harness H0 = the neutral system prompt.
- Benchmark: SGAnalog (Apache-2.0, pinned clone `ebd7e694b79cbe8475c42bd41cf4620c5d537a0f`,
  sky130A), 83 tasks; sz008 and sz009 excluded (not scorable on ngspice-46). Pool = the 81
  tasks whose reference passes the grader on the run's VM (2026-11-11: 81 of 81).
- Judges: Claude (`claude-opus-5-5`), GPT (`gpt-6-sol`), Kimi (`kimi-k3`); a finding class
  needs 2 of 3 seats. Fixer: `claude-opus-5-5`.

## 3. Prior record and split

Split mode: held_out (out-of-sample). The prior H0 record is the 2026-11-11 screen
`sganalog-12-e34d752` (same agent, model, effort and start harness; k = 2 per task; published
as `results/screen_cvdp_sganalog_2026-11-11/`): 21 headroom tasks (at least one failure;
3 sometimes-fail, 18 always-fail) and 60 always-pass tasks.

- Check (val) = search: 11 headroom tasks.
- Test: the other 10 headroom tasks plus 10 always-pass tasks. No test task is searched,
  checked or protected.
- Protected: 3 further always-pass tasks (most prior runs first, ties seeded), run in every
  A/B by both arms.
- Deal: the headroom tasks are dealt to check and test stratified by prior pass rate; the
  always-pass tasks by a seeded shuffle; seed 20261112 (`loop.HELD_OUT_RULE`,
  `loop.held_out_split`). The dry run prints the exact split before any spend.

## 4. Search and acceptance

- Up to 2 rounds, 1 candidate per round. Each round: the incumbent on the 11 check tasks at
  k_search 2; jury; fixer writes one change with an `expected_behaviour` spec (required);
  leak check; A/B on check + protected at k_ab 5 per arm with fresh incumbent control runs.
- Accept iff the hierarchical-bootstrap one-sided lower bound of the mean per-task gain on the
  check tasks is > 0 (alpha 0.05, 2000 resamples) AND the paired sign-flip permutation p_gain
  < 0.05 AND every protected task holds (B - A >= -0.2).
- Power (dry run, best case): a change that fixes every check headroom task can be accepted;
  three fixed in 4 of 5 runs are accepted.

## 5. Final and reading

- Paired H0 vs H-PD (the last accepted harness, else H0) on the 20 test tasks at k_final 5 per
  arm. 95% CI from the hierarchical bootstrap; paired sign-flip permutation test. "Proven gain"
  only when the CI lies above 0 AND p_gain < 0.025. Breakdown (descriptive): held-out headroom
  vs held-out always-pass tasks.
- Infra errors are retried (2) and a slot that still fails is dropped from both arms.

## 6. Budget

Cap $210 (dry run: 524 runs + 10 judge/fixer calls at 2 rounds, $46.92-83.60 spend at $0.08-
0.15 per run; with 16 tries in flight (config `parallel` 16), cap needed $188.12-209.68 with the
$120.24 final reserve of 200 runs at a fixed $0.47 ceiling plus one $1.64 call bound per final try
in flight). Parallel tries change neither the run set, the run ids nor the statistics, only the
wall time: about 1.5-2 h on an n2-standard-32 VM (14-15 h serial); the VM keeps a 36 h limit.

## 7. Open points before registration

1. Two prior tries per task is coarse: some always-pass tasks will fail at 5 tries, some
   always-fail tasks may pass. Accept as is, or re-screen the 21 + 23 used tasks at k = 5
   first (about $18)?
2. Most headroom is always-fail (18 of 21); in the AnalogCoder run always-fail tasks did not
   move. Keep 10 always-pass tasks in the test split, or fewer to tighten the CI on headroom?
3. The final per-run ceiling ($0.47) can cut a rare expensive pass (max screen try $0.37).
4. Seed: 20261112 is a placeholder chosen before any split was inspected; keep it fixed once
   registered.
