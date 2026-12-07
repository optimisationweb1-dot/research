# verify_loggers_amend2_r2 progress
- 2026-12-07 start. No prior progress.
- Lib + null driver written (results/verify_loggers_amend2_r2_lib.py, _null.py, _run.sh). Real evaluate + run_all.confirmatory; loaders replaced by in-memory worlds.
- Worker 1 launched: hl (512 runs) then gex worker 0/2. Worker 2: liq then gex 1/2 (launch after sanity check).
- Resume: rerun `results/verify_loggers_amend2_r2_run.sh 1|2` (skips done runs).
- 19:58 phase-2 chain launched (run2.sh 1|2 waits for phase-1 PIDs): hl seeds 2,3; liq seed 2; gex seed 2 (seeds>1: scheduled look only, files *_s2/_s3.csv). Reason: >=600 runs/test needed for UB95<=0.5% even with 0 hits.
- Found: A9.10 code supersedes looks with ANY marker != current RULES (verify_loggers_amend2_r2_supersede.json): a later RULES bump reopens frozen A9r2 verdicts.
- Found: liq desc.sensitivity_all_rows (full-sample L1/L2 est, t_day) not hidden in D-10 window (run_all.build_report sec.4 + JSON).
- TODO after nulls: replay.py (136 days), trunc.py, power.py, author tests, summary, report.
