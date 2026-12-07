#!/usr/bin/env python3
"""Verifier: G1-G4 and W1-W2 VERDICTS at the day-120 look under no-information nulls on REAL 5m prices, computed by
the real test functions (gex_eval.touch_events/touch_test/regime_frame/regime_test, whales_eval.flow_test).

Null signals (verifier's own design, no import of synth.py):
  W  'ar'    : zF, zN = persistent AR(1) noise (common factor across coins), independent of prices
     'trend' : zF = z of the past 72h return + noise, zN = z of the past 14-day return (whales follow price; no
               information beyond the past price path; the W regression controls only the past 24h return)
  G23 'markov': net gamma sign = Markov chain, mean regime length 2 days, independent of prices
      'mech'  : net gamma < 0 when BTC is below its trailing 7-day mean (price-only, like put-heavy books in declines)
  G14 'round' : walls = round strikes (500/1000 grid) at random distances from price, reset daily at 08:00 and moved
               outward when crossed; zero gamma = price x (1 + N(0, 1%)) at the reset. No gamma information at all.
Resumable CSV: results/verify_loggers_amend_gwnull.csv

    cd trading && nice -n 15 python3 results/verify_loggers_amend_gwnull.py --what w,g23,g14 --step 10 --seeds 3
"""
import argparse
import math
import os
import sys
import time

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import verify_loggers_amend_lib as V  # noqa: E402

from live.analysis import common as C  # noqa: E402
from live.analysis import gex_eval as G  # noqa: E402
from live.analysis import whales_eval as W  # noqa: E402

OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "verify_loggers_amend_gwnull.csv")
COINS = ("BTC", "ETH", "SOL")
DAYS = 120


def _row(kind, model, t0, seed, r, extra=None):
    conf = r.get("conf") or {}
    tc, which = C.decision_t(conf)
    d = {"kind": kind, "model": model, "t0": t0.isoformat(), "seed": seed, "test": r["id"], "verdict": r["verdict"],
         "est_conf": conf.get("est"), "t_conf": tc, "which": which, "n_weeks": conf.get("n_weeks"),
         "n_days": conf.get("n_days"), "p_conf": conf.get("p"), "est_exp": (r.get("exp") or {}).get("est"),
         "n": r.get("n")}
    d.update(extra or {})
    return d


def ar1(rng, n, phi, k=1):
    e = rng.normal(0, 1, (n, k))
    x = np.zeros((n, k))
    for i in range(n):
        x[i] = (phi * x[i - 1] if i else 0) + e[i]
    return x / np.sqrt(1 / (1 - phi ** 2))


def w_one(t0, model, seed):
    rng = np.random.default_rng(1000 * seed + int(t0.value // 10 ** 9) % 99991)
    t1 = t0 + pd.Timedelta(days=DAYS) - pd.Timedelta(minutes=15)
    rows = []
    days = pd.date_range(t0.ceil("1D"), t1, freq="1D")
    nd = len(days)
    common = ar1(rng, nd, 0.3)[:, 0]
    commonN = ar1(rng, nd, 0.9)[:, 0]
    for ci, coin in enumerate(COINS):
        p = V.px_slice(coin, t0 - pd.Timedelta(days=20), t1 + pd.Timedelta(hours=73))
        o = p["open"]
        oi = o.reindex(days)
        y = np.log(o.reindex(days + pd.Timedelta(hours=24)).to_numpy() / oi.to_numpy())
        past = np.log(oi.to_numpy() / o.reindex(days - pd.Timedelta(hours=24)).to_numpy())
        if model == "ar":
            zF = 0.6 * common + 0.8 * ar1(rng, nd, 0.3)[:, 0]
            zN = 0.6 * commonN + 0.8 * ar1(rng, nd, 0.9)[:, 0]
        else:
            r72 = np.log(oi.to_numpy() / o.reindex(days - pd.Timedelta(hours=72)).to_numpy())
            r14 = np.log(oi.to_numpy() / o.reindex(days - pd.Timedelta(days=14)).to_numpy())
            s72 = pd.Series(r72).shift(1).rolling(14, min_periods=5).std().to_numpy()
            s14 = pd.Series(r14).shift(1).rolling(14, min_periods=5).std().to_numpy()
            zF = r72 / s72 + 0.5 * rng.normal(0, 1, nd)
            zN = r14 / s14 + 0.3 * rng.normal(0, 1, nd)
        zF[:6] = np.nan                              # the signal needs >= 5 days of history
        zN[:6] = np.nan
        rows.append(pd.DataFrame({"t": days, "coin": coin, "zF": zF, "zN": zN, "y": y, "past": past, "n_w": 10.0}))
    panel = pd.concat(rows, ignore_index=True)
    out = []
    for tid, sig in (("W1", "zF"), ("W2", "zN")):
        r = W.flow_test(tid, "", panel, sig, t0, t1, 24, 120, 10.0)
        out.append(_row("w", model, t0, seed, r))
    return out


def gamma_df(t0, model, seed, with_levels=False):
    rng = np.random.default_rng(2000 * seed + int(t0.value // 10 ** 9) % 99991)
    t1 = t0 + pd.Timedelta(days=DAYS) - pd.Timedelta(minutes=15)
    ts = pd.date_range(t0, t1, freq="15min") + pd.Timedelta(seconds=120)
    p = V.px_slice("BTC", t0 - pd.Timedelta(days=10), t1 + pd.Timedelta(hours=6))
    bar = p["open"].reindex(ts.floor("5min")).to_numpy()          # price when the snapshot is taken
    n = len(ts)
    if model == "markov":
        s = np.empty(n)
        cur = 1 if rng.random() < 0.5 else -1
        for j in range(n):
            if rng.random() < 1 / 192:
                cur = -cur
            s[j] = cur
    else:
        ma7 = p["close"].rolling(2016, min_periods=500).mean().shift(1).reindex(ts.floor("5min")).to_numpy()
        s = np.where(bar < ma7, -1.0, 1.0)
    net = s * np.abs(rng.normal(25e6, 8e6, n))
    df = pd.DataFrame({"deribit_BTC.spot": bar, "deribit_BTC.all.net": net}, index=ts)
    if with_levels:
        lv = {(b, t): np.empty(n) for b in G.BUCKETS for t in G.TYPES}
        cur = {}
        for j in range(n):
            x = bar[j]
            if j == 0 or (ts[j].hour == 8 and ts[j].minute < 15):
                for b, step, lo_, hi_ in (("0dte", 500.0, 0.002, 0.012), ("1dte", 1000.0, 0.004, 0.02),
                                          ("all", 1000.0, 0.02, 0.08)):
                    cur[(b, "call_wall")] = math.ceil(x * (1 + rng.uniform(lo_, hi_)) / step) * step
                    cur[(b, "put_wall")] = math.floor(x * (1 - rng.uniform(lo_, hi_)) / step) * step
                    cur[(b, "zero_gamma")] = x * (1 + rng.normal(0, 0.01 if b != "all" else 0.02))
                    cur[(b, "step")] = step
            for b in G.BUCKETS:
                st = cur[(b, "step")]
                if x >= cur[(b, "call_wall")]:
                    cur[(b, "call_wall")] = math.ceil(x * 1.003 / st) * st
                if x <= cur[(b, "put_wall")]:
                    cur[(b, "put_wall")] = math.floor(x * 0.997 / st) * st
                for t in G.TYPES:
                    lv[(b, t)][j] = cur[(b, t)]
        for (b, t), v in lv.items():
            df[f"deribit_BTC.{b}.{t}"] = v
    return df, p, t0, t1


def g23_one(t0, model, seed):
    df, p, t0_, t1 = gamma_df(t0, model, seed)
    out = []
    t0 = df.index[0]
    fr4 = G.regime_frame(df, p, "deribit_BTC.all.net", 48)
    fr1 = G.regime_frame(df, p, "deribit_BTC.all.net", 12)
    fr4 = fr4[(fr4["t"] >= t0) & (fr4["t"] < t1)].reset_index(drop=True)
    fr1 = fr1[(fr1["t"] >= t0) & (fr1["t"] < t1)].reset_index(drop=True)
    r2 = G.regime_test("G2", "", fr4, t0, df.index[-1], G._rv_prep, G.ECON_RV, 48)
    r3 = G.regime_test("G3", "", fr1, t0, df.index[-1], G._ac_prep, G.ECON_AC, 12)
    for r in (r2, r3):
        out.append(_row("g23", model, t0_, seed, r, {"share_neg": (r.get("conf") or {}).get("share_neg")}))
    return out


def g14_one(t0, model, seed):
    df, p, t0_, t1 = gamma_df(t0, "markov", seed, with_levels=True)
    ev = G.touch_events(df, p, "deribit_BTC", G.TYPES)
    t0 = df.index[0]
    if len(ev):
        tt = pd.DatetimeIndex(ev["t"]) - C.BAR
        ev = ev[np.asarray(tt < t0_ + pd.Timedelta(days=DAYS))].reset_index(drop=True)
    walls = ev[ev["typ"].isin(("call_wall", "put_wall"))] if len(ev) else ev
    zg = ev[ev["typ"] == "zero_gamma"] if len(ev) else ev
    out = []
    for tid, e in (("G1", walls), ("G4", zg)):
        r = G.touch_test(tid, "", e, t0, df.index[-1])
        extra = {"n_plac": (r.get("full") or {}).get("n_plac"), "rev_real": r.get("rev_real"), "rev_plac": r.get("rev_plac")}
        out.append(_row("g14", model, t0_, seed, r, extra))
    return out


FUN = {"w": (w_one, ("ar", "trend")), "g23": (g23_one, ("markov", "mech")), "g14": (g14_one, ("round",))}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--what", default="w,g23,g14")
    ap.add_argument("--step", type=int, default=10)
    ap.add_argument("--seeds", type=int, default=3)
    ap.add_argument("--models", default=None)
    ap.add_argument("--out", default=OUT)
    a = ap.parse_args()
    done = set()
    if os.path.exists(a.out):
        d = pd.read_csv(a.out)
        done = set(zip(d["kind"], d["model"], d["t0"], d["seed"]))
    first = max(V.real_px(c).index[0] for c in COINS) + pd.Timedelta(days=21)
    last = min(V.real_px(c).index[-1] for c in COINS) - pd.Timedelta(days=DAYS + 4)
    starts = pd.date_range(first.ceil("1D"), last, freq=f"{a.step}D")
    t_start, k = time.time(), 0
    for what in a.what.split(","):
        fn, models = FUN[what]
        if a.models:
            models = [m for m in a.models.split(",") if m in models]
        for model in models:
            for seed in range(a.seeds):
                for t0 in starts:
                    if (what, model, t0.isoformat(), seed) in done:
                        continue
                    rows = fn(t0, model, seed)
                    pd.DataFrame(rows).to_csv(a.out, mode="a", header=not os.path.exists(a.out), index=False)
                    k += 1
                    if k % 20 == 0:
                        print(f"{what} {model} {k} runs {time.time() - t_start:.0f}s", flush=True)
    print("done", k, f"{time.time() - t_start:.0f}s")


if __name__ == "__main__":
    main()
