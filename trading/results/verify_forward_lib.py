"""verify_forward: independent helpers (verifier's own code path).

Deliberately does NOT import strategies.forward_* (the code under review), bt.engine or bt.data.load.
Everything is rebuilt from the raw cache files:
  bars()            5m klines parquet -> 1h / 4h / 1d bars by integer bucketing of open_time
  metrics_T()       metrics archive with the stamp convention detected per day by an own statistic
                    (squared error of log taker ratio vs the kline taker ratio at T and at T-5min),
                    optionally shifted to the start-of-window convention ("harm")
  asof()            latest snapshot with ts + lag <= bar close (numpy searchsorted)
  sim_bars()        bar-by-bar state machine written from the FILLS text of bt/engine.py's docstring
                    (market entries only): pending -> position -> stop / target / time / exit_signal
  stats / cluster t / week block bootstrap / verdict rules (prereg section 7)
"""
import math
import os

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
TRADING = os.path.dirname(HERE)
DATA = os.path.join(TRADING, "data")
MAIN = ["BTCUSDT", "ETHUSDT", "SOLUSDT", "XRPUSDT", "DOGEUSDT", "BNBUSDT", "ADAUSDT", "AVAXUSDT", "LINKUSDT", "LTCUSDT"]
HOLD = ["APTUSDT", "ARBUSDT", "ATOMUSDT", "BCHUSDT", "DOTUSDT", "ETCUSDT", "FILUSDT", "NEARUSDT", "OPUSDT", "UNIUSDT"]
ALL20 = MAIN + HOLD
IS_END = pd.Timestamp("2025-01-01", tz="UTC")
FWD_START = pd.Timestamp("2026-09-01", tz="UTC")
MS = {"5m": 300_000, "1h": 3_600_000, "4h": 14_400_000, "1d": 86_400_000}
TAKER, MAKER, SLIP = 0.0005, 0.0002, 0.0002          # base costs (bt/README.md)
HARSH = (0.0006, 0.0004, 0.0005)

_K5 = {}


def k5(symbol):
    if symbol not in _K5:
        _K5[symbol] = pd.read_parquet(os.path.join(DATA, "klines", "5m", f"{symbol}.parquet"),
                                      columns=["open_time", "open", "high", "low", "close", "volume", "buy_vol"])
    return _K5[symbol]


def bars(symbol, tf):
    """dict of numpy arrays: t (open time, ms), o, h, l, c. Buckets = floor(open_time / tf)."""
    k = k5(symbol)
    t = k["open_time"].to_numpy(np.int64)
    b = t // MS[tf]
    first = np.flatnonzero(np.r_[True, b[1:] != b[:-1]])
    last = np.r_[first[1:] - 1, len(b) - 1]
    o = k["open"].to_numpy(float)[first]
    c = k["close"].to_numpy(float)[last]
    h = np.maximum.reduceat(k["high"].to_numpy(float), first)
    l = np.minimum.reduceat(k["low"].to_numpy(float), first)
    return {"t": b[first] * MS[tf], "o": o, "h": h, "l": l, "c": c}


def metrics_raw(symbol):
    m = pd.read_parquet(os.path.join(DATA, "metrics", f"{symbol}.parquet"))
    ts = m["ts"].dt.tz_convert("UTC").dt.tz_localize(None).to_numpy("datetime64[ms]").astype(np.int64)
    return ts, m


def day_convention(symbol):
    """Per UTC day: 'T' if the metrics row stamped T matches the 5m kline OPENED at T, 'E' if it
    matches the kline opened at T-5min (stamp = end of window). Own statistic: mean squared error of
    log(sum_taker_long_short_vol_ratio) against log(buy/sell) of the kline; ratio of the two errors
    must be < 0.25, otherwise '?'."""
    k = k5(symbol)
    kt = k["open_time"].to_numpy(np.int64)
    bv = k["buy_vol"].to_numpy(float)
    sv = k["volume"].to_numpy(float) - bv
    with np.errstate(divide="ignore", invalid="ignore"):
        kr = np.log(bv / sv)
    ts, m = metrics_raw(symbol)
    tr = m["sum_taker_long_short_vol_ratio"].to_numpy(float)
    with np.errstate(divide="ignore", invalid="ignore"):
        lt = np.log(np.where(tr > 0, tr, np.nan))

    def at(shift):
        i = np.searchsorted(kt, ts - shift)
        i = np.clip(i, 0, len(kt) - 1)
        ok = kt[i] == ts - shift
        return np.where(ok, kr[i], np.nan)

    e0 = (lt - at(0)) ** 2
    e5 = (lt - at(MS["5m"])) ** 2
    ok = np.isfinite(e0) & np.isfinite(e5)
    day = ts // MS["1d"]
    df = pd.DataFrame({"day": day[ok], "e0": e0[ok], "e5": e5[ok]}).groupby("day").mean()
    flag = np.where(df["e0"] < 0.25 * df["e5"], "T", np.where(df["e5"] < 0.25 * df["e0"], "E", "?"))
    return pd.Series(flag, index=df.index)          # index = day number since epoch


SEPT_T_FROM = pd.Timestamp("2024-03-04", tz="UTC").value // 10 ** 6   # claim under test: Sept cache was T from here


def metrics_series(symbol, col, variant):
    """(ts_ms sorted, values). variant 'raw' = archive as downloaded; 'harm' = rows of days detected as
    end-stamped ('E') and dated >= 2024-03-04 are moved back by 5 minutes (start-of-window convention)."""
    ts, m = metrics_raw(symbol)
    v = m[col].to_numpy(float)
    if variant == "harm":
        f = day_convention(symbol).replace("?", np.nan).ffill().bfill()
        isE = pd.Series(ts // MS["1d"]).map(f).fillna("T").to_numpy() == "E"
        ts = np.where(isE & (ts >= SEPT_T_FROM), ts - MS["5m"], ts)
        order = np.argsort(ts, kind="stable")
        ts, v = ts[order], v[order]
        keep = np.r_[ts[1:] != ts[:-1], True]        # duplicates: keep the last (the shifted row)
        ts, v = ts[keep], v[keep]
    elif variant != "raw":
        raise ValueError(variant)
    return ts, v


def asof(ts, vals, t_close, lag_ms=6 * 60 * 1000):
    """Latest value with ts + lag <= t_close (vectorised)."""
    i = np.searchsorted(ts, np.asarray(t_close) - lag_ms, side="right") - 1
    return np.where(i >= 0, vals[np.clip(i, 0, len(vals) - 1)], np.nan)


def atr14(h, l, c, n=14):
    pc = np.r_[np.nan, c[:-1]]
    tr = np.fmax(h - l, np.fmax(np.abs(h - pc), np.abs(l - pc)))
    out = np.empty(len(tr))
    out[0] = tr[0]
    a = 1.0 / n
    for i in range(1, len(tr)):
        out[i] = out[i - 1] + a * (tr[i] - out[i - 1])
    return out


# ---------------------------------------------------------------- simulator (own state machine)

def sim_bars(B, sig, stop, tgt=None, exit_sig=None, max_hold=None, costs=(TAKER, MAKER, SLIP), symbol="",
             hook=None):
    """Bar-by-bar state machine, market entries only. Decisions are taken at the close of bar i.
    Rules (bt/engine.py docstring, FILLS):
      entry  open[i+1]*(1 +/- slip), taker; skipped if the fill is not on the right side of the stop
      stop   intrabar, stop price (open if the bar gaps through it, never on the fill bar), taker + slip
      target limit at the target price, maker; stop wins if both in one bar
      time / exit_signal: next open, taker + slip
      one position per symbol; the bar on which a stop/target exit happens may give a new signal,
      a bar whose close decided a time/exit_signal exit may not.
      open at the data end: marked at the last close, taker fee, no slippage ('end').
    hook(i, state) lets the caller supply signals lazily (P1 via the bot's signal function)."""
    taker, maker, slip = costs
    t, o, h, l, c = B["t"], B["o"], B["h"], B["l"], B["c"]
    n = len(t)
    max_hold = max_hold or 10 ** 9
    out = []
    pos = None            # dict(d, entry, stop, tgt, k0, i_sig)
    pend = None           # dict(d, stop, tgt, i_sig)
    for i in range(n):
        just_time_exit = False
        if pend is not None:                      # fill at the open of bar i
            d = pend["d"]
            e = o[i] * (1 + d * slip)
            if (d > 0 and e > pend["stop"]) or (d < 0 and e < pend["stop"]):
                pos = {"d": d, "entry": e, "stop": pend["stop"], "tgt": pend["tgt"], "k0": i, "i_sig": pend["i_sig"]}
            pend = None
        if pos is not None:
            d, st, tg = pos["d"], pos["stop"], pos["tgt"]
            done = None
            if (d > 0 and l[i] <= st) or (d < 0 and h[i] >= st):
                gap = i > pos["k0"] and ((d > 0 and o[i] < st) or (d < 0 and o[i] > st))
                done = ((o[i] if gap else st) * (1 - d * slip), i, "stop", taker)
            elif tg is not None and tg == tg and ((d > 0 and h[i] >= tg) or (d < 0 and l[i] <= tg)):
                done = (tg, i, "target", maker)
            elif i == n - 1:
                done = (c[i], i, "end", taker)
            elif i - pos["k0"] + 1 >= max_hold:
                done = (o[i + 1] * (1 - d * slip), i + 1, "time", taker)
                just_time_exit = True
            elif exit_sig is not None and exit_sig(i, pos):
                done = (o[i + 1] * (1 - d * slip), i + 1, "exit_signal", taker)
                just_time_exit = True
            if done:
                px, ke, reason, fee = done
                risk = abs(pos["entry"] - st)
                R = (d * (px - pos["entry"]) - pos["entry"] * taker - px * fee) / risk
                out.append({"symbol": symbol, "dir": d, "t_signal": t[pos["i_sig"]], "t_entry": t[pos["k0"]],
                            "t_exit": t[ke], "entry": pos["entry"], "stop": st, "target": tg, "exit": px,
                            "reason": reason, "R": R, "bars": ke - pos["k0"] + 1, "risk_pct": 100 * risk / pos["entry"]})
                pos = None
        if pos is None and not just_time_exit and i < n - 1:
            s = sig(i) if callable(sig) else sig[i]
            if s:
                sp = stop(i, s) if callable(stop) else stop[i]
                if sp == sp:
                    tg = None if tgt is None else (tgt(i, s) if callable(tgt) else tgt[i])
                    pend = {"d": 1 if s > 0 else -1, "stop": sp, "tgt": tg, "i_sig": i}
    tr = pd.DataFrame(out)
    if len(tr):
        for k in ("t_signal", "t_entry", "t_exit"):
            tr[k] = pd.to_datetime(tr[k], unit="ms", utc=True)
    return tr


# ---------------------------------------------------------------- statistics (own implementation)

def _keys(ts, freq):
    d = pd.DatetimeIndex(ts).tz_convert("UTC").as_unit("ns").normalize()
    if freq == "W":
        d = d - pd.to_timedelta(d.weekday, unit="D")      # Monday-based week
    return d.asi8


def cluster_t(R, keys):
    """t of the mean with cluster-robust SE, CR1 factor G/(G-1). Written via np.bincount."""
    R = np.asarray(R, float)
    n = len(R)
    if n < 2:
        return float("nan"), float("nan"), 0
    _, inv = np.unique(keys, return_inverse=True)
    G = inv.max() + 1
    if G < 2:
        return float("nan"), float("nan"), int(G)
    s = np.bincount(inv, weights=R - R.mean())
    se = math.sqrt(G / (G - 1) * float((s ** 2).sum())) / n
    return R.mean() / se, se, int(G)


def stats(tr):
    if tr is None or len(tr) == 0:
        return {"n": 0}
    R = tr["R"].to_numpy(float)
    n = len(R)
    sd = R.std(ddof=1) if n > 1 else float("nan")
    td, sed, gd = cluster_t(R, _keys(tr["t_entry"], "D"))
    tw, sew, gw = cluster_t(R, _keys(tr["t_entry"], "W"))
    r = lambda x, k=3: None if x != x else round(float(x), k)
    return {"n": n, "win_pct": r(100 * (R > 0).mean(), 1), "avg_R": r(R.mean(), 4), "sum_R": r(R.sum(), 2), "sd": r(sd),
            "t_naive": r(R.mean() / (sd / math.sqrt(n)), 2) if n > 1 and sd > 0 else None,
            "t_day": r(td, 2), "t_week": r(tw, 2), "se_week": r(sew, 4), "n_days": gd, "n_weeks": gw}


def boot_ci(tr, B=5000, seed=777):
    """95% percentile CI of the mean R: resample entry weeks with replacement (ratio estimator)."""
    if tr is None or len(tr) < 2:
        return None
    k = _keys(tr["t_entry"], "W")
    _, inv = np.unique(k, return_inverse=True)
    G = inv.max() + 1
    if G < 3:
        return None
    s = np.bincount(inv, weights=tr["R"].to_numpy(float))
    c = np.bincount(inv).astype(float)
    rng = np.random.default_rng(seed)
    ix = rng.integers(0, G, size=(B, G))
    m = s[ix].sum(1) / c[ix].sum(1)
    lo, hi = np.percentile(m, [2.5, 97.5])
    return [round(float(lo), 3), round(float(hi), 3)]


def split(tr):
    te = tr["t_entry"]
    return tr[te < IS_END], tr[(te >= IS_END) & (te < FWD_START)], tr[te >= FWD_START]


def verdict(F, Fh, O, P, p_pl=None, m_ctl=None, primary=True):
    """Pre-registered rules, research/forward_prereg.md section 7 (order: C, S, W, else UNCHANGED)."""
    mF, tF, mO, tO, mP, tP = F["avg_R"], F["t_week"], O["avg_R"], O["t_week"], P["avg_R"], P["t_week"]
    zD = (mF - mO) / math.sqrt(F["se_week"] ** 2 + O["se_week"] ** 2)
    C = [tF <= -2.0, mP <= 0, (mF < 0 and zD <= -2.0)]
    S = [mF > 0 and Fh["avg_R"] > 0, tF >= 1.0, tP >= 2.0 and tP > tO]
    if primary:
        S.append(p_pl is not None and p_pl <= 0.10)
        if m_ctl is not None:
            S.append(mF > m_ctl)
    W = [mF <= 0, tP <= tO - 0.30]
    lab = "CONTRADICTED" if any(C) else "SUPPORTED" if all(S) else "WEAKENED" if any(W) else "UNCHANGED"
    return {"label": lab, "m_F": mF, "t_F": tF, "m_O": mO, "t_O": tO, "m_P": mP, "t_P": tP, "z_D": round(zD, 2),
            "C": C, "S": S, "W": W, "p_pl": p_pl, "m_ctl": m_ctl}
