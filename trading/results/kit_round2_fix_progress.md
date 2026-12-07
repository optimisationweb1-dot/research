# kit_round2_fix progress

Started 2026-12-07. Scratch: /tmp/claude-0/s/914018208470/scratchpad/kit_round2_fix/

## Steps
- [x] 0. read deploy_final_check.md, kit_integrate.md, prompt v4 diff
- [x] 1. scratch: /tmp/claude-0/s/914018208470/scratchpad/kit_round2_fix/ (srv/home/research-trading = clone + overlay, srv/before/trading = original kit for "before" runs; as-sim.sh runs as simtrader with srv at /mnt; sync.sh copies working tree -> scratch clone)
- [x] 2. code edits in sync_reports.py: B1 (FULL_COMMIT_RE, refs_named_like, resolve_commit with --end-of-options, post-merge HEAD check + reset --keep), GIT_NO_REPLACE_OBJECTS in git_env, danger_refs (origin/* tags, hex-named tags/branches, refs/replace), N6 (--reviewed; stop_lines), N7 AUTO_PULL wording, B5 (not cred), N8 (file://, \/, %2F masks). Tests NOT yet written.
- [x] 3. tests written: test_sync FullCommitId (8) + ScanRound2 (4); test_tick root/install tests; test_guard replace-ref test + env list; test_zhao_fetch TLS no pip. BEFORE (old sync_reports + new test_sync): 11/12 new tests fail (46 failures incl. subtests; fetch-no-tags passes before). AFTER: 12 OK. log: scratch log/before_sync_new*.txt
