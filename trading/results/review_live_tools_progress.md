# review_live_tools - progress (reviewer run started 2026-12-07)

Steps:
- [x] 1 test suites + documented commands
- [x] 2 code review (loggers, whales, analysis, status, replay, reconcile)
- [x] 3 bot patches assessment
- [x] 4 fixes
- [x] 5 soak test
- [x] 6 report results/review_live_tools.md

## Log
- 09:22-09:26 step 1a: clean-shell (env -i) test suites: live.loggers.test_loggers rc0, live.whales.test_whales rc0 (37, 11.9s), bt.test_engine rc0, live.analysis.test_analysis rc0 (~100 s), live.test_crowd_bot rc0, live.test_replay (see below)
- read: loggers (3), whales core/monitor/feeds/hl/notify/config, analysis common + liq/gex event studies. v1 loggers (git show 3cc406d) run in scratch -> real v1 files in $S/v1/trading/live/state
- findings so far (to verify/fix): (F1) liq_logger forever(): k += 1 on ANY Binance disconnect -> dead legacy URL for 30 min; (F2) parse_binance float("0") ap; (F3) L1/L2 placebo conditions controls on no-cascade in FUTURE 12 bars; (F4) daily re-run with sliding 60/40 split = sequential testing not covered by prereg; (F5) hl_whales_logger enrich = 200 x userRole(60) weight vs 1200/min limit
- 09:28 live.test_replay rc0 ALL OK (47). All 6 suites pass in clean shell.
- step 3 (patches) partly done: patch applies cleanly in $S/patched (tar copy), compiles; M1 reproduced with 2026-09-30 template (ValueError) and fixed by patch; M5 reproduced on www.binance.com (HTTP 400) and fixed (8637 rows, 29.99 d, 0 gaps); S11 stamp claim independently CONFIRMED on BTC (archive days <= 11-15: REST = archive + 5 min 100%; >= 11-16: equal 100%).
  NEW: unpatched tsmom paper run crashed here on BingX 100410 ("try again later") in fetch_ticker (line 271, outside try) -> state not saved; patched run reports "data error" for 2 symbols and continues (exit 3), re-run completes.
- step 4 fixes DONE in live/loggers/liq_logger.py (+ tests in test_loggers.py, fail-before/pass-after verified): (a) proven Binance URL kept on reconnect (legacy URL connects but is silent: probed 50 s -> 0 frames vs 23 on /market); (b) ap/z "0" strings fall back to p/q; (c) bad frame skipped instead of reconnect.
- cascade simulation done ($S/sim/cascade.py): 5000 liq events/10 min -> 6 Telegram messages (hard cap), 50 000 -> 6; all 6 spent in first 42-130 s.
- status redaction test with hostile .env/log: 0 leaks.
- soak started 09:31:17 in $S/soak (monitor --stub + liq_logger + gex/hl every 5 min), ends ~09:47:30 (res.log has SOAKDONE)
- 09:35 v1 compat: analysis on REAL v1 files written by `git show 3cc406d` loggers here -> report OK (8 x INSUFFICIENT, Bybit v1 flip applied, OKX usd computed). Found: OKX side check 0.02 on v1 sample = late publications placed at receive time.
- 09:36 FIX in live/analysis/liq_eval.py (+ test in test_analysis.py): rows with recv - event_ts > 120 s (v2 files) excluded from cascade bars and side check (LATE_S); warning for OKX v1 rows. On 6 min of real v2 data: 31 of 72 OKX rows late = 63.5% of OKX USD. test_analysis passes (full run, 89 s synthetic) -> needs prereg amendment note (A3) by owner of research/loggers_prereg.md.
- 09:35 placebo-bias experiment ($S/sim/placebo_bias*.py, json): mechanical liquidations = f(same-bar return) on real prices, 7 x 120-day windows: L1 delta -4.8..-16.0 bps (mean -10.7), full t_day down to -3.64, CANDIDATE 2/7 (L1), 2/7 (L2); with past-only control exclusion: mean -5.8 bps, CANDIDATE 0/7 (L1), 2/7 (L2). => L1/L2 do not isolate liquidation information; prereg design issue (controls conditioned on future +-12 bars).
- sequential looks simulation: daily re-run with sliding 60/40 split -> P(|t_conf|>=3 at any look, days 40..120) = 4.7% vs 0.24% single look.
- remaining: soak end (09:47:30) + digest/status/analysis on soak state; documented commands (whales --check, digest, serve; replay fetch/reconcile); disk growth numbers; hl logger rate (roles None?); final full test re-run; report.
- 09:45 (resumed run) documented commands in clean git-archive export ($S/rev/doc): monitor --check (all 4 ws + rest OK, telegram FAIL not set), --test-telegram rc1 'NOT sent', status/--no-net OK on empty state, digest OK on empty state (PNG+HTML), --serve: 127.0.0.1 only, /../../.env 404, hl/gex --compact OK, tsmom_bot --check OK public only, reconcile on empty state rc1 clear msg. F5 NOT reproduced: enrich 200/200 roles, 0 errors (first run 169 s).
- 09:48 soak DONE (16 min): monitor RSS 42->46.2 MB (+0.25 MB/min, bounded structures), CPU 6.3%, fds 10-12; liq_logger RSS 34 MB, CPU ~0; SIGTERM -> both exited < 12 s ('stopped'); errors: 1 bybit + 1 okx ws disconnect (reconnected), IBIT 403 x4; 43 events -> 3 TG-stub msgs; disk 15.5 min: hl 0.75 MB, whales 0.40 MB (0.34 fixed files), liq 0.11 MB, gex 0.07 MB. digest/--daily/status OK on soak state.
- 09:50 step 3: NEW finding P1 in the proposed patch: fetch_ticker in the reconcile branch outside try + save_state only after the loop -> duplicate journal row on a transient BingX error (demonstrated: $S/rev/sim/dup_journal.py, current AND patched). Revised diff $S/rev/rev_patches.diff (+try, +save_state after del): 47/47 tests ok, dup scenario fixed.
- 09:51 fix: whales/digest.py monitor-stopped hint systemctl -> deploy/tick.py --list
- 09:55 mixed v1+v2 files (v1 state from 3cc406d + v2 loggers appended): gex same month file v1 rows + v2 rows OK, liq v2 rows go to liq_<day>_v2.csv, hl agg schema unchanged. F5 REPRODUCED on 2nd run (other HL client on IP): roles None 45/200, spot None 42/200, snapshot err 7/200 (kind not recorded).
- 09:58 FIX hl_whales_logger.py: roles reused from previous 7 days' meta (userRole only for new addresses), post backoff 1 s/4 s and tries=3 for snapshots, err_kinds in runs jsonl; test_hl_roles_and_errors (fails on old module: AttributeError, passes now). FIX replay.py ratio-check: HTTP 451/403 -> one-line message instead of traceback.
- replay docs commands in clean export: fetch 37 s; tsmom BTC+ETH +11.21; paper 20 +20.99; skip-days +21.09; crowd as coded -0.37 (152+4), --stamps start +14.00 (153+5) = author's 12-07 numbers; crowd first run 466 s (archive download).
- soak analysis with current code: OKX late rows 78/228 (70.4% of OKX USD) excluded; side check binance 0.98 / bybit 1.00 / okx 1.00.
- 10:01 saved results/review_live_tools_bot_patches.diff (revised, dry-run applies to HEAD) + results/review_live_tools_dup_journal.py. Corrupt whale state (truncated json x5, partial jsonl/csv lines): monitor starts/stops clean, digest + status rc0; partial last line swallows the next appended record (low impact, readers skip it). Final clean-shell test run started (results in $S/rev/final_tests.log). Next: write report.
- 10:12 final clean-shell run after all edits: loggers rc0, whales rc0, analysis rc0 (95 s), crowd_bot rc0, bt.test_engine rc0, test_replay rc0 ALL OK 47 (196 s). Seq-looks sim saved: results/review_live_tools_seqlooks.py (0.15% single look vs 5.4% daily looks). REPORT WRITTEN: results/review_live_tools.md. ALL STEPS DONE.
