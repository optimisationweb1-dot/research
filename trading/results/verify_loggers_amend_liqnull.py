#!/usr/bin/env python3
"""Verifier: L1/L2 VERDICTS (not only t) under mechanical no-information nulls on real 5m prices.

For each coin triple, 120-day window (the day-120 look of A7: EXP/CONF 60/40 of [T0, cutoff)), noise seed and
liquidation model (verify_loggers_amend_lib.mech_liq: liquidations are a noisy function of price only), the REAL code
builds cascades (liq_eval.cascade_table with the amended past-only controls, A4) and runs liq_eval.cascade_test
(clustered t, within-set permutation p, minimums, verdict). Resumable: appends to the CSV and skips done keys.

    cd trading && nice -n 15 python3 results/verify_loggers_amend_liqnull.py --models own,brk,lev,move1h --step 60 --seeds 2
"""
import argparse
import os
import sys
import time

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import verify_loggers_amend_lib as V  # noqa: E402

from live.analysis import common as C  # noqa: E402
from live.analysis import liq_eval as L  # noqa: E402

TRIPLES = (("BTC", "ETH", "SOL"), ("XRP", "DOGE", "BNB"), ("ADA", "AVAX", "LINK"), ("LTC", "DOT", "UNI"))
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "verify_loggers_amend_liqnull.csv")


def one(triple, t0, model, seed, matcher="A4", days=120):
    rng = np.random.default_rng(seed * 7919 + int(t0.value // 10 ** 9) % 100000 + hash(triple) % 1000)
    cutoff = t0 + pd.Timedelta(days=days)
    t1 = cutoff - pd.Timedelta(seconds=1)
    px = {c: V.px_slice(c, t0 - pd.Timedelta(days=2), t1 + pd.Timedelta(hours=5)) for c in triple}
    grid = px[triple[0]].index
    px = {c: p.reindex(grid) for c, p in px.items()}
    covered = np.asarray((grid >= t0) & (grid <= t1))
    bars = {}
    for c in triple:
        u = V.mech_liq(px[c], model, rng)
        for side in ("long", "short"):
            bars[(c, side)] = np.where(covered, u[side], 0.0)
    m = L.match_controls if matcher == "A4" else L.match_placebo_v0
    tab = L.cascade_table(bars, covered, px, list(triple), matcher=m)
    rows = []
    for tid, col in (("L1", "y1h"), ("L2", "y4h")):
        r = L.cascade_test(tid, "", tab, col, t0, t1, 1.0, days)
        conf = r.get("conf") or {}
        tc, which = C.decision_t(conf)
        rows.append({"model": model, "matcher": matcher, "triple": "+".join(triple), "t0": t0.isoformat(), "seed": seed,
                     "test": tid, "verdict": r["verdict"], "est_conf": conf.get("est"), "t_conf": tc, "which": which,
                     "t_day_conf": conf.get("t_day"), "t_week_conf": conf.get("t_week"), "n_weeks": conf.get("n_weeks"),
                     "p_conf": conf.get("p"), "est_exp": (r.get("exp") or {}).get("est"),
                     "t_full": (r.get("full") or {}).get("t_day"), "n": r.get("n"), "events": len(tab),
                     "matched": r.get("matched_share"), "attribution": r.get("attribution", "")})
    return rows


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--models", default="own,brk,lev,move1h")
    ap.add_argument("--step", type=int, default=60)
    ap.add_argument("--seeds", type=int, default=2)
    ap.add_argument("--triples", default="all")
    ap.add_argument("--matcher", default="A4")
    ap.add_argument("--out", default=OUT)
    a = ap.parse_args()
    triples = TRIPLES if a.triples == "all" else tuple(tuple(x.split(",")) for x in a.triples.split(";"))
    done = set()
    if os.path.exists(a.out):
        d = pd.read_csv(a.out)
        done = set(zip(d["model"], d["matcher"], d["triple"], d["t0"], d["seed"]))
    t_start = time.time()
    k = 0
    for model in a.models.split(","):
        for tr in triples:
            first = max(V.real_px(c).index[0] for c in tr) + pd.Timedelta(days=3)
            last = min(V.real_px(c).index[-1] for c in tr) - pd.Timedelta(days=121)
            for t0 in pd.date_range(first.ceil("1D"), last, freq=f"{a.step}D"):
                for seed in range(a.seeds):
                    key = (model, a.matcher, "+".join(tr), t0.isoformat(), seed)
                    if key in done:
                        continue
                    rows = one(tr, t0, model, seed, a.matcher)
                    pd.DataFrame(rows).to_csv(a.out, mode="a", header=not os.path.exists(a.out), index=False)
                    k += 1
                    if k % 10 == 0:
                        print(f"{k} runs, {time.time() - t_start:.0f}s", flush=True)
    print("done", k, f"{time.time() - t_start:.0f}s")


if __name__ == "__main__":
    main()
