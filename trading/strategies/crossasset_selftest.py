"""Checks of the crossasset code on CRYPTO data only (prereg section 9), run before the holdout.

1. bt.data.load(sym, "1d") + tsmom(K=72, z0=0.5) + simulate(base) reproduces crypto P1
   (FWD 73 trades / +0.457R; OOS+FWD 468 trades / +0.299R, t_week 1.83, results/forward_test.md).
2. The placebo path (_mirror on the prepared arrays, shift u=0) equals tsmom() to 1e-9 in R,
   in OHLC mode and in close-only mode.
3. S3 (declared reference): OHLC execution (entry next open, intrabar stop) vs close-only (O=H=L=C).
4. Dry run of every statistic used by the report on close-only crypto frames (code check only).
"""
import json
import os

import numpy as np
import pandas as pd

from bt.data import HOLDOUT, SYMBOLS, load
from bt.engine import FWD_START, IS_END, simulate
from bt.runner import COST_SCENARIOS
from strategies import crossasset_run as X
from strategies.forward_common import stats as fstats
from strategies.trend_momentum import tsmom


def selftest():
    syms = list(SYMBOLS) + list(HOLDOUT)
    base = COST_SCENARIOS["base"]
    ohlc, conly = {}, {}
    for s in syms:
        df = load(s, "1d")
        ohlc[s] = df[["open", "high", "low", "close"]].copy()
        conly[s] = X.close_frame(df["close"])
    res = {"data_last_bar": str(max(d.index[-1] for d in ohlc.values()).date())}

    # 1. reproduction
    tr = pd.concat([simulate(ohlc[s], tsmom(ohlc[s], **X.RULE), base, None, None, s) for s in syms], ignore_index=True)
    fwd, of = tr[tr["t_entry"] >= FWD_START], tr[tr["t_entry"] >= IS_END]
    st = fstats(of)
    res["repro"] = {"FWD_n": int(len(fwd)), "FWD_avg_R": round(fwd["R"].mean(), 4),
                    "OOSFWD_n": int(len(of)), "OOSFWD_avg_R": round(of["R"].mean(), 4),
                    "OOSFWD_t_naive": st["t_naive"], "OOSFWD_t_week_forward_common": st["t_week"],
                    "expected": {"FWD": [73, 0.457], "OOSFWD": [468, 0.299], "t_naive": 3.04, "t_week": 1.83}}
    mine = X.stats(of, boot=False)
    res["repro"]["OOSFWD_t_week_crossasset_code"] = mine["t_week"]
    res["repro"]["pass"] = bool(len(fwd) == 73 and abs(fwd["R"].mean() - 0.457) < 5e-4 and len(of) == 468
                                and abs(of["R"].mean() - 0.299) < 5e-4 and mine["t_week"] == st["t_week"])

    # 2. identity of the placebo path at u = 0
    worst, nmis = 0.0, 0
    for fr in (ohlc, conly):
        for s in syms:
            a = simulate(fr[s], tsmom(fr[s], **X.RULE), base, None, None, s)
            b = X.run_shift(fr[s], X.prep(fr[s]), 0, base, s)
            if len(a) != len(b):
                nmis += 1
                continue
            if len(a):
                worst = max(worst, float(np.abs(a["R"].to_numpy() - b["R"].to_numpy()).max()))
                assert (a["t_entry"].to_numpy() == b["t_entry"].to_numpy()).all()
    res["identity_u0"] = {"max_abs_dR": worst, "n_mismatch": nmis, "pass": bool(nmis == 0 and worst <= 1e-9)}

    # 3. S3 execution mode on crypto
    tc = pd.concat([simulate(conly[s], tsmom(conly[s], **X.RULE), base, None, None, s) for s in syms], ignore_index=True)
    def m(t, a=None):
        t = t if a is None else t[t["t_entry"] >= a]
        return {"n": int(len(t)), "avg_R": round(t["R"].mean(), 4), "sum_R": round(t["R"].sum(), 1),
                "stop_exits_R_below_minus1_share": round(float((t["R"] < -1.0001).mean()), 3)}
    # same-signal comparison: trades whose signal bar coincides in both modes
    j = tr.merge(tc, on=["symbol", "t_signal", "dir"], suffixes=("_ohlc", "_close"))
    res["S3_crypto"] = {"ohlc_all": m(tr), "close_only_all": m(tc), "ohlc_oos_fwd": m(tr, IS_END), "close_only_oos_fwd": m(tc, IS_END),
                        "diff_avg_R_all_close_minus_ohlc": round(tc["R"].mean() - tr["R"].mean(), 4),
                        "same_signal_pairs": int(len(j)),
                        "same_signal_mean_R_ohlc": round(j["R_ohlc"].mean(), 4), "same_signal_mean_R_close": round(j["R_close"].mean(), 4),
                        "same_signal_mean_diff": round((j["R_close"] - j["R_ohlc"]).mean(), 4),
                        "same_signal_mean_abs_diff": round((j["R_close"] - j["R_ohlc"]).abs().mean(), 4),
                        "costs": "crypto base (taker 0.05%, slippage 0.02%)"}

    # 4. dry run of the report statistics (crypto close-only frames, code check only)
    tcc = X.annotate(tc, "x", "fx", "realistic", "P1")
    tcc["market"] = tc["symbol"].to_numpy()
    s_all = X.stats(tcc)
    per = X.by_period(tcc)
    pf, monthly = X.portfolio(tcc, conly, {s: base.taker for s in syms})
    fake_man = {"markets": {s: {"first": str(conly[s].index[0].date()), "last": str(conly[s].index[-1].date())} for s in syms}}
    corr = X.monthly_R_corr(tcc, fake_man, syms)
    P = X.mop_reference(conly, syms)
    ms, port = X.mop_stats(P)
    pre = {s: X.prep(conly[s]) for s in syms}
    draws = []
    for u in (250, 400, 700):
        trs = [X.run_shift(conly[s], pre[s], u, base, s) for s in syms]
        n = sum(len(t) for t in trs)
        draws.append(sum(float(t["R"].sum()) for t in trs) / n)
    al = pd.concat([X.run_shift(conly[s], pre[s], 0, base, s, mode="long") for s in syms])
    res["dry_run"] = {"stats_keys": sorted(s_all), "t_week_same_as_forward_common": X.stats(tc, boot=False)["t_week"] == fstats(tc)["t_week"],
                      "portfolio": pf, "portfolio_total_R_equals_sum_R": abs(pf["total_R"] - round(tcc["R"].sum(), 1)) < 0.11,
                      "monthly_corr": corr, "mop_portfolio": ms["portfolio"], "placebo_3_draws_avg_R": [round(x, 4) for x in draws],
                      "always_long_n": int(len(al)), "periods": list(per)}
    json.dump(res, open(os.path.join(X.RUN, "selftest.json"), "w"), indent=1, default=str)
    print(json.dumps(res, indent=1, default=str))
