# verify_loggers_amend progress
- 2026-12-07 start: no prior progress file.
- step1 git/serverdata: prereg diff 96b38a1..66fa97c: +149/-0, worktree==HEAD; live/state = sandbox 40-min snapshot 07.12 05:12-05:57 (gitignored); no server-sync branch, no server_reports -> no server data
- liqnull started (results/verify_loggers_amend_liqnull.py, resumable; csv verify_loggers_amend_liqnull.csv)
- gwnull started (results/verify_loggers_amend_gwnull.py --step 5 --seeds 2; resumable)
- [x] trunc tests (results/verify_loggers_amend_trunc.py -> _trunc.json): L A4 0/12 cuts fail (5700 events), v0 12/12 fail (positive control);
      G touches 0/8 fail (13437 touches) + regime frame; W classes/panel/events 0/4 fail; E2E cutoff==truncated folder==garbage prices after cut+4d for gex/hl/liq
- pipeline script written (results/verify_loggers_amend_pipeline.py), ~75 s/dataset, not started yet (wait for CPU)
- pipeline batch started 11:36 (--n 30, resumable via verify_loggers_amend_pipeline.csv seeds)
- power study queued after liqnull (results/verify_loggers_amend_power.py, resumable)
- W extra seeds (ar, seeds 2-7) queued after gwnull
- FINDING (interim 11:50): W under pure-noise null on real prices: W2 CONFIRMED 3/434 (0.7%), p<=0.003 in 4.1%, |t|>=3 2.1%.
  Cause: (a) shift placebo at day-120 look has only 43 distinct shifts (CONF 48 daily rows, offsets 3..45) -> p<=0.003 <=> beats all
  43 -> P=1/44=2.3% under H0; (b) decision_t uses t_week when n_weeks>=8; CONF 48 d = 7-8 ISO weeks -> CR1 t with 8 clusters
  ~ t_7: P(|t|>=3)=2.0%. G2 4h grid: 247 distinct shifts -> floor 1/248=0.4%.
  Fix idea: Student-t(G-1) critical values (G=8: 4.44) and exact enumeration of distinct shifts / surrogate-signal placebo.
- daily replay queued after pipeline batch (--daily 0 -> verify_loggers_amend_daily.json)
- 11:40 summary script results/verify_loggers_amend_summary.py (writes tables; run at end > verify_loggers_amend_summary.txt)
- other findings: (i) OKX lag claim "any 10s-1h threshold splits the same": sandbox state sample 452 rows has 4 rows in 10-60 s (145 vs 141) - minor;
  (ii) run_all explore pass keeps tests' 'why' ("CONF |t| >= 3, placebo p <= 0.003") and 'attribution' in analysis_report.json -> would-be verdict leaks into JSON (md is clean);
  (iii) A8 invites a further amendment before 29.01.2027, i.e. after exploratory server reports are seen -> forking paths;
  (iv) frozen file has no code/prereg hash.
- TODO at end: report verify_loggers_amend.md, StructuredOutput
