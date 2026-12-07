# verify_loggers_amend2 progress (independent verifier of amendment A9)
- 2026-12-07 start: no prior progress file. Read prereg (A9 at line 412, A9.7 at 508), author report loggers_amend2.md, code.
- git: `git diff 66fa97c -- research/loggers_prereg.md` +111/-0 deleted lines; `git diff HEAD` +13/-0 (A9.7 uncommitted). OK.
- early observations: A9.7 itself states G2 CONFIRMED 1.55% (4/258) under price-trend gamma null -> per-test bound fails unless refuted;
  A9.6 text "CONFIRMED_STAT <= 0.15%" contradicts A9.7 for G2.
- 13:35 nulls started (resumable): results/verify_loggers_amend2_null.py via scratchpad workerL.sh (L: brk,wick step8; trend3d,brk4h,own step16; brk,wick d180/240)
  and workerB.sh (w,g23,g14 d120 step2; then d180/240). Lib: results/verify_loggers_amend2_lib.py (own generators). L placebo only when it can change the verdict + 10% calib.
  If outage: rerun the same scripts (they skip done keys).
- [x] E2E physical truncation (results/verify_loggers_amend2_e2e.py --trunc -> _trunc_e2e.json): gex 657 / hl 231 / liq 161 numbers, 0 diffs vs cut folder and vs garbage prices after cut+4d; all 8 primary minimums met, L placebo p computed (floor 2/1001).
- [x] selection-step truncation (results/verify_loggers_amend2_trunc.py -> _trunc.json): L A4 brk 4261 / wick 5483 events 0 fails, strata 0 diffs; v0 positive control 6/6 fail; G extreme 12477 / zgma 12824 touches + regime_frame (incl below7) 0 fails; W 5 cuts 0 fails (events=0 in my hl generator).
- 14:45 done: null w d120 (1914 runs/test), g23 d120 (631/model), l brk+wick d120 (640/model). Running: workerB2.sh (daily replay -> g14 -> e2e batch 30 + sparse 12 -> w/g23/g14 d180/240),
  workerC.sh (g2fix.py, power.py g,w then l, l trend3d/brk4h/own step24, l d180/240). All resumable; rerun the .sh in scratchpad/v2 (or the commands inside) after an outage.
- FINDING: G2 CONFIRMED under my nulls: mech7 0.95% (6/631), mechvol 0.63%, mech3 0.16%, even markov (price-independent) 0.32% (2/631); G3 markov 0.32%, mech3 0.48%. All with p at the placebo floor (1/254 resp. 1/1001). -> fails per-test 0.3% / UB 0.5%.
- [x] daily replay null (e2e --daily, 140 days, seed 4242, start 2024-03-11): look frozen day 123 for all 3 folders, never changed; 0 verdict rows before look, 0 leaks in md outside sec 2, 0 bad JSON fields/strings. (all looks NO_EFFECT -> positive control queued)
- L d120 final: brk CONF 0/640, wick 1/640; CAND 1.4-2.5%.
- 15:05 chain B3 queued (waits 'done g14 120' in B2 log, kills B2, runs --daily-plant (positive control), e2e batch 24 + sparse 10, d180/240 nulls).
- soft leak noted: exploratory JSON at day 122 has conf t/p ~= look values (by design of A7/A9.4).
- doc finding: report sec 2 silently shows looks without hashes (pre-A9 frozen) under A9 thresholds; owner doc says update 'желательно до 29.01.2027' - must be mandatory before day 123.
- [x] daily replay POSITIVE CONTROL (e2e --daily-plant, seed 4343: planted G2 vol effect + whales leaning into next 24h): 0 verdict rows up to day 122, look frozen day 123 -> G2, W1, W2 CONFIRMED_STAT (+ secondaries); no leaks in JSON/md before.
- [x] g2fix (step 4, 200/model): F8 controls (below7 + ln RV7d) cut G2 mech7 1%->0, mechvol mean t +0.79->+0.27, 0/200 CONFIRMED; BLK (3-day clusters) does not help; power unchanged (planted in prices: A9 3.0%, F8 3.5% CONFIRMED at b=0.25).
- [x] power g,w (107 windows each): G1 0.2% 21.5% / 0.3% 59.8%; G2 b=.14 0%, .25 3.7%; G3 .1 0%, .2 22.4%; W1 .25% 0.9%, .5% 6.5%. power l running.
- 16:32 chain C killed by the 2h limit during L d180 (75 runs saved). Chain E started: studp.py (studentized shift placebo for G2/G3, F9), then L brk,wick d180 step40 / d240 step60. Chain B3 still on g23 d240 -> g14 d180/240.
- done: power l (58 windows/size, brk, placebo always): L1 0.2% 13.8% / 0.3% 36.2% CONFIRMED; L2 1.7% / 17.2%. e2e batch 24 full + 10 sparse (fallback looks at 180 work). L trend3d/brk4h/own d120 step24.
- 17:20 ALL RUNS DONE (11 446 null runs; e2e 24+10; daily 140 + plant; trunc; power; g2fix 319/model; studp 214). Report written: results/verify_loggers_amend2.md
  (template + fill script in scratchpad v2/report_template.md, v2/fill.py; tables from results/verify_loggers_amend2_summary.txt).
  Verdict: NOT confirmed (G2 0.51% pooled / 0.94% mech7, UB 0.89%; G3 worst 0.47%, d180 0.62%); no look-ahead; no leak; owner summary misses mandatory server update before day 123 and pre-A9 frozen-look display issue.
