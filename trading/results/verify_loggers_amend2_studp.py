#!/usr/bin/env python3
"""Second verifier of A9: proposed fix F9 for G2/G3 - circular-shift placebo on the STUDENTIZED statistic (day-clustered
t of each shifted fit) instead of the raw coefficient. Only windows where the placebo can change the verdict are
recomputed (same EXP/CONF sign and |t CONF| >= the A9 candidate value, from verify_loggers_amend2_null_g23.csv); all
other verdicts are unchanged. Writes verify_loggers_amend2_studp.csv.
    cd trading && nice -n 15 python3 results/verify_loggers_amend2_studp.py
"""
import os
import sys

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import verify_loggers_amend2_lib as X  # noqa: E402

from live.analysis import common as C  # noqa: E402
from live.analysis import gex_eval as G  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "verify_loggers_amend2_studp.csv")


def stud_p(fr, t0, t1, hz, prep):
    part = C.part_of(fr["t"], t0, t1, pd.Timedelta(seconds=hz * C.BAR_S))
    sub = fr[part == "CONF"].reset_index(drop=True)
    f = prep(sub, "neg")
    st = f()
    offs = C.shift_offsets(len(sub), int(3 * 86400 / (hz * C.BAR_S)))
    draws = np.array([f(int(s))["t_day"] for s in offs])
    return C.placebo_p(st["t_day"], draws), C.p_floor(draws), st["t_day"]


def main():
    d = pd.read_csv(os.path.join(HERE, "verify_loggers_amend2_null_g23.csv"))
    d = d[d["days"] == 120]
    same = np.sign(d["est_exp"]) == np.sign(d["est_conf"])
    cand = d[same & (d["t_conf"].abs() >= d["t_cand"]) & (d["verdict"] != "INSUFFICIENT")]
    done = set()
    if os.path.exists(OUT):
        o = pd.read_csv(OUT)
        done = set(zip(o["model"], o["t0"], o["test"]))
    print(len(cand), "windows to recompute", flush=True)
    for _, r in cand.iterrows():
        if (r["model"], r["t0"], r["test"]) in done:
            continue
        t0 = pd.Timestamp(r["t0"])
        df, p, cut = X.gex_frame(t0, 120, r["model"], int(r["seed"]))
        px = X._gpx(p, df)
        hz, prep, econ = (48, G._rv_prep, G.ECON_RV) if r["test"] == "G2" else (12, G._ac_prep, G.ECON_AC)
        fr = X._window(G.regime_frame(df, px, "deribit_BTC.all.net", hz), cut, False)
        ps, fl, tc = stud_p(fr, df.index[0], df.index[-1], hz, prep)
        p_need = max(C.P_STAR, fl)
        econ_ok = abs(r["est_conf"]) >= econ
        v = "CONFIRMED_STAT" if (abs(tc) >= r["t_crit"] and ps <= p_need + 1e-12 and econ_ok) else (
            "CANDIDATE" if (abs(tc) >= r["t_cand"] and ps <= C.P_CAND) else "NO_EFFECT")
        row = {"model": r["model"], "t0": r["t0"], "test": r["test"], "verdict_a9": r["verdict"], "p_a9": r["p_conf"],
               "t_conf": tc, "t_check": r["t_conf"], "p_stud": ps, "floor": fl, "verdict_stud": v}
        pd.DataFrame([row]).to_csv(OUT, mode="a", header=not os.path.exists(OUT), index=False)
        print(row, flush=True)


if __name__ == "__main__":
    main()
