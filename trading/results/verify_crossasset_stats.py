"""verify_crossasset steps 4-6: statistics, placebo, robustness grid, costs/carry - all on the VERIFIER's own trades
(results/verify_crossasset_impl.py), never on the author's code.

  python3 results/verify_crossasset_stats.py base      -> stats for prereg + D1, both universes, 3 cost scenarios
  python3 results/verify_crossasset_stats.py placebo   -> 500 circular + 500 non-circular shift draws (realistic)
  python3 results/verify_crossasset_stats.py grid      -> K x z0 robustness table
  python3 results/verify_crossasset_stats.py extra     -> Q6 restore, carry, portfolio
Writes results/verify_crossasset_stats.json (merged per command).
"""
import json
import math
import os
import sys

import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import verify_crossasset_impl as V  # noqa: E402

OUT = os.path.join(ROOT, "results", "verify_crossasset_stats.json")
DATA = {m: V.load_close(m, ROOT) for m in V.PRIMARY + V.APPENDIX}


def save(key, obj):
    d = json.load(open(OUT)) if os.path.exists(OUT) else {}
    d[key] = obj
    json.dump(d, open(OUT, "w"), indent=1, default=float)


def trades(markets, scenario="realistic", K=72, z0=0.5, d1=False):
    out = []
    for m in markets:
        dt, c = DATA[m]
        out.append(V.run_market(m, ROOT, scenario, K=K, z0=z0, skip_raw_beyond=d1, close=c, dates=dt))
    t = pd.concat(out, ignore_index=True)
    t["month"] = pd.DatetimeIndex(t["t_entry"]).to_period("M").astype(str)
    t["week"] = pd.DatetimeIndex(t["t_entry"]).to_period("W").astype(str)
    t["year"] = pd.DatetimeIndex(t["t_entry"]).year
    return t


def cl_se(R, keys):
    R = np.asarray(R, float)
    e = pd.Series(R - R.mean()).groupby(np.asarray(keys)).sum().to_numpy()
    g = len(e)
    return math.sqrt((e ** 2).sum() * g / (g - 1)) / len(R), g


def boot_month(t, reps=2000, seed=11):
    rng = np.random.default_rng(seed)
    g = t.groupby("month")["R"].agg(["sum", "count"])
    s, n = g["sum"].to_numpy(), g["count"].to_numpy()
    idx = rng.integers(0, len(g), size=(reps, len(g)))
    means = s[idx].sum(1) / n[idx].sum(1)
    return [float(np.quantile(means, 0.025)), float(np.quantile(means, 0.975))]


def summary(t, boot=True):
    R = t["R"].to_numpy()
    n = len(R)
    sd = R.std(ddof=1)
    se_m, gm = cl_se(R, t["month"])
    se_w, _ = cl_se(R, t["week"])
    se_y, gy = cl_se(R, t["year"])
    mk = t.groupby("market")["R"].mean()
    e10 = t[t["year"] >= 2010]["R"]
    q = np.quantile(R, [0.05, 0.95])
    o = {"n": n, "mean": float(R.mean()), "median": float(np.median(R)), "sd": float(sd),
         "t_naive": float(R.mean() / (sd / math.sqrt(n))), "t_month": float(R.mean() / se_m), "t_week": float(R.mean() / se_w),
         "t_year": float(R.mean() / se_y), "months": gm, "years": gy,
         "se_inflation_month": float(se_m / (sd / math.sqrt(n))), "n_eff_month": float(n * ((sd / math.sqrt(n)) / se_m) ** 2),
         "share_mkts_pos": float((mk > 0).mean()), "n_mkts": int(len(mk)), "mean_by_market_equal_weight": float(mk.mean()),
         "mean_2010_2026": float(e10.mean()), "n_2010_2026": int(len(e10)),
         "t_month_2010_2026": float(e10.mean() / cl_se(e10.to_numpy(), t.loc[e10.index, "month"])[0]),
         "mean_pre2010": float(t[t["year"] < 2010]["R"].mean()),
         "mean_2010_2019": float(t[(t["year"] >= 2010) & (t["year"] < 2020)]["R"].mean()),
         "mean_2020_2026": float(t[t["year"] >= 2020]["R"].mean()),
         "mean_long": float(t[t["dir"] > 0]["R"].mean()), "mean_short": float(t[t["dir"] < 0]["R"].mean()),
         "winsor_5_95_mean": float(np.clip(R, q[0], q[1]).mean()),
         "trim_1pct_each_side_mean": float(np.sort(R)[int(0.01 * n):n - int(0.01 * n)].mean()),
         "win_rate": float((R > 0).mean()), "min_R": float(R.min()), "max_R": float(R.max()),
         "share_absR_gt10": float((np.abs(R) > 10).mean()),
         "typeA": int(t["typeA"].sum())}
    if boot:
        o["ci95_month_boot"] = boot_month(t)
    return o


def verdict(s_real, s_harsh, s_zero, p):
    S = [s_real["t_month"] >= 2.0, s_harsh["mean"] > 0, s_real["share_mkts_pos"] >= 0.6, p <= 0.05, s_real["mean_2010_2026"] > 0]
    C = [s_zero["mean"] <= 0, s_real["t_month"] <= -1.0, s_real["share_mkts_pos"] <= 0.35, p >= 0.90]
    v = "SUPPORTS" if all(S) else ("CONTRADICTS" if any(C) else "NEUTRAL")
    return {"S1..S5": S, "C1..C4": C, "verdict": v}


def cmd_base():
    res = {}
    for uni, mk in (("primary", V.PRIMARY), ("letter", V.LETTER)):
        for var, d1 in (("prereg", False), ("D1", True)):
            res[f"{uni}|{var}"] = {sc: summary(trades(mk, sc, d1=d1)) for sc in ("zero", "realistic", "harsh")}
            # per market (realistic)
            t = trades(mk, "realistic", d1=d1)
            pm = {}
            for m, g in t.groupby("market"):
                se, _ = cl_se(g["R"], g["month"])
                pm[m] = {"n": int(len(g)), "mean": float(g["R"].mean()), "t_month": float(g["R"].mean() / se),
                         "median": float(g["R"].median())}
            res[f"{uni}|{var}"]["per_market_realistic"] = pm
            # cross-market monthly correlation
            piv = t.pivot_table(index="month", columns="market", values="R", aggfunc="sum")
            cc = piv.corr(min_periods=24).to_numpy()
            iu = np.triu_indices_from(cc, 1)
            vals = cc[iu][~np.isnan(cc[iu])]
            res[f"{uni}|{var}"]["mean_pairwise_monthly_corr"] = float(vals.mean())
    save("base", res)
    for k, v in res.items():
        print(k, {sc: {kk: round(v[sc][kk], 3) if isinstance(v[sc][kk], float) else v[sc][kk]
                        for kk in ("n", "mean", "t_month", "share_mkts_pos", "mean_2010_2026", "median", "winsor_5_95_mean")}
                   for sc in ("zero", "realistic", "harsh")})


def placebo_draw(u, markets, d1, circular=True):
    tot_R, tot_n = 0.0, 0
    for m in markets:
        dt, c = DATA[m]
        z, sig = V.zscore(c)
        if circular:
            zs = np.roll(z, u)
        else:
            zs = np.full(len(z), np.nan)
            zs[u:] = z[:-u]
        fee, slip = V.costs(m, "realistic")
        tr = V.simulate(c, c, c, c, zs, sig, fee=fee, slip=slip, skip_raw_beyond=d1)
        tot_R += float(tr["R"].sum()) if len(tr) else 0.0
        tot_n += len(tr)
    return tot_R / max(tot_n, 1)


def cmd_placebo(draws=500):
    n_min = min(len(DATA[m][1]) for m in V.PRIMARY)
    rng = np.random.default_rng(7)
    us = rng.integers(250, n_min - 250 + 1, size=draws)
    res = {"n_min": n_min, "u_range": [250, n_min - 250]}
    for d1 in (False, True):
        fact = trades(V.PRIMARY, "realistic", d1=d1)["R"].mean()
        for circ in (True, False):
            vals = np.array([placebo_draw(int(u), V.PRIMARY, d1, circ) for u in us])
            key = f"{'D1' if d1 else 'prereg'}|{'circular' if circ else 'noncircular'}"
            res[key] = {"fact": float(fact), "placebo_mean": float(vals.mean()), "placebo_median": float(np.median(vals)),
                        "p": float((1 + (vals >= fact).sum()) / (draws + 1)), "timing": float(fact - vals.mean()),
                        "q05_q95": [float(np.quantile(vals, 0.05)), float(np.quantile(vals, 0.95))]}
            print(key, res[key], flush=True)
            save("placebo", res)


def cmd_grid():
    res = {}
    for K in (48, 72, 96):
        for z0 in (0.25, 0.5, 0.75):
            row = {}
            for var, d1 in (("prereg", False), ("D1", True)):
                for sc in ("zero", "realistic", "harsh"):
                    tt = trades(V.PRIMARY, sc, K=K, z0=z0, d1=d1)
                    s = summary(tt, boot=False)
                    row[f"{var}|{sc}"] = {k: s[k] for k in ("n", "mean", "t_month", "share_mkts_pos", "mean_2010_2026", "median", "winsor_5_95_mean", "min_R")}
                    row[f"{var}|{sc}"]["mean_R_plan"] = float(tt["R_plan"].mean())
                    row[f"{var}|{sc}"]["mean_R_plan_2010_2026"] = float(tt[tt["year"] >= 2010]["R_plan"].mean())
            sl = summary(trades(V.LETTER, "realistic", K=K, z0=z0, d1=True), boot=False)
            row["letter|D1|realistic"] = {k: sl[k] for k in ("n", "mean", "t_month", "mean_2010_2026")}
            res[f"K{K}_z{z0}"] = row
            print(K, z0, {k: (round(v["mean"], 3), round(v["t_month"], 2)) for k, v in row.items()}, flush=True)
    cells = [k for k in res if k.startswith("K")]
    ranks = {}
    for col in ("prereg|realistic", "D1|realistic", "D1|zero", "D1|harsh", "prereg|zero"):
        for met in ("mean", "t_month", "mean_R_plan", "mean_2010_2026"):
            order = sorted(cells, key=lambda k: -res[k][col][met])
            ranks[f"{col}|{met}"] = {"frozen_rank_of_9": order.index("K72_z0.5") + 1, "order": order}
    res["ranks"] = ranks
    save("grid", res)
    for k, v in ranks.items():
        print(k, v["frozen_rank_of_9"])


def daily_pnl(t, unit_risk=True):
    """Daily mark-to-market P&L in R (per-trade risk = |entry-stop|), costs booked at entry/exit days."""
    rows = []
    for m, g in t.groupby("market"):
        dt, c = DATA[m]
        idx = pd.DatetimeIndex(dt)
        pnl = np.zeros(len(c))
        for r in g.itertuples():
            risk = abs(r.entry - r.stop)
            k0, ke, d = r.i_entry, r.i_exit, r.dir
            # entry-day: from entry to close k0 ; then close-to-close; exit day: close(ke-1) -> exit
            if ke > k0:
                path = np.r_[r.entry, c[k0:ke], r.exit]       # entry, close k0..ke-1, exit on bar ke
                days = np.arange(k0, ke + 1)
            else:
                path = np.r_[r.entry, r.exit]
                days = np.array([ke])
            pnl_days = d * np.diff(path) / risk
            fee = r.R - d * (r.exit - r.entry) / risk  # negative cost in R
            pnl_days[0] += fee / 2
            pnl_days[-1] += fee / 2
            np.add.at(pnl, days, pnl_days)
        rows.append(pd.Series(pnl, index=idx, name=m))
    df = pd.concat(rows, axis=1).fillna(0.0)
    return df.sum(1)


def cmd_extra():
    res = {}
    # --- portfolio, D1 realistic, primary
    t = trades(V.PRIMARY, "realistic", d1=True)
    pnl = daily_pnl(t)
    for lab, a, b in (("1949-2026", "1900", "2100"), ("2010-2026", "2010-01-01", "2100"), ("2020-2026", "2020-01-01", "2100")):
        p = pnl[(pnl.index >= a) & (pnl.index < b)]
        p = p[p.index.dayofweek < 5]
        eq = p.cumsum() * 0.25  # % of initial capital at 0.25% risk
        dd = float((eq.cummax() - eq).max())
        yrs = (p.index[-1] - p.index[0]).days / 365.25
        res[f"portfolio_D1_realistic_{lab}"] = {"sum_R_mtm": float(p.sum()), "usd_at_2.5_per_R": float(p.sum() * 2.5),
                                                "usd_per_year": float(p.sum() * 2.5 / yrs),
                                                "sharpe_daily_x_sqrt252": float(p.mean() / p.std(ddof=1) * math.sqrt(252)),
                                                "maxdd_pct_initial": dd}
        tt = t[(pd.DatetimeIndex(t["t_entry"]) >= a)]
        res[f"portfolio_D1_realistic_{lab}"]["sum_R_by_entry"] = float(tt["R"].sum())
    # --- carry at observed funding (symmetric), per class rates reported by the author (BingX/Binance, 2026)
    tt = t.copy()
    cal = (pd.DatetimeIndex(tt["t_exit"]) - pd.DatetimeIndex(tt["t_entry"])).days
    lev = tt["entry"] / (tt["entry"] - tt["stop"]).abs()
    tt["cal"] = cal
    tt["lev"] = lev
    res["holding"] = {c: {"mean_cal_days": float(g["cal"].mean()), "median_risk_pct": float((100 / g["lev"]).median()),
                          "n": int(len(g)), "share_long": float((g["dir"] > 0).mean())} for c, g in tt.groupby("class")}
    rates = {"gold": [0.05, 0.0745, 0.093, 0.12], "metal_other": [0.10, 0.164, 0.186], "fx": [-0.035, 0.0, 0.014],
             "index": [-0.078, -0.035, 0.023], "bond": [0.0, 0.05]}
    car = {}
    for cls, rr in rates.items():
        g = tt[tt["class"] == cls]
        for r in rr:
            sym = -g["dir"] * r * g["cal"] / 365 * g["lev"]
            car[f"{cls}@{r:+.3f}"] = {"carry_R_per_trade_symmetric": float(sym.mean()),
                                      "net_D1_realistic_after_carry": float((g["R"] + sym).mean())}
        # retail CFD style: long pays r+2.5%, short pays 2.5% - r (approx. broker markup 2.5%/yr each side)
    for cls, g in tt.groupby("class"):
        for mark in (0.01, 0.025):
            for base in (0.0, 0.04):
                pay = np.where(g["dir"] > 0, base + mark, mark - base)
                cfd = -pay * g["cal"] / 365 * g["lev"]
                car[f"CFD_{cls}_rate{base}_markup{mark}"] = float(cfd.mean())
    res["carry"] = car
    # --- break-even round-trip cost: zero-cost D1 trades, subtract c * (entry+exit)/risk
    z = trades(V.PRIMARY, "zero", d1=True)
    rt = (z["entry"] + z["exit"]) / (z["entry"] - z["stop"]).abs()
    gross = z["R"].mean()
    res["breakeven_fee_per_side_pct_all"] = float(100 * gross / rt.mean())
    z10 = z[z["year"] >= 2010]
    res["breakeven_fee_per_side_pct_2010_2026"] = float(100 * z10["R"].mean() / ((z10["entry"] + z10["exit"]) / (z10["entry"] - z10["stop"]).abs()).mean()) if z10["R"].mean() > 0 else "gross<=0"
    res["zero_cost_D1_2010_2026_mean"] = float(z10["R"].mean())
    res["zero_cost_D1_by_class_2010_2026"] = {c: float(g["R"].mean()) for c, g in z10.groupby("class")}
    res["realistic_cost_in_R_mean"] = float(z["R"].mean() - t["R"].mean())
    # --- Q6 restore: SP500 2020-03-12, GOLD/SILVER 2022-07-21 put back (fresh downloads)
    raw = os.path.join(ROOT, "data", "ext", "verify_crossasset", "raw")
    sp = pd.read_csv(os.path.join(raw, "SP500.csv"))
    sp.columns = ["date", "v"]
    sp["v"] = pd.to_numeric(sp["v"], errors="coerce")
    sp = sp.dropna()
    sp["date"] = pd.to_datetime(sp["date"])
    a_dt, a_c = DATA["SP500"]
    sp = sp[(sp["date"] >= a_dt[0]) & (sp["date"] <= a_dt[-1])]
    q6 = {}
    for name, (dt, c) in (("SP500", (sp["date"].to_numpy(), sp["v"].to_numpy(float))),):
        for sc in ("realistic",):
            a = V.run_market(name, ROOT, sc, skip_raw_beyond=True)
            b = V.run_market(name, ROOT, sc, skip_raw_beyond=True, close=c, dates=dt)
            q6[name] = {"author_clean": [int(len(a)), float(a["R"].mean()), float(a["R"].sum())],
                        "bar_restored": [int(len(b)), float(b["R"].mean()), float(b["R"].sum())]}
    import json as _j
    from datetime import datetime
    usd = {datetime.strptime(r["exchangedate"], "%d.%m.%Y"): r["rate_per_unit"] for r in _j.load(open(os.path.join(raw, "nbu_usd.json")))}
    for name, v in (("GOLD", "xau"), ("SILVER", "xag")):
        m = {datetime.strptime(r["exchangedate"], "%d.%m.%Y"): r["rate_per_unit"] for r in _j.load(open(os.path.join(raw, f"nbu_{v}.json")))}
        s = pd.Series({k: m[k] / usd[k] for k in m if k in usd}).sort_index()
        lr = np.log(s).diff()
        s = s[~(lr.abs() < 2e-5)]
        a_dt, _ = DATA[name]
        s = s[(s.index >= a_dt[0]) & (s.index <= a_dt[-1])]
        a = V.run_market(name, ROOT, "realistic", skip_raw_beyond=True)
        b = V.run_market(name, ROOT, "realistic", skip_raw_beyond=True, close=s.to_numpy(float), dates=s.index.to_numpy())
        q6[name] = {"author_clean": [int(len(a)), float(a["R"].mean()), float(a["R"].sum())],
                    "bar_restored": [int(len(b)), float(b["R"].mean()), float(b["R"].sum())]}
    res["Q6_restore_D1_realistic"] = q6
    # --- concentration: top trades and top years
    srt = t.sort_values("R", ascending=False)
    res["concentration_D1_realistic"] = {"sum_R": float(t["R"].sum()), "top10_sum": float(srt["R"].head(10).sum()),
                                         "top1pct_sum": float(srt["R"].head(len(t) // 100).sum()),
                                         "mean_without_top1pct": float(srt["R"].iloc[len(t) // 100:].mean()),
                                         "nikkei_share_of_sum": float(t[t["market"] == "NIKKEI225"]["R"].sum() / t["R"].sum()),
                                         "mean_without_nikkei": float(t[t["market"] != "NIKKEI225"]["R"].mean()),
                                         "mean_without_nikkei_pre1990": float(t[~((t["market"] == "NIKKEI225") & (t["year"] < 1990))]["R"].mean())}
    # --- type B: tiny realised risk vs planned risk
    pl = (t["R_plan"] / t["R"]).abs()
    res["typeB"] = {"share_actual_risk_lt_quarter_planned": float((pl < 0.25).mean()),
                    "R_plan_mean_D1_realistic": float(t["R_plan"].mean())}
    save("extra", res)
    print(json.dumps(res, indent=1, default=float)[:6000])


if __name__ == "__main__":
    {"base": cmd_base, "placebo": cmd_placebo, "grid": cmd_grid, "extra": cmd_extra}[sys.argv[1]]()
