# loggers_amend2_r2 progress (resume from here)
- 2026-12-07 17:13 start. No prior r2 progress. Previous round (key loggers_amend2) finished A9 + code; verifier (verify_loggers_amend2.md) NOT confirmed.
- Plan: read verifier report + A9 + code; write A10?? no: task says section 'Поправка A9, 2026-12-07' already exists -> append new dated section (see decision below);
  then code F8-F12, tests, nulls (W,L >=500; G1-G4), power d120, README + owner summary, report loggers_amend2_r2.md.
- 17:35 prereg: appended '## Поправка A9, 2026-12-07 (до каких-либо данных сервера) — второй раунд: A9.8–A9.14' (+113/-0,
  prefix byte-identical to scratchpad/prereg_before_r2.md, old sha f79fce205d63). A9.14 = placeholder header, fill after nulls.
  Decisions: F8 ln RV7d (mean sq, >=1000 bars) + below7 controls, prices from T0-9d; F9 replication for every CONF/CAND
  (120/180/240 fallback), final rules; F10 RULES='A9r2', live/analysis/A9_BASELINE.sha256, recompute looks without marker
  (old kept in 'superseded'), stored crit printed; F12 hide CONF stats from day D-10 until look; A9.13 reading rules.
- NEXT: code F8 (gex_eval), F9/F10/F12 (run_all, common), tests, then nulls (driver results/loggers_amend2_r2_null.py
  importing verify_loggers_amend2_lib read-only; pairing window s with s+120d for F9).
- 17:55 code F8 (gex_eval: regime_frame(hist=), _week_controls, rv_b7d+below7 in _rv_prep, HIST_PAD 9d), common (RULES,
  BASELINE, REP_DAYS, HIDE_DAYS, baseline_hashes, hash_diff, final_verdict), run_all (confirmatory w/ replication for
  CONF+CAND, _supersede, _set_final, section 2 rewritten, hide_before_look F12). Fast tests pass.
- 17:58 started nulls (resumable): scratchpad/amend2r2/workerA.sh (L d120 step12 off6, d180, d240, power l) and
  workerB.sh (w, g23, g14 d120; w d180/240; power g,w; g23 d180/240; g14 d180). Logs workerA.log / workerB.log there.
  Driver: results/loggers_amend2_r2_null.py -> results/loggers_amend2_r2_null_{w,g23,g14,l}.csv, _power.csv.
  If outage: rerun both .sh (they skip done keys).
- 17:31 tests added: test_a9r2_f8, test_a9r2_replication (F9 table + confirmatory fake evaluate + F10 supersede +
  F12 hide), test_a9r2_baseline (needs live/analysis/A9_BASELINE.sha256 - generate LAST after all code edits);
  test_synthetic updated (day 110 h1 hidden, look CONF pending, A9.8 note, base line) -> passes (136 s, worker B paused
  with kill -STOP during the run). README A9r2 section done (numbers line to refresh after nulls).
  Summary script results/loggers_amend2_r2_summary.py (-> _summary.txt/.json) works on partial data.
- 17:33 F12 implementation hides full+EXP+CONF numbers (+ real_vs0/follow_full/rev/q_exp) for open tests from
  day D-10 (record in A9.14: stricter than A9.12 text, because CONF ~ full - EXP). Section 5 prints 'N скрыты'.
  Replication of a test missing in evaluate output stays pending. test_synthetic: + deterministic recompute after
  removing the rules marker (gex, liq) and a missing hl family. run_all on empty state: rc 0, 57 lines.
  README: mandatory update paragraph at the top. deploy/*.md NOT mine -> paste-ready text goes in the report §7.
- NEXT: wait for nulls (worker A L, worker B g23...), then summary, A9.14 append, baseline, full suite, run_all synthetic,
  report loggers_amend2_r2.md.
- 17:37 provisional live/analysis/A9_BASELINE.sha256 written (regenerate after A9.14 append!). Full suite run 1:
  all ok up to synthetic (count bug in my assert fixed); synthetic + baseline then pass (158 s). whales_eval/liq_eval
  hashes unchanged vs verifier (f7de18f2df40 / 2f917dbb6216). Report skeleton results/loggers_amend2_r2.md (⟨…⟩ placeholders).
- 17:39 rebalanced chains (max 2 python procs): workerB.sh bash killed, its g23 d120 python (pid 1060) continues;
  workerB2.sh waits for 1060 then: g23 d120 (resume), g14 d120, w d180/240, power g,w. workerA.sh (L) continues;
  workerA2.sh waits for workerA.sh (pid 19790) then: g23 d180/240 step 12, g14 d180 step 8. All in scratchpad/amend2r2.
  If outage: run workerA.sh and workerB2.sh (without the wait lines) - all resumable.
  Summary script now also applies A9.9 to the verifier's null CSVs (read-only): 0 of 23 look-CONF with a following
  window replicated; G2 final 0/2541 (UB 0.12%).
  Interim own L: 1 final CONF via CANDIDATE->rep CONF (brk4h ADA+AVAX+LINK 2023-08..12, persistent breakout regime).
- 17:59 L d120 done (2120 runs). g23 d120 at 1600.
- 18:13 g23 d120 done (2548 runs + 4 earlier). B2 now g14 d120; A on L d180.
- 18:20 G2/G3 d120 (F8 code): look CONF G2 3/2548 (0.12%), G3 7/2548 (0.27%); final after pairs 0/2528, 0/2527.
  L d120: L1 look 2/2120 final 1/2116 (brk4h CAND->rep CONF), L2 1/2120 final 0. W d120: W1 1/1911 final 0.
  e2e248 (scratchpad/amend2r2/e2e248.py, worker A paused): strong: G1 G4 G2 L1 L2 final CONFIRMED_STAT after
  replication, W1 look CONF -> rep NO_EFFECT -> final NO_EFFECT, G3 NO_EFFECT at look; noise: all final NO_EFFECT;
  reports 111-114 lines; outputs scratchpad/amend2r2/e2e/ (report_*_d124/d248.md, e2e248.json). 354 s.
- 18:39 moved G fallback looks to workerB3.sh (waits for workerB2), killed waiting workerA2.sh
- 19:00 power g,w done; B3 running g23 d180/240 + g14 d180; A on power l (75/172).
- 19:01 report: owner tables, §3/§4 narrative, fill.py (scratchpad/amend2r2/fill.py) done; placeholders left: OWNER_POWER_TEXT, FX_FB, G_FB_N, N_TOTAL, N_POWER, FB_TEXT, POWER_TEXT, TEST_RESULT
- 19:20 worker A all done (power l). B3: g23 d180/240 done, g14 d180 running.
- 19:32 ALL nulls/power done. Next: summary, A9.14 append, baseline, full tests, report fill.
- 19:38 A9.14 appended (+24 lines; diff vs b2c0396 +137/-0; prefix byte-identical). Final baseline written
  (prereg 4f8aca3fc776..., run_all d49cbe66f690..., common dd9dc3681a73..., gex 4d9506f0af8e..., whales/liq unchanged).
  FULL SUITE: ALL ANALYSIS TESTS PASSED (167 s). run_all empty rc0 57 lines '= база: да'; synth 124 d rc0 116 lines.
  Report results/loggers_amend2_r2.md filled (no placeholders); e2e script saved as results/loggers_amend2_r2_e2e248.py
  (+ .json). README numbers + L persistent-regime note. DONE except StructuredOutput.
