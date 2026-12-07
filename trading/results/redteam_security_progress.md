# redteam_security: progress (resumed run)

Scratch: /tmp/claude-0/s/914018208470/scratchpad/redteam_security/ (repro scripts in repro/, transcript dumper in resume/dump.py)

## State recovered from the killed run (step R0, done)
- guard.py rewritten (strict allow-list), test_guard.py written (46 tests), inbox_agent.sh rewritten, wrapper tests with stub claude.
- sync_reports.py hardened (gzip re-pack, PNG chunk allow-list, hard links, encodings, fixed commit identity, inbox listing sanitised, RUNNABLE_WITHOUT_OWNER line, commit-pinned update mode), test_sync.py red-team tests.
- tick.py hardened, test_tick.py red-team tests; install.sh env-file creation hardened.
- zhao_fetch_history.py read and fuzzed once (repro/fetch_attack.py); results NOT yet written down.
- Report trading/results/deploy_review_security.md: NOT written.

## Findings reconstructed so far (reproductions in scratch repro/)
- G1 (CRITICAL, fixed) guard v1: quote tricks / option abbreviations: `git log --out"put"=deploy/jobs.local.conf origin/<branch>` writes a job file from an attacker commit message -> code execution at the next tick WITHOUT a pull. repro/g1.py, g1b.py (27 of 29 hostile calls allowed by guard_v1).
- G2 (CRITICAL, fixed) guard v1: `date -f live/.e'n'v`, `wc --files0-from=`, `du --files0-from=`, `git diff --no-in"dex"` read live/.env.
- G3 (HIGH, fixed) `&` separator, Grep/Glob without path checks, Read of live/.env~, settings.json, sync worktree.
- S1 (HIGH, fixed) sync v1: secret in gzip header FNAME/FCOMMENT, PNG private chunk, PNG trailer, hard link, 12 text encodings published; commit author = owner's real git identity. repro/sync_attack.py.
- Residual S: secret split over two lines, base64 twice (any custom encoding) still pass: scanner cannot stop a cooperating writer.

## Steps of this run
- [ ] R1 re-run all suites, spot-check previous conclusions
- [ ] R2 review current guard.py / inbox_agent.sh; continue attack items not reached
- [ ] R3 sync: TOCTOU, lock, log tails/state/status/tick status, git metadata, hostile code branch
- [ ] R4 tick/jobs/install: FORCED_ENV, crontab injection, symlinks in live/state, blast radius
- [ ] R5 texts: prompt, runbook, inbox README, INBOX_MODE_PROMPT: replacement paragraphs
- [ ] R6 zhao_fetch_history.py attack (no edits)
- [ ] R7 write deploy_review_security.md; final test runs

## Resumed run log
- R1 done: suites green at resume (tick 57, sync 62, guard 46, self-test 0 failures).
- R2 done (guard/wrapper, this run):
  - G4 (HIGH, fixed) `git show <commit>` / `git log -p` print a key file that was committed once and removed (local history never pushed). Now patch output only for named existing non-secret files; `--follow`, `-M` removed. Test: Reproductions.test_git_show_and_log_p_print_a_key_file_that_was_committed_once_and_removed.
  - G5 (LOW, fixed) journal_audit `--encoding` any codec -> allow-list.
  - W1 (MEDIUM, fixed) `timeout` gives claude its own process group: tick's killpg of the job leaves claude running (repro/pgrp_demo.py). Wrapper now forwards TERM/INT/HUP to that group, arming check limited to 240 s, total budget 1440 s < 25 min. Tests: Wrapper.test_a_hanging_claude_..., test_the_time_limits_fit_...
  - W2 (LOW, fixed) GIT_PAGER=cat PAGER=cat GIT_TERMINAL_PROMPT=0 GIT_OPTIONAL_LOCKS=0 in the agent environment.
  - test_guard.py now 49 tests.
- R3 in progress (sync):
  - S2 (CRITICAL, fixed) attacker with push access plants symlinks in the server-sync branch; the server's sync checks the branch out and writes report files THROUGH the links: outbox file x/jobs.local.conf lands in deploy/ (job file -> code execution at next tick, nobody pulled), bots' state files overwritten. Repro: scratch repro/sync_symlink_attack.py (before: "deploy/jobs.local.conf written by the sync: True"; after fix: False). Fix: purge_links(), real_folder(), same_content() without following links, TAMPERING note + warning for foreign commits. Tests: RedTeam.test_symbolic_links_pushed_to_the_report_branch_are_never_written_through, test_a_folder_or_a_file_in_the_way_...
  - S3 (MEDIUM, fixed) `git add -A` committed whatever lay in the report worktree (unscanned). Now the staged index must equal the scanned bytes (blob ids). Test: RedTeam.test_file_that_appears_in_the_report_worktree_after_the_scan_is_not_committed.
  - S4 (LOW, fixed) update hints used short ref origin/<branch> (a tag named origin/<branch> wins in git's lookup) -> refs/remotes/...; changed-file names in --pull listing sanitised.
  - still to do in R3: plants in file/folder names, log tails, state JSON, live.status output, tick status JSON; lock; guard: require --no-tags on fetch.
  - T1 (HIGH, fixed in code; text fix proposed) a TAG named origin/<branch> shadows the remote branch: `git merge --ff-only origin/<branch>` takes the tagged commit although the (protected) code branch is unchanged. Repro: scratch repro/tag_shadow.sh. Fix: guard requires `git fetch --no-tags origin`; wrapper refuses to run when refs/tags/<remote>/* exist; sync --pull/--inbox print DANGER; sync itself always used full refs. Tests: RedTeam.test_a_tag_named_like_the_remote_branch_..., Wrapper.test_a_tag_that_shadows_..., HOSTILE_BASH fetch cases.
  - second rehearsal (repro/sync_attack2.py): 13 plants (folder/file/log names, log lines, URL with apiKey, state value/key/char list/file name, CSV cell, analysis report, telegram token): all exit 3 or not collected, nothing on the branch, nothing printed. Commit author fixed bot identity.
- R3 done. R4 (tick/install): previous run's RedTeamTest (6 tests) re-read and green; install.sh already refuses a path with a line break (regression test added: InstallTest.test_a_path_with_a_line_break_cannot_add_crontab_lines). No inbound command path in live jobs (no getUpdates/subprocess/eval). No scheduled --pull job. Blast radius to be written in the report.
- NEXT: R5 texts, R6 fetcher, R7 report + final test runs.
- R4 extra: K1 (HIGH for the server, fixed) tick.py: when a job log cannot be opened the output goes to /dev/null and the old code then did fchmod(600) on it: as root this makes /dev/null unusable for all other users (the runbook v0.11 reports it as an open bug; my own symlink test triggered it when run as root). Fixed (fchmod only on a regular file that was opened as the log); test asserts the mode of /dev/null is unchanged. W3 (LOW, fixed) wrapper did chmod 700 on live/state/inbox_agent before checking that it is not a link.
- R5 texts read (prompt, runbook v0.11, inbox README, 001, SECRETS_POLICY, INBOX_MODE_PROMPT). Findings to write up: P1 "repository copy with higher version wins" (prompt l.5-7); P2 section 8 "git fetch ... then update your clone"; P3 phase 4 "pull ... in automation level 2"; P4 question 3 "use the Zhao bot's existing key"; P5 manual sync fallback (search for secret values yourself); P6 Telegram token "dictate"; P7 LIVE_READY.md "follow that file exactly"; P8 inventory commands that print secrets (ps e, docker inspect, crontab -l, systemctl show); P9 Remote Control; R1 runbook l.318 `origin/claude/...` short ref + l.327 `git pull --ff-only`; R2 tar hand-over root->trader follows names from root's outbox; I1 inbox classes "documented in this repository", inline scripts in tasks; I2 001 "the bot's own trading key is the last choice"; SP1 SECRETS_POLICY section 4 "взлом этого комплекта не может потерять деньги" is false when the kit user can read keys; J1 jobs.conf comment "can not use the exchange keys" same.
- NEXT: R6 fetcher, R7 report + final test runs.
- R6 done (fetcher, not edited; 60 of its tests pass). Repro: scratch repro/fetch_attack.py (HTTP guard fuzz: 47 URL/method cases per exchange, 0 real bypasses; `https://host:/path` (empty port) is allowed = same host; `https://[::1]host/...` raises ValueError instead of GuardViolation, no request) and repro/fetch_leak.py (hostile mock transport, 7 attempts: no leak of the secret; F4: if the exchange itself returned the key as a data field (symbol) it is written verbatim to fills.csv / closed_pnl.csv / positions_snapshot.json, the secret lower-cased and cut to 32 chars in the side column: output files are not passed through the exact-value scrubber; needs a hostile exchange, LOW). F1: Bitunix always needs --allow-unverified-key (an "owner override" flag on the normal path). F2: requirements.txt has lower bounds only (no pins, no hashes) -> supply chain. F3: ZHAO_AUDIT option C + "download script of your own" fallback. F5: world-readable env file only warns.
- guard: zhao_raw/, .zhao_fetch/, salt added to protected names (+ tests). test_guard.py: 51 tests, 307 hostile Bash commands + 137 hostile file-tool calls.
- NEXT: R7 final test runs, then the report trading/results/deploy_review_security.md.
- extra after R6: L1 (HIGH, fixed) with level 2 on, a task that exists only on the remote branch (anybody with push access) started an unattended run (RUNNABLE counted remote-only tasks) and the agent could read it with `git show origin/<branch>:.../inbox/NNN.md`: stolen GitHub credentials could question the server without any pull. Now: RUNNABLE_WITHOUT_OWNER counts only tasks whose file is in the checkout and identical to the remote copy; guard reads task files only from HEAD. Tests: RedTeam.test_inbox_counts_only_tasks_an_unattended_run_may_take (sync), HOSTILE_BASH "task from the remote branch" cases (guard).
- facts about the ORIGINAL scheduler (7befdc4) measured with scratch repro/tick_v1_check.py: job lines `--mod live`, `--mo=live`, `bash -c 'LIVE_CONFIRM=YES ... --mode live'`, `/usr/bin/env LIVE_CONFIRM=YES ...` were ACCEPTED; deploy/config.env (git) could set PATH, PYTHONPATH, LD_PRELOAD, BASH_ENV, SYNC_REMOTE, LIVE_STATE_DIR, OKX_PASSPHRASE for every job and TICK_PY ({py}). All refused/ignored now.
- final suites before writing the report: tick 58 OK, sync 66 OK, guard 51 OK, self-test 0 failures, zhao_fetch 60 OK, journal_audit 52 OK. /dev/null mode 666 after the runs.
- NEXT: write trading/results/deploy_review_security.md (R7).
- R7 done: report written to trading/results/deploy_review_security.md (Russian summary on top, English detail, text proposals in section 6, blast radius in section 4, residual risks in section 5, appendix A1/A2 scripts verified to run as printed). Counts verified by import: 315 hostile Bash commands, 137 hostile file-tool calls, 72 allowed calls; 22 RedTeam tests in test_sync. First exfiltration rehearsal re-run on the current sync in a fresh clone: only "split over two lines" and "base64 twice" still pass, nothing in clear.
- REMAINING: final full run of the four suites after the last edits (guard inbox rule, sync runnable rule), then structured output.
- headless/INBOX_MODE_PROMPT.md aligned with the guard (fetch --no-tags, show/log content rules, tasks only from this checkout, stop on key-looking content); report section updated.
- FINAL: all suites re-run after the last edits: tick 58 OK, sync 66 OK, guard 51 OK, self-test 0 failures, zhao_fetch 60 OK, journal_audit 52 OK; /dev/null 666. Task complete; nothing committed or pushed by this agent.
