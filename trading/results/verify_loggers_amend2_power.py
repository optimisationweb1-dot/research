#!/usr/bin/env python3
"""Second verifier of A9: power at the day-120 look with effects planted IN PRICES (verifier's own design), real 5m
prices 2023-2026, real test code with the A9 rules (thresholds, floors, liquidation-shuffle placebo with 1000 draws).
  G1  walls 'round': after every real wall touch the next hour drifts +delta in the bounce direction (prices changed,
      touches re-detected on the new prices)
  G2  5m returns in the 4 h after a negative-gamma grid point scaled by exp(b/2) (Markov gamma)
  G3  in negative-gamma hours the next hour gets + c x the previous hour's return (Markov gamma)
  W1  price of each coin drifts beta x zF over the 24 h after each decision (AR null signal): y += beta zF and the
      next day's past-24h return too
  L1/L2 'brk' liquidations; after each cascade the next hour drifts +delta toward reversal (L2 sees the same move)
Resumable CSV verify_loggers_amend2_power.csv.
    cd trading && nice -n 15 python3 results/verify_loggers_amend2_power.py --what g,w --step 12
    cd trading && nice -n 15 python3 results/verify_loggers_amend2_power.py --what l --step 45
"""
import argparse
import os
import sys
import time

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import verify_loggers_amend2_lib as X  # noqa: E402

OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "verify_loggers_amend2_power.csv")
SPECS = {"g": [("G1", 0.002), ("G1", 0.003), ("G2", 0.14), ("G2", 0.25), ("G3", 0.10), ("G3", 0.20)],
         "w": [("W1", 0.0025), ("W1", 0.005)],
         "l": [("L", 0.002), ("L", 0.003)]}


def one(test, size, t0, seed, triple=None):
    rows = []
    if test == "G1":
        df, p, cut = X.gex_frame(t0, 120, "round", seed, levels=True)
        for r in X.g14_tests(df, p, cut, plant_bounce=size):
            if r["id"] == "G1":
                rows.append(X.row("power", "round", t0, 120, seed, r, {"plant": size, "triple": ""}))
    elif test in ("G2", "G3"):
        df, p, cut = X.gex_frame(t0, 120, "markov", seed)
        r2, r3 = X.g23_tests(df, p, cut, plant_rv=size if test == "G2" else 0.0, plant_ac=size if test == "G3" else 0.0)
        rows.append(X.row("power", "markov", t0, 120, seed, r2 if test == "G2" else r3, {"plant": size, "triple": ""}))
    elif test == "W1":
        pan, a, cut = X.w_panel(t0, 120, "ar", seed)
        pan = pan.sort_values(["coin", "t"]).reset_index(drop=True)
        add = size * pan["zF"].fillna(0.0)
        pan["y"] = pan["y"] + add
        pan["past"] = pan["past"] + add.groupby(pan["coin"]).shift(1).fillna(0.0)
        r = X.w_tests(pan, a, cut)[0]
        rows.append(X.row("power", "ar", t0, 120, seed, r, {"plant": size, "triple": ""}))
    else:
        bars, cov, px, a, t1, days = X.l_world(triple, t0, 120, "brk", seed)
        px2 = X.plant_liq(px, bars, cov, triple, size)
        res, _did = X.l_tests(bars, cov, px2, a, t1, days, triple, need_placebo=True)
        for r in res:
            rows.append(X.row("power", "brk", t0, 120, seed, r, {"plant": size, "triple": "+".join(triple)}))
    return rows


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--what", default="g,w")
    ap.add_argument("--step", type=int, default=12)
    a = ap.parse_args()
    done = set()
    if os.path.exists(OUT):
        d = pd.read_csv(OUT)
        done = set(zip(d["test"].str[0], d["plant"].round(6), d["t0"], d["triple"].fillna("") if "triple" in d else [""] * len(d)))
    t_start, k = time.time(), 0
    for what in a.what.split(","):
        for test, size in SPECS[what]:
            triples = X.TRIPLES[:2] if test == "L" else [None]
            for tr in triples:
                for t0 in X.starts(120, a.step, coins=tr or ("BTC", "ETH", "SOL")):
                    key = (test[0], round(size, 6), t0.isoformat(), "+".join(tr) if tr else "")
                    if key in done:
                        continue
                    rows = one(test, size, t0, 1, tr)
                    pd.DataFrame(rows).to_csv(OUT, mode="a", header=not os.path.exists(OUT), index=False)
                    k += 1
                    if k % 10 == 0:
                        print(f"power {what} {k} {time.time() - t_start:.0f}s", flush=True)
    print("done power", k, flush=True)


if __name__ == "__main__":
    main()
