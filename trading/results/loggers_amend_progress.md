# loggers_amend progress (2026-12-07)
- [x] read prereg, review_live_tools.md, seqlooks.py
- [ ] read analysis code
- [ ] amendment appended to prereg
- [ ] A3 late rule
- [ ] past-only matched controls L1/L2 (+ check G1/G4, G2/G3, W1/W2)
- [ ] sequential schedule (no CONFIRMED before scheduled look)
- [ ] synth/test updates (truncation, null FPR, power)
- [ ] run tests, run_all empty + synthetic
- [ ] README, report loggers_amend.md
- [x] read all analysis code (10:15 UTC). Findings: L1/L2 controls use +-12 bars (future) and bars after the event;
      W1/W2 wallet classes (P population) computed on the WHOLE sample (future positions -> survivorship);
      G1-G4: no future-conditioned selection found (touches, placebo levels, dedup, cooldown, z-scores all past-only).
      Repeated looks: all 8 tests (daily job).
- decision: option (b) single confirmatory look per test at day 120 of collection (fallback 180, 240 only if INSUFFICIENT)
- [ ] prototype null (real 5m prices, mechanical liquidations) to choose matching vars (scratchpad)
- [x] prototype null (scratchpad/amend/proto_null.py, real BTC/ETH/SOL 5m, 11 windows x 120 d, mechanical liq):
      L1 mean t_day: old -1.96 (|t|>=2 in 6/11), past-only m3+sigma -0.96, past-only m3+m1(0.75-1.25)+sigma -0.14 (0/11), abs-tol m1 -0.02 (2/11)
      -> choose past-only + 15m move + own-bar move ratio + sigma24
- [x] amendment appended (A3-A7) to research/loggers_prereg.md
- [x] code: liq_eval (A3 untimed/late, trailing coverage, lag report, sensitivity, A4 match_controls, cutoff/start),
      whales_eval (A5 classify_asof, populations_asof, cutoff/start), gex_eval (cutoff/start windows),
      common (LOOK_DAYS 120/180/240, settle 3 d, explore_label), run_all (exploratory relabel, confirmatory looks,
      frozen state/analysis_confirmatory.json, new report). Empty state run OK (10:26 UTC).
- [ ] synthetic state run, synth.py (mechanical null, schedule null study), test_analysis.py updates
- [x] schedule null (20k sims/rate): sched t+p FPR 0.10-0.18%, t-only 0.21-0.35%; daily t+p 2.2-4.4%, t-only 3.3-7.2%
- [x] matching variants under mechanical null on real prices (scratchpad diag_variants*.py): amended A4 (reuse, m3
      nearest) leaves residual ~ -3..-8 bp (mean t -0.5..-1.0) vs old -8..-11 bp; tighter / sigma-unit / no-reuse
      variants do not remove it and drop matched share < 50%. DECISION: keep A4 as written, document residual,
      add A8 interpretation note to prereg (no design change).
- [ ] NEXT: synth mechanical_null_study over coin triples; tests; runs; README; report
- [x] full null studies done (results/loggers_amend_schedule_null.csv, results/loggers_amend_mechanical_null.csv):
      sched t+p FPR 0.12-0.15% (+-0.008), daily 0.6-4.6%; mechanical null 66 windows: L1 mean t v0 -1.97, amended -0.48,
      |t|>=3: 21% -> 6%, |t|>=3 & |est|>=20bp: 2.3% (amended). Residual is continuation-signed (Aug-2025 regime).
      DECISION: A8 note: continuation-signed L verdicts not attributable to liquidations; reversal OK; recommend
      stratified liquidation-shuffle placebo as a separate pre-registration before 2027-01-29.
- [x] fast tests pass; A8 appended to prereg + code flag (attribution) (11:1x UTC)
- [ ] NEXT: slow tests, power study, README, report
- [x] FULL test suite passes (3m41s). Truncation test found an unstable tie sort in gex _dedup (placebo events depended
      on later rows) -> fixed with mergesort (also whales find_events).
- [ ] power study running: python3 -m live.analysis.synth --power --reps 24 --workers 1 --csv results/loggers_amend_power.csv
      (resumable: re-run the same command, it skips datasets already in results/loggers_amend_power_runs.csv)
- [x] README updated; run_all empty (rc 0) and small synthetic 30 d v2 (rc 0, 20 s, 77 lines) done
- [ ] power study in progress (~32 s/dataset, 72 datasets); report draft being written
- [x] report draft results/loggers_amend.md written (power table placeholder); classify_asof memory tweak (int32/float32);
      run_all: no secondary reads when secondary=False. Fast tests pass. Waiting for power study (ETA ~11:25 UTC).
- [x] power table filled (11:25 UTC); final test suite passed earlier on final code (3m24s); run_all empty + small OK
- [ ] NEXT: StructuredOutput
- power study 36/72 at 11:04 UTC
- [x] DONE 11:26 UTC: report results/loggers_amend.md complete
