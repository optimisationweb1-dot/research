# bots_replay: progress (resumed run, 2026-12-07)

Scratch (not in git): /tmp/claude-0/s/914018208470/scratchpad/pw/{a,b} = original / patched bot copies,
/tmp/claude-0/s/914018208470/scratchpad/regen_diff.py rebuilds results/replay_bot_patches.diff from them.
If the scratch is gone: `patch -p1` the diff onto a copy of live/{tsmom,crowd}_bot.py to get b/ back.

## State recovered from the interrupted run
- [x] live/replay.py, live/reconcile.py, live/test_replay.py, live/REPLAY.md exist (read in full)
- [x] results/replay_*.csv + replay_summary.json exist (`python3 -m live.replay all` finished 07:17 UTC)
- [x] results/replay_bot_patches.diff was STALE (lacked the close()/fetch_order hunk) -> regenerated

## Steps of this run
- [x] 1. Re-verified Binance endpoint claims from the sandbox (www.binance.com host): 400/-1130 for startTime >= 30 d,
        latest-`limit` rows returned, archive == REST values (BTC/ETH/DOGE, 100%), stamp shift +5 min until 2026-11-15, 0 after
- [x] 2. Diff regenerated from pw/b; `python3 -m live.test_replay` = ALL OK (12 replay tests x2, 18 bug tests fail-before/pass-after)
- [x] 3. Spot checks: first BTC/ETH trades recomputed by hand from raw BingX candles (z, stop, qty, stop day) = journal;
        BingX 1d candles open 00:00 UTC, open/close within 0.3 bps (median) of Binance; crowd xcheck: 2 replay-only trades
        explained (engine held positions opened before 10-01); TSMOM xcheck differences traced (ETC same-run flip, AVAX/FIL
        stop touched on Binance only, BTC/OP threshold crossing a day apart)
- [x] 4. Review pass of both bots; 3 findings added to the diff + tests: S8 paper stop not checked on missed days,
        S9 no state save between exit and entry, S10 exit code 0 on data errors
- [x] 4b. reconcile.py: risk inferred from risk_usd, notes for stale state / symbols left behind / missing files, net-R line
- [x] 4c. S11 found + patched + tested: REST stamps = END of the 5-min window, the frozen backtest lagged START stamps
        -> shipped crowd bot reads a snapshot 5 min older than the backtest (crowd_bot.py:57-60). replay.py got
        --stamps start, run_all now writes replay_crowd.csv (as coded) AND replay_crowd_frozen.csv (frozen rule)
        and cross-checks the frozen rule against bt.engine on data/forward/harm_root. Tests: 12 replay x2 + 19 bug = ALL OK
- [x] 6. Write results/replay_2026Q4.md (finished in the third run, below)
- [x] 7. Final check of REPLAY.md against the deploy kit paths, file sizes (third run, below)
- [x] 5. `python3 -m live.replay all` finished 08:21 UTC with the final diff (466 diff lines): results/replay_*.csv|json rewritten.
        New files: replay_crowd_frozen.csv, replay_crowd_frozen_equity.csv. Key numbers: TSMOM BTC+ETH +11.21, 20 symbols +21.09,
        crowd as coded -7.01 (152 closed + 3 open), crowd frozen rule +6.89 (153 + 3), as shipped 0 trades (HTTP 400 x 3970)
- [x] 5b. replay.py: kline-free stamp detection for the server (Last-Modified of each archive file, sidecar json), cache freshness;
        reconcile.py refreshes the BingX cache when it does not reach the bot's last bar; REPLAY.md rewritten for the deploy kit

## Third run (after the container restart, 2026-12-07 08:36 UTC)
- [x] 6a. Re-ran `python3 -m live.test_replay` = ALL OK (12 x2 + 19); also ALL OK in a clean `git archive` export without data/
- [x] 6b. Draft replay_2026Q4.md spot-checked against replay_summary.json + journals (scenario, per-symbol, equity, start-day,
        variants, crowd and xcheck tables all match); fresh `replay fetch` + replay in the clean export reproduces +11.21 / +21.09 / +20.99
- [x] 6c. Binance endpoint claims re-checked 08:42 UTC (400/-1130 at 31 d, latest-500 rows, fapi 451)
- [x] 7a. reconcile.py: server-sync copies (alphabetical state keys -> bot's default symbol order + note; log tail not used for the launch date),
        crowd pairing made exact (old fuzzy pairing dropped trades from the counts: 141/4/6 instead of 141/15/17), NOTE when the
        ratio archive ends before the bot's last bar. 2 new tests (test_reconcile_accepts_server_sync_copies,
        test_reconcile_crowd_counts_add_up). `python3 -m live.test_replay` = ALL OK (14 x2 + 19 = 47 ok), also on
        pandas 2.0.3 / numpy 1.24.4 / pyarrow 12.0.1 / ccxt 4.5.64 (scratch venv) in a clean `git archive` export
- [x] 7b. REPLAY.md: kit paths, who runs it, first-tick note, section 2a (server-sync copies), outbox, patch NOT applied by hand
        on a kit server, measured timings (fetch 40 s, crowd archive 7 min, tests 1-3 min)
- [x] 7c. replay_2026Q4.md: summary points 5/6/8, crowd one day later (results/replay_crowd_asof_1207.json: as coded -0.37,
        frozen rule +14.00 at 2026-12-07 00:00), section 7 rewritten for the kit, sources, unverified items
- [x] 8. Last look at the report done; bot files untouched (git diff empty), patch dry-run applies, all results/replay_* < 70 KB each.
        DONE. Nothing is open. If this task is resumed again: only the structured output is left.
