#!/usr/bin/env python3
"""loggers_amend2 (amendment A9): VERDICT rates at the day-120 look under no-information nulls on REAL 5m prices,
computed by the production test functions after A9 (F1 critical values, F2 exact shifts, F3 liquidation-shuffle
placebo). For comparison every row also carries the numbers needed to re-derive the pre-A9 verdict (t_week at >= 8
weeks, fixed 3.0 / 2.0, the old placebo: shift draws with repeats / within-set permutation for L).

Null data generators are the independent verifier's (imported read-only, not modified):
  results/verify_loggers_amend_lib.py    real 5m prices, mech_liq(): liquidations = noisy function of price only
  results/verify_loggers_amend_gwnull.py ar1(), gamma_df(): whale / gamma signals without information
Window starts and noise seeds differ from the verifier's and from the A9 prototype (see --step / --offset / --seed0).
Resumable: appends to results/loggers_amend2_null_<what>.csv and skips finished keys.

    cd trading && OPENBLAS_NUM_THREADS=1 nice -n 15 python3 results/loggers_amend2_null.py --what l --models own,brk
    ... --what w      (W1/W2: models ar, trend)
    ... --what g23    (G2/G3: models markov, mech)
    ... --what g14    (G1/G4: round-strike walls, no gamma information)
"""
import argparse
import os
import sys
import time

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.dirname(HERE))
import verify_loggers_amend_lib as V  # noqa: E402
import verify_loggers_amend_gwnull as GW  # noqa: E402

from live.analysis import common as C  # noqa: E402
from live.analysis import gex_eval as G  # noqa: E402
from live.analysis import liq_eval as L  # noqa: E402
from live.analysis import whales_eval as W  # noqa: E402

DAYS = 120
TRIPLES = (("BTC", "ETH", "SOL"), ("XRP", "DOGE", "BNB"), ("ADA", "AVAX", "LINK"), ("LTC", "DOT", "UNI"))


def stats_row(r, extra):
    """Everything needed for the A9 verdict (already in r) and the pre-A9 one."""
    cf, ex = r.get("conf") or {}, r.get("exp") or {}
    t_new, which = C.decision_t(cf)
    tc, tk, g = C.t_crit(cf, which)
    d = {"test": r["id"], "verdict": r["verdict"], "why": r.get("why", ""), "attribution": r.get("attribution", ""),
         "est_conf": cf.get("est"), "est_exp": ex.get("est"), "t_day": cf.get("t_day"), "t_week": cf.get("t_week"),
         "n_days": cf.get("n_days"), "n_weeks": cf.get("n_weeks"), "t_dec": t_new, "which": which, "t_crit": tc,
         "t_crit_cand": tk, "p": cf.get("p"), "p_floor": cf.get("p_floor"), "n": r.get("n")}
    d.update(extra)
    return d


# ------------------------------------------------------------------ W1 / W2

def w_run(t0, model, seed):
    rng = np.random.default_rng(1000 * seed + int(t0.value // 10 ** 9) % 99991 + 31)
    t1 = t0 + pd.Timedelta(days=DAYS) - pd.Timedelta(minutes=15)
    days = pd.date_range(t0.ceil("1D"), t1, freq="1D")
    nd = len(days)
    common, commonN = GW.ar1(rng, nd, 0.3)[:, 0], GW.ar1(rng, nd, 0.9)[:, 0]
    rows = []
    for coin in GW.COINS:
        p = V.px_slice(coin, t0 - pd.Timedelta(days=20), t1 + pd.Timedelta(hours=73))
        o = p["open"]
        oi = o.reindex(days)
        y = np.log(o.reindex(days + pd.Timedelta(hours=24)).to_numpy() / oi.to_numpy())
        past = np.log(oi.to_numpy() / o.reindex(days - pd.Timedelta(hours=24)).to_numpy())
        if model == "ar":
            zF = 0.6 * common + 0.8 * GW.ar1(rng, nd, 0.3)[:, 0]
            zN = 0.6 * commonN + 0.8 * GW.ar1(rng, nd, 0.9)[:, 0]
        else:
            r72 = np.log(oi.to_numpy() / o.reindex(days - pd.Timedelta(hours=72)).to_numpy())
            r14 = np.log(oi.to_numpy() / o.reindex(days - pd.Timedelta(days=14)).to_numpy())
            s72 = pd.Series(r72).shift(1).rolling(14, min_periods=5).std().to_numpy()
            s14 = pd.Series(r14).shift(1).rolling(14, min_periods=5).std().to_numpy()
            zF = r72 / s72 + 0.5 * rng.normal(0, 1, nd)
            zN = r14 / s14 + 0.3 * rng.normal(0, 1, nd)
        zF[:6] = np.nan
        zN[:6] = np.nan
        rows.append(pd.DataFrame({"t": days, "coin": coin, "zF": zF, "zN": zN, "y": y, "past": past, "n_w": 10.0}))
    panel = pd.concat(rows, ignore_index=True)
    out = []
    for tid, sig in (("W1", "zF"), ("W2", "zN")):
        r = W.flow_test(tid, "", panel, sig, t0, t1, 24, 120, 10.0)
        fol = (r.get("conf") or {}).get("follow") or {}
        out.append(stats_row(r, {"econ": bool(np.isfinite(fol.get("est", np.nan)) and abs(fol["est"]) >= W.ECON)}))
    return out


# ------------------------------------------------------------------ G2 / G3 and G1 / G4

def g23_run(t0, model, seed):
    df, p, _t0, t1 = GW.gamma_df(t0, model, seed + 5)
    t0 = df.index[0]
    out = []
    for tid, hz, prep, thr in (("G2", 48, G._rv_prep, G.ECON_RV), ("G3", 12, G._ac_prep, G.ECON_AC)):
        fr = G.regime_frame(df, p, "deribit_BTC.all.net", hz)
        fr = fr[(fr["t"] >= t0) & (fr["t"] < t1)].reset_index(drop=True)
        r = G.regime_test(tid, "", fr, t0, df.index[-1], prep, thr, hz)
        est = (r.get("conf") or {}).get("est", np.nan)
        out.append(stats_row(r, {"econ": bool(np.isfinite(est) and abs(est) >= thr),
                                 "share_neg": (r.get("conf") or {}).get("share_neg")}))
    return out


def g14_run(t0, model, seed):
    df, p, t0_, _t1 = GW.gamma_df(t0, "markov", seed + 5, with_levels=True)
    ev = G.touch_events(df, p, "deribit_BTC", G.TYPES)
    if len(ev):
        tt = pd.DatetimeIndex(ev["t"]) - C.BAR
        ev = ev[np.asarray(tt < t0_ + pd.Timedelta(days=DAYS))].reset_index(drop=True)
    out = []
    for tid, types in (("G1", ("call_wall", "put_wall")), ("G4", ("zero_gamma",))):
        e = ev[ev["typ"].isin(types)] if len(ev) else ev
        r = G.touch_test(tid, "", e, df.index[0], df.index[-1])
        est = (r.get("conf") or {}).get("est", np.nan)
        out.append(stats_row(r, {"econ": bool(np.isfinite(est) and abs(est) >= G.ECON_TOUCH)}))
    return out


# ------------------------------------------------------------------ L1 / L2

def l_run(triple, t0, model, seed):
    rng = np.random.default_rng(seed * 7919 + int(t0.value // 10 ** 9) % 100000 + 101 * len("".join(triple)))
    t1 = t0 + pd.Timedelta(days=DAYS) - pd.Timedelta(seconds=1)
    px = {c: V.px_slice(c, t0 - pd.Timedelta(days=2), t1 + pd.Timedelta(hours=5)) for c in triple}
    grid = px[triple[0]].index
    px = {c: q.reindex(grid) for c, q in px.items()}
    cov = np.asarray((grid >= t0) & (grid <= t1))
    bars = {}
    for c in triple:
        u = V.mech_liq(px[c], model, rng)
        for s in ("long", "short"):
            bars[(c, s)] = np.where(cov, u[s], 0.0)
    tab = L.cascade_table(bars, cov, px, list(triple))
    conf_start = C.split_bounds(t0, t1)[1]
    tt = time.time()
    d200 = L.shuffle_placebo(bars, cov, px, list(triple), conf_start, n_draws=200)
    sec200 = time.time() - tt
    out = []
    for tid, col, h in (("L1", "y1h", 12), ("L2", "y4h", 48)):
        r0 = L.cascade_test(tid, "", tab, col, t0, t1, 1.0, DAYS)
        cf, ex = r0["conf"], r0["exp"]
        same = np.isfinite(cf.get("est", np.nan)) and np.isfinite(ex.get("est", np.nan)) and \
            np.sign(cf["est"]) == np.sign(ex["est"])
        tc, tk, _g = C.t_crit(cf)
        need = same and np.isfinite(cf.get("t_day", np.nan)) and abs(cf["t_day"]) >= tk and r0["verdict"] != "INSUFFICIENT"
        draws = L.shuffle_placebo(bars, cov, px, list(triple), conf_start, n_draws=L.N_SHUFFLE)[(3.0, h)] if need \
            else d200[(3.0, h)]
        r = L.cascade_test(tid, "", tab, col, t0, t1, 1.0, DAYS, placebo=draws)
        p_sets = L._perm_p_sets(list(tab.loc[np.isfinite(tab[col] - tab[col + "_plac"]).to_numpy()
                                             & (C.part_of(tab["t"], t0, t1, pd.Timedelta(seconds=h * C.BAR_S)) == "CONF"),
                                             col + "_set"]), cf["est"]) if len(tab) else np.nan
        out.append(stats_row(r, {"econ": bool(np.isfinite(cf.get("est", np.nan)) and abs(cf["est"]) >= L.ECON),
                                 "p200": L.shuffle_p(cf.get("t_day", np.nan), d200[(3.0, h)]),
                                 "plac_mean": float(np.nanmean(d200[(3.0, h)])), "plac_sd": float(np.nanstd(d200[(3.0, h)])),
                                 "p_sets": p_sets, "draws": len(draws), "events": len(tab),
                                 "matched": r.get("matched_share"), "sec200": round(sec200, 1)}))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--what", required=True, choices=["w", "g23", "g14", "l"])
    ap.add_argument("--models", default=None)
    ap.add_argument("--step", type=int, default=None)
    ap.add_argument("--offset", type=int, default=None, help="days added to the first window start")
    ap.add_argument("--seeds", type=int, default=1)
    ap.add_argument("--seed0", type=int, default=10)
    ap.add_argument("--triples", default="all")
    ap.add_argument("--limit", type=int, default=0, help="stop after this many new runs (0 = all)")
    ap.add_argument("--part", default="", help="suffix of the csv (two processes never append to one file)")
    a = ap.parse_args()
    out = os.path.join(HERE, f"loggers_amend2_null_{a.what}{'_' + a.part if a.part else ''}.csv")
    models = (a.models or {"w": "ar,trend", "g23": "markov,mech", "g14": "round", "l": "own,brk,lev,move1h"}[a.what]).split(",")
    step = a.step or {"w": 5, "g23": 5, "g14": 10, "l": 30}[a.what]
    offset = a.offset if a.offset is not None else {"w": 2, "g23": 2, "g14": 3, "l": 15}[a.what]
    done = set()
    if os.path.exists(out):
        d = pd.read_csv(out)
        done = set(zip(d["model"], d["key"], d["t0"], d["seed"]))
    triples = TRIPLES if a.triples == "all" else tuple(tuple(x.split(",")) for x in a.triples.split(";"))
    jobs = []
    for model in models:
        for seed in range(a.seed0, a.seed0 + a.seeds):
            if a.what == "l":
                for tr in triples:
                    first = max(V.real_px(c).index[0] for c in tr) + pd.Timedelta(days=3 + offset)
                    last = min(V.real_px(c).index[-1] for c in tr) - pd.Timedelta(days=DAYS + 1)
                    jobs += [(model, "+".join(tr), t0, seed) for t0 in pd.date_range(first.ceil("1D"), last, freq=f"{step}D")]
            else:
                first = max(V.real_px(c).index[0] for c in GW.COINS) + pd.Timedelta(days=21 + offset)
                last = min(V.real_px(c).index[-1] for c in GW.COINS) - pd.Timedelta(days=DAYS + 4)
                jobs += [(model, "BTC+ETH+SOL", t0, seed) for t0 in pd.date_range(first.ceil("1D"), last, freq=f"{step}D")]
    t_s, k = time.time(), 0
    for model, key, t0, seed in jobs:
        if (model, key, t0.isoformat(), seed) in done:
            continue
        tt = time.time()
        if a.what == "l":
            rows = l_run(tuple(key.split("+")), t0, model, seed)
        else:
            rows = {"w": w_run, "g23": g23_run, "g14": g14_run}[a.what](t0, model, seed)
        for r in rows:
            r.update(model=model, key=key, t0=t0.isoformat(), seed=seed, sec=round(time.time() - tt, 1))
        pd.DataFrame(rows).to_csv(out, mode="a", header=not os.path.exists(out), index=False)
        k += 1
        if k % 10 == 0:
            print(f"{a.what} {k} runs {time.time() - t_s:.0f}s", flush=True)
        if a.limit and k >= a.limit:
            break
    print("done", a.what, k, f"{time.time() - t_s:.0f}s", flush=True)


if __name__ == "__main__":
    main()
