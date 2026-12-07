#!/usr/bin/env python3
"""Verifier: truncation / look-ahead tests of every selection step (written independently of test_analysis.py).

Principle: anything attached to an event or observation at time t (its control set, placebo touches, wallet class,
signal value, cascade flag) must be identical whether the data END at t or continue. Outcomes are excluded.
  L   liq_eval.cascade_events + match_controls (A4) vs the pre-amendment match_placebo_v0 (positive control: must FAIL)
  G   gex_eval.touch_events (real and placebo touches after dedup), regime_frame signal columns
  W   whales_eval.classify_asof codes per day, signal_panel zF / zN / n_w, find_events
  E2E run_all evaluators with cutoff=C on the full folder == on a folder physically truncated at C, and prices later
      than C + 4 days replaced by garbage (nothing may read them)
Writes results/verify_loggers_amend_trunc.json.   cd trading && nice -n 15 python3 results/verify_loggers_amend_trunc.py
"""
import json
import math
import os
import shutil
import sys

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import verify_loggers_amend_lib as V  # noqa: E402
import verify_loggers_amend_gwnull as GW  # noqa: E402
import verify_loggers_amend_pipeline as P  # noqa: E402

from live.analysis import common as C  # noqa: E402
from live.analysis import gex_eval as G  # noqa: E402
from live.analysis import liq_eval as L  # noqa: E402
from live.analysis import whales_eval as W  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
SCR = os.path.join(P.SCR, "trunc")


def l_trunc(matcher, n_cuts=12, seed=0):
    t0 = pd.Timestamp("2025-08-19", tz="UTC")
    coins = ("BTC", "ETH", "SOL")
    rng = np.random.default_rng(seed)
    px = {c: V.px_slice(c, t0 - pd.Timedelta(days=2), t0 + pd.Timedelta(days=120)) for c in coins}
    grid = px["BTC"].index
    px = {c: p.reindex(grid) for c, p in px.items()}
    cov = np.asarray(grid >= t0)
    bars = {}
    for c in coins:
        u = V.mech_liq(px[c], "own", rng)
        for s in ("long", "short"):
            bars[(c, s)] = np.where(cov, u[s], 0.0)
    full = L.cascade_table(bars, cov, px, list(coins), matcher=matcher)
    n = len(grid)
    cuts = np.linspace(int(n * 0.2), int(n * 0.95), n_cuts).astype(int)
    fails, checked = [], 0
    for cut in cuts:
        pxt = {c: p.copy() for c, p in px.items()}
        for c in coins:
            pxt[c].iloc[cut + 1:] = np.nan                         # nothing after the close of bar `cut`
        bt = {k: np.where(np.arange(n) <= cut, v, 0.0) for k, v in bars.items()}
        ct = cov & (np.arange(n) <= cut)
        tr = L.cascade_table(bt, ct, pxt, list(coins), matcher=matcher)
        a = full[full["k"] <= cut][["base", "k", "d", "controls"]].reset_index(drop=True)
        b = tr[tr["k"] <= cut][["base", "k", "d", "controls"]].reset_index(drop=True) if len(tr) else a.iloc[:0]
        same_ev = len(a) == len(b) and (a[["base", "k", "d"]].values == b[["base", "k", "d"]].values).all()
        diff = 0
        if same_ev:
            diff = int(sum(list(x) != list(y) for x, y in zip(a["controls"], b["controls"])))
        checked += len(a)
        if not same_ev or diff:
            fails.append({"cut_bar": int(cut), "events_full": len(a), "events_trunc": len(b), "same_events": bool(same_ev),
                          "events_with_different_controls": diff})
    return {"matcher": matcher.__name__, "cuts": len(cuts), "events_checked": checked, "failed_cuts": len(fails),
            "fails": fails[:5]}


def g_trunc(n_cuts=8):
    t0 = pd.Timestamp("2024-05-01", tz="UTC")
    df, p, _t0, _t1 = GW.gamma_df(t0, "markov", 3, with_levels=True)
    full = G.touch_events(df, p, "deribit_BTC", G.TYPES)
    fr_full = G.regime_frame(df, p, "deribit_BTC.all.net", 12)
    keycols = ["k", "kind", "bucket", "typ", "d", "level"]
    fails, checked = [], 0
    for frac in np.linspace(0.15, 0.95, n_cuts):
        cut_t = df.index[0] + (df.index[-1] - df.index[0]) * frac
        dft = df[df.index < cut_t]
        pt = p.copy()
        pt[pt.index > cut_t] = np.nan
        tr = G.touch_events(dft, pt, "deribit_BTC", G.TYPES)
        kc = int(np.searchsorted(C.ns(p.index), C.ns(pd.DatetimeIndex([cut_t]))[0], side="right") - 1)
        a = full[full["k"] < kc - 1].sort_values(keycols, kind="mergesort")[keycols].reset_index(drop=True)
        b = tr[tr["k"] < kc - 1].sort_values(keycols, kind="mergesort")[keycols].reset_index(drop=True)
        ok = a.shape == b.shape and np.allclose(a[["k", "d", "level"]].to_numpy(float), b[["k", "d", "level"]].to_numpy(float)) \
            and (a[["kind", "bucket", "typ"]].values == b[["kind", "bucket", "typ"]].values).all()
        frt = G.regime_frame(dft, pt, "deribit_BTC.all.net", 12)
        m = fr_full["t"] < cut_t - pd.Timedelta(hours=1)
        cols = ["neg", "zneg", "rv_b", "rv_b24"]
        x = fr_full.loc[m, cols].to_numpy(float)
        y = frt.loc[frt["t"] < cut_t - pd.Timedelta(hours=1), cols].to_numpy(float)
        ok_fr = x.shape == y.shape and np.allclose(np.nan_to_num(x, nan=-9), np.nan_to_num(y, nan=-9))
        checked += len(a)
        if not (ok and ok_fr):
            fails.append({"cut": str(cut_t), "touch_events_full": len(a), "touch_events_trunc": len(b), "touch_ok": bool(ok),
                          "regime_frame_ok": bool(ok_fr)})
    return {"touches_checked": checked, "cuts": n_cuts, "failed_cuts": len(fails), "fails": fails[:5]}


def make_small(days=40):
    shutil.rmtree(SCR, ignore_errors=True)
    old = P.DAYS
    P.DAYS = days
    s0 = pd.Timestamp("2024-09-02", tz="UTC")
    try:
        st, pxd = P.gen(SCR, s0, 77)
    finally:
        P.DAYS = old
    return st, pxd, s0


def w_trunc(st, pxd, s0):
    prices = C.Prices("dir:" + pxd)
    data, _ = W.load(os.path.join(st, "hl"), C.PRIMARY_COINS)
    days_f, codes_f, _ = W.classify_asof(data)
    pops_f = W.populations_asof(data, (days_f, codes_f, W.classify_asof(data)[2]))
    px = {c: prices.get(c, data["ts"][0] - pd.Timedelta(days=4), data["ts"][-1] + pd.Timedelta(hours=73)) for c in C.PRIMARY_COINS}
    pan_f = W.signal_panel(data, px, pops_f["P"], C.PRIMARY_COINS, 24)
    ev_f = W.find_events(data, px, pops_f["P"], C.PRIMARY_COINS)
    out = {"cuts": 0, "failed": []}
    for frac in (0.3, 0.5, 0.7, 0.9):
        cut = s0 + pd.Timedelta(days=40 * frac, hours=7)
        dt, _ = W.load(os.path.join(st, "hl"), C.PRIMARY_COINS, cutoff=cut)
        days_t, codes_t, di_t = W.classify_asof(dt)
        nd = len(days_t)
        same_codes = bool((codes_f[:nd] == codes_t).all())
        pops_t = W.populations_asof(dt, (days_t, codes_t, di_t))
        pxt = {c: p.copy() for c, p in px.items()}
        for c in pxt:
            pxt[c][pxt[c].index >= cut] = np.nan
        pan_t = W.signal_panel(dt, pxt, pops_t["P"], C.PRIMARY_COINS, 24)
        cols = ["zF", "zN", "n_w", "past"]
        a = pan_f[pan_f["t"] < cut - pd.Timedelta(minutes=2)].sort_values(["coin", "t"])[["t", "coin"] + cols]
        b = pan_t[pan_t["t"] < cut - pd.Timedelta(minutes=2)].sort_values(["coin", "t"])[["t", "coin"] + cols]
        same_pan = a.shape == b.shape and np.allclose(np.nan_to_num(a[cols].to_numpy(float), nan=-9),
                                                      np.nan_to_num(b[cols].to_numpy(float), nan=-9))
        ev_t = W.find_events(dt, pxt, pops_t["P"], C.PRIMARY_COINS)
        kcut = lambda e: e[e["t"] < cut - pd.Timedelta(minutes=5)][["coin", "k", "d", "wallet"]].values.tolist() if len(e) else []
        same_ev = kcut(ev_f) == kcut(ev_t)
        out["cuts"] += 1
        if not (same_codes and same_pan and same_ev):
            out["failed"].append({"cut": str(cut), "codes": same_codes, "panel": bool(same_pan), "events": same_ev})
    out["panel_rows"] = int(len(pan_f))
    out["classes_last_day"] = {W.CLASS_CODES[i]: int((codes_f[-1] == i).sum()) for i in range(len(W.CLASS_CODES))}
    # survivorship: the two 'liquidated' directional wallets stay in P on the days after they stop trading
    return out


def _numbers(res):
    out = {}
    for t in res.get("tests", []) + res.get("secondary", []):
        for part in ("full", "exp", "conf"):
            st = t.get(part) or {}
            for k in ("n", "est", "t_day", "t_week", "p"):
                v = st.get(k)
                if v is not None:
                    out[f"{t['id']}.{part}.{k}"] = float(v) if v == v else None
        out[f"{t['id']}.verdict"] = t.get("verdict")
    return out


def truncate_folder(st, dst, cut):
    shutil.rmtree(dst, ignore_errors=True)
    shutil.copytree(st, dst)
    for root, _d, files in os.walk(dst):
        for nm in files:
            p = os.path.join(root, nm)
            if nm.endswith(".jsonl"):
                keep = [ln for ln in open(p) if ln.strip() and pd.Timestamp(json.loads(ln)["ts"]) < cut]
                open(p, "w").write("".join(keep))
            elif nm.startswith("liq_") and nm.endswith(".csv"):
                ls = open(p).read().splitlines()
                keep = [ls[0]] + [ln for ln in ls[1:] if pd.Timestamp(ln.split(",")[0]) < cut]
                open(p, "w").write("\n".join(keep) + "\n")


def e2e(st, pxd, s0):
    from live.analysis import run_all  # noqa: F401
    cut = s0 + pd.Timedelta(days=30, hours=5)
    # prices: genuine up to cut + 4 days, garbage afterwards
    gdir = os.path.join(SCR, "prices_garbage")
    os.makedirs(gdir, exist_ok=True)
    rng = np.random.default_rng(5)
    for c in C.PRIMARY_COINS:
        d = pd.read_csv(os.path.join(pxd, f"{c}.csv"))
        t = pd.to_datetime(d["ts"], utc=True)
        m = (t > cut + pd.Timedelta(days=4)).to_numpy()
        for col in ("open", "high", "low", "close"):
            d.loc[m, col] = d.loc[m, col] * np.exp(rng.normal(0, 0.05, m.sum()))
        d.to_csv(os.path.join(gdir, f"{c}.csv"), index=False)
    tdir = os.path.join(SCR, "state_trunc")
    truncate_folder(st, tdir, cut)
    out = {}
    for fam in ("gex", "hl", "liq"):
        runs = {}
        for name, folder, pdir in (("full", st, pxd), ("trunc_folder", tdir, pxd), ("garbage_prices", st, gdir)):
            prices = C.Prices("dir:" + pdir)
            f = os.path.join(folder, fam)
            if fam == "gex":
                r = G.evaluate(f, prices, True, cutoff=cut)
            elif fam == "hl":
                r = W.evaluate(f, prices, None, True, cutoff=cut)
            else:
                r = L.evaluate(f, prices, None, True, allow_network=False, cutoff=cut)
            runs[name] = _numbers(r)
        a = runs["full"]
        diffs = {}
        for name in ("trunc_folder", "garbage_prices"):
            b = runs[name]
            bad = [k for k in set(a) | set(b) if not (a.get(k) == b.get(k) or (
                isinstance(a.get(k), float) and isinstance(b.get(k), float) and math.isclose(a[k], b[k], rel_tol=1e-9, abs_tol=1e-12)))]
            diffs[name] = sorted(bad)[:10]
        out[fam] = {"numbers_compared": len(a), "diff_vs_truncated_folder": diffs["trunc_folder"],
                    "diff_vs_garbage_prices_after_cut_plus_4d": diffs["garbage_prices"]}
    return out


def main():
    res = {}
    res["L_A4"] = l_trunc(L.match_controls)
    print(res["L_A4"], flush=True)
    res["L_v0_positive_control"] = l_trunc(L.match_placebo_v0)
    print(res["L_v0_positive_control"], flush=True)
    res["G"] = g_trunc()
    print(res["G"], flush=True)
    st, pxd, s0 = make_small()
    res["W"] = w_trunc(st, pxd, s0)
    print(res["W"], flush=True)
    res["E2E"] = e2e(st, pxd, s0)
    print(json.dumps(res["E2E"], indent=1), flush=True)
    with open(os.path.join(HERE, "verify_loggers_amend_trunc.json"), "w") as f:
        json.dump(res, f, indent=1, default=str)
    shutil.rmtree(SCR, ignore_errors=True)


if __name__ == "__main__":
    main()
