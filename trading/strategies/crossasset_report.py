"""Statistics of the crossasset run -> results/crossasset_results.json + results/crossasset_trades.csv.gz.

Reads data/ext/crossasset/run/{trades.pkl, mop.pkl, placebo.json, selftest.json[, perps.json]}; computes
exactly the statistics listed in research/crossasset_prereg.md section 5-7 and the decision rule of section 6.
"""
import json
import os
from datetime import datetime, timezone

import numpy as np
import pandas as pd

from strategies import crossasset_run as X


def _pool(tr, U, variant="P1", scen="realistic"):
    return tr[(tr["variant"] == variant) & (tr["scenario"] == scen) & tr["market"].isin(U)]


def per_market(tr, U, man):
    out = {}
    for m in U:
        row = {"class": man["markets"][m]["class"], "first": man["markets"][m]["first"], "last": man["markets"][m]["last"],
               "years": man["markets"][m]["years"]}
        for sc in X.SCEN:
            t = _pool(tr, [m], scen=sc)
            if sc == "realistic":
                row["realistic"] = X.stats(t)
                row["realistic"]["long"] = X.stats(t[t["dir"] > 0], boot=False)
                row["realistic"]["short"] = X.stats(t[t["dir"] < 0], boot=False)
                row["realistic"]["periods"] = {k: v for k, v in X.by_period(t).items() if k != "decades"}
                row["realistic"]["exit_reasons"] = t["reason"].value_counts().to_dict()
                row["realistic"]["median_stop_pct"] = X._r(t["risk_pct"].median(), 2)
                row["realistic"]["median_cal_days"] = X._r(t["cal_days"].median(), 1)
            else:
                row[sc] = {"n": int(len(t)), "avg_R": X._r(t["R"].mean(), 4), "sum_R": X._r(t["R"].sum(), 1)}
        out[m] = row
    return out


def carry_block(t):
    out = {}
    for c in [c for c in t.columns if c.startswith("carry_")]:
        out[c] = {"mean_carry_R": X._r(t[c].mean(), 4), "avg_R_net_of_carry": X._r((t["R"] + t[c]).mean(), 4)}
    return out


def universe_block(tr, U, name, man, frames, pl):
    res = {"markets": U, "n_markets": len(U), "market_years": round(sum(man["markets"][m]["years"] for m in U), 1)}
    pools = {}
    for sc in X.SCEN:
        t = _pool(tr, U, scen=sc)
        b = X.stats(t)
        b["long"] = X.stats(t[t["dir"] > 0], boot=False)
        b["short"] = X.stats(t[t["dir"] < 0], boot=False)
        b["periods"] = X.by_period(t)
        b["without_end_trades_S4"] = X.stats(t[t["reason"] != "end"], boot=False)
        b["exit_reasons"] = t["reason"].value_counts().to_dict()
        avg = {m: t.loc[t["market"] == m, "R"].mean() for m in U}
        b["share_markets_avg_R_pos"] = X._r(np.mean([v > 0 for v in avg.values()]), 3)
        b["mean_of_market_avg_R"] = X._r(np.mean(list(avg.values())), 4)
        fee = {m: X.costs_for(man["markets"][m]["class"], sc).taker for m in U}
        pf, monthly = X.portfolio(t, frames, fee)
        b["portfolio_0.25pct"] = pf
        if sc == "realistic":
            b["portfolio_monthly"] = monthly
            b["dependence"] = {"n_eff_month": b["n_eff_month"], "n_month_clusters": b["n_months"],
                               "deff_month": X._r(b["t_naive"] / b["t_month"], 2) if b.get("t_month") else None,
                               **X.monthly_R_corr(t, man, U)}
            b["carry"] = carry_block(t)
            b["by_class"] = {}
            for cls in sorted(set(man["markets"][m]["class"] for m in U)):
                tc = t[t["class"] == cls]
                b["by_class"][cls] = X.stats(tc)
                b["by_class"][cls]["periods"] = {k: v for k, v in X.by_period(tc).items() if k != "decades"}
                b["by_class"][cls]["carry_sym6_asym6"] = [X._r(tc["carry_sym6"].mean(), 4), X._r(tc["carry_asym6"].mean(), 4)]
        pools[sc] = b
    res["pooled"] = pools
    res["per_market"] = per_market(tr, U, man)
    real = pools["realistic"]
    ci = real.get("ci95_month_block") or [None, None]
    res["crypto_estimate_0.30_in_ci95_month_block"] = bool(ci[0] is not None and ci[0] <= X.CRYPTO_EST <= ci[1])
    res["crypto_estimate_0.30_in_ci95_year_block"] = bool(real["ci95_year_block"][0] <= X.CRYPTO_EST <= real["ci95_year_block"][1])
    res["placebo"] = X.placebo_summary(real["avg_R"], U, pl) if pl and pl["draws"] else None
    for mode in ("long", "short"):
        t = _pool(tr, U, variant=f"always_{mode}")
        res[f"reference_always_{mode}"] = X.stats(t, boot=False)
    res["S1_calendar_equivalent"] = X.stats(_pool(tr, U, variant="S1_calendar"))
    res["S1_calendar_equivalent"]["share_markets_avg_R_pos"] = X._r(np.mean(
        [_pool(tr, [m], variant="S1_calendar")["R"].mean() > 0 for m in U]), 3)
    t2010 = _pool(tr, U)
    t2010 = t2010[X.entry_year(t2010) >= 2010]
    res["avg_R_2010_2026_realistic"] = X._r(t2010["R"].mean(), 4)
    res["n_2010_2026"] = int(len(t2010))
    p = res["placebo"]["p"] if res["placebo"] else None
    res["decision"] = X.verdict(real, pools["zero"], pools["harsh"], real["share_markets_avg_R_pos"], p,
                                res["avg_R_2010_2026_realistic"])
    return res


def report():
    man = X.manifest()
    U = X.universes(man)
    tr = pd.read_pickle(os.path.join(X.RUN, "trades.pkl"))
    frames = X.load_frames(list(man["markets"]))
    plp = os.path.join(X.RUN, "placebo.json")
    pl = json.load(open(plp)) if os.path.exists(plp) else None
    out = {"generated_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
           "rule": "strategies.trend_momentum.tsmom(K=72, z0=0.5; ks=1, vol_days=30, max_days=60) + bt.engine.simulate, close-only bars",
           "costs_realistic_per_side_taker_slippage": X.REAL, "harsh": "3x realistic", "risk_per_trade": X.RISK,
           "placebo_draws_done": len(pl["draws"]) if pl else 0}
    monthly = {}
    for name in ("primary", "letter"):
        b = universe_block(tr, U[name], name, man, frames, pl)
        monthly[name] = b["pooled"]["realistic"].pop("portfolio_monthly")
        out[name] = b
    # S2: primary without energy (none accepted) and without series ending before 2026
    s2 = [m for m in U["primary"] if man["markets"][m]["class"] != "energy" and man["markets"][m]["last"] >= "2026-01-01"]
    out["S2_no_energy_no_ended_series"] = {"markets": s2, "realistic": X.stats(_pool(tr, s2)),
                                           "share_markets_avg_R_pos": X._r(np.mean([_pool(tr, [m])["R"].mean() > 0 for m in s2]), 3)}
    # appendix: series rejected by QC, run as is (not in any pool)
    out["appendix_rejected_by_qc"] = {"markets": U["appendix_rejected"], "per_market": per_market(tr, U["appendix_rejected"], man),
                                      "pooled_realistic": X.stats(_pool(tr, U["appendix_rejected"]))}
    # REFERENCE: textbook 12-month TSMOM
    P = pd.read_pickle(os.path.join(X.RUN, "mop.pkl"))
    ref = {}
    for name in ("primary", "letter"):
        ms, port = X.mop_stats(P[U[name]])
        common = port.index.intersection(monthly[name].index)
        ms["corr_monthly_with_P1_portfolio_realistic"] = X._r(np.corrcoef(port[common], monthly[name][common])[0, 1], 3)
        ms["corr_months"] = int(len(common))
        p1m = monthly[name][common] * X.RISK
        ms["P1_portfolio_same_months"] = {"ann_return_pct": X._r(1200 * p1m.mean(), 2),
                                          "sharpe_monthly_based": X._r(np.sqrt(12) * p1m.mean() / p1m.std(ddof=1), 2)}
        ref[name] = ms
    ms, _ = X.mop_stats(P[U["appendix_rejected"]])
    ref["appendix_rejected_by_qc"] = ms
    out["REFERENCE_MOP_12m_TSMOM"] = ref
    # S3 execution mode (crypto from selftest; perps from step 3 if present)
    st = json.load(open(os.path.join(X.RUN, "selftest.json")))
    out["code_checks"] = {"repro_crypto_P1": st["repro"], "placebo_identity_u0": st["identity_u0"]}
    out["S3_execution_mode"] = {"crypto_20": st["S3_crypto"]}
    pp = os.path.join(X.RUN, "perps.json")
    if os.path.exists(pp):
        out["S3_execution_mode"]["binance_tradfi_perps"] = json.load(open(pp)).get("S3_perps")
    ph = os.path.join(X.RUN, "posthoc.json")
    if os.path.exists(ph):
        out["POSTHOC_diagnostics_not_preregistered"] = json.load(open(ph))
    if os.path.exists(pp):
        pj = json.load(open(pp))
        out["STEP3_perps_summary"] = {"PAXG_spot": pj["PAXG_spot"], "carry_at_observed_funding": pj["carry_at_observed_funding"],
                                      "per_symbol": {s: {k: v for k, v in o.items() if k != "rule"} | {"rule": {k: v for k, v in (o.get("rule") or {}).items() if k != "trades"}}
                                                     for s, o in pj["symbols"].items()}, "full_file": "results/crossasset_perps.json"}
    json.dump(out, open(os.path.join(X.RESULTS, "crossasset_results.json"), "w"), indent=1, default=str)
    # trades file
    from strategies.crossasset_diag import add_cols
    t = tr.copy()
    p1 = t["variant"] == "P1"
    d = add_cols(t[p1], frames)
    t["typeA"] = False
    t["R_plan"] = np.nan
    t.loc[p1, "typeA"] = d["typeA"].to_numpy()
    t.loc[p1, "R_plan"] = d["R_plan"].to_numpy()
    for c in ("t_signal", "t_entry", "t_exit"):
        t[c] = pd.DatetimeIndex(t[c]).strftime("%Y-%m-%d")
    t["universe"] = np.where(t["market"].isin(U["letter"]), "primary+letter",
                             np.where(t["market"].isin(U["primary"]), "primary", "appendix_rejected"))
    keep = ["variant", "scenario", "universe", "market", "class", "dir", "t_signal", "t_entry", "t_exit", "entry", "stop", "exit",
            "reason", "risk_pct", "R", "typeA", "R_plan", "bars", "cal_days", "carry_sym6", "carry_asym6"]
    t = t[keep]
    for c in ("entry", "stop", "exit"):
        t[c] = t[c].map(lambda v: float(f"{v:.7g}"))
    for c in ("risk_pct", "R", "R_plan", "carry_sym6", "carry_asym6"):
        t[c] = t[c].round(5)
    t.to_csv(os.path.join(X.RESULTS, "crossasset_trades.csv.gz"), index=False, compression="gzip")
    print("written", os.path.getsize(os.path.join(X.RESULTS, "crossasset_trades.csv.gz")), "bytes trades;",
          os.path.getsize(os.path.join(X.RESULTS, "crossasset_results.json")), "bytes json")
