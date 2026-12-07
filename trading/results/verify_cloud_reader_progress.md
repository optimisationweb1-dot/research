# verify_cloud_reader: progress

Key: verify_cloud_reader. Adversarial review of trading/tools/server_reports.py (author key cloud_reader).
Owns trading/results/verify_cloud_reader.md; may edit trading/tools/*.

| step | state | note |
|---|---|---|
| 0. start | done 2026-12-07 | baseline: server_reports.py 3022 lines, tests 1029 lines |
| 1. read server_reports.py (all 3022 lines), tests, sync_reports/tick status shape; baseline suite 36 OK (27 s) | done 2026-12-07 | hypotheses H1-H17 listed below |
| 2. adversarial tests in trading/tools/test_server_reports_adv.py (reuse Sandbox), run against the UNFIXED tool | in progress | |

Hypotheses (to confirm by test):
- H1 unterminated OSC (ESC ]) in a file makes normalize() drop the rest of the file: secrets/injection after it unseen
- H2 lone CR: scan line numbers != show line numbers -> show --redacted prints the secret line
- H3 folder names (2nd path component) are printed raw (folder_of) in status/digest/JSON: ESC/C1/bidi reach the terminal
- H4 names of REFUSED entries and author fields are never scanned for instructions: digest/status repeat them without banner
- H5 reply file name '001-$(cmd)-reply.md' is put into a suggested shell command in the digest (`show inbox/...`)
- H6 kept alerts capped at 200 FIFO: an integrity flood evicts the kept SECRET alert (exit 3 -> 4)
- H7 PEM begin without end / many hits: O(n^2) scan (line_of per match, PEM_END search per begin) -> hang
- H8 fetch: opportunistic updates through remote.origin.fetch config, remote.origin.prune/pruneTags (no --refmap=)
- H9 short hex ids resolved via ref DWIM (tag named like a hex id); any pushed remote branch counts as 'code'
- H10 tick.py --status-json failing on the server -> tick_status.json absent -> only a note, exit 0
- H11 digest shows the report's code_commit id (report data) to the owner
- H12 oversize blobs in history are streamed through cat-file on every look (no budget)
