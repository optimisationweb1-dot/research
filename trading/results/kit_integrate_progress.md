# kit_integrate progress (integrator of the server kit, 2026-12-07)

A restarted run continues from the first unchecked step. Scratch: /tmp/claude-0/s/914018208470/scratchpad/kit_integrate/

## Steps
- [x] 0. Read both reports (security review, rehearsal), SERVER_PROMPT.md v3, SERVER_RUNBOOK.md v0.11, OWNER_GUIDE, SECRETS_POLICY, READONLY_KEYS, ZHAO_AUDIT
- [x] 0b. (run 2) Read both reports again, prompt v3, runbook, all docs, inbox/*, headless/*, jobs.conf, config.env, install.sh, inbox_agent.sh, three READMEs. Code parts are read per step below.
- [x] B1. sync_reports.py F2, F3, F17 + tests (test_sync.py 75 OK as simtrader, 9 new tests: classes SecretFileNames, ReviewFollowUp)
- [x] B2. config.env TICK_KILL_GRACE_S=30 + budgets (2 tests in test_tick.py SchedulerTest)
- [x] B3. zhao_fetch_history.py L6, L7, urlsplit, F23, F24 + tests (test_zhao_fetch.py 67 OK as simtrader; class ReviewFollowUpTest + 2 changed tests; requirements.txt ccxt>=4.5.64 = CCXT_MIN)
- [x] B4. other small code items: F13 (PipeSafe in sync_reports.py, say() in fetcher), F25 (cron line 2>&-), F27 (uninstall wording + tick suffix), update hints in sync_reports.py (git checkout -B, --pull --to), install.sh root_warning wording, test_tick.py refuses root (TEST_TICK_AS_ROOT=1 overrides), fetcher strict scrub (case/reversed). Skipped: F9 (already fixed by H5), F12, F14, F16, F26 (reasons in change log). Full test_tick/test_sync runs still to do in step C.
- [x] A6. endpoint_check.py + test_endpoint_check.py (5 tests OK as simtrader; real run through the sandbox proxy: 11 hosts, statuses only)
- [x] A1. SERVER_RUNBOOK.md v0.12 (633 lines; R1, R2, R3, P9, clone pin 0.2, --pull --to everywhere, AUTO_PULL explained not offered, D0/D8/D9/D10, a9ff206)
- [x] A2. SECRETS_POLICY.md (SP1, section 5 protects / does not protect, M9 residual)
- [x] A3. jobs.conf header (J1; comment lines only)
- [x] A4. ZHAO_AUDIT.md v2 (Z1, F5 masks 16 + MASK-PATHS, no pager, no cmdline/systemctl show/docker inspect per prompt, two folders, .venv)
- [x] A5. READONLY_KEYS.md (F4, L7, Bitunix dialogue)
- [x] A6b. inbox/README.md (I1), inbox/001-first-contact.md (I2, endpoint_check.py)
- [x] A7. OWNER_GUIDE.md (rewritten, <=100 lines, matches prompt v3)
- [x] A8. live/README.md + two tool READMEs (install sections: commit id, kit user, no manual pip/.env, Python 3.9 note)
- [x] C. scratch clone, suites as simtrader (final run tag c2: tick 60, sync 77, guard 51, self-test 0 failures, journal 52, fetch 67, endpoint 5; all OK), check-config, bash -n, doccheck 578/0, flaky test fixed (30/30)
- [x] D. trading/results/kit_integrate.md change log written (update its test numbers after the final run)

## Notes
- /dev/null mode at start: 666.
- No previous kit_integrate progress existed: fresh start.

- Run 2 started after container restart (08:4x UTC). sync_reports.py has the partial F2 edit of run 1 (commit 35eb90c): JSON file -> leaf values only, setting names not harvested, json-escaped needles, line number for disguised hits. To verify + finish with tests.
- B1 details: F2 = JSON file -> leaf values only (text + numbers), is_plain_setting()/inline_pair() skip `"name":`, `name:`, `name=3`, `--name=3`; ENV_LOOKUP_RE (os.environ["X"]) is a plain value; print_hits() wording per kind; F3 = scan_basis() in every mode + warn(NO_SECRET_FILES) + `**WARNING**` line in status/sync.md; F17 = set_path_masks() + scrub_text() -> <clone>/<home>, counter 'paths'.
- Helper scripts in scratch (from run 1, work): refresh.sh (overlay working tree -> scratch clone + commit), as-sim.sh '<cmd>' (simtrader, no caps, clone at /mnt/research-trading), run_suites.sh <tag>.
- /dev/null fix: first commit a9ff206 (parent 473ccdc has no S_ISREG). Use this id in the runbook.
- Next: docs A1..A8 (runbook v0.12 first), then C (full suites + help cross-check), then D (change log).
- C (partial): full suites as simtrader after all code edits, log tag c1: test_tick 60 OK, test_sync 77 OK, test_guard 51 OK (1 skip), guard self-test 0 failures, test_journal_audit 52 OK (1 skip), test_zhao_fetch 67 OK, test_endpoint_check 5 OK; /dev/null 666 before and after. Still to do: check-config, bash -n, docs-vs-help cross-check, final re-run after any further edit, change log D.
- C done so far: check-config OK (11 jobs), bash -n OK (2 scripts), simulated-root refusal of test_tick OK, docs-vs-help cross-check script trading/results/kit_integrate_doccheck.py: 575 mentions, 0 problems (negative test: 5/5 planted problems found); claude remote-control flags checked against v2.1.337 help. Mini-rehearsal in scratch (clone with commit pin, N=0 warning, endpoint_check, sync with <clone>, --pull / --pull --to, inbox before/after): all as documented.
- After that: changed inbox flag texts in sync_reports.py (+test, +inbox/README example). NEED: re-run test_sync + doccheck, then write D (change log trading/results/kit_integrate.md), final full suite run.
- One of the first ten test_sync runs had 1 failure (output not kept); background loop of 6 more runs writes scratch log/sync_rerun_summary.txt. If a failure shows: read log/sync_rerun_<n>.out.
- The intermittent failure was test_non_secret_env_values_do_not_block (existing test): tempfile name with digits looks random to the scanner in ~6% of runs. Fixed in test_sync.py with plain_tempdir() (letters-only name). NEED: final full run c2 after refresh, doccheck again, then update numbers in kit_integrate.md and finish.
- ALL STEPS DONE (09:2x UTC). Remaining: structured answer to the orchestrator. Nothing committed in the real repo (orchestrator commits).
