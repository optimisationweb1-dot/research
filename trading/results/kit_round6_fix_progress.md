# kit_round6_fix progress

Started 2026-12-07. No earlier progress file for this key. Sandbox: /tmp/claude-0/s/914018208470/scratchpad/kit_round6_fix/
(copy of recheck5_attack_r2 sandbox, helpers with new S=; old logs in log_prev/).

## Steps
- [x] read round-5 reports (kit_round5_fix, kit_round5_fix_r2, recheck5_attack, recheck5_attack_r2, recheck5_operator, recheck5_operator_r2), STATUS paragraph (622265f)
- [x] sandbox clones reset to 157cd33 (kit = 622265f); srv/real = clone of /home/user/research (for r5r2 K03); helpers add r5r2 + text6
- [x] BASE run 18:03-18:09 as simtrader (devnull 666 before/after): suites 63/148/52(1s)/69/5/54(1s) OK, guard 18/46/0, 11 jobs, bash-n ok;
      scripts b1 D4N3S10; b1signed D3N2S12; sig3 A2I1N2S9; b1text S4; r2 A3D2N4S5; text4 N1S7; r4 N2S12; text4r2 N3S7; r4r2 A1N1S4;
      text5 S5; r5 A1N1S11; text5r2 R1S5; r5r2 COND1 NOTE2 SAFE5; guard2 26/0; scan 67/19; fca 187/3; fcm 41/0; doccheck 767/0; control 125/125
- [x] code: run_cmd own_group (killpg + SIGTERM forward) for the probe; PULL_RISK_NAMES .gitattributes/.lfsconfig; INSIDE lines not
      overridable (INSIDE_WHY/INSIDE_STOP); --expect N,M mandatory for --to (check_counts); help/usage text
- [x] tests: Sandbox.run auto --expect (true counts from origin); Round5R2Pull --reviewed assertion inverted; Round6Units (4), Round6Pull (3)
      new code: 12/12 OK (with Round5R2*); OLD code + new tests: 7 FAIL + 1 ERROR (all 8 new/changed)
- [x] cloud_signers comment (R8), key line sha of non-comment lines unchanged (bba86493...)
- [x] README s3 (N3 look, R7, N1/N5 count text, B1-r5r2 (a) working folder + separate env, R1, R2, R3, N4 list, N2 p4, own git show, R4 recovery, residual list)
- [x] prompt v11 (R10, s8 --expect/INSIDE/lfs), runbook v0.20 (s0 R10, 0.2 S12, s5 1b/2, D9 counts/INSIDE/R5, D12 R9, changelog), OWNER_GUIDE (s1 R1/R4/N2/env, D9, s7 R5, s8 item 6 residual), 001 R11, headless R10
- [x] doccheck round6_problems + 32 plants: 799/1 (fixed --reviewed owner word), control 157/157
- [x] results/kit_round6_fix_text.py (Z01-Z06): new kit RESIDUAL1 SAFE7 (Z02rii = boundary a)
- [x] shim.sh: copy of the kit whose missing --expect = true counts (for the old round scripts)
- [x] before (18:18-18:19, log/final_before.txt): old code + 8 new/changed tests 7F+1E; new doccheck on old docs 70 problems;
      model on old kit ATTACK3 NOTE3 RESIDUAL1 SAFE1
- [x] final runs (final.sh 18:19-18:27): suites 63/155(1F: FullCommitId.test_head_after... called pull_to without expect -> test
      adapted to the new interface)/52/69/5/54; scripts literal (differences only from missing --expect) and shim (= base exactly);
      text6 RESIDUAL1 SAFE7; doccheck 799/0, control 157/157
- [x] final2 (18:28-18:31): suites 63/155/52(1s)/69/5/54(1s) OK, guard 18/46/0, 11 jobs, bash-n; real history c7d2bca..157cd33
      (17 commits, all signed, no REVIEW FIRST)
- [x] report trading/results/kit_round6_fix.md complete. DONE.
