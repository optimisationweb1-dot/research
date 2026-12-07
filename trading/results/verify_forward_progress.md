# verify_forward progress (verifier; owns only results/verify_forward*)

Started 2026-12-07 09:22 UTC.

## Done
- [x] Step 0: read REPORT.md, bt/README.md, engine docstring, forward_prereg.md, forward_test.md. Prereg hashes match forward_prereg_hash.txt and commit 96b38a1 (06:27:44Z); first results commit f1e7275 (06:35:51Z).

- [x] Step 1: prereg integrity. results/verify_forward_registry.py -> verify_forward_registry.json: 129 runner files in Sept commit 3cc406d, 127 unique, registry = 127, 0 field diffs, classes 99/21/7 reproduced, no Sept JSON changed since. Timeline: prereg hash 06:26:52Z, first forward trade parquet 06:27:29Z (filesystem), prereg commit 06:27:44Z, results commit 06:35:51Z. Pre-forward scratch scripts used end='2026-09-01'. harmonize boundary changed AFTER results (06:38, 03-01 -> 03-04-2024; declared deviation 1).
- [x] Step 2a: P1 recomputed (results/verify_forward_lib.py + verify_forward_recompute.py, bot's signal_from_candles + own state machine; and audit_bt): 73/73 trades match, max |dR| 5e-5; Sept OOS 203/+0.360 and 395/+0.234 reproduced. -> results/verify_forward_recompute_P1.json

## To do
- [ ] Step 2b: P2, P3 recompute (python3 results/verify_forward_recompute.py P2 P3)
- [ ] Step 3: statistics, placebo, always-short, end positions, funding
- [ ] Step 4: cross-check with replay
- [ ] Step 5: wording review; write verify_forward.md
- [x] Step 2b: P2 (live.crowd_bot.signals/process_symbol on Binance bars + own harmonized archive) 214/214 main, 188/188 holdout, max |dR| 3.5e-5; Sept IS 714/+0.122, OOS 1272/+0.083 reproduced under harm, raw gives 716/+0.098, 1272/+0.082. P3 (own re-implementation + audit_bt) 74/74 main, 67/67 holdout, max |dR| 5e-5; Sept 213/+0.171, 407/+0.089 reproduced under harm; raw 196/+0.136, 399/+0.065. -> results/verify_forward_recompute_P2.json, _P3.json
- [x] Step 3a: stats recomputed with own code (results/verify_forward_stats.py -> verify_forward_stats_P1/P2/P3.json): every number of forward_test.md sections 4-6 reproduced (t, pooled, CI, z_D, always short/long, placebo p: P1 0.24/0.042/0.47, P2 0.31 with all 575 offsets vs 0.26 reported with 500 random, P3 0.986; controls; funding). Verdicts reproduced: UNCHANGED / UNCHANGED / CONTRADICTED.
  Extra findings: P1 17 OOS trades exited inside the fwd window (+14.4R of fwd-period P&L booked as OOS, t_O 1.47 -> 1.59); P1 placebo neighbouring offsets corr 0.98; one short per symbol on 09-01 with the same stop = 20/20 stopped (-20.3R); P2 9 of 14 weeks negative, without best week avg R -0.012; P3 12 of 14 weeks negative.

## To do (rest)
- [ ] Step 3b: harm_root vs own harmonization; funding-signal configs cut at 11-30; registry-level arithmetic + audit_bt spot checks; rolling-window context
- [ ] Step 3c: re-mark P1 open shorts with data after 12-05 (Binance 12-06 archive / BingX)
- [x] Step 3b: harm_root vs own harmonization: 0 differing rows in the fwd window (578 rows differ on 2026-02-05 for APT, ETC only); fwd window convention T 09-01..11-15, E 11-16..12-05 on all 20 symbols. 34 funding-signal jobs (18 configs): FWD n == entries < 12-01 in all. Registry arithmetic (Spearman 0.60/0.47/0.54, shares 23.5/55.6/100%) reproduced from forward_registry_fwd.csv. audit_bt spot check 12 configs (results/verify_forward_spot.py -> verify_forward_spot.json): 12/12 match n and avg R.
- [x] Step 3c (Binance part): results/verify_forward_tail.py -> verify_forward_tail.json: with the Binance 12-06 daily archive P1 FWD sum goes +33.4R -> +22.4R (+$56), 20 shorts still open, market +2..+14% on 12-06. BingX forming candle: rate-limited (code 100410) at 09:50Z - retry later.
- [x] Step 4: results/verify_forward_replay.py -> verify_forward_replay.json. P1: replay's "engine warm 77 trades +94.10R" = trades with EXIT >= 10-01 (reproduced exactly; 20 of them entered before launch, +53.8R); warm entries >= 10-01: 57 / +40.3R; cold start 10-01: Binance 80 / +17.03R, BingX 80 / +17.79R (both equal to the replay's numbers); cold-only trades 43 (-40.6R, 18 on launch day), warm-only 20 (-17.3R). Replay BTC+ETH closed trades 8/8 equal to my cold BingX run, dR 0. P2: engine rule from 10-01 on Binance harm = 154 / +2.54R (replay says the same); replay frozen rule vs mine: 153 common entries, max |dR| 0.043; September alone = 60 trades +11.6R of the +14.1R.
- [x] Step 3d (found done after restart, 09:38): results/verify_forward_extra.py -> verify_forward_extra.json: 7 PROMISING configs weekly corr (crowd group mean 0.40), 4/7 have short sum >= total; rolling 14-week OOS windows: P1 fwd sum +33.4R exceeded by 23% of OOS windows, P2 +14.1R by 56%, P3 -34.0R below OOS min -13.1R.
## Run 2 (resumed 2026-12-07 after interruption)
- [ ] Step 3c BingX retry (optional)
- [ ] Step 5: wording review; write verify_forward.md
- [x] Run 2: fixed week-label bug in verify_forward_stats.py (FWD_weeks keys were all '1970-01-21'; grouping/t were right, only labels), re-ran P1-P3 stats (numbers unchanged).
- [ ] Step 3e: placebo leak check results/verify_forward_placebo.py (circular wrap = future signals for u>N/2) - running P1, then P2 P3
- [x] Step 3e: results/verify_forward_placebo.py -> verify_forward_placebo.json. Circular shift leaks: offsets u>N/2 put future signals (lead N-u) on most bars; P3 top-6 placebo offsets = lead 1..6 bars, P1 top-10% all lead-major. P1 all20 p_pl: prereg 0.24 -> leak-free 0.013-0.07 (lag-major 0.041, gap>=20 0.069, lag-only u>=20 0.013); holdout 0.025-0.44 depending on construction. P2 0.19-0.31, P3 0.985-0.991: robust. Verdicts unchanged (P1 fails S2 and S3 anyway).
- [ ] Step 5: write verify_forward.md
- [x] Step 5: results/verify_forward.md written (sections 1-8, sources, not verified). P1 IS 239 vs 245 explained: bot needs 103 closes (first trade 2023-04-14 vs 2023-03-15); audit_bt gives 245.
