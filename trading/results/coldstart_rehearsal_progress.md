# coldstart_rehearsal: progress

STATUS: FINISHED 2026-12-07 08:24 UTC. Nothing is left to do for this key.

Scratch (temporary): /tmp/claude-0/s/914018208470/scratchpad/coldstart_rehearsal/
(step log `log/steps.tsv`, 134 step outputs `log/out/NNN-*.out`, leak check `resume/leak_grep.sh`,
stub claude v2 `stubbin/claude`, mock-exchange driver `resume/mock_fetch.py`)

## Deliverables
- trading/results/deploy_rehearsal.md       report (Russian): owner summary + detailed log, 27 findings, prompt replacements
- trading/deploy/OWNER_GUIDE.md             owner guide (Russian, 84 lines)
- trading/deploy/SERVER_RUNBOOK.md          DRAFT v0.11 (first line still starts with DRAFT)
- trading/deploy/inbox/README.md, inbox/001-first-contact.md
- trading/live/README.md, live/analysis/README.md and live/whales/README.md (install sections), live/.env.example

## What was done
- first run (06:38-07:17): sim server, phases 0-3, part of phase 4, level 2 on the old wrapper, docs v0.10
- resumed run (07:34-08:24):
  - [x] state recovered from the transcript; /dev/null watchdog (tick.py bug under root)
  - [x] failure playbook finished (secret in a job log)
  - [x] three kit updates on the sim server: d5c343a, 473ccdc, working tree 08:04 (update by `--pull --to`)
  - [x] phase 1 second pass: ZHAO_AUDIT.md, journal_audit 1.0, zhao_fetch_history 1.0 (dry-run, public-check, mocked key check + download)
  - [x] tests: 10 suites as simtrader; same 10 in the real repo as root inside a private mount namespace
  - [x] level 2 with the current wrapper and a stub that simulates the hook; claude 2.1.337 flags; remote-control help
  - [x] scheduler 06:48-08:20 (92 min), all 11 jobs ran; --uninstall; old bot untouched
  - [x] final leak check: 20 commits / 382 objects of server-sync, all logs, 134 step outputs: 0 fake secrets, 0 IPs
  - [x] docs vs --help: 115 flag mentions in 8 documents, 0 mismatches
  - [x] report written, OWNER_GUIDE finished

## Open items for the orchestrator (details in the report, sections 13-14)
- F1 tick.py /dev/null fix is in the working tree (07:58) but NOT committed; verified (test_tick as root -> 666)
- F2, F3 sync_reports.py (false positive on a JSON config; no count of secret files in default mode)
- F4 READONLY_KEYS.md, F5 ZHAO_AUDIT.md: proposed text; F6: seven replacements for SERVER_PROMPT.md (P1-P7)
