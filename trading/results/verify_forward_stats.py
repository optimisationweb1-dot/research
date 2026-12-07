"""verify_forward step 3: statistics, verdict rules, skill-vs-regime checks - recomputed on the
verifier's own trades (verify_forward_recompute.py must have run) with the verifier's own code.

    python3 results/verify_forward_stats.py [P1] [P2] [P3]

Writes results/verify_forward_stats_<P>.json. Nothing from strategies.forward_* is imported.
"""
import json
import math
import os
import sys

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import verify_forward_lib as L          # noqa: E402
import verify_forward_recompute as RC   # noqa: E402

OUT = RC.OUT
SEED = 4242
FWD_MS = RC.FWD_MS


def fwd(tr):
    return tr[tr["t_entry"] >= L.FWD_START] if len(tr) else tr


def fstat(tr):
    f = fwd(tr)
    if len(f) == 0:
        return {"n": 0, "avg_R": 0.0, "sum_R": 0.0, "long": 0.0, "short": 0.0}
    return {"n": int(len(f)), "avg_R": float(f["R"].mean()), "sum_R": float(f["R"].sum()),
            "long": float(f.loc[f["dir"] > 0, "R"].sum()), "short": float(f.loc[f["dir"] < 0, "R"].sum())}


def psum(act, draws):
    a = np.array([d["avg_R"] for d in draws])
    s = np.array([d["sum_R"] for d in draws])
    return {"draws": len(draws), "actual_avg_R": round(act["avg_R"], 4), "actual_sum_R": round(act["sum_R"], 2),
            "placebo_avg_R_mean": round(float(a.mean()), 4),
            "placebo_avg_R_p05_p95": [round(float(x), 3) for x in np.percentile(a, [5, 95])],
            "placebo_sum_R_mean": round(float(s.mean()), 2),
            "placebo_n_mean": round(float(np.mean([d["n"] for d in draws])), 1),
            "p_avg_R": round((1 + int((a >= act["avg_R"] - 1e-12).sum())) / (1 + len(a)), 4),
            "p_sum_R": round((1 + int((s >= act["sum_R"] - 1e-9).sum())) / (1 + len(s)), 4),
            "placebo_long_sum_mean": round(float(np.mean([d["long"] for d in draws])), 2),
            "placebo_short_sum_mean": round(float(np.mean([d["short"] for d in draws])), 2)}


def block(tr, trh):
    _, o, f = L.split(tr)
    _, oh, fh = L.split(trh)
    pooled = pd.concat([o, f])
    pooled_h = pd.concat([oh, fh])
    b = {"OOS": L.stats(o), "FWD": L.stats(f), "FWD_harsh": L.stats(fh), "POOLED": L.stats(pooled),
         "POOLED_harsh": L.stats(pooled_h), "FWD_no_end": L.stats(f[f["reason"] != "end"]),
         "FWD_end_n": int((f["reason"] == "end").sum()), "FWD_end_sum_R": round(float(f.loc[f["reason"] == "end", "R"].sum()), 2),
         "FWD_long": L.stats(f[f["dir"] > 0]), "FWD_short": L.stats(f[f["dir"] < 0]),
         "POOLED_no_end": L.stats(pooled[pooled["reason"] != "end"]),
         "ci_FWD": L.boot_ci(f), "ci_POOLED": L.boot_ci(pooled), "ci_OOS": L.boot_ci(o),
         "by_month": {k: [int(len(g)), round(float(g["R"].sum()), 1)] for k, g in f.groupby(f["t_entry"].dt.strftime("%Y-%m"))},
         "exit_reasons": {k: int(v) for k, v in f["reason"].value_counts().items()}}
    # weekly sums: how concentrated is the forward result
    wk = pd.Series(f["R"].to_numpy(), index=pd.DatetimeIndex(L._keys(f["t_entry"], "W"), tz="UTC")).groupby(level=0).agg(["sum", "count"])
    wlab = (f["t_entry"].dt.tz_convert("UTC").dt.normalize() - pd.to_timedelta(f["t_entry"].dt.tz_convert("UTC").dt.day_of_week, unit="D"))
    wk_lab = pd.Series(f["R"].to_numpy(), index=wlab.dt.strftime("%Y-%m-%d").to_numpy()).groupby(level=0).agg(["sum", "count"])
    assert len(wk_lab) == len(wk)                         # same grouping, readable labels (the int keys can be us or ns)
    b["FWD_weeks"] = {k: [round(float(r["sum"]), 2), int(r["count"])] for k, r in wk_lab.iterrows()}
    b["FWD_weeks_negative"] = int((wk["sum"] < 0).sum())
    b["FWD_weeks_total"] = int(len(wk))
    # leave-one-week-out range of the forward mean
    tot, n = f["R"].sum(), len(f)
    loo = [(tot - r["sum"]) / (n - r["count"]) for _, r in wk.iterrows() if n - r["count"] > 0]
    b["FWD_avg_R_leave_one_week_out_min_max"] = [round(float(min(loo)), 3), round(float(max(loo)), 3)] if loo else None
    return b


def diff_week(a, b):
    """Difference of forward means, SE from week clusters over the union of both trade sets."""
    a, b = fwd(a), fwd(b)
    ma, mb = a["R"].mean(), b["R"].mean()
    ka, kb = L._keys(a["t_entry"], "W"), L._keys(b["t_entry"], "W")
    ea = pd.Series((a["R"].to_numpy() - ma) / len(a)).groupby(ka).sum()
    eb = pd.Series((b["R"].to_numpy() - mb) / len(b)).groupby(kb).sum()
    e = ea.sub(eb, fill_value=0.0).to_numpy()
    G = len(e)
    se = math.sqrt((e ** 2).sum() * G / (G - 1))
    return {"n_a": int(len(a)), "n_b": int(len(b)), "avg_a": round(float(ma), 4), "avg_b": round(float(mb), 4),
            "diff": round(float(ma - mb), 4), "t_week": round(float((ma - mb) / se), 2)}


def funding_R(tr):
    """Funding P&L in R per trade: -dir * sum(rate over settlements in (t_entry, t_exit]) / (risk/entry)."""
    out, cov = [], []
    cache = {}
    for r in tr.itertuples(index=False):
        if r.symbol not in cache:
            f = pd.read_parquet(os.path.join(L.DATA, "funding", f"{r.symbol}.parquet"))
            cache[r.symbol] = (f["ts"].dt.floor("min").dt.tz_convert("UTC").dt.tz_localize(None)
                               .to_numpy("datetime64[ms]").astype(np.int64), f["funding"].to_numpy(float))
        ts, fr = cache[r.symbol]
        a = np.searchsorted(ts, r.t_entry.value // 10 ** 6, "right")
        b = np.searchsorted(ts, r.t_exit.value // 10 ** 6, "right")
        out.append(-r.dir * fr[a:b].sum() / (abs(r.entry - r.stop) / r.entry))
        cov.append(r.t_exit.value // 10 ** 6 <= ts[-1] + 8 * 3600 * 1000)
    return np.array(out), np.array(cov)


# ================================================================ P1

def stats_P1():
    tr = pd.read_parquet(os.path.join(OUT, "P1_base.parquet"))
    trh = pd.read_parquet(os.path.join(OUT, "P1_harsh.parquet"))
    res = {"blocks": {}}
    uni = {"all20": L.ALL20, "main": L.MAIN, "holdout": L.HOLD}
    for u, syms in uni.items():
        res["blocks"][u] = block(tr[tr["symbol"].isin(syms)], trh[trh["symbol"].isin(syms)])
    f = fwd(tr)
    fr, cov = funding_R(f)
    res["funding"] = {"sum_R": round(float(fr.sum()), 3), "incomplete": int((~cov).sum())}
    # OOS trades that were still open on 2026-09-01: how much of the "OOS" P&L was earned inside the forward window
    _, o, _ = L.split(tr)
    stradd = o[o["t_exit"] >= L.FWD_START]
    res["oos_trades_exiting_in_fwd_window"] = {"n": int(len(stradd)), "sum_R_real_exit": round(float(stradd["R"].sum()), 2),
                                               "dirs": stradd["dir"].value_counts().to_dict()}
    B = {s: L.bars(s, "1d") for s in L.ALL20}
    Z = {s: RC.p1_signals(B[s]) for s in L.ALL20}
    # sum R of those trades as the September run saw them (bars cut at 2026-09-01, 'end' mark)
    sept = pd.concat([RC.p1_run(RC.cut(B[s], FWD_MS), Z[s][0], Z[s][1], sym=s) for s in L.ALL20], ignore_index=True)
    so = sept[sept["t_entry"] >= L.IS_END]
    res["oos_trades_exiting_in_fwd_window"]["OOS_sum_R_as_of_sept"] = round(float(so["R"].sum()), 2)
    res["oos_trades_exiting_in_fwd_window"]["OOS_sum_R_real_exits"] = round(float(o["R"].sum()), 2)
    res["oos_trades_exiting_in_fwd_window"]["OOS_t_week_as_of_sept"] = L.stats(so)["t_week"]
    # ---- always short / long, same stop, same costs, 60-day time exit, re-entry when flat
    res["always_side"] = {}
    on_from = FWD_MS - L.MS["1d"]
    for mode in ("always_short", "always_long"):
        t = pd.concat([RC.p1_run(B[s], Z[s][0], Z[s][1], sym=s, mode=mode, on_from=on_from) for s in L.ALL20], ignore_index=True)
        for u, syms in uni.items():
            g = fwd(t[t["symbol"].isin(syms)])
            res["always_side"][f"{mode}_{u}"] = {**L.stats(g), "n_end": int((g["reason"] == "end").sum()),
                                                 "end_sum_R": round(float(g.loc[g["reason"] == "end", "R"].sum()), 2)}
    # short-and-hold: ONE short per symbol at the 2026-09-01 open, same stop rule, no re-entry (pure regime bet)
    one = []
    for s in L.ALL20:
        z, dist = Z[s]
        i = int(np.searchsorted(B[s]["t"], on_from))
        sig = lambda k, i=i: -1 if k == i else 0
        stop = lambda k, d, s=s, dist=dist: B[s]["c"][k] * (1 + dist[k])
        one.append(L.sim_bars(B[s], sig, stop, None, None, None, symbol=s))
    one = pd.concat(one, ignore_index=True)
    res["one_short_at_0901_stop_only"] = {**L.stats(one), "reasons": one["reason"].value_counts().to_dict()}
    # ---- placebo: circular shift of z inside the forward window, same offset for all symbols, all offsets
    idx = {s: np.flatnonzero(B[s]["t"] >= FWD_MS) for s in L.ALL20}
    N = len(idx["BTCUSDT"])
    per = {s: [] for s in L.ALL20}
    for s in L.ALL20:
        z, dist = Z[s]
        for u in range(N):
            z2 = z.copy()
            z2[idx[s]] = np.roll(z[idx[s]], u)
            per[s].append(fwd(RC.p1_run(B[s], z2, dist, sym=s)))
    res["placebo_shift"] = {"N_offsets": N - 1}
    for u_name, syms in uni.items():
        pool = lambda u: fstat(pd.concat([per[s][u] for s in syms if len(per[s][u])], ignore_index=True))
        act = pool(0)
        draws = [pool(u) for u in range(1, N)]
        ps = psum(act, draws)
        # how dependent are neighbouring offsets (effective number of draws is far below N-1)
        a = np.array([d["avg_R"] for d in draws])
        ps["lag1_autocorr_of_placebo_avg_R"] = round(float(np.corrcoef(a[:-1], a[1:])[0, 1]), 3)
        ps["best_offsets"] = [int(i + 1) for i in np.argsort(-a)[:5]]
        ps["share_of_offsets_with_sum_R_gt_0"] = round(float((np.array([d["sum_R"] for d in draws]) > 0).mean()), 3)
        res["placebo_shift"][u_name] = ps
    # ---- concentration: which entry days / symbols carry the forward sum
    f = fwd(tr)
    res["top5_trades_sum_R"] = round(float(f["R"].nlargest(5).sum()), 2)
    res["open_at_end"] = {"n": int((f["reason"] == "end").sum()), "all_short": bool((f.loc[f["reason"] == "end", "dir"] < 0).all()),
                          "sum_R": round(float(f.loc[f["reason"] == "end", "R"].sum()), 2),
                          "entry_days": f.loc[f["reason"] == "end", "t_entry"].dt.strftime("%m-%d").value_counts().sort_index().to_dict()}
    # equity (sum of realised + unrealised R) at selected daily closes, to check "the whole result was made in three days"
    eq = {}
    for day in ("2026-09-30", "2026-10-31", "2026-11-30", "2026-12-02", "2026-12-03", "2026-12-04", "2026-12-05"):
        tclose = pd.Timestamp(day, tz="UTC").value // 10 ** 6 + L.MS["1d"]
        tot = 0.0
        for r in f.itertuples(index=False):
            te, tx = r.t_entry.value // 10 ** 6, r.t_exit.value // 10 ** 6
            if te >= tclose:
                continue
            if r.reason != "end" and tx < tclose:          # exit happened before this daily close
                tot += r.R
            else:
                b = B[r.symbol]
                c = b["c"][np.searchsorted(b["t"], tclose - L.MS["1d"])]
                tot += (r.dir * (c - r.entry) - r.entry * L.TAKER - c * L.TAKER) / abs(r.entry - r.stop)
        eq[day] = round(tot, 1)
    res["mtm_sum_R_at_close"] = eq
    v = res["blocks"]
    res["verdict"] = {u: L.verdict(v[u]["FWD"], v[u]["FWD_harsh"], v[u]["OOS"], v[u]["POOLED"],
                                   p_pl=res["placebo_shift"][u]["p_avg_R"]) for u in uni}
    return res


# ================================================================ P2 / P3 (ATR stop + target + max hold)

def fast_sim(B, sig, stop, tgt, max_hold, costs=(L.TAKER, L.MAKER, L.SLIP), symbol="", start=0):
    """Signal-to-signal simulator (same contract as lib.sim_bars, used for the many placebo runs;
    checked against sim_bars on the real signals in stats_atr)."""
    taker, maker, slip = costs
    t, o, h, l, c = B["t"], B["o"], B["h"], B["l"], B["c"]
    n = len(t)
    nz = np.flatnonzero((sig != 0) & np.isfinite(stop))
    nz = nz[nz >= start]
    out = []
    free = start                                   # first bar whose signal may be used
    for i in nz:
        if i < free or i >= n - 1:
            continue
        d = 1 if sig[i] > 0 else -1
        st, tg = stop[i], tgt[i]
        k0 = i + 1
        e = o[k0] * (1 + d * slip)
        if (d > 0 and e <= st) or (d < 0 and e >= st):
            continue
        k = k0
        while True:
            if (d > 0 and l[k] <= st) or (d < 0 and h[k] >= st):
                gap = k > k0 and ((d > 0 and o[k] < st) or (d < 0 and o[k] > st))
                px, ke, reason, fee = (o[k] if gap else st) * (1 - d * slip), k, "stop", taker
                break
            if (d > 0 and h[k] >= tg) or (d < 0 and l[k] <= tg):
                px, ke, reason, fee = tg, k, "target", maker
                break
            if k == n - 1:
                px, ke, reason, fee = c[k], k, "end", taker
                break
            if k - k0 + 1 >= max_hold:
                px, ke, reason, fee = o[k + 1] * (1 - d * slip), k + 1, "time", taker
                break
            k += 1
        out.append((symbol, d, t[k0], t[ke], e, st, px, reason, (d * (px - e) - e * taker - px * fee) / abs(e - st)))
        free = ke                                  # stop/target at bar k: signal at k usable; time exit at k+1: bar k+1 usable
    tr = pd.DataFrame(out, columns=["symbol", "dir", "t_entry", "t_exit", "entry", "stop", "exit", "reason", "R"])
    for k in ("t_entry", "t_exit"):
        tr[k] = pd.to_datetime(tr[k], unit="ms", utc=True)
    return tr


def p2_arrays(sym, variant="harm", src="level"):
    from live import crowd_bot as cb
    B = L.bars(sym, "4h")
    if src == "level":
        ts, v = L.metrics_series(sym, "count_long_short_ratio", variant)
        x = np.array([cb.ratio_at(ts, v, int(ti) + cb.BAR_MS) for ti in B["t"]])
    else:                                          # control twin: -log(close) instead of the crowd ratio
        x = 1.0 / B["c"]
    sig, stop, tgt = cb.signals(B["o"], B["h"], B["l"], B["c"], x)
    return B, sig, stop, tgt, L.atr14(B["h"], B["l"], B["c"])


def p3_arrays(sym, variant="harm", src="oi"):
    B, sig, stop, tgt, oi = RC.p3_frame(sym, variant)
    A = L.atr14(B["h"], B["l"], B["c"])
    if src == "impulse":                           # control: same 1-bar impulse without the OI condition
        c = B["c"]
        mv = np.r_[np.nan, (c[1:] - c[:-1])] / A
        with np.errstate(invalid="ignore"):
            up, dn = mv >= 2.0, mv <= -2.0
        up1 = up & ~np.r_[False, up[:-1]]
        dn1 = dn & ~np.r_[False, dn[:-1]] & ~up1
        sig = np.where(up1, 1.0, np.where(dn1, -1.0, 0.0))
        stop = np.where(up1, c - 2.0 * A, np.where(dn1, c + 2.0 * A, np.nan))
        tgt = np.where(up1, c + 3.0 * A, np.where(dn1, c - 3.0 * A, np.nan))
    return B, sig, stop, tgt, A


def stats_atr(pid):
    arrays, max_hold, stop_atr, rr = (p2_arrays, 18, 2.0, 2.0) if pid == "P2" else (p3_arrays, 24, 2.0, 1.5)
    res = {"blocks": {}}
    D = {s: arrays(s) for s in L.ALL20}
    base = pd.concat([fast_sim(D[s][0], D[s][1], D[s][2], D[s][3], max_hold, symbol=s) for s in L.ALL20], ignore_index=True)
    harsh = pd.concat([fast_sim(D[s][0], D[s][1], D[s][2], D[s][3], max_hold, costs=L.HARSH, symbol=s) for s in L.ALL20], ignore_index=True)
    stored = pd.read_parquet(os.path.join(OUT, f"{pid}_harm_base.parquet"))
    m = base.merge(stored, on=["symbol", "t_entry"], how="outer", suffixes=("", "_s"), indicator=True)
    res["fast_sim_vs_recompute_path"] = {"n_fast": int(len(base)), "n_stored": int(len(stored)), "both": int((m["_merge"] == "both").sum()),
                                         "max_abs_dR": float((m["R"] - m["R_s"]).abs().max())}
    uni = {"main": L.MAIN, "holdout": L.HOLD, "all20": L.ALL20}
    for u, syms in uni.items():
        res["blocks"][u] = block(base[base["symbol"].isin(syms)], harsh[harsh["symbol"].isin(syms)])
    rawD = {s: arrays(s, "raw") for s in L.ALL20}
    raw = pd.concat([fast_sim(rawD[s][0], rawD[s][1], rawD[s][2], rawD[s][3], max_hold, symbol=s) for s in L.ALL20], ignore_index=True)
    rawh = pd.concat([fast_sim(rawD[s][0], rawD[s][1], rawD[s][2], rawD[s][3], max_hold, costs=L.HARSH, symbol=s) for s in L.ALL20], ignore_index=True)
    res["blocks"]["main_raw"] = block(raw[raw["symbol"].isin(L.MAIN)], rawh[rawh["symbol"].isin(L.MAIN)])
    # ---- control
    C = {s: arrays(s, "harm", "price" if pid == "P2" else "impulse") for s in L.ALL20}
    ctl = pd.concat([fast_sim(C[s][0], C[s][1], C[s][2], C[s][3], max_hold, symbol=s) for s in L.ALL20], ignore_index=True)
    res["control"] = {u: L.stats(fwd(ctl[ctl["symbol"].isin(syms)])) for u, syms in uni.items()}
    res["control_OOS_main"] = L.stats(L.split(ctl[ctl["symbol"].isin(L.MAIN)])[1])
    res["vs_control_main"] = diff_week(base[base["symbol"].isin(L.MAIN)], ctl[ctl["symbol"].isin(L.MAIN)])
    # ---- funding line
    f = fwd(base[base["symbol"].isin(L.MAIN)])
    fr, cov = funding_R(f)
    res["funding_main"] = {"sum_R": round(float(fr.sum()), 3), "incomplete": int((~cov).sum())}
    res["FWD_to_1130_main"] = L.stats(f[f["t_entry"] < pd.Timestamp("2026-12-01", tz="UTC")])
    # ---- placebo machinery on the forward window; real signals before the window (state at window start is real)
    warm = pd.Timestamp("2026-07-01", tz="UTC").value // 10 ** 6
    W = {}
    for s in L.ALL20:
        B, sig, stop, tgt, A = D[s]
        i0 = int(np.searchsorted(B["t"], warm))
        Bw = {k: v[i0:] for k, v in B.items()}
        idx = np.flatnonzero(Bw["t"] >= FWD_MS)
        W[s] = (Bw, sig[i0:].copy(), stop[i0:].copy(), tgt[i0:].copy(), A[i0:], idx)
    N = len(W["BTCUSDT"][5])

    def run(syms, fn):
        parts = []
        for s in syms:
            Bw, sig, stop, tgt, A, idx = W[s]
            d = fn(s, sig[idx])
            c = Bw["c"][idx]
            sg, sp, tg = sig.copy(), stop.copy(), tgt.copy()
            sg[idx] = d
            sp[idx] = np.where(d != 0, c - d * stop_atr * A[idx], np.nan)
            tg[idx] = np.where(d != 0, c + d * rr * stop_atr * A[idx], np.nan)
            parts.append(fast_sim(Bw, sg, sp, tg, max_hold, symbol=s))
        return pd.concat(parts, ignore_index=True)

    rng = np.random.default_rng(SEED)
    res["placebo_shift"], res["placebo_random_bars"], res["always_side"] = {"N_bars": N}, {}, {}
    for u, syms in (("main", L.MAIN), ("holdout", L.HOLD)):
        act = fstat(run(syms, lambda s, d: d))
        res.setdefault("window_resim_check", {})[u] = {"n": act["n"], "sum_R": round(act["sum_R"], 3),
                                                       "full_history_n": res["blocks"][u]["FWD"]["n"],
                                                       "full_history_sum_R": res["blocks"][u]["FWD"]["sum_R"]}
        offs = np.arange(1, N) if N <= 600 else rng.choice(np.arange(1, N), size=500, replace=False)
        draws = [fstat(run(syms, lambda s, d, k=int(k): np.roll(d, k))) for k in offs]
        ps = psum(act, draws)
        ps["offsets"] = "all %d" % (N - 1) if N <= 600 else "500 random of %d" % (N - 1)
        res["placebo_shift"][u] = ps

        def rnd(s, d):
            out = np.zeros(len(d))
            k = np.flatnonzero(d != 0)
            out[rng.choice(len(d), size=len(k), replace=False)] = d[k]
            return out
        res["placebo_random_bars"][u] = psum(act, [fstat(run(syms, rnd)) for _ in range(300)])
        for mode, sgn in (("always_short", -1.0), ("always_long", 1.0)):
            res["always_side"][f"{mode}_{u}"] = L.stats(fwd(run(syms, lambda s, d, sgn=sgn: np.abs(d) * sgn)))
    v = res["blocks"]
    res["verdict"] = {"main": L.verdict(v["main"]["FWD"], v["main"]["FWD_harsh"], v["main"]["OOS"], v["main"]["POOLED"],
                                        p_pl=res["placebo_shift"]["main"]["p_avg_R"], m_ctl=res["control"]["main"]["avg_R"]),
                      "holdout": L.verdict(v["holdout"]["FWD"], v["holdout"]["FWD_harsh"], v["holdout"]["OOS"], v["holdout"]["POOLED"],
                                           p_pl=res["placebo_shift"]["holdout"]["p_avg_R"]),
                      "main_raw": L.verdict(v["main_raw"]["FWD"], v["main_raw"]["FWD_harsh"], v["main_raw"]["OOS"],
                                            v["main_raw"]["POOLED"], primary=False)}
    return res


if __name__ == "__main__":
    for p in (sys.argv[1:] or ["P1", "P2", "P3"]):
        r = stats_P1() if p == "P1" else stats_atr(p)
        with open(os.path.join(L.HERE, f"verify_forward_stats_{p}.json"), "w") as fh:
            json.dump(r, fh, indent=1, default=str)
        print(p, "done", flush=True)
