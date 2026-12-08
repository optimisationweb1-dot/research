"""verify_loggers_amend3: EXPLORATORY support for a proposed fix (not a verdict on the frozen rules).
G2 with day-of-week x 4h-slot cell fixed effects (41 dummies; replaces the additive slot + day-of-week dummies of A9.16)
vs the A9r3 regression, on the verifier's calendar-interaction nulls and on a planted effect. REAL gex_eval.evaluate with
gex_eval._rv_prep swapped (regime_test, placebo, thresholds unchanged). Look verdict only (no replication).
    -> results/verify_loggers_amend3_calx.csv"""
import os, sys
import numpy as np, pandas as pd
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import verify_loggers_amend3_lib as A  # noqa: E402
import verify_loggers_amend3_power as PW  # noqa: E402
V, C, G = A.V, A.C, A.G
DAY = pd.Timedelta(days=1)
PATH = os.path.join(HERE, "verify_loggers_amend3_calx.csv")
ORIG = G._rv_prep


def rv_prep_cells(fr, col="neg"):
    with np.errstate(divide="ignore", invalid="ignore"):
        y = np.log(fr["rv_f"].to_numpy(float))
        rest = [np.log(fr["rv_b"].to_numpy(float)), np.log(fr["rv_b24"].to_numpy(float)),
                np.log(fr["rv_b7d"].to_numpy(float)), fr["below7"].to_numpy(float)]
    cell = fr["dow"].to_numpy() * 10 + fr["slot"].to_numpy()
    rest += [(cell == c).astype(float) for c in sorted(np.unique(cell))[1:]]
    rest = np.column_stack(rest)
    rest[~np.isfinite(rest)] = np.nan
    y[~np.isfinite(y)] = np.nan
    neg, t = fr[col].to_numpy(float), pd.DatetimeIndex(fr["t"])

    def fit(shift=0, est_only=False):
        x = np.roll(neg, shift) if shift else neg
        return C.ols_cluster(np.column_stack([x, rest]), y, t, est_only=est_only)
    return fit


def g2(df, prices, cut, variant):
    V.install("gex", df)
    G._rv_prep = ORIG if variant == "A9r3" else rv_prep_cells
    try:
        r = G.evaluate("x", prices, False, cutoff=cut)
    finally:
        G._rv_prep = ORIG
    t = next(x for x in r["tests"] if x["id"] == "G2")
    s = V.summ(t)
    return s["v"], s["t"]


def main():
    starts = list(pd.date_range("2023-02-26", "2025-11-20", freq="20D", tz="UTC"))
    jobs = [("usday", 120), ("usday", 240), ("wkend", 120), ("thuexp", 120), ("plant0.3", 120)]
    rows = []
    for gm, day in jobs:
        for i, t0 in enumerate(starts):
            src = "BTC" if i % 2 == 0 else "ETH"
            sc = 1.0 if src == "BTC" else 20.0
            if gm.startswith("plant"):
                df, al = PW.gex_world("G2", 0.3, t0, i)
            else:
                df = A.g_world(gm, A.LM[i % 3], (src, sc), t0, 250, 31)
                al = {"BTC": (src, sc)}
            prices = V.AliasPrices(al, t0 - 70 * DAY, t0 + 260 * DAY)
            T0 = pd.Timestamp(df.index[0])
            row = {"model": gm, "day": day, "t0": t0.isoformat(), "src": al["BTC"][0]}
            for var in ("A9r3", "cells"):
                v, t = g2(df, prices, T0 + day * DAY, var)
                row[f"{var}_v"], row[f"{var}_t"] = v, t
            rows.append(row)
            print(row, flush=True)
            pd.DataFrame(rows).to_csv(PATH, index=False)
    d = pd.DataFrame(rows)
    print(d.groupby(["model", "day"]).agg(n=("A9r3_t", "size"), t_r3=("A9r3_t", "mean"), t_cells=("cells_t", "mean"),
                                          cand_r3=("A9r3_v", lambda v: v.isin(["CANDIDATE", "CONFIRMED_STAT"]).sum()),
                                          cand_cells=("cells_v", lambda v: v.isin(["CANDIDATE", "CONFIRMED_STAT"]).sum()),
                                          cs_r3=("A9r3_v", lambda v: (v == "CONFIRMED_STAT").sum()),
                                          cs_cells=("cells_v", lambda v: (v == "CONFIRMED_STAT").sum())).round(2))


if __name__ == "__main__":
    main()
