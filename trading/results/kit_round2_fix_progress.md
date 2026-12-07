# kit_round2_fix progress

Started 2026-12-07. Scratch: /tmp/claude-0/s/914018208470/scratchpad/kit_round2_fix/

## Steps
- [x] 0. read deploy_final_check.md, kit_integrate.md, prompt v4 diff
- [x] 1. scratch: /tmp/claude-0/s/914018208470/scratchpad/kit_round2_fix/ (srv/home/research-trading = clone + overlay, srv/before/trading = original kit for "before" runs; as-sim.sh runs as simtrader with srv at /mnt; sync.sh copies working tree -> scratch clone)
- [x] 2. code edits in sync_reports.py: B1 (FULL_COMMIT_RE, refs_named_like, resolve_commit with --end-of-options, post-merge HEAD check + reset --keep), GIT_NO_REPLACE_OBJECTS in git_env, danger_refs (origin/* tags, hex-named tags/branches, refs/replace), N6 (--reviewed; stop_lines), N7 AUTO_PULL wording, B5 (not cred), N8 (file://, \/, %2F masks). Tests NOT yet written.
- [x] 3. tests written: test_sync FullCommitId (8) + ScanRound2 (4); test_tick root/install tests; test_guard replace-ref test + env list; test_zhao_fetch TLS no pip. BEFORE (old sync_reports + new test_sync): 11/12 new tests fail (46 failures incl. subtests; fetch-no-tags passes before). AFTER: 12 OK. log: scratch log/before_sync_new*.txt
- [x] 4. suites after code changes (a1 + rerun): test_tick 61 OK, test_sync 89 OK (after fixing 2 regressions of my N9/N10 code: SPACED_PAIR_RE limited to '=', trailing comma strip), journal_audit 52 OK/1 skip, zhao_fetch 67 OK, endpoint 5 OK, guard self-test 18/45/0, test_guard 52 OK/1 skip, check-config OK. /dev/null 666.
- [ ] 5. docs: runbook patch script at scratch patch_runbook.py (not applied yet); inbox/README, 001, jobs.conf, config.env DONE
- [x] 5. docs DONE: runbook v0.13 (patch_runbook.py applied; v0.12 copy in scratch), OWNER_GUIDE (full id, B4 link, D2, D9, DANGER/REVIEW), ZHAO_AUDIT (case B, no user names), inbox/README + 001, jobs.conf, config.env, live/README + analysis/README install sections, whales README N12 only (install-section line 104 left: out of scope, doc-check flags it).
- [x] 6. doc-check extended (consistency rules + --control 10/10). Run: 632 mentions, 1 problem (whales README:104, out of my edit scope). claude remote-control flags checked as root against --help v2.1.337.
- [ ] 7. attack scripts (running), SECRETS_POLICY update, change log kit_round2_fix.md, final runs
- [x] 7a. attack (before 31 unexpected / after first pass 5; 70/70 false-alarm checks pass), more script 41/0 failed. Fixed e04 (escaped quotes) + i08 (random INI section name) afterwards; re-run pending (run_b.sh). BEFORE runs of new tick/guard/fetch tests: all fail (log/before_tick_guard_fetch.txt). SECRETS_POLICY + sync_reports docstring updated.
- [x] 7b. attack after e04/i08 fix: 187 checks, 3 unexpected (j07 reversed 18-digit number, j16 key as JSON name, j22 12 chars ordinary name; all documented), 70/70 false-alarm OK; test_sync 89 OK. SECRETS_POLICY numbers updated. install.sh ROOT_LINE mentions --no-tags + full id.
- [ ] 8. e2e mini rehearsal (runbook 0.2 commands, new key shapes, N8 paths, leaks script) ; 9. change log ; 10. final runs
- [x] 8. e2e (scratch srv/e2e, log/e2e/): clone --no-tags at full id + 3 checks pass (attacker tags/replace on origin not fetched); 6 fake start files (unit/compose/crontab/curl/.env/json), 8 values x raw+b64 = 16 leak files all exit 3; outbox with file://, \/, %2F paths -> <clone>; sync pushed; --pull --to short -> exit 8; full -> PULLED; leak check: branch hits 0 (64 forms + needles simtrader, /mnt/home, e2e-trading).
- [ ] 9. change log ; 10. final runs
- [x] 9. change log written (trading/results/kit_round2_fix.md) with FINAL_RESULTS_PLACEHOLDER in section 3; numbers in section 1 to verify against final before-run
- [ ] 10. final runs (final.sh running; log/final.txt)
- [x] 9b. change log section 6 (prompt: no contradiction; optional sentence for 5.1). Final run in progress: tick 61 OK, sync 89 OK, journal 52 OK/1skip, zhao_fetch 67 OK so far.
- [x] 10. FINAL (as simtrader, /dev/null 666 before/after): tick 61 OK, sync 89 OK, journal 52 OK/1 skip, zhao_fetch 67 OK, endpoint 5 OK, guard self-test 18/45/0, test_guard 52 OK/1 skip, check-config OK, bash -n x2 OK, doccheck --control 10/10, doccheck 634 mentions / 1 problem (whales README:104, out of scope), attack 187/3 unexpected (70/70 false-alarm OK), more 41/0. BEFORE: new sync tests 48 FAIL (11/12), tick 2 FAIL, fetch 1 FAIL, guard 5 FAIL. Change log complete. DONE.
