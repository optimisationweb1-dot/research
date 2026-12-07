"""STEP 2 of the cross-asset holdout: the frozen P1 rule on the frozen non-crypto universe.

Pre-registration: research/crossasset_prereg.md + research/crossasset_prereg_addendum.md (hashes in
results/crossasset_prereg_hash.txt). The rule is strategies.trend_momentum.tsmom(K=72, z0=0.5) with its
defaults, executed by bt.engine.simulate: the live P1 code, not a re-implementation.

    python3 -m strategies.crossasset_run selftest   # prereg section 9 checks + dry run of all code, crypto only
    python3 -m strategies.crossasset_run main       # THE run: zero / realistic / harsh (+ declared references)
    python3 -m strategies.crossasset_run placebo    # 500 circular-shift draws, realistic (resumable)
    python3 -m strategies.crossasset_run report     # statistics -> results/crossasset_results.json, trades csv.gz

Every invocation of `main` and `placebo` is appended to data/ext/crossasset/run/run_log.txt.
"""
import argparse
import hashlib
import json
import math
import os
import sys
import time
from datetime import datetime, timezone

import numpy as np
import pandas as pd

from bt.engine import Costs, simulate
from strategies.trend_momentum import _bpd, _mirror, tsmom

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EXT = os.path.join(HERE, "data", "ext", "crossasset")
CLEAN, RUN = os.path.join(EXT, "clean"), os.path.join(EXT, "run")
RESULTS = os.path.join(HERE, "results")

RULE = {"K": 72, "z0": 0.5}                       # ks=1.0, vol_days=30, max_days=60, side="both" (defaults)
CAL = {"K": 51, "z0": 0.5, "ks": math.sqrt(5 / 7), "vol_days": 21, "max_days": 43}   # S1, reference only
# realistic per-side (taker fee, slippage) by asset class, prereg section 4; harsh = 3x; zero = 0
REAL = {"fx": (0.0005, 0.00005), "gold": (0.0005, 0.0001), "metal_other": (0.0005, 0.0003),
        "energy": (0.0005, 0.0003), "index": (0.0005, 0.0001), "bond": (0.0005, 0.0001)}
SCEN = ("zero", "realistic", "harsh")
RISK = 0.0025                                     # 0.25% of initial capital per trade
CRYPTO_EST = 0.299                                # crypto P1 pooled OOS+FWD avg R (results/forward_test.md)
N_DRAWS, PLACEBO_SEED, BOOT_B, BOOT_SEED = 500, 7, 2000, 11
SUBPERIODS = (("pre2010", None, 2010), ("2010_2019", 2010, 2020), ("2020_2026", 2020, None))


def costs_for(cls, scen):
    if scen == "zero":
        return Costs(taker=0.0, maker=0.0, slippage=0.0)
    f, s = REAL[cls]
    k = 3.0 if scen == "harsh" else 1.0
    return Costs(taker=k * f, maker=k * 0.0002, slippage=k * s)


def sha(path):
    return hashlib.sha256(open(path, "rb").read()).hexdigest()


def log_run(what):
    os.makedirs(RUN, exist_ok=True)
    with open(os.path.join(RUN, "run_log.txt"), "a") as f:
        f.write(f"{datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')} {what} "
                f"code_sha256={sha(os.path.abspath(__file__))}\n")


# ------------------------------------------------------------------ data

def manifest():
    return json.load(open(os.path.join(RESULTS, "crossasset_manifest.json")))


def universes(man):
    mk = man["markets"]
    return {"primary": [k for k, v in mk.items() if v["accepted"]],
            "letter": [k for k, v in mk.items() if v["accepted_letter"]],
            "appendix_rejected": [k for k, v in mk.items() if not v["accepted"] and not v["accepted_letter"]]}


def close_frame(s):
    """Close-only bar: O = H = L = C (prereg section 1: entry at the next close, stop checked on closes)."""
    s = s.astype(float)
    return pd.DataFrame({"open": s, "high": s, "low": s, "close": s}, index=s.index)


def load_clean(name):
    d = pd.read_csv(os.path.join(CLEAN, f"{name}.csv"), parse_dates=["date"]).set_index("date")["close"]
    d.index = d.index.tz_localize("UTC")
    return close_frame(d)


# ------------------------------------------------------------------ rule execution

def prep(df, K=72, vol_days=30, ks=1.0, max_days=60):
    """The arrays tsmom() builds (same formulas), so that z can be shifted for the placebo."""
    bpd = _bpd(df)
    c = df["close"]
    lc = np.log(c)
    w = vol_days * bpd
    sig = lc.diff().rolling(w, min_periods=w // 2).std()
    z = ((lc - lc.shift(K)) / (sig * math.sqrt(K))).to_numpy(float)
    dist = (ks * sig * math.sqrt(min(K, 7 * bpd))).to_numpy(float)
    cc = c.to_numpy(float)
    return {"z": z, "sl": cc * (1 - dist), "ss": cc * (1 + dist), "mb": max_days * bpd}


def run_shift(df, pre, u, costs, sym="", z0=0.5, mode="shift"):
    """mode 'shift': circularly shifted z (z'[i] = z[(i-u) mod n]); 'long'/'short': always in the market
    on that side with the same stop and 60-bar time exit. Prices and stop distances are not shifted."""
    n = len(df)
    if mode == "shift":
        zr = np.roll(pre["z"], u) if u else pre["z"]
        with np.errstate(invalid="ignore"):
            gl, gs, xl, xs = zr > z0, zr < -z0, zr < 0, zr > 0
    else:
        ok = np.isfinite(pre["sl"])
        gl = ok if mode == "long" else np.zeros(n, bool)
        gs = ok if mode == "short" else np.zeros(n, bool)
        xl = xs = np.zeros(n, bool)
    sig = _mirror(df, gl, gs, pre["sl"], pre["ss"], xl, xs, pre["mb"])
    return simulate(df, sig, costs, None, None, sym)


def annotate(tr, market, cls, scen, variant):
    tr = tr.copy()
    tr.insert(0, "variant", variant)
    tr.insert(1, "scenario", scen)
    tr.insert(2, "market", market)
    tr.insert(3, "class", cls)
    if len(tr) == 0:
        return tr
    tr["cal_days"] = (pd.DatetimeIndex(tr["t_exit"]) - pd.DatetimeIndex(tr["t_entry"])).days
    lev = tr["entry"] / (tr["entry"] - tr["stop"]).abs()
    for r in (3, 6, 10):                         # prereg section 4: carry line, not part of the verdict
        tr[f"carry_sym{r}"] = -tr["dir"] * r / 100 * tr["cal_days"] / 365 * lev
        tr[f"carry_asym{r}"] = -np.where(tr["dir"] > 0, r / 100, 0.01) * tr["cal_days"] / 365 * lev
    return tr


# ------------------------------------------------------------------ statistics

def _keys(ts, freq):
    d = pd.DatetimeIndex(ts)
    if d.tz is not None:
        d = d.tz_convert("UTC").tz_localize(None)
    d = d.floor("D")
    if freq == "week":
        return np.asarray(d - pd.to_timedelta(d.dayofweek, unit="D"))
    if freq == "month":
        return np.asarray(d.year * 100 + d.month)
    if freq == "quarter":
        return np.asarray(d.year * 10 + (d.month - 1) // 3)
    return np.asarray(d.year)


def cluster_se(R, keys):
    """CR1 cluster-robust SE of the mean (identical to strategies.forward_common.cluster_se)."""
    R = np.asarray(R, float)
    if len(R) < 2:
        return float("nan"), 0
    e = pd.Series(R - R.mean()).groupby(np.asarray(keys)).sum().to_numpy()
    g = len(e)
    if g < 2:
        return float("nan"), g
    return math.sqrt((e ** 2).sum() * g / (g - 1)) / len(R), g


def block_ci(R, keys, B=BOOT_B, seed=BOOT_SEED):
    g = pd.DataFrame({"k": np.asarray(keys), "R": np.asarray(R, float)}).groupby("k")["R"].agg(["sum", "count"])
    s, c = g["sum"].to_numpy(), g["count"].to_numpy()
    G = len(s)
    if G < 3:
        return None
    idx = np.random.default_rng(seed).integers(0, G, size=(B, G))
    means = s[idx].sum(axis=1) / np.maximum(c[idx].sum(axis=1), 1)
    lo, hi = np.percentile(means, [2.5, 97.5])
    return [_r(lo, 4), _r(hi, 4), int(G)]


def _r(x, k=3):
    if x is None:
        return None
    x = float(x)
    return round(x, k) if math.isfinite(x) else None


def stats(tr, col="R", boot=True):
    R = tr[col].to_numpy(float) if len(tr) else np.array([])
    n = len(R)
    if n < 2:
        return {"n": n, "avg_R": _r(R.mean(), 4) if n else None, "sum_R": _r(R.sum(), 2) if n else 0.0}
    m, sd = R.mean(), R.std(ddof=1)
    se_n = sd / math.sqrt(n)
    out = {"n": n, "win_pct": _r(100 * (R > 0).mean(), 1), "avg_R": _r(m, 4), "sum_R": _r(R.sum(), 2),
           "sd_R": _r(sd, 3), "t_naive": _r(m / se_n, 2) if se_n > 0 else None}
    se_m = float("nan")
    for f in ("week", "month", "quarter", "year"):
        se, g = cluster_se(R, _keys(tr["t_entry"], f))
        out[f"t_{f}"] = _r(m / se, 2) if se and se == se and se > 0 else None
        out[f"n_{f}s"] = int(g)
        if f == "month":
            se_m = se
    out["n_eff_month"] = _r(n * (se_n / se_m) ** 2, 0) if se_m and se_m == se_m and se_m > 0 else None
    if boot:
        out["ci95_month_block"] = block_ci(R, _keys(tr["t_entry"], "month"))
        out["ci95_year_block"] = block_ci(R, _keys(tr["t_entry"], "year"))
    return out


def entry_year(tr):
    return pd.DatetimeIndex(tr["t_entry"]).year


def by_period(tr, col="R"):
    y = entry_year(tr)
    out = {}
    for name, a, b in SUBPERIODS:
        m = np.ones(len(tr), bool)
        if a is not None:
            m &= y >= a
        if b is not None:
            m &= y < b
        out[name] = stats(tr[m], col, boot=False)
    dec = (y // 10) * 10
    out["decades"] = {f"{int(d)}s": stats(tr[dec == d], col, boot=False) for d in sorted(set(dec))}
    return out


def _bday(idx):
    """Weekend dates (some sources print on Saturdays) are booked on the following Monday."""
    idx = pd.DatetimeIndex(idx)
    if idx.tz is not None:
        idx = idx.tz_convert("UTC").tz_localize(None)
    wd = idx.dayofweek.to_numpy()
    return idx.floor("D") + pd.to_timedelta(np.where(wd == 5, 2, np.where(wd == 6, 1, 0)), unit="D")


def portfolio(tr, frames, fee_in, risk=RISK):
    """Equal-risk portfolio, daily mark-to-market by closes, no reinvestment, no open-risk limit.
    fee_in: market -> entry fee rate (the engine's taker fee of that scenario)."""
    if len(tr) == 0:
        return {"n_trades": 0}, pd.Series(dtype=float)
    d_all, v_all, open_d = [], [], []
    for row in tr.itertuples(index=False):
        c = frames[row.market]["close"]
        ix = c.index
        k0, ke = ix.get_loc(row.t_entry), ix.get_loc(row.t_exit)
        cl = c.to_numpy(float)[k0:ke + 1]
        risk_abs = abs(row.entry - row.stop)
        V = (row.dir * (cl - row.entry) - row.entry * fee_in[row.market]) / risk_abs
        V[-1] = row.R
        inc = np.diff(np.concatenate([[0.0], V]))
        dd = _bday(ix[k0:ke + 1])
        d_all.append(dd)
        v_all.append(inc)
        open_d.append(pd.DatetimeIndex(dd).unique())
    pnl = pd.Series(np.concatenate(v_all), index=np.concatenate([np.asarray(x) for x in d_all])).groupby(level=0).sum()
    cal = pd.bdate_range(pnl.index.min(), pnl.index.max())
    pnl = pnl.reindex(cal, fill_value=0.0)
    conc = pd.Series(1, index=np.concatenate([np.asarray(x) for x in open_d])).groupby(level=0).sum().reindex(cal, fill_value=0)
    cap = pnl * risk
    eq = 1 + cap.cumsum()
    peak = np.maximum.accumulate(np.concatenate([[1.0], eq.to_numpy()]))[1:]
    sd = cap.std(ddof=1)
    years = len(cal) / 252
    out = {"n_trades": int(len(tr)), "first_day": str(cal[0].date()), "last_day": str(cal[-1].date()),
           "n_bdays": int(len(cal)), "total_R": _r(pnl.sum(), 1),
           "ann_return_pct_of_initial": _r(100 * cap.sum() / years, 2),
           "ann_vol_pct": _r(100 * sd * math.sqrt(252), 2),
           "sharpe": _r(cap.mean() / sd * math.sqrt(252), 2) if sd > 0 else None,
           "max_dd_pct_of_initial": _r(100 * (peak - eq.to_numpy()).max(), 2),
           "avg_open_positions": _r(conc.mean(), 2), "max_open_positions": int(conc.max())}
    monthly = pnl.groupby(pnl.index.to_period("M")).sum()
    return out, monthly


def monthly_R_corr(tr, man, markets):
    """Average pairwise correlation of monthly R sums (by entry month) between markets; months outside
    a market's data range are missing, active months without a trade count as 0."""
    cols = {}
    for m in markets:
        t = tr[tr["market"] == m]
        a = pd.Period(man["markets"][m]["first"], "M") if m in man["markets"] else None
        b = pd.Period(man["markets"][m]["last"], "M") if m in man["markets"] else None
        if a is None:
            continue
        rng = pd.period_range(a, b, freq="M")
        s = t.groupby(pd.DatetimeIndex(t["t_entry"]).tz_convert("UTC").tz_localize(None).to_period("M"))["R"].sum()
        cols[m] = s.reindex(rng, fill_value=0.0)
    M = pd.DataFrame(cols)
    C = M.corr(min_periods=36).to_numpy()
    iu = np.triu_indices_from(C, 1)
    v = C[iu]
    v = v[np.isfinite(v)]
    return {"mean_pairwise_corr": _r(v.mean(), 3) if len(v) else None, "n_pairs": int(len(v)),
            "median": _r(np.median(v), 3) if len(v) else None,
            "share_pairs_gt_0_2": _r((v > 0.2).mean(), 3) if len(v) else None}


def verdict(pool_real, pool_zero, pool_harsh, share, p, avg_2010_real):
    S = {"S1_t_month_ge_2": (pool_real.get("t_month") or -9) >= 2.0,
         "S2_harsh_avg_gt_0": (pool_harsh.get("avg_R") or -9) > 0,
         "S3_share_ge_0_60": share >= 0.60,
         "S4_placebo_p_le_0_05": p is not None and p <= 0.05,
         "S5_2010_2026_avg_gt_0": (avg_2010_real or -9) > 0}
    C = {"C1_zero_avg_le_0": (pool_zero.get("avg_R") or 0) <= 0,
         "C2_t_month_le_minus1": (pool_real.get("t_month") or 0) <= -1.0,
         "C3_share_le_0_35": share <= 0.35,
         "C4_placebo_p_ge_0_90": p is not None and p >= 0.90}
    v = "CONTRADICTS" if any(C.values()) else ("SUPPORTS" if all(S.values()) else "NEUTRAL")
    return {"verdict": v, "supports_conditions": S, "contradicts_conditions": C,
            "both_sets_triggered": bool(any(C.values()) and all(S.values()))}


# ------------------------------------------------------------------ REFERENCE: textbook 12-month TSMOM

def mop_reference(frames, markets, last_month="2026-11"):
    """Moskowitz-Ooi-Pedersen (2012) style: month-end sign of the 12-month price return, position
    40%/sigma (annualised EWMA vol of daily log returns, centre of mass 60 days, x sqrt(261)), held one
    month, equal weight across available markets. No costs, price (not excess) returns."""
    contrib = {}
    for m in markets:
        c = frames[m]["close"].copy()
        c.index = c.index.tz_convert("UTC").tz_localize(None)
        r = np.log(c).diff()
        vol = r.ewm(com=60, min_periods=60).std() * math.sqrt(261)
        per = c.index.to_period("M")
        me = c.groupby(per).last()
        vme = vol.groupby(per).last()
        full = pd.period_range(me.index[0], me.index[-1], freq="M")
        me, vme = me.reindex(full), vme.reindex(full)
        w = np.sign(me / me.shift(12) - 1) * 0.40 / vme
        nxt = me.shift(-1) / me - 1
        x = (w * nxt).shift(1)                   # booked in the month the return is earned
        x = x[x.index <= pd.Period(last_month, "M")]
        contrib[m] = x
    P = pd.DataFrame(contrib)
    return P


def mop_stats(P, port=None):
    port = P.mean(axis=1, skipna=True).dropna() if port is None else port

    def sr(x):
        x = x.dropna()
        if len(x) < 12:
            return {"months": int(len(x))}
        return {"months": int(len(x)), "ann_return_pct": _r(1200 * x.mean(), 2), "ann_vol_pct": _r(100 * math.sqrt(12) * x.std(ddof=1), 2),
                "sharpe": _r(math.sqrt(12) * x.mean() / x.std(ddof=1), 2)}
    y = port.index.year
    out = {"portfolio": sr(port), "first_month": str(port.index[0]), "last_month": str(port.index[-1]),
           "by_period": {"pre2010": sr(port[y < 2010]), "2010_2019": sr(port[(y >= 2010) & (y < 2020)]),
                         "2020_2026": sr(port[y >= 2020])},
           "per_market": {m: sr(P[m]) for m in P.columns}}
    pos = [m for m in P.columns if P[m].dropna().mean() > 0]
    out["share_markets_positive"] = _r(len(pos) / P.shape[1], 3)
    return out, port


# ------------------------------------------------------------------ commands

def load_frames(names):
    fr = {}
    for m in names:
        df = load_clean(m)
        assert _bpd(df) == 1, (m, _bpd(df))
        fr[m] = df
    return fr


def cmd_main():
    man = manifest()
    U = universes(man)
    names = list(man["markets"])
    log_run(f"main markets={len(names)}")
    frames = load_frames(names)
    out = []
    t0 = time.time()
    for m in names:
        cls = man["markets"][m]["class"]
        df = frames[m]
        sig = tsmom(df, **RULE)
        for sc in SCEN:
            out.append(annotate(simulate(df, sig, costs_for(cls, sc), None, None, m), m, cls, sc, "P1"))
        sig_cal = tsmom(df, **CAL)
        out.append(annotate(simulate(df, sig_cal, costs_for(cls, "realistic"), None, None, m), m, cls, "realistic", "S1_calendar"))
        pre = prep(df)
        for mode in ("long", "short"):
            out.append(annotate(run_shift(df, pre, 0, costs_for(cls, "realistic"), m, mode=mode), m, cls, "realistic", f"always_{mode}"))
        print(f"{m:12s} done {time.time() - t0:6.1f}s", flush=True)
    tr = pd.concat(out, ignore_index=True)
    tr.to_pickle(os.path.join(RUN, "trades.pkl"))
    P = mop_reference(frames, U["primary"] + U["appendix_rejected"])
    P.to_pickle(os.path.join(RUN, "mop.pkl"))
    log_run(f"main finished trades={len(tr)}")
    print("trades", len(tr))


def _placebo_draw(args):
    u, names, classes = args
    res = []
    for m in names:
        tr = run_shift(_PF[m], _PP[m], u, costs_for(classes[m], "realistic"), m)
        res.append((len(tr), float(tr["R"].sum()) if len(tr) else 0.0))
    return u, res


_PF, _PP = {}, {}


def cmd_placebo(workers=2):
    from multiprocessing import Pool
    man = manifest()
    U = universes(man)
    names = U["primary"]
    classes = {m: man["markets"][m]["class"] for m in names}
    n_min = int(man["summary"]["shortest_series_bars"])
    us = np.random.default_rng(PLACEBO_SEED).integers(250, n_min - 250 + 1, size=N_DRAWS)
    path = os.path.join(RUN, "placebo.json")
    done = json.load(open(path)) if os.path.exists(path) else {"names": names, "n_min": n_min, "draws": []}
    assert done["names"] == names
    k0 = len(done["draws"])
    log_run(f"placebo start at draw {k0}")
    fr = load_frames(names)
    for m in names:
        _PF[m], _PP[m] = fr[m], prep(fr[m])
    # identity at u = 0 against tsmom() (prereg section 9)
    for m in names:
        a = simulate(_PF[m], tsmom(_PF[m], **RULE), costs_for(classes[m], "realistic"), None, None, m)
        b = run_shift(_PF[m], _PP[m], 0, costs_for(classes[m], "realistic"), m)
        assert len(a) == len(b) and np.allclose(a["R"].to_numpy(), b["R"].to_numpy(), rtol=0, atol=1e-9), m
    t0 = time.time()
    with Pool(workers) as pool:
        for i in range(k0, N_DRAWS, 20):
            chunk = [(int(u), names, classes) for u in us[i:i + 20]]
            for u, res in pool.map(_placebo_draw, chunk):
                done["draws"].append({"u": u, "n": [x[0] for x in res], "sumR": [x[1] for x in res]})
            json.dump(done, open(path + ".tmp", "w"))
            os.replace(path + ".tmp", path)
            print(f"draws {len(done['draws'])}/{N_DRAWS} {time.time() - t0:7.1f}s", flush=True)
    log_run("placebo finished")


def placebo_summary(fact_avg, names_subset, pl):
    idx = [pl["names"].index(m) for m in names_subset]
    vals = []
    for d in pl["draws"]:
        n = sum(d["n"][i] for i in idx)
        s = sum(d["sumR"][i] for i in idx)
        vals.append(s / n if n else float("nan"))
    vals = np.array(vals)
    vals = vals[np.isfinite(vals)]
    p = (1 + (vals >= fact_avg).sum()) / (len(vals) + 1)
    return {"draws": int(len(vals)), "fact_avg_R": _r(fact_avg, 4), "regime_mean_avg_R": _r(vals.mean(), 4),
            "placebo_p5_p95": [_r(np.percentile(vals, 5), 4), _r(np.percentile(vals, 95), 4)],
            "timing_fact_minus_regime": _r(fact_avg - vals.mean(), 4), "p": _r(p, 4)}


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["selftest", "main", "placebo", "report"])
    ap.add_argument("--workers", type=int, default=2)
    a = ap.parse_args()
    os.makedirs(RUN, exist_ok=True)
    if a.cmd == "main":
        cmd_main()
    elif a.cmd == "placebo":
        cmd_placebo(a.workers)
    elif a.cmd == "selftest":
        from strategies.crossasset_selftest import selftest
        selftest()
    else:
        from strategies.crossasset_report import report
        report()
