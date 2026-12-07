"""POST-HOC diagnostics of the crossasset run (NOT pre-registered; written after seeing the results).

Why: with close-only bars the entry happens one full bar after the signal, so |entry - stop| (the engine's
R denominator) can be arbitrarily small. Two degenerate cases were found in the pre-registered run:
  A) the next close is already at/through the stop; slippage lifts the entry price just above it and the
     trade is stopped on the same bar (risk ~0.0004% -> R of -300 to -800). The live bot (live/tsmom_bot.py)
     skips such entries ("price already beyond stop - skipped"); the engine skips them only at zero slippage.
  B) the next close moves almost to the stop before the entry (risk tiny, also at zero cost).
Diagnostics (the verdict in crossasset_results.json is NOT changed by them):
  D1  drop type-A trades (the bot's own skip rule)                         -> R as the engine computes it
  D2  D1 + R measured against the PLANNED risk |C_signal - stop| (size fixed at the signal close, which is
      what the bot does on a 24/7 market where the next open is the signal close)
  D3  all trades, R scaled by the bot's 3x leverage cap: R * min(1, 3 * risk_rel / 0.25%)
Plus the D2 placebo (same 500 shifts, same seed) and the pre-registered decision rule applied to D2 as a what-if.

    python3 -m strategies.crossasset_diag     -> data/ext/crossasset/run/posthoc.json (embedded by the report)
"""
import json
import os
import time
from multiprocessing import Pool

import numpy as np
import pandas as pd

from strategies import crossasset_run as X

LEV = 3.0


def add_cols(tr, frames):
    tr = tr.copy()
    cs, ce = np.empty(len(tr)), np.empty(len(tr))
    for m, idx in tr.groupby("market").groups.items():
        c = frames[m]["close"]
        sub = tr.loc[idx]
        cs[tr.index.get_indexer(idx)] = c.reindex(pd.DatetimeIndex(sub["t_signal"])).to_numpy(float)
        ce[tr.index.get_indexer(idx)] = c.reindex(pd.DatetimeIndex(sub["t_entry"])).to_numpy(float)
    d = tr["dir"].to_numpy(float)
    stop, entry = tr["stop"].to_numpy(float), tr["entry"].to_numpy(float)
    act, plan = np.abs(entry - stop), np.abs(cs - stop)
    tr["typeA"] = ((d > 0) & (ce <= stop)) | ((d < 0) & (ce >= stop))
    tr["R_plan"] = tr["R"].to_numpy(float) * act / plan
    tr["R_cap3"] = tr["R"].to_numpy(float) * np.minimum(1.0, LEV * (act / entry) / X.RISK)
    tr["act_over_plan"] = act / plan
    return tr


def as_R(tr, col):
    """Trades frame whose R column is `col` and whose stop gives the matching risk (for portfolio())."""
    t = tr.copy()
    if col == "R_plan":
        plan = t["act_over_plan"].rdiv(1.0) * (t["entry"] - t["stop"]).abs()
        t["stop"] = t["entry"] - t["dir"] * plan
        for c in [c for c in t.columns if c.startswith("carry_")]:
            t[c] = t[c] * t["act_over_plan"]
    t["R"] = t[col]
    return t


def block(tr, U, man, frames, col, pl_vals=None):
    out = {}
    for sc in X.SCEN:
        t = as_R(tr[(tr["scenario"] == sc) & tr["market"].isin(U)], col)
        s = X.stats(t)
        s["share_markets_avg_R_pos"] = X._r(np.mean([t.loc[t["market"] == m, "R"].mean() > 0 for m in U]), 3)
        s["mean_of_market_avg_R"] = X._r(np.mean([t.loc[t["market"] == m, "R"].mean() for m in U]), 4)
        if sc == "realistic":
            s["long"] = X.stats(t[t["dir"] > 0], boot=False)
            s["short"] = X.stats(t[t["dir"] < 0], boot=False)
            s["periods"] = {k: v for k, v in X.by_period(t).items() if k != "decades"}
            s["decades"] = {k: {"n": v["n"], "avg_R": v["avg_R"], "t_month": v.get("t_month")} for k, v in X.by_period(t)["decades"].items()}
            s["per_market"] = {m: {"n": int((t["market"] == m).sum()), "avg_R": X._r(t.loc[t["market"] == m, "R"].mean(), 4),
                                   "sum_R": X._r(t.loc[t["market"] == m, "R"].sum(), 1)} for m in U}
            y = X.entry_year(t)
            s["avg_R_2010_2026"] = X._r(t.loc[y >= 2010, "R"].mean(), 4)
            fee = {m: X.costs_for(man["markets"][m]["class"], sc).taker for m in U}
            s["portfolio_0.25pct"] = X.portfolio(t, frames, fee)[0]
            s["carry_sym6_asym6"] = [X._r(t["carry_sym6"].mean(), 4), X._r(t["carry_asym6"].mean(), 4)]
        out[sc] = s
    return out


_PF, _PP, _PC = {}, {}, {}


def _draw(args):
    u, names, classes = args
    res = []
    for m in names:
        tr = X.run_shift(_PF[m], _PP[m], u, X.costs_for(classes[m], "realistic"), m)
        if len(tr) == 0:
            res.append((0, 0.0, 0.0))
            continue
        tr["market"] = m
        tr = add_cols(tr, {m: _PF[m]})
        tr = tr[~tr["typeA"]]
        res.append((int(len(tr)), float(tr["R_plan"].sum()), float(tr["R"].sum())))
    return u, res


def placebo_D2(man, U, workers=2):
    path = os.path.join(X.RUN, "placebo_D1D2.json")
    if os.path.exists(path):
        return json.load(open(path))
    names = U["primary"]
    classes = {m: man["markets"][m]["class"] for m in names}
    n_min = int(man["summary"]["shortest_series_bars"])
    us = np.random.default_rng(X.PLACEBO_SEED).integers(250, n_min - 250 + 1, size=X.N_DRAWS)
    fr = X.load_frames(names)
    for m in names:
        _PF[m], _PP[m] = fr[m], X.prep(fr[m])
    t0 = time.time()
    with Pool(workers) as pool:
        res = pool.map(_draw, [(int(u), names, classes) for u in us])
    out = {"names": names, "draws": [{"u": u, "n": [x[0] for x in r], "sumR": [x[1] for x in r], "sumR_D1": [x[2] for x in r]} for u, r in res]}
    json.dump(out, open(path, "w"))
    print(f"placebo D2 {time.time() - t0:.1f}s")
    return out


def main():
    man = X.manifest()
    U = X.universes(man)
    X.log_run("posthoc diagnostics")
    frames = X.load_frames(list(man["markets"]))
    tr = pd.read_pickle(os.path.join(X.RUN, "trades.pkl"))
    p1 = add_cols(tr[tr["variant"] == "P1"].reset_index(drop=True), frames)
    out = {"NOTE": "POST-HOC, not pre-registered; the pre-registered verdict is unchanged",
           "typeA_counts": {sc: int(p1[(p1["scenario"] == sc) & p1["typeA"]].shape[0]) for sc in X.SCEN},
           "typeA_trades": p1[p1["typeA"]][["scenario", "market", "dir", "t_signal", "t_entry", "risk_pct", "R", "R_plan"]]
           .assign(t_signal=lambda d: d["t_signal"].astype(str), t_entry=lambda d: d["t_entry"].astype(str)).round(4).to_dict("records"),
           "act_over_plan_quantiles_realistic": {str(q): X._r(p1.loc[p1["scenario"] == "realistic", "act_over_plan"].quantile(q), 3)
                                                 for q in (0.01, 0.05, 0.25, 0.5, 0.75, 0.95, 0.99)},
           "share_trades_act_over_plan_lt_0.25": X._r((p1.loc[p1["scenario"] == "realistic", "act_over_plan"] < 0.25).mean(), 4),
           "worst5_engine_R_realistic": p1[p1["scenario"] == "realistic"].nsmallest(5, "R")[["market", "t_entry", "risk_pct", "R", "R_plan", "typeA"]]
           .assign(t_entry=lambda d: d["t_entry"].astype(str)).round(4).to_dict("records")}
    pl = placebo_D2(man, U)
    for name in ("primary", "letter"):
        d1 = p1[~p1["typeA"]]
        b = {"D1_engine_R_without_typeA": block(d1, U[name], man, frames, "R"),
             "D2_planned_risk_R_without_typeA": block(d1, U[name], man, frames, "R_plan"),
             "D3_engine_R_leverage_cap_3x": {sc: X.stats(as_R(p1[(p1["scenario"] == sc) & p1["market"].isin(U[name])], "R_cap3"), boot=False)
                                             for sc in X.SCEN}}
        d2 = b["D2_planned_risk_R_without_typeA"]
        plc = X.placebo_summary(d2["realistic"]["avg_R"], U[name], pl)
        b["D2_placebo"] = plc
        b["D2_whatif_decision_rule"] = X.verdict(d2["realistic"], d2["zero"], d2["harsh"], d2["realistic"]["share_markets_avg_R_pos"],
                                                plc["p"], d2["realistic"]["avg_R_2010_2026"])
        ci = d2["realistic"]["ci95_month_block"]
        d1b = b["D1_engine_R_without_typeA"]
        pl1 = {"names": pl["names"], "draws": [{"n": d["n"], "sumR": d["sumR_D1"]} for d in pl["draws"]]}
        b["D1_placebo"] = X.placebo_summary(d1b["realistic"]["avg_R"], U[name], pl1)
        b["D1_decision_rule_bugfixed"] = X.verdict(d1b["realistic"], d1b["zero"], d1b["harsh"], d1b["realistic"]["share_markets_avg_R_pos"],
                                                  b["D1_placebo"]["p"], d1b["realistic"]["avg_R_2010_2026"])
        b["D2_crypto_0.30_in_ci95_month_block"] = bool(ci[0] <= X.CRYPTO_EST <= ci[1])
        out[name] = b
    json.dump(out, open(os.path.join(X.RUN, "posthoc.json"), "w"), indent=1, default=str)
    for name in ("primary", "letter"):
        b = out[name]
        for k in ("D1_engine_R_without_typeA", "D2_planned_risk_R_without_typeA"):
            print(name, k, {sc: (b[k][sc]["n"], b[k][sc]["avg_R"], b[k][sc]["t_month"], b[k][sc]["share_markets_avg_R_pos"]) for sc in X.SCEN})
        print(name, "D3", {sc: (v["n"], v["avg_R"], v["t_month"]) for sc, v in b["D3_engine_R_leverage_cap_3x"].items()})
        print(name, "D1 placebo", b["D1_placebo"], "\n   D1 rule", b["D1_decision_rule_bugfixed"]["verdict"], b["D1_decision_rule_bugfixed"]["supports_conditions"], b["D1_decision_rule_bugfixed"]["contradicts_conditions"])
        print(name, "D2 placebo", b["D2_placebo"], "\n   what-if", b["D2_whatif_decision_rule"]["verdict"],
              b["D2_whatif_decision_rule"]["supports_conditions"])


if __name__ == "__main__":
    main()
