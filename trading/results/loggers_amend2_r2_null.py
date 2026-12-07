#!/usr/bin/env python3
"""Null study and power of amendment A9 round 2 (A9.8-A9.12, key loggers_amend2_r2) on REAL 5m Binance prices 2023-2026.

Signal generators: the second verifier's (results/verify_loggers_amend2_lib.py, imported READ-ONLY; nothing of it is
changed). Verdicts: the real analysis code of this round, called as gex_eval / whales_eval / liq_eval .evaluate() call it
at a scheduled look (t0 = first record, t1 = last record before the cutoff, 60/40 split, A9 critical values, placebo
floors, A9.3 shuffle placebo when it can change the verdict). G2/G3 go through regime_frame(..., hist=) with the A9.8
price controls exactly as gex_eval.evaluate builds them (prices from T0 - 9 days).

The window grid is shifted against the verifier's (offset in days), so the windows are new; the step divides 120, so
the look of a window starting at s pairs with the day-120 window starting at s + look day = its A9.9 replication.

    cd trading && OPENBLAS_NUM_THREADS=1 nice -n 15 python3 results/loggers_amend2_r2_null.py --fam w --days 120 --step 2
    ... --fam g23 --step 2 ; --fam g14 --step 4 ; --fam l --step 12 --offset 6
    ... --power g,w --step 6 ; --power l --step 30
Resumable: rows are appended to loggers_amend2_r2_null_<fam>.csv / loggers_amend2_r2_power.csv; finished keys are skipped.
"""
import argparse
import os
import sys
import time

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import verify_loggers_amend2_lib as X  # noqa: E402  (read-only import of the verifier's generators)

from live.analysis import common as C  # noqa: E402
from live.analysis import gex_eval as G  # noqa: E402

SEED = 1                                   # the verifier used seed 0
POWER = {"g": [("G1", 0.002), ("G1", 0.003), ("G2", 0.14), ("G2", 0.25), ("G3", 0.10), ("G3", 0.20)],
         "w": [("W1", 0.0025), ("W1", 0.005)],
         "l": [("L", 0.002), ("L", 0.003)]}


def out_path(name):
    return os.path.join(HERE, f"loggers_amend2_r2_{name}.csv")


def starts(days, step, offset, coins=("BTC", "ETH", "SOL")):
    return [t + pd.Timedelta(days=offset) for t in X.starts(days + offset, step, coins=coins)]


def g23(df, p, cut, plant_rv=0.0, plant_ac=0.0):
    """G2 / G3 as gex_eval.evaluate computes them at a look (A9.8: hist from T0 - 9 days for the 7-day controls)."""
    px = X._gpx(p, df)
    lo = (df.index[0] - G.HIST_PAD).floor("5min")
    hist = p[(p.index >= lo) & (p.index <= px.index[-1])]
    if plant_rv or plant_ac:
        px = X.plant_gamma(px, df, plant_rv, plant_ac)
        hist = hist.copy()
        hist.loc[px.index, ["open", "high", "low", "close"]] = px[["open", "high", "low", "close"]].to_numpy()
    t0, t1 = df.index[0], df.index[-1]
    fr4 = X._window(G.regime_frame(df, px, "deribit_BTC.all.net", 48, hist=hist), cut, False)
    fr1 = X._window(G.regime_frame(df, px, "deribit_BTC.all.net", 12, hist=hist), cut, False)
    return [G.regime_test("G2", "", fr4, t0, t1, G._rv_prep, G.ECON_RV, 48),
            G.regime_test("G3", "", fr1, t0, t1, G._ac_prep, G.ECON_AC, 12)]


def run_null(fam, model, t0, days, triple=None):
    rows = []
    if fam == "w":
        pan, a, cut = X.w_panel(t0, days, model, SEED)
        for r in X.w_tests(pan, a, cut):
            rows.append(X.row(fam, model, t0, days, SEED, r))
    elif fam == "g23":
        df, p, cut = X.gex_frame(t0, days, model, SEED)
        for r in g23(df, p, cut):
            rows.append(X.row(fam, model, t0, days, SEED, r, {"share_neg": (r.get("conf") or {}).get("share_neg")}))
    elif fam == "g14":
        df, p, cut = X.gex_frame(t0, days, model, SEED, levels=True)
        for r in X.g14_tests(df, p, cut):
            rows.append(X.row(fam, model, t0, days, SEED, r))
    else:
        w = X.l_world(triple, t0, days, model, SEED)
        res, did = X.l_tests(*w, triple, need_placebo="auto")
        for r in res:
            rows.append(X.row(fam, model, t0, days, SEED, r, {"triple": "+".join(triple), "placebo": did}))
    return rows


def run_power(test, size, t0, triple=None):
    rows = []
    if test == "G1":
        df, p, cut = X.gex_frame(t0, 120, "round", SEED, levels=True)
        rows += [X.row("power", "round", t0, 120, SEED, r, {"plant": size, "triple": ""})
                 for r in X.g14_tests(df, p, cut, plant_bounce=size) if r["id"] == "G1"]
    elif test in ("G2", "G3"):
        df, p, cut = X.gex_frame(t0, 120, "markov", SEED)
        r2, r3 = g23(df, p, cut, plant_rv=size if test == "G2" else 0.0, plant_ac=size if test == "G3" else 0.0)
        rows.append(X.row("power", "markov", t0, 120, SEED, r2 if test == "G2" else r3, {"plant": size, "triple": ""}))
    elif test == "W1":
        pan, a, cut = X.w_panel(t0, 120, "ar", SEED)
        pan = pan.sort_values(["coin", "t"]).reset_index(drop=True)
        add = size * pan["zF"].fillna(0.0)
        pan["y"] = pan["y"] + add
        pan["past"] = pan["past"] + add.groupby(pan["coin"]).shift(1).fillna(0.0)
        rows.append(X.row("power", "ar", t0, 120, SEED, X.w_tests(pan, a, cut)[0], {"plant": size, "triple": ""}))
    else:
        bars, cov, px, a, t1, days = X.l_world(triple, t0, 120, "brk", SEED)
        px2 = X.plant_liq(px, bars, cov, triple, size)
        res, _did = X.l_tests(bars, cov, px2, a, t1, days, triple, need_placebo="auto")
        rows += [X.row("power", "brk", t0, 120, SEED, r, {"plant": size, "triple": "+".join(triple)}) for r in res]
    return rows


def _append(path, rows):
    if rows:
        pd.DataFrame(rows).to_csv(path, mode="a", header=not os.path.exists(path), index=False)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--fam", choices=("w", "g23", "g14", "l"))
    ap.add_argument("--power", default=None, help="comma list of g,w,l")
    ap.add_argument("--models", default=None)
    ap.add_argument("--days", type=int, default=120)
    ap.add_argument("--step", type=int, default=2)
    ap.add_argument("--offset", type=int, default=1)
    ap.add_argument("--triples", type=int, default=4)
    a = ap.parse_args()
    t_start, k = time.time(), 0
    if a.power:
        path = out_path("power")
        done = set()
        if os.path.exists(path):
            d = pd.read_csv(path, keep_default_na=False)
            done = set(zip(d["test"].str[0], d["plant"].astype(float).round(6), d["t0"], d["triple"]))
        for what in a.power.split(","):
            for test, size in POWER[what]:
                for tr in (X.TRIPLES[:2] if test == "L" else [None]):
                    for t0 in starts(120, a.step, a.offset, coins=tr or ("BTC", "ETH", "SOL")):
                        key = (test[0], round(size, 6), t0.isoformat(), "+".join(tr) if tr else "")
                        if key in done:
                            continue
                        _append(path, run_power(test, size, t0, tr))
                        k += 1
                        if k % 25 == 0:
                            print(f"power {what} {k} {time.time() - t_start:.0f}s", flush=True)
        print("done power", a.power, k, f"{time.time() - t_start:.0f}s", flush=True)
        return
    fam = a.fam
    models = a.models.split(",") if a.models else {"w": X.W_MODELS, "g23": X.G23_MODELS, "g14": X.G14_MODELS,
                                                   "l": X.L_MODELS}[fam]
    path = out_path("null_" + fam)
    done = set()
    if os.path.exists(path):
        d = pd.read_csv(path, keep_default_na=False)
        done = set(zip(d["model"], d["t0"], d["days"].astype(int), d["triple"] if "triple" in d else [""] * len(d)))
    triples = X.TRIPLES[:a.triples] if fam == "l" else [None]
    jobs = [(m, t0, tr) for m in models for tr in triples
            for t0 in starts(a.days, a.step, a.offset, coins=tr or ("BTC", "ETH", "SOL"))]
    jobs.sort(key=lambda j: (j[1].value // 10 ** 9 % 7919, j[0]))       # interleaved: a stopped run has every model
    for model, t0, tr in jobs:
        if (model, t0.isoformat(), a.days, "+".join(tr) if tr else "") in done:
            continue
        _append(path, run_null(fam, model, t0, a.days, tr))
        k += 1
        if k % 50 == 0:
            print(f"{fam} d{a.days} {k} runs {time.time() - t_start:.0f}s", flush=True)
    print("done", fam, a.days, k, f"{time.time() - t_start:.0f}s", flush=True)


if __name__ == "__main__":
    main()
