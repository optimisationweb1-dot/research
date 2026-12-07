# crossasset — progress (update after every finished step)

Started 2026-12-07. Owner of: strategies/crossasset_*.py, results/crossasset_*, research/crossasset_prereg.md, data/ext/crossasset/.

## Status
- [x] read REPORT.md, forward_test.md, bt/README.md, bt/engine.py, strategies/trend_momentum.py
- [x] probe sources (reachability only, no returns)
- [x] STEP 0 prereg + sha256 (research/crossasset_prereg.md, results/crossasset_prereg_hash.txt, results/crossasset_prereg_power.json)
- [ ] STEP 1 data download, QC, manifest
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
- NEXT: strategies/crossasset_data.py (download -> data/ext/crossasset/raw, QC -> data/ext/crossasset/clean/*.csv, results/crossasset_manifest.json), then addendum + frozen power, then run.
