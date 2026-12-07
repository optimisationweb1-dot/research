"""Independent verification of the evidence_h1_h3 outputs (written after the single OOS/FWD read).

Nothing here selects or changes a variant. It re-derives, with separately written code, numbers that
are already stored in results/evidence_h1_h3_stage{1,2}_*.json and in the Stage 2 trade files:

  A. H1 standardized fade slope (FRI class, 60 and 120 min) by timestamp look-ups instead of positions,
     with its own cluster-robust standard error.
  B. H3 pooled slope of the 8h return on the scaled M=12 opening-imbalance sum (panel of 6 and BTC alone),
     with its own week-cluster and Bartlett-HAC standard errors.
  C. Stage 2 trades of the two primary candidate configs re-simulated by a small event loop
     (no bt.engine code) and compared trade by trade with the stored engine trades.
  D. Diagnostics that explain the gap between the Stage 1 slope and the engine result for H3
     (signal mean, long/short split, overlapping vs engine sample, gross vs net).

    cd trading && python3 -m strategies.evidence_h1_h3_verify
Output: results/evidence_h1_h3_verify.json
"""
import json
import math
import os

import numpy as np
import pandas as pd

from bt.data import ROOT, load

from .evidence_h1_h3_common import H3_PAPER, MAIN10, PERIODS, RESULTS, mean_report, rnd

TRADES_DIR = os.path.join(ROOT, "evidence_h1_h3")
TAKER, SLIP = 0.0005, 0.0002          # base cost scenario of bt.runner.COST_SCENARIOS


def _ts(s):
    return pd.Timestamp(s, tz="UTC")


def _cluster_t(X, y, groups, j):
    """OLS coefficient j with a CR1 (G/(G-1)) cluster-robust t; plain numpy, written independently."""
    X, y = np.asarray(X, float), np.asarray(y, float)
    beta, *_ = np.linalg.lstsq(X, y, rcond=None)
    e = y - X @ beta
    bread = np.linalg.inv(X.T @ X)
    codes, _ = pd.factorize(np.asarray(groups))
    G = codes.max() + 1
    meat = np.zeros((X.shape[1], X.shape[1]))
    for g in range(G):
        s = (X[codes == g] * e[codes == g][:, None]).sum(axis=0)
        meat += np.outer(s, s)
    V = bread @ meat @ bread * G / (G - 1)
    return float(beta[j]), float(beta[j] / math.sqrt(V[j, j])), int(len(y)), int(G)


# ------------------------------------------------------------------------------------------ A. H1

def h1_rows(sym, period):
    from .options_expiry_calendar import load_calendar
    start, end = map(_ts, PERIODS[period])
    cal = load_calendar("ETH" if sym.startswith("ETH") else "BTC")
    cal = cal[cal["cls"].isin(["W", "M", "Q"])]
    df = load(sym, "5m")
    o = df["open"]
    lr = np.log(df["close"] / df["close"].shift(1))
    m5 = pd.Timedelta(minutes=5)
    out = []
    for d in pd.DatetimeIndex(cal["date"]).tz_convert("UTC"):
        t8 = d + pd.Timedelta(hours=8)
        if not (start <= t8 < end):
            continue
        t7 = t8 - pd.Timedelta(hours=1)
        win = lr.loc[t7 - 288 * m5: t7 - m5]                 # 288 returns, the last one closes at 07:00
        need = [t7, t8, t8 + 12 * m5, t8 + 24 * m5]
        if len(win) != 288 or win.isna().any() or any(t not in o.index for t in need):
            continue
        if t8 + 24 * m5 >= end:                              # the forward return must stay inside the period
            continue
        sig = float(win.std())
        zpre = np.clip(math.log(o[t8] / o[t7]) / (sig * math.sqrt(12)), -5, 5)
        out.append({"sym": sym, "day": d, "z_pre": zpre,
                    "z_post60": np.clip(math.log(o[t8 + 12 * m5] / o[t8]) / (sig * math.sqrt(12)), -5, 5),
                    "z_post120": np.clip(math.log(o[t8 + 24 * m5] / o[t8]) / (sig * math.sqrt(24)), -5, 5)})
    return pd.DataFrame(out)


def verify_h1():
    res = {}
    for period in PERIODS:
        saved = json.load(open(os.path.join(RESULTS, f"evidence_h1_h3_stage1_H1_{period}.json")))["variants"]
        d = pd.concat([h1_rows(s, period) for s in ("BTCUSDT", "ETHUSDT")], ignore_index=True)
        X = np.column_stack([np.ones(len(d)), (d["sym"] == "ETHUSDT").astype(float), d["z_pre"]])
        for h in (60, 120):
            b, t, n, g = _cluster_t(X, d[f"z_post{h}"], d["day"], 2)
            sv = saved[f"H1-A-FRI-{h}"]["stats"]["pooled"]
            res[f"{period}_H1-A-FRI-{h}"] = {"indep_b": rnd(b, 5), "indep_t_day": rnd(t, 2), "n": n, "days": g,
                                             "saved_b": sv.get("b"), "saved_t_day": sv.get("t_day"), "saved_n": sv.get("n"),
                                             "match": bool(sv.get("b") is not None and abs(b - sv["b"]) < 1e-4
                                                           and abs(t - sv["t_day"]) < 0.011)}
    return res


# ------------------------------------------------------------------------------------------ B. H3

def h3_series(sym):
    """Quarter-hour rows by timestamp filter: scaled signal z (M=12), sigma of 1m returns, 8h forward return."""
    df = load(sym, "1m")
    vol = df["volume"]
    q = ((2.0 * df["buy_vol"] - vol) / vol).where(vol > 0, 0.0)
    qb = q[df.index.minute % 15 == 0]
    s = qb.rolling(12, min_periods=12).sum()
    z = s / s.rolling(2880, min_periods=960).std().shift(1)
    t_in = qb.index + pd.Timedelta(minutes=1)
    t_out = t_in + pd.Timedelta(hours=8)
    o = df["open"]
    y = 1e4 * (np.log(o.reindex(t_out).to_numpy()) - np.log(o.reindex(t_in).to_numpy()))
    return df[["open", "high", "low", "close"]], pd.DataFrame({"z": z.to_numpy(), "y": y, "t_out": t_out}, index=qb.index)


def _h3_slope(frames, period, lag=48):
    start, end = map(_ts, PERIODS[period])
    xs, ys, ts_ = [], [], []
    for f in frames:
        g = f[(f.index >= start) & (f.index < end) & (f["t_out"] < end)]      # same rule as a load(end=period end)
        g = g[np.isfinite(g["z"]) & np.isfinite(g["y"])]
        xs.append(g["z"].to_numpy() - g["z"].mean())
        ys.append(g["y"].to_numpy() - g["y"].mean())
        ts_.append(g.index)
    x, y = np.concatenate(xs), np.concatenate(ys)
    t = pd.DatetimeIndex(np.concatenate([np.asarray(i.as_unit("ns").asi8) for i in ts_]), tz="UTC")
    sxx = float(x @ x)
    b = float(x @ y) / sxx
    u = pd.Series(x * (y - b * x))
    wk = t.floor("1D") - pd.to_timedelta(t.day_of_week, unit="D")
    sw = u.groupby(np.asarray(wk.asi8)).sum().to_numpy()
    se_w = math.sqrt(float(sw @ sw) * len(sw) / (len(sw) - 1)) / sxx
    # Bartlett HAC on the score summed over symbols per quarter-hour stamp, zeros where a stamp is missing
    g = u.groupby(np.asarray(t.asi8)).sum()
    grid = pd.date_range(t.min(), t.max(), freq="15min")
    gv = g.reindex(grid.as_unit("ns").asi8).fillna(0.0).to_numpy()
    v = float(gv @ gv) + sum(2.0 * (1 - l / (lag + 1.0)) * float(gv[l:] @ gv[:-l]) for l in range(1, lag + 1))
    return {"b": b, "t_week": b / se_w, "t_hac": b / (math.sqrt(v) / sxx), "n": int(len(x))}


def verify_h3(frames):
    res = {}
    for period in PERIODS:
        saved = json.load(open(os.path.join(RESULTS, f"evidence_h1_h3_stage1_H3_{period}.json")))["variants"]["H3-M12-h8"]
        for name, syms, sv in (("panel6", H3_PAPER, saved["panel6"]), ("BTC", ["BTCUSDT"], saved["by_symbol"]["BTCUSDT"])):
            o = _h3_slope([frames[s][1] for s in syms], period)
            res[f"{period}_H3-M12-h8_{name}"] = {
                "indep_b": rnd(o["b"], 4), "indep_t_week": rnd(o["t_week"], 2), "indep_t_hac": rnd(o["t_hac"], 2), "n": o["n"],
                "saved_b": sv["b"], "saved_t_week": sv["t_week"], "saved_t_hac": sv["t_hac"], "saved_n": sv["n"],
                "match": bool(abs(o["b"] - sv["b"]) < 2e-3 and abs(o["t_week"] - sv["t_week"]) < 0.011
                              and abs(o["t_hac"] - sv["t_hac"]) < 0.011)}
    return res


# ------------------------------------------------------------------------------------------ C. trades

def _exit_scan(o, h, l, k0, d, stop, hold):
    """Exit of a market position opened at open[k0]: stop first (also on the entry bar), else time exit."""
    n = len(o)
    if (d > 0 and l[k0] <= stop) or (d < 0 and h[k0] >= stop):
        return stop * (1 - d * SLIP), k0, "stop"
    last = min(k0 + hold - 1, n - 1)
    seg_l, seg_h = l[k0 + 1:last + 1], h[k0 + 1:last + 1]
    hit = np.flatnonzero(seg_l <= stop) if d > 0 else np.flatnonzero(seg_h >= stop)
    if len(hit):
        k = k0 + 1 + int(hit[0])
        gap = (d > 0 and o[k] < stop) or (d < 0 and o[k] > stop)
        return (o[k] if gap else stop) * (1 - d * SLIP), k, "stop"
    if k0 + hold > n - 1:
        return None                                           # still open at the end of the data: not compared
    return o[k0 + hold] * (1 - d * SLIP), k0 + hold, "time"


def _trade(idx, o, h, l, t, d, stop, hold):
    k0 = t + 1
    entry = o[k0] * (1 + d * SLIP)
    if (d > 0 and entry <= stop) or (d < 0 and entry >= stop):
        return None
    ex = _exit_scan(o, h, l, k0, d, stop, hold)
    if ex is None:
        return None
    px, k, reason = ex
    gross = d * (px - entry)
    fees = TAKER * (entry + px)
    return {"t_entry": idx[k0], "dir": d, "R": (gross - fees) / abs(entry - stop), "exit_k": k, "reason": reason,
            "net_bps": 1e4 * (gross - fees) / entry, "raw_bps": 1e4 * d * math.log(o[k] / o[k0]) if reason == "time" else np.nan}


def sim_h1(sym, hold_min=60, k=1.0):
    from .options_expiry_calendar import load_calendar
    cal = load_calendar("ETH" if sym.startswith("ETH") else "BTC")
    fri = set(pd.DatetimeIndex(cal[cal["cls"].isin(["W", "M", "Q"])]["date"]).tz_convert("UTC").as_unit("ns").asi8)
    df = load(sym, "5m")
    idx = df.index
    o, h, l, c = (df[x].to_numpy(float) for x in ("open", "high", "low", "close"))
    lr = np.log(df["close"] / df["close"].shift(1))
    pos = {t: i for i, t in enumerate(idx)}
    day_ns = np.asarray(idx.floor("1D").as_unit("ns").asi8)
    out = []
    for i in np.flatnonzero((idx.hour == 7) & (idx.minute == 55)):
        if day_ns[i] not in fri:
            continue
        t7 = idx[i] - pd.Timedelta(minutes=55)
        j = pos.get(t7)
        if j is None or j != i - 11 or j < 288:
            continue
        win = lr.iloc[j - 288:j]                              # 288 returns ending with the 06:55 bar
        if win.isna().any() or idx[j - 288] != t7 - pd.Timedelta(minutes=5 * 288):
            continue
        sig = float(win.std())
        z = math.log(c[i] / o[j]) / (sig * math.sqrt(12))
        if not abs(z) >= k:
            continue
        d = -1 if z > 0 else 1
        stop = c[i] * (1 - d * 3.0 * sig * math.sqrt(hold_min / 5))
        tr = _trade(idx, o, h, l, i, d, stop, hold_min // 5)
        if tr:
            out.append(tr)
    return pd.DataFrame(out)


def sim_h3(df, f, hold_h=8, k=1.0):
    idx = df.index
    o, h, l, c = (df[x].to_numpy(float) for x in ("open", "high", "low", "close"))
    sig1 = np.log(df["close"] / df["close"].shift(1)).rolling(1440, min_periods=1440).std().to_numpy()
    z = f["z"].reindex(idx).to_numpy()
    cand = np.flatnonzero(np.isfinite(z) & (np.abs(z) >= k) & np.isfinite(sig1))
    out, free_from, hold = [], 0, hold_h * 60
    for t in cand:
        if t < free_from or t >= len(idx) - 1:
            continue
        d = 1 if z[t] > 0 else -1
        stop = c[t] * (1 - d * 3.0 * sig1[t] * math.sqrt(hold))
        tr = _trade(idx, o, h, l, t, d, stop, hold)
        if tr is None:
            if t + 1 + hold > len(idx) - 1:
                break
            continue
        tr["z"] = float(z[t])
        out.append(tr)
        free_from = max(tr["exit_k"], t + 1)
    return pd.DataFrame(out)


def _compare(mine, stored):
    ns_ = lambda x: pd.DatetimeIndex(x).tz_convert("UTC").as_unit("ns").asi8
    mine = mine.assign(t_entry=ns_(mine["t_entry"]))
    stored = stored[["t_entry", "dir", "R", "reason"]].assign(t_entry=ns_(stored["t_entry"]))
    m = mine.merge(stored, on="t_entry", how="outer", suffixes=("", "_eng"), indicator=True)
    both = m[m["_merge"] == "both"]
    bad = both[(both["dir"] != both["dir_eng"]) | ((both["R"] - both["R_eng"]).abs() > 1e-9)]
    return {"mine": int(len(mine)), "engine": int(len(stored)), "matched": int(len(both)),
            "only_mine": int((m["_merge"] == "left_only").sum()), "only_engine": int((m["_merge"] == "right_only").sum()),
            "dir_or_R_mismatch": int(len(bad)), "max_abs_R_diff": rnd(float((both["R"] - both["R_eng"]).abs().max()), 12)}


def verify_trades(frames):
    res = {}
    t1 = pd.read_parquet(os.path.join(TRADES_DIR, "trades_H1.parquet"))
    for hold in (60, 120):
        cfg = f"H1_clsFRI_pre_min60_hold{hold}_k1.0"
        st = t1[(t1["cfg"] == cfg) & (t1["cost"] == "base") & (t1["reason"] != "end")]
        tot = {"mine": 0, "engine": 0, "matched": 0, "only_mine": 0, "only_engine": 0, "dir_or_R_mismatch": 0}
        for s in MAIN10:
            r = _compare(sim_h1(s, hold), st[st["symbol"] == s])
            for kk in tot:
                tot[kk] += r[kk]
        res[cfg] = tot
    t3 = pd.read_parquet(os.path.join(TRADES_DIR, "trades_H3.parquet"))
    cfg = "H3_M12_hold8_k1.0"
    st = t3[(t3["cfg"] == cfg) & (t3["cost"] == "base") & (t3["reason"] != "end")]
    tot = {"mine": 0, "engine": 0, "matched": 0, "only_mine": 0, "only_engine": 0, "dir_or_R_mismatch": 0}
    sims = {}
    for s in MAIN10:
        if s not in frames:
            frames[s] = h3_series(s)
        sims[s] = sim_h3(*frames[s])
        r = _compare(sims[s], st[st["symbol"] == s])
        for kk in tot:
            tot[kk] += r[kk]
    res[cfg] = tot
    # structural checks on the stored trades of the candidate config
    te, tx = pd.DatetimeIndex(st["t_entry"]), pd.DatetimeIndex(st["t_exit"])
    timed = (st["reason"] == "time").to_numpy()
    res[cfg + "_structure"] = {
        "entry_minute_mod15_values": sorted(set(int(v) for v in te.minute % 15)),
        "time_exits_hold_minutes": sorted(set(int(v) for v in ((tx - te)[timed] / pd.Timedelta(minutes=1)))),
        "overlapping_trades": int(sum(int((g.sort_values("t_entry")["t_entry"].iloc[1:].to_numpy()
                                           < g.sort_values("t_entry")["t_exit"].iloc[:-1].to_numpy()).sum())
                                      for _, g in st.groupby("symbol")))}
    return res, sims


# ------------------------------------------------------------------------------------------ D. diagnostics

def _per(t):
    return np.where(t < _ts("2025-01-01"), "IS", np.where(t < _ts("2026-09-01"), "OOS", "FWD"))


def diagnostics(frames, sims):
    """Why a positive Stage 1 slope does not become a positive gross engine return (H3, M=12, 8h, k=1)."""
    out = {}
    # (1) every quarter hour (overlapping sample), paper universe, IS only: signal mean and rule return
    rows = []
    for s in H3_PAPER:
        f = frames[s][1]
        f = f[(f.index >= _ts("2023-01-01")) & (f["t_out"] < _ts("2025-01-01")) & np.isfinite(f["z"]) & np.isfinite(f["y"])]
        rows.append(f.assign(sym=s))
    a = pd.concat(rows)
    act = a[a["z"].abs() >= 1.0]
    sy = np.sign(act["z"]) * act["y"]
    out["IS_all_quarter_hours_paper6"] = {
        "n": int(len(a)), "mean_z": rnd(a["z"].mean(), 3), "share_abs_z_ge_1": rnd((a["z"].abs() >= 1).mean(), 3),
        "mean_abs_z_when_active": rnd(act["z"].abs().mean(), 3),
        "share_short_when_active": rnd((act["z"] < 0).mean(), 3),
        "rule_gross_bps_all": rnd(sy.mean(), 2), "rule_gross_bps_long": rnd(sy[act["z"] > 0].mean(), 2),
        "rule_gross_bps_short": rnd(sy[act["z"] < 0].mean(), 2),
        "mean_y_bps_unconditional": rnd(a["y"].mean(), 2),
        "rule_gross_bps_all_minus_drift": rnd((np.sign(act["z"]) * (act["y"] - a["y"].mean())).mean(), 2)}
    out["IS_all_quarter_hours_paper6"].update({k: v for k, v in mean_report(sy.to_numpy(), act.index).items()
                                               if k in ("t_naive", "t_day", "t_week")})
    # (1b) IS only: the same rule on 33 fixed-phase non-overlapping subsamples (every 33rd quarter hour = 8h15m)
    ph = []
    for k in range(33):
        sub = pd.concat([g.iloc[k::33] for _, g in a.groupby("sym")])
        sub = sub[sub["z"].abs() >= 1.0]
        ph.append(float((np.sign(sub["z"]) * sub["y"]).mean()))
    out["IS_fixed_phase_nonoverlapping_subsamples"] = {"phases": 33, "mean": rnd(np.mean(ph), 2), "sd": rnd(np.std(ph), 2),
                                                       "min": rnd(min(ph), 2), "max": rnd(max(ph), 2)}
    # (1c) IS only: first active stamp of an episode vs a continuing one (previous quarter hour active, same sign)
    on = []
    for _, g in a.groupby("sym"):
        prev = np.sign(g["z"].shift(1)) * (g["z"].shift(1).abs() >= 1.0)
        g = g[g["z"].abs() >= 1.0].assign(onset=(prev != np.sign(g["z"]))[g["z"].abs() >= 1.0])
        on.append(g)
    on = pd.concat(on)
    on["g"] = np.sign(on["z"]) * on["y"]
    out["IS_onset_vs_continuing"] = {("onset" if k else "continuing"): {"n": int(len(g)), "gross_bps": rnd(g["g"].mean(), 2)}
                                     for k, g in on.groupby("onset")}
    # (1d) IS only: the entries the engine actually took, valued at the plain 8h return (no stop, no costs)
    rows = []
    for s in H3_PAPER:
        e = sims[s][pd.DatetimeIndex(sims[s]["t_entry"]) < _ts("2025-01-01")]
        f = frames[s][1].reindex(pd.DatetimeIndex(e["t_entry"]) - pd.Timedelta(minutes=1))
        rows.append(pd.DataFrame({"t": pd.DatetimeIndex(e["t_entry"]), "g": e["dir"].to_numpy() * f["y"].to_numpy(),
                                  "absz": np.abs(f["z"].to_numpy()), "stop": (e["reason"] == "stop").to_numpy()}))
    e = pd.concat(rows, ignore_index=True)
    e = e[np.isfinite(e["g"])]
    m = mean_report(e["g"].to_numpy(), pd.DatetimeIndex(e["t"]))
    out["IS_engine_entries_plain_8h_return_paper6"] = {
        "n": int(len(e)), "gross_bps": rnd(e["g"].mean(), 2), "t_day": m.get("t_day"), "t_week": m.get("t_week"),
        "mean_abs_z": rnd(e["absz"].mean(), 3), "share_abs_z_below_1.5": rnd((e["absz"] < 1.5).mean(), 3),
        "gross_bps_of_trades_the_engine_stopped": rnd(e[e["stop"]]["g"].mean(), 1), "n_stopped": int(e["stop"].sum())}
    out["IS_all_quarter_hours_paper6"]["share_abs_z_below_1.5_when_active"] = rnd((act["z"].abs() < 1.5).mean(), 3)
    # (2) the engine sample (one position per symbol), all 10 symbols, by period and universe
    eng = pd.concat([v.assign(sym=s) for s, v in sims.items()], ignore_index=True)
    eng["per"] = _per(pd.DatetimeIndex(eng["t_entry"]))
    for uname, syms in (("paper6", H3_PAPER), ("main10", MAIN10)):
        for per, g in eng[eng["sym"].isin(syms)].groupby("per"):
            tm = g[g["reason"] == "time"]
            out[f"engine_{uname}_{per}"] = {
                "n": int(len(g)), "share_short": rnd((g["dir"] < 0).mean(), 3), "stop_share": rnd((g["reason"] == "stop").mean(), 4),
                "net_bps": rnd(g["net_bps"].mean(), 2), "net_bps_long": rnd(g[g["dir"] > 0]["net_bps"].mean(), 2),
                "net_bps_short": rnd(g[g["dir"] < 0]["net_bps"].mean(), 2),
                "raw_bps_time_exits": rnd(tm["raw_bps"].mean(), 2),
                "raw_bps_time_exits_long": rnd(tm[tm["dir"] > 0]["raw_bps"].mean(), 2),
                "raw_bps_time_exits_short": rnd(tm[tm["dir"] < 0]["raw_bps"].mean(), 2),
                "stop_trades_net_bps": rnd(g[g["reason"] == "stop"]["net_bps"].mean(), 2)}
    return out


def main():
    res = {"note": "verification and diagnostics only; no variant is selected from this file"}
    res["A_h1_slope"] = verify_h1()
    frames = {s: h3_series(s) for s in H3_PAPER}
    res["B_h3_slope"] = verify_h3(frames)
    res["C_trades"], sims = verify_trades(frames)
    res["D_h3_gap"] = diagnostics(frames, sims)
    res["run_utc"] = pd.Timestamp.now(tz="UTC").strftime("%Y-%m-%dT%H:%M:%SZ")
    with open(os.path.join(RESULTS, "evidence_h1_h3_verify.json"), "w") as f:
        json.dump(res, f, indent=1, default=str)
    print(json.dumps(res, indent=1, default=str))


if __name__ == "__main__":
    main()
