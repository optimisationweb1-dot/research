"""verify_loggers_amend3_r2 (independent verifier of rules A9r4): OWN null generators for the GEX and liquidation families.

Reused READ-ONLY from the third verifier (results/verify_loggers_amend2_r2_lib.py): the real Binance 5m price loader,
AliasPrices, closed_close, rng_of, the in-memory loader factories (install), make_evaluate / summ (wrappers that call the
REAL family evaluate) and, for the liquidation models brk / pdl, its l_usd. live/analysis/synth.py is NOT used.

Every null signal is a function of the calendar and/or the price path up to the snapshot time (plus noise): it carries
no information about future prices beyond what the past path / calendar carries.

Gamma-sign models (drive G2 and G3). Same definitions as the fresh verifier of A9r3 (verify_loggers_amend3_lib) for
wkend / usday / mechzg / trend30 / volreg, re-implemented here with a new noise stream; the rest are new:
  wkend   negative Friday 08:00 UTC -> Monday 00:00 UTC; 15% of 6h blocks flipped
  usday   negative Mon-Fri 12:00-20:00 UTC; 15% of 6h blocks flipped
  mechzg  negative while spot < trailing-7d median close rounded to 2500 (0.2% hysteresis)   [mechanical gamma]
  trend30 negative while close < trailing-30d mean (0.5% hysteresis); 10% flips                [price trend]
  volreg  negative while trailing-3d RV > 2/3 quantile of its trailing 60 d                     [volatility regime]
  NEW macro   negative from 00:00 UTC of a scheduled US macro release day (FOMC statement, CPI, payrolls = first Friday)
              to 12:00 UTC of the next day; 15% of 6h blocks flipped. Not a weekly calendar -> not in the A9.21 cells.
              FOMC/CPI dates are written from memory (approximate for 2026); they only define a calendar of scheduled
              high-volatility events, which is checked against realized volatility in the report.
  NEW mexp    negative from Monday 00:00 UTC of the week of the LAST Friday of the month to that Friday 08:00 UTC
              (monthly Deribit expiry week); 15% flips. Monthly, not weekly.
  NEW dd1     negative while spot < 98% of the trailing-24h high, back to positive above 99% (drawdown); 10% flips
  NEW shock   negative for 48 h after a closed 1h log return with |r| > 4 x trailing-30d sd of 1h returns; 15% flips
  NEW volreg30 negative while trailing-30d RV > median of its own trailing 180 d (>= 30 d)       [slow vol regime]
Level models (G1 walls, G4 zero gamma), price-only from closed bars: round / hilo7 / maxpain as in the fresh verifier.

Liquidation model (L1, L2), new here:
  rnd   stop / liquidation clusters at round price levels: on a bar whose low (high) crosses below (above) a round level
        (step 10^(floor(log10 price) - 1)) that the previous close was above (below): USD = k * (levels crossed +
        penetration of the deepest crossed level in 5m sigmas) * lognormal noise; background as in brk.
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
import verify_loggers_amend2_r2_lib as V  # noqa: E402  (read-only reuse)

C, G, L, W, R = V.C, V.G, V.L, V.W, V.R
real_px = V.real_px
DAY = pd.Timedelta(days=1)
GM = ("wkend", "usday", "mechzg", "trend30", "volreg", "macro", "mexp", "dd1", "shock", "volreg30")
LM = ("round", "hilo7", "maxpain")

FOMC = ["2023-02-01", "2023-03-22", "2023-05-03", "2023-06-14", "2023-07-26", "2023-09-20", "2023-11-01", "2023-12-13",
        "2024-01-31", "2024-03-20", "2024-05-01", "2024-06-12", "2024-07-31", "2024-09-18", "2024-11-07", "2024-12-18",
        "2025-01-29", "2025-03-19", "2025-05-07", "2025-06-18", "2025-07-30", "2025-09-17", "2025-10-29", "2025-12-10",
        "2026-01-28", "2026-03-18", "2026-04-29", "2026-06-17", "2026-07-29", "2026-09-16", "2026-10-28", "2026-12-09"]
CPI = ["2023-01-12", "2023-02-14", "2023-03-14", "2023-04-12", "2023-05-10", "2023-06-13", "2023-07-12", "2023-08-10",
       "2023-09-13", "2023-10-12", "2023-11-14", "2023-12-12", "2024-01-11", "2024-02-13", "2024-03-12", "2024-04-10",
       "2024-05-15", "2024-06-12", "2024-07-11", "2024-08-14", "2024-09-11", "2024-10-10", "2024-11-13", "2024-12-11",
       "2025-01-15", "2025-02-12", "2025-03-12", "2025-04-10", "2025-05-13", "2025-06-11", "2025-07-15", "2025-08-12",
       "2025-09-11", "2025-10-24", "2025-12-18", "2026-01-13", "2026-02-11", "2026-03-11", "2026-04-10", "2026-05-12",
       "2026-06-10", "2026-07-14", "2026-08-12", "2026-09-11", "2026-10-14", "2026-11-10"]


def macro_days():
    d = set(pd.to_datetime(FOMC + CPI).tz_localize("UTC"))
    for m in pd.date_range("2023-01-01", "2026-12-01", freq="MS", tz="UTC"):        # payrolls: first Friday
        d.add(m + pd.Timedelta(days=(4 - m.dayofweek) % 7))
    return sorted(d)


def macro_mask(ts):
    """True from 00:00 UTC of an event day to 12:00 UTC of the next day."""
    ts = pd.DatetimeIndex(ts)
    m = np.zeros(len(ts), bool)
    for d in macro_days():
        m |= np.asarray((ts >= d) & (ts < d + pd.Timedelta(hours=36)))
    return m


def mexp_mask(ts):
    ts = pd.DatetimeIndex(ts)
    m = np.zeros(len(ts), bool)
    for me in pd.date_range("2022-12-31", "2027-01-31", freq="ME", tz="UTC"):
        lastfri = me.normalize() - pd.Timedelta(days=(me.dayofweek - 4) % 7)
        mon = lastfri - pd.Timedelta(days=4)
        m |= np.asarray((ts >= mon) & (ts < lastfri + pd.Timedelta(hours=8)))
    return m


def _hyst(x, lo, hi):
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
    plant: optional callable(s, ts, b, p, rng) -> s for power worlds; None for nulls."""
    rng = V.rng_of("va3r2g", gm, lm, src, T0.isoformat(), seed)
    coin, scale = src
    n_t = int(days * 96)
    ts = pd.date_range(T0, periods=n_t, freq="15min") + pd.Timedelta(seconds=20)
    p = real_px(coin)
    p = p[(p.index >= T0 - 220 * DAY) & (p.index <= T0 + (days + 1) * DAY)] * scale
    c = p["close"]
    spot, b = V.closed_close(p, ts)
    r5 = np.log(c).diff()

    def at(series):
        return pd.Series(np.asarray(series, float), index=p.index).reindex(b).to_numpy(float)
    blk6 = np.arange(n_t) // 24
    tt = pd.DatetimeIndex(ts)
    how = tt.dayofweek * 24 + tt.hour
    flip_share = 0.15
    if gm == "wkend":
        s = np.where(how >= 4 * 24 + 8, -1.0, 1.0)
    elif gm == "usday":
        s = np.where((tt.dayofweek < 5) & (tt.hour >= 12) & (tt.hour < 20), -1.0, 1.0)
    elif gm == "mechzg":
        z = np.round(at(c.rolling(2016, min_periods=1000).median()) / 2500.0) * 2500.0
        s, flip_share = _hyst(spot, z * 0.998, z * 1.002), 0.0
    elif gm == "trend30":
        m = at(c.rolling(8640, min_periods=4000).mean())
        s, flip_share = _hyst(spot, m * 0.995, m * 1.005), 0.10
    elif gm == "volreg":
        rv3 = (r5 ** 2).rolling(864, min_periods=800).sum()
        q = rv3.rolling(17280, min_periods=6000).quantile(2 / 3)
        s, flip_share = np.where(at(rv3) > at(q), -1.0, 1.0), 0.0
    elif gm == "macro":
        s = np.where(macro_mask(tt), -1.0, 1.0)
    elif gm == "mexp":
        s = np.where(mexp_mask(tt), -1.0, 1.0)
    elif gm == "dd1":
        hmax = at(p["high"].rolling(288, min_periods=144).max())
        s, flip_share = _hyst(spot, hmax * 0.98, hmax * 0.99), 0.10
    elif gm == "shock":
        r1h = np.log(c).diff(12)
        sd = r1h.rolling(8640, min_periods=2000).std()
        ev = (r1h.abs() > 4 * sd.shift(1)).astype(float)
        after = ev.rolling(576, min_periods=1).max()                      # 48 h after the shock bar (bar closed)
        s = np.where(at(after) > 0, -1.0, 1.0)
    elif gm == "volreg30":
        rv30 = (r5 ** 2).rolling(8640, min_periods=6000).sum()
        med = rv30.rolling(51840, min_periods=8640).median()
        s, flip_share = np.where(at(rv30) > at(med), -1.0, 1.0), 0.0
    else:
        raise ValueError(gm)
    if flip_share > 0:
        flip = rng.random(blk6.max() + 1) < flip_share
        s = np.where(flip[blk6], -s, s)
    if plant is not None:
        s = plant(s, ts, b, p, rng)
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


# =================================================================== liquidations
def l_usd_rnd(p, rng):
    o, h, lo, c = (p[k].to_numpy(float) for k in ("open", "high", "low", "close"))
    n = len(c)
    with np.errstate(invalid="ignore", divide="ignore"):
        r = np.r_[np.nan, np.diff(np.log(c))]
        sig = pd.Series(r).shift(1).rolling(288, min_periods=144).std().to_numpy()
        prev = np.r_[np.nan, c[:-1]]
        step = 10.0 ** (np.floor(np.log10(prev)) - 1)
        lv_prev = np.floor(prev / step)                  # index of the round level at / below the previous close
        lv_low = np.floor(lo / step)
        nl = np.maximum(0, lv_prev - lv_low)              # round levels crossed downwards by the bar's low
        deep = np.where(nl > 0, np.log((lv_low + 1) * step / lo) / sig, 0.0)
        hv_prev = np.ceil(prev / step)
        hv_high = np.ceil(h / step)
        ns = np.maximum(0, hv_high - hv_prev)
        deeps = np.where(ns > 0, np.log(h / ((hv_high - 1) * step)) / sig, 0.0)
        ml = np.nan_to_num(np.where(nl > 0, nl + np.maximum(deep, 0), 0.0))
        ms = np.nan_to_num(np.where(ns > 0, ns + np.maximum(deeps, 0), 0.0))
    noise = rng.lognormal(0, 1.0, (2, n))
    bg = rng.lognormal(math.log(2500), 1.1, (2, n)) * (rng.random((2, n)) < 0.65)
    k = 3e5
    return bg[0] + k * ml * noise[0], bg[1] + k * ms * noise[1]


def l_world(model, triple, T0, days, seed):
    """As verify_loggers_amend2_r2_lib.l_world (layout of liq_eval.read_rows), own noise stream; model rnd is new,
    brk / pdl use the third verifier's l_usd (read-only)."""
    rng = V.rng_of("va3r2l", model, "+".join(triple), T0.isoformat(), seed)
    alias = dict(zip(C.PRIMARY_COINS, triple))
    parts = []
    end = T0 + days * DAY
    for al, coin in alias.items():
        p = real_px(coin)
        p = p[(p.index >= T0 - 3 * DAY) & (p.index < end)]
        ul, us = l_usd_rnd(p, rng) if model == "rnd" else V.l_usd(p, model, rng)
        keep = np.asarray(p.index >= T0)
        for side, u in (("long", ul), ("short", us)):
            m = keep & (u > 1.0) & np.isfinite(p["close"].to_numpy(float))
            t = p.index[m] + C.BAR - pd.Timedelta(seconds=20)
            parts.append(pd.DataFrame({"t": t, "exchange": "binance", "symbol": f"{al}USDT", "side": side,
                                       "price": p["close"].to_numpy(float)[m], "usd": u[m]}))
    df = pd.concat(parts, ignore_index=True).sort_values("t", kind="stable").reset_index(drop=True)
    df["qty"] = df["usd"] / df["price"]
    df["file_v"] = np.int8(2)
    df["lag_s"] = 0.5
    for col, cats in (("exchange", ["binance"]), ("symbol", sorted(df["symbol"].unique())), ("side", ["long", "short"])):
        df[col] = pd.Categorical(df[col], categories=cats)
    return df[["t", "exchange", "symbol", "side", "price", "qty", "usd", "file_v", "lag_s"]], alias
