# kit_round5_fix progress

Started 2026-12-07. Sandbox: /tmp/claude-0/s/914018208470/scratchpad/kit_round5_fix/ (helpers as-sim.sh, sync.sh,
run_suites.sh, run_scripts.sh, base.sh, final.sh; srv/before/repo = kit at start, HEAD 3bd4a1d).

## Steps
- [x] read round-4 reports (6) fully
- [x] sandbox built, sha_start.txt (50 files)
- [x] baseline 15:33-15:38: suites 61/130/52(1s)/69/5/54(1s), guard 18/46/0, 11 jobs; scripts b1 DOS4 NOTE3 SAFE10,
      b1signed DOS3 NOTE2 SAFE12, sig3 ATTACK2 INFO1 NOTE2 SAFE9, b1text SAFE4, r2 ATTACK3 DOS2 NOTE4 SAFE5,
      text4 NOTE1 SAFE7, r4 NOTE2 SAFE12, text4r2 NOTE3 SAFE7, r4r2 ATTACK3 NOTE2 SAFE1, guard2 26/0, scan 67/19,
      fca 187/3, fcm 41/0, doccheck 723/0, control 66/66
- [x] code: sync_reports.py (public guard exit 9 / exit 5 on a network error of the check, NOTE being-written,
      compiled files, RULE_FILES + rule_file(), T1 JSON_SEP), tick.py PYTHONNOUSERSITE; tests failing-first
      (12 new in test_sync: 10 FAIL + 2 ERROR on old code; 1 new in test_tick: FAIL on old code)
- [x] docs: README s2/s3, OWNER_GUIDE, SECRETS_POLICY, READONLY_KEYS, prompt v9, runbook v0.18 (D12), 001, ZHAO_AUDIT,
      INBOX_MODE_PROMPT
- [x] doccheck: round5_problems + 34 plants (100/100); new rules on start docs: 73 problems, on new docs 0
- [x] kit_round5_fix_text.py: before ATTACK1 NOTE2 SAFE2, after SAFE5
- [x] final.sh: before5 test_sync 142 (10F+2E), test_tick 62 (1F); after5 all OK (384 tests, guard 64); scripts final2
      (after last README edits): r4r2 ATTACK1 NOTE1 SAFE4, text5 SAFE5, doccheck 739/0, control 100/100, others as base;
      e2e 0/19; real history c7d2bca->3bd4a1d no REVIEW FIRST; sha_end: 14 files changed, STATUS/CLAUDE/cloud_signers same
- [x] report kit_round5_fix.md
