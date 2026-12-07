#!/usr/bin/env python3
"""G2 null rates and power under rules A9r3 (A9.16 / F14: day-of-week control) against A9r2 (without it), key
loggers_amend3. Real 5m Binance prices 2023-2026 (BTC and ETH), gamma signs WITHOUT information about future prices.

Every run is one world of LW days of 15-min snapshots. On the same world both rule sets are evaluated:
  r3 = gex_eval._rv_prep as it is now (A9.8 price controls + A9.16 day-of-week dummies, frame column 'dow');
  r2 = the same function on the frame without the 'dow' column, i.e. exactly the A9r2 regression.
Look of day 120 (t0 = first snapshot, t1 = last snapshot before the cutoff, 60/40 split, A9 critical values, all
distinct circular shifts and the placebo floor) and, when the look says CONFIRMED_STAT or CANDIDATE, the A9.9 replication
on (cutoff, cutoff + 120 d] of the SAME world (earlier snapshots and prices feed the trailing windows), final verdict by
common.final_verdict. This mirrors gex_eval.evaluate for G2 (prices from T0 - 2 d, 7-day controls from T0 - 9 d).

Null gamma models (sign only; magnitude |N(25e6, 8e6)|):
  third verifier's generators (results/verify_loggers_amend2_r2_lib.g_world, read-only): wkend (negative from Friday
    08:00 UTC to Monday 00:00 UTC, 15% of 6h blocks flipped), ema14 (close below its 14-day EMA, hysteresis, 10% flips),
    rv1d (24h RV above its 14-day median), ddmed (10-day drawdown above its 30-day median), mkvlong (Markov 4-12 days);
  second verifier's (results/verify_loggers_amend2_lib.gamma_sign, read-only): markov (1-4 days), mech7 (close below its
    7-day mean, 10% flips), mech3 (3-day return < 0), mechvol (7-day RV above its 30-day median);
  own: fri24 (negative for 24 h after the Friday 08:00 UTC expiry, 15% of 6h blocks flipped).
Power: effect planted in PRICES (second verifier's plant_gamma: 5m returns of the 4 h after a negative-gamma grid point
scaled by exp(b / 2), i.e. ln RV + b) with markov gamma (independent of the calendar) and with wkend gamma (aligned with
the calendar: the price the day-of-week control pays).

    cd trading && OPENBLAS_NUM_THREADS=1 nice -n 15 python3 results/loggers_amend3_g2null.py WORKER NWORKERS [null|power]
Resumable: rows go to results/loggers_amend3_g2null.csv (null) / loggers_amend3_g2power.csv (power); done keys skipped.
"""
import os
import sys
import time

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.dirname(HERE))
import verify_loggers_amend2_lib as X2  # noqa: E402  (second verifier: gamma_sign, plant_gamma; read-only)
import verify_loggers_amend2_r2_lib as X3  # noqa: E402  (third verifier: g_world; read-only)

from live.analysis import common as C  # noqa: E402
from live.analysis import gex_eval as G  # noqa: E402

LW = 244                                   # look 120 + replication 120 + settle
DAY = pd.Timedelta(days=1)
SEED = 5                                   # author r2 used 1, verifiers 0 / 1
COL = "deribit_BTC.all.net"
V3_MODELS = ("wkend", "ema14", "rv1d", "ddmed", "mkvlong")
V2_MODELS = ("markov", "mech7", "mech3", "mechvol")
NULL_MODELS = ("wkend", "fri24", "markov", "mech7", "mech3", "mechvol", "ema14", "rv1d", "ddmed", "mkvlong")
POWER = (("markov", 0.25), ("markov", 0.5), ("wkend", 0.5))
STEP = 10


def starts(coin, offset):
    p = X2.real_px(coin)
    first = (p.index[0] + 45 * DAY).ceil("1D") + offset * DAY
    last = p.index[-1] - (LW + 2) * DAY
    return list(pd.date_range(first, last, freq=f"{STEP}D"))


def world(model, coin, t0, seed=SEED):
    """15-min snapshot frame (column COL) of LW days and the 5m price frame from t0 - 45 d."""
    p = X2.px_slice(coin, t0 - 45 * DAY, t0 + (LW + 1) * DAY)
    if model in V3_MODELS:
        df, _alias = X3.g_world(model, "big5k", (coin, 1.0), t0, LW, seed)
        return df[[COL]].copy(), p
    rng = np.random.default_rng(X2.seed_of("amend3", model, coin, t0.isoformat(), seed))
    ts = pd.date_range(t0, t0 + LW * DAY - pd.Timedelta(minutes=15), freq="15min") + pd.Timedelta(seconds=20)
    if model == "fri24":
        how = ts.dayofweek * 24 + ts.hour
        s = np.where((how >= 4 * 24 + 8) & (how < 5 * 24 + 8), -1.0, 1.0)
        blk = np.arange(len(ts)) // 24
        flip = rng.random(blk.max() + 1) < 0.15
        s = np.where(flip[blk], -s, s)
    else:
        s = X2.gamma_sign(model, ts, p, rng)
    return pd.DataFrame({COL: s * np.abs(rng.normal(25e6, 8e6, len(ts)))}, index=ts), p


def _r2_prep(fr, col="neg"):
    """Rules A9r2: the current _rv_prep without the A9.16 day-of-week column."""
    return G._rv_prep(fr.drop(columns=["dow"], errors="ignore"), col)


def g2(df, p, cutoff, start=None, variant="r3"):
    """G2 exactly as gex_eval.evaluate computes it at a look (start None) or a replication (start = look cutoff)."""
    d = df[df.index < cutoff]
    t0_all, t1 = d.index[0], d.index[-1]
    t0 = max(t0_all, start) if start is not None else t0_all
    a, b = (t0_all - 2 * DAY).floor("5min"), (t1 + pd.Timedelta(hours=5)).floor("5min")
    px = p[(p.index >= a) & (p.index <= b)]
    hist = p[(p.index >= (t0_all - G.HIST_PAD).floor("5min")) & (p.index <= b)]
    fr = G.regime_frame(d, px, COL, 48, hist=hist)
    if len(fr):
        t = pd.DatetimeIndex(fr["t"])
        keep = np.asarray(t < cutoff) & (np.asarray(t >= t0) if start is not None else True)
        fr = fr[keep].reset_index(drop=True)
    fit = G._rv_prep if variant == "r3" else _r2_prep
    return G.regime_test("G2", "", fr, t0, t1, fit, G.ECON_RV, 48), fr


def one(model, coin, t0, plant=0.0):
    tw = time.time()
    df, p = world(model, coin, t0)
    if plant:
        p = X2.plant_gamma(p, df, plant, 0.0)
    cut = df.index[0] + 120 * DAY                 # T0 = first record (A7), cutoff T0 + 120 d
    row = {"model": model, "coin": coin, "t0": t0.isoformat(), "plant": plant, "seed": SEED}
    for v in ("r2", "r3"):                             # fixed column set (rows are appended one by one)
        row.update({f"{v}_{k}": None for k in ("look", "est", "t", "p", "tfull", "exp_est", "rep", "rep_est", "final")})
    row.update(phi_trend=None, phi_wkend=None, share_neg_conf=None)
    for v in ("r2", "r3"):
        r, fr = g2(df, p, cut, None, v)
        cf = r.get("conf") or {}
        row.update({f"{v}_look": r["verdict"], f"{v}_est": cf.get("est"), f"{v}_t": cf.get("t_day"),
                    f"{v}_p": cf.get("p"), f"{v}_tfull": (r.get("full") or {}).get("t_day"),
                    f"{v}_exp_est": (r.get("exp") or {}).get("est")})
        if v == "r3":
            row["phi_trend"] = r.get("trend_phi")
            row["phi_wkend"] = r.get("wkend_phi")
            row["share_neg_conf"] = cf.get("share_neg")
        fin, rep_v = r["verdict"], ""
        if r["verdict"] in ("CONFIRMED_STAT", "CANDIDATE"):
            rr, _ = g2(df, p, cut + 120 * DAY, cut, v)
            rep_v = rr["verdict"]
            if rep_v == "INSUFFICIENT":           # A9.9 would try (cutoff, cutoff + 180 d]: not in this world
                fin = "REP_INSUFF_120"
            else:
                fin = C.final_verdict((r["verdict"], cf.get("est")), (rep_v, (rr.get("conf") or {}).get("est")))[0]
            row[f"{v}_rep_est"] = (rr.get("conf") or {}).get("est")
        row.update({f"{v}_rep": rep_v, f"{v}_final": fin})
    row["sec"] = round(time.time() - tw, 2)
    return row


def main():
    k, n = int(sys.argv[1]), int(sys.argv[2])
    kind = sys.argv[3] if len(sys.argv) > 3 else "null"
    path = os.path.join(HERE, f"loggers_amend3_g2{kind}_w{k}.csv")
    done = set()
    if os.path.exists(path):
        d = pd.read_csv(path, keep_default_na=False)
        done = set(zip(d["model"], d["coin"], d["t0"], d["plant"].astype(float)))
    jobs = []
    for coin, off in (("BTC", 0), ("ETH", 5)):
        for t0 in starts(coin, off):
            if kind == "null":
                jobs += [(m, coin, t0, 0.0) for m in NULL_MODELS]
            else:
                jobs += [(m, coin, t0, b) for m, b in POWER]
    jobs.sort(key=lambda j: (j[2].value // 10 ** 9 % 7919, j[0], j[1]))      # interleaved: a stopped run has every model
    jobs = jobs[k::n]
    t_s, m = time.time(), 0
    for model, coin, t0, b in jobs:
        if (model, coin, t0.isoformat(), float(b)) in done:
            continue
        row = one(model, coin, t0, b)
        pd.DataFrame([row], columns=list(row)).to_csv(path, mode="a", header=not os.path.exists(path), index=False)
        m += 1
        if m % 50 == 0:
            print(f"{kind} w{k}: {m} runs, {time.time() - t_s:.0f}s", flush=True)
    print(f"done {kind} w{k}: {m} runs, {time.time() - t_s:.0f}s", flush=True)


if __name__ == "__main__":
    main()
