# kit_final_check progress (final checker)

Started 2026-12-07. Scratch: /tmp/claude-0/s/914018208470/scratchpad/kit_final_check/

- [x] step 0: read both reports + every kit doc (09:25). Scratch built: srv/origin.git (bare, branch at 144e495a05 = working tree overlay), helpers as-sim.sh, step.sh (logs in log/steps/)
- [ ] step 1: completeness table
- [ ] step 2: consistency / leftovers
- [ ] step 3: fresh-clone rehearsal
- [ ] step 4: re-attack
- [ ] step 5: leak check
- [ ] step 6: tests
- [ ] step 7: verdict + report trading/results/deploy_final_check.md

## Notes
- 09:28 rehearsal (step 3) in progress, all as simtrader via $S/step.sh (log/steps/NNN_*.out, log/steps.tsv):
  prompt section 5 (id, clone, checkout -B 144e495a05, rev-parse, is-ancestor) OK; phase 0 OK (N=0 warning seen, N=4 after
  secret_files.local, endpoint_check, inventory sent a89d472972); phase 1 OK (journal_audit NO-EDGE 600 trades, fetcher
  --dry-run x3, bitunix --public-check, --check-key REFUSED unverifiable; false alarm 'mean reversion scalper' blocked
  as documented, reworded, sent). NEXT: phase 2 install.sh, tests, phase 3 cron loop.
  Fake secrets: $S/private/secrets.json (17). Fake bot: $S/srv/zhao-bot. Stub crontab: $S/srv/bin/crontab.
- finding so far: SERVER_RUNBOOK.md:244 still names `systemctl show` and "a command line" as maskable sources (prompt forbids both);
  fetcher TLS message suggests `python3 -m pip install -U certifi`; whales README:93 ssh as root (outside install section).
- 09:33 phase 2: install.sh OK (29 s, 38 packages); kit suites as simtrader t1: test_tick 60 OK, test_sync 77 OK, test_journal_audit 52 OK (1 skip),
  test_zhao_fetch 67 OK, test_endpoint_check 5 OK, guard self-test 18/45/0, test_guard 51 OK (1 skip); venv suites running (log/tests/t1_summary.txt).
- NEW FINDING (re-attack of the commit-id pin): a git TAG named like the 10-char commit id shadows the commit in
  `git checkout -B <branch> <id>` and in `git rev-parse --verify <id>^{commit}` (used by --pull --to). Proven in $S/tagtest
  (HEAD lands on the hostile commit; `git clone --no-tags` or the full 40-char id is immune). To do: test --pull --to in phase 4.
- leftovers: runbook 0.1 B2 + D2 second option + install.sh:130 + tick.py:779 still offer jobs as root (ALLOW_ROOT=1) vs prompt 5.1 "must never run as root";
  tick.py:781 `sudo -iu trader`; zhao_fetch_history.py:320 `pip install -U certifi`.
- 09:40 phase 3 started 09:32:24 (install.sh --cron with stub crontab; cron loop $S/cron-loop.sh 19 min, log $S/cron/loop.log). venv tests t1 all rc=0.
- step 4 F2 re-attack done: helper trading/results/deploy_final_check_attack.py; outputs $S/log/attack_f2_new.out and attack_f2_old_a9ff206.out (187 checks).
  REGRESSION vs a9ff206: credential-named values shaped word:digits / word=digits (passphrase "zhao:2026", PASSWORD=pass:1234) are no longer known to the scan
  (secret_strings: `len(items)==1 and is_plain_setting(v, cred)` returns early also when cred). Also JSON key NAMES (documented).
  PRE-EXISTING gaps (old and new pass): YAML list items `- api_key: K`, docker-compose `- NAME=K`, `- K`; systemd `Environment=NAME=K`;
  crontab `NAME=K cmd`; script line `--api-key=K`; curl -H 'X-..-KEY: K'; JSON list of "NAME=K" strings; "K:K2" joined.
  FALSE ALARM left: TOML inline table / python kwargs with spaces around '=' (`calls_per_decision = 3`).
  TODO still: F17, fetcher L6/L7, endpoint_check attacks; --pull --to tag shadow in phase 4; level 2 stub; uninstall; leak check; completeness table; report.
