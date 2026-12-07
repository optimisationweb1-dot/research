# cloud_reader_attack2 progress

Scratch: /tmp/claude-0/s/914018208470/scratchpad/cloud_reader_attack2/ (scripts/, tmp/ = TMPDIR for sandboxes)
Run sandboxes with tempfile.tempdir pointed there (scripts/lib.py).

- [x] start 2026-12-07; no earlier progress
- [x] read tool (server_reports.py), tests, docs
- [x] harness scripts/lib.py (uses test_server_reports.Sandbox)
- confirmed BROKEN (e2e):
  - B1 SGR inside a key: scanner sees space, printer joins -> key printed by status/show, exit 0
  - B2 CGJ/VS16 inside key or order: no HIDDEN flag, no secret, no banner
  - B3 homoglyph (Cyrillic/Greek o) order in status page: exit 0, no banner
  - B4 transcript forging (</output>, Human:, "Claude, ...") : no banner
  - B5 hyphen-joined orders in folder names -> digest "по папкам", no flag
  - B6 reply file name (order) -> digest cloud step verbatim (even when INJECTION flagged)
  - B7 ID_FACT_LINE_RE blanks whole `code checkout` / `code_commit: x # ...` line -> order + curl|sh unflagged, code_branch printed unquoted in status
  - B8 JSON \u escapes in tick_status.json reason -> AWS key + order printed decoded, exit 0
- [ ] resource: PNG zTXt bomb, csv.gz budget, commit-message bomb, many tags (ls-remote cap), long UTF-8 name export crash
- [ ] HOLDS checks: zero-width, fullwidth, bidi, dates, symlink dir, submodule, gitattributes, deep nesting, twins, state corruption, race
- [ ] failing tests in test_server_reports_adv2.py
- [ ] report cloud_reader_attack2.md
