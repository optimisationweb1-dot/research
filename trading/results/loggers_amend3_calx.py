#!/usr/bin/env python3
"""Exploratory, NOT adopted (key loggers_amend3): would a finer calendar control remove the residual of A9.16?

Same worlds as loggers_amend3_g2null.py (same generators, seed, window grid). Two candidate regressions, built here
(not in live/analysis), each = the A9r3 G2 regression with the day-of-week effects replaced by:
  cell   : day-of-week x 4h-slot cells (up to 41 indicators; replaces the slot and day-of-week effects);
  slotwk : day of week + separate 4h-slot profiles for Mon-Thu, Friday and Sat-Sun.
Look of day 120 and A9.9 replication on the same world, through gex_eval.regime_test (real placebo, real verdict).
Models: wkend, fri24 (calendar) and markov (independent gamma; size check).

    cd trading && OPENBLAS_NUM_THREADS=1 nice -n 15 python3 results/loggers_amend3_calx.py WORKER NWORKERS
Rows -> results/loggers_amend3_calx_w<k>.csv (resumable).
"""
import os
import sys
import time

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import loggers_amend3_g2null as N  # noqa: E402

C, G, DAY = N.C, N.G, N.DAY
MODELS = ("wkend", "fri24", "markov")


def prep(kind):
    def f(fr, col="neg"):
        with np.errstate(divide="ignore", invalid="ignore"):
            y = np.log(fr["rv_f"].to_numpy(float))
            rest = [np.log(fr["rv_b"].to_numpy(float)), np.log(fr["rv_b24"].to_numpy(float)),
                    np.log(fr["rv_b7d"].to_numpy(float)), fr["below7"].to_numpy(float)]
        slot, dow = fr["slot"].to_numpy(), fr["dow"].to_numpy()
        if kind == "cell":
            cell = dow * 100 + slot
            rest += [(cell == c).astype(float) for c in sorted(set(cell))[1:]]
        else:
            rest += [(dow == d).astype(float) for d in sorted(set(dow))[1:]]
            grp = np.where(dow >= 5, 2, np.where(dow == 4, 1, 0))
            for gq in (0, 1, 2):
                rest += [((slot == s) & (grp == gq)).astype(float) for s in sorted(set(slot))[1:]]
        rest = np.column_stack(rest)
        rest[~np.isfinite(rest)] = np.nan
        y[~np.isfinite(y)] = np.nan
        neg, t = fr[col].to_numpy(float), pd.DatetimeIndex(fr["t"])

        def fit(shift=0, est_only=False):
            x = np.roll(neg, shift) if shift else neg
            return C.ols_cluster(np.column_stack([x, rest]), y, t, est_only=est_only)
        return fit
    return f


def ev(df, p, cutoff, start, kind):
    _r, fr = N.g2(df, p, cutoff, start, "r3")
    d = df[df.index < cutoff]
    t0 = max(d.index[0], start) if start is not None else d.index[0]
    return G.regime_test("G2", "", fr, t0, d.index[-1], prep(kind), G.ECON_RV, 48)


def one(model, coin, t0):
    df, p = N.world(model, coin, t0)
    cut = df.index[0] + 120 * DAY
    row = {"model": model, "coin": coin, "t0": t0.isoformat()}
    for kind in ("cell", "slotwk"):
        r = ev(df, p, cut, None, kind)
        cf = r.get("conf") or {}
        fin, rep_v = r["verdict"], ""
        if r["verdict"] in ("CONFIRMED_STAT", "CANDIDATE"):
            rr = ev(df, p, cut + 120 * DAY, cut, kind)
            rep_v = rr["verdict"]
            fin = "REP_INSUFF_120" if rep_v == "INSUFFICIENT" else C.final_verdict(
                (r["verdict"], cf.get("est")), (rep_v, (rr.get("conf") or {}).get("est")))[0]
        row.update({f"{kind}_look": r["verdict"], f"{kind}_est": cf.get("est"), f"{kind}_t": cf.get("t_day"),
                    f"{kind}_p": cf.get("p"), f"{kind}_rep": rep_v, f"{kind}_final": fin})
    return row


def main():
    k, n = int(sys.argv[1]), int(sys.argv[2])
    path = os.path.join(HERE, f"loggers_amend3_calx_w{k}.csv")
    done = set()
    for f in sorted(os.listdir(HERE)):                      # rows of every worker file (worker count may change)
        if f.startswith("loggers_amend3_calx_w") and f.endswith(".csv"):
            d = pd.read_csv(os.path.join(HERE, f), keep_default_na=False)
            done |= set(zip(d["model"], d["coin"], d["t0"]))
    jobs = [(m, coin, t0) for coin, off in (("BTC", 0), ("ETH", 5)) for t0 in N.starts(coin, off) for m in MODELS]
    jobs.sort(key=lambda j: (j[2].value // 10 ** 9 % 7919, j[0], j[1]))
    t_s, m = time.time(), 0
    for model, coin, t0 in jobs[k::n]:
        if (model, coin, t0.isoformat()) in done:
            continue
        row = one(model, coin, t0)
        pd.DataFrame([row], columns=list(row)).to_csv(path, mode="a", header=not os.path.exists(path), index=False)
        m += 1
        if m % 50 == 0:
            print(f"calx w{k}: {m} runs, {time.time() - t_s:.0f}s", flush=True)
    print(f"done calx w{k}: {m} runs, {time.time() - t_s:.0f}s", flush=True)


if __name__ == "__main__":
    main()
