# kit_round8_fix progress

- 2026-12-07 start: reading round-7 fix, recheck7_attack, recheck7_operator, STATUS cloud rule (a954514).
- sandbox /tmp/claude-0/s/914018208470/scratchpad/kit_round8_fix/ (copy of kit_round7_fix; clones reset to a954514 = kit 6a74405;
  helpers S= changed; sync.sh copies recheck7_attack.py + kit_round8_fix_*.py; run_scripts.sh runs r7 and text8)
- base suites as simtrader 20:14-20:17 (devnull 666): 63/168/52(1s)/69/5/54(1s), guard 18/46/0, 11 jobs, bash-n OK
- finding: `env -i PATH=/usr/bin:/bin /usr/bin/git config --global --list` (STATUS wording) prints "fatal: $HOME not set";
  needs HOME=<passwd home>. Platform ~/.gitconfig here: user.name/email, user.signingkey, gpg.format=ssh,
  gpg.ssh.program=/tmp/code-sign, commit.gpgsign=true, http.proxyauthmethod=basic, core.checkstat=minimal,
  core.trustctime=false, push.negotiate=true, safe.directory=*  -> README must list them (like the GIT_* list)
- decisions: (b) incomplete report commit -> exit 1 (EXIT_INTERNAL, checked BEFORE push); --to twice -> 8;
  wrong well-formed counts at the id -> 8 (only 0,0 is "nothing to do"); mode != 100644 foreign (links, exec, gitlinks)
- base scripts 20:17-20:20: literal = round-7 final numbers; r7 NOTE2 RESIDUAL1 SAFE5; doccheck 810/1 (round-7 STATUS
  phrase '_sync/worktree' gone from the orchestrator's STATUS: expected), control 187/187
- tests written first (Round8Units 3, Round8Sync 7, Round8Pull 2; RedTeam symlink test and Round7Units link line changed
  by design): on OLD code 14/14 FAIL (log/newtests_old1.txt, 20:24)
- code done (sync_reports.py): dot names/links/exec/gitlinks foreign; log_files skips dot logs; refuse_* one message for
  remote+local with LOCAL_REPORT_BRANCH_FIX; lost_report_paths + honest re-base note; purge_links wording; expected blobs
  of ALL sent files; stage_report_paths (--literal-pathspecs add --force, chunks); report_commit_gaps + check_report_commit
  (exit 1 REPORT NOT COMPLETE, before push); --to append + single_to (8); at the id only 0,0
- new tests on new code: 14/14 OK; full test_sync on dev copy 180 OK (1 skip = dev copy lacks tools/)
- docs: README (env -i rule above point 0, look with global config + platform list, P-5, P-8, P-1, P-2, P-6, P-9, exit 10/1
  in s2, server-sync bullet), prompt v13, runbook DRAFT v0.22 (s1, s5 step 2, s5 bullets, D13 local, changelog),
  OWNER_GUIDE (P-1, s1 bullet 5, D13, s8 p4), headless exit 1
- doccheck: older phrase rules moved to the round-8 wording (B1_ANCHOR, R7_LOOK, R8_LOOK, R8_CODE, R8_STATUS), FOREIGN
  flags; round8_problems + 32 plants: 836/0, control 219/219
- model results/kit_round8_fix_text.py: round-8 text RESIDUAL1 SAFE8; round-7 text ATTACK2 NOTE1 RESIDUAL1 SAFE5
- 20:42 final.sh started (before: 14/14 new tests FAIL on 6a74405, new doccheck rules 80 problems on old docs, model on
  old text ATTACK2 NOTE1 RESIDUAL1 SAFE5); README reflowed afterwards (2 long lines) -> doccheck/control/models re-run at
  the end on the final files
- recheck7_attack.py on new kit (20:3x): E02 SAFE, E04 SAFE; E01 'ATTACK' = its old expectation (5,5 at the id -> 0);
  E07 NOTE (script has no local command), E08 RESIDUAL (models the round-7 look); SUMMARY ATTACK1 NOTE1 RESIDUAL1 SAFE5
- report trading/results/kit_round8_fix.md: writing
- final.sh 20:42-20:52: suites 63/180/52(1s)/69/5/54(1s) OK, guard 18/46/0, 11 jobs, bash-n; doccheck 836/0, control
  219/219; text8 RESIDUAL1 SAFE8; real history c7d2bca..a6db3a0 24/24 signed, only REVIEW FIRST = cloud_signers comment
  (ADDED none, REMOVED none). Older scripts text4r2/r4r2/text5 exited 1 (they require the literal README phrase
  'git show <last id>:trading/deploy/inbox/README.md'); restored it in point 0 as a cross-reference -> same as base.
  recheck4_attack W01b NOTE for the same reason (regex git show <last id>:...README) -> final3 re-run on final files
- text7 ATTACK4: kit_round7_fix_text.py recognises the round-7 text only by 'type -a git env grep ssh-keygen'; the
  STATUS-consistent 'type -a git env grep ls ssh-keygen' makes it model the round-6 look: artifact, text8 covers it
- 20:53 final3.sh (suites + scripts + shim on the final files) started
- final3 20:53-21:04 on the final files (devnull 666 everywhere): suites 63/180/52(1s)/69/5/54(1s) = 423 OK, guard 18/46/0,
  11 jobs, bash-n; scripts literal = base except text7 (phrase artifact; with the old phrase order RESIDUAL1 SAFE5,
  log/text7_phrase_check.txt) and r7 ATTACK1 NOTE1 RESIDUAL1 SAFE5 (E01 old expectation, E02 SAFE); shim = round-7 shim
  except text7/r7; text8 RESIDUAL1 SAFE8; guard2 26/0, scan 67/19, fca 187/3, fcm 41/0; doccheck 836/0, control 219/219
- report trading/results/kit_round8_fix.md complete. DONE.
