"""Build results/forward_registry.json: every frozen runner config with its PRIOR (Sep 2026) numbers.

Pure file operation: reads results/*.json written in September 2026, touches no market data.
Run BEFORE any forward computation (pre-registration step 0):

    python3 -m strategies.forward_registry

Registry = every results/*.json that has module/fn/tf/selected_params/load (bt.runner output),
minus verify_* re-runs that duplicate an original config. For each config:
  prior IS / OOS summaries, OOS at harsh costs, symbols positive, share of grid configs positive,
  formal_class  - the mechanical task criterion applied to the prior runner output:
                  PROMISING = OOS avg_R > 0 and naive t >= 2 and harsh avg_R > 0 and >= 6/10 symbols
                              positive and >= 50% of the grid positive in OOS;
                  WEAK      = OOS avg_R > 0 but not PROMISING;  NO_EDGE = OOS avg_R <= 0
  family_verdict - the family's FINAL verdict after verification (REPORT.md, 2026-09-30).
"""
import glob
import json
import os

from strategies.forward_common import PRIMARY, RESULTS, SECONDARY_IDS, cfg_key

# REPORT.md (2026-09-30), table "Итог по всем направлениям"
FAMILY_VERDICT = {
    "volume_absorption": ("NO_EDGE", "REPORT.md: gross ~0, context filters do not help"),
    "smc_priceaction": ("NO_EDGE", "REPORT.md / verify_smc_priceaction.md: formal WEAK label removed"),
    "mean_reversion": ("NO_EDGE", "REPORT.md: 38/38 configs negative"),
    "session_time": ("NO_EDGE", "REPORT.md / verify_session_time.md: all profit is one day (2025-07-09)"),
    "trend_momentum": ("WEAK", "REPORT.md / verify_trend_momentum.md: TSMOM 1d WEAK, verification failed "
                               "(variant chosen with OOS in view; market side wins)"),
    "oi_flow": ("WEAK", "REPORT.md / verify_oi_flow.md: squeeze-follow 1h WEAK, passed verification"),
    "funding_positioning": ("WEAK", "REPORT.md / verify_funding_positioning.md: C_level 4h WEAK, most robust"),
}
KEEP = ("n", "trades_per_month", "win_pct", "avg_R", "t_stat", "sum_R", "median_stop_pct")


def family_of(stem):
    for fam in FAMILY_VERDICT:
        if stem.startswith(fam):
            return fam
    raise ValueError(stem)


def formal_class(d):
    oos, harsh = d["selected_OOS"], d.get("selected_OOS_harsh_costs", {})
    avg = oos.get("avg_R")
    if avg is None or avg <= 0:
        return "NO_EDGE"
    per = d.get("selected_OOS_per_symbol", {})
    sym_pos = sum(1 for v in per.values() if (v.get("avg_R") or 0) > 0)
    share = (d.get("all_configs_OOS_avgR") or {}).get("share_positive")
    ok = ((oos.get("t_stat") or 0) >= 2 and (harsh.get("avg_R") or 0) > 0 and sym_pos >= 6
          and share is not None and share >= 0.5)
    return "PROMISING" if ok else "WEAK"


def build():
    rows, seen, dropped = [], {}, []
    files = sorted(glob.glob(os.path.join(RESULTS, "*.json")),
                   key=lambda p: (os.path.basename(p).startswith("verify_"), p))   # originals first
    for path in files:
        stem = os.path.basename(path)[:-5]
        if stem.startswith("forward_"):
            continue
        try:
            d = json.load(open(path))
        except Exception:
            continue
        if not (isinstance(d, dict) and {"module", "fn", "tf", "selected_params", "load"} <= set(d)):
            continue
        key = cfg_key(d["module"], d["fn"], d["tf"], d["selected_params"], d["load"])
        if key in seen:
            dropped.append({"file": stem, "duplicate_of": seen[key]})
            continue
        seen[key] = stem
        fam = family_of(stem)
        per = d.get("selected_OOS_per_symbol", {})
        rows.append({
            "id": stem, "family": fam, "module": d["module"], "fn": d["fn"], "tf": d["tf"],
            "params": d["selected_params"], "load": d["load"], "symbols": d.get("symbols"),
            "n_grid_configs": d.get("n_configs"),
            "prior_IS": {k: d["selected_IS"].get(k) for k in KEEP},
            "prior_OOS": {k: d["selected_OOS"].get(k) for k in KEEP},
            "prior_OOS_harsh_avg_R": (d.get("selected_OOS_harsh_costs") or {}).get("avg_R"),
            "prior_OOS_symbols_positive": sum(1 for v in per.values() if (v.get("avg_R") or 0) > 0),
            "prior_grid_share_positive": (d.get("all_configs_OOS_avgR") or {}).get("share_positive"),
            "formal_class": formal_class(d),
            "family_verdict": FAMILY_VERDICT[fam][0], "family_verdict_source": FAMILY_VERDICT[fam][1],
            "role": [],
            # signal reads df["funding"] -> forward entries only to 2026-11-30 (funding archive ends there)
            "funding_signal": d["fn"].startswith(("fcrowd", "oicrowd")) or d["fn"] == "funding_drift",
            # metrics-based configs are run on the raw archive and on harmonized stamps (see prereg, section 3)
            "variants": ["raw", "harm"] if d["load"].get("metrics") else ["raw"],
        })
    by_id = {r["id"]: r for r in rows}
    for p, c in PRIMARY.items():
        by_id[c["registry_id"]]["role"].append(p)
    for s, rid in SECONDARY_IDS.items():
        by_id[rid]["role"].append(s)
    return rows, dropped


DONCH = {"module": "strategies.trend_momentum", "fn": "donchian", "tf": "1h", "load": {"dvol": True}}
# pre-registered runs that are NOT among the 127 runner files (regime twins, holdout universes)
EXTRA = [
    {"id": "X_donch_1h_dvol_hi", **DONCH, "params": {"n": 120, "k": 3.0, "regime": "dvol_hi"}, "universes": ["main", "holdout"],
     "prior_OOS": {"n": 440, "avg_R": -0.204, "t_stat": -2.24}, "source": "trend_momentum_e_regime_1h.json grid"},
    {"id": "X_donch_1h_rv_lo", **DONCH, "params": {"n": 120, "k": 3.0, "regime": "rv_lo"}, "universes": ["main", "holdout"],
     "prior_OOS": {"n": 706, "avg_R": 0.327, "t_stat": 2.61}, "source": "trend_momentum_e_regime_1h.json grid"},
    {"id": "X_donch_1h_rv_hi", **DONCH, "params": {"n": 120, "k": 3.0, "regime": "rv_hi"}, "universes": ["main", "holdout"],
     "prior_OOS": {"n": 484, "avg_R": -0.275, "t_stat": -3.86}, "source": "trend_momentum_e_regime_1h.json grid"},
]
# registry configs that are additionally run on the 10 holdout symbols
HOLDOUT_IDS = ["trend_momentum_c_tsmom_1d", "funding_positioning_C_level_4h", "oi_flow_squeezefollow_1h",
               "trend_momentum_b_emapb_4h", "trend_momentum_e_regime_1h", "trend_momentum_a_donchian_1h",
               "oi_flow_capitfollow_1h", "oi_flow_impulsectl_1h", "funding_positioning_R2ctlPrice_4h"]


def main():
    rows, dropped = build()
    cls = {}
    for r in rows:
        cls[r["formal_class"]] = cls.get(r["formal_class"], 0) + 1
    out = {
        "created": "2026-12-07", "note": "Prior (Sep 2026) numbers only. Built before any forward result was computed.",
        "research_data_end": "2026-08-31", "forward_start": "2026-09-01",
        "n_configs": len(rows), "dropped_duplicates": dropped, "formal_class_counts": cls,
        "primary": PRIMARY, "secondary_ids": SECONDARY_IDS, "family_verdicts": FAMILY_VERDICT,
        "extra_configs": EXTRA, "holdout_runs": HOLDOUT_IDS,
        "forward_window": {"entries_from": "2026-09-01", "entries_to": "last bar in cache (2026-12-05)",
                           "funding_signal_configs_entries_to": "2026-11-30",
                           "open_at_end": "marked 'end' at the last close; reported with and without"},
        "configs": rows,
    }
    path = os.path.join(RESULTS, "forward_registry.json")
    with open(path, "w") as f:
        json.dump(out, f, indent=1)
    print(path, "configs", len(rows), "dropped", dropped, "classes", cls)
    for r in rows:
        if r["formal_class"] == "PROMISING" or r["role"]:
            print(r["id"], r["formal_class"], r["role"], r["prior_OOS"]["n"], r["prior_OOS"]["avg_R"],
                  r["prior_OOS"]["t_stat"])


if __name__ == "__main__":
    main()
