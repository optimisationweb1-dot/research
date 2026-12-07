"""Shared helpers of the independent verifier of the 2026-12-07 loggers amendment (key verify_loggers_amend).

Written from scratch by the verifier; it does NOT import live/analysis/synth.py. It imports only the analysis code
under test (live.analysis.{common,liq_eval,gex_eval,whales_eval,run_all}).
Real 5m prices: trading/data/klines/5m/<COIN>USDT.parquet (Binance USDT-M perps, 2023-01-01 .. 2026-12-05).
"""
import math
import os
import sys

import numpy as np
import pandas as pd

TRADING = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if TRADING not in sys.path:
    sys.path.insert(0, TRADING)

KL = os.path.join(TRADING, "data", "klines", "5m")
_PX = {}


def real_px(coin):
    """Full 5m OHLC frame of a coin, index = bar open (UTC), on a complete 5m grid."""
    if coin not in _PX:
        d = pd.read_parquet(os.path.join(KL, f"{coin}USDT.parquet"), columns=["open_time", "open", "high", "low", "close"])
        d.index = pd.to_datetime(d.pop("open_time"), unit="ms", utc=True)
        d.index.name = None
        d = d[~d.index.duplicated()].sort_index().astype(float)
        grid = pd.date_range(d.index[0], d.index[-1], freq="5min")
        _PX[coin] = d.reindex(grid)
    return _PX[coin]


def px_slice(coin, start, end):
    p = real_px(coin)
    return p[(p.index >= start) & (p.index <= end)]


class FramePrices:
    """Duck-typed stand-in for common.Prices (only .get/.used/.notes are used by the evaluators)."""

    def __init__(self, frames):
        self.frames = frames
        self.used = {k: "verifier" for k in frames}
        self.notes = []

    def get(self, base, start, end):
        p = self.frames.get(base)
        if p is None:
            return pd.DataFrame(columns=["open", "high", "low", "close", "volume"], index=pd.DatetimeIndex([], tz="UTC"))
        start, end = pd.Timestamp(start).floor("5min"), pd.Timestamp(end).floor("5min")
        out = p[(p.index >= start) & (p.index <= end)]
        grid = pd.date_range(out.index[0], out.index[-1], freq="5min") if len(out) else out.index
        return out.reindex(grid)


# ------------------------------------------------------------------ mechanical liquidation models (price-only)

def mech_liq(px, model, rng):
    """USD liquidated per 5m bar {'long': arr, 'short': arr} as a function of PRICE ONLY (no information beyond the
    price path up to and including the bar). Models:
      own   - own-bar move in trailing-sigma units, cubic (like the review / author)
      brk   - break of the trailing 24h low (longs) / high (shorts): size ~ penetration depth in sigma units
      lev   - own-bar move x 'leverage build-up' = 1 + bars since the last |x| > 3 bar / 288 (capped at 5)
      move1h- 1h move (12 bars) in sigma units, cubic: the bar that completes a large 1h move liquidates"""
    o, h, lo, c = (px[k].to_numpy(float) for k in ("open", "high", "low", "close"))
    n = len(c)
    r = np.r_[np.nan, np.diff(np.log(c))]
    sig = pd.Series(r).shift(1).rolling(288, min_periods=144).std().to_numpy()
    x = r / sig
    noise = rng.lognormal(0, 0.8, (2, n))
    bg = rng.lognormal(math.log(4000), 1.0, (2, n)) * (rng.random((2, n)) < 0.5)
    out = {}
    if model == "own":
        for i, (side, s) in enumerate((("long", -1), ("short", 1))):
            z = np.nan_to_num(np.maximum(0, s * x))
            out[side] = bg[i] + 3e4 * z ** 3 * noise[i]
    elif model == "brk":
        lmin = pd.Series(lo).shift(1).rolling(288, min_periods=144).min().to_numpy()
        hmax = pd.Series(h).shift(1).rolling(288, min_periods=144).max().to_numpy()
        with np.errstate(invalid="ignore", divide="ignore"):
            pen_l = np.nan_to_num(np.maximum(0, np.log(lmin / lo)) / sig)
            pen_s = np.nan_to_num(np.maximum(0, np.log(h / hmax)) / sig)
        out["long"] = bg[0] + 4e5 * pen_l ** 1.5 * noise[0]
        out["short"] = bg[1] + 4e5 * pen_s ** 1.5 * noise[1]
    elif model == "lev":
        big = np.abs(np.nan_to_num(x)) > 3
        since = np.zeros(n)
        last = -10 ** 9
        for k in range(n):
            since[k] = min(k - last, 4 * 288)
            if big[k]:
                last = k
        lev = 1 + since / 288
        for i, (side, s) in enumerate((("long", -1), ("short", 1))):
            z = np.nan_to_num(np.maximum(0, s * x))
            out[side] = bg[i] + 1.2e4 * lev * z ** 3 * noise[i]
    elif model == "move1h":
        r12 = np.r_[[np.nan] * 12, np.log(c[12:] / c[:-12])]
        x12 = r12 / (sig * math.sqrt(12))
        for i, (side, s) in enumerate((("long", -1), ("short", 1))):
            z = np.nan_to_num(np.maximum(0, s * x12))
            out[side] = bg[i] + 1.5e4 * z ** 3 * noise[i]
    else:
        raise ValueError(model)
    return out
