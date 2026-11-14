# Functional check (not a paper claim): the full PD-RL method on three SWE-bench Verified tasks

Pinned by `src/pdrl_loop/configs/functional_swebench.json` (`prereg_path` + `prereg_sha256`).
Split mode: functional (in-sample, no claim).

## 1. Question

Does every part of the full method run end to end on SWE-bench Verified, through the harbor
runner, with real models, and produce the records it should: calibrated judges reading the hidden
test run as grader evidence, RLNVR findings, staged cases with oracle-checked fail-first
variants, nearby controls with MOVED/HELD verdicts, an A/B decided by the clustered rule with the
failing-then-passing test re-checked, A/A and sham-harm results, and the final? It makes no claim
that PD-RL improves the agent: three tasks, searched and finaled in-sample, cannot support one.

## 2. Agent, benchmark, tasks

- Agent: harbor's stock `claude-code` agent (Claude Code CLI 2.1.280), `claude-opus-5-5`, effort
  high, run ceiling $2.00, 1800 s, 60 turns (as in the screen). H0 = the stock
  system prompt; the harness is the text appended to it.
- Benchmark: SWE-bench Verified through harbor 0.25.0 (`swebench-verified@1.0`, harbor-datasets
  commit `86723674f04e4209ac479d0fb75d9d9f44b4377e`, `src/pdrl_loop/swe_pin.json`); instances from
  permissively licensed repositories only.
- Pool: the 10 oracle-checked instances of `src/pdrl_loop/configs/swe_pool_screen.txt`.
- Prior H0 record (`prior_h0`): the 2026-11-13 screen `swebench-verified-1/2-d1c6b40`, k = 3
  each, Opus 5.5.
- Searched and finaled tasks (`full_method.tasks`): the three that both pass and fail:
  `django__django-13344` (2 passes in 3), `scikit-learn__scikit-learn-25102` (2 in 3),
  `astropy__astropy-14369` (1 in 3).

## 3. Method (config `full_method`)

- Search: H0 on the three tasks at k_search 4 (round 1), the incumbent at 4 (round 2).
- Calibration (held aside, never searched, checked or finaled): H0 twice on two always-fail
  instances (`sympy__sympy-13852`, `sympy__sympy-18199`, 0 in 3 each) and two always-pass ones
  (`django__django-10554`, `django__django-12325`, 3 in 3 each). Floors: catch rate >= 0.6 and
  kept-pass rate >= 0.6 with at least 4 failed and 4 passed runs, cause agreement >= 0.6;
  Wilson 95% intervals reported. Only calibrated seats count toward findings.
- Grader evidence (jury only): for each run the jury reads, the hidden test run's verdict
  (resolved, patch applied), the failing hidden test names, existing tests the change broke, and
  the tail of each failing test's traceback / assertion block (`adapters/swe_full.py`). The agent
  never sees it (grading runs after it stops); findings are scrubbed of it before agreement,
  staging and the fixer.
- Mining: same-issue 2-of-3 among counted seats, or an outside seat's high-severity issue
  confirmed by the in-house seat (at most 2 confirm calls per jury).
- Staging and fail-first variants: each confirmed finding is staged as a case (expert status
  pending) and 12 variants are synthesized (at most 2 calls). A SWE-bench variant is the SAME
  instance (repository snapshot, hidden tests and gold patch) with the issue text rewritten:
  reworded, reordered, or with a detail described in prose or left out. It is not a new task.
  A new SWE-bench task needs a new bug with a fix and tests, which cannot be written and
  validated at $0, and the screened pool has no spare same-repository instances (each is
  searched, a control or a calibration task). Each variant is refused if it names a hidden test,
  carries a line of the gold patch, is within 0.9 similarity of the original text, or is
  unbounded in length (and every variant is refused when the task dir gives no hidden test
  names or gold-patch lines to check against); the gold patch (harbor's oracle agent) must pass
  the variant dir's hidden tests ($0). The oracle does not read the issue text, so this checks the
  copied task, not that the rewrite describes the same bug: faithfulness rests on the synthesizer
  prompt and is not machine-checked (each kept variant's text is recorded). The incumbent then runs each variant 3 times; only variants it sometimes fails
  (0 < passes < 3) are kept, at most 4; fewer than 2 survivors is the recorded outcome "no
  harness-fixable failure found for this cause" (no fixer, no A/B). The variants' source is the
  task of the finding's first cited run.
- Controls: the 3 nearest always-pass instances outside calibration, same repository first
  (`controls.expect_candidates`: `django__django-15503`, `django__django-15957`, then
  `pytest-dev__pytest-6197`; a host drawing others refuses), 3 base runs each; a control
  qualifies when it passes every base run. Rule: a control is MOVED when any rep that passed on
  the incumbent fails on the candidate; every control must be HELD.
- Candidates: up to 2 per round from distinct confirmed findings with variants; the fixer's
  test must fail on the incumbent and pass on the candidate (enforced, re-checked at acceptance).
- A/B: each candidate vs the incumbent on its finding's kept variants (clustered by finding)
  plus each searched task the incumbent failed in mining (in-sample, own cluster) plus the
  controls, k_ab 5 per arm. Accept iff the one-sided 95% lower bound of the clustered gain > 0,
  the cluster-weighted sign-flip p_gain < 0.05, every control HELD, and the failing-then-passing
  test holds.
- Stopping: 2 rounds (the cap); the paper's rule (two rounds with no new high-severity finding)
  is recorded per round.
- A/A and sham-harm once each through the same dispose step, on up to 4 variants plus the
  controls.
- Final: H0 vs H-PD on the three tasks, k_final 5 per arm, labelled FUNCTIONAL CHECK.

## 4. What counts as the check passing

Every stage completes or stops for a recorded reason (budget, no failures, no calibrated quorum,
no fixture); every record listed in section 1 exists; the A/A does not accept; the sham-harm is
rejected. Any accept/reject outcome of the real candidates is acceptable for this check.

## 5. Budget and machine

Hard cap from the dry run (`bash scripts/run_experiment.sh swebench plan --for functional
--task-list src/pdrl_loop/configs/swe_pool_screen.txt`), given by the user before launch.
Parallel tries 6 on an n2-standard-16 with a 200 GB disk (the host bound allows 8); the launch
waits for 6 concurrent oracle tries of one task to pass on the VM.
