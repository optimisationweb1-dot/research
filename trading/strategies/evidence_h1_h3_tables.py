"""Verdict bookkeeping and report tables for the evidence_h1_h3 study.

Reads only what the single pre-registered runs stored (Stage 1 / Stage 2 JSON, Stage 2 trade files) and
applies the verdict rules of research/evidence_h1_h3_prereg.md section 4. Two post hoc descriptive cuts are
added and labelled as such: the in-sample halves (2023 vs 2024) of the passed Stage 1 slopes, and the
per-year average R of the stored candidate trades. Neither is used for a verdict.

    cd trading && python3 -m strategies.evidence_h1_h3_tables
Output: results/evidence_h1_h3_verdict.json
"""
import json
import os

import numpy as np
import pandas as pd

from bt.data import ROOT

from . import evidence_h1_h3_verify as V
from .evidence_h1_h3_common import H3_PAPER, RESULTS, rnd, trade_stats

TRADES_DIR = os.path.join(ROOT, "evidence_h1_h3")
# Kim & Hansen (arXiv 2607.09426 v2), Table A.4: bps per unit of opening imbalance [Newey-West t], horizons 4/8/12h
PAPER_A4 = {"BTCUSDT": [(3.84, 4.21), (5.55, 3.78), (6.39, 3.34)], "ETHUSDT": [(2.76, 2.46), (4.68, 2.62), (5.40, 2.28)],
            "XRPUSDT": [(2.68, 2.11), (6.20, 2.82), (7.78, 2.51)], "SOLUSDT": [(3.29, 1.84), (2.41, 0.79), (6.73, 1.79)],
            "DOGEUSDT": [(5.02, 3.63), (8.49, 4.11), (11.33, 3.82)], "ADAUSDT": [(2.07, 1.72), (5.39, 2.80), (5.10, 2.01)]}
PAPER_IQR = {"BTCUSDT": 0.78, "ETHUSDT": 0.82, "XRPUSDT": 0.98, "SOLUSDT": 0.78, "DOGEUSDT": 0.91, "ADAUSDT": 1.00}
ROUND_TRIP_BPS = {"base": 14.0, "harsh": 22.0}       # 2 x (taker + slippage)


def _j(name):
    return json.load(open(os.path.join(RESULTS, name)))


def verdict_for(hyp, vid, cfg, s2, s1):
    """Pre-registered rule (section 4) applied to one passed variant. Universe for the 60% rule: main10."""
    c = s2["configs"][cfg]
    core, m10, harsh = c["core_base"], c["main10_base"], c["core_harsh"]
    fixed = cfg.split("_hold")[0]
    neigh = [k for k in s2["configs"] if k.startswith(fixed + "_hold")]
    npos = {u: int(sum(s2["configs"][k][f"{u}_base"]["OOS"].get("avg_R", -1) > 0 for k in neigh)) for u in ("core", "main10")}
    is_b = (s1["IS"]["variants"][vid]["panel6"]["b"] if hyp == "H3" else s1["IS"]["variants"][vid]["stats"]["pooled"]["b"])
    oos_b = (s1["OOS"]["variants"][vid]["panel6"]["b"] if hyp == "H3" else s1["OOS"]["variants"][vid]["stats"]["pooled"]["b"])
    fwd_b = (s1["FWD"]["variants"][vid]["panel6"]["b"] if hyp == "H3" else s1["FWD"]["variants"][vid]["stats"]["pooled"]["b"])
    crit = {
        "oos_avg_R_core_base": core["OOS"].get("avg_R"), "oos_t_day_core_base": core["OOS"].get("t_day"),
        "oos_avg_R_main10_base": m10["OOS"].get("avg_R"), "oos_t_day_main10_base": m10["OOS"].get("t_day"),
        "oos_avg_R_core_harsh": harsh["OOS"].get("avg_R"),
        "oos_symbols_positive_main10": f'{m10["OOS"].get("symbols_pos")}/{m10["OOS"].get("symbols_n")}',
        "neighbours_positive_oos_core": f'{npos["core"]}/{len(neigh)}', "neighbours_positive_oos_main10": f'{npos["main10"]}/{len(neigh)}',
        "fwd_avg_R_core_base": core["FWD"].get("avg_R"), "fwd_t_day_core_base": core["FWD"].get("t_day"), "fwd_n_core": core["FWD"].get("n"),
        "fwd_avg_R_main10_base": m10["FWD"].get("avg_R"), "fwd_t_day_main10_base": m10["FWD"].get("t_day"), "fwd_n_main10": m10["FWD"].get("n"),
        "stage1_b_IS": is_b, "stage1_b_OOS": oos_b, "stage1_b_FWD": fwd_b,
        "oos_sign_kept_in_return_space": bool(np.sign(is_b) == np.sign(oos_b)),
    }
    pos_core = (core["OOS"].get("avg_R") or 0) > 0
    pos_m10 = (m10["OOS"].get("avg_R") or 0) > 0
    fwd_contra = any((x["FWD"].get("avg_R") or 0) < 0 and (x["FWD"].get("t_day") or 0) <= -1.0 for x in (core, m10))
    promising = (pos_core and (core["OOS"].get("t_day") or 0) >= 2 and (harsh["OOS"].get("avg_R") or 0) > 0
                 and m10["OOS"].get("symbols_pos", 0) >= 0.6 * m10["OOS"].get("symbols_n", 1)
                 and npos["core"] >= len(neigh) / 2 and not fwd_contra)
    if promising:
        label = "PROMISING"
    elif pos_core or pos_m10:
        label = "WEAK"
    elif crit["oos_sign_kept_in_return_space"]:
        label = "CONTEXT_ONLY"
    else:
        label = "NO_EDGE"
    crit["fwd_contradicts"] = bool(fwd_contra)
    crit["label_by_letter"] = label
    return crit


def per_year(tr):
    te = pd.DatetimeIndex(tr["t_entry"])
    lab = np.where(te >= pd.Timestamp("2026-09-01", tz="UTC"), "FWD 2026-09..12",
                   np.where(te.year == 2026, "2026-01..08", te.year.astype(str)))
    out = {}
    for k, g in tr.groupby(lab):
        s = trade_stats(g)
        out[k] = {x: s.get(x) for x in ("n", "avg_R", "t_day", "avg_net_bps")}
    return out


def main():
    out = {"note": "verdict rules of the pre-registration applied to the stored single read; post hoc cuts are labelled"}
    s1 = {h: {p: _j(f"evidence_h1_h3_stage1_{h}_{p}.json") for p in ("IS", "OOS", "FWD")} for h in ("H1", "H3")}
    s2 = {h: _j(f"evidence_h1_h3_stage2_{h}.json") for h in ("H1", "H3")}
    out["stage1_passed"] = {h: s2[h]["passed_stage1"] for h in s2}
    out["verdict_by_variant"] = {vid: verdict_for(h, vid, cfg, s2[h], s1[h]) for h in s2 for vid, cfg in s2[h]["candidates"].items()}
    # neighbour grid, OOS (base costs)
    out["neighbours_oos"] = {h: {cfg: {u: {k: c[f"{u}_base"]["OOS"].get(k) for k in ("n", "avg_R", "t_day", "avg_net_bps")}
                                       for u in ("core", "main10")} for cfg, c in s2[h]["configs"].items()} for h in s2}
    # per-year average R of the stored candidate trades (decomposition of the single read, post hoc)
    py, pooled = {}, {}
    for h in ("H1", "H3"):
        tr = pd.read_parquet(os.path.join(TRADES_DIR, f"trades_{h}.parquet"))
        tr = tr[tr["cost"] == "base"]
        for vid, cfg in s2[h]["candidates"].items():
            x = tr[tr["cfg"] == cfg]
            core = x[x["symbol"].isin(s2[h]["universes"]["core"])]
            py[vid] = {"core": per_year(core), "main10": per_year(x)}
            after = lambda g: g[pd.DatetimeIndex(g["t_entry"]) >= pd.Timestamp("2025-01-01", tz="UTC")]
            pooled[vid] = {u: {k: v for k, v in trade_stats(after(g)).items() if k in ("n", "avg_R", "t_naive", "t_day", "t_week", "avg_net_bps")}
                           for u, g in (("core", core), ("main10", x))}
    out["candidate_trades_per_year_posthoc"] = py
    out["candidate_oos_plus_fwd_pooled"] = pooled
    # in-sample halves of the passed Stage 1 slopes (post hoc; IS data only)
    V.PERIODS.update({"IS2023": ("2023-01-01", "2024-01-01"), "IS2024": ("2024-01-01", "2025-01-01")})
    halves = {}
    for per in ("IS2023", "IS2024"):
        d = pd.concat([V.h1_rows(s, per) for s in ("BTCUSDT", "ETHUSDT")], ignore_index=True)
        X = np.column_stack([np.ones(len(d)), (d["sym"] == "ETHUSDT").astype(float), d["z_pre"]])
        for hh in (60, 120):
            b, t, n, g = V._cluster_t(X, d[f"z_post{hh}"], d["day"], 2)
            halves[f"H1-A-FRI-{hh}_{per}"] = {"b": rnd(b, 4), "t_day": rnd(t, 2), "n": n, "days": g}
    frames = {s: V.h3_series(s)[1] for s in H3_PAPER}
    for per in ("IS2023", "IS2024"):
        o = V._h3_slope([frames[s] for s in H3_PAPER], per)
        halves[f"H3-M12-h8_{per}"] = {"b": rnd(o["b"], 3), "t_week": rnd(o["t_week"], 2), "t_hac": rnd(o["t_hac"], 2), "n": o["n"]}
    for k in ("IS2023", "IS2024"):
        V.PERIODS.pop(k)
    out["is_halves_posthoc"] = halves
    # replication vs paper (H3): bps per unit q and per interquartile range
    cmp_ = {}
    for sym, rows in PAPER_A4.items():
        for (pb, pt), hk in zip(rows, ("4", "8", "12")):
            e = {"paper_b": pb, "paper_t": pt, "paper_iqr": PAPER_IQR[sym], "paper_bps_per_iqr": rnd(pb * PAPER_IQR[sym], 2)}
            for p in ("IS", "OOS", "FWD"):
                r = s1["H3"][p]["paper_comparison_bps_per_unit_q"][hk][sym]
                iqr = s1["H3"][p]["iqr_q_first_minute"][sym]
                e[p] = {"b": r["b"], "t_hac": r["t_hac"], "iqr": iqr, "bps_per_iqr": rnd(r["b"] * iqr, 2)}
            cmp_[f"{sym[:-4]}_{hk}h"] = e
    for hk in ("4", "8", "12"):
        e = {"paper_b_mean6": rnd(float(np.mean([PAPER_A4[s][("4", "8", "12").index(hk)][0] for s in PAPER_A4])), 2)}
        for p in ("IS", "OOS", "FWD"):
            r = s1["H3"][p]["paper_comparison_bps_per_unit_q"][hk]
            e[p] = {"b": r["panel6"]["b"], "t_hac": r["panel6"]["t_hac"], "t_week": r["panel6"]["t_week"],
                    "placebo_mean_b": r["placebo_mean_b_panel6"]}
        cmp_[f"panel6_{hk}h"] = e
    out["h3_paper_comparison"] = cmp_
    out["round_trip_cost_bps"] = ROUND_TRIP_BPS
    # variant accounting
    n1 = {h: len(s1[h]["IS"]["variants"]) for h in s1}
    n2 = {h: len(s2[h]["configs"]) for h in s2}
    out["variant_count"] = {"stage1": n1, "stage2_engine_configs": n2, "stage2_candidates": {h: len(s2[h]["candidates"]) for h in s2},
                            "total_preregistered_looked_at": int(sum(n1.values()) + sum(n2.values())),
                            "placebo_fits": {"H1_placebo_hours_x_variants": 23 * 12, "H3_placebo_grids_x_fits": 14 * (16 + 4)},
                            "robustness_fits": {"H1_skip_bar": 2, "H3_primary_cuts": 6},
                            "posthoc_descriptive_in_second_run": {"is_halves": 6, "per_year_trade_cuts": 3, "h3_gap_diagnostics_IS": 1}}
    with open(os.path.join(RESULTS, "evidence_h1_h3_verdict.json"), "w") as f:
        json.dump(out, f, indent=1, default=str)
    # flat CSV of every pre-registered number (Stage 1 variants and Stage 2 configs, all periods)
    rows = []
    for h in ("H1", "H3"):
        for per in ("IS", "OOS", "FWD"):
            for vid, v in s1[h][per]["variants"].items():
                p = v["panel6"] if h == "H3" else v["stats"]["pooled"]
                est = p.get("b", p.get("mean_z_post", p.get("b_g")))
                rows.append({"hyp": h, "stage": 1, "id": vid, "period": per, "universe": "panel6" if h == "H3" else "BTC+ETH", "costs": "",
                             "n": p.get("n"), "estimate": est, "t_naive": p.get("t_naive"), "t_hac": p.get("t_hac"),
                             "t_day": p.get("t_day", p.get("b_g_t_day")), "t_week": p.get("t_week", p.get("b_g_t_week")),
                             "t_star": p.get("t_star"), "placebo_rank_of_15": (v.get("placebo") or {}).get("rank_of_quarter_grid"),
                             "passed_stage1_IS": s1[h]["IS"]["stage1_pass"][vid]["pass"]})
        for cfg, c in s2[h]["configs"].items():
            for u in ("core", "main10", "non_core"):
                for cn in ("base", "harsh"):
                    for per in ("IS", "OOS", "FWD"):
                        x = c[f"{u}_{cn}"][per]
                        rows.append({"hyp": h, "stage": 2, "id": cfg, "period": per, "universe": u, "costs": cn, "n": x.get("n"),
                                     "estimate": x.get("avg_R"), "t_naive": x.get("t_naive"), "t_day": x.get("t_day"),
                                     "t_week": x.get("t_week"), "avg_net_bps": x.get("avg_net_bps"),
                                     "symbols_pos": x.get("symbols_pos"), "symbols_n": x.get("symbols_n"),
                                     "candidate": cfg in s2[h]["candidates"].values()})
    pd.DataFrame(rows).to_csv(os.path.join(RESULTS, "evidence_h1_h3_summary.csv"), index=False)
    print(json.dumps({k: out[k] for k in ("stage1_passed", "verdict_by_variant", "candidate_oos_plus_fwd_pooled",
                                          "is_halves_posthoc", "variant_count")}, indent=1, default=str))


if __name__ == "__main__":
    main()
