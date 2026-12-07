# loggers_amend2 progress (resume from here)
- 2026-12-07 11:43 start. No prior progress. Verifier jobs (liqnull, gwnull, pipeline) still running and use 3 of 4 CPUs.
- Plan: (1) read code + verifier helpers, (2) write A9 in prereg (append-only), (3) code F1-F7 + L fixes, (4) unit tests,
  (5) null studies (W, L >=500 runs; G1-G4), power at day-120, (6) README + owner summary, (7) report loggers_amend2.md.
- 2026-12-07 11:44 (orchestrator): stopped the first verifier's orphaned null runs (liqnull, gwnull, pipeline; PPID 1, old code) to free CPU. Their partial CSVs stay; the scripts are resumable if you need them.
- 11:55 read all code + verifier report/helpers. Verifier report placeholders (__SHORT__ etc.) not filled yet; its liqnull/gwnull/pipeline
  jobs run in-process (my edits do not affect them unless they restart). Verifier interim: L own/brk CANDIDATE 1.3-3.7%, W2 CONF 0.6%.
- Design decisions (draft): F1 = decide on t_day unless n_weeks>=20 + crit max(3,t_{G-1}(.9985)) / max(2,t_{G-1}(.975)), exact t quantile
  (incomplete beta, numpy). F2 = all distinct shifts when D<=1000 else 1000 distinct w/o replacement; p floor 1/(D+1); when floor>0.003
  CONFIRMED needs p==floor (beats all) and size rests on F1 t. F3 = prototype stratified liquidation-shuffle placebo (week x signed
  own-move-in-sigma bin, joint long/short per bar) replacing within-set permutation p; A8 -> symmetric attribution note.
  L placebo only at looks (exploratory pass skips it: CPU).
- ~11:58 A9 appended to research/loggers_prereg.md (append-only, 0 deleted lines). Prototype own: p_sets<=.05 9%, p_shuf 0-2%, cand 2.9%->0/44.
- ~12:01 code F1-F6 done in common/gex/whales/liq/run_all (fast tests pass). Null study script results/loggers_amend2_null.py
  (resumable; csv results/loggers_amend2_null_{w,g23,g14,l_a,l_b}.csv). Started 2 background processes:
  A: --what l --models own,brk --part a ; B: w(ar x2 seeds, trend) -> g23 -> g14 --step 5 -> l lev,move1h --part b.
  To resume: rerun the same commands (they skip finished keys). Prototype proto_shuffle stopped (scratch).
- NOTE: A9.1 example 'G = 36 -> 3,23' is wrong (t_35(.9985)=3.19); append an erratum line at the end of A9 (append-only).
