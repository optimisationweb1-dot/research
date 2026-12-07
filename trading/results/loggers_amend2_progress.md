# loggers_amend2 progress (resume from here)
- 2026-12-07 11:43 start. No prior progress. Verifier jobs (liqnull, gwnull, pipeline) still running and use 3 of 4 CPUs.
- Plan: (1) read code + verifier helpers, (2) write A9 in prereg (append-only), (3) code F1-F7 + L fixes, (4) unit tests,
  (5) null studies (W, L >=500 runs; G1-G4), power at day-120, (6) README + owner summary, (7) report loggers_amend2.md.
- 2026-12-07 11:44 (orchestrator): stopped the first verifier's orphaned null runs (liqnull, gwnull, pipeline; PPID 1, old code) to free CPU. Their partial CSVs stay; the scripts are resumable if you need them.
