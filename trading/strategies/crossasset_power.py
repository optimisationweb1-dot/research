"""Power statement for the cross-asset holdout of the frozen P1 rule (TSMOM 1d, K=72, z0=0.5).

Uses ONLY market-years (series first/last dates) and numbers already published in
results/forward_test.md (crypto P1). It reads no price, computes no return and no strategy result.

    python3 -m strategies.crossasset_power            # planned universe (probe metadata) -> prereg
    python3 -m strategies.crossasset_power --frozen   # after STEP 1: market-years from the manifest

Model: pooled mean R of N trades, SE = sd_R / sqrt(N) * deff, verdict threshold t >= 2.0
(month-clustered). N = market_years * trades_per_market_year.
"""
import argparse
import json
import math
import os

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RESULTS = os.path.join(HERE, "results")

# planned universe: (first date, last date) as seen in the source probes on 2026-12-07 (metadata only);
# FX starts are the floating-regime floors fixed in the prereg, not the first row of the file.
PLANNED = {
    "GOLD": ("1996-09-03", "2026-12-07"), "SILVER": ("1997-08-28", "2026-12-07"),
    "PLATINUM": ("1997-08-28", "2026-12-07"), "COPPER": ("2008-01-02", "2026-12-04"),
    "WTI": ("1986-01-02", "2026-12-01"), "BRENT": ("1987-05-20", "2026-12-01"),
    "NATGAS": ("1994-01-13", "2024-04-05"),
    "EURUSD": ("1999-01-04", "2026-11-23"), "GBPUSD": ("1973-03-19", "2026-11-23"),
    "USDJPY": ("1973-03-19", "2026-11-23"), "USDCHF": ("1973-03-19", "2026-11-23"),
    "USDCAD": ("1973-03-19", "2026-11-23"), "AUDUSD": ("1983-12-12", "2026-11-23"),
    "NZDUSD": ("1985-03-04", "2026-11-23"),
    "SP500": ("2016-12-05", "2026-12-03"), "NASDAQ100": ("1986-01-02", "2026-12-04"),
    "EUROSTOXX50": ("1986-12-31", "2016-10-04"), "NIKKEI225": ("1949-05-16", "2026-12-04"),
    "US10Y": ("1962-01-02", "2026-12-03"),
}

# crypto P1 facts (results/forward_test.md, section 6 and 4.1)
CRYPTO = {"oos_trades": 395, "oos_coin_years": 20 * 20 / 12.0, "pooled_n": 468, "pooled_avg_R": 0.299,
          "pooled_t_naive": 3.04, "pooled_t_week": 1.83}
SD_R = CRYPTO["pooled_avg_R"] * math.sqrt(CRYPTO["pooled_n"]) / CRYPTO["pooled_t_naive"]      # ~2.13
TRADES_PER_365_BARS = CRYPTO["oos_trades"] / CRYPTO["oos_coin_years"]                          # ~11.85
TRADES_PER_MARKET_YEAR = TRADES_PER_365_BARS * 252 / 365.0                                     # ~8.2
DEFF_CRYPTO_WEEK = CRYPTO["pooled_t_naive"] / CRYPTO["pooled_t_week"]                          # ~1.66
T_CRIT = 2.0


def _years(a, b):
    from datetime import date
    y0, m0, d0 = map(int, a.split("-"))
    y1, m1, d1 = map(int, b.split("-"))
    return (date(y1, m1, d1) - date(y0, m0, d0)).days / 365.25


def _phi(x):
    return 0.5 * (1 + math.erf(x / math.sqrt(2)))


def power_table(market_years, trades_per_my=TRADES_PER_MARKET_YEAR, sd=SD_R):
    n = market_years * trades_per_my
    out = {"market_years": round(market_years, 1), "expected_trades": int(round(n)), "sd_R_assumed": round(sd, 3),
           "trades_per_market_year_assumed": round(trades_per_my, 2), "t_crit": T_CRIT, "by_deff": {}}
    for deff in (1.0, 1.5, 2.0, 3.0):
        se = sd / math.sqrt(n) * deff
        row = {"se": round(se, 4), "mde_80pct": round((T_CRIT + 0.8416) * se, 3), "power": {}}
        for mu in (0.05, 0.10, 0.15, 0.20, 0.30):
            row["power"][f"{mu:.2f}"] = round(_phi(mu / se - T_CRIT), 3)
        out["by_deff"][f"{deff:.1f}"] = row
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--frozen", action="store_true")
    a = ap.parse_args()
    if a.frozen:
        man = json.load(open(os.path.join(RESULTS, "crossasset_manifest.json")))
        my = {k: v["years"] for k, v in man["markets"].items() if v.get("accepted")}
        tag, path = "frozen universe (manifest)", os.path.join(RESULTS, "crossasset_power_frozen.json")
    else:
        my = {k: _years(*v) for k, v in PLANNED.items()}
        tag, path = "planned universe (probe metadata, before download/QC)", os.path.join(RESULTS, "crossasset_prereg_power.json")
    total = sum(my.values())
    res = {"what": tag, "inputs_from_crypto_P1": CRYPTO, "deff_crypto_week": round(DEFF_CRYPTO_WEEK, 2),
           "market_years_by_market": {k: round(v, 1) for k, v in my.items()}, "n_markets": len(my),
           "main": power_table(total),
           "sensitivity_half_trade_rate": power_table(total, TRADES_PER_MARKET_YEAR / 2),
           "sensitivity_sd_3": power_table(total, sd=3.0),
           "note": "power = P(month-clustered t >= 2.0 | true mean R = mu); deff = SE inflation from clustering "
                   "(crypto P1, week clusters: 1.66). No price or return was read."}
    json.dump(res, open(path, "w"), indent=1)
    print(json.dumps(res, indent=1))


if __name__ == "__main__":
    main()
