#!/usr/bin/env python3
"""Verifier: power of the day-120 look for planted effects of the verifier's own design, on REAL 5m prices,
through the real test functions. Effects are planted in the OUTCOMES of the events the real code selects (so the
selection, controls, split, clustering, placebo and verdict are all the production code):
  L1/L2  reversal after each cascade: +delta on y1h and y4h of the event (mechanical 'own' liquidations, A4 controls)
  G1     bounce after each REAL wall touch: +delta on y1h (round-strike walls, see gwnull.py)
  W1     y_24h += beta * zF (zF = AR(1) noise, 'ar' null of gwnull.py); beta in % per 1 sd of the signal
  G2     ln RV_forward(4h) += b * neg (Markov gamma sign)
Writes results/verify_loggers_amend_power.csv (resumable).   cd trading && nice -n 15 python3 results/verify_loggers_amend_power.py
"""
import os
import sys
import time

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import verify_loggers_amend_lib as V  # noqa: E402
import verify_loggers_amend_gwnull as GW  # noqa: E402

from live.analysis import common as C  # noqa: E402
from live.analysis import gex_eval as G  # noqa: E402
from live.analysis import liq_eval as L  # noqa: E402
from live.analysis import whales_eval as W  # noqa: E402

OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "verify_loggers_amend_power.csv")
EFFECTS = {"L1": (0.0, 0.0010, 0.0020, 0.0030), "G1": (0.0, 0.0010, 0.0020, 0.0030), "W1": (0.0, 0.0025, 0.0050),
           "G2": (0.0, 0.14, 0.25)}


def _row(test, eff, t0, r):
    conf = r.get("conf") or {}
    tc, which = C.decision_t(conf)
    return {"test": r["id"], "family_test": test, "effect": eff, "t0": t0.isoformat(), "verdict": r["verdict"],
            "est_conf": conf.get("est"), "t_conf": tc, "which": which, "p_conf": conf.get("p"), "n": r.get("n")}


def l_power(t0, effs):
    triple = ("BTC", "ETH", "SOL")
    rng = np.random.default_rng(int(t0.value // 10 ** 9) % 99991)
    t1 = t0 + pd.Timedelta(days=120) - pd.Timedelta(seconds=1)
    px = {c: V.px_slice(c, t0 - pd.Timedelta(days=2), t1 + pd.Timedelta(hours=5)) for c in triple}
    grid = px["BTC"].index
    px = {c: p.reindex(grid) for c, p in px.items()}
    cov = np.asarray((grid >= t0) & (grid <= t1))
    bars = {}
    for c in triple:
        u = V.mech_liq(px[c], "own", rng)
        for s in ("long", "short"):
            bars[(c, s)] = np.where(cov, u[s], 0.0)
    tab0 = L.cascade_table(bars, cov, px, list(triple))
    out = []
    for eff in effs:
        tab = tab0.copy()
        for col in ("y1h", "y4h"):
            tab[col] = tab[col] + eff
            tab[col + "_set"] = [[s[0] + eff] + list(s[1:]) for s in tab[col + "_set"]]
        for tid, col in (("L1", "y1h"), ("L2", "y4h")):
            out.append(_row("L", eff, t0, L.cascade_test(tid, "", tab, col, t0, t1, 1.0, 120)))
    return out


def g1_power(t0, effs):
    df, p, t0_, t1 = GW.gamma_df(t0, "markov", 0, with_levels=True)
    ev = G.touch_events(df, p, "deribit_BTC", G.TYPES)
    tt = pd.DatetimeIndex(ev["t"]) - C.BAR
    ev = ev[np.asarray(tt < t0_ + pd.Timedelta(days=120))].reset_index(drop=True)
    walls = ev[ev["typ"].isin(("call_wall", "put_wall"))].copy()
    out = []
    for eff in effs:
        e = walls.copy()
        e.loc[e["kind"] == "real", "y1h"] += eff
        out.append(_row("G1", eff, t0, G.touch_test("G1", "", e, df.index[0], df.index[-1])))
    return out


def w1_power(t0, effs):
    rng = np.random.default_rng(int(t0.value // 10 ** 9) % 99991)
    t1 = t0 + pd.Timedelta(days=120) - pd.Timedelta(minutes=15)
    days = pd.date_range(t0.ceil("1D"), t1, freq="1D")
    nd = len(days)
    common = GW.ar1(rng, nd, 0.3)[:, 0]
    rows = []
    for coin in GW.COINS:
        p = V.px_slice(coin, t0 - pd.Timedelta(days=20), t1 + pd.Timedelta(hours=73))
        o = p["open"]
        oi = o.reindex(days)
        y = np.log(o.reindex(days + pd.Timedelta(hours=24)).to_numpy() / oi.to_numpy())
        past = np.log(oi.to_numpy() / o.reindex(days - pd.Timedelta(hours=24)).to_numpy())
        zF = 0.6 * common + 0.8 * GW.ar1(rng, nd, 0.3)[:, 0]
        zF[:6] = np.nan
        rows.append(pd.DataFrame({"t": days, "coin": coin, "zF": zF, "zN": np.nan, "y": y, "past": past, "n_w": 10.0}))
    panel0 = pd.concat(rows, ignore_index=True)
    out = []
    for eff in effs:
        pan = panel0.copy()
        pan["y"] = pan["y"] + eff * np.nan_to_num(pan["zF"])
        out.append(_row("W1", eff, t0, W.flow_test("W1", "", pan, "zF", t0, t1, 24, 120, 10.0)))
    return out


def g2_power(t0, effs):
    df, p, t0_, t1 = GW.gamma_df(t0, "markov", 0)
    fr4 = G.regime_frame(df, p, "deribit_BTC.all.net", 48)
    fr4 = fr4[(fr4["t"] >= df.index[0]) & (fr4["t"] < t1)].reset_index(drop=True)
    out = []
    for eff in effs:
        fr = fr4.copy()
        fr["rv_f"] = fr["rv_f"] * np.exp(eff * np.nan_to_num(fr["neg"]))
        out.append(_row("G2", eff, t0, G.regime_test("G2", "", fr, df.index[0], df.index[-1], G._rv_prep, G.ECON_RV, 48)))
    return out


FUN = {"L1": l_power, "G1": g1_power, "W1": w1_power, "G2": g2_power}


def main():
    done = set()
    if os.path.exists(OUT):
        d = pd.read_csv(OUT)
        done = set(zip(d["family_test"], d["t0"]))
    starts = pd.date_range("2023-01-25", "2026-07-20", freq="30D", tz="UTC")
    t_s = time.time()
    for name, fn in FUN.items():
        key = "L" if name == "L1" else name
        for t0 in starts:
            if (key, t0.isoformat()) in done:
                continue
            rows = fn(t0, EFFECTS[name])
            pd.DataFrame(rows).to_csv(OUT, mode="a", header=not os.path.exists(OUT), index=False)
        print(name, f"{time.time() - t_s:.0f}s", flush=True)


if __name__ == "__main__":
    main()
