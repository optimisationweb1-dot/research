"""Pre-registration power statement for the forward test (STEP 0).

Uses ONLY bars before 2026-09-01 (bt.data.load(..., end=FWD_START)): no forward bar is loaded, so
no forward strategy result can be seen here. For each primary candidate it takes the research-OOS
trades (entries 2025-01-01 .. 2026-08-31) and computes

  * trade frequency, sd of R, naive / day- / week-clustered SE and the clustering design effect,
  * the expected n and SE of the mean in the forward window, and the minimum detectable effect,
  * by weekly block bootstrap of the OOS trades, the probability of each pre-registered verdict
    label under H0 (true edge 0) and under H1 (true edge = prior OOS mean).

    python3 -m strategies.forward_power          # writes results/forward_prereg_power.json
"""
import json
import math
import os
import sys
from concurrent.futures import ProcessPoolExecutor
import multiprocessing as mp

import numpy as np
import pandas as pd

from strategies.forward_common import (FWD_START, HOLD, IS_END, MAIN, PRIMARY, RESULTS, UNIVERSES, run_config,
                                       stats, use_variant, week_key)

FWD_DAYS = 96            # 2026-09-01 .. 2026-12-05 inclusive (last bar in the cache)
FWD_WEEKS = 14           # Monday-based calendar weeks touched by the window
OOS_DAYS = (FWD_START - IS_END).days


def _run(job):
    pid, variant = job
    use_variant(variant)
    c = PRIMARY[pid]
    syms = MAIN + HOLD
    tr = run_config(c["module"], c["fn"], c["tf"], c["params"], c["load"], syms, end=str(FWD_START.date()))
    return pid, variant, tr["base"], tr["harsh"]


# P1 uses klines only. P2/P3 use the metrics archive: 'harm' = September-equivalent stamps (verdict
# variant, reproduces the September IS/OOS exactly), 'raw' = archive as re-downloaded (sensitivity).
JOBS = [("P1", "raw"), ("P2", "harm"), ("P3", "harm"), ("P2", "raw"), ("P3", "raw")]


def weekly(tr):
    """(sum R, n) per calendar week over ALL Monday-weeks of the OOS period (weeks without trades = 0)."""
    weeks = pd.date_range("2024-12-30", "2026-08-31", freq="7D")
    g = pd.DataFrame({"w": week_key(tr["t_entry"]), "R": tr["R"].to_numpy(float)}).groupby("w")["R"].agg(["sum", "count"])
    g.index = pd.DatetimeIndex(g.index).tz_localize(None)
    g = g.reindex(weeks.tz_localize(None) if weeks.tz is not None else weeks, fill_value=0)
    return g["sum"].to_numpy(float), g["count"].to_numpy(float)


def cl_t(S, N):
    """week-clustered mean, SE, t from per-week sums S and counts N (2-D arrays: draws x weeks)."""
    n = N.sum(axis=1)
    m = S.sum(axis=1) / np.maximum(n, 1)
    e = S - N * m[:, None]
    G = (N > 0).sum(axis=1)
    se = np.sqrt((e ** 2).sum(axis=1) * G / np.maximum(G - 1, 1)) / np.maximum(n, 1)
    return m, se, np.where(se > 0, m / np.where(se > 0, se, 1), np.nan), n


def label_probs(S, N, harsh_shift, B=4000, seed=5):
    """Probability of each verdict label (placebo and control clauses of SUPPORTED ignored ->
    P(SUPPORTED) is an upper bound). Rules exactly as in research/forward_prereg.md."""
    rng = np.random.default_rng(seed)
    G = len(S)
    m_o, se_o, t_o, n_o = cl_t(S[None, :], N[None, :])
    m_o, se_o, t_o = float(m_o[0]), float(se_o[0]), float(t_o[0])
    out = {}
    for hyp in ("H0_edge_zero", "H1_edge_equals_prior_OOS"):
        idx = rng.integers(0, G, size=(B, FWD_WEEKS))
        Sf, Nf = S[idx], N[idx]
        if hyp.startswith("H0"):
            Sf = Sf - Nf * m_o                               # centre the OOS trades: true mean 0
        m_f, se_f, t_f, n_f = cl_t(Sf, Nf)
        Sp = np.concatenate([np.broadcast_to(S, (B, G)), Sf], axis=1)
        Np = np.concatenate([np.broadcast_to(N, (B, G)), Nf], axis=1)
        m_p, se_p, t_p, _ = cl_t(Sp, Np)
        z_d = (m_f - m_o) / np.sqrt(se_f ** 2 + se_o ** 2)
        contra = (t_f <= -2.0) | (m_p <= 0) | ((m_f < 0) & (z_d <= -2.0))
        supp = ~contra & (m_f > 0) & (m_f - harsh_shift > 0) & (t_f >= 1.0) & (t_p >= 2.0) & (t_p > t_o)
        weak = ~contra & ~supp & ((m_f <= 0) | (t_p <= t_o - 0.30))
        unch = ~contra & ~supp & ~weak
        out[hyp] = {"P_SUPPORTED_upper_bound": round(float(supp.mean()), 3), "P_UNCHANGED": round(float(unch.mean()), 3),
                    "P_WEAKENED": round(float(weak.mean()), 3), "P_CONTRADICTED": round(float(contra.mean()), 3),
                    "P_fwd_avgR_positive": round(float((m_f > 0).mean()), 3),
                    "fwd_avgR_p05_p50_p95": [round(float(x), 3) for x in np.nanpercentile(m_f, [5, 50, 95])],
                    "fwd_n_p05_p50_p95": [int(x) for x in np.percentile(n_f, [5, 50, 95])],
                    "P_tF_week_ge_2": round(float((t_f >= 2).mean()), 3)}
    return out, {"t_week_OOS": round(t_o, 2), "avg_R_OOS": round(m_o, 4)}


def main():
    with ProcessPoolExecutor(2, mp_context=mp.get_context("spawn"), max_tasks_per_child=1) as ex:
        res = list(ex.map(_run, JOBS))
    out = {"note": "computed from bars < 2026-09-01 only (research OOS trades); see research/forward_prereg.md",
           "forward_days": FWD_DAYS, "forward_weeks": FWD_WEEKS, "candidates": {}}
    for pid, variant, tr, trh in res:
        c = PRIMARY[pid]
        verdict_variant = "raw" if pid == "P1" else "harm"
        for uni in ("all20", "main", "holdout"):
            syms = UNIVERSES[uni]
            oos = tr[(tr["t_entry"] >= IS_END) & (tr["t_entry"] < FWD_START) & tr["symbol"].isin(syms)]
            oosh = trh[(trh["t_entry"] >= IS_END) & (trh["t_entry"] < FWD_START) & trh["symbol"].isin(syms)]
            st = stats(oos)
            if st["n"] < 30:
                continue
            per_day = st["n"] / OOS_DAYS
            n_exp = per_day * FWD_DAYS
            deff_w = (st["se_week"] / st["se_naive"]) ** 2
            deff_d = (st["se_day"] / st["se_naive"]) ** 2
            se_exp_naive = st["sd_R"] / math.sqrt(n_exp)
            se_exp_week = se_exp_naive * math.sqrt(deff_w)
            harsh_shift = st["avg_R"] - stats(oosh)["avg_R"]
            S, N = weekly(oos)
            probs, chk = label_probs(S, N, harsh_shift)
            out["candidates"][f"{pid}_{uni}_{variant}"] = {
                "name": c["name"], "universe": uni, "metrics_variant": variant,
                "is_verdict_run": uni == c["verdict_universe"] and variant == verdict_variant,
                "OOS": st, "OOS_harsh_avg_R": stats(oosh)["avg_R"], "harsh_cost_drag_R": round(harsh_shift, 4),
                "OOS_end_marked_trades": int((oos["reason"] == "end").sum()),
                "trades_per_month": round(per_day * 30.44, 1),
                "design_effect_day": round(deff_d, 2), "design_effect_week": round(deff_w, 2),
                "expected_fwd_n": round(n_exp, 1),
                "expected_fwd_se_naive": round(se_exp_naive, 3), "expected_fwd_se_week_clustered": round(se_exp_week, 3),
                "expected_fwd_t_if_edge_equals_OOS": round(st["avg_R"] / se_exp_week, 2),
                "MDE_80pct_power_one_sided_5pct": round(2.487 * se_exp_week, 3),
                "MDE_over_prior_OOS_edge": round(2.487 * se_exp_week / st["avg_R"], 1) if st["avg_R"] > 0 else None,
                "months_needed_for_80pct_power_at_prior_edge":
                    round((2.487 * se_exp_week / st["avg_R"]) ** 2 * FWD_DAYS / 30.44, 0) if st["avg_R"] > 0 else None,
                "label_probabilities_weekly_block_bootstrap": probs, "check": chk,
            }
    path = os.path.join(RESULTS, "forward_prereg_power.json")
    with open(path, "w") as f:
        json.dump(out, f, indent=1)
    for k, v in out["candidates"].items():
        print(k, json.dumps({kk: v[kk] for kk in v if kk not in ("label_probabilities_weekly_block_bootstrap",)}))
        print("   ", json.dumps(v["label_probabilities_weekly_block_bootstrap"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
