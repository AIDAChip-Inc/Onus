# Functional check (not a paper claim): the full PD-RL method on one SGAnalog task

Pinned by `src/pdrl_loop/configs/functional_sganalog_one.json` (`prereg_path` + `prereg_sha256`).
Split mode: functional (in-sample, no claim).

## 1. Question

Does every part of the full method run end to end on a real benchmark task, with real models,
and produce the records it should: calibrated judges, RLNVR findings, staged cases with
grader-validated variants, nearby controls with MOVED/HELD verdicts, an A/B decided by the
clustered rule with the failing-then-passing test re-checked, A/A and sham-harm results, and the
final? This is a functional check. It makes no claim that PD-RL improves the agent: one task,
searched and finaled in-sample, cannot support one.

## 2. Agent, benchmark, task

- Agent: bare `claude -p` in the Linux cage, `claude-opus-5-5`, effort high, run ceiling $0.75,
  1800 s, 60 turns. H0 = the neutral system prompt.
- Benchmark: SGAnalog (Apache-2.0, pinned `ebd7e694b79cbe8475c42bd41cf4620c5d537a0f`).
- Task: `vlm043` (transcription, small tier, 10 devices, a two-stage CMOS op-amp). Prior H0
  record: the 2026-11-11 screen `sganalog-12-e34d752`, 1 pass in 2. Chosen from the three
  sometimes-fail tasks (vlm003, vlm043, vlm050) because its circuit family (amplifiers) has the
  most always-pass neighbours to serve as controls (vlm042, vlm058, vlm048, vlm010, vlm026, vlm038),
  op-amps have many natural variants for synthesis, and it is cheap ($0.054 per try); vlm003 is
  54 devices at $0.36 per try, and vlm050's charge-pump family has no always-pass neighbour.

## 3. Method (config `full_method`)

- Search: H0 on vlm043 at k_search 4 (round 1), the incumbent at 4 (round 2).
- Calibration (held aside, never searched, checked or finaled): H0 once on 6 always-fail and 5
  always-pass transcription tasks (`calibration.tasks`). Each seat gives a pass/fail verdict per
  run on the stripped view with the outcome hidden. Floors fixed here: catch rate >= 0.6 and
  kept-pass rate >= 0.6 with at least 4 failed and 4 passed runs; Wilson 95% intervals reported.
  Only calibrated seats count toward findings.
- Mining: each seat returns issues (runs, severity, category, what happened, expected, root
  cause, general fix). Confirmed = two counted seats on the same issue (same category, a shared
  run, content overlap >= 0.1), or an outside seat's high-severity issue confirmed by the
  in-house seat (at most 2 confirm calls per jury). Per-seat answer status recorded.
- Staging: each confirmed finding is staged as a case (expert status pending; no expert review
  in this run) and 4 variants are synthesized (at most 2 calls); each variant's reference netlist
  is rendered to a schematic and graded by the SGAnalog grader at $0; a variant whose reference
  fails, or that is isomorphic to or within structural F1 0.9 of vlm043, is dropped.
- Controls: the 5 nearest always-pass transcription tasks (same family first, then size) run 3
  times each on H0; the first 3 that pass every run (SD 0) are the controls (expert approval
  pending). Rule: a control is MOVED when any rep that passed on the incumbent fails on the
  candidate; every control must be HELD. No non-inferiority margin.
- Candidates: up to 2 per round from distinct confirmed findings with variants; the fixer's
  test must fail on the incumbent and pass on the candidate (enforced, re-checked at acceptance).
- A/B: each candidate vs the incumbent on its finding's variants plus the controls, k_ab 3 per
  arm, interleaved. Accept iff the one-sided 95% lower bound of the clustered gain > 0 (clusters =
  findings; effective n = number of clusters), the cluster-weighted sign-flip p_gain < 0.05,
  every control HELD, and the failing-then-passing test holds.
- Stopping: 2 rounds (the cap). The paper's rule (stop after two consecutive rounds with no new
  high-severity finding) is on and recorded per round (`new_high`), but it can only stop a round
  3 or later, so at this cap it never ends the search early.
- A/A (candidate = incumbent) and sham-harm (the incumbent plus a deliberately harmful
  instruction) once each, through the same dispose step, on up to 4 variants plus the controls.
- Final: H0 vs H-PD on vlm043, k_final 5 per arm. Reported per task kind (transcription: exact
  iso and structural F1), labelled FUNCTIONAL CHECK.

## 4. What counts as the check passing

Every stage completes or stops for a recorded reason (budget, no failures, no calibrated quorum,
no fixture); every record listed in section 1 exists; the A/A does not accept; the sham-harm is
rejected. Any accept/reject outcome of the real candidates is acceptable for this check.

## 5. Budget

Hard cap from the dry run (`bash scripts/run_experiment.sh sganalog plan --for functional`),
given by the user before launch. Parallel tries 16.
