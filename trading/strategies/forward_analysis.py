"""Forward test, step 3: analysis of the primaries, skill-vs-regime tests, registry-level checks.

    python3 -m strategies.forward_analysis            # all parts (each candidate in its own process)
    python3 -m strategies.forward_analysis --part P1  # one part (P1 | P2 | P3 | registry | market | merge)

Needs the trades written by strategies.forward_run. Rules, statistics and placebo definitions are
the pre-registered ones (research/forward_prereg.md, sections 6-10). Nothing here changes a strategy:
placebo / always-short variants only re-time or re-sign the frozen signals and reuse the frozen
stop / target / exit rules through bt.engine.simulate.
"""
import argparse
import json
import math
import os
import subprocess
import sys

import numpy as np
import pandas as pd

from bt.features import atr
from strategies.forward_common import (ALL20, COST_SCENARIOS, FWD_START, HERE, HOLD, IS_END, MAIN, RESULTS, ROOT,
                                       funding_R, load, load_trades, simulate, stats, use_variant, week_block_bootstrap,
                                       week_key)

AN_DIR = os.path.join(ROOT, "forward", "analysis")
RISK_USD, EQUITY0 = 2.5, 1000.0                      # $1000 account, 0.25% risk -> 1R = $2.50
FUND_CUT = pd.Timestamp("2026-12-01", tz="UTC")
SEED, N_DRAWS = 20261207, 500
BASE = COST_SCENARIOS["base"]

CAND = {
    "P1": {"main": "trend_momentum_c_tsmom_1d__main__raw", "holdout": "trend_momentum_c_tsmom_1d__holdout__raw",
           "verdict_universe": "all20", "variant": "raw", "control": None},
    "P2": {"main": "funding_positioning_C_level_4h__main__harm", "holdout": "funding_positioning_C_level_4h__holdout__harm",
           "main_raw": "funding_positioning_C_level_4h__main__raw", "holdout_raw": "funding_positioning_C_level_4h__holdout__raw",
           "verdict_universe": "main", "variant": "harm", "control": "funding_positioning_R2ctlPrice_4h__main__harm"},
    "P3": {"main": "oi_flow_squeezefollow_1h__main__harm", "holdout": "oi_flow_squeezefollow_1h__holdout__harm",
           "main_raw": "oi_flow_squeezefollow_1h__main__raw", "holdout_raw": "oi_flow_squeezefollow_1h__holdout__raw",
           "verdict_universe": "main", "variant": "harm", "control": "oi_flow_impulsectl_1h__main__harm"},
}


def T(job, cost="base"):
    return load_trades(f"{job}__{cost}")


def _r(x, k=4):
    return None if x is None or (isinstance(x, float) and not math.isfinite(x)) else round(float(x), k)


def oos_fwd(tr):
    te = tr["t_entry"]
    return tr[(te >= IS_END) & (te < FWD_START)], tr[te >= FWD_START]


# ---------------------------------------------------------------- mark-to-market

_DAILY = {}


def daily_close(sym):
    if sym not in _DAILY:
        d = load(sym, "1d")
        s = d["close"].copy()
        s.index = s.index + pd.Timedelta(days=1)                 # stamp = close time
        _DAILY[sym] = s
    return _DAILY[sym]


def mtm(fwd):
    """Daily mark-to-market equity (in R) of the forward trades: 0 before entry, unrealized at each
    daily close while open (entry fee paid, exit fee accrued), engine R after the exit."""
    last = daily_close("BTCUSDT").index[-1]
    days = pd.date_range(FWD_START + pd.Timedelta(days=1), last, freq="1D")
    eq = np.zeros(len(days))
    for r in fwd.itertuples(index=False):
        c = daily_close(r.symbol).reindex(days).ffill().to_numpy(float)
        risk = abs(r.entry - r.stop)
        fee_in = r.entry * (BASE.maker if getattr(r, "is_limit", False) else BASE.taker)
        unreal = (r.dir * (c - r.entry) - fee_in - c * BASE.taker) / risk
        v = np.where(days <= r.t_entry, 0.0, np.where(days <= r.t_exit, unreal, r.R))
        eq += v
    peak = np.maximum.accumulate(np.concatenate([[0.0], eq]))[1:]
    dd = peak - eq
    i = int(dd.argmax()) if len(dd) else 0
    return {"days": [str(d.date()) for d in days], "equity_R": [round(float(x), 3) for x in eq],
            "final_R": _r(eq[-1], 2), "final_usd": _r(eq[-1] * RISK_USD, 2),
            "max_dd_R": _r(dd.max(), 2), "max_dd_usd": _r(dd.max() * RISK_USD, 2),
            "max_dd_pct_of_1000": _r(100 * dd.max() * RISK_USD / EQUITY0, 2), "max_dd_trough_day": str(days[i].date()),
            "min_equity_R": _r(eq.min(), 2), "max_equity_R": _r(eq.max(), 2)}


# ---------------------------------------------------------------- blocks of statistics

def by_group(fwd, key):
    out = {}
    for k, g in fwd.groupby(key):
        R = g["R"].to_numpy(float)
        out[str(k)] = {"n": int(len(R)), "avg_R": _r(R.mean()), "sum_R": _r(R.sum(), 2), "win_pct": _r(100 * (R > 0).mean(), 1),
                       "long_n": int((g["dir"] > 0).sum()), "short_n": int((g["dir"] < 0).sum())}
    return out


def block(tr, trh):
    oos, fwd = oos_fwd(tr)
    oosh, fwdh = oos_fwd(trh)
    pooled = pd.concat([oos, fwd])
    b = {"OOS": stats(oos), "OOS_harsh": stats(oosh), "FWD": stats(fwd), "FWD_harsh": stats(fwdh),
         "FWD_no_end": stats(fwd[fwd["reason"] != "end"]), "FWD_n_end": int((fwd["reason"] == "end").sum()),
         "FWD_end_sum_R": _r(fwd.loc[fwd["reason"] == "end", "R"].sum(), 2),
         "FWD_to_1130": stats(fwd[fwd["t_entry"] < FUND_CUT]),
         "FWD_long": stats(fwd[fwd["dir"] > 0]), "FWD_short": stats(fwd[fwd["dir"] < 0]),
         "POOLED": stats(pooled), "POOLED_harsh": stats(pd.concat([oosh, fwdh])),
         "POOLED_no_end": stats(pooled[pooled["reason"] != "end"]),
         "boot_FWD": week_block_bootstrap(fwd), "boot_POOLED": week_block_bootstrap(pooled),
         "boot_OOS": week_block_bootstrap(oos),
         "by_month": by_group(fwd, fwd["t_entry"].dt.strftime("%Y-%m")), "by_symbol": by_group(fwd, "symbol"),
         "exit_reasons": {k: int(v) for k, v in fwd["reason"].value_counts().items()},
         "median_stop_pct": _r(fwd["risk_pct"].median(), 2), "median_bars_held": _r(fwd["bars"].median(), 1)}
    fr, cov = funding_R(fwd)
    b["funding"] = {"sum_R": _r(fr.sum(), 3), "avg_R_per_trade": _r(fr.mean(), 4) if len(fr) else None,
                    "trades_with_incomplete_funding": int((~cov).sum()),
                    "FWD_sum_R_incl_funding": _r(fwd["R"].sum() + fr.sum(), 2),
                    "note": "funding archive ends 2026-11-30; December settlements are missing"}
    fo, _ = funding_R(oos)
    b["funding"]["OOS_avg_R_per_trade"] = _r(fo.mean(), 4) if len(fo) else None
    b["mtm"] = mtm(fwd)
    b["usd"] = {"FWD_sum_usd": _r(fwd["R"].sum() * RISK_USD, 2), "FWD_harsh_sum_usd": _r(fwdh["R"].sum() * RISK_USD, 2),
                "closed_only_usd": _r(fwd.loc[fwd["reason"] != "end", "R"].sum() * RISK_USD, 2),
                "open_positions_marked_usd": _r(fwd.loc[fwd["reason"] == "end", "R"].sum() * RISK_USD, 2)}
    return b


def verdict(b, p_pl=None, m_ctl=None, primary=True):
    """Pre-registered rules (research/forward_prereg.md, section 7)."""
    F, O, P, Fh = b["FWD"], b["OOS"], b["POOLED"], b["FWD_harsh"]
    mF, tF, mO, tO, mP, tP = F["avg_R"], F["t_week"], O["avg_R"], O["t_week"], P["avg_R"], P["t_week"]
    if tF is None or tP is None or tO is None or not F.get("se_week") or not O.get("se_week"):
        return {"label": "n/a (too few forward weeks)", "m_F": mF, "n_F": F.get("n")}
    zD = (mF - mO) / math.sqrt(F["se_week"] ** 2 + O["se_week"] ** 2)
    C = {"C1_tF_le_-2": tF <= -2.0, "C2_pooled_mean_le_0": mP <= 0, "C3_mF_neg_and_zD_le_-2": mF < 0 and zD <= -2.0}
    S = {"S1_mF_pos_base_and_harsh": mF > 0 and Fh["avg_R"] > 0, "S2_tF_ge_1": tF >= 1.0,
         "S3_tP_ge_2_and_gt_tO": tP >= 2.0 and tP > tO}
    if primary:
        S["S4_placebo_p_le_0.10"] = p_pl is not None and p_pl <= 0.10
        if m_ctl is not None:
            S["S5_beats_control"] = mF > m_ctl
    W = {"W1_mF_le_0": mF <= 0, "W2_tP_le_tO_minus_0.30": tP <= tO - 0.30}
    if any(C.values()):
        lab = "CONTRADICTED"
    elif all(S.values()):
        lab = "SUPPORTED"
    elif any(W.values()):
        lab = "WEAKENED"
    else:
        lab = "UNCHANGED"
    return {"label": lab, "m_F": mF, "t_F_week": tF, "m_F_harsh": Fh["avg_R"], "m_O": mO, "t_O_week": tO, "m_P": mP,
            "t_P_week": tP, "z_D": _r(zD, 2), "placebo_p": p_pl, "m_ctl": m_ctl,
            "C": {k: bool(v) for k, v in C.items()}, "S": {k: bool(v) for k, v in S.items()},
            "W": {k: bool(v) for k, v in W.items()}}


def fwd_stat(tr):
    f = tr[tr["t_entry"] >= FWD_START] if len(tr) else tr
    if len(f) == 0:
        return {"n": 0, "avg_R": 0.0, "sum_R": 0.0, "long_sum": 0.0, "short_sum": 0.0}
    return {"n": int(len(f)), "avg_R": float(f["R"].mean()), "sum_R": float(f["R"].sum()),
            "long_sum": float(f.loc[f["dir"] > 0, "R"].sum()), "short_sum": float(f.loc[f["dir"] < 0, "R"].sum())}


def placebo_summary(actual, draws):
    a = np.array([d["avg_R"] for d in draws])
    s = np.array([d["sum_R"] for d in draws])
    n = np.array([d["n"] for d in draws])
    return {"draws": int(len(draws)), "actual_avg_R": _r(actual["avg_R"]), "actual_sum_R": _r(actual["sum_R"], 2),
            "actual_n": actual["n"],
            "placebo_avg_R_mean": _r(a.mean()), "placebo_avg_R_p05_p50_p95": [_r(x) for x in np.percentile(a, [5, 50, 95])],
            "placebo_sum_R_mean": _r(s.mean(), 2), "placebo_sum_R_p05_p50_p95": [_r(x, 2) for x in np.percentile(s, [5, 50, 95])],
            "placebo_n_mean": _r(n.mean(), 1),
            "p_avg_R": _r((1 + (a >= actual["avg_R"] - 1e-12).sum()) / (1 + len(a)), 4),
            "p_sum_R": _r((1 + (s >= actual["sum_R"] - 1e-9).sum()) / (1 + len(s)), 4),
            "regime_component_sum_R": _r(s.mean(), 2), "timing_component_sum_R": _r(actual["sum_R"] - s.mean(), 2),
            "placebo_long_sum_mean": _r(np.mean([d["long_sum"] for d in draws]), 2),
            "placebo_short_sum_mean": _r(np.mean([d["short_sum"] for d in draws]), 2)}


# ================================================================ P1 (TSMOM 1d)

def _p1_frames():
    out = {}
    for s in ALL20:
        df = load(s, "1d")
        lc = np.log(df["close"])
        sg = lc.diff().rolling(30, min_periods=15).std()
        z = (lc - lc.shift(72)) / (sg * math.sqrt(72))
        out[s] = (df, z, sg * math.sqrt(7))
    return out


def _p1_sim(tm, df, z, dist, sym, mode="tsmom", z0=0.5):
    c = df["close"]
    n = len(df)
    if mode == "tsmom":
        gl, gs = (z > z0).to_numpy(), (z < -z0).to_numpy()
        xl, xs = (z < 0).to_numpy(), (z > 0).to_numpy()
    else:   # always_short / always_long: enter whenever flat from the last pre-window bar on; stop or 60 days
        on = np.asarray(df.index >= FWD_START - pd.Timedelta(days=1))
        gl = on if mode == "always_long" else np.zeros(n, bool)
        gs = on if mode == "always_short" else np.zeros(n, bool)
        xl = xs = np.zeros(n, bool)
    sig = tm._mirror(df, gl, gs, (c * (1 - dist)).to_numpy(), (c * (1 + dist)).to_numpy(), xl, xs, 60)
    return simulate(df, sig, BASE, None, None, sym)


def _single_trade(o, h, l, c, t, d, stop, hold, costs=BASE):
    """One market trade decided at bar t (engine fill rules, no target): returns R or None."""
    n = len(o)
    if t + 1 >= n:
        return None
    k0 = t + 1
    entry = o[k0] * (1 + d * costs.slippage)
    if (d > 0 and entry <= stop) or (d < 0 and entry >= stop):
        return None
    risk = abs(entry - stop)
    if (d > 0 and l[k0] <= stop) or (d < 0 and h[k0] >= stop):
        px = stop * (1 - d * costs.slippage)
    else:
        k = k0
        while True:
            if k > k0 and ((d > 0 and l[k] <= stop) or (d < 0 and h[k] >= stop)):
                gap = (d > 0 and o[k] < stop) or (d < 0 and o[k] > stop)
                px = (o[k] if gap else stop) * (1 - d * costs.slippage)
                break
            if k >= n - 1:
                px = c[k]
                break
            if k - k0 + 1 >= hold:
                px = o[k + 1] * (1 - d * costs.slippage)
                break
            k += 1
    return (d * (px - entry) - (entry + px) * costs.taker) / risk


def bot_replica(frames, start, symbols, risk_pct=0.25, cap_pct=3.0, dd_halt=15.0, z0=0.5):
    """Daily replica of live/tsmom_bot.py logic on Binance daily bars (fills as in bt.engine):
    stops inside the day, then after the close: exits (z flip / 60 days), entries in DEFAULT_SYMBOLS
    order with the open-risk cap; risk = risk_pct of realized equity. Start flat at `start`."""
    idx = frames[symbols[0]][0].index
    i0 = int(np.searchsorted(idx, pd.Timestamp(start, tz="UTC") - pd.Timedelta(days=1)))
    cash, peak = EQUITY0, EQUITY0
    pos, trades, curve, skipped = {}, [], [], 0
    # all symbols on one calendar (some were listed after 2023-01; NaN before their first bar)
    arr = {s: tuple(x.reindex(idx).to_numpy(float) for x in (frames[s][0]["open"], frames[s][0]["high"],
                                                              frames[s][0]["low"], frames[s][0]["close"],
                                                              frames[s][1], frames[s][2])) for s in symbols}
    n = len(idx)

    def close_pos(s, px, i, reason):
        nonlocal cash
        p = pos.pop(s)
        pnl = p["d"] * (px - p["entry"]) * p["qty"] - px * p["qty"] * BASE.taker
        cash += pnl
        trades.append({"symbol": s, "dir": p["d"], "t_entry": str(idx[p["k0"]].date()), "t_exit": str(idx[min(i, n - 1)].date()),
                       "entry": p["entry"], "stop": p["stop"], "exit": px, "reason": reason,
                       "R": (pnl - p["fee_in"]) / p["risk_usd"], "risk_usd": p["risk_usd"]})

    for i in range(i0, n):
        # 1) exchange stops during bar i
        for s in list(pos):
            o, h, l, c, z, dist = arr[s]
            p = pos[s]
            if i >= p["k0"] and ((p["d"] > 0 and l[i] <= p["stop"]) or (p["d"] < 0 and h[i] >= p["stop"])):
                gap = i > p["k0"] and ((p["d"] > 0 and o[i] < p["stop"]) or (p["d"] < 0 and o[i] > p["stop"]))
                close_pos(s, (o[i] if gap else p["stop"]) * (1 - p["d"] * BASE.slippage), i, "stop")
        # 2) mark-to-market at the close of bar i
        unreal = sum(p["d"] * (arr[s][3][i] - p["entry"]) * p["qty"] for s, p in pos.items())
        curve.append((str((idx[i] + pd.Timedelta(days=1)).date()), cash + unreal, cash, len(pos)))
        if i >= n - 1:
            break
        # 3) the bot's run after the close of bar i (orders fill at the open of bar i+1)
        peak = max(peak, cash)
        halted = cash < peak * (1 - dd_halt / 100)
        open_risk = sum(abs(p["entry"] - p["stop"]) * p["qty"] for p in pos.values())
        for s in symbols:
            o, h, l, c, z, dist = arr[s]
            if not (z[i] == z[i] and dist[i] == dist[i]):
                continue
            if s in pos:
                p = pos[s]
                if (p["d"] > 0 and z[i] < 0) or (p["d"] < 0 and z[i] > 0) or (i - p["dec"]) >= 60:
                    open_risk -= abs(p["entry"] - p["stop"]) * p["qty"]
                    close_pos(s, o[i + 1] * (1 - p["d"] * BASE.slippage), i + 1, "z_flip" if (i - p["dec"]) < 60 else "max_days")
            if s not in pos and not halted:
                d = 1 if z[i] > z0 else -1 if z[i] < -z0 else 0
                if d:
                    price = o[i + 1]
                    stop = c[i] * (1 - d * dist[i])
                    if (d > 0 and price <= stop) or (d < 0 and price >= stop):
                        continue
                    risk_usd = cash * risk_pct / 100
                    if open_risk + risk_usd > cash * cap_pct / 100:
                        skipped += 1
                        continue
                    qty = risk_usd / abs(price - stop)
                    fill = price * (1 + d * BASE.slippage)
                    fee_in = fill * qty * BASE.taker
                    cash -= fee_in
                    pos[s] = {"d": d, "entry": fill, "stop": stop, "qty": qty, "k0": i + 1, "dec": i, "fee_in": fee_in,
                              "risk_usd": risk_usd}
                    open_risk += abs(fill - stop) * qty
    # mark what is still open at the last close (taker fee accrued, like the engine's 'end')
    open_n = len(pos)
    for s in list(pos):
        close_pos(s, arr[s][3][n - 1], n - 1, "end")
    eq = np.array([x[1] for x in curve])
    eq[-1] = cash
    pk = np.maximum.accumulate(np.concatenate([[EQUITY0], eq]))[1:]
    dd = 100 * (1 - eq / pk)
    tr = pd.DataFrame(trades)
    return {"start": start, "final_equity_usd": _r(cash, 2), "pnl_usd": _r(cash - EQUITY0, 2), "pnl_pct": _r(100 * (cash / EQUITY0 - 1), 2),
            "max_dd_pct_mtm": _r(dd.max(), 2), "max_dd_day": curve[int(dd.argmax())][0],
            "min_equity_usd": _r(eq.min(), 2), "max_equity_usd": _r(eq.max(), 2),
            "n_trades": int(len(tr)), "n_open_at_end": open_n, "sum_R": _r(tr["R"].sum(), 2) if len(tr) else 0.0,
            "avg_R": _r(tr["R"].mean()) if len(tr) else None,
            "long": {"n": int((tr["dir"] > 0).sum()), "sum_R": _r(tr.loc[tr["dir"] > 0, "R"].sum(), 2)} if len(tr) else {},
            "short": {"n": int((tr["dir"] < 0).sum()), "sum_R": _r(tr.loc[tr["dir"] < 0, "R"].sum(), 2)} if len(tr) else {},
            "entries_skipped_by_cap_symbol_days": int(skipped), "max_open_positions": int(max(x[3] for x in curve)),
            "curve": [(d, round(e, 2)) for d, e, _, _ in curve], "trades": trades}


def part_P1():
    import strategies.trend_momentum as tm            # patches bt.data._asof only (no metrics used)
    fr = _p1_frames()
    res = {"candidate": "P1", "definition": "strategies.trend_momentum.tsmom 1d K=72 z0=0.5"}
    tr = {u: pd.concat([T(CAND["P1"][x], "base") for x in xs], ignore_index=True)
          for u, xs in (("main", ["main"]), ("holdout", ["holdout"]), ("all20", ["main", "holdout"]))}
    trh = {u: pd.concat([T(CAND["P1"][x], "harsh") for x in xs], ignore_index=True)
           for u, xs in (("main", ["main"]), ("holdout", ["holdout"]), ("all20", ["main", "holdout"]))}
    res["blocks"] = {u: block(tr[u], trh[u]) for u in tr}

    # --- check: our re-implementation of the machine reproduces the stored engine trades exactly
    chk = pd.concat([_p1_sim(tm, *fr[s], s) for s in ALL20], ignore_index=True)
    a = tr["all20"].sort_values(["symbol", "t_entry"]).reset_index(drop=True)
    b = chk.sort_values(["symbol", "t_entry"]).reset_index(drop=True)
    res["replication_check"] = {"n_stored": int(len(a)), "n_resim": int(len(b)),
                                "max_abs_R_diff": float(np.abs(a["R"].to_numpy() - b["R"].to_numpy()).max()) if len(a) == len(b) else None}

    # --- placebo A: circular shift of z inside the forward window, common offset, all offsets
    idxs = {s: np.flatnonzero(fr[s][0].index >= FWD_START) for s in ALL20}
    N = len(idxs["BTCUSDT"])
    per = {}                         # per[s][u] = forward trades of symbol s at offset u
    for s in ALL20:
        df, z, dist = fr[s]
        per[s] = []
        for u in range(N):
            z2 = z.copy()
            v = z2.to_numpy().copy()
            v[idxs[s]] = np.roll(v[idxs[s]], u)
            z2 = pd.Series(v, index=z.index)
            t = _p1_sim(tm, df, z2, dist, s)
            per[s].append(t[t["t_entry"] >= FWD_START] if len(t) else t)

    def pooled(offs, syms):
        parts = [per[s][offs[s]] for s in syms]
        parts = [p for p in parts if len(p)]
        return fwd_stat(pd.concat(parts, ignore_index=True)) if parts else fwd_stat(pd.DataFrame())

    res["placebo_shift"] = {}
    for uni, syms in (("all20", ALL20), ("main", MAIN), ("holdout", HOLD)):
        act = pooled({s: 0 for s in syms}, syms)
        draws = [pooled({s: u for s in syms}, syms) for u in range(1, N)]
        ps = placebo_summary(act, draws)
        ps["note"] = f"all {N - 1} circular offsets of z in the forward window, same offset for every symbol"
        res["placebo_shift"][uni] = ps
    rng = np.random.default_rng(SEED)
    for uni, syms in (("all20", ALL20),):
        act = pooled({s: 0 for s in syms}, syms)
        draws = [pooled({s: int(rng.integers(1, N)) for s in syms}, syms) for _ in range(N_DRAWS)]
        ps = placebo_summary(act, draws)
        ps["note"] = "independent random offset per symbol (breaks cross-symbol dependence; narrower null)"
        res["placebo_shift_independent"] = {uni: ps}

    # --- placebo C: random entry days, same directions and holding periods as the actual forward trades
    fwd = tr["all20"][tr["all20"]["t_entry"] >= FWD_START]
    act = fwd_stat(tr["all20"])
    draws = []
    A = {s: tuple(fr[s][0][k].to_numpy(float) for k in ("open", "high", "low", "close")) for s in ALL20}
    for _ in range(N_DRAWS):
        Rs, ds = [], []
        for r in fwd.itertuples(index=False):
            df, z, dist = fr[r.symbol]
            o, h, l, c = A[r.symbol]
            t = int(rng.integers(idxs[r.symbol][0] - 1, len(o) - 1))
            dv = float(dist.iloc[t])
            R = _single_trade(o, h, l, c, t, int(r.dir), c[t] * (1 - r.dir * dv), int(r.bars))
            if R is not None:
                Rs.append(R)
                ds.append(r.dir)
        Rs, ds = np.array(Rs), np.array(ds)
        draws.append({"n": len(Rs), "avg_R": Rs.mean(), "sum_R": Rs.sum(), "long_sum": Rs[ds > 0].sum(), "short_sum": Rs[ds < 0].sum()})
    res["placebo_random_entry"] = {"all20": placebo_summary(act, draws)}

    # --- always short / always long with the same stop and time exit
    res["always_side"] = {}
    for mode in ("always_short", "always_long"):
        for uni, syms in (("all20", ALL20), ("main", MAIN), ("holdout", HOLD)):
            t = pd.concat([_p1_sim(tm, *fr[s], s, mode=mode) for s in syms], ignore_index=True)
            f = t[t["t_entry"] >= FWD_START]
            res["always_side"][f"{mode}_{uni}"] = {**stats(f), "n_end": int((f["reason"] == "end").sum())}

    # --- live-bot replica with the 3% open-risk cap
    order = [s + "USDT" for s in "BTC ETH SOL XRP DOGE BNB ADA AVAX LINK LTC APT ARB ATOM BCH DOT ETC FIL NEAR OP UNI".split()]
    res["bot_replica"] = {"capped_3pct_start_0901": bot_replica(fr, "2026-09-01", order),
                          "capped_3pct_start_1001": bot_replica(fr, "2026-10-01", order),
                          "uncapped_start_0901": bot_replica(fr, "2026-09-01", order, cap_pct=1e9),
                          "uncapped_start_1001": bot_replica(fr, "2026-10-01", order, cap_pct=1e9)}
    # --- what is still open at the end of the data, and how fragile the mark is
    f_all = tr["all20"][tr["all20"]["t_entry"] >= FWD_START]
    op = f_all[f_all["reason"] == "end"]
    bump = 0.09     # BTC: 43.06k (close 2026-12-05, last bar) -> ~47k on 2026-12-07 as quoted in the task = +9%
    dR = op["dir"] * bump * op["exit"] / (op["entry"] - op["stop"]).abs()
    res["open_positions"] = {"n": int(len(op)), "n_short": int((op["dir"] < 0).sum()), "n_long": int((op["dir"] > 0).sum()),
                             "sum_R": _r(op["R"].sum(), 2), "sum_usd": _r(op["R"].sum() * RISK_USD, 2),
                             "closed_n": int((f_all["reason"] != "end").sum()),
                             "closed_sum_R": _r(f_all.loc[f_all["reason"] != "end", "R"].sum(), 2),
                             "closed_short_n": int(((f_all["reason"] != "end") & (f_all["dir"] < 0)).sum()),
                             "closed_short_sum_R": _r(f_all.loc[(f_all["reason"] != "end") & (f_all["dir"] < 0), "R"].sum(), 2),
                             "sensitivity_all_prices_plus_9pct_sum_R_change": _r(dR.sum(), 2),
                             "sensitivity_all_prices_plus_9pct_FWD_sum_R": _r(f_all["R"].sum() + dR.sum(), 2),
                             "sensitivity_note": "[estimate] every symbol +9% from its last close, no stop hit; formula: "
                                                 "dR = dir * 0.09 * last_close / |entry - stop|",
                             "median_unrealized_R": _r(op["R"].median(), 2),
                             "by_symbol_R": {r.symbol: _r(r.R, 2) for r in op.itertuples(index=False)}}
    v = res["blocks"]["all20"]
    res["verdict"] = verdict(v, p_pl=res["placebo_shift"]["all20"]["p_avg_R"], m_ctl=None)
    res["verdict_other_universes"] = {u: verdict(res["blocks"][u], p_pl=res["placebo_shift"][u]["p_avg_R"]) for u in ("main", "holdout")}
    # forward trades csv
    f = tr["all20"][tr["all20"]["t_entry"] >= FWD_START].copy()
    f["universe"] = np.where(f["symbol"].isin(MAIN), "main", "holdout")
    fr_, cov = funding_R(f)
    f["funding_R"], f["funding_complete"] = fr_.round(4), cov
    _save_trades_csv(f, "P1")
    return res


# ================================================================ P2 / P3 (ATR stop + R target + max hold)

def _atr_signal_frame(df, sig, dirs_fwd, idx, stop_atr, rr, A):
    """Frozen packing rule (stop = close -/+ stop_atr*ATR14, target = rr * risk) applied to the given
    directions on the forward-window bars; rows before the window are left untouched."""
    out = sig.copy()
    c = df["close"].to_numpy(float)[idx]
    a = A[idx]
    d = np.where(np.isfinite(a) & (a > 0), dirs_fwd, 0.0)
    stop = np.where(d != 0, c - d * stop_atr * a, np.nan)
    tgt = np.where(d != 0, c + d * rr * stop_atr * a, np.nan)
    col = {k: out[k].to_numpy(float).copy() for k in ("signal", "stop", "target")}
    col["signal"][idx], col["stop"][idx], col["target"][idx] = d, stop, tgt
    for k in col:
        out[k] = col[k]
    return out


def part_atr(pid):
    c = CAND[pid]
    use_variant(c["variant"])
    if pid == "P2":
        import strategies.funding_positioning as M
        strat, tf, params, load_kw, stop_atr, rr = M.rcrowd_4h, "4h", {"src": "level", "pct": 0.9}, {"metrics": True, "funding": True}, 2.0, 2.0
    else:
        import strategies.oi_flow as M
        strat, tf, params, load_kw, stop_atr, rr = M.squeeze, "1h", {"k_hours": 1, "move_atr": 2.0, "mode": "follow"}, {"metrics": True}, 2.0, 1.5
    max_hold = strat.MAX_HOLD
    res = {"candidate": pid, "definition": f"{M.__name__}.{strat.__name__} {tf} {json.dumps(params)}", "variant": c["variant"]}
    res["blocks"] = {}
    for key in ("main", "holdout", "main_raw", "holdout_raw"):
        res["blocks"][key] = block(T(c[key], "base"), T(c[key], "harsh"))
    both = pd.concat([T(c["main"], "base"), T(c["holdout"], "base")], ignore_index=True)
    bothh = pd.concat([T(c["main"], "harsh"), T(c["holdout"], "harsh")], ignore_index=True)
    res["blocks"]["all20"] = block(both, bothh)
    ctl = T(c["control"], "base")
    ctlh = T(c["control"], "harsh")
    res["control"] = {"job": c["control"], "block": {k: v for k, v in block(ctl, ctlh).items() if k not in ("mtm",)}}

    WARM = pd.Timestamp("2026-06-01", tz="UTC")
    rng = np.random.default_rng(SEED)
    data = {}
    for s in MAIN + HOLD:
        df = load(s, tf, **load_kw)
        sig = strat(df, **params)
        cut = df.index >= WARM
        dfs, sigs = df[cut], sig[cut]
        A = atr(df).to_numpy(float)[cut]
        idx = np.flatnonzero(dfs.index >= FWD_START)
        data[s] = (dfs, sigs, A, idx, sigs["signal"].to_numpy(float)[idx].copy())
    N = len(data["BTCUSDT"][3])

    def run(syms, dir_fn):
        parts = []
        for s in syms:
            dfs, sigs, A, idx, dirs = data[s]
            sg = _atr_signal_frame(dfs, sigs, dir_fn(s, dirs), idx, stop_atr, rr, A)
            t = simulate(dfs, sg, BASE, max_hold, None, s)
            if len(t):
                parts.append(t)
        return pd.concat(parts, ignore_index=True) if parts else pd.DataFrame()

    # --- check: rebuilding the forward signals with the packing rule reproduces the stored forward trades
    chk = run(MAIN, lambda s, d: d)
    chk = chk[chk["t_entry"] >= FWD_START].sort_values(["symbol", "t_entry"]).reset_index(drop=True)
    st = T(c["main"], "base")
    st = st[st["t_entry"] >= FWD_START].sort_values(["symbol", "t_entry"]).reset_index(drop=True)
    res["replication_check"] = {"n_stored": int(len(st)), "n_resim": int(len(chk)),
                                "max_abs_R_diff": float(np.abs(st["R"].to_numpy() - chk["R"].to_numpy()).max()) if len(st) == len(chk) else None}
    res["signals_in_window"] = {u: {"long": int(sum((data[s][4] > 0).sum() for s in syms)), "short": int(sum((data[s][4] < 0).sum() for s in syms))}
                                for u, syms in (("main", MAIN), ("holdout", HOLD))}

    res["placebo_shift"], res["placebo_random_entry"], res["always_side"] = {}, {}, {}
    for uni, syms in (("main", MAIN), ("holdout", HOLD)):
        act = fwd_stat(run(syms, lambda s, d: d))
        offs = rng.integers(1, N, size=N_DRAWS)
        draws = [fwd_stat(run(syms, lambda s, d, u=int(u): np.roll(d, u))) for u in offs]
        ps = placebo_summary(act, draws)
        ps["note"] = f"{N_DRAWS} random circular offsets (1..{N - 1} bars) of the forward-window signals, same offset for all symbols"
        res["placebo_shift"][uni] = ps

        def rand_dirs(s, d):
            out = np.zeros(len(d))
            k = np.flatnonzero(d != 0)
            pos = rng.choice(len(d), size=len(k), replace=False)
            out[pos] = d[k]
            return out
        draws = [fwd_stat(run(syms, rand_dirs)) for _ in range(N_DRAWS)]
        res["placebo_random_entry"][uni] = placebo_summary(act, draws)
        for mode, sgn in (("always_short", -1.0), ("always_long", 1.0)):
            t = run(syms, lambda s, d, sgn=sgn: np.abs(d) * sgn)
            f = t[t["t_entry"] >= FWD_START]
            res["always_side"][f"{mode}_{uni}"] = stats(f)
    m_ctl = res["control"]["block"]["FWD"]["avg_R"]
    res["verdict"] = verdict(res["blocks"]["main"], p_pl=res["placebo_shift"]["main"]["p_avg_R"], m_ctl=m_ctl)
    res["verdict_other"] = {
        "holdout": verdict(res["blocks"]["holdout"], p_pl=res["placebo_shift"]["holdout"]["p_avg_R"]),
        "main_raw_archive": verdict(res["blocks"]["main_raw"], p_pl=None, primary=False),
        "holdout_raw_archive": verdict(res["blocks"]["holdout_raw"], p_pl=None, primary=False),
        "control": verdict(res["control"]["block"], primary=False)}
    # paired comparison with the control (difference of forward means, week clusters)
    f_c = T(c["main"], "base")
    res["vs_control"] = diff_test(f_c[f_c["t_entry"] >= FWD_START], ctl[ctl["t_entry"] >= FWD_START])
    f = both[both["t_entry"] >= FWD_START].copy()
    f["universe"] = np.where(f["symbol"].isin(MAIN), "main", "holdout")
    fr_, cov = funding_R(f)
    f["funding_R"], f["funding_complete"] = fr_.round(4), cov
    _save_trades_csv(f, pid)
    return res


def diff_test(a, b):
    """Difference of mean R between two trade sets, SE clustered by entry week over both sets."""
    if len(a) < 2 or len(b) < 2:
        return {"n_a": int(len(a)), "n_b": int(len(b))}
    ma, mb = a["R"].mean(), b["R"].mean()
    ea = pd.Series(((a["R"] - ma) / len(a)).to_numpy()).groupby(week_key(a["t_entry"])).sum()
    eb = pd.Series(((b["R"] - mb) / len(b)).to_numpy()).groupby(week_key(b["t_entry"])).sum()
    e = ea.sub(eb, fill_value=0.0).to_numpy()
    G = len(e)
    se = math.sqrt((e ** 2).sum() * G / max(G - 1, 1))
    D = ma - mb
    return {"n_a": int(len(a)), "n_b": int(len(b)), "avg_a": _r(ma), "avg_b": _r(mb), "diff": _r(D), "se_week": _r(se),
            "t_week": _r(D / se, 2) if se > 0 else None, "n_weeks": int(G)}


def _save_trades_csv(f, pid):
    cols = ["universe", "symbol", "dir", "t_signal", "t_entry", "t_exit", "entry", "stop", "target", "exit", "reason",
            "risk_pct", "R", "ret_pct", "bars", "funding_R", "funding_complete"]
    f = f.sort_values(["t_entry", "symbol"])[cols].copy()
    for k in ("entry", "stop", "target", "exit"):
        f[k] = f[k].astype(float).round(6)
    for k in ("risk_pct", "R", "ret_pct"):
        f[k] = f[k].astype(float).round(4)
    f["usd_at_2.5_per_R"] = (f["R"] * RISK_USD).round(2)
    f.to_csv(os.path.join(RESULTS, f"forward_trades_{pid}.csv"), index=False)


# ================================================================ secondaries, regime claim, registry, market

def part_registry():
    from scipy.stats import spearmanr
    R = json.load(open(os.path.join(RESULTS, "forward_results.json")))
    rows = R["rows"]
    res = {}
    # ---- named secondary claims and controls (labels without S4/S5)
    sec = {"S_b_emapb_4h": "trend_momentum_b_emapb_4h__{u}__raw", "S_e_donch_1h_dvol_lo": "trend_momentum_e_regime_1h__{u}__raw",
           "S_capit_follow_1h": "oi_flow_capitfollow_1h__{u}__harm", "CTL_impulse_1h": "oi_flow_impulsectl_1h__{u}__harm",
           "CTL_price_twin_4h": "funding_positioning_R2ctlPrice_4h__{u}__harm",
           "X_donch_1h_unfiltered": "trend_momentum_a_donchian_1h__{u}__raw",
           "X_donch_1h_dvol_hi": "X_donch_1h_dvol_hi__{u}__raw", "X_donch_1h_rv_lo": "X_donch_1h_rv_lo__{u}__raw",
           "X_donch_1h_rv_hi": "X_donch_1h_rv_hi__{u}__raw"}
    res["secondary"] = {}
    for name, pat in sec.items():
        for u in ("main", "holdout"):
            job = pat.format(u=u)
            try:
                b = block(T(job, "base"), T(job, "harsh"))
            except FileNotFoundError:
                continue
            b.pop("mtm", None)
            res["secondary"][f"{name}__{u}"] = {"job": job, "block": b, "verdict": verdict(b, primary=False),
                                                "label_applicable": bool((b["OOS"].get("avg_R") or 0) > 0)}
    # ---- regime claim: low-vol breakouts beat high-vol breakouts
    res["regime_claim"] = {}
    for src in ("dvol", "rv"):
        for u in ("main", "holdout"):
            lo = T(("trend_momentum_e_regime_1h" if src == "dvol" else "X_donch_1h_rv_lo") + f"__{u}__raw")
            hi = T(f"X_donch_1h_{src}_hi__{u}__raw")
            d_f = diff_test(lo[lo["t_entry"] >= FWD_START], hi[hi["t_entry"] >= FWD_START])
            d_o = diff_test(*(x[(x["t_entry"] >= IS_END) & (x["t_entry"] < FWD_START)] for x in (lo, hi)))
            d_f_ne = diff_test(lo[(lo["t_entry"] >= FWD_START) & (lo["reason"] != "end")],
                               hi[(hi["t_entry"] >= FWD_START) & (hi["reason"] != "end")])
            t = d_f.get("t_week")
            lab = "inconclusive" if t is None else ("SUPPORTED" if d_f["diff"] > 0 and t >= 2 else
                                                    "CONTRADICTED" if d_f["diff"] < 0 and t <= -2 else
                                                    "inconclusive (sign %s)" % ("+" if d_f["diff"] > 0 else "-"))
            res["regime_claim"][f"{src}_{u}"] = {"FWD": d_f, "FWD_no_end": d_f_ne, "OOS": d_o, "label": lab}
    # ---- whole registry: one row per config (main universe; harm variant for metrics configs)
    reg = {}
    for r in rows:
        if r["universe"] != "main" or r.get("formal_class") is None or "prior_OOS" not in r:
            continue
        if r["id"] not in reg or r["variant"] == "harm":
            reg[r["id"]] = r
    tab = []
    for cid, r in reg.items():
        b, h = r["base"], r["harsh"]
        tab.append({"id": cid, "family": r["family"], "tf": r["tf"], "variant": r["variant"], "formal_class": r["formal_class"],
                    "family_verdict": r["family_verdict"], "role": "|".join(r["role"]),
                    "prior_IS_n": r["prior_IS"]["n"], "prior_IS_avg_R": r["prior_IS"]["avg_R"],
                    "prior_OOS_n": r["prior_OOS"]["n"], "prior_OOS_avg_R": r["prior_OOS"]["avg_R"], "prior_OOS_t": r["prior_OOS"]["t_stat"],
                    "new_IS_n": b["IS_engine"].get("n"), "new_IS_avg_R": b["IS_engine"].get("avg_R"),
                    "new_OOS_sept_n": b["OOS_as_of_sept"].get("n"), "new_OOS_sept_avg_R": b["OOS_as_of_sept"].get("avg_R"),
                    "repro_exact": r["repro"]["exact"],
                    "FWD_n": b["FWD"].get("n", 0), "FWD_avg_R": b["FWD"].get("avg_R"), "FWD_sum_R": b["FWD"].get("sum_R"),
                    "FWD_t_naive": b["FWD"].get("t_naive"), "FWD_t_day": b["FWD"].get("t_day"), "FWD_t_week": b["FWD"].get("t_week"),
                    "FWD_harsh_avg_R": h["FWD"].get("avg_R"), "FWD_n_end": b.get("FWD_n_end"),
                    "FWD_no_end_avg_R": b["FWD_no_end"].get("avg_R"),
                    "POOLED_avg_R": b["POOLED_OOS_FWD"].get("avg_R"), "POOLED_t_day": b["POOLED_OOS_FWD"].get("t_day"),
                    "POOLED_t_week": b["POOLED_OOS_FWD"].get("t_week")})
    df = pd.DataFrame(tab).sort_values(["family", "id"])
    df.to_csv(os.path.join(RESULTS, "forward_registry_fwd.csv"), index=False)

    def corr(d, x, y):
        d = d.dropna(subset=[x, y])
        if len(d) < 5:
            return {"n": int(len(d))}
        rho, p = spearmanr(d[x], d[y])
        return {"n": int(len(d)), "spearman": _r(rho, 3), "p_naive": _r(p, 4), "pearson": _r(np.corrcoef(d[x], d[y])[0, 1], 3)}

    ok = df[df["FWD_n"] >= 30]
    sets = {"all": ok, "tf_ge_1h": ok[ok["tf"].isin(["1h", "4h", "1d"])],
            "formal_WEAK_or_PROMISING": ok[ok["formal_class"].isin(["WEAK", "PROMISING"])],
            "tf_ge_1h_no_end_trades": ok[ok["tf"].isin(["1h", "4h", "1d"])]}
    res["registry"] = {"n_configs": int(len(df)), "n_with_FWD_n_ge_30": int(len(ok)), "rank_corr": {}}
    for k, d in sets.items():
        y = "FWD_no_end_avg_R" if k.endswith("no_end_trades") else "FWD_avg_R"
        res["registry"]["rank_corr"][k] = {"OOS_vs_FWD": corr(d, "prior_OOS_avg_R", y),
                                           "IS_vs_OOS_benchmark": corr(d, "prior_IS_avg_R", "prior_OOS_avg_R"),
                                           "IS_vs_FWD": corr(d, "prior_IS_avg_R", y)}
    res["registry"]["rank_corr_within_tf"] = {tf: corr(g, "prior_OOS_avg_R", "FWD_avg_R") for tf, g in ok.groupby("tf")}
    res["registry"]["rank_corr_within_family"] = {fam: corr(g, "prior_OOS_avg_R", "FWD_avg_R") for fam, g in ok.groupby("family")}
    by = {}
    for cls, g in ok.groupby("formal_class"):
        by[cls] = {"n": int(len(g)), "share_FWD_positive_base": _r((g["FWD_avg_R"] > 0).mean(), 3),
                   "share_FWD_positive_harsh": _r((g["FWD_harsh_avg_R"] > 0).mean(), 3),
                   "median_FWD_avg_R": _r(g["FWD_avg_R"].median()), "median_prior_OOS_avg_R": _r(g["prior_OOS_avg_R"].median()),
                   "mean_FWD_avg_R": _r(g["FWD_avg_R"].mean()),
                   "share_FWD_positive_no_end": _r((g["FWD_no_end_avg_R"] > 0).mean(), 3),
                   "share_pooled_t_week_ge_2": _r((g["POOLED_t_week"] >= 2).mean(), 3)}
    res["registry"]["by_formal_class"] = by
    res["registry"]["by_family"] = {fam: {"n": int(len(g)), "share_FWD_positive_base": _r((g["FWD_avg_R"] > 0).mean(), 3),
                                          "median_FWD_avg_R": _r(g["FWD_avg_R"].median()),
                                          "median_prior_OOS_avg_R": _r(g["prior_OOS_avg_R"].median())}
                                    for fam, g in ok.groupby("family")}
    flip = ok[(np.sign(ok["FWD_avg_R"]) != np.sign(ok["prior_OOS_avg_R"])) & (ok["FWD_t_day"].abs() > 2)]
    res["registry"]["sign_flips_t_day_gt_2"] = [
        {**{k: r[k] for k in ("id", "tf", "formal_class", "prior_OOS_n", "prior_OOS_avg_R", "prior_OOS_t", "FWD_n", "FWD_avg_R",
                              "FWD_t_naive", "FWD_t_day", "FWD_t_week", "FWD_n_end", "FWD_no_end_avg_R")},
         "also_t_week_gt_2": bool(abs(r["FWD_t_week"] or 0) > 2)} for r in flip.to_dict("records")]
    res["registry"]["n_abs_t_day_gt_2_any_sign"] = int((ok["FWD_t_day"].abs() > 2).sum())
    res["registry"]["small_fwd_sample_excluded"] = df[df["FWD_n"] < 30]["id"].tolist()
    # ---- reproduction table
    rep = []
    for r in rows:
        if "repro" not in r:
            continue
        rep.append({"id": r["id"], "variant": r["variant"], "tf": r["tf"], "load": json.dumps(r["load"]), **r["repro"],
                    "n_straddling": r["base"]["OOS_as_of_sept"].get("n_straddling")})
    rp = pd.DataFrame(rep)
    rp.to_csv(os.path.join(RESULTS, "forward_repro.csv"), index=False)
    best = rp.sort_values("variant").drop_duplicates("id", keep="first") if len(rp) else rp     # harm before raw
    res["reproduction"] = {
        "jobs_checked": int(len(rp)), "configs": int(rp["id"].nunique()),
        "exact_raw": int(rp[(rp["variant"] == "raw") & rp["exact"]]["id"].nunique()),
        "raw_total": int((rp["variant"] == "raw").sum()),
        "exact_harm": int(rp[(rp["variant"] == "harm") & rp["exact"]]["id"].nunique()),
        "harm_total": int((rp["variant"] == "harm").sum()),
        "configs_exact_in_verdict_variant": int(best["exact"].sum()), "configs_total": int(len(best)),
        "mismatch_in_verdict_variant": best[~best["exact"]].to_dict("records"),
        "raw_mismatch_ids": rp[(rp["variant"] == "raw") & ~rp["exact"]]["id"].tolist()}
    return res


def part_market():
    res = {}
    px = {}
    for s in ALL20:
        d = load(s, "1d")
        px[s] = d
    win = lambda d: d[d.index >= FWD_START]
    months = ["2026-09", "2026-10", "2026-11", "2026-12"]

    def ret_tab(sym):
        d = px[sym]
        w = win(d)
        prev = d["close"].shift(1)
        out = {"start_open": _r(w["open"].iloc[0], 6), "end_close": _r(w["close"].iloc[-1], 6),
               "window_return_pct": _r(100 * (w["close"].iloc[-1] / w["open"].iloc[0] - 1), 1),
               "high": _r(w["high"].max(), 6), "high_day": str(w["high"].idxmax().date()),
               "low": _r(w["low"].min(), 6), "low_day": str(w["low"].idxmin().date())}
        cc = w["close"]
        out["max_dd_pct_daily_close"] = _r(100 * (1 - cc / cc.cummax()).max(), 1)
        out["peak_to_trough_pct_high_low"] = _r(100 * (1 - w["low"].min() / w["high"].max()), 1) if w["low"].idxmin() > w["high"].idxmax() else None
        for m in months:
            g = w[w.index.strftime("%Y-%m") == m]
            if len(g):
                out[f"ret_{m}_pct"] = _r(100 * (g["close"].iloc[-1] / g["open"].iloc[0] - 1), 1)
        out["close_0930"] = _r(float(d["close"].get(pd.Timestamp("2026-09-30", tz="UTC"), np.nan)), 6)
        out["close_0831"] = _r(float(d["close"].get(pd.Timestamp("2026-08-31", tz="UTC"), np.nan)), 6)
        return out

    res["BTC"], res["ETH"] = ret_tab("BTCUSDT"), ret_tab("ETHUSDT")
    for name, syms in (("basket_main10", MAIN), ("basket_holdout10", HOLD), ("basket_alts18_ex_BTC_ETH", [s for s in ALL20 if s not in ("BTCUSDT", "ETHUSDT")])):
        tabs = [ret_tab(s) for s in syms]
        out = {"window_return_pct_mean": _r(np.mean([t["window_return_pct"] for t in tabs]), 1),
               "window_return_pct_min_max": [min(t["window_return_pct"] for t in tabs), max(t["window_return_pct"] for t in tabs)],
               "max_dd_pct_mean": _r(np.mean([t["max_dd_pct_daily_close"] for t in tabs]), 1)}
        for m in months:
            v = [t.get(f"ret_{m}_pct") for t in tabs if t.get(f"ret_{m}_pct") is not None]
            out[f"ret_{m}_pct_mean"] = _r(np.mean(v), 1)
        # equal-weight index of daily closes (rebased at the first open)
        idx = sum(win(px[s])["close"] / win(px[s])["open"].iloc[0] for s in syms) / len(syms)
        out["equal_weight_index_return_pct"] = _r(100 * (idx.iloc[-1] - 1), 1)
        out["equal_weight_index_max_dd_pct"] = _r(100 * (1 - idx / idx.cummax()).max(), 1)
        res[name] = out
    res["per_symbol_window_return_pct"] = {s: ret_tab(s)["window_return_pct"] for s in ALL20}
    for cur in ("BTC", "ETH"):
        dv = pd.read_parquet(os.path.join(ROOT, "dvol", f"{cur}.parquet")).set_index("ts")
        w = dv[(dv.index >= FWD_START)]
        out = {"min": _r(w["dvol_low"].min(), 1), "max": _r(w["dvol_high"].max(), 1), "mean": _r(w["dvol"].mean(), 1),
               "last": _r(w["dvol"].iloc[-1], 1), "last_ts": str(w.index[-1]),
               "mean_2025_01_to_2026_08": _r(dv[(dv.index >= IS_END) & (dv.index < FWD_START)]["dvol"].mean(), 1)}
        for m in months:
            g = w[w.index.strftime("%Y-%m") == m]
            if len(g):
                out[m] = {"min": _r(g["dvol_low"].min(), 1), "max": _r(g["dvol_high"].max(), 1), "mean": _r(g["dvol"].mean(), 1)}
        res[f"DVOL_{cur}"] = out
    # share of forward hours in the low-DVOL regime (as defined by the frozen filter) - explains the trade counts
    return res


def merge():
    out = {"created": pd.Timestamp.now(tz="UTC").strftime("%Y-%m-%dT%H:%M:%SZ"),
           "prereg": "research/forward_prereg.md", "risk_usd_per_R": RISK_USD}
    for p in ("P1", "P2", "P3", "registry", "market"):
        path = os.path.join(AN_DIR, p + ".json")
        if os.path.exists(path):
            out[p] = json.load(open(path))
    # equity curves -> csv; keep the JSON small
    rows = []
    for p in ("P1", "P2", "P3"):
        if p not in out:
            continue
        for u, b in out[p]["blocks"].items():
            m = b.get("mtm")
            if not m:
                continue
            for d, e in zip(m["days"], m["equity_R"]):
                rows.append({"candidate": p, "universe": u, "day_close": d, "equity_R": e, "equity_usd": round(e * RISK_USD, 2)})
            b["mtm"] = {k: v for k, v in m.items() if k not in ("days", "equity_R")}
    if "P1" in out:
        for k, r in out["P1"]["bot_replica"].items():
            for d, e in r["curve"]:
                rows.append({"candidate": "P1_bot_replica", "universe": k, "day_close": d, "equity_R": None, "equity_usd": round(e - EQUITY0, 2)})
            tr = pd.DataFrame(r.pop("trades"))
            r.pop("curve")
            if k == "capped_3pct_start_0901" and len(tr):
                tr.round(6).to_csv(os.path.join(RESULTS, "forward_trades_P1_bot_replica.csv"), index=False)
    pd.DataFrame(rows).to_csv(os.path.join(RESULTS, "forward_equity.csv"), index=False)
    path = os.path.join(RESULTS, "forward_analysis.json")
    with open(path, "w") as f:
        json.dump(out, f, indent=1)
    print("wrote", path, os.path.getsize(path))


PARTS = {"P1": part_P1, "P2": lambda: part_atr("P2"), "P3": lambda: part_atr("P3"), "registry": part_registry,
         "market": part_market}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--part", default=None)
    ap.add_argument("--parts", nargs="+", default=list(PARTS))
    a = ap.parse_args()
    os.makedirs(AN_DIR, exist_ok=True)
    if a.part == "merge":
        return merge()
    if a.part:
        res = PARTS[a.part]()
        with open(os.path.join(AN_DIR, a.part + ".json"), "w") as f:
            json.dump(res, f, default=str)
        return 0
    procs = []
    for p in a.parts:                                  # each part in a fresh process, at most 2 at a time
        procs.append((p, subprocess.Popen([sys.executable, "-m", "strategies.forward_analysis", "--part", p], cwd=HERE)))
        if len(procs) == 2:
            for name, pr in procs:
                print(name, "exit", pr.wait(), flush=True)
            procs = []
    for name, pr in procs:
        print(name, "exit", pr.wait(), flush=True)
    merge()
    return 0


if __name__ == "__main__":
    sys.exit(main())
