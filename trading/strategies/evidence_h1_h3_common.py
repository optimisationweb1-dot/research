"""Shared helpers for the evidence_h1_h3 study (pre-registration: research/evidence_h1_h3_prereg.md).

H1 = reversal around the 08:00 UTC Deribit expiry, H3 = quarter-hour effect (Kim & Hansen 2026).
Nothing here looks at prices by itself: only period bookkeeping and small-sample statistics.
"""
import math
import os

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RESULTS = os.path.join(HERE, "results")

# period -> (first decision time inclusive, end exclusive, `end` passed to bt.data.load)
PERIODS = {
    "IS": ("2023-01-01", "2025-01-01"),
    "OOS": ("2025-01-01", "2026-09-01"),
    "FWD": ("2026-09-01", "2027-01-01"),
}
H1_SYMBOLS = ["BTCUSDT", "ETHUSDT"]
H3_PAPER = ["BTCUSDT", "ETHUSDT", "XRPUSDT", "SOLUSDT", "DOGEUSDT", "ADAUSDT"]   # contracts of the paper
MAIN10 = ["BTCUSDT", "ETHUSDT", "SOLUSDT", "XRPUSDT", "DOGEUSDT", "BNBUSDT", "ADAUSDT", "AVAXUSDT",
          "LINKUSDT", "LTCUSDT"]


def ts(s):
    return pd.Timestamp(s, tz="UTC")


def period_bounds(period):
    a, b = PERIODS[period]
    return ts(a), ts(b)


def rnd(x, k=4):
    if x is None:
        return None
    x = float(x)
    return None if not math.isfinite(x) else round(x, k)


def ns(idx):
    """int64 nanoseconds since epoch (UTC), whatever resolution the index is stored in."""
    idx = pd.DatetimeIndex(idx)
    idx = idx.tz_localize("UTC") if idx.tz is None else idx.tz_convert("UTC")
    return np.asarray(idx.as_unit("ns").asi8)


def day_key(idx):
    return ns(pd.DatetimeIndex(idx).floor("1D"))


def week_key(idx):
    d = pd.DatetimeIndex(idx).floor("1D")
    return ns(d - pd.to_timedelta(d.day_of_week, unit="D"))


def _cluster_meat(U, keys):
    """Sum of outer products of per-cluster score sums; CR1 factor G/(G-1). U: (n, k)."""
    df = pd.DataFrame(U)
    s = df.groupby(np.asarray(keys)).sum().to_numpy()
    g = len(s)
    if g < 2:
        return np.full((U.shape[1], U.shape[1]), np.nan), g
    return s.T @ s * g / (g - 1), g


def ols(X, y, clusters=None):
    """OLS with optional cluster-robust covariances.

    X: (n, k) regressors (include the constant yourself), y: (n,), clusters: dict name -> keys.
    Returns coef, naive se and {name: se} for each clustering, plus the number of clusters.
    """
    X = np.asarray(X, float)
    y = np.asarray(y, float)
    n, k = X.shape
    xtx_inv = np.linalg.pinv(X.T @ X)
    b = xtx_inv @ X.T @ y
    e = y - X @ b
    out = {"n": int(n), "coef": b, "resid": e,
           "se_naive": np.sqrt(np.diag(xtx_inv) * (e @ e) / max(n - k, 1)), "se": {}, "g": {}}
    for name, keys in (clusters or {}).items():
        meat, g = _cluster_meat(X * e[:, None], keys)
        out["se"][name] = np.sqrt(np.diag(xtx_inv @ meat @ xtx_inv))
        out["g"][name] = int(g)
    return out


def coef_report(res, j, clusters=("day", "week")):
    """Flat dict for coefficient j of an `ols` result."""
    b = res["coef"][j]
    o = {"n": res["n"], "est": rnd(b, 5), "t_naive": rnd(b / res["se_naive"][j], 2)}
    for c in clusters:
        if c in res["se"]:
            se = res["se"][c][j]
            o[f"t_{c}"] = rnd(b / se, 2) if se and se > 0 else None
            o[f"n_{c}s"] = res["g"][c]
    return o


def mean_report(x, idx, scale=1.0):
    """Mean of x with naive / day-clustered / week-clustered t (idx: decision timestamps)."""
    x = np.asarray(x, float) * scale
    if len(x) < 3:
        return {"n": int(len(x))}
    res = ols(np.ones((len(x), 1)), x, {"day": day_key(idx), "week": week_key(idx)})
    return coef_report(res, 0)


def hac_slope(x, y, tpos, n_time, lag, week=None, day=None):
    """Pooled slope of y on x (both already demeaned per symbol) for a panel.

    Scores x*e are summed across symbols per time position `tpos` (0..n_time-1), then a Bartlett
    HAC with `lag` lags is applied to that time series (cross-sectional correlation is kept inside
    each time sum). Optional cluster-robust t by week / day keys (arrays aligned with x).
    """
    x = np.asarray(x, float)
    y = np.asarray(y, float)
    sxx = float(x @ x)
    b = float(x @ y) / sxx
    e = y - b * x
    u = x * e
    g = np.bincount(tpos, weights=u, minlength=n_time)
    v = float(g @ g)
    for l in range(1, lag + 1):
        v += 2.0 * (1.0 - l / (lag + 1.0)) * float(g[l:] @ g[:-l])
    out = {"n": int(len(x)), "b": b, "se_hac": math.sqrt(max(v, 0.0)) / sxx,
           "se_naive": math.sqrt(float(e @ e) / max(len(x) - 2, 1) / sxx)}
    for name, keys in (("week", week), ("day", day)):
        if keys is not None:
            s = pd.Series(u).groupby(np.asarray(keys)).sum().to_numpy()
            gk = len(s)
            out[f"se_{name}"] = math.sqrt(float(s @ s) * gk / max(gk - 1, 1)) / sxx
            out[f"n_{name}s"] = int(gk)
    return out


def slope_report(o):
    b = o["b"]
    r = {"n": o["n"], "b": rnd(b, 4), "t_naive": rnd(b / o["se_naive"], 2), "t_hac": rnd(b / o["se_hac"], 2)}
    for name in ("day", "week"):
        if f"se_{name}" in o:
            r[f"t_{name}"] = rnd(b / o[f"se_{name}"], 2)
            r[f"n_{name}s"] = o[f"n_{name}s"]
    if "se_week" in o:   # pre-registered decision statistic t* = the smaller |t| of HAC and week-cluster
        th, tw = b / o["se_hac"], b / o["se_week"]
        r["t_star"] = rnd(th if abs(th) < abs(tw) else tw, 2)
    return r


def trade_stats(tr, col="R"):
    """n, avg R, naive t, day- and week-clustered t (clusters by ENTRY time), avg net bps."""
    if tr is None or len(tr) == 0:
        return {"n": 0}
    R = tr[col].to_numpy(float)
    o = mean_report(R, tr["t_entry"])
    out = {"n": o["n"], "avg_R": rnd(R.mean(), 4), "t_naive": o.get("t_naive"), "t_day": o.get("t_day"),
           "t_week": o.get("t_week"), "n_days": o.get("n_days"), "n_weeks": o.get("n_weeks"),
           "win_pct": rnd(100 * (R > 0).mean(), 1), "sum_R": rnd(R.sum(), 2)}
    if "ret_pct" in tr:
        out["avg_net_bps"] = rnd(100 * tr["ret_pct"].mean(), 2)
    return out
