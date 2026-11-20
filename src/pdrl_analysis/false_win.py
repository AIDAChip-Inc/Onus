"""False-win simulator: how often does noise get kept as an improvement?

Every comparison here is a NULL: both arms are drawn from the BASE arm of a real experiment, so
any "gain" is noise. Two keep rules are compared on the same draws:

* naive keep-best-of-k: of k candidates, keep the best when its mean beats the incumbent's;
* propose / dispose: the best candidate must also pass the accept rule (bootstrap interval
  above 0, the sign-flip test, every control holds; ``paired.accept``).

Parts (all from the reps of each experiment's cases):

  split_half   each gain case's base reps are split at random into two halves (no rep used
               twice): pseudo base vs pseudo branch. Needs no assumption beyond exchangeable
               reps; one candidate only.
  best_of_k    one shared pseudo-incumbent and k pseudo-candidates per simulation, each arm
               drawing a case's reps with replacement from its base reps (assumes the reps of
               a case are independent draws). Reported for every k in ``ks``.
  controls     the real base vs branch comparison on the control cases: a change is not meant
               to move them, so they are natural nulls.
  power        the same two rules on the REAL base vs branch data of the experiments named in
               ``power_on`` and on bootstrap replicates of it: what the stricter rule costs
               in true gains kept.

Simulation counts: the top-level ``n_sim_per_experiment`` and ``n_boot`` are the ``best_of_k``
part's. ``split_half`` and ``power`` run their own counts (derived from ``n_sim`` and
``n_boot``) and report them in their own blocks; the real-data accept of ``power`` uses
``power_n_boot`` draws (default: the analysis's ``paired.N_BOOT``), the count that chose the
accepted experiments.
"""

from __future__ import annotations

import random

from pdrl_analysis.paired import N_BOOT, SEED, TOLERANCE, accept, paired_reading, split_roles
from pdrl_loop.stats import EPS, wilson_lcb


def _mean(x):
    return sum(x) / len(x)


def _draw(xs, rng):
    return [rng.choice(xs) for _ in xs]


def _delta(pairs) -> float:
    return _mean([_mean(b) - _mean(a) for a, b in pairs.values()])


def _wilson(k: int, n: int, z: float = 1.96) -> list:
    """Two-sided Wilson interval from the loop's lower bound (upper = 1 - lower of the rest)."""
    if n == 0:
        return [None, None]
    return [wilson_lcb(k, n, z), 1.0 - wilson_lcb(n - k, n, z)]


def _over_experiments(xs: list[float], seed: int, n: int = 4000) -> list[float]:
    """95% percentile interval of the mean rate over experiments (the independent unit)."""
    rng = random.Random(seed)
    ms = sorted(_mean([rng.choice(xs) for _ in xs]) for _ in range(n))
    return [ms[int(0.025 * n)], ms[min(n - 1, int(0.975 * n))]]


def false_win_study(
    data: dict[str, dict[str, dict]],
    *,
    n_sim: int = 400,
    n_boot: int = 1000,
    ks: tuple[int, ...] = (1, 4, 8),
    seed: int = SEED,
    tolerance: float = TOLERANCE,
    power_on: list[str] | None = None,
    power_n_boot: int = N_BOOT,
) -> dict:
    """``data``: the output of ``paired.load_pairs``. An experiment enters when at least one
    gain case has two or more base reps. ``power_on``: experiment ids for the power part
    (default: none, the part is skipped). ``power_n_boot``: bootstrap draws of the real-data
    accept in the power part; pass the count the experiments were selected with."""
    if not ks or min(ks) < 1:
        raise ValueError("ks: one or more candidate counts >= 1")
    if n_sim < 1 or n_boot < 1 or power_n_boot < 1:
        raise ValueError("n_sim, n_boot and power_n_boot must be >= 1")
    rng = random.Random(seed)
    elig = []
    for e, cases in sorted(data.items()):
        gain, ctrl, _ = split_roles(cases)
        gain = {t: v for t, v in gain.items() if len(v[0]) >= 2}
        if gain:
            elig.append((e, gain, ctrl))
    res: dict = {
        "n_experiments": len(elig),
        "n_sim_per_experiment": n_sim,
        "n_boot": n_boot,
        "seed": seed,
        "control_tolerance": tolerance,
    }
    if not elig:
        return {**res, "note": "no experiment with a gain case of two or more base reps"}

    # split-half A/A
    tot = {"naive": 0, "ci_only": 0, "pd": 0, "n": 0}
    sims = max(20, n_sim // 4)
    sh_boot = max(100, n_boot // 3)
    for _e, gain, _ctrl in elig:
        for _ in range(sims):
            pp = {}
            for t, (a, _b) in gain.items():
                idx = list(range(len(a)))
                rng.shuffle(idx)
                h = len(a) // 2
                pp[t] = ([a[i] for i in idx[:h]], [a[i] for i in idx[h : 2 * h]])
            st = paired_reading(pp, n_boot=sh_boot, seed=rng.randrange(1 << 30))
            tot["n"] += 1
            tot["naive"] += st["delta"] > EPS
            tot["ci_only"] += st["ci_only_reading"] == "proven gain"
            tot["pd"] += st["reading"] == "proven gain"
    res["split_half"] = {
        "n_sim_per_experiment": sims,
        "n_boot": sh_boot,
        "comparisons": tot["n"],
        "naive_positive_delta_rate": tot["naive"] / tot["n"],
        "ci_only_accept_rate": tot["ci_only"] / tot["n"],
        "pd_accept_rate": tot["pd"] / tot["n"],
        "pd_accept_wilson95": _wilson(tot["pd"], tot["n"]),
    }

    # best of k on resampled nulls, one shared pseudo-incumbent
    per = {k: {"naive": [], "ci_only": [], "pd": []} for k in ks}
    for _e, gain, ctrl in elig:
        cnt = {k: [0, 0, 0] for k in ks}
        for _ in range(n_sim):
            inc = {t: _draw(a, rng) for t, (a, _b) in gain.items()}
            inc_c = {t: _draw(a, rng) for t, (a, _b) in ctrl.items()}
            cands = []
            for _j in range(max(ks)):
                cg = {t: (inc[t], _draw(a, rng)) for t, (a, _b) in gain.items()}
                cc = {t: (inc_c[t], _draw(a, rng)) for t, (a, _b) in ctrl.items()}
                cands.append((_delta(cg), cg, cc))
            for k in ks:
                d, cg, cc = max(cands[:k], key=lambda x: x[0])
                if d > EPS:  # the naive rule keeps it; propose / dispose tests it first
                    r = accept(cg, cc, n_boot=n_boot, seed=rng.randrange(1 << 30), tolerance=tolerance)
                    cnt[k][0] += 1
                    cnt[k][1] += r["ci_ok"]
                    cnt[k][2] += r["accept"]
        for k in ks:
            for i, name in enumerate(("naive", "ci_only", "pd")):
                per[k][name].append(cnt[k][i] / n_sim)
    res["best_of_k"] = {}
    for k in ks:
        p = per[k]
        res["best_of_k"][str(k)] = {
            "naive_keep_best_false_win_rate": _mean(p["naive"]),
            "naive_ci95_over_experiments": _over_experiments(p["naive"], seed + k),
            "ci_only_false_win_rate": _mean(p["ci_only"]),
            "pd_false_win_rate": _mean(p["pd"]),
            "pd_ci95_over_experiments": _over_experiments(p["pd"], seed + k),
            "experiments_where_pd_ever_accepts_noise": sum(1 for x in p["pd"] if x > 0),
        }

    # controls as natural nulls
    n_ctrl = down = up = proven = with_ctrl = exps_down = 0
    for _e, cases in sorted(data.items()):
        _g, ctrl, _ = split_roles(cases)
        if not ctrl:
            continue
        with_ctrl += 1
        any_down = False
        for t, (a, b) in ctrl.items():
            n_ctrl += 1
            d = _mean(b) - _mean(a)
            down += d < -tolerance - EPS
            up += d > tolerance + EPS
            any_down = any_down or d < -tolerance - EPS
            st = paired_reading({t: (a, b)}, n_boot=max(100, n_boot), seed=seed)
            proven += st["reading"] != "not proven"
        exps_down += any_down
    res["controls"] = {
        "experiments_with_controls": with_ctrl,
        "control_case_comparisons": n_ctrl,
        "control_delta_below_minus_tolerance": down,
        "control_delta_above_plus_tolerance": up,
        "single_control_reads_proven_gain_or_loss": proven,
        "experiments_with_a_control_down": exps_down,
        "rate_control_down": (down / n_ctrl) if n_ctrl else None,
        "rate_control_down_wilson95": _wilson(down, n_ctrl),
    }

    # power: the two rules on real gains
    chosen = [x for x in elig if x[0] in set(power_on or [])]
    if chosen:
        real_naive = real_pd = 0
        rep_naive, rep_pd = [], []
        sims = max(50, n_sim // 2)
        rep_boot = max(100, n_boot // 2)
        for _e, gain, ctrl in chosen:
            real_naive += _delta(gain) > EPS
            real_pd += accept(gain, ctrl, n_boot=power_n_boot, seed=seed, tolerance=tolerance)["accept"]
            cn = cp = 0
            for _ in range(sims):
                g2 = {t: (_draw(a, rng), _draw(b, rng)) for t, (a, b) in gain.items()}
                c2 = {t: (_draw(a, rng), _draw(b, rng)) for t, (a, b) in ctrl.items()}
                cn += _delta(g2) > EPS
                r = accept(g2, c2, n_boot=rep_boot, seed=rng.randrange(1 << 30), tolerance=tolerance)
                cp += r["accept"]
            rep_naive.append(cn / sims)
            rep_pd.append(cp / sims)
        n = len(chosen)
        res["power"] = {
            "n_experiments": n,
            "n_boot_real_data": power_n_boot,
            "n_sim_per_experiment": sims,
            "n_boot_replicates": rep_boot,
            "naive_accepts_real_data": real_naive,
            "naive_wilson95": _wilson(real_naive, n),
            "pd_accepts_real_data": real_pd,
            "pd_wilson95": _wilson(real_pd, n),
            "replicate_naive_accept_rate_mean": _mean(rep_naive),
            "replicate_pd_accept_rate_mean": _mean(rep_pd),
        }
    return res
