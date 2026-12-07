"""verify_crossasset: extra checks - placebo by period, always-long/short, per-market zero-cost t.
Writes results/verify_crossasset_extra2.json. Uses only results/verify_crossasset_impl.py."""
import json
import os
import sys

import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import verify_crossasset_impl as V  # noqa: E402
import verify_crossasset_stats as S  # noqa: E402

out = {}
# placebo split by entry period (D1, realistic, circular shift, same 500 u as the prereg seed-7 draw)
n_min = min(len(S.DATA[m][1]) for m in V.PRIMARY)
us = np.random.default_rng(7).integers(250, n_min - 250 + 1, size=500)
fact = S.trades(V.PRIMARY, "realistic", d1=True)
fy = pd.DatetimeIndex(fact["t_entry"]).year
vals = {"pre2010": [], "2010_2026": []}
for u in us:
    tot = {"pre2010": [0.0, 0], "2010_2026": [0.0, 0]}
    for m in V.PRIMARY:
        dt, c = S.DATA[m]
        z, sig = V.zscore(c)
        fee, slip = V.costs(m, "realistic")
        tr = V.simulate(c, c, c, c, np.roll(z, int(u)), sig, fee=fee, slip=slip, skip_raw_beyond=True, dates=dt)
        if len(tr):
            y = pd.DatetimeIndex(tr["t_entry"]).year
            for k, msk in (("pre2010", y < 2010), ("2010_2026", y >= 2010)):
                tot[k][0] += float(tr["R"][msk].sum())
                tot[k][1] += int(msk.sum())
    for k in vals:
        vals[k].append(tot[k][0] / max(tot[k][1], 1))
for k, msk in (("pre2010", fy < 2010), ("2010_2026", fy >= 2010)):
    f = float(fact["R"][msk].mean())
    v = np.array(vals[k])
    out[f"placebo_D1_{k}"] = {"fact": f, "placebo_mean": float(v.mean()), "timing": f - float(v.mean()),
                              "p": float((1 + (v >= f).sum()) / 501)}
print(out, flush=True)
# always long / always short (same stop, 60-bar time exit), realistic, engine R and D1
for side in (1, -1):
    for d1 in (False, True):
        R, yrs = [], []
        for m in V.PRIMARY:
            dt, c = S.DATA[m]
            z, sig = V.zscore(c)
            zc = np.where(np.isnan(z), np.nan, float(side))  # constant sign -> never exits on sign
            fee, slip = V.costs(m, "realistic")
            tr = V.simulate(c, c, c, c, zc, sig, fee=fee, slip=slip, skip_raw_beyond=d1, dates=dt)
            R += tr["R"].tolist()
            yrs += pd.DatetimeIndex(tr["t_entry"]).year.tolist()
        R, yrs = np.array(R), np.array(yrs)
        out[f"always_{'long' if side > 0 else 'short'}_{'D1' if d1 else 'engine'}"] = {
            "n": int(len(R)), "mean": float(R.mean()), "mean_2010_2026": float(R[yrs >= 2010].mean())}
# per market zero-cost t (month clusters)
z = S.trades(V.PRIMARY, "zero")
pm = {}
for m, g in z.groupby("market"):
    se, _ = S.cl_se(g["R"], g["month"])
    g10 = g[g["year"] >= 2010]
    pm[m] = {"n": int(len(g)), "mean": float(g["R"].mean()), "t_month": float(g["R"].mean() / se),
             "mean_2010_2026": float(g10["R"].mean()) if len(g10) else None, "n_2010_2026": int(len(g10))}
out["per_market_zero"] = pm
out["zero_markets_t_gt_2"] = int(sum(v["t_month"] > 2 for v in pm.values()))
out["zero_markets_pos_2010_2026"] = f'{sum((v["mean_2010_2026"] or 0) > 0 for v in pm.values() if v["n_2010_2026"])} of {sum(1 for v in pm.values() if v["n_2010_2026"])}'
json.dump(out, open(os.path.join(ROOT, "results", "verify_crossasset_extra2.json"), "w"), indent=1)
print(json.dumps({k: v for k, v in out.items() if k != "per_market_zero"}, indent=1))
for m, v in pm.items():
    print(m, v)
