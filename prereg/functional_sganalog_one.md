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
- Task: `vlm040` (transcription, 32 devices, a phase-frequency detector; timing family).
  Prior H0 record (`prior_h0`, summed): the 2026-11-11 screen `sganalog-12-e34d752` (0 passes in
  2) plus the 2026-11-12 re-screen `sganalog-14-4854c4d` (k=5 on the 21 tasks with headroom in
  -12; 3 passes in 5): 3 passes in 7. It is the task that both fails and passes most evenly, so
  the jury has failures to mine and the final has room to move. Chosen over the other
  sometimes-fail task, vlm050 (5 in 7), because vlm050's charge-pump family has no always-pass
  neighbour to serve as a control (vlm062-vlm065 never pass), while vlm040 has two in its own
  family: vlm021 (another 32-device PFD, 2 in 2) and vlm001 (a phase equaliser, 8 devices, 2 in
  2). PFDs have many natural variants for synthesis (DFF-based, TSPC, with or without a reset
  delay) and fit the transcription variant path. Cost: $0.163 per try (max $0.193), about 2 min.
  vlm003 and vlm043 passed every re-screen try (6 in 7 each) and are not used.

## 3. Method (config `full_method`)

- Search: H0 on vlm040 at k_search 4 (round 1), the incumbent at 4 (round 2).
- Calibration (held aside, never searched, checked or finaled): H0 once on 8 always-fail
  transcription tasks (0 passes in 7 each: vlm006, vlm019, vlm020, vlm031, vlm033, vlm046, vlm055,
  vlm062) and 6 always-pass ones (2 in 2 each: vlm002, vlm004, vlm005, vlm013, vlm022, vlm029)
  (`calibration.tasks`). vlm001 moved out of this set (it was here for vlm043) to serve as a
  same-family control; vlm040, vlm050 and every control candidate are outside it. Each seat gives a pass/fail verdict per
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
  fails, or that is isomorphic to or within structural F1 0.9 of vlm040, is dropped.
- Controls: the 5 nearest always-pass transcription tasks (same family first, then size; for
  vlm040: vlm021 and vlm001 in the timing family, then vlm012, vlm025, vlm018 by device count;
  pinned as `controls.expect_candidates`, so a host that ranks them differently refuses the run
  and its dry run) run 3 times each on H0; the first 3 that pass every run (SD 0) are the controls (expert approval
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
- Final: H0 vs H-PD on vlm040, k_final 5 per arm. Reported per task kind (transcription: exact
  iso and structural F1), labelled FUNCTIONAL CHECK.

## 4. What counts as the check passing

Every stage completes or stops for a recorded reason (budget, no failures, no calibrated quorum,
no fixture); every record listed in section 1 exists; the A/A does not accept; the sham-harm is
rejected. Any accept/reject outcome of the real candidates is acceptable for this check.

## 5. Budget

Hard cap from the dry run (`bash scripts/run_experiment.sh sganalog plan --for functional`),
given by the user before launch. Parallel tries 16.

## 6. History: the first registration (vlm043) and why it was replaced

This document was first registered (sha256 `8a11f3a1cb49429af334081a70e6acc87f223581e4ed0f4d03c0fe3dfd4f345e`)
with task vlm043 (1 pass in 2 on `sganalog-12-e34d752`). That run, `sganalog-13-4854c4d`, passed
vlm043 on every try, so there was no failure, no jury, no finding and no candidate: no part of
the method past the search was exercised. Its record stands as run; it is not counted here. The
21 tasks with headroom were then re-screened at k=5 (`sganalog-14-4854c4d`, $10.70): vlm040 3/5,
vlm050 4/5, vlm003 5/5, vlm043 5/5, the other 17 0/5. This amendment retargets the check to
vlm040 (section 2), takes the summed -12 and -14 record as the prior, and re-pins the hash in
the config. Nothing else in the method changed.

## 7. Amendment 2 (2026-11-13): the jury reads the grader's evidence

The registration in sections 1-6 (sha256 `6b1c03fc5b83380ba6bc464afc11243c47ca9772b80972aeff76d371b2ca8f66`) ran as `sganalog-15-3faf476` for $9.18.
It completed every stage it reached, but produced no fix: all three jury seats failed judge
calibration on the held-aside runs (catch rate claude 4/8, gpt 2/8, kimi 3/8 against the 0.6
floor; gpt kept-pass 3/6 = 0.5), so no seat counted, no finding was confirmed in either round, and
there was no fixer, no A/B, no A/A and no sham-harm. The final (H0 20% vs H-PD 40% on vlm040, k 5)
compares H0 with itself (no change accepted) and is noise. Its record stands as run; it is not
counted here.

Diagnosis: SGAnalog transcription is image -> netlist. The judges saw only the agent's transcript
(test and grader output stripped), and a wrong connection is invisible there: the transcript shows
the netlist the agent wrote, not that one gate is on the wrong net. The benchmark grader catches it
by netlist comparison (exact graph isomorphism, structural F1). Telling pass from fail on a
transcript alone was beyond every seat; this is a blind spot of the view, not of the judges.

Change (method, not task): every run the jury reads now carries the grader's own evidence after its
transcript, clearly labelled as grader output, in calibration, in mining and in the in-house confirm
alike (`full_method.jury.grader_evidence: true`, the full method's default). For SGAnalog
transcription the grader shim adds a diagnosis of the same upstream comparison (it never changes a
grade): device types the reference has more or fewer of; reference connections (anonymous terminal
lists, never reference net or device names) that no answer net reproduces, each with the closest
answer net (the agent's own name) and what it lacks or has extra; and answer nets whose connections
match no reference net. Other benchmarks get their grader's own failure output (e.g. a test log
tail). The judges' task is unchanged: the evidence says WHAT is wrong; the judge names WHY (the
harness-level cause class) and the general fix. Who sees the evidence: the jury only. The agent
under test never does (grading runs after the run, on a workspace copy); the fixer and the variant
synthesis see confirmed findings, never the evidence; judges are told never to copy it into a
finding, and any evidence line or connection list a finding quotes anyway is removed mechanically
before agreement, staging and the fixer. The harness diff's own leak check is unchanged.

Calibration with evidence. With the evidence shown, telling pass from fail is close to trivial (a
listed mismatch means fail), so it can no longer be what calibrates a seat. The catch and kept-pass
rates are kept, with the SAME floors (0.6 each, at least 4 failed and 4 passed runs), as an
evidence-reading check: a seat that misreads the grader's evidence is out. What now calibrates is
the judge's actual job, the cause: for every run it calls fail, each seat names one harness-level
cause class (the fixed taxonomy). Cause agreement = on the grader-failed calibration runs, the share
where the seat's class (not "other", not missing) equals the class at least one other answering
seat gave that run. A seat is calibrated when the evidence-reading check passes AND its cause
agreement is at least 0.6 (`calibration.cause_floor`, fixed here before any data). Reported beside
it, not gated: a Wilson 95% interval, the chance level (the same rate with the other seats' classes
rotated across runs) and a chance-corrected value. Known limit: agreement measures reliability,
not validity; two seats with one shared bias both pass. The chance level is not gated because the
failures of one task kind often share one true cause, and a chance gate would then refuse every seat
forever. Validity stays with the later stages: a confirmed finding still needs the same issue from
two counted seats (category, a shared run and content overlap), and any fix must win the A/B on its
staged variants with every control held, with the A/A and sham-harm checks bounding the dispose
step. No floor was lowered; no task, split, calibration set, control, k, round or budget rule
changed.

Config changes: `full_method.jury = {"grader_evidence": true}` and
`full_method.calibration.cause_floor = 0.6`; `prereg_sha256` re-pinned to this text.

## 8. Amendment 3 (2026-11-13): staged cases must fail on the incumbent first

The registration in sections 1-7 (sha256 `15211107de142fd9b599591cedb282f811ca7163211c842a9c386f44b847d7ac`) ran as `sganalog-16-cf0103e` for $36.82.
Calibration counted seats, mining confirmed findings and three candidates reached an A/B
(`ab_report.json`, `rounds/r1c2_ab.json`, `rounds/r2c1_ab.json`). Every A/B check set was the 4
synthesized variants of its finding, and H0 passed every one of them on every try (12 of 12
variant runs per A/B). The gain was 0 by construction: a check set the incumbent already passes
cannot show an improvement. The task H0 actually failed, vlm040, was never in an A/B. All three
were rejected (gain point 0). The final (H0 60% vs H-PD 60% on vlm040, k 5) compares H0 with
itself. Its record stands as run; it is not counted here.

Diagnosis: a variant passing the SGAnalog grader on its reference netlist shows the variant is
valid, not that the incumbent fails it. Production RLNVR / agent-eval stages a case only after it
fails on the current version; this protocol did not.

Change (method, not task), `full_method.fail_first`, on by default for the full method:
- Fail-first screen: per confirmed finding, 12 variants are synthesized (same writer, same $0
  grader validation and distinctness check, at most 2 calls). H0 (the incumbent) runs each valid
  variant 3 times (stage `screen_<finding>`). A variant is kept only when the incumbent's pass
  rate is strictly between 0 and 1 (it fails sometimes): a 3/3 variant is at the ceiling, and a
  0/3 variant may be infeasible rather than a harness gap, so always-fail variants are not kept
  (`keep_always_fail: false`). At most 4 are kept (staging.n_variants, so the A/B size is
  unchanged). With fewer than 2 survivors the cause is recorded as "no harness-fixable failure
  found for this cause": no fixer and no A/B for it. This is a recorded outcome of the check, not
  an error. Screen runs are counted by the cost guard (a pre-check before every screen, before the
  round-1 jury and in each later round pre-check) and in the dry run.
- The searched task joins the A/B: when the incumbent a round mined failed vlm040, vlm040
  is in every A/B check set of that round as its own cluster (effective n = finding cluster + 1). It
  is in-sample: the jury and the fixer saw its runs. Each A/B report lists it under
  `in_sample_check_tasks` with that note, and results.md marks the row in-sample.
- k_ab 5 per arm (was 3).

No floor, calibration set, control, round, candidate or final rule changed. Dry run
(`bash scripts/run_experiment.sh sganalog plan --for functional`, $0): expected 419 agent runs,
$80-122, cap needed $137-176; worst 651 runs, $114-179, cap needed $170-233; wall 1.2-4.2 h at
parallel 16. The launch cap is raised to $240 (the worst case's cap need).

Config changes: `k_ab = 5`; `full_method.fail_first = {"n_variants": 12, "k_screen": 3,
"min_keep": 2, "keep_always_fail": false, "include_search_fails": true}`; `prereg_sha256`
re-pinned to this text.
