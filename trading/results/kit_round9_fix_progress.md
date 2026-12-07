# kit_round9_fix progress

- 2026-12-07 21:40 start: read kit_round8_fix.md, recheck8_attack.md (GO; N1-r8..N6-r8), recheck8_operator.md (GO; П-1..П-8),
  STATUS.md cloud rule + public-repo item (commit 8f052f3).
- sandbox /tmp/claude-0/s/914018208470/scratchpad/kit_round9_fix/ (copy of kit_round8_fix srv; helpers S= changed; sync.sh
  also copies recheck8_attack.py and kit_round9_fix_*.py; run_scripts.sh runs r8 and text9 if present)
- 21:39 base run started (kit = working tree at 2d71c31, STATUS 8f052f3); suites 63/180/52(1s)/69/5/54(1s) OK, guard 18/46/0
- experiments as simtrader (srv/adhoc/x1.sh, x2.sh): git 2.43 read-tree into a scratch index refuses git~1 (any case,
  trailing dots/blanks, ':x', after a backslash) with 'invalid path'; HFS-ignorable '.git' only with core.protectHFS=true;
  `worktree remove --force --force` clears a locked registration (with or without folder); never-existing folder:
  "fatal: ... is not a working tree" (rc 128), prune and branch -D still rc 0; `worktree add` on a missing+locked
  registration: rc 128 "missing but locked worktree" (the exit-2 loop of N3-r8)
- tests first (test_sync.py: Round9Units 2, Round9Sync 8, Round9Inbox 2): on OLD code 11 FAIL, 1 OK (the guard test
  "an environment failure is not tampering" passes on old code by design) -> log/newtests_old1.txt 21:51
- base 21:39-21:51 (log/base_*): suites 63/180/52(1s)/69/5/54(1s), guard 18/46/0, 11 jobs; scripts = round-8 numbers
  (text7 ATTACK4 RESIDUAL1 SAFE1, r7 ATTACK1 NOTE1 RESIDUAL1 SAFE5, text8 RESIDUAL1 SAFE8), r8 NOTE3 RESIDUAL1 SAFE7;
  doccheck 836/2 (both: R9_STATUS phrases that 8f052f3 rewrote: '...git config --global --list' now with HOME=/root,
  'Если новый номер уже есть на origin, push не нужен' now 'Сначала git fetch ...'), control 219/219
- code (sync_reports.py): git_refuses_name (NTFS git~N/.git pieces incl. after a backslash, HFS-ignorable dot, >255
  bytes) in report_path_foreign; commit_git_refuses (read-tree into a scratch index, protectNTFS/HFS on) in the exit-10
  gate; checkout_failed: a failed worktree add / reset --hard on a report-branch commit with a git refusal -> exit 10
  (D13), otherwise the old code with an honest line; unlock_stale_worktree ('initializing' lock of OUR folder);
  LOCAL_REPORT_BRANCH_FIX with --force --force; outbox/logs skip names that are foreign or not UTF-8; Staging.add skips
  non-UTF-8 rels; builtin_status shown_name; move_outbox: sha256 of the bytes read + inode, re-check after the move,
  back to the outbox on a change; sent ledger live/state/_sync/sent.tsv; mode_inbox: delivered replies (outbox_sent
  and ledger) stay answered, SENT line + WARNING naming the task and the removing commit (or the rewritten tip);
  scan-only: non-UTF-8 name WOULD NOT BE SENT; exit-1 lines: tell the owner (П-5); П-8 grammar
- new tests on new code 12/12 OK (log/newtests_new2.txt); full test_sync in dev 192 OK (1 skip: dev lacks tools/)
- docs: README (П-1 fetch first, baseline sentence, П-4 gc.auto=0, П-5 exit 1, N1 names, N2 answered rule + s3 sentence,
  --to/--expect once in point 2, N6 git show of the prompt under the reading rule), prompt v14 (s4: git~1, П-6 order,
  П-3, SENT warning, П-5), runbook DRAFT v0.23 (s1, s5 bullets, D13 command/П-3/removed reply, changelog), OWNER_GUIDE
  (D13 + git~1 + removed reply, exit-1 forwarding), headless (exit 1 to the owner, SENT never again)
- doccheck: round-8 constants moved to round-9 wording (R9_CODE dot names, R9_LOCAL_CMD, R9_P2, R9_STATUS), versions
  moved to round 9; round9_problems + 33 plants: 854/0, control 246/246 (22:3x)
- extra unit test (Staging guard): new code 13/13 OK; old code 12 FAIL + 1 OK (guard test, by design)
- 22:2x final1 (suites + scripts + shim) running in background on the files of ~22:20
- final1 22:06-22:3x (files of 22:06, before the Staging guard, the new-clone test and wording tweaks): suites 63/192/
  52(1s)/69/5/54(1s), guard 18/46/0, 11 jobs; literal scripts = base except r8 NOTE3 RESIDUAL1 SAFE7 -> SAFE11 (F04,
  F07, F08, F10, F11 now SAFE); shim = round-8 shim except r8 SAFE11; doccheck 854/0, control 246/246
- before-measurement: new doccheck on the documents at the start (srv/before9 = HEAD kit + STATUS 8f052f3): 84 problems
- 14th test (new clone: worktree add refused -> exit 10, both copies named, "hold"): old 13 FAIL + 1 OK
  (log/newtests_old3.txt), new 14/14 OK (log/newtests_new3.txt)
- 22:28 final2 (final files) started
- final2 22:28-22:41 on the final files (devnull 666 everywhere): suites 63/194/52(1s)/69/5/54(1s) = 437 OK, guard
  18/46/0, 11 jobs, bash-n OK; literal scripts = base except r8 SAFE11; shim = round-8 shim except r8 SAFE11; text8
  RESIDUAL1 SAFE8; guard2 26/0, scan 67/19, fca 187/3, fcm 41/0; doccheck 854/0, control 246/246
- report trading/results/kit_round9_fix.md written
