# Field-study analysis (`pdrl_analysis`)

Analysis tooling for a set of paired A/B experiments, each comparing a base harness with a
changed harness on the same cases. It answers two questions:

1. **Per experiment:** how large is the change, how sure is it, and does the propose / dispose
   accept rule keep it?
2. **Across experiments:** how often would noise be kept as an improvement by a naive
   keep-the-best-candidate rule, and how often by propose / dispose?

Standard library only, $0, offline. The statistics are the loop's own functions in
`pdrl_loop.stats` (`paired_final`, `sign_flip_test`, `decide`, `wilson_lcb`); this package adds
the file format, the roles and the simulator around them.

**Data status.** Only a small synthetic example ships
(`examples/synthetic_pairs.csv`, drawn from a seeded generator, `synthetic.py`). The real
field-study data is not in this repository; it is to be added, anonymised, after the author's
review. No number in this directory describes a real experiment.

## Input schema

One CSV, one row per (experiment, case, rep): the base and the branch outcome of that pair.

| Column | Type | Meaning |
|---|---|---|
| `experiment_id` | text | one A/B experiment (one harness change, one run of it) |
| `case_id` | text | the case (task); unique within its experiment |
| `case_role` | `finding`, `control` or `other` | `finding`: a case the change is meant to fix (the gain is measured here). `control`: a case the change must not move. `other`: neither |
| `rep` | integer | the repetition; the base and the branch run of one rep form a pair |
| `base_score` | number in [0, 1], or empty | outcome under the base harness: 1 / 0 for a pass / fail checker, or a judge-panel mean |
| `branch_score` | number in [0, 1], or empty | outcome under the changed harness |

Rules the loader enforces (`paired.load_pairs`): every column above is present (extra columns
are ignored); a case has one role within an experiment; a (experiment, case, rep) appears once;
a score outside [0, 1] is refused. A row with an empty score on either side is an incomplete
pair (for example an infra error) and is dropped from both arms. An experiment that marks no
case as `finding` is measured on all its non-control cases, and the output says so
(`gain_basis`).

## Method

- **Delta** = mean over cases of (mean over reps of branch - mean over reps of base).
- **95% interval:** hierarchical percentile bootstrap: cases are resampled with replacement,
  then reps within each case and arm. Fixed seed.
- **Permutation test:** paired sign-flip on the (case, rep) differences, one-sided p for a
  gain and for a loss; exact up to 14 differing pairs, else 20,000 seeded Monte Carlo flips.
- **Reading:** "proven gain" only when the interval lies above 0 AND p_gain < 0.025; "proven
  loss" only when it lies below 0 AND p_loss < 0.025; otherwise "not proven".
- **Accept rule with controls** (`paired.accept`): proven gain on the gain cases AND every
  control case holds, meaning its branch mean is no more than 0.2 below its base mean (a
  non-inferiority margin; `--tolerance`).
- **False-win simulator** (`false_win.false_win_study`): every comparison is built from the
  base arm only, so any gain is noise.
  - `split_half`: each case's base reps are split at random into two halves, one as pseudo
    base and one as pseudo branch.
  - `best_of_k`: one shared pseudo-incumbent and k pseudo-candidates, each drawing a case's
    reps with replacement from its base reps. *Naive* keeps the best candidate when its mean
    beats the incumbent's. *Propose / dispose* also requires the accept rule. Reported for
    each k (default 1, 4, 8), with a 95% interval over experiments.
  - `controls`: the real base vs branch comparison on control cases, as natural nulls.
  - `power` (optional): both rules on the real data of chosen experiments and on bootstrap
    replicates of it, to show what the stricter rule costs in real gains kept.

Limits: the percentile bootstrap is too narrow with few cases, which is why the permutation
test must agree; the bootstrap resamples the reps of each arm separately (the loop's registered
method), so only the permutation test uses the rep-by-rep pairing; `best_of_k` assumes the reps of a case are independent draws; a null built
from one experiment's base arm inherits that experiment's case mix.

## Commands

```bash
uv run python -m pdrl_analysis analyse --pairs src/pdrl_analysis/examples/synthetic_pairs.csv
uv run python -m pdrl_analysis false-win --pairs src/pdrl_analysis/examples/synthetic_pairs.csv \
  --n-sim 200 --ks 1,4,8 --power-on accepted
uv run python -m pdrl_analysis example --check    # the shipped example regenerates exactly
```

Both print JSON (`--out FILE` writes it). From Python:

```python
from pdrl_analysis import load_pairs, analyse, false_win_study
data = load_pairs("pairs.csv")
per_experiment = analyse(data)
noise = false_win_study(data, ks=(1, 4, 8))
```

## The synthetic example

Six made-up experiments (`synthetic.DESIGN` has each case's pass probabilities), 130 rows:

| Experiment | Built as | Reading | Accepted |
|---|---|---|---|
| `syn-01-clear-gain` | large gain, controls steady | proven gain | yes |
| `syn-02-no-change` | same pass rate in both arms | not proven | no |
| `syn-03-gain-control-drops` | large gain, one control falls | proven gain | no (control moved) |
| `syn-04-small-gain` | small gain, 3 reps | not proven | no |
| `syn-05-loss` | large loss | proven loss | no |
| `syn-06-judge-scores-no-roles` | judge-panel scores, no case marked as a finding | proven gain | yes |

`examples/synthetic_expected.json` holds the full output for these rows (analysis at 2,000
bootstrap draws; simulator at 40 simulations per experiment for best-of-k, 20 split-half draws per
experiment and 50 replicates per experiment for power; each part reports its own counts). On the null comparisons of this
example the naive rule keeps noise in about 41% of single-candidate tries and 81% of
best-of-8 tries; propose / dispose keeps it in 0% and about 2%. These figures only show the
tool working on made-up rows.
