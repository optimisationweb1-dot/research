# cloud_reader_owner2 progress

Scratch: /tmp/claude-0/s/914018208470/scratchpad/cloud_reader_owner2/ (bin/ scripts, snap/ snapshot of deploy/sync_reports.py
sha256 edd10bff..., journal_audit.py, tick.py; sb/ sandboxes; out/ results; corpus/ benign files)

- [x] read docs + tool
- [x] FP corpus 251 files (bin/corpus.py, bin/fp_scan.py -> out/fp_results.json, out/fp_run1.txt)
- [x] scen1 (out/scen1.txt, scen1b.txt): 'Connection reset by peer' + next line UUID -> COMMIT_ID exit 5 (13/40 organic logs);
      --since <code commit> -> REWRITE integrity; silent digest: 'планировщик: работает' + 'сломано: планировщик'; --again after fetch
      uses new tip; zhao '-- --tz Europe/Chisinau' (HELP example) refused; --show-mapping -> exit 8 'FAILED (exit 0)'
- [x] scen2 (out/scen2.txt): disabled/dormant job -> JOB_NOT_RUN exit 6; template question for cloud -> banner in 'ЧТО СЛОМАНО';
      server-allowlisted signature -> REVOKE FIRST on 3 files (log + status/latest.md + status/daily), ack useless, secret_ok undocumented
- [x] scen3 (out/scen3.txt): 12 tasks -> digest shows oldest 8, new blocked reply 012 not in 'сообщил', owner list cut;
      plain `status` (digest footer advice) wipes --again baseline; cloud on another branch -> ORPHAN_REPLY x11 integrity, kept
- [x] README audit: options/codes not documented (see report)
- [x] fix simulation for id rules (bin/fix_sim.py): 20 -> 2 files
- [ ] maybe: patched copy + both suites; real tick.py output
- [ ] report trading/results/cloud_reader_owner2.md
