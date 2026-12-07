"""verify_loggers_amend3 (fresh independent verifier of rules A9r3): OWN null generators for the GEX family.

Reused READ-ONLY from the second verifier (results/verify_loggers_amend2_r2_lib.py): the price loader (real Binance 5m),
AliasPrices, the in-memory loader factories and the wrapper that calls the REAL family evaluate. The gamma-sign and
level models below are new and written here; live/analysis/synth.py is NOT used.

Every null signal is a function of the calendar and/or of the price path up to the snapshot time only (plus noise), so
it carries no information about future prices beyond what the past path / calendar carries.

Gamma-sign models (G2, G3):
  wkend : negative from Friday 08:00 UTC (weekly Deribit expiry) to Monday 00:00 UTC; 15% of 6h blocks flipped
  usday : negative Monday-Friday 12:00-20:00 UTC (weekday x US-session INTERACTION); 15% of 6h blocks flipped
  thuexp: negative from Thursday 08:00 to Friday 08:00 UTC (the day before the weekly expiry); 15% of 6h blocks flipped
  mechzg: mechanical dealer gamma: negative while the spot is below a 'zero gamma' strike = trailing 7-day median close
          rounded to 2500 (big round strike), 0.2% hysteresis
  trend30: negative while the close is below its trailing 30-day mean (0.5% hysteresis); 10% of 6h blocks flipped
  volreg: negative while the trailing 3-day realized variance is above the 2/3 quantile of its own trailing 60 days
Level models (G1 walls, G4 zero gamma), price-only from closed bars:
  round : walls = nearest multiple of 2500 (all) / 1000 (1dte) / 500 (0dte) above / below the spot; zero gamma =
          spot of 2 days ago rounded to 2500 / 1000 / 500
  hilo7 : walls = trailing 7-day high / low rounded outward to 1000 (all), 3-day to 500 (1dte), 1-day to 250 (0dte);
          zero gamma = the midpoints of the same ranges
  maxpain: walls = round strikes 5000 / 2000 / 1000 above / below the trailing 14-day / 3-day / 1-day VWAP-like mean
          (mean close) +- 1 sd of the close; zero gamma = that mean rounded to 1000 / 500 / 250
"""
import math
import os
import sys

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
TRADING = os.path.dirname(HERE)
for p in (HERE, TRADING):
    if p not in sys.path:
        sys.path.insert(0, p)
import verify_loggers_amend2_r2_lib as V  # noqa: E402  (read-only reuse: prices, loaders, evaluate wrapper)

C, G, L, W, R = V.C, V.G, V.L, V.W, V.R
real_px = V.real_px
DAY = pd.Timedelta(days=1)
GM = ("wkend", "usday", "thuexp", "mechzg", "trend30", "volreg")
LM = ("round", "hilo7", "maxpain")


def _hyst(x, lo, hi):
    """+1 / -1 regime with hysteresis: -1 once x < lo, +1 once x > hi (NaN keeps the state)."""
    s = np.empty(len(x))
    cur = 1.0
    for j in range(len(x)):
        if x[j] < lo[j]:
            cur = -1.0
        elif x[j] > hi[j]:
            cur = 1.0
        s[j] = cur
    return s


def g_world(gm, lm, src, T0, days, seed, plant=None):
    """GEX snapshots every 15 min (ts = grid + 20 s) in the layout of gex_eval.load. src = (coin, scale).
    plant: optional dict for power worlds (see verify_loggers_amend3_power.py); None for nulls."""
    rng = V.rng_of("a3g", gm, lm, src, T0.isoformat(), seed)
    coin, scale = src
    n_t = int(days * 96)
    ts = pd.date_range(T0, periods=n_t, freq="15min") + pd.Timedelta(seconds=20)
    p = real_px(coin)
    p = p[(p.index >= T0 - 70 * DAY) & (p.index <= T0 + (days + 1) * DAY)] * scale
    c = p["close"]
    spot, b = V.closed_close(p, ts)
    r5 = np.log(c).diff()

    def at(series):
        return pd.Series(np.asarray(series, float), index=p.index).reindex(b).to_numpy(float)
    blk6 = np.arange(n_t) // 24
    tt = pd.DatetimeIndex(ts)
    how = tt.dayofweek * 24 + tt.hour
    if gm == "wkend":
        s = np.where(how >= 4 * 24 + 8, -1.0, 1.0)
    elif gm == "usday":
        s = np.where((tt.dayofweek < 5) & (tt.hour >= 12) & (tt.hour < 20), -1.0, 1.0)
    elif gm == "thuexp":
        s = np.where((how >= 3 * 24 + 8) & (how < 4 * 24 + 8), -1.0, 1.0)
    elif gm == "mechzg":
        z = np.round(at(c.rolling(2016, min_periods=1000).median()) / 2500.0) * 2500.0
        s = _hyst(spot, z * 0.998, z * 1.002)
    elif gm == "trend30":
        m = at(c.rolling(8640, min_periods=4000).mean())
        s = _hyst(spot, m * 0.995, m * 1.005)
    elif gm == "volreg":
        rv3 = (r5 ** 2).rolling(864, min_periods=800).sum()
        q = rv3.rolling(17280, min_periods=6000).quantile(2 / 3)
        s = np.where(at(rv3) > at(q), -1.0, 1.0)
    else:
        raise ValueError(gm)
    if gm in ("wkend", "usday", "thuexp", "trend30"):
        flip = rng.random(blk6.max() + 1) < (0.10 if gm == "trend30" else 0.15)
        s = np.where(flip[blk6], -s, s)
    if plant is not None:
        s = plant["gamma"](s, ts, b, p, rng)
    net = s * np.abs(rng.normal(25e6, 8e6, n_t))
    df = pd.DataFrame({"deribit_BTC.spot": spot, "deribit_BTC.all.net": net}, index=ts)
    for bk in ("0dte", "1dte"):
        f2 = rng.random(n_t) < 1 / 96
        df[f"deribit_BTC.{bk}.net"] = np.where(np.cumsum(f2) % 2 == 0, 1.0, -1.0) * np.abs(rng.normal(5e6, 2e6, n_t))
    up = lambda x, st: np.ceil(x / st) * st          # noqa: E731
    dn = lambda x, st: np.floor(x / st) * st         # noqa: E731
    rd = lambda x, st: np.round(x / st) * st         # noqa: E731
    lv = {}
    if lm == "round":
        lag2 = at(c.shift(576))
        for bk, st in (("all", 2500.0), ("1dte", 1000.0), ("0dte", 500.0)):
            lv[(bk, "call_wall")], lv[(bk, "put_wall")] = up(spot * 1.0003, st), dn(spot * 0.9997, st)
            lv[(bk, "zero_gamma")] = rd(lag2, st)
    elif lm == "hilo7":
        for bk, nb, st in (("all", 2016, 1000.0), ("1dte", 864, 500.0), ("0dte", 288, 250.0)):
            hh = at(p["high"].rolling(nb, min_periods=nb // 2).max())
            ll = at(p["low"].rolling(nb, min_periods=nb // 2).min())
            lv[(bk, "call_wall")], lv[(bk, "put_wall")] = up(hh, st), dn(ll, st)
            lv[(bk, "zero_gamma")] = 0.5 * (hh + ll)
    elif lm == "maxpain":
        for bk, nb, st, sz in (("all", 4032, 5000.0, 1000.0), ("1dte", 864, 2000.0, 500.0), ("0dte", 288, 1000.0, 250.0)):
            m = at(c.rolling(nb, min_periods=nb // 2).mean())
            sd = at(c.rolling(nb, min_periods=nb // 2).std())
            lv[(bk, "call_wall")], lv[(bk, "put_wall")] = up(m + sd, st), dn(m - sd, st)
            lv[(bk, "zero_gamma")] = rd(m, sz)
    else:
        raise ValueError(lm)
    for (bk, typ), v in lv.items():
        df[f"deribit_BTC.{bk}.{typ}"] = v
    return df
