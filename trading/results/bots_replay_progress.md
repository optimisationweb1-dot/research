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
- [ ] 5. Re-run `python3 -m live.replay all` with the final diff (log: scratchpad/run_all2.log)
- [ ] 6. Write results/replay_2026Q4.md
- [ ] 7. Final check of REPLAY.md against the deploy kit paths, file sizes, structured output
