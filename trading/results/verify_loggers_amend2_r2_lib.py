"""Helpers of the third independent verifier (key verify_loggers_amend2_r2) of amendment A9 round 2 (rules A9r2).

Own null generators, written from scratch (no import of live/analysis/synth.py, no generator of the earlier verifiers).
From the first verifier only the price loader (verify_loggers_amend_lib.real_px) is reused.

Everything that decides a verdict is the REAL analysis code, called through its family entry points
gex_eval.evaluate / whales_eval.evaluate / liq_eval.evaluate (cutoff, start) and run_all.confirmatory (scheduled looks,
A9.9 replication, final verdict). Only the FILE READERS are replaced by in-memory worlds of the same layout:
gex_eval.load -> (snapshot frame, {}, inventory); whales_eval.load(folder, coins, cutoff) -> wallet arrays truncated at
the cutoff exactly as the real loader does (ts < cutoff); liq_eval.read_rows -> raw liquidation rows (t, exchange,
symbol, side, price, qty, usd, file_v, lag_s). normalize / usable / side_check / build_bars / cascades / placebo are real.

All null signals carry NO information about future prices beyond the price path up to the decision time.
"""
import hashlib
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
import verify_loggers_amend_lib as V1  # noqa: E402  (price loader of the first verifier)

from live.analysis import common as C  # noqa: E402
from live.analysis import gex_eval as G  # noqa: E402
from live.analysis import liq_eval as L  # noqa: E402
from live.analysis import whales_eval as W  # noqa: E402
from live.analysis import run_all as R  # noqa: E402

real_px = V1.real_px
DAY = pd.Timedelta(days=1)


def rng_of(*parts):
    h = hashlib.sha256("|".join(str(p) for p in parts).encode()).digest()
    return np.random.default_rng(int.from_bytes(h[:8], "little"))


class AliasPrices:
    """Stand-in for common.Prices: alias (BTC/ETH/SOL) -> (real coin, scale). Frames are cut to the world span."""

    def __init__(self, alias, a, b):
        self.frames = {}
        for al, (coin, scale) in alias.items():
            p = real_px(coin)
            p = p[(p.index >= a) & (p.index <= b)] * scale
            self.frames[al] = p
        self.used = {k: "verifier-r2" for k in self.frames}
        self.notes = []

    def get(self, base, start, end):
        p = self.frames.get(base)
        if p is None:
            return pd.DataFrame(columns=["open", "high", "low", "close", "volume"], index=pd.DatetimeIndex([], tz="UTC"))
        start, end = pd.Timestamp(start).floor("5min"), pd.Timestamp(end).floor("5min")
        out = p[(p.index >= start) & (p.index <= end)]
        grid = pd.date_range(out.index[0], out.index[-1], freq="5min") if len(out) else out.index
        return out.reindex(grid)


def closed_close(p, ts):
    """Close of the last 5m bar that CLOSED at or before each time in ts (bar open <= t - 5 min)."""
    b = (pd.DatetimeIndex(ts) - C.BAR).floor("5min")
    return p["close"].reindex(b).to_numpy(float), b


def trailing(series, bars, fn, minp=None):
    s = pd.Series(series)
    r = s.rolling(bars, min_periods=minp or max(bars // 2, 1))
    return getattr(r, fn)().to_numpy()


# =================================================================== W1 / W2: wallet-level worlds
W_MODELS = ("wrw", "wmom", "wrebal", "wvol")
W_TRIPLES = (("BTC", "ETH", "SOL"), ("XRP", "DOGE", "BNB"), ("ADA", "AVAX", "LINK"), ("LTC", "DOT", "UNI"))
NW = 30


def w_world(model, triple, T0, days, seed):
    """Snapshots every 15 min (ts = grid + 20 s), NW wallets, positions in coin units (szi) changed only at the wallet's
    own trade times, from information known at that time:
      wrw   : target USD exposure follows a mean-reverting random walk around a wallet bias (price-independent)
      wmom  : target = notional x tanh(3-day return / 3-day sigma)  (momentum chasers)
      wrebal: constant signed USD target, re-sized at each trade (coin units move inversely with price)
      wvol  : constant sign (rare flips) x notional x clip(sigma_30d median / sigma_3d, 0.25, 4)  (vol targeting)"""
    rng = rng_of("w", model, "+".join(triple), T0.isoformat(), seed)
    alias = dict(zip(C.PRIMARY_COINS, triple))
    n_t = int(days * 96)
    ts = pd.date_range(T0, periods=n_t, freq="15min") + pd.Timedelta(seconds=20)
    data = {"ts": ts, "addr": [f"0x{seed:04x}{w:036x}" for w in range(NW)], "sel": np.array(["ext"] * NW),
            "tracked": np.ones((n_t, NW), bool), "szi": {}, "val": {}, "meta_flags": {}, "family": set(W.HLP_FAMILY),
            "flag_first": {}}
    notional = rng.lognormal(math.log(2e6), 0.8, NW)
    rate = rng.uniform(0.5, 4.0, NW)                       # trades per day
    bias = rng.choice([-1.0, 1.0], NW) * rng.uniform(0.2, 1.0, NW)
    holds = rng.random((NW, 3)) < 0.6
    holds[~holds.any(axis=1), 0] = True
    for ci, (al, coin) in enumerate(alias.items()):
        p = real_px(coin)
        p = p[(p.index >= T0 - 40 * DAY) & (p.index <= T0 + (days + 1) * DAY)]
        px_now, _b = closed_close(p, ts)
        r5 = np.log(p["close"]).diff().to_numpy()
        sig5 = pd.Series(r5).rolling(864, min_periods=500).std()            # 3-day sigma of 5m returns
        sig5_30 = pd.Series(r5).rolling(8640, min_periods=3000).std()
        sig5m = sig5.rolling(8640, min_periods=3000).median()
        lc = np.log(p["close"])
        r3d = (lc - lc.shift(864))
        feat = pd.DataFrame({"sig3": sig5.to_numpy(), "sigmed": sig5m.to_numpy(), "r3d": r3d.to_numpy(),
                             "sig30": sig5_30.to_numpy()}, index=p.index)
        f = feat.reindex(_b)
        sig3, sigmed, r3, sig30 = (f[k].to_numpy(float) for k in ("sig3", "sigmed", "r3d", "sig30"))
        S = np.zeros((n_t, NW))
        for w in range(NW):
            if not holds[w, ci]:
                continue
            tr = np.flatnonzero(rng.random(n_t) < rate[w] / 96)
            tr = np.r_[0, tr[tr > 0]]
            N = notional[w]
            if model == "wrw":
                e = np.empty(len(tr))
                cur = bias[w] * N
                for j in range(len(tr)):
                    cur = 0.85 * cur + 0.15 * bias[w] * N + rng.normal(0, 0.35 * N)
                    e[j] = cur
            elif model == "wmom":
                with np.errstate(invalid="ignore", divide="ignore"):
                    z = r3[tr] / (sig3[tr] * math.sqrt(864))
                e = N * (np.tanh(np.nan_to_num(z)) * 0.8 + 0.2 * bias[w] + rng.normal(0, 0.15, len(tr)))
            elif model == "wrebal":
                e = np.full(len(tr), bias[w] * N) * rng.lognormal(0, 0.05, len(tr))
            else:
                sgn = np.cumprod(np.where(rng.random(len(tr)) < 0.03, -1.0, 1.0)) * np.sign(bias[w])
                with np.errstate(invalid="ignore", divide="ignore"):
                    lev = np.clip(np.nan_to_num(sigmed[tr] / sig3[tr], nan=1.0), 0.25, 4.0)
                e = sgn * N * lev
            q = e / px_now[tr]
            idx = np.zeros(n_t, int)
            idx[tr] = np.arange(len(tr))
            idx = np.maximum.accumulate(np.where(np.isin(np.arange(n_t), tr), np.arange(n_t), 0))
            pos_of = np.searchsorted(tr, idx)
            S[:, w] = np.nan_to_num(q[pos_of])
        data["szi"][al] = S
        data["val"][al] = (np.abs(S) * np.nan_to_num(px_now)[:, None]).astype(np.float32)
    szs = np.stack([data["szi"][a] for a in C.PRIMARY_COINS])
    vals = np.stack([data["val"][a] for a in C.PRIMARY_COINS]).astype(float)
    data["npos"] = (szs != 0).sum(axis=0).astype(np.float32)
    data["gross"] = vals.sum(axis=0).astype(np.float32)
    data["net"] = (np.sign(szs) * vals).sum(axis=0).astype(np.float32)
    data["two"] = ((szs > 0).any(axis=0) & (szs < 0).any(axis=0))
    data["av"] = (np.broadcast_to(notional * 1.5, (n_t, NW))).astype(np.float32)
    return data, alias


def w_load_factory(world):
    data = world

    def load(folder, coins, cutoff=None):
        ts = data["ts"]
        m = np.ones(len(ts), bool) if cutoff is None else np.asarray(ts < pd.Timestamp(cutoff))
        if not m.any():
            return None, {"n": 0}
        d = dict(data)
        for k in ("tracked", "npos", "gross", "net", "two", "av"):
            d[k] = data[k][m]
        d["szi"] = {c: v[m] for c, v in data["szi"].items() if c in coins}
        d["val"] = {c: v[m] for c, v in data["val"].items() if c in coins}
        d["ts"] = ts[m]
        inv = {"files": 1, "bad_lines": 0, "file_errors": 0, "bytes": 0}
        inv.update(C.coverage(d["ts"], f"{W.STEP_S}s"))
        inv["wallets"] = len(d["addr"])
        return d, inv
    return load


# =================================================================== GEX worlds
G_MODELS = ("ema14", "rv1d", "wkend", "mkvlong", "ddmed")
LEVEL_MODELS = ("big5k", "pivot", "volband")


def g_world(gmodel, lmodel, src, T0, days, seed):
    """15-min snapshots (ts = grid + 20 s). Net gamma sign (G2/G3) by own null models, levels (G1/G4) by own price-only
    level models; nothing uses prices after the snapshot. src = ('BTC', 1) or ('ETH', 20) (scaled to BTC-like levels)
      ema14  : negative when the close is below its 14-day EMA (0.3% hysteresis band), 10% of 6h blocks flipped
      rv1d   : negative when the trailing 24h realized variance is above its trailing 14-day median
      wkend  : negative from Friday 08:00 UTC (weekly expiry) to Monday 00:00 UTC, 15% of 6h blocks flipped
      mkvlong: Markov regimes with mean length 4-12 days, independent of prices
      ddmed  : negative when the drawdown from the trailing 10-day high exceeds its trailing 30-day median
    levels:
      big5k  : walls = next multiple of 5000 (all) / 2000 (1dte) / 1000 (0dte) above / below the spot; zero gamma =
               3-day mean rounded to 5000 (all), 1-day mean to 1000 (1dte), previous close to 1000 (0dte)
      pivot  : walls = previous UTC day high / low rounded outward to 1000 (all), R1/S1 to 500 (1dte), previous 4h
               high / low to 500 (0dte); zero gamma = pivot (H+L+C)/3, previous day close, previous 4h midpoint
      volband: walls = 24h mean x (1 +- 2 / 1 / 0.5 daily sigma) rounded to 1000 / 500 / 250; zero gamma = 24h / 8h / 2h mean"""
    rng = rng_of("g", gmodel, lmodel, src, T0.isoformat(), seed)
    coin, scale = src
    n_t = int(days * 96)
    ts = pd.date_range(T0, periods=n_t, freq="15min") + pd.Timedelta(seconds=20)
    p = real_px(coin)
    p = p[(p.index >= T0 - 45 * DAY) & (p.index <= T0 + (days + 1) * DAY)] * scale
    c = p["close"]
    spot, b = closed_close(p, ts)
    r5 = np.log(c).diff()

    def at(series):
        return pd.Series(np.asarray(series, float), index=p.index).reindex(b).to_numpy(float)
    blk6 = np.arange(n_t) // 24
    if gmodel == "ema14":
        ema = at(c.ewm(span=4032, adjust=False).mean())
        s = np.empty(n_t)
        cur = 1.0
        for j in range(n_t):
            if spot[j] < ema[j] * 0.997:
                cur = -1.0
            elif spot[j] > ema[j] * 1.003:
                cur = 1.0
            s[j] = cur
        flip = rng.random(blk6.max() + 1) < 0.10
        s = np.where(flip[blk6], -s, s)
    elif gmodel == "rv1d":
        rv = (r5 ** 2).rolling(288, min_periods=288).sum()
        med = rv.rolling(4032, min_periods=2000).median()
        s = np.where(at(rv) > at(med), -1.0, 1.0)
    elif gmodel == "wkend":
        tt = pd.DatetimeIndex(ts)
        how = tt.dayofweek * 24 + tt.hour
        s = np.where(how >= 4 * 24 + 8, -1.0, 1.0)
        flip = rng.random(blk6.max() + 1) < 0.15
        s = np.where(flip[blk6], -s, s)
    elif gmodel == "mkvlong":
        mean_len = rng.uniform(4, 12) * 96
        flips = rng.random(n_t) < 1 / mean_len
        s = np.where(np.cumsum(flips) % 2 == 0, 1.0, -1.0) * rng.choice([-1.0, 1.0])
    elif gmodel == "ddmed":
        hi10 = c.rolling(2880, min_periods=1500).max()
        dd = np.log(hi10 / c)
        med = dd.rolling(8640, min_periods=3000).median()
        s = np.where(at(dd) > at(med), -1.0, 1.0)
    else:
        raise ValueError(gmodel)
    net = s * np.abs(rng.normal(25e6, 8e6, n_t))
    df = pd.DataFrame({"deribit_BTC.spot": spot, "deribit_BTC.all.net": net}, index=ts)
    for bk in ("0dte", "1dte"):
        f2 = rng.random(n_t) < 1 / 96
        df[f"deribit_BTC.{bk}.net"] = np.where(np.cumsum(f2) % 2 == 0, 1.0, -1.0) * np.abs(rng.normal(5e6, 2e6, n_t))
    # ---- levels (price-only, from closed bars)
    up = lambda x, st: np.ceil(x / st) * st          # noqa: E731
    dn = lambda x, st: np.floor(x / st) * st         # noqa: E731
    rd = lambda x, st: np.round(x / st) * st         # noqa: E731
    lv = {}
    if lmodel == "big5k":
        for bk, st in (("all", 5000.0), ("1dte", 2000.0), ("0dte", 1000.0)):
            cw, pw = up(spot * 1.0005, st), dn(spot * 0.9995, st)
            lv[(bk, "call_wall")], lv[(bk, "put_wall")] = cw, pw
        lv[("all", "zero_gamma")] = rd(at(c.rolling(864, min_periods=400).mean()), 5000.0)
        lv[("1dte", "zero_gamma")] = rd(at(c.rolling(288, min_periods=150).mean()), 1000.0)
        lv[("0dte", "zero_gamma")] = rd(spot, 1000.0)
    elif lmodel == "pivot":
        dh = p["high"].resample("1D").max()
        dl = p["low"].resample("1D").min()
        dc = p["close"].resample("1D").last()
        prev = pd.DataFrame({"H": dh, "L": dl, "C": dc}).shift(1)           # previous full UTC day
        day = pd.DatetimeIndex(ts).floor("1D")
        H, Lo, Cc = (prev[k].reindex(day).to_numpy(float) for k in ("H", "L", "C"))
        P = (H + Lo + Cc) / 3
        h4 = p["high"].rolling(48, min_periods=40).max()
        l4 = p["low"].rolling(48, min_periods=40).min()
        H4, L4 = at(h4), at(l4)
        lv[("all", "call_wall")], lv[("all", "put_wall")] = up(H, 1000.0), dn(Lo, 1000.0)
        lv[("1dte", "call_wall")], lv[("1dte", "put_wall")] = rd(2 * P - Lo, 500.0), rd(2 * P - H, 500.0)
        lv[("0dte", "call_wall")], lv[("0dte", "put_wall")] = up(H4, 500.0), dn(L4, 500.0)
        lv[("all", "zero_gamma")], lv[("1dte", "zero_gamma")], lv[("0dte", "zero_gamma")] = P, Cc, 0.5 * (H4 + L4)
    elif lmodel == "volband":
        m24 = at(c.rolling(288, min_periods=200).mean())
        sd = at(r5.rolling(288, min_periods=200).std()) * math.sqrt(288)
        for bk, k, st in (("all", 2.0, 1000.0), ("1dte", 1.0, 500.0), ("0dte", 0.5, 250.0)):
            lv[(bk, "call_wall")], lv[(bk, "put_wall")] = up(m24 * (1 + k * sd), st), dn(m24 * (1 - k * sd), st)
        lv[("all", "zero_gamma")] = m24
        lv[("1dte", "zero_gamma")] = at(c.rolling(96, min_periods=60).mean())
        lv[("0dte", "zero_gamma")] = at(c.rolling(24, min_periods=20).mean())
    else:
        raise ValueError(lmodel)
    for (bk, typ), v in lv.items():
        df[f"deribit_BTC.{bk}.{typ}"] = v
    return df, {"BTC": src, "ETH": ("ETH", 1.0)}


def g_load_factory(df):
    def load(folder):
        inv = {"files": 1, "bad_lines": 0, "file_errors": 0, "bytes": 0}
        inv.update(C.coverage(df.index, f"{G.STEP_S}s"))
        return df.copy(), {}, inv
    return load


# =================================================================== liquidation worlds
L_MODELS = ("brk", "pdl", "hourmv", "vwapdev")
L_TRIPLES = W_TRIPLES


def l_usd(p, model, rng):
    """USD liquidated per 5m bar (longs, shorts) as a noisy function of the price path up to that bar's close.
      brk    : penetration of the trailing 24h low / high by the bar's low / high, in 5m-sigma units, ^1.5
      pdl    : penetration of the PREVIOUS UTC DAY's low / high (daily-candle levels), ^1.5
      hourmv : adverse 1h move (12 bars ending with this bar) in 1h-sigma units, cubed, only on bars that move adversely
      vwapdev: adverse distance of the close from its trailing 12h mean in 12h-sigma units, cubed, on adverse bars"""
    o, h, lo, c = (p[k].to_numpy(float) for k in ("open", "high", "low", "close"))
    n = len(c)
    with np.errstate(invalid="ignore", divide="ignore"):
        r = np.r_[np.nan, np.diff(np.log(c))]
        sig = pd.Series(r).shift(1).rolling(288, min_periods=144).std().to_numpy()
    noise = rng.lognormal(0, 1.0, (2, n))
    bg = rng.lognormal(math.log(2500), 1.1, (2, n)) * (rng.random((2, n)) < 0.65)
    with np.errstate(invalid="ignore", divide="ignore"):
        if model == "brk":
            lmin = pd.Series(lo).shift(1).rolling(288, min_periods=144).min().to_numpy()
            hmax = pd.Series(h).shift(1).rolling(288, min_periods=144).max().to_numpy()
            ml, ms = np.log(lmin / lo) / sig, np.log(h / hmax) / sig
            k, pw = 2.5e5, 1.5
        elif model == "pdl":
            idx = p.index
            day = idx.floor("1D")
            dl = p["low"].groupby(day).transform("min")
            dh = p["high"].groupby(day).transform("max")
            pl = pd.Series(dl.groupby(day).first()).shift(1).reindex(day).to_numpy(float)
            ph = pd.Series(dh.groupby(day).first()).shift(1).reindex(day).to_numpy(float)
            ml, ms = np.log(pl / lo) / sig, np.log(h / ph) / sig
            k, pw = 2.5e5, 1.5
        elif model == "hourmv":
            r12 = np.r_[[np.nan] * 12, np.log(c[12:] / c[:-12])] / (sig * math.sqrt(12))
            ml, ms = np.where(r < 0, -r12, 0.0), np.where(r > 0, r12, 0.0)
            k, pw = 1.2e4, 3.0
        elif model == "vwapdev":
            m12 = pd.Series(c).shift(1).rolling(144, min_periods=100).mean().to_numpy()
            dv = np.log(c / m12) / (sig * math.sqrt(144))
            ml, ms = np.where(r < 0, -dv, 0.0), np.where(r > 0, dv, 0.0)
            k, pw = 4e4, 3.0
        else:
            raise ValueError(model)
        ml, ms = np.nan_to_num(np.maximum(0, ml)), np.nan_to_num(np.maximum(0, ms))
    return bg[0] + k * ml ** pw * noise[0], bg[1] + k * ms ** pw * noise[1]


def l_world(model, triple, T0, days, seed):
    """Raw liquidation rows (one per coin, side and bar with USD > 0) in the layout of liq_eval.read_rows; received
    20 s after the bar closes (lag 0.5 s, v2 files: all rows usable under A3)."""
    rng = rng_of("l", model, "+".join(triple), T0.isoformat(), seed)
    alias = dict(zip(C.PRIMARY_COINS, triple))
    parts = []
    end = T0 + days * DAY
    for al, coin in alias.items():
        p = real_px(coin)
        p = p[(p.index >= T0 - 3 * DAY) & (p.index < end)]
        ul, us = l_usd(p, model, rng)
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


def l_read_factory(df):
    def read_rows(folder, stats):
        stats["files"] = 1
        return df.copy()
    return read_rows


# =================================================================== driving the REAL code

def install(fam, world):
    if fam == "hl":
        W.load = w_load_factory(world)
    elif fam == "gex":
        G.load = g_load_factory(world)
    else:
        L.read_rows = l_read_factory(world)


def first_record(fam, world):
    if fam == "hl":
        return world["ts"][0]
    if fam == "gex":
        return world.index[0]
    return world["t"].iloc[0]


def matters(r):
    """Can the L shuffle placebo change this verdict? Only if same EXP/CONF sign and |t CONF| >= the candidate value."""
    if r.get("verdict") == "INSUFFICIENT":
        return False
    conf, exp = r.get("conf") or {}, r.get("exp") or {}
    tc, which = C.decision_t(conf)
    _a, tca, _g = C.t_crit(conf, which)
    same = np.isfinite(exp.get("est", np.nan)) and np.isfinite(conf.get("est", np.nan)) and \
        np.sign(exp["est"]) == np.sign(conf["est"]) and exp["est"] != 0
    return bool(same and np.isfinite(tc) and abs(tc) >= tca)


def make_evaluate(fam, prices, folder, counter):
    def evaluate(f, cutoff=None, start=None, sec=False, placebo=True):
        counter["calls"] = counter.get("calls", 0) + 1
        if f == "gex":
            return G.evaluate(folder, prices, sec, cutoff=cutoff, start=start)
        if f == "hl":
            return W.evaluate(folder, prices, None, sec, cutoff=cutoff, start=start)
        r = L.evaluate(folder, prices, None, sec, allow_network=False, cutoff=cutoff, start=start, placebo=False)
        if placebo and any(matters(t) for t in r["tests"]):
            counter["placebo"] = counter.get("placebo", 0) + 1
            r = L.evaluate(folder, prices, None, sec, allow_network=False, cutoff=cutoff, start=start, placebo=True)
        return r
    return evaluate


def summ(t):
    conf, exp = t.get("conf") or {}, t.get("exp") or {}
    tc, which = C.decision_t(conf)
    tcf, tca, g = C.t_crit(conf, which)
    return {"v": t["verdict"], "est": conf.get("est"), "est_exp": exp.get("est"), "t": tc, "G": g, "crit": tcf,
            "cand": tca, "p": conf.get("p"), "floor": conf.get("p_floor")}
