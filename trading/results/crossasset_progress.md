# crossasset — progress (update after every finished step)

Started 2026-12-07. Owner of: strategies/crossasset_*.py, results/crossasset_*, research/crossasset_prereg.md, data/ext/crossasset/.

## Status
- [x] read REPORT.md, forward_test.md, bt/README.md, bt/engine.py, strategies/trend_momentum.py
- [x] probe sources (reachability only, no returns)
- [x] STEP 0 prereg + sha256 (research/crossasset_prereg.md, results/crossasset_prereg_hash.txt, results/crossasset_prereg_power.json)
- [x] STEP 1 data download, QC, manifest (16 markets / 646.3 market-years primary; 9 / 319.8 letter), power frozen, hashes appended 09:42Z
- [ ] STEP 2 run (once per cost scenario)
- [ ] STEP 3 Binance TradFi perps
- [ ] STEP 4 practical mapping
- [ ] report crossasset.md + json + trades csv.gz

## Log
- 12-07: start. No previous progress file found.
- 12-07: sources probed. USABLE (no UA spoofing): FRED fredgraph.csv (FX DEX*, DCOILWTICO, DCOILBRENTEU, NASDAQ100, NIKKEI225, SP500, DGS10, DTB3), EIA hist_xls (RNGC1-4, RCLC1; futures end 2024-04-05), NBU exchange_site API (xau/xag/xpt/usd since 1996-97), NBP API (gold 2013+), ECB eurofxref-hist.zip, BoE IADB csv, STOXX hbrbcpe.txt (SX5E 1986-2016), Nikkei official csv (2023+), Westmetall yearly tables 2008-2026 (Au, Ag EUR/kg; LME_Cu_cash USD/t), data.binance.vision (S3 listing works).
  NOT USABLE: stooq, Yahoo (429 unless browser UA spoof - not done; a spoofed-UA multi-site probe was denied by the permission classifier), LBMA (403), Nasdaq Data Link (403), Dukascopy (429), Bundesbank gold/DAX keys (404).
- 12-07: Binance USD-M TradFi perps with 1d archives: XAUUSDT 2025-12.., PAXGUSDT 2025-03.., XAUTUSDT 2026-03.., XAGUSDT/XPTUSDT/XPDUSDT 2026-01.., COPPERUSDT 2026-03.., CLUSDT/BZUSDT/NATGASUSDT/SPYUSDT/QQQUSDT 2026-04.., EWJUSDT 2026-03.. (SPXUSDT = memecoin, excluded). PAXG spot 2020-08..
- 12-07: prereg written + hashed. Power (planned): 19 markets, 769 market-years, ~6290 trades; MDE(80%) 0.15R at deff 2.
- 12-07 (session 2): resumed from this file. Manifest already had 20-bar Q9 (built right after the addendum). Ran crossasset_power --frozen -> results/crossasset_power_frozen.json (646.3 my, ~5288 trades, MDE80 0.166R at deff 2) and crossasset_power_frozen_letter.json (319.8 my, MDE80 0.236R). Hashes of manifest, power files, crossasset_data.py and all clean CSVs appended to crossasset_prereg_hash.txt (09:42:32Z). No strategy result computed yet.
- 12-07: wrote strategies/crossasset_run.py, crossasset_selftest.py. selftest (crypto only) PASS: P1 repro FWD 73/+0.457, OOS+FWD 468/+0.2994, t_week 1.83 (same as forward_common); placebo path u=0 identical (max dR 0.0); S3 crypto close-only vs OHLC: all +0.510 vs +0.397 (806 vs 942 trades), OOS+FWD +0.278 vs +0.299. Output data/ext/crossasset/run/selftest.json.
- 12-07 09:46-09:48Z: THE RUN done once (run_log.txt, code sha 19da123f...): main (36263 trades all variants), placebo 500 draws, report -> results/crossasset_results.json, crossasset_trades.csv.gz (1.45 MB).
  PRE-REGISTERED RESULT: primary 16 mkts/646 my: zero +0.259R t_m 4.70 (16/16 pos); realistic +0.061R t_m 0.69 share 0.75 p 0.006; harsh -0.237R; 2010-26 realistic -0.079 -> NEUTRAL. Letter 9/320 my: zero +0.328 t 4.43; realistic +0.089 t 0.58, share 0.78, p 0.060; harsh -0.312 -> NEUTRAL.
  FOUND: degenerate trades under close-only bars: (A) next close already through stop, slippage lifts entry above it, stopped same bar, risk ~0.0004% -> R -311 (US10Y 1973-01-19 realistic), -815 (COPPER 2013-02-21 harsh); (B) next close moves nearly to the stop before entry -> R -64 (GBPUSD 2005, also zero cost). Engine behaviour = spec, not a code bug; verdict stays. Plan: post-hoc diagnostics D1 (skip A like the bot), D2 (R vs planned risk at signal close), D3 (3x leverage cap), + diagnostic placebo for D2. Labelled not pre-registered.
- 12-07 ~09:55Z: strategies/crossasset_diag.py -> data/ext/crossasset/run/posthoc.json (+ placebo_D1D2.json). typeA: realistic 4 (3 in primary: GBPUSD 1977, NIKKEI 1954, US10Y 1973), harsh 7, zero 0.
  D1 (bug-fixed = bot skip rule): primary realistic +0.159R t_m 2.99, harsh -0.036, share 0.875, placebo p 0.002, 2010-26 -0.079 -> NEUTRAL (S2,S5 fail). Letter: +0.235 t 3.23, harsh +0.063, 2010-26 -0.049 -> NEUTRAL (S5).
  D2 (planned-risk R): primary +0.226 t 4.73, harsh +0.058, p 0.002, 2010-26 -0.009 -> what-if NEUTRAL; letter -> what-if SUPPORTS.
  Edge = pre-2010 + long side; 2010s negative. Carry asym6 (CFD style) -0.30R/trade > net edge. MOP ref Sharpe 0.64 (2010s 0.17), corr with P1 monthly 0.20.
- 12-07 ~10:10Z: STEP 3 DONE: strategies/crossasset_perps.py -> results/crossasset_perps.json (29 TradFi-style USD-M perps + PAXG spot; DIAUSDT = oracle token, excluded). Perps: 2-25 trades each, pooled OHLC -0.18R (n 261, 2026 only, meaningless). PAXG spot 2020-26: 80 trades +0.21R vs NBU gold 41 trades +0.85R; same state 68% of days. Funding Binance ann.: XAU +12, PAXG +5, XAG +18.6, XPT +16.8, CL -25, BZ -27, NG +65, SPY -2.7, QQQ +2.3. Carry at class funding: gold -0.15R/trade.
- 12-07 ~10:15Z: STEP 4 data: strategies/crossasset_venues.py -> results/crossasset_venues.json (BingX + Bitunix public API: min order $2-8, spreads, BingX funding history: gold +9.3%, silver +18.6%, Pt +21.8%, FX -3.5..+1.4%, SP500 -7.8%; weekend vol 11-20% of weekday; DAX no weekend candles). Bybit: REST 403, help pages 503; public.bybit.com/trading lists XAU, XAG, XAUT, PAXG, CL, BZ, EURUSD, GBPUSD, USDJPY, SPY, QQQ, EWJ perps (EURUSD from 2026-09-08, thin: $56-94k/day). Bitunix fees 0.02/0.06 only from 3P. ccxt check failed on TLS (ccxt ignores REQUESTS_CA_BUNDLE) - not verified.
- 12-07 ~10:25Z: posthoc + perps embedded in results/crossasset_results.json; trades csv.gz has typeA/R_plan (1.54 MB). results/crossasset.md written.
- 12-07 ~10:30Z: self-checks: all hashes in crossasset_prereg_hash.txt OK after runs; independent close-only implementation (strategies/crossasset_indep_check.py) = engine on GOLD/USDJPY/US10Y/COPPER x 3 scenarios (same n, entries, |dR|<4e-15, incl. typeA). bt/ and live/ untouched; deploy/ changes 10:13-10:20 are another agent's.
- STATUS: ALL STEPS DONE. Final: pre-registered NEUTRAL (both universes); bug-fixed D1 NEUTRAL.
- STATUS: STEP 2 DONE. NEXT (old): STEP 3 strategies/crossasset_perps.py (Binance TradFi perps klines+funding, PAXG spot), then report embed, STEP 4 web mapping, then crossasset.md.
- NEXT (was): strategies/crossasset_run.py: repro check (crypto P1 FWD 73/+0.457, OOS+FWD 468) + placebo-path identity, then run zero/realistic/harsh once, stats, placebo 500, reference MOP, S1-S4, appendix (WTI/Brent/NG).
- (old) NEXT: strategies/crossasset_data.py (download -> data/ext/crossasset/raw, QC -> data/ext/crossasset/clean/*.csv, results/crossasset_manifest.json), then addendum + frozen power, then run.
