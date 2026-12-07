"""verify_forward: extra context checks.
  1) How independent are the "7 of 7 PROMISING configs positive" - weekly forward P&L correlation,
     share of the forward sum that comes from shorts and from positions still open.
  2) How unusual is the forward window against rolling 14-week windows of the OOS history (P1, P2, P3).

    python3 results/verify_forward_extra.py
"""
import json
import os
import sys

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import verify_forward_lib as L          # noqa: E402

OUT = os.environ.get("VF_OUT", "/tmp/claude-0/s/914018208470/scratchpad/vf")
FT = os.path.join(L.DATA, "forward", "trades")      # trade lists written by the forward test (12 configs spot-checked)
PROM = {"C_level_4h": "funding_positioning_C_level_4h__main__harm", "smartcrowd_4h": "funding_positioning_R2smartcrowd_4h__main__harm",
        "R3short_1h": "funding_positioning_R3short_1h__main__harm", "R3short_4h": "funding_positioning_R3short_4h__main__harm",
        "emapb_4h": "trend_momentum_b_emapb_4h__main__raw", "tsmom_1d": "trend_momentum_c_tsmom_1d__main__raw",
        "donch_dvol_lo_1h": "trend_momentum_e_regime_1h__main__raw"}


def wk(tr):
    return pd.Series(tr["R"].to_numpy(float), index=pd.DatetimeIndex(L._keys(tr["t_entry"], "W"), tz="UTC")).groupby(level=0).sum()


def main():
    res = {}
    W, info = {}, {}
    for k, job in PROM.items():
        t = pd.read_parquet(os.path.join(FT, job + "__base.parquet"))
        f = t[t["t_entry"] >= L.FWD_START]
        W[k] = wk(f)
        info[k] = {"n": int(len(f)), "sum_R": round(float(f["R"].sum()), 2), "short_n": int((f["dir"] < 0).sum()),
                   "short_sum_R": round(float(f.loc[f["dir"] < 0, "R"].sum()), 2),
                   "long_sum_R": round(float(f.loc[f["dir"] > 0, "R"].sum()), 2),
                   "open_at_end_sum_R": round(float(f.loc[f["reason"] == "end", "R"].sum()), 2),
                   "t_week": L.stats(f)["t_week"]}
    M = pd.DataFrame(W).fillna(0.0)
    C = M.corr()
    res["promising7"] = {"per_config": info, "weekly_corr": {a: {b: round(float(C.loc[a, b]), 2) for b in C.columns} for a in C.index},
                         "mean_offdiag_corr_crowd4": round(float(C.iloc[:4, :4].values[np.triu_indices(4, 1)].mean()), 2),
                         "mean_offdiag_corr_trend3": round(float(C.iloc[4:, 4:].values[np.triu_indices(3, 1)].mean()), 2),
                         "n_with_short_sum_gt_total": int(sum(1 for v in info.values() if v["short_sum_R"] >= v["sum_R"])),
                         "n_positive_without_shorts": int(sum(1 for v in info.values() if v["long_sum_R"] > 0)),
                         "n_with_t_week_ge_2": int(sum(1 for v in info.values() if (v["t_week"] or 0) >= 2))}
    # ---- rolling 14-week windows over the OOS history (verifier's own trades)
    res["rolling14w"] = {}
    for pid, fname, syms in (("P1_all20", "P1_base.parquet", L.ALL20), ("P2_main", "P2_harm_base.parquet", L.MAIN),
                             ("P3_main", "P3_harm_base.parquet", L.MAIN)):
        t = pd.read_parquet(os.path.join(OUT, fname))
        t = t[t["symbol"].isin(syms)]
        _, o, f = L.split(t)
        w = pd.DataFrame({"s": wk(o), "c": pd.Series(1, index=pd.DatetimeIndex(L._keys(o["t_entry"], "W"), tz="UTC")).groupby(level=0).sum()})
        full = pd.date_range(w.index.min(), w.index.max(), freq="7D")
        w = w.reindex(full).fillna(0.0)
        rs, rc = w["s"].rolling(14).sum().dropna(), w["c"].rolling(14).sum().dropna()
        avg = (rs / rc.replace(0, np.nan)).dropna()
        fs, fa = float(f["R"].sum()), float(f["R"].mean())
        res["rolling14w"][pid] = {"n_windows_overlapping": int(len(rs)), "fwd_sum_R": round(fs, 2), "fwd_avg_R": round(fa, 4),
                                  "oos_sum_R_min_p10_p50_p90_max": [round(float(x), 1) for x in np.percentile(rs, [0, 10, 50, 90, 100])],
                                  "oos_avg_R_min_p10_p50_p90_max": [round(float(x), 3) for x in np.percentile(avg, [0, 10, 50, 90, 100])],
                                  "share_oos_windows_sum_ge_fwd": round(float((rs >= fs).mean()), 3),
                                  "share_oos_windows_avg_le_fwd": round(float((avg <= fa).mean()), 3),
                                  "share_oos_windows_sum_lt_0": round(float((rs < 0).mean()), 3)}
    json.dump(res, open(os.path.join(L.HERE, "verify_forward_extra.json"), "w"), indent=1)
    print(json.dumps(res, indent=1))


if __name__ == "__main__":
    main()
