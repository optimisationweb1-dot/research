"""GEX logger evaluation - section A of trading/research/loggers_prereg.md.

Reads live/state/gex/YYYY-MM.jsonl[.gz] (logger v1 and v2 rows mixed), tolerates error snapshots, partial
lines and missing keys. Tests: G1 walls as support/resistance, G4 zero gamma as S/R (both vs placebo levels),
G2 gamma sign -> forward realized volatility, G3 gamma sign -> return autocorrelation, plus the descriptive
IBIT-vs-Deribit agreement.
"""
import math
import os

import numpy as np
import pandas as pd

from . import common as C

SRC_COIN = {"deribit_BTC": "BTC", "deribit_ETH": "ETH", "ibit": "BTC"}
STEP = {"deribit_BTC": 1000.0, "deribit_ETH": 50.0}
BUCKETS = ("all", "0dte", "1dte")
TYPES = ("call_wall", "put_wall", "zero_gamma")
TOL, APPROACH, LOOK, COOLDOWN, MAX_DIST = 0.0005, 0.003, 12, 48, 0.15
MERGE_TOL, PLACEBO_EXCL = 0.001, 0.0015
HORIZONS = {"y15m": 3, "y1h": 12, "y4h": 48}
MIN_TOUCH = {"total": 100, "exp": 60, "conf": 40, "conf_days": 15}
MIN_REGIME_DAYS, MIN_REGIME_SHARE = 45, 0.15
ECON_TOUCH, ECON_RV, ECON_AC = 0.0020, 0.14, 0.10
STEP_S = 900
HIST_PAD = pd.Timedelta(days=9)          # A9.8: price history before T0 for the 7-day controls (not logger data)


# ------------------------------------------------------------------ loading

def _level(x):
    if isinstance(x, dict):
        return C.fnum(x.get("level"))
    return C.fnum(x)


def load(folder):
    """-> (DataFrame indexed by snapshot ts, strikes dict {ts: {bucket: [(ibit_strike_or_btc, net, is_ibit_units)]}},
    inventory dict)."""
    stats = {}
    recs, ibit_strikes = [], {}
    files = C.list_files(folder, r"\d{4}-\d{2}\.jsonl(\.gz)?")
    for path, _m in files:
        for obj in C.iter_jsonl(path, stats):
            ts = C.parse_ts(obj.get("ts"))
            if ts is pd.NaT:
                stats["bad_ts"] = stats.get("bad_ts", 0) + 1
                continue
            rec = {"ts": ts, "v": int(C.fnum(obj.get("v"), 1))}
            for cur in ("BTC", "ETH"):
                src = f"deribit_{cur}"
                d = obj.get(src)
                if not isinstance(d, dict) or "error" in d or not np.isfinite(C.fnum(d.get("spot"))):
                    rec[f"{src}.err"] = 1
                    continue
                rec[f"{src}.spot"] = C.fnum(d.get("spot"))
                for b in BUCKETS:
                    lv = d.get(b)
                    if not isinstance(lv, dict):
                        continue
                    rec[f"{src}.{b}.net"] = C.fnum(lv.get("net_gex_usd_per_1pct"))
                    for typ in TYPES:
                        rec[f"{src}.{b}.{typ}"] = _level(lv.get(typ))
                raw = d.get("raw")
                if isinstance(raw, dict) and isinstance(raw.get("all"), dict):
                    rec[f"{src}.all.gamma_call"] = C.fnum(raw["all"].get("gamma_call"))
                    rec[f"{src}.all.gamma_put"] = C.fnum(raw["all"].get("gamma_put"))
            ib = obj.get("ibit")
            if isinstance(ib, dict) and "error" not in ib and np.isfinite(C.fnum(ib.get("ibit_price"))):
                rec["ibit.price"] = C.fnum(ib.get("ibit_price"))
                rec["ibit.ratio"] = C.fnum(ib.get("btc_per_ibit_ratio"))
                if "fresh" in ib:
                    rec["ibit.fresh_logged"] = 1.0 if ib.get("fresh") else 0.0
                raw = ib.get("raw") if isinstance(ib.get("raw"), dict) else {}
                per = {}
                for b in BUCKETS:
                    lv = ib.get(b)
                    if not isinstance(lv, dict):
                        continue
                    rec[f"ibit.{b}.net"] = C.fnum(lv.get("net_gex_usd_per_1pct"))
                    rec[f"ibit.{b}.call_wall_logged"] = C.fnum(lv.get("call_wall_btc"))
                    rec[f"ibit.{b}.put_wall_logged"] = C.fnum(lv.get("put_wall_btc"))
                    rb = raw.get(b)
                    if isinstance(rb, dict) and isinstance(rb.get("strikes"), list):    # v2: IBIT dollars
                        per[b] = [(C.fnum(x[0]), C.fnum(x[1]) - C.fnum(x[2]), True) for x in rb["strikes"]
                                  if isinstance(x, list) and len(x) >= 3]
                    elif isinstance(lv.get("strikes_top20"), list):                     # v1: BTC via logged ratio
                        per[b] = [(C.fnum(x[0]), C.fnum(x[1]), False) for x in lv["strikes_top20"]
                                  if isinstance(x, list) and len(x) >= 2]
                ibit_strikes[ts] = per
            else:
                rec["ibit.err"] = 1
            recs.append(rec)
    inv = {"files": len(files), "bad_lines": stats.get("bad_lines", 0), "file_errors": stats.get("file_errors", 0),
           "bytes": C.folder_bytes(folder) if os.path.isdir(folder) else 0}
    if not recs:
        return pd.DataFrame(), {}, {**inv, "n": 0}
    df = pd.DataFrame(recs).drop_duplicates("ts", keep="last").sort_values("ts").set_index("ts")
    inv.update(C.coverage(df.index, f"{STEP_S}s"))
    inv["v1"] = int((df["v"] == 1).sum())
    inv["v2"] = int((df["v"] >= 2).sum())
    for src in SRC_COIN:
        col = f"{src}.err"
        inv[f"{src}_ok"] = round(1 - (df[col].fillna(0).mean() if col in df else 0.0), 3)
    return df, ibit_strikes, inv


def add_ibit_levels(df, ibit_strikes):
    """Re-convert IBIT strikes to BTC with the reference ratio (median of the last <= 20 fresh ratios)."""
    if "ibit.price" not in df or "deribit_BTC.spot" not in df:
        return df
    price = df["ibit.price"].to_numpy(float)
    ratio = df["ibit.ratio"].to_numpy(float)
    spot = df["deribit_BTC.spot"].to_numpy(float)
    ts = df.index
    logged = df["ibit.fresh_logged"].to_numpy(float) if "ibit.fresh_logged" in df else np.full(len(df), np.nan)
    fresh = np.zeros(len(df), bool)
    for i in range(1, len(df)):
        if np.isfinite(logged[i]):
            fresh[i] = logged[i] > 0
            continue
        recent = (ts[i] - ts[i - 1]) <= C.MAX_AGE
        fresh[i] = bool(recent and np.isfinite(price[i]) and np.isfinite(price[i - 1])
                        and abs(price[i] - price[i - 1]) > 1e-9 and C.us_market_open_delayed(ts[i]))
    ref = np.full(len(df), np.nan)
    hist = []
    for i in range(len(df)):
        if fresh[i] and np.isfinite(ratio[i]):
            hist = (hist + [ratio[i]])[-20:]
        if hist:
            ref[i] = float(np.median(hist))
    df = df.copy()
    df["ibit.fresh"] = fresh
    df["ibit.ref"] = ref
    cw = {b: np.full(len(df), np.nan) for b in BUCKETS}
    pw = {b: np.full(len(df), np.nan) for b in BUCKETS}
    for i, t in enumerate(ts):
        per = ibit_strikes.get(t)
        if not per or not np.isfinite(ref[i]) or not np.isfinite(spot[i]):
            continue
        for b, strikes in per.items():
            lv = []
            for k, net, ibit_units in strikes:
                if not np.isfinite(k) or not np.isfinite(net):
                    continue
                if not ibit_units:
                    if not np.isfinite(ratio[i]) or ratio[i] <= 0:
                        continue
                    k = round(k / ratio[i] * 2) / 2       # v1 logged round(strike * ratio, -2)
                lv.append((k * ref[i], net))
            above = [x for x in lv if x[0] > spot[i]]
            below = [x for x in lv if x[0] < spot[i]]
            if above:
                cw[b][i] = max(above, key=lambda x: x[1])[0]
            if below:
                pw[b][i] = min(below, key=lambda x: x[1])[0]
    for b in BUCKETS:
        df[f"ibit.{b}.call_wall"] = cw[b]
        df[f"ibit.{b}.put_wall"] = pw[b]
    return df


# ------------------------------------------------------------------ touches

def find_touches(c, h, lo, level):
    """Indices of touch bars and approach directions for a per-bar level series (NaN = no level)."""
    n = len(c)
    if n < LOOK + 2:
        return np.array([], int), np.array([], int)
    prev = np.concatenate([[np.nan], c[:-1]])
    with np.errstate(invalid="ignore", divide="ignore"):
        d = np.where(prev < level, 1, np.where(prev > level, -1, 0))
        within = np.abs(level / prev - 1) <= MAX_DIST
        touch = ((d == 1) & (h >= level * (1 - TOL))) | ((d == -1) & (lo <= level * (1 + TOL)))
        s = pd.Series(c).shift(1)
        cmin = s.rolling(LOOK, min_periods=1).min().to_numpy()
        cmax = s.rolling(LOOK, min_periods=1).max().to_numpy()
        appr = ((d == 1) & (cmin <= level * (1 - APPROACH))) | ((d == -1) & (cmax >= level * (1 + APPROACH)))
    cand = np.flatnonzero(touch & appr & within & np.isfinite(level))
    keep, last = [], -10 ** 9
    for k in cand:
        if k - last >= COOLDOWN:
            keep.append(k)
            last = k
    keep = np.array(keep, int)
    return keep, d[keep] if len(keep) else np.array([], int)


def outcomes(c, h, lo, sig1h, k, d):
    """Signed forward returns (y > 0 = bounce off the level) and the reversal-first flag."""
    n = len(c)
    out = {}
    for name, hz in HORIZONS.items():
        out[name] = -d * math.log(c[k + hz] / c[k]) if k + hz < n and np.isfinite(c[k + hz]) and np.isfinite(c[k]) \
            else np.nan
    rev = np.nan
    s = sig1h[k]
    if np.isfinite(s) and s > 0 and np.isfinite(c[k]):
        up, dn = c[k] * math.exp(s), c[k] * math.exp(-s)
        for j in range(k + 1, min(k + 1 + COOLDOWN, n)):
            hit_up, hit_dn = h[j] >= up, lo[j] <= dn
            if hit_up or hit_dn:
                brk = hit_up if d == 1 else hit_dn          # continuation through the level
                rv = hit_dn if d == 1 else hit_up
                rev = 0.0 if brk else (1.0 if rv else np.nan)
                break
    out["rev"] = rev
    return out


def placebo_levels(level, sref, step, is_zero_gamma):
    """dict name -> per-bar placebo level series."""
    out = {"P1": sref * sref / level}
    if is_zero_gamma:
        for i, f in enumerate((0.005, -0.005)):
            out[f"P2{i}"] = level * (1 + f)
        for i, f in enumerate((0.015, -0.015)):
            out[f"P3{i}"] = level * (1 + f)
    else:
        for i, f in enumerate((0.25, -0.25, 0.75, -0.75)):
            out[f"P2{i}"] = level + f * step
        for i, f in enumerate((1.0, -1.0, 2.0, -2.0)):
            out[f"P3{i}"] = level + f * step
    return out


def _dedup(ev):
    """One event per price level per 4h window across buckets (levels within 0.1% of each other)."""
    if len(ev) < 2:
        return ev
    ev = ev.sort_values("k", kind="mergesort").reset_index(drop=True)      # stable: ties keep construction order
    keep, kept = [], []
    for i, (k, lv) in enumerate(zip(ev["k"].to_numpy(), ev["level"].to_numpy())):
        dup = any(k - k0 < COOLDOWN and abs(lv / l0 - 1) <= MERGE_TOL for k0, l0 in kept[-30:])
        if not dup:
            keep.append(i)
            kept.append((k, lv))
    return ev.iloc[keep].reset_index(drop=True)


def touch_events(df, px, src, types, buckets=BUCKETS):
    """Real and placebo touch events for one source. px: 5m candles of the matching coin."""
    idx, _o, h, lo, c = C.price_arrays(px)
    if len(idx) < 400 or f"{src}.spot" not in df and src != "ibit":
        return pd.DataFrame()
    snap_i = C.asof_index(df.index, idx)
    ok = snap_i >= 0
    spot_col = "deribit_BTC.spot" if src == "ibit" else f"{src}.spot"
    if spot_col not in df:
        return pd.DataFrame()
    spot = df[spot_col].to_numpy(float)
    # perp / index basis: median over the last 4 snapshots of (perp close at the snapshot / snapshot spot)
    bar_of_snap = np.searchsorted(C.ns(idx), C.ns(df.index), side="right") - 1
    px_at = np.where((bar_of_snap >= 1) & (bar_of_snap <= len(c)), c[np.clip(bar_of_snap - 1, 0, len(c) - 1)], np.nan)
    basis = pd.Series(px_at / spot).rolling(4, min_periods=1).median().to_numpy()
    basis = np.where(np.isfinite(basis), basis, 1.0)

    def per_bar(vals):
        out = np.full(len(idx), np.nan)
        out[ok] = vals[snap_i[ok]]
        return out
    sref = per_bar(spot * basis)
    r5 = np.diff(np.log(c), prepend=np.nan)
    sig1h = pd.Series(r5).rolling(288, min_periods=144).std().to_numpy() * math.sqrt(12)
    step = STEP.get(src)
    real_series = {}
    for b in buckets:
        for typ in TYPES:
            col = f"{src}.{b}.{typ}"
            if col in df:
                real_series[(b, typ)] = per_bar(df[col].to_numpy(float) * basis)
    if src == "ibit":
        step_series = per_bar(df["ibit.ref"].to_numpy(float)) if "ibit.ref" in df else None
    rows = []
    all_real = [v for v in real_series.values()]
    for (b, typ), level in real_series.items():
        if typ not in types:
            continue
        zg = typ == "zero_gamma"
        st = step_series if src == "ibit" else step
        if st is None and not zg:
            continue
        cands = {"real": level}
        cands.update(placebo_levels(level, sref, st, zg))
        for name, lv in cands.items():
            lv = np.array(lv, float)
            if name != "real":
                with np.errstate(invalid="ignore", divide="ignore"):
                    for other in all_real:
                        lv[np.abs(lv / other - 1) <= PLACEBO_EXCL] = np.nan
            ks, ds = find_touches(c, h, lo, lv)
            for k, d in zip(ks, ds):
                o = outcomes(c, h, lo, sig1h, k, int(d))
                rows.append({"k": int(k), "t": idx[k] + C.BAR, "src": src, "bucket": b, "typ": typ,
                             "kind": "real" if name == "real" else name[:2], "d": int(d), "level": float(lv[k]), **o})
    if not rows:
        return pd.DataFrame()
    ev = pd.DataFrame(rows)
    real = _dedup(ev[ev["kind"] == "real"])
    plac = _dedup(ev[ev["kind"] != "real"])
    return pd.concat([real, plac], ignore_index=True)


def _perm_p_within_day(y, real, day, obs, seed=C.SEED, n=C.N_PLACEBO):
    rng = np.random.default_rng(seed)
    order = np.argsort(day, kind="stable")
    y, real, day = y[order], real[order].copy(), day[order]
    bounds = np.flatnonzero(np.diff(day)) + 1
    groups = np.split(np.arange(len(y)), bounds)
    groups = [g for g in groups if 0 < real[g].sum() < len(g)]
    if not groups or real.sum() < 5:
        return float("nan"), float("nan")
    draws = np.empty(n)
    for i in range(n):
        r = real.copy()
        for g in groups:
            r[g] = rng.permutation(r[g])
        draws[i] = y[r == 1].mean() - y[r == 0].mean()
    return C.placebo_p(obs, draws), C.p_floor(draws)


def _touch_stats(ev, col, kinds=None):
    ev = ev[np.isfinite(ev[col])]
    if kinds is not None:
        ev = ev[(ev["kind"] == "real") | ev["kind"].isin(kinds)]
    real = (ev["kind"] == "real").to_numpy(float)
    st = C.ols_cluster(real, ev[col].to_numpy(float), ev["t"])
    st["n_real"], st["n_plac"] = int(real.sum()), int(len(real) - real.sum())
    st["p"], st["p_floor"] = float("nan"), float("nan")
    if st["n_real"] >= 5 and st["n_plac"] >= 5 and np.isfinite(st["est"]):
        day = C.ns(pd.DatetimeIndex(ev["t"]).floor("1D"))
        st["p"], st["p_floor"] = _perm_p_within_day(ev[col].to_numpy(float), real, day, st["est"])
    return st


def touch_test(tid, label, ev, t0, t1, col="y1h", kinds=None, primary=True):
    """Regression y = a + b * real over real + placebo touches; EXP/CONF split with a 4h embargo."""
    res = {"id": tid, "label": label, "primary": primary, "unit": "ret", "family": "gex"}
    if ev is None or len(ev) == 0:
        res.update(verdict="INSUFFICIENT", why="insufficient data: no level touches found", n=0,
                   full={}, exp={}, conf={})
        return res
    n_touch_all = int((ev["kind"] == "real").sum())
    ev = ev[np.isfinite(ev[col])]                 # touches whose forward window is not complete yet are not usable
    part = C.part_of(ev["t"], t0, t1, pd.Timedelta(hours=4))
    full, exp, conf = (_touch_stats(e, col, kinds) for e in (ev, ev[part == "EXP"], ev[part == "CONF"]))
    realm = ev["kind"] == "real"
    conf_days = pd.DatetimeIndex(ev.loc[realm & (part == "CONF"), "t"]).floor("1D").nunique()
    days = max((t1 - t0) / pd.Timedelta(days=1), 1e-9)
    rate = full["n_real"] / days
    lack = max(MIN_TOUCH["total"] - full["n_real"], (MIN_TOUCH["exp"] - exp["n_real"]) / 0.6,
               (MIN_TOUCH["conf"] - conf["n_real"]) / 0.4, 0)
    min_ok = lack <= 0 and conf_days >= MIN_TOUCH["conf_days"]
    need = None
    if not min_ok:
        nd = lack / rate if rate > 0 else 90
        if lack <= 0:
            nd = (MIN_TOUCH["conf_days"] - conf_days) / 0.4
        need = C.need_days_msg(nd, f"real touches {full['n_real']} (EXP {exp['n_real']}, CONF {conf['n_real']}), "
                               f"need {MIN_TOUCH['total']} / {MIN_TOUCH['exp']} / {MIN_TOUCH['conf']}; "
                               f"CONF days with touches {conf_days}, need {MIN_TOUCH['conf_days']}")
    econ = np.isfinite(conf.get("est", np.nan)) and abs(conf["est"]) >= ECON_TOUCH
    res["verdict"], res["why"] = C.verdict(full, exp, conf, min_ok, econ, need)
    real_ev = ev[realm]
    sd = float(np.nanstd(ev[col])) if len(ev) > 2 else float("nan")
    n_r, n_p = conf["n_real"], conf["n_plac"]
    res.update(full=full, exp=exp, conf=conf, n=full["n_real"], n_touch_all=n_touch_all,
               mde=(C.T_STAR + C.POWER_Z) * sd * math.sqrt(1 / n_r + 1 / n_p) if n_r > 1 and n_p > 1 else float("nan"),
               rev_real=float(np.nanmean(real_ev["rev"])) if real_ev["rev"].notna().any() else float("nan"),
               rev_plac=float(np.nanmean(ev.loc[~realm, "rev"])) if ev.loc[~realm, "rev"].notna().any() else float("nan"),
               real_vs0=C.mean_stats(real_ev[col], real_ev["t"]))
    return res


# ------------------------------------------------------------------ gamma regime

def regime_frame(df, px, col, hz, hist=None):
    """Grid every hz bars (aligned to UTC midnight): neg flag at the grid bar, forward/backward realized variance.
    hist: longer price history (from T0 - 9 days) for the 7-day price controls of A9.8 (rv_b7d, below7); default px."""
    idx, o, _h, _l, c = C.price_arrays(px)
    if len(idx) < 300 or col not in df:
        return pd.DataFrame()
    r5 = np.diff(np.log(c), prepend=np.nan)
    sq = pd.Series(r5 ** 2)
    rv_f = sq.rolling(hz, min_periods=hz).sum().shift(-(hz - 1)).to_numpy()      # bars i .. i+hz-1
    rv_b = sq.rolling(hz, min_periods=hz).sum().shift(1).to_numpy()              # bars i-hz .. i-1
    rv_b24 = sq.rolling(288, min_periods=288).sum().shift(1).to_numpy()
    snap_i = C.asof_index(df.index, idx)
    net = np.full(len(idx), np.nan)
    ok = snap_i >= 0
    net[ok] = df[col].to_numpy(float)[snap_i[ok]]
    sec = (C.ns(idx) // 10 ** 9) % 86400
    on_grid = (sec % (hz * C.BAR_S)) == 0
    g = np.flatnonzero(on_grid)
    # A9.7 / A9.8 (F8): price-only weekly regime, past bars only: mean close and mean squared 5m log return over the
    # 2016 bars (7 days) BEFORE the bar (>= 1000 bars), from the longer history when given
    rv7, ma7 = _week_controls(hist if hist is not None and len(hist) else px, idx)
    with np.errstate(invalid="ignore"):
        below = np.where(np.isfinite(ma7) & np.isfinite(o), (o < ma7).astype(float), np.nan)
    # A9.16 (F14): UTC day of week of the grid bar, Monday = 0 (1970-01-01 was a Thursday)
    dow = ((C.ns(idx[g]) // 10 ** 9 // 86400 + 3) % 7).astype(int)
    out = pd.DataFrame({"t": idx[g], "net": net[g], "rv_f": rv_f[g], "rv_b": rv_b[g], "rv_b24": rv_b24[g],
                        "slot": (sec[g] // (hz * C.BAR_S)).astype(int), "open": o[g], "below7": below[g],
                        "rv_b7d": rv7[g], "dow": dow})
    out["neg"] = np.where(np.isfinite(out["net"]), (out["net"] < 0).astype(float), np.nan)
    win = max(int(14 * 288 / hz), 10)
    prev = out["net"].shift(1)
    sd = prev.rolling(win, min_periods=max(win // 3, 5)).std()
    out["zneg"] = -(out["net"] - prev.rolling(win, min_periods=max(win // 3, 5)).mean()) / sd.where(sd > 0)
    return out


WEEK_BARS, WEEK_MIN_BARS = 2016, 1000


def _week_controls(src, idx):
    """(rv7, ma7) at the bars `idx`: mean squared 5m log return and mean close over the 2016 bars before each bar
    (bar itself excluded; >= 1000 bars), computed on `src` put on a complete 5m grid. Past-only by construction."""
    if src is None or len(src) == 0:
        return np.full(len(idx), np.nan), np.full(len(idx), np.nan)
    s = src[~src.index.duplicated(keep="last")].sort_index()
    grid = pd.date_range(s.index[0], s.index[-1], freq="5min")
    cs = s["close"].astype(float).reindex(grid)
    r = np.log(cs).diff()
    rv7 = (r ** 2).rolling(WEEK_BARS, min_periods=WEEK_MIN_BARS).mean().shift(1)
    ma7 = cs.rolling(WEEK_BARS, min_periods=WEEK_MIN_BARS).mean().shift(1)
    return rv7.reindex(idx).to_numpy(float), ma7.reindex(idx).to_numpy(float)


def _block4(fr):
    """4-hour block of the UTC day (0..5) of each grid node."""
    return (pd.DatetimeIndex(fr["t"]).hour.to_numpy() // 4).astype(int)


def calendar_cell(fr):
    """A9.21 (F18): weekly calendar cell of each grid node = UTC day of week (Monday = 0) x 4-hour block of the day,
    coded dow * 10 + block (0..65); None for a frame without the 'dow' column."""
    if fr is None or "dow" not in fr or len(fr) == 0:
        return None
    return fr["dow"].to_numpy().astype(int) * 10 + _block4(fr)


def calendar_link(fr, col="neg"):
    """A9.21: descriptive link of the gamma sign with the weekly calendar on a regime frame: (R^2 of the 0/1 sign on the
    cell indicators = share of its variance between cells, max |phi| of the sign with one cell). NaN when undefined."""
    cell = calendar_cell(fr)
    if cell is None or col not in fr:
        return float("nan"), float("nan")
    x = fr[col].to_numpy(float)
    ok = np.isfinite(x)
    if ok.sum() < 20 or np.ptp(x[ok]) == 0:
        return float("nan"), float("nan")
    x, cl = x[ok], cell[ok]
    m = pd.Series(x).groupby(cl).transform("mean").to_numpy()
    r2 = float(((m - x.mean()) ** 2).sum() / ((x - x.mean()) ** 2).sum())
    phis = [abs(_phi(x, (cl == c).astype(float))) for c in np.unique(cl)]
    phis = [p for p in phis if np.isfinite(p)]
    return r2, (float(max(phis)) if phis else float("nan"))


def _rv_prep(fr, col="neg"):
    with np.errstate(divide="ignore", invalid="ignore"):
        y = np.log(fr["rv_f"].to_numpy(float))
        rest = [np.log(fr["rv_b"].to_numpy(float)), np.log(fr["rv_b24"].to_numpy(float))]
        if "rv_b7d" in fr:                     # A9.8 (F8): weekly volatility regime and weekly price trend
            rest += [np.log(fr["rv_b7d"].to_numpy(float)), fr["below7"].to_numpy(float)]
    slot = fr["slot"].to_numpy()
    cell = calendar_cell(fr)
    if cell is None:                           # frame without 'dow' (old layout): time-of-day slots only (A9r2)
        rest += [(slot == s).astype(float) for s in sorted(np.unique(slot))[1:]]
    else:
        # A9.21 (F18): weekly calendar at 4h resolution - one indicator per (UTC day of week x 4-hour block) cell (replaces
        # the separate slot and day-of-week dummies of A9.16, which are nested in the cells); on a grid finer than 4 h (the
        # 1h variant) the hour-of-day slots are added as before (collinear combinations: pinv in ols_cluster)
        rest += [(cell == c).astype(float) for c in sorted(np.unique(cell))[1:]]
        if not np.array_equal(slot, _block4(fr)):
            rest += [(slot == s).astype(float) for s in sorted(np.unique(slot))[1:]]
    rest = np.column_stack(rest)
    rest[~np.isfinite(rest)] = np.nan
    y[~np.isfinite(y)] = np.nan
    neg, t = fr[col].to_numpy(float), pd.DatetimeIndex(fr["t"])

    def fit(shift=0, est_only=False):
        x = np.roll(neg, shift) if shift else neg
        return C.ols_cluster(np.column_stack([x, rest]), y, t, est_only=est_only)
    return fit


def _ac_prep(fr, col="neg"):
    neg, t = fr[col].to_numpy(float), pd.DatetimeIndex(fr["t"])
    r = np.diff(np.log(fr["open"].to_numpy(float)), append=np.nan)        # return of the period starting at t
    prev = np.concatenate([[np.nan], r[:-1]])

    def fit(shift=0, est_only=False):
        x = np.roll(neg, shift) if shift else neg
        return C.ols_cluster(np.column_stack([prev * x, prev, x]), r, t, est_only=est_only)
    return fit


def regime_test(tid, label, fr, t0, t1, fit, econ_thr, hz, primary=True, col="neg"):
    res = {"id": tid, "label": label, "primary": primary, "unit": "coef", "family": "gex"}
    if fr is None or len(fr) == 0 or fr["neg"].notna().sum() < 20:
        res.update(verdict="INSUFFICIENT", why="insufficient data: no usable snapshots on the price grid",
                   n=0, full={}, exp={}, conf={})
        return res
    emb = pd.Timedelta(seconds=hz * C.BAR_S)
    part = C.part_of(fr["t"], t0, t1, emb)
    per_day = 86400 / (hz * C.BAR_S)
    min_shift = int(3 * per_day)
    stats = {}
    for name, sub in (("full", fr), ("exp", fr[part == "EXP"]), ("conf", fr[part == "CONF"])):
        sub = sub.reset_index(drop=True)
        f = fit(sub, col)
        st = f()
        offs = C.shift_offsets(len(sub), min_shift)          # A9 (F2): every distinct shift when <= 1000 of them
        draws = [f(int(s), True)["est"] for s in offs] if len(offs) and np.isfinite(st["est"]) else []
        st["p"], st["p_floor"] = C.placebo_p(st["est"], draws), C.p_floor(draws)
        v = sub["neg"].dropna()
        st["share_neg"] = float(v.mean()) if len(v) else float("nan")
        stats[name] = st
    good_days = int((fr.dropna(subset=["neg"]).groupby(fr["t"].dt.floor("1D"))["neg"].count() >= 0.8 * per_day).sum())
    shares_ok = col != "neg" or all(
        np.isfinite(stats[p]["share_neg"]) and MIN_REGIME_SHARE <= stats[p]["share_neg"] <= 1 - MIN_REGIME_SHARE
        for p in ("exp", "conf"))
    min_ok = good_days >= MIN_REGIME_DAYS and shares_ok
    need = None
    if not min_ok:
        if good_days < MIN_REGIME_DAYS:
            need = C.need_days_msg(MIN_REGIME_DAYS - good_days, f"{good_days} days with >= 80% snapshot coverage, "
                                   f"need {MIN_REGIME_DAYS}")
        else:
            need = ("insufficient data: one gamma regime is too rare (share of negative gamma EXP "
                    f"{C.fmt(stats['exp']['share_neg'])}, CONF {C.fmt(stats['conf']['share_neg'])}; need 0.15..0.85) "
                    "- keep collecting until the regime changes")
    econ = np.isfinite(stats["conf"].get("est", np.nan)) and abs(stats["conf"]["est"]) >= econ_thr
    res["verdict"], res["why"] = C.verdict(stats["full"], stats["exp"], stats["conf"], min_ok, econ, need)
    if fit is _rv_prep and res["verdict"] in ("CONFIRMED_STAT", "CANDIDATE"):
        # amendments A9.7 / A9.8 / A9.21: the RV regression controls past RV over 4 h, 24 h and 7 days, the weekly price
        # trend (below7) and the weekly calendar at 4h resolution; other features of the price path are not controlled
        res["why"] += ("; A9.8/A9.21: beyond past RV 4h/24h/7d, the weekly price trend (below7) and the weekly calendar "
                       "(day of week x 4-hour block); other price-path features and the calendar within a 4-hour block "
                       "not controlled")
        res["attribution"] = ("gamma sign beyond past RV (4h, 24h, 7d), the weekly trend and the weekly calendar (day of "
                              "week x 4-hour block), or other price-path features")
    res["trend_phi"] = _phi(fr["neg"], fr.get("below7"))
    if "dow" in fr:                            # A9.16: descriptive link of the gamma sign with the weekend (Sat/Sun UTC)
        res["wkend_phi"] = _phi(fr["neg"], (fr["dow"].to_numpy() >= 5).astype(float))
        res["cal_r2"], res["cal_phi_max"] = calendar_link(fr)    # A9.21: link with the day x 4h-block calendar
    res.update(full=stats["full"], exp=stats["exp"], conf=stats["conf"], n=stats["full"]["n"],
               mde=C.mde(stats["conf"]["n"], stats["conf"].get("sd", float("nan"))), good_days=good_days)
    return res


def _phi(a, b):
    """Correlation of two 0/1 series (NaN-safe); NaN when either is constant or missing."""
    if b is None:
        return float("nan")
    a, b = np.asarray(a, float), np.asarray(b, float)
    ok = np.isfinite(a) & np.isfinite(b)
    if ok.sum() < 20 or np.ptp(a[ok]) == 0 or np.ptp(b[ok]) == 0:
        return float("nan")
    return float(np.corrcoef(a[ok], b[ok])[0, 1])


# ------------------------------------------------------------------ IBIT vs Deribit (descriptive)

def ibit_agreement(df):
    out = {}
    if "ibit.all.net" not in df or "deribit_BTC.all.net" not in df:
        return out
    ok = df["ibit.price"].notna()
    out["ibit_ok_share"] = float(ok.mean())
    fresh = df["ibit.fresh"].fillna(False).astype(bool) if "ibit.fresh" in df else pd.Series(False, index=df.index)
    out["fresh_share"] = float(fresh.mean())
    sub = df[fresh]
    out["n_fresh"] = int(len(sub))
    if len(sub) < 20:
        return out
    a, b = sub["deribit_BTC.all.net"], sub["ibit.all.net"]
    both = a.notna() & b.notna()
    out["sign_agree"] = float((np.sign(a[both]) == np.sign(b[both])).mean()) if both.sum() else float("nan")
    out["spearman_level"] = float(a[both].rank().corr(b[both].rank())) if both.sum() > 5 else float("nan")
    da, db = a.diff(4), b.diff(4)
    both = da.notna() & db.notna()
    out["spearman_chg_1h"] = float(da[both].rank().corr(db[both].rank())) if both.sum() > 5 else float("nan")
    for typ in ("call_wall", "put_wall"):
        x, y = sub.get(f"ibit.all.{typ}"), sub.get(f"deribit_BTC.all.{typ}")
        if x is not None and y is not None:
            d = (x - y).abs() / sub["deribit_BTC.spot"]
            out[f"{typ}_gap_med"] = float(d.median()) if d.notna().any() else float("nan")
    r = sub["ibit.ratio"].dropna()
    if len(r) > 5:
        out["ratio_first"], out["ratio_last"] = float(r.iloc[:20].median()), float(r.iloc[-20:].median())
    # how wrong the v1 conversion is when the US market is closed: logged wall vs re-converted wall
    stale = df[~fresh & ok]
    if len(stale) > 5 and "ibit.all.call_wall" in df:
        e = (stale["ibit.all.call_wall_logged"] - stale["ibit.all.call_wall"]).abs() / stale["deribit_BTC.spot"]
        out["stale_wall_err_med"] = float(e.median()) if e.notna().any() else float("nan")
        out["stale_wall_err_p90"] = float(e.quantile(0.9)) if e.notna().any() else float("nan")
    return out


# ------------------------------------------------------------------ entry point

def evaluate(folder, prices, secondary=True, cutoff=None, start=None):
    """-> dict(inventory, tests[list], secondary[list], desc[dict], warnings[list], tables[dict]).
    cutoff: only snapshots (and events) before it - the confirmatory look of amendment A7; start: split and events from
    this time on (replication window), earlier snapshots still feed the trailing windows."""
    df, ibit_strikes, inv = load(folder)
    out = {"inventory": inv, "tests": [], "secondary": [], "desc": {}, "warnings": [], "tables": {}}
    if len(df) and cutoff is not None:
        df = df[df.index < pd.Timestamp(cutoff)]
        inv.update({**(C.coverage(df.index, f"{STEP_S}s") if len(df) else {"days": 0.0, "coverage": 0.0}),
                    "n": int(len(df))})
    prim = [("G1", "GEX walls (Deribit BTC, all+0dte+1dte) as S/R: 1h bounce vs placebo levels"),
            ("G4", "Zero gamma (Deribit BTC) as S/R: 1h bounce vs placebo levels"),
            ("G2", "Negative gamma -> log RV next 4h (controls: past RV 4h/24h/7d, weekly trend, day of week x 4h block)"),
            ("G3", "Negative gamma -> 1h return autocorrelation (interaction)")]
    if len(df) == 0:
        msg = "insufficient data: folder state/gex is missing or empty"
        out["tests"] = [{"id": i, "label": lb, "primary": True, "family": "gex", "verdict": "INSUFFICIENT", "why": msg,
                         "n": 0, "full": {}, "exp": {}, "conf": {}} for i, lb in prim]
        return out
    if inv.get("bad_lines"):
        out["warnings"].append(f"gex: {inv['bad_lines']} unreadable lines skipped")
    df = add_ibit_levels(df, ibit_strikes)
    t0_all, t1 = df.index[0], df.index[-1]
    t0 = max(t0_all, pd.Timestamp(start)) if start is not None else t0_all
    inv["t0"] = t0_all
    if start is not None:
        inv["good_days"] = C.coverage(df.index[df.index >= t0], f"{STEP_S}s").get("good_days", 0)
    pad = pd.Timedelta(days=2)
    px, hist = {}, {}
    for coin in ("BTC", "ETH"):
        # A9.8: price history from T0 - 9 days for the 7-day controls (asked first, so the second call is a cache hit)
        hist[coin] = prices.get(coin, t0_all - HIST_PAD, t1 + pd.Timedelta(hours=5))
        px[coin] = prices.get(coin, t0_all - pad, t1 + pd.Timedelta(hours=5))
    if len(px["BTC"]) < 300:
        msg = "insufficient data: no BTC prices for the logger period"
        out["tests"] = [{"id": i, "label": lb, "primary": True, "family": "gex", "verdict": "INSUFFICIENT", "why": msg,
                         "n": 0, "full": {}, "exp": {}, "conf": {}} for i, lb in prim]
        out["warnings"].append("gex: prices unavailable - tests skipped")
        out["technical_fail"] = "no prices"
        return out

    def window(x, bar_open):
        """Events / grid rows inside [start, cutoff): a look must not use a touch on a bar opening after its cutoff."""
        if x is None or len(x) == 0 or (start is None and cutoff is None):
            return x
        t = pd.DatetimeIndex(x["t"]) - (C.BAR if bar_open else pd.Timedelta(0))
        keep = np.ones(len(x), bool)
        if start is not None:
            keep &= np.asarray(t >= t0)
        if cutoff is not None:
            keep &= np.asarray(t < pd.Timestamp(cutoff))
        return x[keep].reset_index(drop=True)
    ev = {src: window(touch_events(df, px[SRC_COIN[src]], src, TYPES), True) if len(px[SRC_COIN[src]]) >= 300
          else pd.DataFrame() for src in SRC_COIN}
    eb = ev["deribit_BTC"]
    out["tables"]["touches"] = eb

    def sel(e, types):
        return e[e["typ"].isin(types)] if len(e) else e
    walls = ("call_wall", "put_wall")
    out["tests"].append(touch_test("G1", prim[0][1], sel(eb, walls), t0, t1))
    out["tests"].append(touch_test("G4", prim[1][1], sel(eb, ("zero_gamma",)), t0, t1))
    fr4 = window(regime_frame(df, px["BTC"], "deribit_BTC.all.net", 48, hist=hist["BTC"]), False)
    fr1 = window(regime_frame(df, px["BTC"], "deribit_BTC.all.net", 12, hist=hist["BTC"]), False)
    out["tables"].update(fr4=fr4, fr1=fr1)
    out["tests"].append(regime_test("G2", prim[2][1], fr4, t0, t1, _rv_prep, ECON_RV, 48))
    out["tests"].append(regime_test("G3", prim[3][1], fr1, t0, t1, _ac_prep, ECON_AC, 12))

    d = out["desc"]
    d["g2_trend_phi"] = out["tests"][2].get("trend_phi", float("nan"))
    d["g2_weekend_phi"] = out["tests"][2].get("wkend_phi", float("nan"))
    d["g2_calendar_r2"] = out["tests"][2].get("cal_r2", float("nan"))           # A9.21 (F18)
    d["g2_calendar_phi_max"] = out["tests"][2].get("cal_phi_max", float("nan"))
    if len(eb):
        real = eb[eb["kind"] == "real"]
        d["touches_by_level"] = {f"{b}/{t}": int(n) for (b, t), n in real.groupby(["bucket", "typ"]).size().items()}
        d["touches_placebo"] = int((eb["kind"] != "real").sum())
    for b in BUCKETS:
        col = f"deribit_BTC.{b}.net"
        if col in df:
            d[f"share_neg_{b}"] = float((df[col].dropna() < 0).mean()) if df[col].notna().any() else float("nan")
    for typ in TYPES:
        col = f"deribit_BTC.all.{typ}"
        if col in df:
            dist = (df[col] / df["deribit_BTC.spot"] - 1).abs()
            d[f"dist_med_all_{typ}"] = float(dist.median()) if dist.notna().any() else float("nan")
    d["ibit"] = ibit_agreement(df)
    if d["ibit"].get("sign_agree") is not None and np.isfinite(d["ibit"].get("sign_agree", np.nan)) \
            and d["ibit"]["sign_agree"] < 0.6:
        out["warnings"].append("gex: IBIT and Deribit net gamma signs agree in < 60% of fresh snapshots - "
                               "combined GEX is ambiguous")
    if inv.get("ibit_ok", 1) < 0.5:
        out["warnings"].append(f"gex: IBIT data present in only {100 * inv.get('ibit_ok', 0):.0f}% of snapshots "
                               "(CBOE endpoint errors) - IBIT tests are weak or impossible")
    if "deribit_BTC.all.gamma_call" in df and df["deribit_BTC.all.gamma_call"].notna().sum() > 20:
        gc, gp = df["deribit_BTC.all.gamma_call"], df["deribit_BTC.all.gamma_put"]
        d["v2_alt_sign"] = {"naive_neg_share": float(((gc - gp).dropna() < 0).mean()),
                            "call_put_gamma_ratio_med": float((gc / gp).median())}

    if secondary:
        sec = []
        for src in SRC_COIN:
            e = ev[src]
            for grp, types in (("walls", walls), ("zero_gamma", ("zero_gamma",))):
                if src == "ibit" and grp == "zero_gamma":
                    continue
                for col in HORIZONS:
                    if src == "deribit_BTC" and col == "y1h":
                        continue
                    sec.append(touch_test(f"g.touch.{src}.{grp}.{col}", f"{src} {grp} {col} vs placebo",
                                          sel(e, types), t0, t1, col=col, primary=False))
        sec.append(touch_test("g.touch.deribit_BTC.walls.y1h.P3", "Deribit BTC walls vs neighbouring round strikes (P3)",
                              sel(eb, walls), t0, t1, kinds=["P3"], primary=False))
        for b in BUCKETS:
            sec.append(touch_test(f"g.touch.deribit_BTC.walls.{b}.y1h", f"Deribit BTC walls, bucket {b} only, 1h",
                                  eb[(eb["bucket"] == b) & eb["typ"].isin(walls)] if len(eb) else eb, t0, t1, primary=False))
        sec.append(regime_test("g.rv.deribit_BTC.all.4h.z", "z-score of negative gamma -> RV 4h", fr4, t0, t1,
                               _rv_prep, ECON_RV, 48, primary=False, col="zneg"))
        sec.append(regime_test("g.ac.deribit_BTC.all.1h.z", "z-score of negative gamma -> 1h autocorrelation", fr1, t0, t1,
                               _ac_prep, ECON_AC, 12, primary=False, col="zneg"))
        for b in ("0dte", "1dte"):
            sec.append(regime_test(f"g.rv.deribit_BTC.{b}.4h", f"neg gamma {b} -> RV 4h",
                                   window(regime_frame(df, px["BTC"], f"deribit_BTC.{b}.net", 48, hist=hist["BTC"]), False), t0, t1,
                                   _rv_prep, ECON_RV, 48,
                                   primary=False))
        sec.append(regime_test("g.rv.deribit_BTC.all.1h", "neg gamma all -> RV 1h", fr1, t0, t1, _rv_prep, ECON_RV, 12,
                               primary=False))
        sec.append(regime_test("g.rv.deribit_BTC.all.24h", "neg gamma all -> RV 24h",
                               window(regime_frame(df, px["BTC"], "deribit_BTC.all.net", 288, hist=hist["BTC"]), False), t0, t1,
                               _rv_prep, ECON_RV, 288,
                               primary=False))
        sec.append(regime_test("g.rv.ibit.all.4h", "neg gamma IBIT -> RV 4h",
                               window(regime_frame(df, px["BTC"], "ibit.all.net", 48, hist=hist["BTC"]), False), t0, t1, _rv_prep,
                               ECON_RV, 48,
                               primary=False))
        sec.append(regime_test("g.ac.deribit_BTC.all.4h", "neg gamma all -> 4h return autocorrelation", fr4, t0, t1,
                               _ac_prep, ECON_AC, 48, primary=False))
        if len(px["ETH"]) >= 300:
            sec.append(regime_test("g.rv.deribit_ETH.all.4h", "ETH neg gamma all -> RV 4h",
                                   window(regime_frame(df, px["ETH"], "deribit_ETH.all.net", 48, hist=hist["ETH"]), False), t0, t1,
                                   _rv_prep, ECON_RV, 48,
                                   primary=False))
            sec.append(regime_test("g.ac.deribit_ETH.all.1h", "ETH neg gamma all -> 1h return autocorrelation",
                                   window(regime_frame(df, px["ETH"], "deribit_ETH.all.net", 12, hist=hist["ETH"]), False), t0, t1,
                                   _ac_prep, ECON_AC, 12,
                                   primary=False))
        out["secondary"] = sec
    return out
