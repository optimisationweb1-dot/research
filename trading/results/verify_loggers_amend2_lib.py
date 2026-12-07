"""Helpers of the second independent verifier (key verify_loggers_amend2) of amendment A9 to loggers_prereg.md.

Own null generators (no import of live/analysis/synth.py). From the first verifier only the price loader and the
FramePrices stand-in are reused (verify_loggers_amend_lib.real_px / px_slice / FramePrices). Everything that decides a
verdict is the REAL analysis code: gex_eval.touch_events/touch_test/regime_frame/regime_test,
whales_eval.flow_test, liq_eval.cascade_table/cascade_test/shuffle_placebo, called exactly as their evaluate() does
at a scheduled look (t0 = first record, t1 = last record before the cutoff, 60/40 split, A9 critical values).

All null signals carry NO information about future prices beyond the price path up to the decision time.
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
import verify_loggers_amend_lib as V1  # noqa: E402  (price loader of the first verifier)

from live.analysis import common as C  # noqa: E402
from live.analysis import gex_eval as G  # noqa: E402
from live.analysis import liq_eval as L  # noqa: E402
from live.analysis import whales_eval as W  # noqa: E402

real_px = V1.real_px
px_slice = V1.px_slice
FIRST = pd.Timestamp("2023-01-01", tz="UTC")
LAST = pd.Timestamp("2026-12-05 23:55", tz="UTC")


def seed_of(*parts):
    h = 1469598103934665603
    for p in parts:
        for ch in str(p):
            h = ((h ^ ord(ch)) * 1099511628211) % (2 ** 63)
    return h


def ar1(rng, n, phi, k=1):
    e = rng.normal(0, 1, (n, k))
    x = np.empty((n, k))
    x[0] = e[0] / math.sqrt(1 - phi ** 2)
    for i in range(1, n):
        x[i] = phi * x[i - 1] + e[i]
    return x * math.sqrt(1 - phi ** 2)


def starts(days, step, pad_before=35, pad_after=5, coins=("BTC", "ETH", "SOL")):
    first = max(real_px(c).index[0] for c in coins) + pd.Timedelta(days=pad_before)
    last = min(real_px(c).index[-1] for c in coins) - pd.Timedelta(days=days + pad_after)
    return list(pd.date_range(first.ceil("1D"), last, freq=f"{step}D"))


# =================================================================== W1 / W2 (whales), day grid
W_MODELS = ("ar", "trend", "vol")


def w_panel(t0, days, model, seed, coins=("BTC", "ETH", "SOL")):
    """Daily panel exactly in the format of whales_eval.signal_panel (t, coin, zF, zN, y, past, n_w).
    ar   : zF ~ AR(1) phi 0.25, zN ~ AR(1) phi 0.97, 50% common factor across coins; independent of prices
    trend: zF = z of the past 48h return, zN = z of the past 21-day return (+ noise): whales follow price
    vol  : zF = z of the change of 3-day realized vol, zN = -z of 10-day realized vol (net long in calm markets)"""
    rng = np.random.default_rng(seed_of("w", t0.isoformat(), model, seed))
    cut = t0 + pd.Timedelta(days=days)
    grid = pd.date_range(t0.ceil("1D"), cut - pd.Timedelta(minutes=15), freq="1D")
    nd = len(grid)
    cf, cn = ar1(rng, nd, 0.25)[:, 0], ar1(rng, nd, 0.97)[:, 0]
    out = []
    for coin in coins:
        p = px_slice(coin, t0 - pd.Timedelta(days=40), cut + pd.Timedelta(hours=73))
        o = p["open"]
        oi = o.reindex(grid).to_numpy()
        y = np.log(o.reindex(grid + pd.Timedelta(hours=24)).to_numpy() / oi)
        past = np.log(oi / o.reindex(grid - pd.Timedelta(hours=24)).to_numpy())
        if model == "ar":
            zF = math.sqrt(0.5) * cf + math.sqrt(0.5) * ar1(rng, nd, 0.25)[:, 0]
            zN = math.sqrt(0.5) * cn + math.sqrt(0.5) * ar1(rng, nd, 0.97)[:, 0]
        elif model == "trend":
            r48 = np.log(oi / o.reindex(grid - pd.Timedelta(hours=48)).to_numpy())
            r21 = np.log(oi / o.reindex(grid - pd.Timedelta(days=21)).to_numpy())
            zF = r48 / pd.Series(r48).shift(1).rolling(14, min_periods=5).std().to_numpy() + 0.4 * rng.normal(0, 1, nd)
            zN = (r21 - pd.Series(r21).shift(1).rolling(14, min_periods=5).mean().to_numpy()) / \
                pd.Series(r21).shift(1).rolling(14, min_periods=5).std().to_numpy() + 0.3 * rng.normal(0, 1, nd)
        else:
            c = p["close"]
            r5 = np.log(c).diff()
            rv3 = (r5 ** 2).rolling(864, min_periods=500).sum().shift(1).reindex(grid).to_numpy()
            rv10 = (r5 ** 2).rolling(2880, min_periods=1500).sum().shift(1).reindex(grid).to_numpy()
            d3 = np.log(rv3) - np.log(pd.Series(rv3).shift(1).to_numpy())
            zF = d3 / pd.Series(d3).shift(1).rolling(14, min_periods=5).std().to_numpy() + 0.4 * rng.normal(0, 1, nd)
            lv = np.log(rv10)
            zN = -(lv - pd.Series(lv).shift(1).rolling(14, min_periods=5).mean().to_numpy()) / \
                pd.Series(lv).shift(1).rolling(14, min_periods=5).std().to_numpy() + 0.3 * rng.normal(0, 1, nd)
        zF, zN = np.asarray(zF, float).copy(), np.asarray(zN, float).copy()
        zF[:5], zN[:5] = np.nan, np.nan                      # z-scores need >= 5 days of history
        zF[~np.isfinite(zF)], zN[~np.isfinite(zN)] = np.nan, np.nan
        out.append(pd.DataFrame({"t": grid, "coin": coin, "zF": zF, "zN": zN, "y": y, "past": past, "n_w": 10.0}))
    return pd.concat(out, ignore_index=True), t0, cut


def w_tests(panel, t0, cut, plant=None):
    """W1/W2 as whales_eval.evaluate calls them at a look (t1 = last snapshot before the cutoff)."""
    t1 = cut - pd.Timedelta(minutes=15)
    if plant:
        panel = panel.copy()
        panel["y"] = panel["y"] + plant * panel["zF"].fillna(0.0)
    return [W.flow_test("W1", "", panel, "zF", t0, t1, 24, 999, 10.0),
            W.flow_test("W2", "", panel, "zN", t0, t1, 24, 999, 10.0)]


# =================================================================== GEX (G1-G4): 15-min snapshots
G23_MODELS = ("markov", "mech7", "mech3", "mechvol")


def gamma_sign(model, ts, p, rng):
    """Net-gamma sign at each snapshot (ts = snapshot times). p = 5m BTC frame with >= 35 days of history.
    markov : regimes with geometric durations, mean 1-4 days (random per run); independent of prices
    mech7  : negative when the last close is below its trailing 7-day mean, 10% of 4h blocks flipped at random
    mech3  : negative when the trailing 3-day return is < 0
    mechvol: negative when the trailing 7-day realized vol is above its trailing 30-day median"""
    n = len(ts)
    bar = ts.floor("5min") - C.BAR                               # last completed bar before the snapshot
    c = p["close"]
    if model == "markov":
        mean_len = rng.uniform(96, 384)                          # 1..4 days of 15-min snapshots
        s = np.empty(n)
        cur = 1.0 if rng.random() < 0.5 else -1.0
        flips = rng.random(n) < 1 / mean_len
        for j in range(n):
            if flips[j]:
                cur = -cur
            s[j] = cur
        return s
    if model == "mech7":
        ma = c.rolling(2016, min_periods=1500).mean()
        s = np.where(c.reindex(bar).to_numpy() < ma.reindex(bar).to_numpy(), -1.0, 1.0)
        blk = (np.arange(n) // 16)
        flip = rng.random(blk.max() + 1) < 0.10
        return np.where(flip[blk], -s, s)
    if model == "mech3":
        r3 = np.log(c / c.shift(864))
        return np.where(r3.reindex(bar).to_numpy() < 0, -1.0, 1.0)
    if model == "mechvol":
        r5 = np.log(c).diff()
        rv7 = (r5 ** 2).rolling(2016, min_periods=1500).sum()
        med30 = rv7.rolling(8640, min_periods=2000).median()
        return np.where(rv7.reindex(bar).to_numpy() > med30.reindex(bar).to_numpy(), -1.0, 1.0)
    raise ValueError(model)


G14_MODELS = ("round", "extreme", "zgma")


def gex_frame(t0, days, model, seed, levels=False):
    """Snapshot frame in the layout of gex_eval.load(): deribit_BTC.spot, deribit_BTC.<bucket>.net/.call_wall/...
    G1/G4 level models (no gamma information):
      round  : walls = round strikes at random distances, re-drawn at Poisson times (mean 1 day), pushed out when crossed;
               zero gamma = price x (1 + N(0, 1.5%)) at each re-draw
      extreme: walls = round strike just beyond the trailing 24h high / low (price-only S/R), updated each hour;
               zero gamma = trailing 24h VWAP-free midpoint (high + low) / 2
      zgma   : walls as 'round'; zero gamma = trailing 2-day mean of the close (price-only, updated every snapshot)"""
    rng = np.random.default_rng(seed_of("g", t0.isoformat(), model, seed))
    cut = t0 + pd.Timedelta(days=days)
    ts = pd.date_range(t0, cut - pd.Timedelta(minutes=15), freq="15min") + pd.Timedelta(seconds=120)
    p = px_slice("BTC", t0 - pd.Timedelta(days=40), cut + pd.Timedelta(hours=6))
    bar = ts.floor("5min") - C.BAR
    spot = p["close"].reindex(bar).to_numpy()
    n = len(ts)
    gm = model if model in G23_MODELS else "markov"
    net = gamma_sign(gm, ts, p, rng) * np.abs(rng.normal(25e6, 8e6, n))
    df = pd.DataFrame({"deribit_BTC.spot": spot, "deribit_BTC.all.net": net}, index=ts)
    for b in ("0dte", "1dte"):
        df[f"deribit_BTC.{b}.net"] = gamma_sign("markov", ts, p, rng) * np.abs(rng.normal(5e6, 2e6, n))
    if not levels:
        return df, p, cut
    hi24 = p["high"].rolling(288, min_periods=200).max().reindex(bar).to_numpy()
    lo24 = p["low"].rolling(288, min_periods=200).min().reindex(bar).to_numpy()
    ma2 = p["close"].rolling(576, min_periods=400).mean().reindex(bar).to_numpy()
    spec = {"0dte": (500.0, 0.002, 0.012), "1dte": (1000.0, 0.004, 0.02), "all": (1000.0, 0.02, 0.08)}
    lv = {(b, t): np.empty(n) for b in G.BUCKETS for t in G.TYPES}
    cur = {}
    redraw = rng.random(n) < 1 / 96
    for j in range(n):
        x = spot[j]
        for b, (step, a, z) in spec.items():
            if model == "extreme":
                if j == 0 or ts[j].minute < 15:
                    m = {"0dte": 0.0, "1dte": 0.003, "all": 0.02}[b]
                    cur[(b, "call_wall")] = math.ceil(hi24[j] * (1 + m) / step) * step
                    cur[(b, "put_wall")] = math.floor(lo24[j] * (1 - m) / step) * step
                cur[(b, "zero_gamma")] = 0.5 * (hi24[j] + lo24[j])
            else:
                if j == 0 or redraw[j]:
                    cur[(b, "call_wall")] = math.ceil(x * (1 + rng.uniform(a, z)) / step) * step
                    cur[(b, "put_wall")] = math.floor(x * (1 - rng.uniform(a, z)) / step) * step
                    cur[(b, "zero_gamma")] = x * (1 + rng.normal(0, 0.015))
                if model == "zgma":
                    cur[(b, "zero_gamma")] = ma2[j]
            if x >= cur[(b, "call_wall")]:
                cur[(b, "call_wall")] = math.ceil(x * 1.003 / step) * step
            if x <= cur[(b, "put_wall")]:
                cur[(b, "put_wall")] = math.floor(x * 0.997 / step) * step
            for t in G.TYPES:
                lv[(b, t)][j] = cur[(b, t)]
    for (b, t), v in lv.items():
        df[f"deribit_BTC.{b}.{t}"] = v
    return df, p, cut


def _gpx(p, df):
    """Prices as gex_eval.evaluate requests them: t0 - 2 days .. t1 + 5 h on a complete 5m grid."""
    a, b = (df.index[0] - pd.Timedelta(days=2)).floor("5min"), (df.index[-1] + pd.Timedelta(hours=5)).floor("5min")
    return p[(p.index >= a) & (p.index <= b)]


def _window(x, cut, bar_open):
    if x is None or len(x) == 0:
        return x
    t = pd.DatetimeIndex(x["t"]) - (C.BAR if bar_open else pd.Timedelta(0))
    return x[np.asarray(t < cut)].reset_index(drop=True)


def g23_tests(df, p, cut, plant_rv=0.0, plant_ac=0.0):
    px = _gpx(p, df)
    if plant_rv or plant_ac:
        px = plant_gamma(px, df, plant_rv, plant_ac)
    t0, t1 = df.index[0], df.index[-1]
    fr4 = _window(G.regime_frame(df, px, "deribit_BTC.all.net", 48), cut, False)
    fr1 = _window(G.regime_frame(df, px, "deribit_BTC.all.net", 12), cut, False)
    r2 = G.regime_test("G2", "", fr4, t0, t1, G._rv_prep, G.ECON_RV, 48)
    r3 = G.regime_test("G3", "", fr1, t0, t1, G._ac_prep, G.ECON_AC, 12)
    return [r2, r3]


def g14_tests(df, p, cut, plant_bounce=0.0):
    px = _gpx(p, df)
    if plant_bounce:
        px = plant_touch(px, df, plant_bounce)
    t0, t1 = df.index[0], df.index[-1]
    ev = _window(G.touch_events(df, px, "deribit_BTC", G.TYPES), cut, True)
    walls = ev[ev["typ"].isin(("call_wall", "put_wall"))] if len(ev) else ev
    zg = ev[ev["typ"] == "zero_gamma"] if len(ev) else ev
    return [G.touch_test("G1", "", walls, t0, t1), G.touch_test("G4", "", zg, t0, t1)]


# ------------------------------------------------------------------ planted effects in PRICES (power, own design)

def _rebuild(px, r):
    """New OHLC from new close log-returns r, keeping each bar's open/high/low offsets relative to its close."""
    c0 = px["close"].to_numpy(float)
    lc = np.log(c0[0]) + np.concatenate([[0.0], np.nancumsum(r[1:])])
    c = np.exp(lc)
    out = px.copy()
    ratio = c / c0
    for k in ("open", "high", "low", "close"):
        out[k] = px[k].to_numpy(float) * ratio
    return out


def plant_gamma(px, df, b_rv, c_ac):
    """G2: 5m returns in the 4 h after a negative-gamma 4h grid point are scaled by exp(b_rv / 2) (ln RV + b_rv).
    G3: in negative-gamma hours, the next hour's return gets + c_ac x the previous hour's return (spread over 12 bars)."""
    idx = px.index
    c = px["close"].to_numpy(float)
    r = np.diff(np.log(c), prepend=np.nan)
    snap = C.asof_index(df.index, idx)
    net = np.where(snap >= 0, df["deribit_BTC.all.net"].to_numpy(float)[np.clip(snap, 0, None)], np.nan)
    sec = (C.ns(idx) // 10 ** 9) % 86400
    if b_rv:
        g = np.flatnonzero(sec % (48 * 300) == 0)
        sc = np.ones(len(r))
        for k in g:
            if net[k] < 0:
                sc[k:k + 48] = math.exp(b_rv / 2)
        r = r * sc
    if c_ac:
        g = np.flatnonzero(sec % 3600 == 0)
        add = np.zeros(len(r))
        for k in g:
            if k >= 12 and k + 12 <= len(r) and net[k] < 0:
                prev = np.nansum(r[k - 12:k])
                add[k:k + 12] += c_ac * prev / 12
        r = r + add
    return _rebuild(px, r)


def plant_touch(px, df, delta):
    """G1/G4: after each REAL touch found on the original prices, the next 12 bars drift by delta in the bounce
    direction (-d), i.e. the 1h outcome of real touches gains +delta; later prices are shifted by the same amount."""
    ev = G.touch_events(df, px, "deribit_BTC", G.TYPES)
    if not len(ev):
        return px
    real = ev[ev["kind"] == "real"]
    c = px["close"].to_numpy(float)
    r = np.diff(np.log(c), prepend=np.nan)
    for k, d in zip(real["k"].to_numpy(int), real["d"].to_numpy(int)):
        r[k + 1:k + 13] += -d * delta / 12
    return _rebuild(px, r)


# =================================================================== L1 / L2 (liquidations)
L_MODELS = ("brk", "brk4h", "wick", "trend3d", "own")
TRIPLES = (("BTC", "ETH", "SOL"), ("XRP", "DOGE", "BNB"), ("ADA", "AVAX", "LINK"), ("LTC", "DOT", "UNI"))


def mech_liq2(px, model, rng):
    """USD of liquidated longs / shorts per 5m bar as a noisy function of the price path up to that bar's close.
    brk    : penetration of the trailing 24h low (longs) / high (shorts) by the bar's low / high, in sigma units
    brk4h  : the same for the trailing 4h range
    wick   : the bar's adverse wick (open -> low for longs, open -> high for shorts) in sigma units, cubed: the close
             may recover, so the close-to-close move (the A9.3 stratum) does not see it
    trend3d: own-bar adverse move x crowding = 1 + 3 x max(0, prior 3-day return in the liquidated side's favour) / sigma_3d
    own    : own-bar close-to-close move in sigma units, cubed (the mechanism A9.3 is designed for)"""
    o, h, lo, c = (px[k].to_numpy(float) for k in ("open", "high", "low", "close"))
    n = len(c)
    with np.errstate(invalid="ignore", divide="ignore"):
        r = np.r_[np.nan, np.diff(np.log(c))]
        sig = pd.Series(r).shift(1).rolling(288, min_periods=144).std().to_numpy()
        x = r / sig
    noise = rng.lognormal(0, 1.0, (2, n))
    bg = rng.lognormal(math.log(3000), 1.2, (2, n)) * (rng.random((2, n)) < 0.6)
    out = {}
    with np.errstate(invalid="ignore", divide="ignore"):
        if model in ("brk", "brk4h"):
            w = 288 if model == "brk" else 48
            lmin = pd.Series(lo).shift(1).rolling(w, min_periods=w // 2).min().to_numpy()
            hmax = pd.Series(h).shift(1).rolling(w, min_periods=w // 2).max().to_numpy()
            pl = np.nan_to_num(np.maximum(0, np.log(lmin / lo)) / sig)
            ps = np.nan_to_num(np.maximum(0, np.log(h / hmax)) / sig)
            k = 3e5 if model == "brk" else 1.2e5
            out["long"], out["short"] = bg[0] + k * pl ** 1.5 * noise[0], bg[1] + k * ps ** 1.5 * noise[1]
        elif model == "wick":
            wl = np.nan_to_num(np.maximum(0, np.log(o / lo)) / sig)
            ws = np.nan_to_num(np.maximum(0, np.log(h / o)) / sig)
            out["long"], out["short"] = bg[0] + 1.5e4 * wl ** 3 * noise[0], bg[1] + 1.5e4 * ws ** 3 * noise[1]
        elif model == "trend3d":
            r3 = np.r_[[np.nan] * 864, np.log(c[864:] / c[:-864])]
            s3 = sig * math.sqrt(864)
            crowd_l = 1 + 3 * np.nan_to_num(np.maximum(0, r3) / s3)      # longs crowded after a rally
            crowd_s = 1 + 3 * np.nan_to_num(np.maximum(0, -r3) / s3)
            zl, zs = np.nan_to_num(np.maximum(0, -x)), np.nan_to_num(np.maximum(0, x))
            out["long"], out["short"] = bg[0] + 1.5e4 * crowd_l * zl ** 3 * noise[0], bg[1] + 1.5e4 * crowd_s * zs ** 3 * noise[1]
        elif model == "own":
            zl, zs = np.nan_to_num(np.maximum(0, -x)), np.nan_to_num(np.maximum(0, x))
            out["long"], out["short"] = bg[0] + 2.5e4 * zl ** 3 * noise[0], bg[1] + 2.5e4 * zs ** 3 * noise[1]
        else:
            raise ValueError(model)
    return out


def l_world(triple, t0, days, model, seed):
    """Bars, coverage and prices of a liquidation look as liq_eval.evaluate builds them (t0 = first usable row,
    prices from t0 - 2 days to t1 + 5 h on BTC's grid, coverage = the logger span)."""
    rng = np.random.default_rng(seed_of("l", "+".join(triple), t0.isoformat(), model, seed))
    cut = t0 + pd.Timedelta(days=days)
    t1 = cut - pd.Timedelta(seconds=1)
    raw = {c: px_slice(c, t0 - pd.Timedelta(days=4), t1 + pd.Timedelta(hours=5)) for c in triple}
    grid = raw[triple[0]].index
    grid = grid[grid >= (t0 - pd.Timedelta(days=2)).floor("5min")]
    px = {c: q.reindex(grid) for c, q in raw.items()}
    covered = np.asarray((grid >= t0) & (grid <= t1))
    bars = {}
    for c in triple:
        u = mech_liq2(raw[c], model, rng)                        # generated on the longer history (sigma warm-up)
        for side in ("long", "short"):
            s = pd.Series(u[side], index=raw[c].index).reindex(grid).to_numpy()
            bars[(c, side)] = np.where(covered, np.nan_to_num(s), 0.0)
    return bars, covered, px, t0, t1, days


def plant_liq(px, bars, covered, coins, delta):
    """Power: after each L1 cascade event found by the real code, the next 12 bars drift by delta in the reversal
    direction (prices change for everything after, including later control bars and z-scores of nothing)."""
    out = dict(px)
    tab = L.cascade_table(bars, covered, px, coins)
    if not len(tab):
        return out
    for c in coins:
        sub = tab[tab["base"] == c]
        if not len(sub):
            continue
        q = px[c]
        cl = q["close"].to_numpy(float)
        r = np.diff(np.log(cl), prepend=np.nan)
        for k, d in zip(sub["k"].to_numpy(int), sub["d"].to_numpy(int)):
            r[k + 1:k + 13] += d * delta / 12
        out[c] = _rebuild(q, r)
    return out


def l_tests(bars, covered, px, t0, t1, days, coins, need_placebo="auto", n_draws=L.N_SHUFFLE):
    """L1/L2 exactly as liq_eval.evaluate (primary set). The shuffle placebo (1000 draws, seed 7) is computed only when
    it can change the verdict (same EXP/CONF sign and |t_day CONF| >= the A9 candidate value) unless need_placebo is
    True; otherwise p stays NaN and the verdict (NO_EFFECT / INSUFFICIENT) is the same as with p."""
    tab = L.cascade_table(bars, covered, px, list(coins))
    days_ = days
    res = [L.cascade_test(tid, "", tab, col, t0, t1, 1.0, days_) for tid, col in (("L1", "y1h"), ("L2", "y4h"))]
    if all(r["verdict"] == "INSUFFICIENT" for r in res):
        return res, False

    def matters(r):
        if r["verdict"] == "INSUFFICIENT":
            return False
        conf, exp = r.get("conf") or {}, r.get("exp") or {}
        tc, which = C.decision_t(conf)
        _tcf, tca, _g = C.t_crit(conf, which)
        same = np.isfinite(exp.get("est", np.nan)) and np.isfinite(conf.get("est", np.nan)) and \
            np.sign(exp["est"]) == np.sign(conf["est"]) and exp["est"] != 0
        return bool(same and np.isfinite(tc) and abs(tc) >= tca)
    if need_placebo is True or (need_placebo == "auto" and any(matters(r) for r in res)):
        conf_start = C.split_bounds(t0, t1)[1]
        draws = L.shuffle_placebo(bars, covered, px, list(coins), conf_start, z_thrs=(L.Z_CASCADE,), n_draws=n_draws)
        res = [L.cascade_test(tid, "", tab, col, t0, t1, 1.0, days_, placebo=draws[(L.Z_CASCADE, L.HORIZONS[col])])
               for tid, col in (("L1", "y1h"), ("L2", "y4h"))]
        return res, True
    return res, False


# =================================================================== row for CSV

def row(fam, model, t0, days, seed, r, extra=None):
    conf, exp = r.get("conf") or {}, r.get("exp") or {}
    tc, which = C.decision_t(conf)
    tcf, tca, g = C.t_crit(conf, which)
    d = {"fam": fam, "model": model, "t0": t0.isoformat(), "days": days, "seed": seed, "test": r["id"],
         "verdict": r["verdict"], "est_conf": conf.get("est"), "est_exp": exp.get("est"), "t_conf": tc, "which": which,
         "G": g, "t_crit": tcf, "t_cand": tca, "p_conf": conf.get("p"), "p_floor": conf.get("p_floor"),
         "t_week": conf.get("t_week"), "n_weeks": conf.get("n_weeks"), "n": r.get("n")}
    d.update(extra or {})
    return d
