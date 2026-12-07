"""Cross-check: an independent close-only implementation of P1 written from the spec (no bt.engine, no _mirror)
must reproduce the engine trades of the crossasset run (n, entry dates, R to 1e-9).
    python3 -m strategies.crossasset_indep_check
"""
import math
import os

import numpy as np
import pandas as pd

from strategies import crossasset_run as X

def indep(c, f, s, K=72, z0=0.5, vol=30, stop_days=7, max_bars=60):
    c = np.asarray(c, float); n = len(c)
    lr = np.diff(np.log(c), prepend=np.nan)
    sig = pd.Series(lr).rolling(vol, min_periods=vol // 2).std().to_numpy()
    z = np.full(n, np.nan); z[K:] = (np.log(c[K:]) - np.log(c[:-K])) / (sig[K:] * math.sqrt(K))
    dist = sig * math.sqrt(stop_days)
    out = []; t = 0
    while t < n - 1:
        if not np.isfinite(z[t]) or not np.isfinite(dist[t]) or abs(z[t]) <= z0:
            t += 1; continue
        d = 1 if z[t] > z0 else -1
        stop = c[t] * (1 - d * dist[t])
        k0 = t + 1; entry = c[k0] * (1 + d * s)
        if (d > 0 and entry <= stop) or (d < 0 and entry >= stop):
            t += 1; continue
        if (d > 0 and c[k0] <= stop) or (d < 0 and c[k0] >= stop):        # stopped on the fill bar
            ex, ek, why = stop * (1 - d * s), k0, "stop"
        else:
            k = k0
            while True:
                if k > k0 and ((d > 0 and c[k] <= stop) or (d < 0 and c[k] >= stop)):
                    ex, ek, why = c[k] * (1 - d * s) if c[k] != stop else stop * (1 - d * s), k, "stop"; break
                if k >= n - 1:
                    ex, ek, why = c[k], k, "end"; break
                if k - k0 + 1 >= max_bars or (d > 0 and z[k] < 0) or (d < 0 and z[k] > 0):
                    ex, ek, why = c[k + 1] * (1 - d * s), k + 1, "exit_signal"; break
                k += 1
        R = (d * (ex - entry) - entry * f - ex * f) / abs(entry - stop)
        out.append((t, k0, ek, d, R, why))
        t = ek if ek > t else t + 1
    return out

man = X.manifest()
tr = pd.read_pickle(os.path.join(X.RUN, "trades.pkl"))
for m in ("GOLD", "USDJPY", "US10Y", "COPPER"):
    df = X.load_clean(m); cls = man["markets"][m]["class"]
    for sc in ("zero", "realistic", "harsh"):
        co = X.costs_for(cls, sc)
        mine = indep(df["close"].to_numpy(), co.taker, co.slippage)
        eng = tr[(tr.variant == "P1") & (tr.scenario == sc) & (tr.market == m)]
        same_n = len(mine) == len(eng)
        dR = np.max(np.abs(np.array([x[4] for x in mine]) - eng["R"].to_numpy())) if same_n else None
        same_dates = same_n and all(df.index[x[1]] == e for x, e in zip(mine, eng["t_entry"]))
        print(f"{m:7s} {sc:9s} n indep={len(mine)} engine={len(eng)} entries_equal={same_dates} max|dR|={dR}")
