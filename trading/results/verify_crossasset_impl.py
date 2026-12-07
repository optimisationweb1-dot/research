"""verify_crossasset: independent implementation of the frozen P1 rule (TSMOM 1d, K=72, z0=0.5).

Written from the verbal specification (prereg section 1 + bt.engine fill rules as documented in its docstring),
WITHOUT importing strategies.crossasset_* or strategies.trend_momentum. Only numpy/pandas.

  sigma_t = std (ddof=1) of daily log returns over the last 30 bars (>= 15 valid)
  z_t     = ln(C_t / C_{t-K}) / (sigma_t * sqrt(K))
  flat at close t: z_t > z0 -> long, z_t < -z0 -> short; stop = C_t * (1 -/+ ks * sigma_t * sqrt(7))
  entry   : open of t+1 (+/- slippage, taker fee); skip if the slipped entry is already beyond the stop
            (option skip_raw_beyond=True also skips when the RAW next price is beyond the stop = author's D1 / the bot)
  fill bar: if low/high of the fill bar crosses the stop -> stopped at stop (+slip) on that bar
  later   : stop if low/high crosses -> min(open, stop) for long (gap) (+slip)
            exit at next open (+slip) when z changes sign or after max_bars bars in position
            last bar -> close ("end")
  R       = (dir*(exit-entry) - fee*(entry+exit)) / |entry - stop|
Close-only series are run as O=H=L=C.
"""
import math

import numpy as np
import pandas as pd

CLASS = {"GOLD": "gold", "SILVER": "metal_other", "PLATINUM": "metal_other", "COPPER": "metal_other",
         "WTI": "energy", "BRENT": "energy", "NATGAS": "energy",
         "EURUSD": "fx", "GBPUSD": "fx", "USDJPY": "fx", "USDCHF": "fx", "USDCAD": "fx", "AUDUSD": "fx", "NZDUSD": "fx",
         "SP500": "index", "NASDAQ100": "index", "EUROSTOXX50": "index", "NIKKEI225": "index", "US10Y": "bond"}
PRIMARY = ["GOLD", "SILVER", "PLATINUM", "COPPER", "EURUSD", "GBPUSD", "USDJPY", "USDCHF", "USDCAD", "AUDUSD", "NZDUSD",
           "SP500", "NASDAQ100", "EUROSTOXX50", "NIKKEI225", "US10Y"]
LETTER = ["GOLD", "SILVER", "PLATINUM", "COPPER", "SP500", "NASDAQ100", "EUROSTOXX50", "NIKKEI225", "US10Y"]
APPENDIX = ["WTI", "BRENT", "NATGAS"]
# prereg section 4: (taker fee, slippage) per side
SLIP = {"fx": 0.00005, "gold": 0.0001, "metal_other": 0.0003, "energy": 0.0003, "index": 0.0001, "bond": 0.0001}


def costs(market, scenario):
    if scenario == "zero":
        return 0.0, 0.0
    m = 3.0 if scenario == "harsh" else 1.0
    return 0.0005 * m, SLIP[CLASS[market]] * m


def zscore(close, K=72, vol_bars=30):
    lc = np.log(np.asarray(close, float))
    r = np.r_[np.nan, np.diff(lc)]
    sig = pd.Series(r).rolling(vol_bars, min_periods=vol_bars // 2).std().to_numpy()
    z = np.full(len(lc), np.nan)
    z[K:] = (lc[K:] - lc[:-K]) / (sig[K:] * math.sqrt(K))
    return z, sig


def simulate(o, h, l, c, z, sig, z0=0.5, fee=0.0, slip=0.0, max_bars=60, ks=1.0, stop_bars=7,
             skip_raw_beyond=False, z_entry=None, dates=None):
    """z_entry: optional alternative z used ONLY for entry decisions (placebo); exits use z."""
    n = len(c)
    ze = z if z_entry is None else z_entry
    out = []
    t = 0
    while t < n - 1:
        zt, st = ze[t], sig[t]
        if not (zt == zt and st == st):
            t += 1
            continue
        if zt > z0:
            d = 1
        elif zt < -z0:
            d = -1
        else:
            t += 1
            continue
        dist = ks * st * math.sqrt(stop_bars)
        stop = c[t] * (1 - d * dist)
        k0 = t + 1
        raw = o[k0]
        entry = raw * (1 + d * slip)
        if (d > 0 and entry <= stop) or (d < 0 and entry >= stop):
            t += 1
            continue
        typeA = (d > 0 and raw <= stop) or (d < 0 and raw >= stop)
        if skip_raw_beyond and typeA:
            t += 1
            continue
        if (d > 0 and l[k0] <= stop) or (d < 0 and h[k0] >= stop):
            ex, ek, why = stop * (1 - d * slip), k0, "stop"
        else:
            k = k0
            while True:
                if k > k0 and ((d > 0 and l[k] <= stop) or (d < 0 and h[k] >= stop)):
                    px = min(o[k], stop) if d > 0 else max(o[k], stop)
                    ex, ek, why = px * (1 - d * slip), k, "stop"
                    break
                if k >= n - 1:
                    ex, ek, why = c[k], k, "end"
                    break
                if (k - k0 + 1 >= max_bars) or (d > 0 and z[k] < 0) or (d < 0 and z[k] > 0):
                    ex, ek, why = o[k + 1] * (1 - d * slip), k + 1, "exit"
                    break
                k += 1
        risk = abs(entry - stop)
        R = (d * (ex - entry) - fee * (entry + ex)) / risk
        plan = abs(c[t] - stop)
        out.append((t, k0, ek, d, entry, stop, ex, why, R, typeA,
                    (d * (ex - entry) - fee * (entry + ex)) / plan))
        t = ek
    df = pd.DataFrame(out, columns=["i_sig", "i_entry", "i_exit", "dir", "entry", "stop", "exit", "reason", "R", "typeA", "R_plan"])
    if dates is not None and len(df):
        for col in ("i_sig", "i_entry", "i_exit"):
            df["t_" + col[2:]] = dates[df[col].to_numpy()]
    return df


def load_close(name, root):
    import os
    d = pd.read_csv(os.path.join(root, "data", "ext", "crossasset", "clean", f"{name}.csv"), parse_dates=["date"])
    return d["date"].to_numpy(), d["close"].to_numpy(float)


def run_market(name, root, scenario="realistic", K=72, z0=0.5, skip_raw_beyond=False, close=None, dates=None):
    if close is None:
        dates, close = load_close(name, root)
    z, sig = zscore(close, K=K)
    fee, slip = costs(name, scenario)
    tr = simulate(close, close, close, close, z, sig, z0=z0, fee=fee, slip=slip, skip_raw_beyond=skip_raw_beyond, dates=dates)
    tr.insert(0, "market", name)
    tr["class"] = CLASS[name]
    return tr
