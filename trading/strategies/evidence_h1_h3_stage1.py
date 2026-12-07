"""Stage 1 (return space) of the evidence_h1_h3 study. Pre-registration: research/evidence_h1_h3_prereg.md.

    cd trading
    python3 -m strategies.evidence_h1_h3_stage1 --hyp H1 --period IS
    python3 -m strategies.evidence_h1_h3_stage1 --hyp H3 --period IS
    # descriptive read, once, only after the IS files exist:
    python3 -m strategies.evidence_h1_h3_stage1 --hyp H1 --period OOS   (and FWD; same for H3)

Period discipline: bars are loaded with end = period end, so an IS run cannot touch any bar from
2025 on. Rolling statistics (volatility, signal scale, DVOL median) use only earlier bars.
Output: results/evidence_h1_h3_stage1_<hyp>_<period>.json
"""
import argparse
import json
import os
import time

import numpy as np
import pandas as pd

from bt.data import load

from .evidence_h1_h3_common import (H1_SYMBOLS, H3_PAPER, PERIODS, RESULTS, coef_report, day_key, hac_slope,
                                    mean_report, ns, ols, period_bounds, rnd, slope_report, ts, week_key)

# ============================================================================================ H1

H1_HOLDS = (30, 60, 120)
PRE_BARS = {"pre60": 12, "pre30": 6, "pre55": 11}   # pre55 = skip-one-bar robustness (07:00 -> 07:55)
WINSOR = 5.0
MIN_DAYS = 50


def h1_calendar(sym):
    from .options_expiry_calendar import load_calendar   # dates and classes only, built from Deribit instruments
    cal = load_calendar("ETH" if sym.startswith("ETH") else "BTC")
    return dict(zip(ns(cal["date"]), cal["cls"]))


def h1_frame(sym, period):
    """One row per (expiry day, decision hour H). H = 8 is the expiry hour, the rest are placebo hours."""
    start, end = period_bounds(period)
    df = load(sym, "5m", end=PERIODS[period][1], dvol=True)
    full = pd.date_range(df.index[0], df.index[-1], freq="5min")
    o = df["open"].reindex(full)
    c = df["close"].reindex(full)
    dv = df["dvol"].reindex(full)
    lo = np.log(o.to_numpy(float))
    sig5 = np.log(c / c.shift(1)).rolling(288, min_periods=288).std().to_numpy()
    # DVOL known at each hour mark = value on the bar closing at that mark (minute 55); 90d median of earlier hours
    hourly = dv[full.minute == 55]
    med = hourly.rolling(2160, min_periods=2160).median().shift(1)
    dv_hi = (hourly > med).astype(float).where(med.notna() & hourly.notna()).reindex(full).to_numpy()
    cls_of = h1_calendar(sym)
    n = len(full)
    hour, minute = full.hour.to_numpy(), full.minute.to_numpy()
    day_ns = ns(full.floor("1D"))
    rows = []
    for H in range(24):
        p = np.flatnonzero((hour == H) & (minute == 0))
        p = p[(p - 13 - 288 >= 0) & (p + 24 < n)]
        p = p[(full[p] >= start) & (full[p] < end)]
        d = pd.DataFrame({"sym": sym, "H": H, "t": full[p], "day": day_ns[p],
                          "pre60": lo[p] - lo[p - 12], "pre30": lo[p] - lo[p - 6], "pre55": lo[p - 1] - lo[p - 12],
                          "sig5": sig5[p - 13], "ret24": lo[p - 12] - lo[p - 12 - 288], "dvol_hi": dv_hi[p - 13]})
        for h in H1_HOLDS:
            d[f"post{h}"] = lo[p + h // 5] - lo[p]
        rows.append(d)
    d = pd.concat(rows, ignore_index=True)
    d["cls"] = d["day"].map(cls_of)
    d = d[d["cls"].notna()]                       # days with an 08:00 expiry in the Deribit instrument list
    need = ["pre60", "pre30", "pre55", "sig5"] + [f"post{h}" for h in H1_HOLDS]
    d = d[np.isfinite(d[need]).all(axis=1) & (d["sig5"] > 0)].copy()
    for k, L in PRE_BARS.items():
        d["z_" + k] = (d[k] / (d["sig5"] * np.sqrt(L))).clip(-WINSOR, WINSOR)
    for h in H1_HOLDS:
        d[f"z_post{h}"] = (d[f"post{h}"] / (d["sig5"] * np.sqrt(h / 5))).clip(-WINSOR, WINSOR)
    d["FRI"] = d["cls"].isin(["W", "M", "Q"]).astype(float)
    d["MQ"] = d["cls"].isin(["M", "Q"]).astype(float)
    d["down24"] = (d["ret24"] < 0).astype(float)
    return d


def _cl(d):
    return {"day": d["day"].to_numpy(), "week": week_key(d["t"])}


def _X(d, cols):
    """Constant, symbol dummy (when both symbols are present) and the given columns."""
    parts = [np.ones(len(d))]
    if d["sym"].nunique() > 1:
        parts.append((d["sym"] == "ETHUSDT").to_numpy(float))
    parts += [np.asarray(c, float) for c in cols]
    return np.column_stack(parts)


def h1_slope(d, pre, h):
    """Standardized slope (decision statistic), raw beta and the always-fade return in bps."""
    if len(d) < 10:
        return {"n": int(len(d))}
    X = _X(d, [d["z_" + pre]])
    r = coef_report(ols(X, d[f"z_post{h}"], _cl(d)), X.shape[1] - 1)
    Xr = _X(d, [d[pre]])
    rr = coef_report(ols(Xr, d[f"post{h}"], _cl(d)), Xr.shape[1] - 1)
    fade = -np.sign(d[pre]) * d[f"post{h}"]
    f = mean_report(fade, d["t"], 1e4)
    return {"n": r["n"], "b": r["est"], "t_naive": r["t_naive"], "t_day": r["t_day"], "t_week": r["t_week"],
            "beta_raw": rr["est"], "beta_raw_t_day": rr["t_day"],
            "fade_bps": f.get("est"), "fade_t_day": f.get("t_day"),
            "abs_pre_bps_mean": rnd(1e4 * d[pre].abs().mean(), 2)}


def h1_by_symbol(fn, d, *a):
    out = {"pooled": fn(d, *a)}
    for s in H1_SYMBOLS:
        out[s] = fn(d[d["sym"] == s], *a)
    return out


def h1_interaction(d, pre, h, flag):
    """z_post = a + a_g*D + b*z_pre + b_g*z_pre*D; reports b, b_g and the slope inside the flagged regime."""
    d = d[d[flag].notna()]
    if len(d) < 20 or d[flag].nunique() < 2:
        return {"n": int(len(d))}
    D, z = d[flag].to_numpy(float), d["z_" + pre].to_numpy(float)
    X = _X(d, [D, z, z * D])
    res = ols(X, d[f"z_post{h}"], _cl(d))
    k = X.shape[1]
    inside = h1_slope(d[d[flag] == 1], pre, h)
    return {"n": int(len(d)), "n_flag": int(D.sum()), "b_base": coef_report(res, k - 2)["est"],
            "b_g": coef_report(res, k - 1)["est"], "b_g_t_day": coef_report(res, k - 1)["t_day"],
            "b_g_t_week": coef_report(res, k - 1)["t_week"],
            "slope_in_regime": inside.get("b"), "slope_in_regime_t_day": inside.get("t_day")}


def h1_long(d, h):
    if len(d) < 3:
        return {"n": int(len(d))}
    m = mean_report(d[f"z_post{h}"], d["t"])
    return {"n": m["n"], "mean_z_post": m["est"], "t_naive": m["t_naive"], "t_day": m["t_day"], "t_week": m["t_week"],
            "post_bps": rnd(1e4 * d[f"post{h}"].mean(), 2), "pre60_bps": rnd(1e4 * d["pre60"].mean(), 2),
            "pre60_t_day": mean_report(d["z_pre60"], d["t"]).get("t_day")}


def h1_contrast_mean(d, h, flag):
    """Difference of mean z_post between flagged and other days (same hour)."""
    if d[flag].nunique() < 2:
        return {}
    X = _X(d, [d[flag]])
    r = coef_report(ols(X, d[f"z_post{h}"], _cl(d)), X.shape[1] - 1)
    return {"diff": r["est"], "t_day": r["t_day"], "n": r["n"]}


def run_h1(period):
    d_all = pd.concat([h1_frame(s, period) for s in H1_SYMBOLS], ignore_index=True)
    d8 = d_all[d_all["H"] == 8]
    cls_mask = {"ALL": lambda x: x, "FRI": lambda x: x[x["FRI"] == 1], "MQ": lambda x: x[x["MQ"] == 1]}
    out = {"hyp": "H1", "period": period, "n_days": {s: int((d8["sym"] == s).sum()) for s in H1_SYMBOLS},
           "first_day": str(d8["t"].min()), "last_day": str(d8["t"].max()),
           "class_counts_BTC": d8[d8["sym"] == "BTCUSDT"]["cls"].value_counts().to_dict(), "variants": {}}
    V = out["variants"]

    def placebo_hours(pre, h, cls):
        bs = {}
        for H in range(24):
            x = cls_mask[cls](d_all[d_all["H"] == H])
            s = h1_slope(x, pre, h)
            bs[H] = (s.get("b"), s.get("t_day"))
        b8 = bs[8][0]
        others = [v[0] for H, v in bs.items() if H != 8 and v[0] is not None]
        return {"p_rank": rnd((1 + sum(b <= b8 for b in others)) / (1 + len(others)), 4),
                "n_more_negative": int(sum(b <= b8 for b in others)),
                "placebo_b_median": rnd(float(np.median(others)), 4),
                "placebo_b_min": rnd(min(others), 4), "placebo_b_max": rnd(max(others), 4),
                "by_hour": {str(H): {"b": v[0], "t_day": v[1]} for H, v in bs.items()}}

    # A: fade slope on the 07:00-08:00 move; B: on the 07:30-08:00 settlement window
    for fam, pre, classes, holds in (("A", "pre60", ("ALL", "FRI"), H1_HOLDS), ("A", "pre60", ("MQ",), (60,)),
                                     ("B", "pre30", ("ALL",), H1_HOLDS)):
        for cls in classes:
            for h in holds:
                x = cls_mask[cls](d8)
                v = {"family": fam, "pre": pre, "hold_min": h, "cls": cls, "expected": "b<0",
                     "n_days": int(x["day"].nunique()), "stats": h1_by_symbol(h1_slope, x, pre, h)}
                if cls == "ALL":
                    v["placebo_hours"] = placebo_hours(pre, h, cls)
                elif cls == "FRI":
                    v["contrast_vs_other_days"] = h1_interaction(d8, pre, h, "FRI")
                    v["placebo_hours"] = placebo_hours(pre, h, cls)
                else:
                    fri = d8[d8["FRI"] == 1]
                    v["contrast_vs_W"] = h1_interaction(fri, pre, h, "MQ")
                    v["by_class"] = {c: h1_slope(d8[d8["cls"] == c], pre, h) for c in ("D", "W", "M", "Q")}
                V[f"H1-{fam}-{cls}-{h}"] = v
    # C: unconditional long at 08:00, 120 minutes
    for cls in ("ALL", "FRI", "MQ"):
        x = cls_mask[cls](d8)
        v = {"family": "C", "hold_min": 120, "cls": cls, "expected": "mean>0 (and pre60<0)",
             "n_days": int(x["day"].nunique()), "stats": h1_by_symbol(h1_long, x, 120)}
        means = {}
        for H in range(24):
            xx = cls_mask[cls](d_all[d_all["H"] == H])
            means[H] = float(xx["z_post120"].mean()) if len(xx) else np.nan
        others = [m for H, m in means.items() if H != 8 and np.isfinite(m)]
        v["placebo_hours"] = {"p_rank": rnd((1 + sum(m >= means[8] for m in others)) / (1 + len(others)), 4),
                              "by_hour_mean_z": {str(H): rnd(m, 4) for H, m in means.items()}}
        if cls == "FRI":
            v["contrast_vs_other_days"] = h1_contrast_mean(d8, 120, "FRI")
        if cls == "MQ":
            v["contrast_vs_W"] = h1_contrast_mean(d8[d8["FRI"] == 1], 120, "MQ")
            v["by_class"] = {c: h1_long(d8[d8["cls"] == c], 120) for c in ("D", "W", "M", "Q")}
        V[f"H1-C-{cls}-120"] = v
    # G: negative-gamma proxies as interactions on the primary all-days fade
    for gid, flag in (("G1", "down24"), ("G2", "dvol_hi")):
        V[f"H1-{gid}-60"] = {"family": "G", "flag": flag, "hold_min": 60, "cls": "ALL", "expected": "b_g<0, slope in regime<0",
                             "stats": h1_by_symbol(h1_interaction, d8, "pre60", 60, flag)}
    # robustness (not for selection): skip one bar between the pre window and the entry price
    out["robustness_skip_bar"] = {"H1-A-ALL-60": h1_by_symbol(h1_slope, d8, "pre55", 60),
                                  "H1-A-FRI-60": h1_by_symbol(h1_slope, d8[d8["FRI"] == 1], "pre55", 60)}
    if period == "IS":
        out["stage1_pass"] = h1_pass(V)
    return out


def _same_sign(st, key, sign):
    a, b = st["BTCUSDT"].get(key), st["ETHUSDT"].get(key)
    return a is not None and b is not None and np.sign(a) == sign and np.sign(b) == sign


def h1_pass(V):
    """Pre-registered Stage 1 gate (section 2.3)."""
    res = {}
    for vid, v in V.items():
        st = v["stats"]
        p = st["pooled"]
        primary = vid in ("H1-A-ALL-60", "H1-A-FRI-60")
        thr = 2.0 if primary else 2.75
        n_ok = v.get("n_days", MIN_DAYS) >= MIN_DAYS
        if v["family"] in ("A", "B"):
            ok = p.get("t_day") is not None and p["t_day"] <= -thr and _same_sign(st, "b", -1)
            stat = p.get("t_day")
        elif v["family"] == "C":
            ok = p.get("t_day") is not None and p["t_day"] >= thr and _same_sign(st, "mean_z_post", 1)
            stat = p.get("t_day")
        else:
            ok = (p.get("b_g_t_day") is not None and p["b_g_t_day"] <= -thr and (p.get("slope_in_regime") or 0) < 0
                  and _same_sign(st, "b_g", -1))
            stat = p.get("b_g_t_day")
        res[vid] = {"primary": primary, "threshold_abs_t": thr, "decision_t": stat, "n_ok": bool(n_ok),
                    "pass": bool(ok and n_ok)}
    return res


# ============================================================================================ H3

H3_M = (1, 4, 12, 48)
H3_SIG = ["M1", "M4", "M12", "M48", "VW12"]
H3_HOLDS = {"0.5": 30, "4": 240, "8": 480, "12": 720}       # hours -> minutes
H3_LAG = {"0.5": 4, "4": 24, "8": 48, "12": 72}            # Bartlett bandwidth = 1.5 x horizon in quarter-hours
SCALE_WIN, SCALE_MIN = 2880, 960
ORIGIN = ts("2023-01-01")
H3_VARIANTS = ([(f"H3-M{m}-h{h}", f"M{m}", h) for m in H3_M for h in ("4", "8", "12")]
               + [("H3-R-M1-h0.5", "M1", "0.5")] + [(f"H3-VW-M12-h{h}", "VW12", h) for h in ("4", "8", "12")])
H3_PRIMARY = ("H3-M1-h8", "H3-M12-h8")


def h3_symbol(sym, period):
    """Per offset k (0 = true quarter-hour grid, 1..14 = placebo grids): signals and forward returns."""
    start, end = period_bounds(period)
    df = load(sym, "1m", end=PERIODS[period][1])[["open", "volume", "buy_vol"]]
    full = pd.date_range(ORIGIN, df.index[-1], freq="1min")
    df = df.reindex(full)
    n = len(full)
    lo = np.log(df["open"].to_numpy(float))
    vol = df["volume"].fillna(0.0).to_numpy(float)
    sgn = 2.0 * df["buy_vol"].fillna(0.0).to_numpy(float) - vol          # buy - sell
    q = np.divide(sgn, vol, out=np.zeros(n), where=vol > 0)
    t_ns = ns(full)
    out = {}
    for k in range(15):
        p = np.arange(k, n - 1, 15)
        qs, ss, vs = pd.Series(q[p]), pd.Series(sgn[p]), pd.Series(vol[p])
        sig = {}
        for m in H3_M:
            s = qs.rolling(m, min_periods=m).sum()
            sig[f"M{m}"] = (s / s.rolling(SCALE_WIN, min_periods=SCALE_MIN).std().shift(1)).to_numpy()
        den = vs.rolling(12, min_periods=12).sum()
        s = (ss.rolling(12, min_periods=12).sum() / den).where(den > 0, 0.0)
        sig["VW12"] = (s / s.rolling(SCALE_WIN, min_periods=SCALE_MIN).std().shift(1)).to_numpy()
        ys = {}
        for hk, hm in H3_HOLDS.items():
            y = np.full(len(p), np.nan)
            ok = p + 1 + hm < n
            y[ok] = 1e4 * (lo[p[ok] + 1 + hm] - lo[p[ok] + 1])
            ys[hk] = y
        tt = full[p]
        inper = np.asarray((tt >= start) & (tt < end))
        out[k] = {"p": p, "t_ns": t_ns[p], "q": q[p], "sig": sig, "y": ys, "inper": inper,
                  "hour": tt.hour.to_numpy(), "minute": tt.minute.to_numpy()}
    return out


def h3_stack(data, syms, k, signame, hk, extra_mask=None, raw=False):
    """Stack symbols for offset k; x and y are demeaned per symbol (symbol fixed effects)."""
    xs, ys, tp, tn = [], [], [], []
    for s in syms:
        d = data[s][k]
        x = d["q"] if raw else d["sig"][signame]
        y = d["y"][hk]
        m = d["inper"] & np.isfinite(x) & np.isfinite(y)
        if extra_mask is not None:
            m &= extra_mask(d)
        if m.sum() < 100:
            continue
        xs.append(x[m] - x[m].mean())
        ys.append(y[m] - y[m].mean())
        tp.append(d["p"][m] // 15)
        tn.append(d["t_ns"][m])
    if not xs:
        return None
    x, y, tp, tn = map(np.concatenate, (xs, ys, tp, tn))
    return x, y, tp - tp.min(), tn


def h3_fit(data, syms, k, signame, hk, extra_mask=None, raw=False):
    st = h3_stack(data, syms, k, signame, hk, extra_mask, raw)
    if st is None:
        return None
    x, y, tp, tn = st
    idx = pd.to_datetime(tn, unit="ns", utc=True)
    o = hac_slope(x, y, tp, int(tp.max()) + 1, H3_LAG[hk], week=week_key(idx), day=day_key(idx))
    return slope_report(o)


def h3_bootstrap(data, syms, signame, hk, B=2000, seed=11, block_days=4):
    """Block bootstrap (4-day blocks, drawn jointly for all symbols and all 15 grids) of the pooled slope."""
    block_ns = block_days * 86400 * 10 ** 9
    per_k, blocks = {}, set()
    for k in range(15):
        st = h3_stack(data, syms, k, signame, hk)
        x, y, _, tn = st
        bid = (tn - ORIGIN.value) // block_ns
        g = pd.DataFrame({"b": bid, "sxy": x * y, "sxx": x * x}).groupby("b").sum()
        per_k[k] = g
        blocks |= set(g.index)
    blocks = np.array(sorted(blocks))
    sxy = np.column_stack([per_k[k]["sxy"].reindex(blocks).fillna(0).to_numpy() for k in range(15)])
    sxx = np.column_stack([per_k[k]["sxx"].reindex(blocks).fillna(0).to_numpy() for k in range(15)])
    rng = np.random.default_rng(seed)
    draw = rng.integers(0, len(blocks), size=(B, len(blocks)))
    bs = sxy[draw].sum(axis=1) / sxx[draw].sum(axis=1)                 # (B, 15)
    b0 = bs[:, 0]
    diff = b0 - bs[:, 1:].mean(axis=1)
    pc = lambda a: [rnd(v, 4) for v in np.percentile(a, [2.5, 97.5])]
    return {"B": B, "block_days": block_days, "n_blocks": int(len(blocks)),
            "b_ci95": pc(b0), "p_b_le_0": rnd(float((b0 <= 0).mean()), 4),
            "diff_vs_placebo_mean_ci95": pc(diff), "p_diff_le_0": rnd(float((diff <= 0).mean()), 4)}


def run_h3(period, syms=H3_PAPER):
    data = {s: h3_symbol(s, period) for s in syms}
    out = {"hyp": "H3", "period": period, "symbols": list(syms), "variants": {}}
    for vid, signame, hk in H3_VARIANTS:
        v = {"signal": signame, "hold_h": float(hk), "expected": "b<0" if vid.startswith("H3-R") else "b>0",
             "panel6": h3_fit(data, syms, 0, signame, hk),
             "BTC_ETH": h3_fit(data, ["BTCUSDT", "ETHUSDT"], 0, signame, hk),
             "by_symbol": {s: h3_fit(data, [s], 0, signame, hk) for s in syms}}
        pl = {k: h3_fit(data, syms, k, signame, hk) for k in range(1, 15)}
        b0 = v["panel6"]["b"]
        pb = [pl[k]["b"] for k in pl]
        sign = -1 if vid.startswith("H3-R") else 1
        rank = 1 + sum(sign * b >= sign * b0 for b in pb)
        v["placebo"] = {"rank_of_quarter_grid": int(rank), "of": 15, "p_rank": rnd(rank / 15, 4),
                        "placebo_b_mean": rnd(float(np.mean(pb)), 4), "placebo_b_min": rnd(min(pb), 4),
                        "placebo_b_max": rnd(max(pb), 4),
                        "by_offset": {str(k): {"b": pl[k]["b"], "t_star": pl[k]["t_star"]} for k in pl}}
        if vid in H3_PRIMARY:
            v["bootstrap"] = h3_bootstrap(data, syms, signame, hk)
            fund = lambda d: ~((d["minute"] == 0) & np.isin(d["hour"], (0, 8, 16)))
            v["robust_no_funding_stamps"] = h3_fit(data, syms, 0, signame, hk, fund)
            v["robust_top_of_hour"] = h3_fit(data, syms, 0, signame, hk, lambda d: d["minute"] == 0)
            v["robust_other_quarters"] = h3_fit(data, syms, 0, signame, hk, lambda d: d["minute"] != 0)
        out["variants"][vid] = v
    # direct comparison with the paper (Table A.4): bps per unit of the opening imbalance, and its IQR
    comp = {}
    for hk in ("0.5", "4", "8", "12"):
        comp[hk] = {s: h3_fit(data, [s], 0, None, hk, raw=True) for s in syms}
        comp[hk]["panel6"] = h3_fit(data, syms, 0, None, hk, raw=True)
        comp[hk]["placebo_mean_b_panel6"] = rnd(float(np.mean(
            [h3_fit(data, syms, k, None, hk, raw=True)["b"] for k in range(1, 15)])), 4)
    out["paper_comparison_bps_per_unit_q"] = comp
    iqr = {}
    for s in syms:
        d = data[s][0]
        qq = d["q"][d["inper"]]
        iqr[s] = rnd(float(np.subtract(*np.percentile(qq, [75, 25]))), 4)
    out["iqr_q_first_minute"] = iqr
    out["iqr_q_placebo_offset7"] = {s: rnd(float(np.subtract(*np.percentile(
        data[s][7]["q"][data[s][7]["inper"]], [75, 25]))), 4) for s in syms}
    if period == "IS":
        out["stage1_pass"] = h3_pass(out["variants"])
    return out


def h3_pass(V):
    """Pre-registered Stage 1 gate (section 3.3). H3-R is replication only and never goes to Stage 2."""
    res = {}
    for vid, v in V.items():
        primary = vid in H3_PRIMARY
        thr = 2.0 if primary else 2.75
        t_star, b2 = v["panel6"]["t_star"], v["BTC_ETH"]["b"]
        if vid.startswith("H3-R"):
            res[vid] = {"primary": False, "replication_only": True, "decision_t": t_star,
                        "replicated_sign": bool(t_star <= -thr), "pass": False}
            continue
        res[vid] = {"primary": primary, "threshold_t_star": thr, "decision_t": t_star, "b_BTC_ETH": b2,
                    "pass": bool(t_star >= thr and b2 > 0),
                    "quarter_hour_specific": bool(v["placebo"]["rank_of_quarter_grid"] <= 2)}
    return res


# ============================================================================================ main

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--hyp", choices=["H1", "H3"], required=True)
    ap.add_argument("--period", choices=list(PERIODS), required=True)
    ap.add_argument("--force", action="store_true", help="overwrite an existing OOS/FWD read (must be reported)")
    a = ap.parse_args()
    path = os.path.join(RESULTS, f"evidence_h1_h3_stage1_{a.hyp}_{a.period}.json")
    is_path = os.path.join(RESULTS, f"evidence_h1_h3_stage1_{a.hyp}_IS.json")
    if a.period != "IS":
        if not os.path.exists(is_path):
            raise SystemExit("run the IS stage first: OOS/FWD are read only after the IS result is saved")
        if os.path.exists(path) and not a.force:
            raise SystemExit(f"{path} exists: OOS/FWD are read once (use --force and report it)")
    t0 = time.time()
    out = run_h1(a.period) if a.hyp == "H1" else run_h3(a.period)
    out["run_utc"] = pd.Timestamp.now(tz="UTC").strftime("%Y-%m-%dT%H:%M:%SZ")
    out["seconds"] = round(time.time() - t0, 1)
    with open(path, "w") as f:
        json.dump(out, f, indent=1, default=str)
    print("saved", path, out["seconds"], "s")
    if "stage1_pass" in out:
        for vid, r in out["stage1_pass"].items():
            print(f"  {vid:16s} t={r['decision_t']}  pass={r['pass']}")


if __name__ == "__main__":
    main()
