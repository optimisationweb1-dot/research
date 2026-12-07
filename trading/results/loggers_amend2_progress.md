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
- 12:07 unit tests test_a9_stats, test_a9_shuffle added and pass; test_synthetic extended (F4 JSON why/attribution, F5 section 3,
  F6 hashes + changed-hash warning, F7 line, L p_floor 2/1001) passes in 148 s. README updated (A9 section).
  Verifier processes (liqnull/gwnull/pipeline) are no longer running (stopped ~11:43); their report still has placeholders.
- NEXT: when null A ends -> synth power: python3 -m live.analysis.synth --power --reps 24 --workers 1 --csv results/loggers_amend2_power.csv
  (resumable via results/loggers_amend2_power_runs.csv); when null B ends -> real power: python3 results/loggers_amend2_power.py
  then full test suite, run_all empty + synthetic, summary, report, erratum line in A9.
- 12:22 A9.7 appended (G2 price-trend note from null: mech CONF 4/258, CAND 3.5%; erratum 3,23->3,19). G2 attribution + trend_phi coded in gex_eval/run_all.
- 12:37 null A done (352 runs own+brk). Shuffle at day 240: 58 s, +200 MB. Started synth power: python3 -m live.analysis.synth --power --reps 24 --workers 1 --csv results/loggers_amend2_power.csv (resumable via _runs.csv; TMPDIR scratch)
- 12:40 report draft results/loggers_amend2.md written with placeholders <...> filled by scratch fill.py from CSVs
  (scratchpad a2/fill.py; tables from results/loggers_amend2_summary.py). README: A9.7 rows. Null W/G final (774/516/258 runs).
  L: own/brk/lev 176 each done; move1h limited to ~88 runs (2 triples, 14 s/run) then null B is stopped and
  real power (results/loggers_amend2_power.py) starts. Synth power running (~31 s/dataset, ETA ~13:13).
- REMAINING: real power, synth power, full test suite, run_all synthetic final, summary.txt, fill report, StructuredOutput.
- 12:53 null B stopped at move1h 88 runs (2 triples; lev 176). Real power started: python3 results/loggers_amend2_power.py --what L,W1,G2,G1 (resumable)
- 13:05 real power done (results/loggers_amend2_power_real.csv). Full test suite started.
- 13:13 synth power done (results/loggers_amend2_power.csv, _runs.csv). Summary -> results/loggers_amend2_summary.txt.
  Report results/loggers_amend2.md filled (no placeholders). run_all empty rc 0 (56 lines), synthetic 124 d v2 rc 0 (68 s, 113 lines).
- 13:20 final full test suite: ALL ANALYSIS TESTS PASSED (152 s); SKIP_SLOW 9 s. DONE (only StructuredOutput left).
