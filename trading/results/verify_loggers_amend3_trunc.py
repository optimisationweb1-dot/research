"""verify_loggers_amend3: look-ahead / truncation checks on the A9r3 code (REAL family evaluate).
A  look of day 120: full world vs world with every logger record at/after the cutoff DELETED and prices after
   cutoff + horizon replaced by an independent random walk -> every primary statistic must be identical.
C  replication window (cutoff T0+240, start T0+120): same comparison at T0+240.
B  row level (GEX regime frames fr4 / fr1, incl. the new A9.16 day-of-week column): records and prices after
   tau = T0 + 90 d scrambled -> every row decided before tau identical in all decision columns, outcomes identical
   where the outcome window ends before tau. Touch events compared as sorted multisets per (t, bucket, typ, kind).
P  positive control: a gamma sign that peeks 24 h ahead must change rows before tau (shows B can fail).
GEX worlds from the own generator (verify_loggers_amend3_lib); W / L worlds from the second verifier's generators
(read-only import).  -> results/verify_loggers_amend3_trunc.json"""
import json, os, sys
import numpy as np, pandas as pd
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import verify_loggers_amend3_lib as A  # noqa: E402
import verify_loggers_amend2_r2_null as N2  # noqa: E402  (W / L world generators, read-only)
import verify_loggers_amend2_r2_trunc as T2  # noqa: E402  (scramble / cut helpers, read-only)

V, C, G = A.V, A.C, A.G
DAY = pd.Timedelta(days=1)


def ev(fam, world, prices, cutoff=None, start=None):
    return T2.ev(fam, world, prices, cutoff, start)


def stats(r):
    out = {}
    for t in r["tests"]:
        out[t["id"]] = [t["verdict"], t.get("n")] + [(t.get(p) or {}).get(k) for p in ("full", "exp", "conf")
                                                     for k in ("est", "t_day", "t_week", "p", "p_floor", "n", "sd")]
    return out


def gex_rows(ra, rb, tau):
    out = {}
    for nm, hz in (("fr4", pd.Timedelta(hours=4)), ("fr1", pd.Timedelta(hours=1))):
        a, b = ra["tables"][nm], rb["tables"][nm]
        a, b = a[pd.DatetimeIndex(a.t) < tau].reset_index(drop=True), b[pd.DatetimeIndex(b.t) < tau].reset_index(drop=True)
        dec = [c for c in ("net", "neg", "rv_b", "rv_b24", "rv_b7d", "below7", "zneg", "slot", "dow", "open") if c in a]
        bad = 0
        if len(a) != len(b) or not (a.t.values == b.t.values).all():
            bad = -1
        else:
            for c in dec:
                x, y = a[c].to_numpy(float), b[c].to_numpy(float)
                bad += int((~((x == y) | (np.isnan(x) & np.isnan(y)))).sum())
            early = pd.DatetimeIndex(a.t) < tau - hz
            x, y = a.loc[early, "rv_f"].to_numpy(float), b.loc[early, "rv_f"].to_numpy(float)
            bad_y = int((~((x == y) | (np.isnan(x) & np.isnan(y)))).sum())
        out[nm] = {"rows": int(len(a)), "decision_cols": dec, "bad_decision_cells": bad,
                   "bad_outcome_cells": bad_y if bad >= 0 else None}
    ta, tb = ra["tables"]["touches"], rb["tables"]["touches"]
    hz = pd.Timedelta(hours=4, minutes=10)
    ka = ta[pd.DatetimeIndex(ta.t) < tau - hz]
    kb = tb[pd.DatetimeIndex(tb.t) < tau - hz]
    key = ["t", "bucket", "typ", "kind"]
    cols = ["k", "d", "level", "y15m", "y1h", "y4h", "rev"]
    sa = ka.sort_values(key + ["level", "k"]).reset_index(drop=True)[key + cols]
    sb = kb.sort_values(key + ["level", "k"]).reset_index(drop=True)[key + cols]
    same = len(sa) == len(sb) and all(((sa[c] == sb[c]) | (sa[c].isna() & sb[c].isna())).all() for c in key + cols)
    out["touches"] = {"rows_a": int(len(sa)), "rows_b": int(len(sb)), "identical_multiset": bool(same)}
    return out


def main():
    res = {}
    cases = [("gex", ("wkend", "round", "BTC"), "2024-03-10"), ("gex", ("usday", "hilo7", "ETH"), "2025-01-20"),
             ("gex", ("mechzg", "maxpain", "BTC"), "2023-09-01"), ("hl", ("wmom", "BTC+ETH+SOL"), "2024-06-01"),
             ("liq", ("brk", "ADA+AVAX+LINK"), "2023-06-20"), ("liq", ("pdl", "BTC+ETH+SOL"), "2025-02-01")]
    for fam, spec, t0s in cases:
        t0 = pd.Timestamp(t0s, tz="UTC")
        if fam == "gex":
            gm, lm, src = spec
            sc = 1.0 if src == "BTC" else 20.0
            world = A.g_world(gm, lm, (src, sc), t0, 364, 1)
            prices = V.AliasPrices({"BTC": (src, sc)}, t0 - 45 * DAY, t0 + 371 * DAY)
        else:
            world, alias = N2.world_of(fam, spec[0], spec[1], t0)
            prices = V.AliasPrices({k: (v, 1.0) for k, v in alias.items()}, t0 - 45 * DAY, t0 + 371 * DAY)
        T0 = pd.Timestamp(V.first_record(fam, world))
        key = f"{fam}:{'/'.join(spec)}:{t0s}"
        out = {}
        for nm, cut, start, sd in (("A_look120", T0 + 120 * DAY, None, 11), ("C_rep120_240", T0 + 240 * DAY, T0 + 120 * DAY, 12)):
            ra = ev(fam, world, prices, cut, start)
            rb = ev(fam, T2.cut_world(fam, world, cut, sd, drop=True), T2.scramble_prices(prices, cut + T2.HZ[fam], sd), cut, start)
            a, b = stats(ra), stats(rb)
            diffs = [f"{k}[{i}]" for k in a for i, (x, y) in enumerate(zip(a[k], b[k]))
                     if not (x == y or (isinstance(x, float) and isinstance(y, float) and np.isnan(x) and np.isnan(y)))]
            out[nm] = {"n_diffs": len(diffs), "diffs": diffs[:5], "verdicts": {k: v[0] for k, v in a.items()}}
        if fam == "gex":
            tau = T0 + 90 * DAY
            ra = ev(fam, world, prices, T0 + 150 * DAY)
            rb = ev(fam, T2.cut_world(fam, world, tau, 13, drop=False), T2.scramble_prices(prices, tau, 13), T0 + 150 * DAY)
            out["B_rows_tau90"] = gex_rows(ra, rb, tau)
        res[key] = out
        print(key, json.dumps(out, default=str), flush=True)
    # P: positive control (look-ahead gamma: sign of the NEXT 24h return)
    t0 = pd.Timestamp("2024-03-10", tz="UTC")
    world = A.g_world("wkend", "round", ("BTC", 1.0), t0, 364, 1)
    prices = V.AliasPrices({"BTC": ("BTC", 1.0)}, t0 - 45 * DAY, t0 + 371 * DAY)
    T0 = world.index[0]
    tau = T0 + 90 * DAY
    sp = T2.scramble_prices(prices, tau, 14)
    b = (pd.DatetimeIndex(world.index) + pd.Timedelta(minutes=5)).floor("5min")

    def cheat(pr):
        cl = pr.frames["BTC"]["close"]
        f = np.log(cl.shift(-288) / cl).reindex(b).to_numpy()
        w = world.copy()
        w["deribit_BTC.all.net"] = np.where(f < 0, -3e7, 3e7)
        return w
    ra = ev("gex", cheat(prices), prices, T0 + 150 * DAY)
    rb = ev("gex", cheat(sp), sp, T0 + 150 * DAY)
    res["P_positive_control_lookahead_gamma"] = gex_rows(ra, rb, tau)
    print("P", res["P_positive_control_lookahead_gamma"], flush=True)
    json.dump(res, open(os.path.join(HERE, "verify_loggers_amend3_trunc.json"), "w"), indent=1, default=str)


if __name__ == "__main__":
    main()
