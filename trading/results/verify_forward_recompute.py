"""verify_forward step 2: independent recomputation of the forward trades of P1, P2, P3.

Code paths (none of them uses strategies.forward_* or bt.engine):
  P1  signal: live.tsmom_bot.signal_from_candles (the live bot's own function) on daily bars built by
      verify_forward_lib.bars(); fills: verify_forward_lib.sim_bars (own state machine).
      Second path: strategies.trend_momentum.tsmom signal frame -> strategies.audit_bt.simulate.
  P2  signal + paper book: live.crowd_bot.signals / process_symbol (the paper bot's own functions) on
      Binance 4h bars and the archive long/short ratio (own stamp-convention detection, harm and raw).
  P3  own re-implementation of squeeze-follow (ATR14, 1-bar move, 30d z of dlog OI) + sim_bars.
      Second path: strategies.oi_flow.squeeze signal frame on the verifier's own frame -> audit_bt.simulate.

    python3 results/verify_forward_recompute.py [P1] [P2] [P3]

Writes full trade lists to the scratch dir (VF_OUT, default /tmp/.../vf) and the comparison with
results/forward_trades_P*.csv to results/verify_forward_recompute_<P>.json.
"""
import json
import math
import os
import sys

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import verify_forward_lib as L   # noqa: E402

OUT = os.environ.get("VF_OUT", "/tmp/claude-0/s/914018208470/scratchpad/vf")
os.makedirs(OUT, exist_ok=True)
FWD_MS = L.FWD_START.value // 10 ** 6


def cut(B, end_ms):
    m = B["t"] < end_ms
    return {k: v[m] for k, v in B.items()}


def engine_style(tr):
    if len(tr) == 0:
        return {"n": 0}
    R = tr["R"].to_numpy(float)
    return {"n": int(len(R)), "avg_R": round(float(R.mean()), 3), "sum_R": round(float(R.sum()), 1)}


def compare(mine, theirs_csv, universe=None, tol=5e-4):
    th = pd.read_csv(os.path.join(L.HERE, theirs_csv))
    if universe:
        th = th[th["universe"] == universe]
    th = th.copy()
    th["t_entry"] = pd.to_datetime(th["t_entry"], utc=True)
    th["t_exit"] = pd.to_datetime(th["t_exit"], utc=True)
    a = mine[mine["t_entry"] >= L.FWD_START].copy()
    m = a.merge(th, on=["symbol", "t_entry"], how="outer", suffixes=("_v", "_f"), indicator=True)
    both = m[m["_merge"] == "both"]
    dR = (both["R_v"] - both["R_f"]).abs()
    out = {"n_verifier": int(len(a)), "n_forward_test": int(len(th)), "matched_symbol_entry": int(len(both)),
           "only_verifier": m[m["_merge"] == "left_only"][["symbol", "t_entry"]].astype(str).values.tolist(),
           "only_forward_test": m[m["_merge"] == "right_only"][["symbol", "t_entry"]].astype(str).values.tolist(),
           "dir_mismatch": int((both["dir_v"] != both["dir_f"]).sum()),
           "t_exit_mismatch": int((both["t_exit_v"] != both["t_exit_f"]).sum()),
           "reason_mismatch": int((both["reason_v"].replace({"time": "T", "exit_signal": "T"})
                                   != both["reason_f"].replace({"time": "T", "exit_signal": "T"})).sum()),
           "max_abs_dR": round(float(dR.max()), 6) if len(dR) else None,
           "n_abs_dR_gt_tol": int((dR > tol).sum()),
           "sum_R_verifier": round(float(a["R"].sum()), 4), "sum_R_forward_test": round(float(th["R"].sum()), 4),
           "avg_R_verifier": round(float(a["R"].mean()), 4) if len(a) else None,
           "avg_R_forward_test": round(float(th["R"].mean()), 4) if len(th) else None}
    return out


# ================================================================ P1

def p1_signals(B):
    """z and stop distance for every closed daily bar from the LIVE BOT's signal function."""
    from live.tsmom_bot import signal_from_candles
    n = len(B["t"])
    z = np.full(n, np.nan)
    dist = np.full(n, np.nan)
    rows = [[int(B["t"][i]), B["o"][i], B["h"][i], B["l"][i], B["c"][i], 0.0] for i in range(n)]
    for i in range(n):
        s = signal_from_candles(rows[max(0, i - 149):i + 1])          # the bot fetches limit=150
        if s is not None:
            z[i], dist[i] = s["z"], s["stop_dist"]
    return z, dist


def p1_run(B, z, dist, costs=(L.TAKER, L.MAKER, L.SLIP), sym="", mode="tsmom", z0=0.5, on_from=None):
    c = B["c"]
    if mode == "tsmom":
        sig = lambda i: 0 if z[i] != z[i] else (1 if z[i] > z0 else -1 if z[i] < -z0 else 0)
        ex = lambda i, pos: (i - pos["k0"] + 1 >= 60) or (pos["d"] > 0 and z[i] < 0) or (pos["d"] < 0 and z[i] > 0)
    else:   # always_short / always_long from the last pre-window bar on: stop or 60 days only
        d = -1 if mode == "always_short" else 1
        sig = lambda i: d if (B["t"][i] >= on_from and dist[i] == dist[i]) else 0
        ex = lambda i, pos: (i - pos["k0"] + 1 >= 60)
    stop = lambda i, s: c[i] * (1 - (1 if s > 0 else -1) * dist[i])
    return L.sim_bars(B, sig, stop, None, ex, None, costs, sym)


def run_P1():
    res = {}
    full, trunc, harsh = [], [], []
    for s in L.ALL20:
        B = L.bars(s, "1d")
        z, dist = p1_signals(B)
        full.append(p1_run(B, z, dist, sym=s))
        harsh.append(p1_run(B, z, dist, costs=L.HARSH, sym=s))
        Bt = cut(B, FWD_MS)
        trunc.append(p1_run(Bt, z[:len(Bt["t"])], dist[:len(Bt["t"])], sym=s))
    full, trunc, harsh = (pd.concat(x, ignore_index=True) for x in (full, trunc, harsh))
    full.to_parquet(os.path.join(OUT, "P1_base.parquet"))
    harsh.to_parquet(os.path.join(OUT, "P1_harsh.parquet"))
    tm = trunc[trunc["symbol"].isin(L.MAIN)]
    res["sept_reproduction_main10"] = {"IS": engine_style(tm[tm["t_entry"] < L.IS_END]),
                                       "OOS": engine_style(tm[tm["t_entry"] >= L.IS_END]),
                                       "sept_json": {"IS": [245, 0.588], "OOS": [203, 0.36]}}
    res["sept_reproduction_all20_OOS"] = engine_style(trunc[trunc["t_entry"] >= L.IS_END])
    res["vs_forward_trades_P1"] = compare(full, "forward_trades_P1.csv")
    f = full[full["t_entry"] >= L.FWD_START]
    res["fwd"] = {"all20": L.stats(f), "main": L.stats(f[f["symbol"].isin(L.MAIN)]),
                  "holdout": L.stats(f[f["symbol"].isin(L.HOLD)])}
    # ---- second path: strategy signal frame -> audit_bt (independent backtester, not bt.engine)
    import strategies.trend_momentum as tm_mod
    from strategies import audit_bt
    from bt.data import load
    ab = []
    for s in L.ALL20:
        df = load(s, "1d")
        sg = tm_mod.tsmom(df, K=72, z0=0.5)
        t = audit_bt.simulate(df, sg, audit_bt.BASE, getattr(tm_mod.tsmom, "MAX_HOLD", None), None, s)
        if len(t):
            ab.append(t)
    ab = pd.concat(ab, ignore_index=True)
    ab.to_parquet(os.path.join(OUT, "P1_auditbt.parquet"))
    res["audit_bt_vs_forward_trades_P1"] = compare(ab, "forward_trades_P1.csv")
    return res


# ================================================================ P2

def p2_symbol(sym, variant, end_ms=None):
    from live import crowd_bot as cb
    B = L.bars(sym, "4h")
    if end_ms:
        B = cut(B, end_ms)
    ts, v = L.metrics_series(sym, "count_long_short_ratio", variant)
    t = B["t"]
    x = np.array([cb.ratio_at(ts, v, int(ti) + cb.BAR_MS) for ti in t])        # the bot's own as-of rule
    sig, stop, tgt = cb.signals(B["o"], B["h"], B["l"], B["c"], x)
    st = {"equity": 1000.0, "positions": {}, "pending": {}, "last_bar": {}}
    rows, msgs = [], []
    base = sym[:-4]
    cb.process_symbol(st, base, t, B["o"], B["h"], B["l"], B["c"], sig, stop, tgt, -1, None, 0.25, msgs, trades=rows)
    out = []
    for r in rows:
        t_exit = r["t_exit_bar"] + (cb.BAR_MS if r["reason"] == "time" else 0)
        out.append({"symbol": sym, "dir": r["dir"], "t_entry": r["t_entry"], "t_exit": t_exit, "entry": r["entry"],
                    "exit": r["exit"], "reason": r["reason"], "R": r["R"]})
    p = st["positions"].get(base)
    if p:                                         # still open at the data end: engine-style 'end' mark
        c = B["c"][-1]
        R = (p["dir"] * (c - p["entry"]) - p["entry"] * cb.TAKER - c * cb.TAKER) / abs(p["entry"] - p["stop"])
        out.append({"symbol": sym, "dir": p["dir"], "t_entry": p["t0"], "t_exit": int(t[-1]), "entry": p["entry"],
                    "exit": c, "reason": "end", "R": R})
    tr = pd.DataFrame(out)
    for k in ("t_entry", "t_exit"):
        tr[k] = pd.to_datetime(tr[k], unit="ms", utc=True)
    return tr


def run_P2():
    res = {}
    for variant in ("harm", "raw"):
        full = pd.concat([p2_symbol(s, variant) for s in L.ALL20], ignore_index=True)
        full.to_parquet(os.path.join(OUT, f"P2_{variant}_base.parquet"))
        trunc = pd.concat([p2_symbol(s, variant, FWD_MS) for s in L.MAIN], ignore_index=True)
        res[variant] = {"sept_reproduction_main10": {"IS": engine_style(trunc[trunc["t_entry"] < L.IS_END]),
                                                     "OOS": engine_style(trunc[trunc["t_entry"] >= L.IS_END]),
                                                     "sept_json": {"IS": [714, 0.122], "OOS": [1272, 0.083]}}}
        f = full[full["t_entry"] >= L.FWD_START]
        res[variant]["fwd"] = {"main": L.stats(f[f["symbol"].isin(L.MAIN)]), "holdout": L.stats(f[f["symbol"].isin(L.HOLD)])}
        if variant == "harm":
            res[variant]["vs_forward_trades_P2_main"] = compare(full[full["symbol"].isin(L.MAIN)], "forward_trades_P2.csv", "main")
            res[variant]["vs_forward_trades_P2_holdout"] = compare(full[full["symbol"].isin(L.HOLD)], "forward_trades_P2.csv", "holdout")
    return res


# ================================================================ P3

def p3_frame(sym, variant):
    """Own squeeze-follow re-implementation: signal (+1/-1/0), stop, target per 1h bar."""
    B = L.bars(sym, "1h")
    ts, v = L.metrics_series(sym, "sum_open_interest", variant)
    oi = L.asof(ts, v, B["t"] + L.MS["1h"])
    with np.errstate(divide="ignore", invalid="ignore"):
        lo = np.log(np.where(oi > 0, oi, np.nan))
    d = pd.Series(lo).diff(1)
    w = 720                                                    # 30 days of 1h bars
    z = ((d - d.rolling(w, min_periods=w // 2).mean()) / d.rolling(w, min_periods=w // 2).std()).to_numpy()
    A = L.atr14(B["h"], B["l"], B["c"])
    c = B["c"]
    mv = np.r_[np.nan, (c[1:] - c[:-1])] / A
    with np.errstate(invalid="ignore"):
        up = (z <= -1.5) & (mv >= 2.0)
        dn = (z <= -1.5) & (mv <= -2.0)
    up1 = up & ~np.r_[False, up[:-1]]
    dn1 = dn & ~np.r_[False, dn[:-1]]
    dn1 &= ~up1
    sig = np.where(up1, 1.0, np.where(dn1, -1.0, 0.0))          # follow: long after up-move, short after down-move
    stop = np.where(up1, c - 2.0 * A, np.where(dn1, c + 2.0 * A, np.nan))
    tgt = np.where(up1, c + 1.5 * 2.0 * A, np.where(dn1, c - 1.5 * 2.0 * A, np.nan))
    return B, sig, stop, tgt, oi


def run_P3():
    res = {}
    for variant in ("harm", "raw"):
        full, trunc, harsh = [], [], []
        for s in L.ALL20:
            B, sig, stop, tgt, _ = p3_frame(s, variant)
            full.append(L.sim_bars(B, sig, stop, tgt, None, 24, symbol=s))
            harsh.append(L.sim_bars(B, sig, stop, tgt, None, 24, costs=L.HARSH, symbol=s))
            if s in L.MAIN:
                Bt = cut(B, FWD_MS)
                n = len(Bt["t"])
                trunc.append(L.sim_bars(Bt, sig[:n], stop[:n], tgt[:n], None, 24, symbol=s))
        full, trunc, harsh = (pd.concat(x, ignore_index=True) for x in (full, trunc, harsh))
        full.to_parquet(os.path.join(OUT, f"P3_{variant}_base.parquet"))
        harsh.to_parquet(os.path.join(OUT, f"P3_{variant}_harsh.parquet"))
        res[variant] = {"sept_reproduction_main10": {"IS": engine_style(trunc[trunc["t_entry"] < L.IS_END]),
                                                     "OOS": engine_style(trunc[trunc["t_entry"] >= L.IS_END]),
                                                     "sept_json": {"IS": [213, 0.171], "OOS": [407, 0.089]}}}
        f = full[full["t_entry"] >= L.FWD_START]
        res[variant]["fwd"] = {"main": L.stats(f[f["symbol"].isin(L.MAIN)]), "holdout": L.stats(f[f["symbol"].isin(L.HOLD)])}
        if variant == "harm":
            res[variant]["vs_forward_trades_P3_main"] = compare(full[full["symbol"].isin(L.MAIN)], "forward_trades_P3.csv", "main")
            res[variant]["vs_forward_trades_P3_holdout"] = compare(full[full["symbol"].isin(L.HOLD)], "forward_trades_P3.csv", "holdout")
    # ---- second path: strategies.oi_flow.squeeze signals on the verifier's frame -> audit_bt
    import strategies.oi_flow as of
    from strategies import audit_bt
    ab = []
    for s in L.ALL20:
        B, _, _, _, oi = p3_frame(s, "harm")
        df = pd.DataFrame({"open": B["o"], "high": B["h"], "low": B["l"], "close": B["c"], "oi": oi},
                          index=pd.to_datetime(B["t"], unit="ms", utc=True))
        sg = of.squeeze(df, k_hours=1, move_atr=2.0, mode="follow")
        t = audit_bt.simulate(df, sg, audit_bt.BASE, of.squeeze.MAX_HOLD, None, s)
        if len(t):
            ab.append(t)
    ab = pd.concat(ab, ignore_index=True)
    ab.to_parquet(os.path.join(OUT, "P3_auditbt.parquet"))
    res["audit_bt_vs_forward_trades_P3_main"] = compare(ab[ab["symbol"].isin(L.MAIN)], "forward_trades_P3.csv", "main")
    res["audit_bt_vs_forward_trades_P3_holdout"] = compare(ab[ab["symbol"].isin(L.HOLD)], "forward_trades_P3.csv", "holdout")
    return res


if __name__ == "__main__":
    parts = sys.argv[1:] or ["P1", "P2", "P3"]
    for p in parts:
        r = {"P1": run_P1, "P2": run_P2, "P3": run_P3}[p]()
        with open(os.path.join(L.HERE, f"verify_forward_recompute_{p}.json"), "w") as f:
            json.dump(r, f, indent=1, default=str)
        print(p, json.dumps(r, indent=1, default=str))
