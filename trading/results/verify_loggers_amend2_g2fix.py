#!/usr/bin/env python3
"""Second verifier of A9: candidate fixes for G2/G3, tested with the real regime_test (A9 thresholds, all-shift
placebo) under the verifier's gamma nulls and with planted effects (prices changed, verify_loggers_amend2_lib).
Specs (each gives a full verdict through common.verdict):
  A9   the current code (day-clustered t, t_{G-1} critical values, circular-shift placebo p)
  F8   G2 only: + two price-only controls (below7 = price below its trailing 7-day mean, ln trailing 7-day RV)
  BLK  deciding t clustered by 3-day blocks (CR1, critical values t_{G-1} with G = blocks), placebo p as A9
  F8B  F8 + BLK
Resumable CSV verify_loggers_amend2_g2fix.csv.
    cd trading && nice -n 15 python3 results/verify_loggers_amend2_g2fix.py --step 4
"""
import argparse
import math
import os
import sys
import time

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import verify_loggers_amend2_lib as X  # noqa: E402

from live.analysis import common as C  # noqa: E402
from live.analysis import gex_eval as G  # noqa: E402

OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "verify_loggers_amend2_g2fix.csv")
BLOCK = pd.Timedelta(days=3)


def design(fr, kind, extra):
    """(X with the tested column first, y, t) exactly as gex_eval._rv_prep / _ac_prep build them (+ F8 controls)."""
    t = pd.DatetimeIndex(fr["t"])
    neg = fr["neg"].to_numpy(float)
    with np.errstate(divide="ignore", invalid="ignore"):
        if kind == "rv":
            y = np.log(fr["rv_f"].to_numpy(float))
            rest = [np.log(fr["rv_b"].to_numpy(float)), np.log(fr["rv_b24"].to_numpy(float))]
            if extra:
                rest += [np.log(fr["rv_b7d"].to_numpy(float)), fr["below7"].to_numpy(float)]
            slots = sorted(fr["slot"].unique())[1:]
            rest += [(fr["slot"].to_numpy() == s).astype(float) for s in slots]
            Xm = np.column_stack([neg] + rest)
        else:
            r = np.diff(np.log(fr["open"].to_numpy(float)), append=np.nan)
            prev = np.concatenate([[np.nan], r[:-1]])
            Xm, y = np.column_stack([prev * neg, prev, neg]), r
    Xm[~np.isfinite(Xm)] = np.nan
    y = np.where(np.isfinite(y), y, np.nan)
    return Xm, y, t


def prep_factory(kind, extra):
    def prep(fr, col="neg"):
        Xm, y, t = design(fr, kind, extra)

        def fit(shift=0, est_only=False):
            Z = Xm.copy()
            if shift:
                Z[:, 0] = np.roll(Xm[:, 0], shift) if kind == "rv" else np.roll(Xm[:, 0], 0)
                if kind == "ac":
                    negs = np.roll(fr["neg"].to_numpy(float), shift)
                    Z[:, 0] = Xm[:, 1] * negs
                    Z[:, 2] = negs
            return C.ols_cluster(Z, y, t, est_only=est_only)
        return fit
    return prep


def block_t(fr, kind, extra):
    """CR1 t of the tested coefficient with clusters = 3-day blocks from the part's first row; returns (t, G)."""
    Xm, y, t = design(fr, kind, extra)
    ok = np.isfinite(y) & np.isfinite(Xm).all(axis=1)
    Xm, y, t = Xm[ok], y[ok], t[ok]
    n = len(y)
    if n < Xm.shape[1] + 5:
        return float("nan"), 0
    A = np.column_stack([Xm, np.ones(n)])
    keep = [j for j in range(A.shape[1] - 1) if j == 0 or np.ptp(A[:, j]) > 0] + [A.shape[1] - 1]
    A = A[:, keep]
    bread = np.linalg.pinv(A.T @ A)
    beta = bread @ (A.T @ y)
    res = y - A @ beta
    grp = ((t - t[0]) // BLOCK).astype(int)
    ug, inv = np.unique(grp, return_inverse=True)
    g, k = len(ug), A.shape[1]
    if g < 3:
        return float("nan"), g
    S = np.zeros((g, k))
    np.add.at(S, inv, A * res[:, None])
    V = bread @ (S.T @ S) @ bread * (g / (g - 1)) * ((n - 1) / max(n - k, 1))
    se = math.sqrt(max(V[0, 0], 0.0))
    return (float(beta[0] / se) if se > 0 else float("nan")), g


def verdicts(fr, kind, extra, t0, t1, hz, econ_thr):
    prep = prep_factory(kind, extra)
    tid = "G2" if kind == "rv" else "G3"
    r = G.regime_test(tid, "", fr, t0, t1, prep, econ_thr, hz)
    out = {"base": r}
    if r["verdict"] == "INSUFFICIENT":
        out["blk"] = ("INSUFFICIENT", float("nan"), 0, float("nan"))
        return out
    part = C.part_of(fr["t"], t0, t1, pd.Timedelta(seconds=hz * C.BAR_S))
    st = {}
    for name, sub in (("full", fr), ("exp", fr[part == "EXP"]), ("conf", fr[part == "CONF"])):
        tb, g = block_t(sub.reset_index(drop=True), kind, extra)
        s = dict(r[name])
        s.update(t_day=tb, n_days=g, n_weeks=0, t_week=float("nan"))
        st[name] = s
    econ = np.isfinite(st["conf"].get("est", np.nan)) and abs(st["conf"]["est"]) >= econ_thr
    v, _why = C.verdict(st["full"], st["exp"], st["conf"], True, econ)
    tc, g = st["conf"]["t_day"], st["conf"]["n_days"]
    out["blk"] = (v, tc, g, C.t_crit(st["conf"], "day")[0])
    return out


def one(t0, model, seed, plant_rv, plant_ac):
    gm = "markov" if model.startswith("plant") else model
    df, p, cut = X.gex_frame(t0, 120, gm, seed)
    px = X._gpx(p, df)
    if plant_rv or plant_ac:
        px = X.plant_gamma(px, df, plant_rv, plant_ac)
    full = p.copy()
    full.loc[px.index, ["open", "high", "low", "close"]] = px[["open", "high", "low", "close"]].to_numpy()
    r5 = np.log(full["close"]).diff()
    rv7 = (r5 ** 2).rolling(2016, min_periods=2016).sum().shift(1)
    ma7 = full["close"].rolling(2016, min_periods=1000).mean().shift(1)
    t0_, t1 = df.index[0], df.index[-1]
    rows = []
    for kind, hz, econ in (("rv", 48, G.ECON_RV), ("ac", 12, G.ECON_AC)):
        if plant_rv and kind == "ac" or plant_ac and kind == "rv":
            continue
        fr = X._window(G.regime_frame(df, px, "deribit_BTC.all.net", hz), cut, False)
        tt = pd.DatetimeIndex(fr["t"])
        fr["rv_b7d"] = rv7.reindex(tt).to_numpy()
        fr["below7"] = (full["open"].reindex(tt).to_numpy() < ma7.reindex(tt).to_numpy()).astype(float)
        specs = (("A9", False), ("F8", True)) if kind == "rv" else (("A9", False),)
        for spec, extra in specs:
            o = verdicts(fr, kind, extra, t0_, t1, hz, econ)
            r = o["base"]
            v, tb, g, crit = o["blk"]
            rows.append(X.row("g2fix", model, t0, 120, seed, r, {"spec": spec, "plant": plant_rv or plant_ac}))
            rows.append({**rows[-1], "spec": spec + "+BLK", "verdict": v, "t_conf": tb, "G": g, "t_crit": crit})
    return rows


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--step", type=int, default=4)
    ap.add_argument("--models", default="markov,mech7,mechvol,mech3,plantrv0.25,plantac0.2")
    a = ap.parse_args()
    done = set()
    if os.path.exists(OUT):
        d = pd.read_csv(OUT)
        done = set(zip(d["model"], d["t0"]))
    t_start, k = time.time(), 0
    jobs = [(m, t0) for t0 in X.starts(120, a.step) for m in a.models.split(",")]
    for model, t0 in jobs:
        if (model, t0.isoformat()) in done:
            continue
        prv = float(model[7:]) if model.startswith("plantrv") else 0.0
        pac = float(model[7:]) if model.startswith("plantac") else 0.0
        pd.DataFrame(one(t0, model, 0, prv, pac)).to_csv(OUT, mode="a", header=not os.path.exists(OUT), index=False)
        k += 1
        if k % 25 == 0:
            print(f"g2fix {k} {time.time() - t_start:.0f}s", flush=True)
    print("done g2fix", k, flush=True)


if __name__ == "__main__":
    main()
