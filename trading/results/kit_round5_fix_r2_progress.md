# kit_round5_fix_r2 progress

Started 2026-12-07. No earlier progress file for this key. Sandbox: /tmp/claude-0/s/914018208470/scratchpad/kit_round5_fix_r2/
(copy of kit_round5_fix sandbox, helpers with new S=).

## Steps
- [x] read kit_round5_fix.md, recheck5_attack.md (NO-GO: B1-r5), recheck5_operator.md (GO: S1-S12)
- [x] sandbox + baseline runs (16:41-16:47, devnull 666): suites 62/142/52(1s)/69/5/54(1s), guard 18/46/0, 11 jobs;
      scripts as recheck5 (b1 D4 N3 S10; b1signed D3 N2 S12; sig3 A2 I1 N2 S9; b1text S4; r2 A3 D2 N4 S5; text4 N1 S7;
      r4 N2 S12; text4r2 N3 S7; r4r2 A1 N1 S4; text5 S5; r5 A1 D1 N3 S8; guard2 26/0; scan 67/19; fca 187/3; fcm 41/0;
      doccheck 739/0; control 100/100)
- [x] B1-r5 text: README p.3 (hooks of the start commit, start known from outside, no checkout of unaccounted
      commits, new session on the full last id, Recovery by a clean session), OWNER_GUIDE s1 (exact version + first
      phrase), prompt s8 / runbook s5 (Claude files INSIDE the range); doccheck round5r2_problems + 26 plants (125/125);
      new rules on start docs: 52 problems; results/kit_round5_fix_r2_text.py Y01-Y04: before ATTACK5 SAFE1, after
      SAFE5 RESIDUAL1 (Y03b)
- [x] code: run_cmd kills the process tree on time-out + probe lowSpeed (N2-r5); push_urls/worst verdict (N3-r5);
      transient_risks: Claude files added+removed inside the range -> REVIEW FIRST (N5-r5/H01 server tripwire);
      QUEUED wording (S8); install.sh cron line -s + export PYTHONNOUSERSITE; tick runner -s (S7)
      tests: test_sync Round5R2* 6 new (old code 5 FAIL + 1 ERROR, new OK); test_tick 1 new (old FAIL, new OK;
      mutation runner without -s -> FAIL)
- [x] text: N1-r5 (count line), N4-r5 (--no-checkout), N5-r5, S1-S6, S9-S12; prompt v10, runbook DRAFT v0.19
- [x] final runs: before6 (old code + new tests) test_sync 148 5F+1E, test_tick 63 1F, Round3Pull inverted check FAIL;
      final2 17:12-17:17 after last edits: 391 tests OK + guard 18/46/0; scripts as base except r5 A1 N1 S11 (V03d,
      V05, V06 -> SAFE), text5r2 RESIDUAL1 SAFE5; doccheck 767/0, control 125/125; e2e 0/19; real history
      c7d2bca->b2c0396 13 commits no REVIEW FIRST; sha_end: 13 files changed, STATUS/CLAUDE/cloud_signers same
- [x] report kit_round5_fix_r2.md
