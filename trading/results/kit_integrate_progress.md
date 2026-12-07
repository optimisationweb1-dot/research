# kit_integrate progress (integrator of the server kit, 2026-12-07)

A restarted run continues from the first unchecked step. Scratch: /tmp/claude-0/s/914018208470/scratchpad/kit_integrate/

## Steps
- [x] 0. Read both reports (security review, rehearsal), SERVER_PROMPT.md v3, SERVER_RUNBOOK.md v0.11, OWNER_GUIDE, SECRETS_POLICY, READONLY_KEYS, ZHAO_AUDIT
- [ ] 0b. Read inbox/*, headless/*, jobs.conf, config.env, install.sh, inbox_agent.sh, the three READMEs, code parts of sync_reports.py / zhao_fetch_history.py / tick.py
- [ ] B1. sync_reports.py F2, F3, F17 + tests
- [ ] B2. config.env TICK_KILL_GRACE_S=30 + budgets
- [ ] B3. zhao_fetch_history.py L6, L7, urlsplit, F23, F24 + tests
- [ ] B4. other small fixed=false code items (F9?, F25, F27, F14 ...)
- [ ] A6. endpoint_check.py + test
- [ ] A1. SERVER_RUNBOOK.md v0.12
- [ ] A2. SECRETS_POLICY.md
- [ ] A3. jobs.conf header
- [ ] A4. ZHAO_AUDIT.md
- [ ] A5. READONLY_KEYS.md
- [ ] A6b. inbox/README.md, inbox/001-first-contact.md
- [ ] A7. OWNER_GUIDE.md
- [ ] A8. live/README.md + two tool READMEs
- [ ] C. scratch clone, suites as simtrader, --help cross-check script
- [ ] D. trading/results/kit_integrate.md change log

## Notes
- /dev/null mode at start: 666.
- No previous kit_integrate progress existed: fresh start.
