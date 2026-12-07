"""verify_crossasset: PAXG spot 24/7 bars vs NBU gold (business days), same period, own implementation.
Source: https://data.binance.vision/data/spot/{monthly,daily}/klines/PAXGUSDT/1d/ (accessed 2026-12-07)."""
import glob
import io
import json
import os
import sys
import zipfile

import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import verify_crossasset_impl as V  # noqa: E402

rows = []
for f in sorted(glob.glob(os.path.join(ROOT, "data", "ext", "verify_crossasset", "paxg", "*.zip"))):
    with zipfile.ZipFile(f) as z:
        rows.append(pd.read_csv(io.BytesIO(z.read(z.namelist()[0])), header=None).iloc[:, :5])
k = pd.concat(rows).drop_duplicates(0)
k.columns = ["t", "open", "high", "low", "close"]
k = k[pd.to_numeric(k["t"], errors="coerce").notna()]
t = k["t"].astype("int64")
t = np.where(t > 1e14, t // 1000, t)  # some archives use microseconds
k.index = pd.to_datetime(t, unit="ms")
k = k.sort_index().astype(float)
o, h, l, c = (k[x].to_numpy() for x in ("open", "high", "low", "close"))
z, sig = V.zscore(c)
out = {"bars": int(len(k)), "first": str(k.index[0].date()), "last": str(k.index[-1].date())}
for sc in ("zero", "realistic"):
    fee, slip = V.costs("GOLD", sc)
    tr = V.simulate(o, h, l, c, z, sig, fee=fee, slip=slip, dates=k.index.to_numpy())
    out[f"paxg_ohlc_{sc}"] = {"n": int(len(tr)), "mean": float(tr["R"].mean())}
    tc = V.simulate(c, c, c, c, z, sig, fee=fee, slip=slip, dates=k.index.to_numpy())
    out[f"paxg_closeonly_{sc}"] = {"n": int(len(tc)), "mean": float(tc["R"].mean())}
g = V.run_market("GOLD", ROOT, "realistic")
g = g[(pd.DatetimeIndex(g["t_entry"]) >= k.index[0]) & (pd.DatetimeIndex(g["t_entry"]) <= k.index[-1])]
out["nbu_gold_same_period_realistic"] = {"n": int(len(g)), "mean": float(g["R"].mean()),
                                         "note": "NBU trades entered in the PAXG window; signals use NBU history before it"}
json.dump(out, open(os.path.join(ROOT, "results", "verify_crossasset_paxg.json"), "w"), indent=1)
print(out)
