"""Look-ahead / truncation checks of the third verifier (verify_loggers_amend2_r2), REAL evaluate code.

A. Physical truncation at a look: evaluate(cutoff=T0+120 d) on the full world vs on a world whose logger records at or
   after the cutoff are DELETED and whose prices after cutoff + horizon are replaced by an independent random walk.
   Every primary statistic (est, t_day, t_week, p, p_floor, n, verdict) must be identical.
B. Every selection step: logger records and prices after tau = T0 + 90 d are scrambled (records randomised, prices a
   different random walk). The family tables returned by evaluate (no cutoff; G: fr4/fr1/touches, W: panel24,
   L: cascades incl. the matched control lists) must be identical for rows decided before tau (signals, classes,
   z-scores, controls, levels) and outcomes must be identical where the outcome window ends before tau.
C. Replication window: evaluate(cutoff=T0+240, start=T0+120) on the full world vs with records at/after T0+240 deleted
   and prices after T0+240+horizon scrambled -> identical.
D. Positive control: the same comparison with a deliberately look-ahead signal (records after the cutoff KEPT for
   the cheat) must differ - shows the checks can fail.
    cd trading && OPENBLAS_NUM_THREADS=1 nice -n 15 python3 results/verify_loggers_amend2_r2_trunc.py
"""
import json
import os
import sys

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import verify_loggers_amend2_r2_lib as V  # noqa: E402

C, G, W, L = V.C, V.G, V.W, V.L
DAY = pd.Timedelta(days=1)
HZ = {"gex": pd.Timedelta(hours=5), "hl": pd.Timedelta(hours=25), "liq": pd.Timedelta(hours=5)}


def scramble_prices(prices, after, seed):
    rng = np.random.default_rng(seed)
    out = V.AliasPrices({}, after, after)
    out.frames = {}
    for k, p in prices.frames.items():
        p = p.copy()
        m = np.asarray(p.index > after)
        if m.any():
            walk = np.exp(np.cumsum(rng.normal(0, 0.004, m.sum())))
            for col in ("open", "high", "low", "close"):
                base = p[col].to_numpy(float)
                last = base[~m][-1] if (~m).any() else base[0]
                p.loc[m, col] = last * walk * (1 + (0.002 if col == "high" else -0.002 if col == "low" else 0))
        out.frames[k] = p
    out.used = prices.used
    return out


def cut_world(fam, world, when, seed, drop=True):
    """drop=True: delete records at/after `when`; False: randomise them."""
    rng = np.random.default_rng(seed)
    if fam == "gex":
        if drop:
            return world[world.index < when]
        w = world.copy()
        m = np.asarray(w.index >= when)
        w.loc[m, "deribit_BTC.all.net"] = rng.choice([-1.0, 1.0], m.sum()) * 3e7
        for col in w.columns:
            if col.endswith(("call_wall", "put_wall", "zero_gamma")):
                w.loc[m, col] = w.loc[m, col].to_numpy() * rng.uniform(0.95, 1.05, m.sum())
        return w
    if fam == "hl":
        d = dict(world)
        m = np.asarray(world["ts"] < when)
        if drop:
            for k in ("tracked", "npos", "gross", "net", "two", "av"):
                d[k] = world[k][m]
            d["szi"] = {c: v[m] for c, v in world["szi"].items()}
            d["val"] = {c: v[m] for c, v in world["val"].items()}
            d["ts"] = world["ts"][m]
            return d
        d["szi"] = {c: np.where(m[:, None], v, rng.normal(0, 50, v.shape)) for c, v in world["szi"].items()}
        return d
    if drop:
        return world[world["t"] < when].reset_index(drop=True)
    w = world.copy()
    m = np.asarray(w["t"] >= when)
    w.loc[m, "usd"] = rng.lognormal(10, 2, m.sum())
    return w


def stats_of(r):
    out = {}
    for t in r["tests"]:
        out[t["id"]] = [t["verdict"], t.get("n")] + [(t.get(p) or {}).get(k) for p in ("full", "exp", "conf")
                                                     for k in ("est", "t_day", "t_week", "p", "p_floor", "n")]
    return out


def same(a, b):
    diffs = []
    for k in a:
        for i, (x, y) in enumerate(zip(a[k], b.get(k, []))):
            if isinstance(x, float) and isinstance(y, float):
                if not (x == y or (np.isnan(x) and np.isnan(y))):
                    diffs.append(f"{k}[{i}] {x} != {y}")
            elif x != y:
                diffs.append(f"{k}[{i}] {x} != {y}")
    return diffs


def ev(fam, world, prices, cutoff=None, start=None):
    V.install(fam, world)
    if fam == "gex":
        return G.evaluate("x", prices, False, cutoff=cutoff, start=start)
    if fam == "hl":
        return W.evaluate("x", prices, None, False, cutoff=cutoff, start=start)
    return L.evaluate("x", prices, None, False, allow_network=False, cutoff=cutoff, start=start, placebo=True,
                      n_shuffle=200)


def table_rows(fam, r):
    tb = r["tables"]
    if fam == "gex":
        return {"fr4": (tb["fr4"], ["net", "rv_b", "rv_b24", "rv_b7d", "below7", "zneg", "slot", "open"], ["rv_f"],
                        pd.Timedelta(hours=4)),
                "fr1": (tb["fr1"], ["net", "rv_b", "rv_b24", "zneg", "open"], ["rv_f"], pd.Timedelta(hours=1)),
                "touches": (tb["touches"], ["k", "typ", "kind", "bucket", "d", "level"], ["y15m", "y1h", "y4h", "rev"],
                            pd.Timedelta(hours=4, minutes=10))}
    if fam == "hl":
        return {"panel24": (tb["panel24"], ["coin", "zF", "zN", "past", "n_w"], ["y"], pd.Timedelta(hours=24))}
    t = tb["cascades"].copy()
    if len(t):
        t["controls"] = t["controls"].map(lambda x: ",".join(map(str, x)))
    return {"cascades": (t, ["base", "k", "d", "usd", "z", "n_match", "controls"],
                         ["y15m", "y1h", "y4h", "y1h_plac", "y4h_plac"], pd.Timedelta(hours=4, minutes=5))}


def compare_tables(fam, ra, rb, tau):
    out = {}
    for name, (ta, cols, ycols, hz) in table_rows(fam, ra).items():
        tb = table_rows(fam, rb)[name][0]
        key = ["t"] + (["coin"] if "coin" in ta else []) + (["base", "k", "d"] if fam == "liq" else []) + \
            (["k", "typ", "kind", "bucket", "d"] if name == "touches" else [])
        key = list(dict.fromkeys(key))
        a = ta[pd.DatetimeIndex(ta["t"]) < tau].copy()
        b = tb[pd.DatetimeIndex(tb["t"]) < tau].copy()
        n_dec = len(a)
        m = a.merge(b, on=key, how="outer", suffixes=("_a", "_b"), indicator=True)
        missing = int((m["_merge"] != "both").sum())
        bad_dec, bad_y = 0, 0
        both = m[m["_merge"] == "both"]
        for c in cols:
            if c in key:
                continue
            x, y = both[c + "_a"], both[c + "_b"]
            eq = (x == y) | (pd.isna(x) & pd.isna(y))
            bad_dec += int((~eq).sum())
        early = both[pd.DatetimeIndex(both["t"]) < tau - hz]
        for c in ycols:
            if c + "_a" not in early:
                continue
            x, y = early[c + "_a"], early[c + "_b"]
            eq = (x == y) | (pd.isna(x) & pd.isna(y))
            bad_y += int((~eq).sum())
        out[name] = {"rows_before_tau": n_dec, "unmatched": missing, "bad_decision_cells": bad_dec,
                     "bad_outcome_cells": bad_y, "rows_outcome_checked": int(len(early))}
    return out


def main():
    res = {}
    cases = [("gex", "ema14/pivot", "BTC", "2024-03-10"), ("gex", "wkend/big5k", "BTC", "2025-01-20"),
             ("gex", "rv1d/volband", "ETH", "2023-09-01"),
             ("hl", "wmom", "BTC+ETH+SOL", "2024-03-10"), ("hl", "wrebal", "XRP+DOGE+BNB", "2025-01-20"),
             ("liq", "brk", "BTC+ETH+SOL", "2024-03-10"), ("liq", "pdl", "ADA+AVAX+LINK", "2025-01-20")]
    import verify_loggers_amend2_r2_null as N
    for fam, model, src, t0 in cases:
        t0 = pd.Timestamp(t0, tz="UTC")
        world, alias = N.world_of(fam, model, src, t0)
        T0 = pd.Timestamp(V.first_record(fam, world))
        al = {"BTC": (src, 1.0 if src == "BTC" else 20.0)} if fam == "gex" else {k: (v, 1.0) for k, v in alias.items()}
        prices = V.AliasPrices(al, t0 - 45 * DAY, t0 + 371 * DAY)
        key = f"{fam}:{model}:{src}:{t0:%Y-%m-%d}"
        out = {}
        # A. physical truncation at the look of day 120
        cut = T0 + 120 * DAY
        ra = ev(fam, world, prices, cutoff=cut)
        rb = ev(fam, cut_world(fam, world, cut, 1, drop=True), scramble_prices(prices, cut + HZ[fam], 1), cutoff=cut)
        out["A_look120"] = {"diffs": same(stats_of(ra), stats_of(rb)), "verdicts": {k: v[0] for k, v in stats_of(ra).items()}}
        # B. every selection step: scramble after tau, compare tables before tau
        tau = T0 + 90 * DAY
        ra = ev(fam, world, prices, cutoff=T0 + 150 * DAY)
        rb = ev(fam, cut_world(fam, world, tau, 2, drop=False), scramble_prices(prices, tau, 2), cutoff=T0 + 150 * DAY)
        out["B_tables_tau90"] = compare_tables(fam, ra, rb, tau)
        # C. replication window (cutoff 240, start 120)
        cut2 = T0 + 240 * DAY
        ra = ev(fam, world, prices, cutoff=cut2, start=cut)
        rb = ev(fam, cut_world(fam, world, cut2, 3, drop=True), scramble_prices(prices, cut2 + HZ[fam], 3),
                cutoff=cut2, start=cut)
        out["C_rep120_240"] = {"diffs": same(stats_of(ra), stats_of(rb)),
                               "verdicts": {k: v[0] for k, v in stats_of(ra).items()}}
        res[key] = out
        print(key, json.dumps({k: (v if k.startswith("B") else {"n_diffs": len(v["diffs"]), "first": v["diffs"][:2],
                                                                "verdicts": v["verdicts"]})
                               for k, v in out.items()}, default=str), flush=True)
    # D. positive control: a gamma signal that peeks 1 day ahead must break check B
    world, _ = N.world_of("gex", "mkvlong/pivot", "BTC", pd.Timestamp("2024-03-10", tz="UTC"))
    p = V.real_px("BTC")
    fut = np.log(p["close"].shift(-288) / p["close"])
    b = (pd.DatetimeIndex(world.index) + pd.Timedelta(minutes=5)).floor("5min")
    world["deribit_BTC.all.net"] = np.where(fut.reindex(b).to_numpy() < 0, -3e7, 3e7)
    prices = V.AliasPrices({"BTC": ("BTC", 1.0)}, world.index[0] - 45 * DAY, world.index[0] + 371 * DAY)
    T0 = world.index[0]
    tau = T0 + 90 * DAY
    # the cheat's records are rebuilt from the scrambled prices, i.e. records before tau change when prices after tau do
    sp = scramble_prices(prices, tau, 4)
    fut2 = np.log(sp.frames["BTC"]["close"].shift(-288) / sp.frames["BTC"]["close"])
    w2 = world.copy()
    w2["deribit_BTC.all.net"] = np.where(fut2.reindex(b).to_numpy() < 0, -3e7, 3e7)
    ra = ev("gex", world, prices, cutoff=T0 + 150 * DAY)
    rb = ev("gex", w2, sp, cutoff=T0 + 150 * DAY)
    res["D1_positive_control_signal"] = compare_tables("gex", ra, rb, tau)
    print("D1", res["D1_positive_control_signal"], flush=True)
    # D2. code-level positive control: the pre-A4 matcher (controls may lie AFTER the event) must break check B for L
    orig = L.match_controls
    L.match_controls = L.match_placebo_v0
    try:
        t0 = pd.Timestamp("2024-03-10", tz="UTC")
        world, alias = N.world_of("liq", "brk", "BTC+ETH+SOL", t0)
        prices = V.AliasPrices({k: (v, 1.0) for k, v in alias.items()}, t0 - 45 * DAY, t0 + 371 * DAY)
        T0 = pd.Timestamp(V.first_record("liq", world))
        tau = T0 + 90 * DAY
        ra = ev("liq", world, prices, cutoff=T0 + 150 * DAY)
        rb = ev("liq", cut_world("liq", world, tau, 5, drop=False), scramble_prices(prices, tau, 5), cutoff=T0 + 150 * DAY)
        res["D2_positive_control_old_matcher"] = compare_tables("liq", ra, rb, tau)
    finally:
        L.match_controls = orig
    print("D2", res["D2_positive_control_old_matcher"], flush=True)
    json.dump(res, open(os.path.join(HERE, "verify_loggers_amend2_r2_trunc.json"), "w"), indent=1, default=str)


if __name__ == "__main__":
    main()
