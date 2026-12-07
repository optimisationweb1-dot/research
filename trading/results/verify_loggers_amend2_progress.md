# verify_loggers_amend2 progress (independent verifier of amendment A9)
- 2026-12-07 start: no prior progress file. Read prereg (A9 at line 412, A9.7 at 508), author report loggers_amend2.md, code.
- git: `git diff 66fa97c -- research/loggers_prereg.md` +111/-0 deleted lines; `git diff HEAD` +13/-0 (A9.7 uncommitted). OK.
- early observations: A9.7 itself states G2 CONFIRMED 1.55% (4/258) under price-trend gamma null -> per-test bound fails unless refuted;
  A9.6 text "CONFIRMED_STAT <= 0.15%" contradicts A9.7 for G2.
- 13:35 nulls started (resumable): results/verify_loggers_amend2_null.py via scratchpad workerL.sh (L: brk,wick step8; trend3d,brk4h,own step16; brk,wick d180/240)
  and workerB.sh (w,g23,g14 d120 step2; then d180/240). Lib: results/verify_loggers_amend2_lib.py (own generators). L placebo only when it can change the verdict + 10% calib.
  If outage: rerun the same scripts (they skip done keys).
