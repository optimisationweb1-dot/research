"""verify_forward step 3e: does the pre-registered circular-shift placebo leak?

np.roll(sig_window, u) puts, for bars i < u, the signal of bar i + (N - u) at bar i: a signal computed
from FUTURE data (lead N - u bars). For u close to N almost the whole window gets a signal from a few
bars ahead (u = N - 1: tomorrow's signal). For a slow signal (P1, z over 72 days) offsets with small
min(u, N - u) are also near-copies of the real strategy, not a null.

This script recomputes every offset (P1: all 95; P2: all 575; P3: all ~2300) with the verifier's own
code and reports p_pl and the "regime" component (placebo mean) under leak-free variants:
  - circ_all          : as pre-registered (all offsets; P2/P3 prereg used 500 random of them)
  - circ_lag_major    : only offsets u <= N/2 (most bars get a PAST signal)
  - circ_gap_g        : only offsets with min(u, N-u) >= g (no near-copies, no short-lead look-ahead)
  - lag_only (P1)     : z2[i] = z[i-u] with the REAL pre-window history, no wrap-around at all
  - lag_only_g (P1)   : the same, u >= g

    python3 results/verify_forward_placebo.py [P1] [P2] [P3]     -> results/verify_forward_placebo.json
"""
import json
import os
import sys

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import verify_forward_lib as L          # noqa: E402
import verify_forward_recompute as RC   # noqa: E402
import verify_forward_stats as S        # noqa: E402

FWD_MS = RC.FWD_MS
OUT_JSON = os.path.join(L.HERE, "verify_forward_placebo.json")


def summarize(actual, draws, offs, N, label_sets):
    a = np.array([d["avg_R"] for d in draws])
    s = np.array([d["sum_R"] for d in draws])
    offs = np.asarray(offs)
    out = {}
    for name, mask in label_sets(offs, N).items():
        if mask.sum() == 0:
            continue
        aa, ss = a[mask], s[mask]
        out[name] = {"offsets": int(mask.sum()),
                     "p_avg_R": round((1 + int((aa >= actual["avg_R"] - 1e-12).sum())) / (1 + len(aa)), 4),
                     "placebo_avg_R_mean": round(float(aa.mean()), 4),
                     "placebo_sum_R_mean": round(float(ss.mean()), 2),
                     "timing_component_sum_R": round(float(actual["sum_R"] - ss.mean()), 2)}
    # mean placebo avg R by distance class (is the upper tail made of leaky offsets?)
    m = np.minimum(offs, N - offs)
    lead_major = offs > N / 2
    out["by_class"] = {
        "lead_major(u>N/2)_mean_avg_R": round(float(a[lead_major].mean()), 4) if lead_major.any() else None,
        "lag_major(u<=N/2)_mean_avg_R": round(float(a[~lead_major].mean()), 4) if (~lead_major).any() else None,
        "top10_offsets": [int(x) for x in offs[np.argsort(-a)[:10]]],
        "share_of_top10pct_with_lead_major": round(float(lead_major[np.argsort(-a)[:max(1, len(a) // 10)]].mean()), 2),
        "min_dist_of_top5": [int(x) for x in m[np.argsort(-a)[:5]]]}
    return out


def sets_for(gaps):
    def f(offs, N):
        m = np.minimum(offs, N - offs)
        d = {"circ_all": np.ones(len(offs), bool), "circ_lag_major": offs <= N / 2}
        for g in gaps:
            d[f"circ_gap_{g}"] = m >= g
            d[f"circ_lag_major_gap_{g}"] = (offs <= N / 2) & (offs >= g)
        return d
    return f


def p1():
    uni = {"all20": L.ALL20, "main": L.MAIN, "holdout": L.HOLD}
    B = {s: L.bars(s, "1d") for s in L.ALL20}
    Z = {s: RC.p1_signals(B[s]) for s in L.ALL20}
    idx = {s: np.flatnonzero(B[s]["t"] >= FWD_MS) for s in L.ALL20}
    N = len(idx["BTCUSDT"])
    assert all(len(v) == N for v in idx.values())
    circ = {s: [] for s in L.ALL20}
    lag = {s: [] for s in L.ALL20}
    for s in L.ALL20:
        z, dist = Z[s]
        for u in range(N):
            z2 = z.copy()
            z2[idx[s]] = np.roll(z[idx[s]], u)
            circ[s].append(S.fwd(RC.p1_run(B[s], z2, dist, sym=s)))
            z3, d3 = z.copy(), dist.copy()
            z3[idx[s]] = z[idx[s] - u]                 # the signal of u days ago: past data only
            d3[idx[s]] = dist[idx[s] - u]
            lag[s].append(S.fwd(RC.p1_run(B[s], z3, d3, sym=s)))
    res = {"N": N}
    for un, syms in uni.items():
        pool = lambda per, u: S.fstat(pd.concat([per[s][u] for s in syms if len(per[s][u])], ignore_index=True))
        act = pool(circ, 0)
        offs = list(range(1, N))
        r = {"actual": {"n": act["n"], "avg_R": round(act["avg_R"], 4), "sum_R": round(act["sum_R"], 2)}}
        r["circular"] = summarize(act, [pool(circ, u) for u in offs], offs, N, sets_for((10, 20, 30)))
        lag_draws = [pool(lag, u) for u in offs]
        a = np.array([d["avg_R"] for d in lag_draws])
        s_ = np.array([d["sum_R"] for d in lag_draws])
        r["lag_only"] = {}
        for g in (1, 10, 20, 30, 72):
            m = np.array(offs) >= g
            r["lag_only"][f"u>={g}"] = {"offsets": int(m.sum()),
                                         "p_avg_R": round((1 + int((a[m] >= act["avg_R"] - 1e-12).sum())) / (1 + m.sum()), 4),
                                         "placebo_avg_R_mean": round(float(a[m].mean()), 4),
                                         "placebo_sum_R_mean": round(float(s_[m].mean()), 2),
                                         "timing_component_sum_R": round(float(act["sum_R"] - s_[m].mean()), 2)}
        r["lag_only"]["avg_R_by_lag_1_5_10_20_40_60_90"] = {u: round(float(a[u - 1]), 3) for u in (1, 5, 10, 20, 40, 60, 90)}
        res[un] = r
    return res


def atr_pid(pid):
    arrays, max_hold, stop_atr, rr = (S.p2_arrays, 18, 2.0, 2.0) if pid == "P2" else (S.p3_arrays, 24, 2.0, 1.5)
    D = {s: arrays(s) for s in L.ALL20}
    warm = pd.Timestamp("2026-07-01", tz="UTC").value // 10 ** 6
    W = {}
    for s in L.ALL20:
        B, sig, stop, tgt, A = D[s]
        i0 = int(np.searchsorted(B["t"], warm))
        Bw = {k: v[i0:] for k, v in B.items()}
        W[s] = (Bw, sig[i0:].copy(), stop[i0:].copy(), tgt[i0:].copy(), A[i0:], np.flatnonzero(Bw["t"] >= FWD_MS))
    N = len(W["BTCUSDT"][5])

    def run(syms, k):
        parts = []
        for s in syms:
            Bw, sig, stop, tgt, A, idx = W[s]
            d = np.roll(sig[idx], k)
            c = Bw["c"][idx]
            sg, sp, tg = sig.copy(), stop.copy(), tgt.copy()
            sg[idx] = d
            sp[idx] = np.where(d != 0, c - d * stop_atr * A[idx], np.nan)
            tg[idx] = np.where(d != 0, c + d * rr * stop_atr * A[idx], np.nan)
            parts.append(S.fast_sim(Bw, sg, sp, tg, max_hold, symbol=s))
        return pd.concat(parts, ignore_index=True)

    res = {"N": N, "max_hold": max_hold}
    offs = list(range(1, N))
    for un, syms in (("main", L.MAIN), ("holdout", L.HOLD)):
        act = S.fstat(run(syms, 0))
        draws = [S.fstat(run(syms, k)) for k in offs]
        r = {"actual": {"n": act["n"], "avg_R": round(act["avg_R"], 4), "sum_R": round(act["sum_R"], 2)}}
        r["circular"] = summarize(act, draws, offs, N, sets_for((max_hold, 2 * max_hold, 6 * max_hold)))
        # the pre-registered 500-random draw, for reference (same seed as the forward test cannot be known; ours)
        rng = np.random.default_rng(S.SEED)
        pick = rng.choice(np.arange(N - 1), size=min(500, N - 1), replace=False)
        a = np.array([draws[i]["avg_R"] for i in pick])
        r["random500_p_avg_R"] = round((1 + int((a >= act["avg_R"] - 1e-12).sum())) / (1 + len(a)), 4)
        res[un] = r
    return res


if __name__ == "__main__":
    out = {}
    if os.path.exists(OUT_JSON):
        out = json.load(open(OUT_JSON))
    for p in (sys.argv[1:] or ["P1", "P2", "P3"]):
        out[p] = p1() if p == "P1" else atr_pid(p)
        with open(OUT_JSON, "w") as fh:
            json.dump(out, fh, indent=1)
        print(p, "done", flush=True)
