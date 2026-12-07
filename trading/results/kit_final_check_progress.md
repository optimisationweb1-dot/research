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
- 09:42 RESTART (context lost). Kit files unchanged since start (sha256 equal). Cron loop still running (ends ~09:51).
  Remaining: phase 3 checks after loop, phase 4 (incl. --pull --to tag shadow), level 2 stub, uninstall, F17/L6/L7/endpoint attacks,
  leak check, completeness table, consistency grep, report.
- 09:47 step 4 more: helper deploy_final_check_more.py run as simtrader -> $S/log/attack_more.out: 41 checks; F17 masks ok, CSV/JSON
  parse, key next to path still blocks; LEAKS (low): file://<clonepath> and JSON '\/' escaped paths not masked. L6 ok (reversed/
  unaligned base64/dashed not caught: info). L7 FIFO-644 refused before open (0.1 s). endpoint_check: 302 not followed, no body/
  header/proxy creds printed, trickle -> Timeout 7 s, silent -> Timeout. NEW: tag named like a short commit id shadows
  `git checkout -B` (even a 40-hex tag) and `rev-parse id^{commit}` in pull_to (no prefix check) -> must test in phase 4.
- consistency leftovers so far: runbook:244 systemctl show + "a command line"; runbook 0.1 B2 + D2 option 2 + OWNER_GUIDE:40
  (root option) vs prompt 5.1; tick.py:782 sudo -iu; fetcher:320 pip install certifi; whales README:93 root@;
  OWNER_GUIDE:18 prompt pasted from the branch head (Raw) instead of at the commit id.
- 09:49 phase 4 done in main clone: --inbox (002 'not in this checkout yet', RUNNABLE 0), --pull lists 2, wrong id / foreign id /
  backwards id -> exit 8 with clear text, --pull --to C2 (10 chars) takes C2 and not C3, --inbox after: RUNNABLE 1.
  BLOCKER CONFIRMED (step 045-047, fresh clone kit2 made after the attacker pushed tags): tag 'db47f8b69e' -> hostile H on the branch;
  `--pull --to db47f8b69e` printed "PULLED to 3899f5a052 as asked", exit 0, no warning (when no origin/* tag). Full 40-char id is safe.
  origin/<branch> tag: existing clone never fetches it (fetch --no-tags); fresh clone reports DANGER (listing) but still continues.
- 09:50 phase 3 checked after 17 min: tick --list all active (whale_digest exit 1 = fake Telegram token, documented F26;
  sync_reports exit 4 = SANDBOX artifact: tick gives jobs the passwd HOME, the stand-in /mnt/home differs, so '~/.zhao_audit.env'
  did not resolve; line made absolute). Logs: only documented errors (451, 403, BingX retry, 401) + ws reconnects. live.status ok.
  Level 2: dry-run ok; tick --run inbox_agent with stub claude: arming passed, 3 calls, Read live/.env DENIED, reply written; switched off.
  Leak helper written: results/deploy_final_check_leaks.py. NEXT: tick --run sync_reports, uninstall, leak check, tests t2, report.
- 09:52 uninstall done (10 s; crontab block gone; --status 'cron: not installed'; fake Zhao bot still running = untouched).
  Leak check (results/deploy_final_check_leaks.py, log/leaks.out): server-sync 4 commits / 38 blobs + 224 local files: 0 fake-key
  hits in 136 forms; no IP on the branch; user name 'simtrader' on the branch only in MY inventory line (prompt asks 'which user').
  F2 regression confirmed at function level (PASSWORD=pass:1234, OKX_PASSPHRASE=trade=2026 not harvested; a9ff206 harvested).
  Tests t2 running (bg). Scratch patch $S/srv/patch_fc.py (prefix/ref check in pull_to + 'not cred' in secret_strings) to test after t2.
  NEXT: patch test, write report deploy_final_check.md, structured output. Verdict so far: NO-GO (B1 tag/id, B2 root option,
  B3 runbook:244, B4 OWNER_GUIDE:18 prompt from branch head, B5 F2 regression).
- 09:58 tests t2 (after all steps) all green: 60/77/52(1s)/67/5 + guard 18/45/0 + test_guard 51(1s) + whales/loggers/bt/analysis passed; /dev/null 666.
  Scratch patch tested: test_sync 77 OK on patched copy; patched pull_to refuses the tag attack (exit 8), full id still works.
  Fake Zhao process stopped. Report written: trading/results/deploy_final_check.md (NO-GO, B1-B5). DONE except structured output.
