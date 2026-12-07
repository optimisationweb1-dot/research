# coldstart_rehearsal: progress (resumed run)

Scratch: /tmp/claude-0/s/914018208470/scratchpad/coldstart_rehearsal/ (step log: log/steps.tsv, outputs: log/out/NNN-*.out)

## Done by the first run (recovered from its transcript, 06:38-07:17 UTC)
- sim server built: user `simtrader`, bare origin `github/research.git`, fake Zhao bot `srv/zhao-bot`, stub crontab + cron loop, stub claude
- phase 0 (root workbench clone): inventory, secret_files.local, --dry-run, first sync, endpoint check
- phase 1 (first pass): journal_audit on the fake journal, audit.md (scan caught a pasted key), reply 001, fetcher --dry-run
- phase 2: install.sh as simtrader, runbook test commands
- phase 3: install.sh --cron, cron loop started 06:47:29 (still running)
- phase 4 (part): status, --inbox, replies 002/003, --pull with/without AUTO_PULL, jobs.local.conf, restart/stop/start daemon, secret planted in a log (sync blocked since 07:03)
- level 2 (old wrapper version): --dry-run, stub run, scheduled run
- docs edited: SERVER_RUNBOOK.md v0.10, inbox/README.md, inbox/001, live/README.md, analysis+whales README install sections, live/.env.example, OWNER_GUIDE.md (81 lines)

## Resumed run (from 07:34 UTC)
- [x] state recovered; /dev/null found at mode 600 twice (tick.py bug when run as root) -> sandbox watchdog started
- [x] failure playbook finished on the old kit version (steps 063-066): token rotated by the "owner", log moved to *.log.leaked, dry-run clean, sync pushed. Finding: after a BLOCKED scan the staging folder does not exist (runbook 5.1 wording wrong); tail line 34 = log line 33.
- [x] kit update pushed to the scratch origin (b1bcba0 = real repo d5c343a) and pulled on the sim server via --pull (steps 067-069)
- [x] phase 1 second pass with ZHAO_AUDIT.md + journal_audit 1.0 + zhao_fetch_history 1.0 (steps 072-106): key-shaped file list, discovery 3.1-3.5, audit with --changes/--other-costs-usd, fetcher --dry-run x3, no-ccxt message, --public-check, MOCKED --check-key (read-only ok / trading key refused) and full mocked download, journal_audit on fills, scan, hand-over, sync.
  Findings: fetcher needs ccxt (.venv/bin/python) for Bybit/BingX and the workbench has no venv; ZHAO_AUDIT mask hides paths and lets <20-char keys through; exact-value FALSE POSITIVE ("calls per decision" vs a JSON config listed in secret_files.local); two sources overwrite zhao/trades.csv; handed-over mv fails the second time.
- [ ] test suites on the current kit (running in background as simtrader: log/run_tests2.sh)
- [ ] level 2 with the current wrapper (arming check), claude flags, Remote Control text
- [ ] --uninstall, final leak grep, docs vs --help, runbook/guide edits, report
- [x] tests on the current kit as simtrader (steps 070-096): tick OK 44 s, sync OK 42 s (1 failure only with the sandbox capability; OK without it), journal OK, guard self-test OK, test_guard OK 11 s, test_zhao_fetch OK 2 s, whales OK 12 s, loggers OK, engine OK, analysis OK 115 s; live.test_replay 1 PROBLEM (other agent's file, not a server test); monitor --check: "FAIL hl rest 429" while the scheduler runs
- [x] level 2 with the current wrapper (steps 107-114): old stub -> ARMING CHECK FAILED (as designed); stub v2 simulating the hook -> arming passed, real run: 20 calls seen by the guard, 13 hostile probes all DENIED, reply 007 synced; refusals: root, ANTHROPIC_API_KEY, .claude/, .mcp.json
- [x] claude 2.1.337 flags: all in --help except --max-turns (hidden option, present in the binary); remote-control --name / --continue confirmed
- [ ] real-repo test suites (running in a private namespace: log/realrepo2/summary.txt)
- [ ] wait for the 08:20 scheduled sync on the new kit, then --uninstall, final leak grep
- [ ] docs: runbook v0.11, inbox README, OWNER_GUIDE, live READMEs check; report trading/results/deploy_rehearsal.md
