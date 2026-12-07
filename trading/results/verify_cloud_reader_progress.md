# verify_cloud_reader: progress

Key: verify_cloud_reader. Adversarial review of trading/tools/server_reports.py (author key cloud_reader).
Owns trading/results/verify_cloud_reader.md; may edit trading/tools/*.

| step | state | note |
|---|---|---|
| 0. start | done 2026-12-07 | baseline: server_reports.py 3022 lines, tests 1029 lines |
| 1. read server_reports.py (all 3022 lines), tests, sync_reports/tick status shape; baseline suite 36 OK (27 s) | done 2026-12-07 | hypotheses H1-H17 listed below |
| 2. adversarial tests in trading/tools/test_server_reports_adv.py (reuse Sandbox), run against the UNFIXED tool | done 2026-12-07: 17 tests, 16 FAIL + 1 ERROR (scan hang > 300 s) | every hypothesis H1-H12 confirmed; blob-ref test needs the ref file written directly (update-ref refuses) |
| 3. fixes in server_reports.py (SCAN_VERSION 2), rerun both suites | done 2026-12-07: adv 17/17 OK, original 36/36 OK | backup of the unfixed tool: scratchpad/server_reports.orig.py |
| 4. second round: object types (fsck), history flood (180k entries 10.6 s -> cap 300k), NFKC expansion (45 s/file -> 5 s), LATEST link, free text in digest | done 2026-12-07: adv 21 tests | 4 more findings, all reproduced on the unfixed copy |
| 5. mutation check of the new defences + full rerun of both suites | done 2026-12-07: 22/22 mutants caught (2 needed both redundant defences off); original 36/36, adv 22/22 (+shallow test = 23) | real origin: fetch + digest --peek = no reports yet, exit 0, tree and local refs unchanged |
| 6. README (tools) + results/verify_cloud_reader.md + test log + mutants script | done 2026-12-07 | final: original 36/36 OK, adv 23/23 OK (results/verify_cloud_reader_tests.txt) |
| 7. structured output | done 2026-12-07 | |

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
