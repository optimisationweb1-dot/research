#!/usr/bin/env python3
"""loggers_amend2 (amendment A9): power of the day-120 look on REAL 5m prices with planted effects, production test
functions after A9. Effects are planted in the outcomes of what the real code selects (as in the verifier's
results/verify_loggers_amend_power.py, whose design is reused; generators imported read-only):
  L1/L2  +delta on y1h and y4h of every cascade event (liquidations: mechanical 'own', A4 controls). The A9 shuffle
         placebo is computed on the UNMODIFIED data (the effect belongs to the real cascade bars only), 1000 draws.
  W1     y_24h += beta * zF ('ar' signal)          G2  ln RV_forward(4h) += b * neg (Markov gamma sign)
  G1     +delta on y1h of real wall touches (round-strike walls)
Rows carry the numbers for the pre-A9 verdict as well. Resumable: results/loggers_amend2_power_real.csv

    cd trading && OPENBLAS_NUM_THREADS=1 nice -n 15 python3 results/loggers_amend2_power.py --what L,W1,G2,G1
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
from loggers_amend2_null import stats_row  # noqa: E402

from live.analysis import common as C  # noqa: E402
from live.analysis import gex_eval as G  # noqa: E402
from live.analysis import liq_eval as L  # noqa: E402
from live.analysis import whales_eval as W  # noqa: E402

OUT = os.path.join(HERE, "loggers_amend2_power_real.csv")
EFFECTS = {"L": (0.0010, 0.0020, 0.0030), "W1": (0.0025, 0.0050), "G2": (0.14, 0.25), "G1": (0.0010, 0.0020, 0.0030)}
DAYS = 120


def l_power(t0):
    triple = ("BTC", "ETH", "SOL")
    rng = np.random.default_rng(int(t0.value // 10 ** 9) % 99991 + 77)
    t1 = t0 + pd.Timedelta(days=DAYS) - pd.Timedelta(seconds=1)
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
    draws = L.shuffle_placebo(bars, cov, px, list(triple), C.split_bounds(t0, t1)[1], n_draws=L.N_SHUFFLE)
    part = C.part_of(tab0["t"], t0, t1)
    out = []
    for eff in EFFECTS["L"]:
        tab = tab0.copy()
        for col in ("y1h", "y4h"):
            tab[col] = tab[col] + eff
            tab[col + "_set"] = [[s[0] + eff] + list(s[1:]) for s in tab[col + "_set"]]
        for tid, col, h in (("L1", "y1h", 12), ("L2", "y4h", 48)):
            r = L.cascade_test(tid, "", tab, col, t0, t1, 1.0, DAYS, placebo=draws[(3.0, h)])
            cf = r["conf"]
            ok = np.isfinite((tab[col] - tab[col + "_plac"]).to_numpy()) & (part == "CONF")
            ps = L._perm_p_sets(list(tab.loc[ok, col + "_set"]), cf["est"])
            out.append(stats_row(r, {"family_test": "L", "effect": eff, "p_old": ps,
                                     "econ": bool(abs(cf.get("est", 0)) >= L.ECON)}))
    return out


def w1_power(t0):
    rng = np.random.default_rng(int(t0.value // 10 ** 9) % 99991 + 78)
    t1 = t0 + pd.Timedelta(days=DAYS) - pd.Timedelta(minutes=15)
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
    for eff in EFFECTS["W1"]:
        pan = panel0.copy()
        pan["y"] = pan["y"] + eff * np.nan_to_num(pan["zF"])
        r = W.flow_test("W1", "", pan, "zF", t0, t1, 24, 120, 10.0)
        fol = (r.get("conf") or {}).get("follow") or {}
        out.append(stats_row(r, {"family_test": "W1", "effect": eff, "p_old": (r["conf"] or {}).get("p"),
                                 "econ": bool(np.isfinite(fol.get("est", np.nan)) and abs(fol["est"]) >= W.ECON)}))
    return out


def g2_power(t0):
    df, p, _t0, t1 = GW.gamma_df(t0, "markov", 21)
    fr4 = G.regime_frame(df, p, "deribit_BTC.all.net", 48)
    fr4 = fr4[(fr4["t"] >= df.index[0]) & (fr4["t"] < t1)].reset_index(drop=True)
    out = []
    for eff in EFFECTS["G2"]:
        fr = fr4.copy()
        fr["rv_f"] = fr["rv_f"] * np.exp(eff * np.nan_to_num(fr["neg"]))
        r = G.regime_test("G2", "", fr, df.index[0], df.index[-1], G._rv_prep, G.ECON_RV, 48)
        est = r["conf"].get("est", np.nan)
        out.append(stats_row(r, {"family_test": "G2", "effect": eff, "p_old": r["conf"].get("p"),
                                 "econ": bool(np.isfinite(est) and abs(est) >= G.ECON_RV)}))
    return out


def g1_power(t0):
    df, p, t0_, _t1 = GW.gamma_df(t0, "markov", 21, with_levels=True)
    ev = G.touch_events(df, p, "deribit_BTC", G.TYPES)
    tt = pd.DatetimeIndex(ev["t"]) - C.BAR
    ev = ev[np.asarray(tt < t0_ + pd.Timedelta(days=DAYS))].reset_index(drop=True)
    walls = ev[ev["typ"].isin(("call_wall", "put_wall"))].copy()
    out = []
    for eff in EFFECTS["G1"]:
        e = walls.copy()
        e.loc[e["kind"] == "real", "y1h"] += eff
        r = G.touch_test("G1", "", e, df.index[0], df.index[-1])
        est = r["conf"].get("est", np.nan)
        out.append(stats_row(r, {"family_test": "G1", "effect": eff, "p_old": r["conf"].get("p"),
                                 "econ": bool(np.isfinite(est) and abs(est) >= G.ECON_TOUCH)}))
    return out


FUN = {"L": l_power, "W1": w1_power, "G2": g2_power, "G1": g1_power}
STEP = {"L": 30, "W1": 10, "G2": 10, "G1": 10}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--what", default="L,W1,G2,G1")
    a = ap.parse_args()
    done = set()
    if os.path.exists(OUT):
        d = pd.read_csv(OUT)
        done = set(zip(d["family_test"], d["t0"]))
    t_s = time.time()
    for name in a.what.split(","):
        for t0 in pd.date_range("2023-01-28", "2026-07-25", freq=f"{STEP[name]}D", tz="UTC"):
            if (name, t0.isoformat()) in done:
                continue
            rows = FUN[name](t0)
            for r in rows:
                r["t0"] = t0.isoformat()
            pd.DataFrame(rows).to_csv(OUT, mode="a", header=not os.path.exists(OUT), index=False)
        print(name, f"{time.time() - t_s:.0f}s", flush=True)


if __name__ == "__main__":
    main()
