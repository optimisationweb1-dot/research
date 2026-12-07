# loggers_amend3 progress (F13-F17)
- 2026-12-07 21:38 UTC: started. No prior progress. Verifier gex chains (pids 23179, 24199) still running (not mine).
- 21:50 Pilot for F14 design (scratchpad a3/pilot.py t-only 1270 runs; pilot3.py with real placebo verdicts, 2 workers) running.
  t-only: wkend mean t CONF none -2.02 / weekend dummy -0.05 / dow +0.15; fri24 -1.44 / -0.74 / -0.08. Calendar dummies raise
  t-sd under persistent-gamma nulls (markov 1.05 -> 1.15-1.19): legit (weekly residual pattern was 'helpful noise'); placebo should hold size.
- Stats hashes before changes: results/loggers_amend3_fhash_before.json (fhash.py in scratchpad a3).
- Driver written: results/loggers_amend3_g2null.py (r2 vs r3 on same worlds; null + power). Not run yet (needs F14 code).
- Plan: prereg A9.15-A9.19 -> code F13-F16 -> tests -> nulls -> A9.20 -> baseline -> README -> report.
- 21:56 prereg A9.15-A9.19 appended (before code). Earlier text byte-identical (prefix check).
- 21:56 FIRST live/analysis code edit starts now (verifier processes started after this time import A9r3 code).
- 21:59 code F13-F16 + tests written; SKIP_SLOW tests pass except baseline (expected until A9.20 + new baseline).
- 22:00 launched G2 null+power chains: results/loggers_amend3_run.sh 0|1 2 (logs scratchpad a3/run_w*.log; csv results/loggers_amend3_g2{null,power}_w{0,1}.csv). Smoke: wkend BTC 2024-03-01 r3 final CONFIRMED_STAT (look CAND +0.20, rep CONF +0.32) - residual calendar bias via Friday intraday + flips; noted.
- 22:02 restarted chains: first CSV rows had a variable column set (rep_est only when replicated) -> fixed schema, old CSVs moved to scratchpad a3/bad.
- 22:04 queued phase 2 (results/loggers_amend3_run2.sh -> loggers_amend3_calx.py: exploratory cell / slotwk calendar variants, not adopted) after chains 16209/16210.
- 22:15 verifier processes started after my first code edit (21:57): trunc.py 22:12:39, leak.py 22:14:49 (both import A9r3 code); queued in their run3 chain 2: power 0 1, gex 1 2 3 (will be A9r3 G2).
- 22:21 null done (2290 runs). Cancelled calx waiters (run mandatory tests first; calx later if time).
- 22:26 power done (687). replay running; calx started as single worker (0 of 1).
- 22:27 A9.20 appended; baseline A9r3 written.
- 22:30 full test suite PASSED (log scratchpad a3/tests_full.log); run_all empty state rc 0 (база A9r3: да); synthetic CLI run_all rc 0 (PENDING in frozen file).
- 22:32 README + report sections written; waiting for calx (exploratory) to fill [CALX] placeholders.
- 22:42 calx done (687 runs, no duplicates): no clear improvement from finer calendar controls; report placeholders filled.
- 22:42 DONE. Report results/loggers_amend3.md complete; no background processes of mine; baseline OK.
