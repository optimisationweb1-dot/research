# cloud_reader: progress

Key: cloud_reader. Owner of trading/tools/server_reports.py, trading/tools/test_server_reports.py,
trading/tools/README.md, trading/results/cloud_reader*.

| step | state | note |
|---|---|---|
| 1. read context (SERVER_PROMPT v3, inbox/README, sync_reports.py, SECRETS_POLICY, residual risks, journal_audit) | done 2026-12-07 | commits on server-sync always carry author+committer server-bot <server-bot@localhost> (git_env in sync_reports.py) |
| 2a. first full draft of server_reports.py written (fetch/status/show/export/zhao/digest/ack, BIP39 list embedded, sha256 checked) | done 2026-12-07 | BIP39 list == sync_reports.py list, sha256 2f5eed53... (official english.txt) |
| 2b. session 2 (after restart): re-read draft (2976 lines) + inbox/README + residual risks; journal_audit.py runs on fixture (COSTS-KILLED, keys classification/summary) | done 2026-12-07 | |
| 3. tests trading/tools/test_server_reports.py (real sync_reports.py builds the branch, then hostile variants) | done 2026-12-07: 31 tests OK in 24 s | sandbox: server checkout + fake deploy/tick.py printing a JSON file + live/.env fake key, bare origin, cloud clone; hostile = git plumbing straight into origin.git |
| 3b. self-check: mutation check (14/14 mutants caught by their targeted test), real-origin run (fetch/status/digest: 'no reports yet', exit 0, tree unchanged), gaps fixed (secret in author fields, --again, digest without branch + fetch error, zhao order) | done 2026-12-07: 35 tests OK | the 2 extra failures per mutant = copy outside trading/tools cannot find ../deploy/journal_audit.py (confirmed with an unmodified copy) |
| 3c. SERVER_PROMPT v4 (e20a079) arrived mid-work: ROOT raised to SERVER (rule 11), sandbox sync runs with a geteuid shim + a real root test; digest advice = full 40-char id (rule 10) | done 2026-12-07: 36 tests OK | inbox/README.md ~l.203 still says first 10 chars (not my file: reported) |
| 4. README.md (RU) + results/cloud_reader.md + cloud_reader_tests.txt | done 2026-12-07 | |
| 5. final full test run (36 OK, 29 s) + structured output | done 2026-12-07 | log: trading/results/cloud_reader_tests.txt |
