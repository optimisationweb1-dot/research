#!/usr/bin/env python3
"""Second verifier of amendment A9: false verdict rates at the scheduled looks (days 120 / 180 / 240) under the
verifier's OWN no-information nulls on real 5m prices (Binance 2023-2026), through the real test functions with the A9
code (see verify_loggers_amend2_lib). Resumable: appends to verify_loggers_amend2_null_<fam>.csv and skips done keys.

    cd trading && OPENBLAS_NUM_THREADS=1 nice -n 15 python3 results/verify_loggers_amend2_null.py --fam w --days 120 --step 2
    ... --fam l --models brk,wick --step 8
"""
import argparse
import os
import sys
import time

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import verify_loggers_amend2_lib as X  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))


def out_path(fam):
    return os.path.join(HERE, f"verify_loggers_amend2_null_{fam}.csv")


def run_one(fam, model, t0, days, seed, extra_key=None):
    rows = []
    if fam == "w":
        pan, a, cut = X.w_panel(t0, days, model, seed)
        for r in X.w_tests(pan, a, cut):
            rows.append(X.row(fam, model, t0, days, seed, r))
    elif fam == "g23":
        df, p, cut = X.gex_frame(t0, days, model, seed)
        for r in X.g23_tests(df, p, cut):
            rows.append(X.row(fam, model, t0, days, seed, r, {"share_neg": (r.get("conf") or {}).get("share_neg"),
                                                             "trend_phi": r.get("trend_phi")}))
    elif fam == "g14":
        df, p, cut = X.gex_frame(t0, days, model, seed, levels=True)
        for r in X.g14_tests(df, p, cut):
            rows.append(X.row(fam, model, t0, days, seed, r, {"n_plac": (r.get("full") or {}).get("n_plac")}))
    elif fam == "l":
        triple = extra_key
        w = X.l_world(triple, t0, days, model, seed)
        calib = X.seed_of("calib", triple, t0, model, seed) % 10 == 0          # 10%: placebo always (p calibration)
        res, did = X.l_tests(*w, triple, need_placebo=True if calib else "auto")
        for r in res:
            conf = r.get("conf") or {}
            rows.append(X.row(fam, model, t0, days, seed, r, {"triple": "+".join(triple), "placebo": did, "calib": calib,
                                                             "placebo_t_mean": conf.get("placebo_t_mean"),
                                                             "matched": r.get("matched_share"), "events": r.get("n_events_all")}))
    return rows


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--fam", required=True, choices=("w", "g23", "g14", "l"))
    ap.add_argument("--models", default=None)
    ap.add_argument("--days", type=int, default=120)
    ap.add_argument("--step", type=int, default=2)
    ap.add_argument("--seeds", type=int, default=1)
    ap.add_argument("--triples", default="all")
    a = ap.parse_args()
    models = a.models.split(",") if a.models else {"w": X.W_MODELS, "g23": X.G23_MODELS, "g14": X.G14_MODELS,
                                                   "l": X.L_MODELS}[a.fam]
    path = out_path(a.fam)
    done = set()
    if os.path.exists(path):
        d = pd.read_csv(path)
        key = d["triple"] if "triple" in d else ""
        done = set(zip(d["model"], d["t0"], d["days"], d["seed"], key if a.fam == "l" else [""] * len(d)))
    if a.fam == "l":
        triples = X.TRIPLES if a.triples == "all" else tuple(tuple(t.split(",")) for t in a.triples.split(";"))
    else:
        triples = [None]
    jobs = []
    for model in models:
        for seed in range(a.seeds):
            for tr in triples:
                coins = tr if tr else ("BTC", "ETH", "SOL")
                for t0 in X.starts(a.days, a.step, coins=coins):
                    jobs.append((model, t0, seed, tr))
    # interleave models so that a stopped run still has every model
    jobs.sort(key=lambda j: (j[1].value // 10 ** 9 % 7919, j[0]))
    t_start, k = time.time(), 0
    for model, t0, seed, tr in jobs:
        key = (model, t0.isoformat(), a.days, seed, "+".join(tr) if tr else "")
        if key in done:
            continue
        rows = run_one(a.fam, model, t0, a.days, seed, tr)
        pd.DataFrame(rows).to_csv(path, mode="a", header=not os.path.exists(path), index=False)
        k += 1
        if k % 25 == 0:
            print(f"{a.fam} d{a.days} {k} runs {time.time() - t_start:.0f}s", flush=True)
    print("done", a.fam, a.days, k, f"{time.time() - t_start:.0f}s", flush=True)


if __name__ == "__main__":
    main()
