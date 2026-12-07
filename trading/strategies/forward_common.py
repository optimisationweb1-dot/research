"""Shared helpers for the forward test (data from 2026-09-01 on; see research/forward_prereg.md).

Nothing here changes a strategy: configs are executed exactly like bt.runner._one does
(strategy(df, **params) -> bt.engine.simulate with the function's MAX_HOLD / LIMIT_TTL), the
only difference being that the signal frame is computed once and simulated under both cost
scenarios (signals do not depend on costs).

IMPORTANT: this module must not import any strategies.* module at import time. Several strategy
modules monkey-patch bt.data helpers when imported (bt.data._asof, bt.data.merge_metrics); the
original results were produced by `python3 -m bt.runner <module>` with only ONE strategy module
imported, so every config is re-run in a fresh process that imports only its own module.
"""
import importlib
import json
import math
import os

import numpy as np
import pandas as pd

from bt.data import HOLDOUT, ROOT, SYMBOLS, load
from bt.engine import FWD_START, IS_END, simulate
from bt.runner import COST_SCENARIOS

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RESULTS = os.path.join(HERE, "results")
TRADES_DIR = os.path.join(ROOT, "forward", "trades")        # gitignored (trading/data/)
MAIN, HOLD = list(SYMBOLS), list(HOLDOUT)
ALL20 = MAIN + HOLD
UNIVERSES = {"main": MAIN, "holdout": HOLD, "all20": ALL20}
HARM_ROOT = os.path.join(ROOT, "forward", "harm_root")     # built by strategies.forward_metrics_harmonize


def use_variant(variant):
    """'raw'  = the re-downloaded archive as is (bt.data.ROOT untouched);
    'harm' = metrics stamps harmonized to the September-2026 cache convention (see
             strategies/forward_metrics_harmonize.py). Only the metrics files differ.
    Must be called before any bar is loaded in this process."""
    import bt.data as _bd
    if variant == "harm":
        if not os.path.isdir(os.path.join(HARM_ROOT, "metrics")):
            raise FileNotFoundError("run: python3 -m strategies.forward_metrics_harmonize")
        _bd.ROOT = HARM_ROOT
    elif variant != "raw":
        raise ValueError(variant)

# ---------------------------------------------------------------- frozen candidate definitions
PRIMARY = {
    "P1": {"name": "TSMOM 1d", "module": "strategies.trend_momentum", "fn": "tsmom", "tf": "1d",
           "params": {"K": 72, "z0": 0.5}, "load": {}, "verdict_universe": "all20",
           "registry_id": "trend_momentum_c_tsmom_1d"},
    "P2": {"name": "crowd positioning 4h", "module": "strategies.funding_positioning", "fn": "rcrowd_4h",
           "tf": "4h", "params": {"src": "level", "pct": 0.9}, "load": {"metrics": True, "funding": True},
           "verdict_universe": "main", "registry_id": "funding_positioning_C_level_4h"},
    "P3": {"name": "OI squeeze-follow 1h", "module": "strategies.oi_flow", "fn": "squeeze", "tf": "1h",
           "params": {"k_hours": 1, "move_atr": 2.0, "mode": "follow"}, "load": {"metrics": True},
           "verdict_universe": "main", "registry_id": "oi_flow_squeezefollow_1h"},
}
# named secondary claims / controls (ids of registry configs, plus extra configs defined in forward_run)
SECONDARY_IDS = {
    "S_b_emapb_4h": "trend_momentum_b_emapb_4h",
    "S_e_donch_1h_dvol_lo": "trend_momentum_e_regime_1h",
    "S_capit_follow_1h": "oi_flow_capitfollow_1h",
    "CTL_impulse_1h": "oi_flow_impulsectl_1h",
    "CTL_price_twin_4h": "funding_positioning_R2ctlPrice_4h",
}


# ---------------------------------------------------------------- running a config

def run_config(module, fn, tf, params, load_kw, symbols, end=None, costs=("base", "harsh")):
    """Returns {cost_name: trades DataFrame}. `end` (exclusive) truncates the bars (used by the
    pre-registration power script so that no forward bar can be touched)."""
    mod = importlib.import_module(module)
    strat = getattr(mod, fn)
    out = {c: [] for c in costs}
    for sym in symbols:
        df = load(sym, tf, end=end, **load_kw)
        sig = strat(df, **params)
        pre = df["close"][df.index < FWD_START]
        c_trunc = float(pre.iloc[-1]) if len(pre) else float("nan")   # last close of the research data
        lim = sig["entry_limit"] if "entry_limit" in sig else None
        for c in costs:
            tr = simulate(df, sig, COST_SCENARIOS[c], getattr(strat, "MAX_HOLD", None),
                          getattr(strat, "LIMIT_TTL", None), sym)
            if len(tr):
                tr["is_limit"] = lim.reindex(tr["t_signal"]).notna().to_numpy() if lim is not None else False
                tr["c_trunc"] = c_trunc
                out[c].append(tr)
    return {c: (pd.concat(v, ignore_index=True) if v else pd.DataFrame()) for c, v in out.items()}


def truncated_oos_R(tr, cost_name):
    """R of the research-OOS trades as the September run saw them: a trade still open at
    2026-08-31 23:59 was marked 'end' at the last close (taker fee, no slippage). Lets the old OOS
    summary be reproduced exactly from a run on the longer history."""
    cs = COST_SCENARIOS[cost_name]
    oos = tr[(tr["t_entry"] >= IS_END) & (tr["t_entry"] < FWD_START)]
    R = oos["R"].to_numpy(float).copy()
    st = (oos["t_exit"] >= FWD_START).to_numpy()
    if st.any():
        o = oos[st]
        fee_in = np.where(o["is_limit"].to_numpy(bool), cs.maker, cs.taker)
        gross = o["dir"].to_numpy(float) * (o["c_trunc"].to_numpy(float) - o["entry"].to_numpy(float))
        fees = o["entry"].to_numpy(float) * fee_in + o["c_trunc"].to_numpy(float) * cs.taker
        R[st] = (gross - fees) / (o["entry"].to_numpy(float) - o["stop"].to_numpy(float)).__abs__()
    return R, int(st.sum())


def cfg_key(module, fn, tf, params, load_kw):
    return json.dumps([module, fn, tf, params, load_kw], sort_keys=True)


# ---------------------------------------------------------------- statistics

def week_key(ts):
    """Monday-based calendar week (UTC) of a tz-aware timestamp series."""
    d = pd.DatetimeIndex(ts).tz_convert("UTC").floor("1D")
    return np.asarray(d - pd.to_timedelta(d.dayofweek, unit="D"))


def day_key(ts):
    return np.asarray(pd.DatetimeIndex(ts).tz_convert("UTC").floor("1D"))


def cluster_se(R, keys):
    """Cluster-robust SE of the mean of R (CR1: G/(G-1) small-sample factor)."""
    R = np.asarray(R, float)
    if len(R) < 2:
        return float("nan"), 0
    e = pd.Series(R - R.mean()).groupby(np.asarray(keys)).sum().to_numpy()
    g = len(e)
    if g < 2:
        return float("nan"), g
    return math.sqrt((e ** 2).sum() * g / (g - 1)) / len(R), g


def _r(x, k=3):
    return None if x is None or (isinstance(x, float) and not math.isfinite(x)) else round(float(x), k)


def stats(tr, col="R"):
    """n, win%, avg R, sum R, sd, naive t and day/week-clustered t (clusters by ENTRY time)."""
    if tr is None or len(tr) == 0:
        return {"n": 0}
    R = tr[col].to_numpy(float)
    n = len(R)
    sd = R.std(ddof=1) if n > 1 else float("nan")
    se_n = sd / math.sqrt(n) if n > 1 else float("nan")
    se_d, gd = cluster_se(R, day_key(tr["t_entry"]))
    se_w, gw = cluster_se(R, week_key(tr["t_entry"]))
    m = R.mean()
    t = lambda se: _r(m / se, 2) if se and se == se and se > 0 else None
    return {"n": int(n), "win_pct": _r(100 * (R > 0).mean(), 1), "avg_R": _r(m, 4), "sum_R": _r(R.sum(), 2),
            "sd_R": _r(sd, 3), "se_naive": _r(se_n, 4), "t_naive": t(se_n),
            "se_day": _r(se_d, 4), "t_day": t(se_d), "n_days": int(gd),
            "se_week": _r(se_w, 4), "t_week": t(se_w), "n_weeks": int(gw)}


def split_masks(tr, fwd_end=None):
    te = tr["t_entry"]
    m = {"IS": te < IS_END, "OOS": (te >= IS_END) & (te < FWD_START), "FWD": te >= FWD_START}
    if fwd_end is not None:
        m["FWD"] = m["FWD"] & (te < fwd_end)
    return m


def week_block_bootstrap(tr, col="R", B=5000, seed=11):
    """Percentile CI of the mean R, resampling whole entry-weeks with replacement."""
    if tr is None or len(tr) < 2:
        return None
    wk = week_key(tr["t_entry"])
    g = pd.DataFrame({"w": wk, "R": tr[col].to_numpy(float)}).groupby("w")["R"].agg(["sum", "count"])
    s, c = g["sum"].to_numpy(), g["count"].to_numpy()
    G = len(s)
    if G < 3:
        return None
    rng = np.random.default_rng(seed)
    idx = rng.integers(0, G, size=(B, G))
    means = s[idx].sum(axis=1) / np.maximum(c[idx].sum(axis=1), 1)
    lo, hi = np.percentile(means, [2.5, 97.5])
    return {"lo95": _r(lo, 4), "hi95": _r(hi, 4), "p_le_0": _r(float((means <= 0).mean()), 4),
            "n_weeks": int(G), "B": B}


# ---------------------------------------------------------------- funding P&L (separate line)

_FUND = {}


def funding_R(trades):
    """Per-trade funding P&L in R (the engine ignores funding). Long pays +rate, short receives it,
    for each settlement strictly inside (t_entry, t_exit]. Notional approximated by the entry
    notional. Returns (R series, covered flag series): covered=False when the trade was still open
    after the last settlement in the archive (funding archive ends 2026-11-30)."""
    if trades is None or len(trades) == 0:
        return pd.Series(dtype=float), pd.Series(dtype=bool)
    out = np.zeros(len(trades))
    cov = np.ones(len(trades), bool)
    for i, r in enumerate(trades.itertuples(index=False)):
        if r.symbol not in _FUND:
            f = pd.read_parquet(os.path.join(ROOT, "funding", f"{r.symbol}.parquet"))
            _FUND[r.symbol] = (f["ts"].dt.floor("min").dt.tz_convert(None).to_numpy("datetime64[ns]"),
                               f["funding"].to_numpy(float))
        ts, fr = _FUND[r.symbol]
        te = np.datetime64(pd.Timestamp(r.t_entry).tz_convert(None), "ns")
        tx = np.datetime64(pd.Timestamp(r.t_exit).tz_convert(None), "ns")
        a, b = np.searchsorted(ts, te, "right"), np.searchsorted(ts, tx, "right")
        out[i] = -r.dir * fr[a:b].sum() / (r.risk_pct / 100)
        cov[i] = tx <= ts[-1] + np.timedelta64(8, "h")
    return pd.Series(out, index=trades.index), pd.Series(cov, index=trades.index)


def save_trades(tr, name):
    os.makedirs(TRADES_DIR, exist_ok=True)
    path = os.path.join(TRADES_DIR, name + ".parquet")
    (tr if len(tr) else pd.DataFrame({"symbol": []})).to_parquet(path, index=False)
    return path


def load_trades(name):
    path = os.path.join(TRADES_DIR, name + ".parquet")
    tr = pd.read_parquet(path)
    return tr if "R" in tr.columns else pd.DataFrame()
