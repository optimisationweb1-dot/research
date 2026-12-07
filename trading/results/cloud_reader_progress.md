# cloud_reader: progress

Key: cloud_reader. Owner of trading/tools/server_reports.py, trading/tools/test_server_reports.py,
trading/tools/README.md, trading/results/cloud_reader*.

| step | state | note |
|---|---|---|
| 1. read context (SERVER_PROMPT v3, inbox/README, sync_reports.py, SECRETS_POLICY, residual risks, journal_audit) | done 2026-12-07 | commits on server-sync always carry author+committer server-bot <server-bot@localhost> (git_env in sync_reports.py) |
| 2. design + write trading/tools/server_reports.py | in progress | |
| 3. tests trading/tools/test_server_reports.py (real sync_reports.py builds the branch, then hostile variants) | todo | |
| 4. README.md (RU) + results/cloud_reader.md | todo | |
| 2a. first full draft of server_reports.py written (fetch/status/show/export/zhao/digest/ack, BIP39 list embedded, sha256 checked) | done 2026-12-07 | next: smoke run against a sandbox origin, then tests |
