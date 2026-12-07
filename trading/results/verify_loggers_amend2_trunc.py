#!/usr/bin/env python3
"""Second verifier of A9: truncation (look-ahead) tests of every selection step, on the verifier's own nulls.
Anything attached to an observation at time t must be identical whether the data END right after t or continue.
  L  cascade events + A4 controls (models brk, wick), A9.3 strata (move_strata), positive control match_placebo_v0
  G  touch_events (real + placebo, after dedup) for level models 'extreme' and 'zgma'; regime_frame neg, zneg, rv_b,
     rv_b24 and the A9.7 column below7
  W  classify_asof codes, signal_panel zF / zN / n_w / past, find_events on the e2e generator's hl folder
Output: results/verify_loggers_amend2_trunc.json        cd trading && nice -n 15 python3 results/verify_loggers_amend2_trunc.py
"""
import json
import os
import shutil
import sys

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import verify_loggers_amend2_lib as X  # noqa: E402
import verify_loggers_amend2_e2e as E  # noqa: E402

from live.analysis import common as C  # noqa: E402
from live.analysis import gex_eval as G  # noqa: E402
from live.analysis import liq_eval as L  # noqa: E402
from live.analysis import whales_eval as W  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))


def l_trunc(model, matcher, n_cuts=12):
    t0 = pd.Timestamp("2025-02-03", tz="UTC")
    tr = ("BTC", "ETH", "SOL")
    bars, cov, px, _t0, _t1, _d = X.l_world(tr, t0, 120, model, 3)
    n = len(cov)
    full = L.cascade_table(bars, cov, px, list(tr), matcher=matcher)
    strata_full = {c: L.move_strata(px[c]["close"].to_numpy(float), px[c].index, cov) for c in tr}
    fails, checked, strata_bad = [], 0, 0
    for cut in np.linspace(int(n * 0.25), int(n * 0.97), n_cuts).astype(int):
        pxt = {c: p.copy() for c, p in px.items()}
        for c in tr:
            pxt[c].iloc[cut + 1:] = np.nan
        bt = {k: np.where(np.arange(n) <= cut, v, 0.0) for k, v in bars.items()}
        ct = cov & (np.arange(n) <= cut)
        tt = L.cascade_table(bt, ct, pxt, list(tr), matcher=matcher)
        a = full[full["k"] <= cut][["base", "k", "d", "controls"]].reset_index(drop=True)
        b = tt[tt["k"] <= cut][["base", "k", "d", "controls"]].reset_index(drop=True) if len(tt) else a.iloc[:0]
        same = len(a) == len(b) and (a[["base", "k", "d"]].values == b[["base", "k", "d"]].values).all()
        diff = int(sum(list(x) != list(y) for x, y in zip(a["controls"], b["controls"]))) if same else -1
        for c in tr:
            st = L.move_strata(pxt[c]["close"].to_numpy(float), pxt[c].index, ct)
            strata_bad += int((st[:cut + 1] != strata_full[c][:cut + 1]).sum())
        checked += len(a)
        if not same or diff:
            fails.append({"cut": int(cut), "events_full": len(a), "events_cut": len(b), "same_events": bool(same),
                          "events_with_other_controls": diff})
    return {"model": model, "matcher": matcher.__name__, "cuts": n_cuts, "events_checked": checked,
            "failed_cuts": len(fails), "strata_bars_differing": strata_bad, "fails": fails[:3]}


def g_trunc(model, n_cuts=8):
    t0 = pd.Timestamp("2024-10-07", tz="UTC")
    df, p, _cut = X.gex_frame(t0, 120, model, 5, levels=True)
    if model == "zgma":
        df["deribit_BTC.all.net"] = X.gamma_sign("mech7", df.index, p, np.random.default_rng(1)) * 1e7
    px = X._gpx(p, df)
    full = G.touch_events(df, px, "deribit_BTC", G.TYPES)
    frf = {hz: G.regime_frame(df, px, "deribit_BTC.all.net", hz) for hz in (12, 48)}
    keys = ["k", "kind", "bucket", "typ", "d", "level"]
    fails, checked = [], 0
    for frac in np.linspace(0.2, 0.97, n_cuts):
        cut_t = df.index[0] + (df.index[-1] - df.index[0]) * frac
        dft = df[df.index < cut_t]
        pt = px.copy()
        pt[pt.index >= cut_t.floor("5min")] = np.nan                 # no bar that opens at or after the cut
        tt = G.touch_events(dft, pt, "deribit_BTC", G.TYPES)
        kc = int(np.searchsorted(C.ns(px.index), C.ns(pd.DatetimeIndex([cut_t]))[0], side="right") - 1)
        a = full[full["k"] < kc - 1].sort_values(keys, kind="mergesort")[keys].reset_index(drop=True)
        b = tt[tt["k"] < kc - 1].sort_values(keys, kind="mergesort")[keys].reset_index(drop=True)
        ok = a.shape == b.shape and np.allclose(a[["k", "d", "level"]].to_numpy(float), b[["k", "d", "level"]].to_numpy(float)) \
            and (a[["kind", "bucket", "typ"]].values == b[["kind", "bucket", "typ"]].values).all()
        ok_fr = True
        for hz in (12, 48):
            frt = G.regime_frame(dft, pt, "deribit_BTC.all.net", hz)
            cols = ["neg", "zneg", "rv_b", "rv_b24", "below7", "open"]
            m1 = frf[hz]["t"] < cut_t - pd.Timedelta(minutes=10)
            m2 = frt["t"] < cut_t - pd.Timedelta(minutes=10)
            x, y = frf[hz].loc[m1, cols].to_numpy(float), frt.loc[m2, cols].to_numpy(float)
            ok_fr &= x.shape == y.shape and np.allclose(np.nan_to_num(x, nan=-9), np.nan_to_num(y, nan=-9))
        checked += len(a)
        if not (ok and ok_fr):
            fails.append({"cut": str(cut_t), "touches_full": len(a), "touches_cut": len(b), "touch_ok": bool(ok),
                          "regime_frame_ok": bool(ok_fr)})
    return {"model": model, "touches_checked": checked, "cuts": n_cuts, "failed_cuts": len(fails), "fails": fails[:3]}


def w_trunc():
    root = os.path.join(E.SCR, "wtrunc")
    shutil.rmtree(root, ignore_errors=True)
    s0 = pd.Timestamp("2024-06-03", tz="UTC")
    st, pxd = E.gen(root, s0, 11, 60, sparse=False)
    prices = C.Prices("dir:" + pxd)
    data, _ = W.load(os.path.join(st, "hl"), C.PRIMARY_COINS)
    asof_f = W.classify_asof(data)
    pops_f = W.populations_asof(data, asof_f)
    px = {c: prices.get(c, data["ts"][0] - pd.Timedelta(days=4), data["ts"][-1] + pd.Timedelta(hours=73))
          for c in C.PRIMARY_COINS}
    pan_f = W.signal_panel(data, px, pops_f["P"], C.PRIMARY_COINS, 24)
    pan4_f = W.signal_panel(data, px, pops_f["P"], C.PRIMARY_COINS, 4)
    ev_f = W.find_events(data, px, pops_f["P"], C.PRIMARY_COINS)
    out = {"cuts": 0, "failed": [], "panel_rows": int(len(pan_f)), "events": int(len(ev_f))}
    for frac in (0.25, 0.45, 0.65, 0.85, 0.97):
        cut = s0 + pd.Timedelta(days=60 * frac, hours=5, minutes=7)
        dt, _ = W.load(os.path.join(st, "hl"), C.PRIMARY_COINS, cutoff=cut)
        asof_t = W.classify_asof(dt)
        nd = len(asof_t[0])
        same_codes = bool((asof_f[1][:nd] == asof_t[1]).all())
        pops_t = W.populations_asof(dt, asof_t)
        pxt = {c: q.copy() for c, q in px.items()}
        for c in pxt:
            pxt[c][pxt[c].index >= cut.floor("5min")] = np.nan
        ok_pan = True
        for gh, pf in ((24, pan_f), (4, pan4_f)):
            pt = W.signal_panel(dt, pxt, pops_t["P"], C.PRIMARY_COINS, gh)
            cols = ["zF", "zN", "n_w", "past"]
            a = pf[pf["t"] < cut - pd.Timedelta(minutes=2)].sort_values(["coin", "t"])[cols].to_numpy(float)
            b = pt[pt["t"] < cut - pd.Timedelta(minutes=2)].sort_values(["coin", "t"])[cols].to_numpy(float)
            ok_pan &= a.shape == b.shape and np.allclose(np.nan_to_num(a, nan=-9), np.nan_to_num(b, nan=-9))
        ev_t = W.find_events(dt, pxt, pops_t["P"], C.PRIMARY_COINS)

        def key(e):
            return e[e["t"] < cut - pd.Timedelta(minutes=5)][["coin", "k", "d", "wallet"]].values.tolist() if len(e) else []
        same_ev = key(ev_f) == key(ev_t)
        out["cuts"] += 1
        if not (same_codes and ok_pan and same_ev):
            out["failed"].append({"cut": str(cut), "codes": same_codes, "panel": bool(ok_pan), "events": same_ev})
    shutil.rmtree(root, ignore_errors=True)
    return out


def main():
    res = {}
    for model in ("brk", "wick"):
        res[f"L_A4_{model}"] = l_trunc(model, L.match_controls)
        print(res[f"L_A4_{model}"], flush=True)
    res["L_v0_positive_control"] = l_trunc("brk", L.match_placebo_v0, n_cuts=6)
    print(res["L_v0_positive_control"], flush=True)
    for model in ("extreme", "zgma"):
        res[f"G_{model}"] = g_trunc(model)
        print(res[f"G_{model}"], flush=True)
    res["W"] = w_trunc()
    print(res["W"], flush=True)
    with open(os.path.join(HERE, "verify_loggers_amend2_trunc.json"), "w") as f:
        json.dump(res, f, indent=1, default=str)


if __name__ == "__main__":
    main()
