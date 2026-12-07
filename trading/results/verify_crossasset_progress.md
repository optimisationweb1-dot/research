# verify_crossasset — progress
Started 2026-12-07 (verifier session 1). Owns only results/verify_crossasset*.
## Status
- [x] read docs (REPORT, forward_test, bt/README, crossasset.md, prereg, addendum)
- [x] (1) prereg integrity: all 26 hashes match (recomputed 10:23Z); prereg 09:30:46 < raw downloads 09:33 < addendum 09:39:18 < data.py 09:39:40 < manifest 09:39:49 < hashes 09:42:32 < run.py 09:45:46 (sha 19da123f = run_log) < main run 09:46:35; main/placebo run once per run_log
- [x] (2) data re-download + look-ahead hunt
- [x] (3) independent re-implementation + trade comparison (>=5 markets) + BTCUSDT R cross-check vs bt.engine
- [x] (4) statistics recompute
- [x] (5) K x z0 robustness table
- [x] (6) costs/financing realism
- [x] (7) wording review
- [x] write verify_crossasset.md
## Log
- 10:24Z: re-downloaded FRED DEXUSEU DEXJPUS DEXUSUK DEXSZUS DEXUSAL NIKKEI225 NASDAQ100 SP500 DGS10 DTB3, NBU xau/xag/usd, Westmetall Cu 2008/2015/2020/2026 -> data/ext/verify_crossasset/raw/. NBU: exchangedate D is calculated on calcdate D-1 (uniform lag; no cross-series use).
- ~10:25Z (2) DONE: results/verify_crossasset_data.py -> verify_crossasset_data.json. 11 series bit-identical to fresh downloads (EURUSD, USDJPY, GBPUSD, USDCHF, AUDUSD, NIKKEI225, NASDAQ100, SP500, US10Y rebuilt from DGS10/DTB3 to 5e-10, GOLD, SILVER) + copper 4 sample years exact. Differences only = documented Q3/Q6 removals. No FRED blank dates forward-filled.
- (3) results/verify_crossasset_impl.py (own rule) + verify_crossasset_compare.py -> verify_crossasset_compare.json. BTCUSDT/ETHUSDT 1d vs bt.engine+tsmom: identical (40/47 trades, dR<=5e-18).
- ~10:27Z (3) DONE: all 19 markets x 3 scenarios: 16340/16340 author trades matched (same entry/exit dates, dir, typeA), max|dR| 5e-6 (= csv rounding).
- (4) base stats reproduced exactly (verify_crossasset_stats.json "base"). NEW: zero-cost mean 2010-2026 = +0.010R (primary): no gross premium since 2010. Winsorized 5/95 mean D1 realistic +0.032 vs +0.159.
- ~10:30Z (4) placebo reproduced (circular p 0.006 / D1 0.002; non-circular same p). (5) grid done -> stats.json "grid" (frozen rank: D1 realistic mean 4/9, R_plan 4/9). NEXT: extra (portfolio, carry, Q6 restore, concentration), then report.
- ~10:33Z extra done (stats.json "extra"; extra2.json): since 2010 zero-cost +0.010R; always-long since 2010 +0.23..0.28R vs P1 -0.079; top1% trades removed -> -0.012R; Nikkei 38% of sum; BingX gold funding +9.3% confirmed (data/ext/verify_crossasset/venues). NEXT: PAXG optional, then write verify_crossasset.md.
- ~10:35Z PAXG reproduced exactly (80/+0.210 vs NBU 41/+0.850). Placebo since 2010: timing -0.037R p 0.65. Pre-futures-era index/bond trades = 41% of D1 sum R; without them +0.107 t 1.93. Git e4d23e1 (09:40:37) holds prereg/addendum/manifest identical to now, before run 09:46:35. NEXT: write verify_crossasset.md.
- ~10:38Z report written: results/verify_crossasset.md. ALL STEPS DONE.
