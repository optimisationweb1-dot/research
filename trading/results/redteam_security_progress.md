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
