#!/usr/bin/env python3
"""Tests for live/replay.py + live/reconcile.py, and for the proposed bot patches.

    cd trading && python3 -m live.test_replay            # everything (about a minute)
    python3 -m live.test_replay -k stop                  # only tests whose name contains "stop"

Two groups:
  REPLAY tests  - the replay machinery itself (simulated exchange, journals, crowd tick loop, API emulation,
                  reconcile). They run on the bots as they are and must pass.
  BUG tests     - one per finding of the live-code review. Each must FAIL on the current
                  live/tsmom_bot.py / live/crowd_bot.py and PASS on a temporary copy with
                  results/replay_bot_patches.diff applied (the real files are never modified).
                  Once the diff has been applied to the real files, they are simply required to pass.

Everything runs offline on synthetic candles and synthetic long/short ratios (fixed seeds). Two extra
checks on real BingX candles run only when the replay cache (trading/data/bingx) exists.
"""
import contextlib
import csv
import io
import json
import os
import shutil
import sys
import tempfile
import traceback
import types
import urllib.error
import urllib.parse

import ccxt
import numpy as np
import pandas as pd

from live import reconcile as RC
from live import replay as R

DAY, H4, MIN = R.DAY, R.H4, R.MIN
START = R.ms("2026-10-01")


def _mk(base, amt_step, px_step, amt_min):
    return {"id": f"{base}-USDT", "symbol": f"{base}/USDT:USDT", "base": base, "quote": "USDT", "settle": "USDT",
            "type": "swap", "spot": False, "swap": True, "future": False, "option": False, "contract": True,
            "linear": True, "inverse": False, "active": True, "contractSize": 1.0,
            "precision": {"amount": amt_step, "price": px_step},
            "limits": {"amount": {"min": amt_min, "max": None}, "cost": {"min": 2.0, "max": None},
                       "price": {"min": None, "max": None}, "leverage": {"min": None, "max": None}}}


# BingX values on 2026-12-07 (results/replay_markets_bingx.json)
MARKETS = {m["symbol"]: m for m in (_mk("BTC", 0.0001, 0.1, 0.0001), _mk("ETH", 0.01, 0.01, 0.01),
                                    _mk("SOL", 0.01, 0.001, 0.04), _mk("XRP", 1.0, 0.0001, 3.0))}
P0 = {"BTC": 60000.0, "ETH": 2000.0, "SOL": 90.0, "XRP": 1.2}


def synth_daily(base, seed, plan=None, warm=175):
    """Deterministic daily candles: flat warm-up, rally into the launch day (so z > 0.5 on day one),
    a crash that hits the stops, a downtrend (shorts), then a range."""
    rng = np.random.default_rng(seed)
    plan = plan or [(warm - 60, 0.0), (60, 0.008), (10, 0.006), (5, -0.05), (30, -0.012), (25, 0.0)]
    drift = np.concatenate([np.full(n, d) for n, d in plan])
    n = len(drift)
    r = drift + 0.02 * rng.standard_normal(n)
    c = P0[base] * np.exp(np.cumsum(r))
    o = np.concatenate([[P0[base]], c[:-1]])
    hi = np.maximum(o, c) * (1 + 0.01 * np.abs(rng.standard_normal(n)))
    lo = np.minimum(o, c) * (1 - 0.01 * np.abs(rng.standard_normal(n)))
    t = START - warm * DAY + np.arange(n) * DAY
    return np.column_stack([t, o, hi, lo, c, np.full(n, 1000.0)])


def synth_4h(base, seed, days=130, back=75):
    rng = np.random.default_rng(seed)
    n = days * 6
    r = 0.012 * rng.standard_normal(n)
    c = P0[base] * np.exp(np.cumsum(r))
    o = np.concatenate([[P0[base]], c[:-1]])
    hi = np.maximum(o, c) * (1 + 0.004 * np.abs(rng.standard_normal(n)))
    lo = np.minimum(o, c) * (1 - 0.004 * np.abs(rng.standard_normal(n)))
    t = START - back * DAY + np.arange(n) * H4
    return np.column_stack([t, o, hi, lo, c, np.full(n, 1000.0)])


def synth_ratio(seed, t_first, t_last):
    """5-minute long/short account ratio: mean-reverting in logs, API-like 4-decimal rounding."""
    rng = np.random.default_rng(seed)
    ts = np.arange(t_first // (5 * MIN) * 5 * MIN, t_last, 5 * MIN, dtype=np.int64)
    x = np.empty(len(ts))
    x[0] = 0.5
    e = 0.01 * rng.standard_normal(len(ts))
    for i in range(1, len(ts)):
        x[i] = x[i - 1] + 0.002 * (0.5 - x[i - 1]) + e[i]
    return ts, R.api_round(np.exp(x))


class World:
    """A simulated exchange plus a private state directory for one bot."""

    def __init__(self, tb, symbols=("BTC", "ETH", "SOL"), equity=1000.0, candles=None, **simkw):
        self.tb = tb
        self.symbols = list(symbols)
        cs = candles or {(R.usym(b), "1d"): synth_daily(b, 11 + i) for i, b in enumerate(symbols)}
        self.sim = R.SimExchange(cs, MARKETS, equity=equity, **simkw)
        self.dir = tempfile.mkdtemp(prefix="test_replay_")
        self.equity = equity

    def run(self, day, mode="live", risk=0.25, cap=3.0, dd=15.0, hedged=False, offset=7 * MIN):
        """One cron tick on START + day. Returns (exception or None, list of report lines)."""
        self.sim.advance(START + day * DAY + offset)
        err = None
        with R.harness(self.tb, self.sim, self.dir, env={"PAPER_EQUITY": self.equity}) as captured:
            try:
                self.tb.run(mode, self.symbols, risk, cap, dd, 3, hedged)
            except Exception as e:  # noqa: BLE001 - a crash is a result here
                err = e
        return err, [line for _, text in captured for line in text.splitlines()]

    def state(self, mode="live"):
        p = os.path.join(self.dir, f"state_{mode}.json")
        return json.load(open(p)) if os.path.exists(p) else {"positions": {}, "last_bar": {}}

    def trades(self, mode="live"):
        return R._read_csv_rows(os.path.join(self.dir, f"trades_{mode}.csv"))

    def close(self):
        shutil.rmtree(self.dir, ignore_errors=True)


def _once(fn):
    fired = []

    def g(*a):
        if fired:
            return None
        e = fn(*a)
        if e is not None:
            fired.append(1)
        return e
    return g


def _is_stop(method, params):
    return method == "create_order" and params.get("stopLossPrice") is not None


def _is_entry(method, params):
    return method == "create_order" and params.get("stopLossPrice") is None and not params.get("reduceOnly")


# =========================================================================== REPLAY tests (must pass as is)

def test_sim_precision_matches_ccxt(tb, cb):
    sim = World(tb).sim
    assert sim.amount_to_precision("ETH/USDT:USDT", 0.0199) == "0.01"          # ccxt truncates
    try:
        sim.amount_to_precision("ETH/USDT:USDT", 0.0089)
        raise AssertionError("ccxt is expected to raise when the amount truncates to zero")
    except ccxt.InvalidOrder:
        pass
    assert float(sim.price_to_precision("BTC/USDT:USDT", 78800.94)) == 78800.9


def test_forming_candle_hides_the_future(tb, cb):
    w = World(tb)
    w.sim.advance(START + 3 * DAY + 7 * MIN)
    rows = w.sim.fetch_ohlcv("BTC/USDT:USDT", "1d", limit=150)
    full = w.sim.c[("BTC/USDT:USDT", "1d")]
    assert rows[-1][0] == START + 3 * DAY and rows[-1][1] == rows[-1][2] == rows[-1][3] == rows[-1][4]
    assert rows[-2][4] == full[full[:, 0] == START + 2 * DAY][0, 4]
    assert all(r[0] <= w.sim.now for r in rows) and len(rows) == 150
    assert w.sim.fetch_ticker("BTC/USDT:USDT")["last"] == rows[-1][1]
    w.close()


def test_tsmom_replay_is_deterministic_and_books_balance(tb, cb):
    a = _synthetic_tsmom(tb, "live")
    b = _synthetic_tsmom(tb, "live")
    ja, jb = a["journal"], b["journal"]
    assert len(ja) > 8, f"synthetic world produced too few trades ({len(ja)})"
    assert ja.astype(str).equals(jb.astype(str))
    assert {"stop(exchange)", "OPEN (marked to market)"} <= set(ja["reason"]) or "z_flip" in set(ja["reason"])
    closed = ja[ja["status"] == "closed"]
    open_fees = sum(t["fees"] for t in a["sim"].trips if t["open"])
    assert abs(1000.0 + closed["pnl_usd"].sum() - open_fees - a["sim"].balance) < 1e-3, "journal P&L != simulated wallet"
    assert abs(float(a["curve"]["wallet"].iloc[-1]) - a["sim"].balance) < 1e-3
    assert not a["sim"].naked() and int((a["curve"]["crash"] != "").sum()) == 0


def _synthetic_tsmom(tb, mode, symbols=("BTC", "ETH", "SOL"), cap=3.0, **kw):
    w = World(tb, symbols)
    w.close()
    return R.replay_tsmom("2026-10-01", symbols=symbols, mode=mode, sim=w.sim, max_open_risk=cap, bots=(tb, None), **kw)


def test_tsmom_paper_replay_equals_backtest_engine(tb, cb):
    """With the cap off, the paper bot started flat must take the same trades as the frozen backtest
    started flat on the same candles (entry day, direction, exit day, R within fees/rounding)."""
    import strategies.trend_momentum as tm
    from bt.engine import Costs, simulate
    res = _synthetic_tsmom(tb, "paper", cap=1e9)
    j = res["journal"]
    eng = []
    for b in ("BTC", "ETH", "SOL"):
        rows = res["sim"].c[(R.usym(b), "1d")]
        df = pd.DataFrame(rows[:, 1:6], columns=["open", "high", "low", "close", "volume"],
                          index=pd.to_datetime(rows[:, 0].astype("int64"), unit="ms", utc=True))
        k0 = int(np.searchsorted(rows[:, 0], START - DAY))
        orig = tm._mirror

        def masked(d, gl, gs, *a, _k=k0, **kw):
            gl, gs = np.array(gl, bool), np.array(gs, bool)
            gl[:_k] = False
            gs[:_k] = False
            return orig(d, gl, gs, *a, **kw)
        tm._mirror = masked
        try:
            sig = tm.tsmom(df, K=72, z0=0.5)
        finally:
            tm._mirror = orig
        eng.append(simulate(df, sig, Costs(), None, None, b))
    eng = pd.concat(eng, ignore_index=True)
    pairs, only_r, only_e = R.match_trades(j, eng, 3600 * 1000)
    assert len(eng) >= 6
    # the bot can re-enter in the same run as a z-flip exit; the engine waits one bar (documented difference)
    assert len(only_e) <= 1 and len(only_r) <= 1, (len(pairs), only_r, only_e)
    for i, k in pairs:
        a, e = j.loc[i], eng.loc[k]
        assert abs(a["entry"] / e["entry"] - 1) < 1e-9, (a["symbol"], a["entry"], e["entry"])
        if a["status"] == "closed" and e["reason"] != "end":
            assert a["exit_time"][:10] == str((e["t_exit"] + pd.Timedelta(days=1 if e["reason"] == "stop" else 0)).date()), (a, e)
            # sizes are rounded down to the lot step, so compare R (per unit of risk), not dollars
            assert abs(a["R"] - e["R"]) < 0.02, (a["symbol"], a["R"], e["R"])


def test_rerun_same_candle_is_a_noop(tb, cb):
    w = World(tb)
    assert w.run(0)[0] is None
    n_fills, st = len(w.sim.fills), w.state()
    assert len(st["positions"]) == 3
    err, _ = w.run(0, offset=37 * MIN)                 # the 00:37 cron retry
    assert err is None and len(w.sim.fills) == n_fills and w.state()["positions"] == st["positions"]
    w.close()


def test_live_stop_is_matched_on_mark_candles(tb, cb):
    cs = {(R.usym("BTC"), "1d"): synth_daily("BTC", 11)}
    last = cs[(R.usym("BTC"), "1d")]
    mark = last.copy()
    sim = R.SimExchange(cs, MARKETS, mark={(R.usym("BTC"), "1d"): mark})
    w = World(tb, ["BTC"])
    w.sim = sim
    assert w.run(0)[0] is None
    pos = w.state()["positions"]["BTC/USDT:USDT"]
    i = int(np.searchsorted(last[:, 0], START + DAY))
    last[i, 3] = pos["stop"] * 0.999                   # last price pierces the stop on day 1 ...
    mark[i, 3] = pos["stop"] * 1.001                   # ... the mark price does not
    mark[i + 1:, 3] = np.maximum(mark[i + 1:, 3], pos["stop"] * 1.001)
    last[i + 1:, 3] = np.maximum(last[i + 1:, 3], pos["stop"] * 1.001)
    for arr in (last, mark):
        arr[i:, 1] = np.maximum(arr[i:, 1], pos["stop"] * 1.002)
    w.run(2)
    assert "BTC/USDT:USDT" in w.sim.pos, "stop must trigger on the MARK candle, not on the last-price candle"
    mark[i + 2, 3] = pos["stop"] * 0.99
    w.run(4)
    assert "BTC/USDT:USDT" not in w.sim.pos or w.sim.pos["BTC/USDT:USDT"]["entry"] != pos["entry"]
    w.close()


def test_downtime_does_not_double_enter(tb, cb):
    res = _synthetic_tsmom(tb, "live", skip_days=[R.iso(START + k * DAY, "%Y-%m-%d") for k in (2, 3, 4, 12, 13, 14, 15, 16)])
    j = res["journal"]
    assert not j["note"].astype(str).str.contains("added").any()
    assert int((res["curve"]["crash"] != "").sum()) == 0 and not res["sim"].naked()
    assert all(t["adds"] == 0 for t in res["sim"].trips)


def _crowd_world(n_sym=2):
    bases = ["BTC", "ETH", "SOL"][:n_sym]
    cs = {(R.usym(b), "4h"): synth_4h(b, 21 + i) for i, b in enumerate(bases)}
    t = cs[(R.usym(bases[0]), "4h")][:, 0]
    series = {b: synth_ratio(31 + i, int(t[0]) - DAY, int(t[-1]) - 2 * DAY) for i, b in enumerate(bases)}
    return bases, cs, series


def _crowd_batch_reference(cb, cs, series, bases, end, stamp_shift):
    """One pass of crowd_bot.process_symbol per symbol over all bars closed by `end`, with the ratio read
    from stamps moved back by `stamp_shift` ms. Returns {base: [trade rows sorted by entry time]}."""
    out = {}
    for b in bases:
        rows = cs[(R.usym(b), "4h")]
        rows = rows[rows[:, 0] + H4 <= end + R.RUN_OFFSET]
        t = rows[:, 0].astype(np.int64)
        o, h, l, c = (rows[:, i] for i in (1, 2, 3, 4))
        ts, val = series[b]
        x = np.array([cb.ratio_at(ts - stamp_shift, val, ti + H4) for ti in t])
        sig, stop, tgt = cb.signals(o, h, l, c, x)
        st = {"equity": 1000.0, "positions": {}, "pending": {}, "last_bar": {}}
        trades = []
        first = START - 2 * H4                                       # the first run handles the last closed bar only
        cb.process_symbol(st, b, t, o, h, l, c, sig, stop, tgt, first, None, 0.25, [], trades)
        out[b] = sorted(trades, key=lambda r: r["t_entry"])
    return out


def test_crowd_tick_loop_equals_one_batch_pass(tb, cb):
    """The paper book advanced tick by tick through crowd_bot.run() (state file, pending entries, forming
    candle) must equal one pass of crowd_bot.process_symbol over the same bars (same stamp convention as
    the bot under test uses: RATIO_STAMP_SHIFT_MS exists only in the patched bot)."""
    bases, cs, series = _crowd_world()
    sim = R.SimExchange(cs, MARKETS)
    res = R.replay_crowd("2026-10-01", symbols=tuple(bases), sim=sim, ratio_series=series, bots=(None, cb))
    j = res["journal"]
    closed = j[j["status"] == "closed"]
    assert len(closed) >= 10, len(closed)
    ref_all = _crowd_batch_reference(cb, cs, series, bases, R.ms(res["end"]), getattr(cb, "RATIO_STAMP_SHIFT_MS", 0))
    for b in bases:
        mine = closed[closed["symbol"] == b].sort_values("entry_time")
        ref = ref_all[b]
        assert len(mine) == len(ref), (b, len(mine), len(ref))
        for (_, a), e in zip(mine.iterrows(), ref):
            assert a["entry_time"] == R.iso(e["t_entry"]) and a["reason"] == e["reason"], (b, a["entry_time"], e)
            assert abs(a["entry"] / e["entry"] - 1) < 1e-9 and abs(a["R"] - e["R"]) < 2e-3, (b, a["R"], e["R"])


def test_ratio_endpoint_emulation(tb, cb):
    """RatioSource.urlopen behaves like the endpoint did on 2026-12-07."""
    bases, cs, series = _crowd_world(1)
    sim = R.SimExchange(cs, MARKETS)
    sim.now = START + 20 * DAY
    src = R.RatioSource(sim, 0, 0, series=series)
    u = "https://x/futures/data/globalLongShortAccountRatio?symbol=BTCUSDT&period=5m"
    try:
        src.urlopen(f"{u}&limit=500&startTime={sim.now - 31 * DAY}")
        raise AssertionError("startTime older than 30 days must be refused")
    except urllib.error.HTTPError as e:
        assert e.code == 400 and b"-1130" in e.read()
    rows = json.load(src.urlopen(f"{u}&limit=500&startTime={sim.now - 10 * DAY}"))
    assert len(rows) == 500 and rows[-1]["timestamp"] > sim.now - 6 * MIN, "the LATEST rows of the range are returned"
    st = sim.now - 10 * DAY
    rows = json.load(src.urlopen(f"{u}&limit=500&startTime={st}&endTime={st + 500 * 5 * MIN - 1}"))
    assert len(rows) == 500 and rows[0]["timestamp"] >= st and rows[-1]["timestamp"] < st + 500 * 5 * MIN
    assert len(json.load(src.urlopen(u))) == 30


def test_api_round_reproduces_recorded_api_values(tb, cb):
    # (archive count_long_short_ratio, REST longShortRatio) for BTCUSDT, same snapshots, fetched 2026-12-07
    pairs = [(2.53263864, 2.5323), (3.39041135, 3.3898), (2.28981188, 2.2895), (2.5696834, 2.5702),
             (2.41381204, 2.4141), (3.08577553, 3.085), (2.65242453, 2.6523), (4.18317353, 4.184)]
    got = R.api_round([a for a, _ in pairs])
    assert np.allclose(got, [b for _, b in pairs], atol=1.01e-4), got


def test_reconcile_roundtrip_and_detects_differences(tb, cb):
    w = World(tb)
    w.close()
    res = R.replay_tsmom("2026-10-01", symbols=("BTC", "ETH", "SOL"), mode="live", sim=w.sim, keep_state=True, bots=(tb, cb))
    d = res["state_dir"]
    try:
        fresh = lambda: World(tb).sim                                  # noqa: E731 - same seeds, same world
        tr, st, lg = (os.path.join(d, x) for x in ("trades_live.csv", "state_live.json", "bot.log"))
        out = RC.reconcile_tsmom(tr, st, "live", log_path=lg, sim=fresh(), bots=(tb, cb))
        n = len(res["journal"])
        assert len(out["pairs"]) == n and not out["missing"] and not out["extra"], out["text"]
        assert "DIFFS" not in out["text"] and "launch 2026-10-01 (bot.log)" in out["text"]
        rows = R._read_csv_rows(tr)
        rows[0]["entry"] = str(float(rows[0]["entry"]) * (1.004 if rows[0]["side"] == "long" else 0.996))   # 40 bps worse
        dropped = rows.pop(2)
        with open(tr, "w", newline="") as f:
            wr = csv.DictWriter(f, fieldnames=list(rows[0]))
            wr.writeheader()
            wr.writerows(rows)
        out = RC.reconcile_tsmom(tr, st, "live", log_path=lg, sim=fresh(), bots=(tb, cb))
        assert len(out["missing"]) == 1 and "MISSING" in out["text"] and dropped["symbol"].split("/")[0] in out["text"]
        assert "entry +40 bps" in out["text"], out["text"]
        # a journal with fewer columns (older bot) is tolerated
        with open(tr, "w", newline="") as f:
            keep = ["symbol", "side", "qty", "entry", "stop", "entry_time", "exit_time", "exit", "reason"]
            wr = csv.DictWriter(f, fieldnames=keep, extrasaction="ignore")
            wr.writeheader()
            wr.writerows(rows)
        out = RC.reconcile_tsmom(tr, st, "live", log_path=lg, sim=fresh(), bots=(tb, cb))
        assert len(out["pairs"]) == n - 1
    finally:
        shutil.rmtree(d, ignore_errors=True)


def _as_server_sync(d, mode, tail_lines=40):
    """Rewrite the bot files in d the way deploy/sync_reports.py publishes them: state keys sorted
    alphabetically, bot.log cut to its last lines under a '# tail of' header. Returns (trades, state, log)."""
    tr, st, lg = (os.path.join(d, x) for x in (f"trades_{mode}.csv", f"state_{mode}.json", "bot.log"))
    doc = json.load(open(st))
    with open(st, "w") as f:
        json.dump(doc, f, indent=1, sort_keys=True)
    lines = open(lg).read().splitlines()
    tail = os.path.join(d, "bot.log.tail.txt")
    with open(tail, "w") as f:
        f.write(f"# tail of live/state/bot.log: last {tail_lines} line(s)\n" + "\n".join(lines[-tail_lines:]) + "\n")
    return tr, st, tail


def test_reconcile_accepts_server_sync_copies(tb, cb):
    """Copies from branch server-sync: the symbol order of the state is lost, the log is only a tail."""
    all20 = list(R.ALL20)
    assert RC.bot_order(sorted(all20), all20)[0] == all20 and RC.bot_order(sorted(all20), all20)[1]
    assert RC.bot_order(["BTC", "ETH"], all20) == (["BTC", "ETH"], None)
    assert RC.bot_order(["ETH", "BTC"], all20) == (["ETH", "BTC"], None)        # a customised order is kept
    assert RC.bot_order(["AAA", "BBB"], all20) == (["AAA", "BBB"], None)        # unknown symbols: untouched
    w = World(tb)
    w.close()
    res = R.replay_tsmom("2026-10-01", symbols=("BTC", "ETH", "SOL"), mode="paper", sim=w.sim, keep_state=True, bots=(tb, cb))
    d = res["state_dir"]
    try:
        full_log = os.path.join(d, "bot.log")
        tr, st, tail = _as_server_sync(d, "paper")
        assert RC.is_log_tail(tail) and not RC.is_log_tail(full_log)
        assert "[paper] equity" in open(tail).read() and RC.read_log_start(tail, "paper") == (None, None)
        assert RC.read_log_start(full_log, "paper")[0] == START + 7 * MIN
        out = RC.reconcile_tsmom(tr, st, "paper", log_path=tail, sim=World(tb).sim, bots=(tb, cb))
        assert "server-sync tail" in out["text"] and "launch 2026-10-01 (earliest entry" in out["text"], out["text"]
        assert len(out["pairs"]) == len(res["journal"]) and not out["missing"] and not out["extra"], out["text"]
    finally:
        shutil.rmtree(d, ignore_errors=True)
    # 20 symbols on real candles: the 3% cap makes the outcome depend on the symbol order
    if not os.path.exists(os.path.join(R.CACHE, "1d", "UNI.csv")):
        return "order check on 20 symbols skipped (no trading/data/bingx cache)"
    res = R.replay_tsmom("2026-10-01", symbols=tuple(all20), mode="paper", keep_state=True, bots=(tb, cb))
    d = res["state_dir"]
    try:
        tr, st, tail = _as_server_sync(d, "paper")
        assert list(json.load(open(st))["last_bar"]) != [R.usym(b) for b in all20]
        out = RC.reconcile_tsmom(tr, st, "paper", start="2026-10-01", log_path=tail, bots=(tb, cb),
                                 sim=R.build_sim(all20, START, tfs=("1d",), equity=1000.0))
        assert "symbol order" in out["text"], out["text"]
        assert len(out["pairs"]) == len(res["journal"]) and not out["missing"] and not out["extra"], out["text"]
        wrong = RC.reconcile_tsmom(tr, st, "paper", start="2026-10-01", log_path=tail, bots=(tb, cb), symbols=sorted(all20),
                                   sim=R.build_sim(sorted(all20), START, tfs=("1d",), equity=1000.0))
        assert wrong["missing"] or wrong["extra"], "alphabetical order gave the same trades: the order check proves nothing"
    finally:
        shutil.rmtree(d, ignore_errors=True)


def test_reconcile_crowd_counts_add_up(tb, cb):
    """Crowd journal against the replay: identical -> all matched; another reading of the ratio stamps ->
    every trade is either matched, missing or extra (nothing disappears from the counts)."""
    bases, cs, series = _crowd_world()
    res = R.replay_crowd("2026-10-01", symbols=tuple(bases), sim=R.SimExchange(cs, MARKETS), ratio_series=series,
                         keep_state=True, bots=(None, cb))
    d = res["state_dir"]
    try:
        tr, st, lg = (os.path.join(d, x) for x in ("trades_crowd_paper.csv", "state_crowd_paper.json", "bot.log"))
        same = RC.reconcile_crowd(tr, st, log_path=lg, sim=R.SimExchange(cs, MARKETS), ratio_series=series, bots=(None, cb))
        n = len(res["journal"])
        assert len(same["pairs"]) == n and not same["missing"] and not same["extra"], same["text"]
        assert "launch 2026-10-01 00:07 (bot.log)" in same["text"], same["text"]
        moved = {b: (ts + 15 * MIN, val) for b, (ts, val) in series.items()}       # the bot would read older snapshots
        out = RC.reconcile_crowd(tr, st, log_path=lg, sim=R.SimExchange(cs, MARKETS), ratio_series=moved, bots=(None, cb))
        n_rep = len(out["replay"]["journal"])
        assert out["missing"] and out["extra"], "moving the stamps by 15 min changed no trade: the check proves nothing"
        assert len(out["pairs"]) + len(out["extra"]) == n and len(out["pairs"]) + len(out["missing"]) == n_rep, out["text"]
        assert f"missing in journal {len(out['missing'])} | extra in journal {len(out['extra'])}" in out["text"]
        # the ratio archive lags the bot: a replay that ends earlier must say so and mark the later journal trades
        cut = {b: (ts[ts < ts[-1] - 20 * DAY], val[ts < ts[-1] - 20 * DAY]) for b, (ts, val) in series.items()}
        out = RC.reconcile_crowd(tr, st, log_path=lg, sim=R.SimExchange(cs, MARKETS), ratio_series=cut, bots=(None, cb))
        assert out["late"] and "NOTE the replay ends at" in out["text"], out["text"]
        assert all(out["actual"][i]["entry_time"] > out["replay"]["end"] for i in out["late"])
        assert not [i for i in out["extra"] if i not in out["late"]], out["text"]     # nothing else differs
    finally:
        shutil.rmtree(d, ignore_errors=True)


def test_real_candles_paper_replay_equals_engine(tb, cb):
    """Only with the BingX cache: BTC+ETH paper replay == frozen backtest started flat on the same candles."""
    if not os.path.exists(os.path.join(R.CACHE, "1d", "BTC.csv")):
        return "skipped (no trading/data/bingx cache)"
    rows = R.bingx_candles("BTC", "1d", START - 170 * DAY)
    end = int(rows[-1][0])
    res = R.replay_tsmom("2026-10-01", end=R.iso(end - DAY, "%Y-%m-%d"), symbols=("BTC", "ETH"), mode="paper", bots=(tb, cb))
    eng = R.engine_tsmom(("BTC", "ETH"), "2026-10-01", end, source="bingx", cold=True)
    pairs, only_r, only_e = R.match_trades(res["journal"], eng, 3600 * 1000)
    assert len(pairs) == len(eng) == len(res["journal"]) and not only_r and not only_e, (len(pairs), len(eng), only_r, only_e)
    for i, k in pairs:
        assert abs(res["journal"].loc[i, "entry"] / eng.loc[k, "entry"] - 1) < 1e-9


# =========================================================================== BUG tests (fail before, pass after)

ENV_EXAMPLE = """BINGX_API_KEY=
RISK_PCT=0.25            # % of equity risked per trade
MAX_OPEN_RISK_PCT=3      # cap on total risk of all open positions
DD_HALT_PCT=15           # stop NEW entries if equity falls 15% below peak
HEDGE_MODE=0             # 1 if your BingX account is in hedge (dual-side) mode
LIVE_CONFIRM=NO          # set YES only when you really want real orders
TELEGRAM_BOT_TOKEN="12345:abc#def"
"""


def bug_env_example_values_keep_their_inline_comments(tb, cb):
    """M1: live/.env copied from .env.example as the README says -> float('0.25   # ...') -> the bot dies in main()."""
    keys = ["BINGX_API_KEY", "RISK_PCT", "MAX_OPEN_RISK_PCT", "DD_HALT_PCT", "HEDGE_MODE", "LIVE_CONFIRM", "TELEGRAM_BOT_TOKEN"]
    saved = {k: os.environ.pop(k, None) for k in keys}
    d = tempfile.mkdtemp(prefix="test_replay_")
    try:
        p = os.path.join(d, ".env")
        open(p, "w").write(ENV_EXAMPLE)
        tb.load_env(p)
        assert float(os.environ["RISK_PCT"]) == 0.25 and float(os.environ["MAX_OPEN_RISK_PCT"]) == 3
        assert os.environ["LIVE_CONFIRM"] == "NO" and os.environ["HEDGE_MODE"] == "0"
        assert os.environ["TELEGRAM_BOT_TOKEN"] == "12345:abc#def", "a '#' inside a value must survive"
    finally:
        shutil.rmtree(d, ignore_errors=True)
        for k in keys:
            os.environ.pop(k, None)
            if saved[k] is not None:
                os.environ[k] = saved[k]


def bug_stop_order_rejected_leaves_naked_position(tb, cb):
    """M2: the market entry fills, the stop order raises -> run() dies, position has no stop and is not in the state."""
    w = World(tb, ["BTC"])
    try:
        w.sim.faults.append(lambda m, s, p: ccxt.NetworkError("sim: stop order timeout") if _is_stop(m, p) else None)
        err, lines = w.run(0)
        assert err is None, f"run() crashed: {type(err).__name__}: {err}"
        assert not w.sim.naked(), f"naked position on the exchange: {w.sim.naked()}"
        assert any("ALERT" in x for x in lines), "the owner must be told"
        w.sim.faults.clear()
        err, _ = w.run(1)
        assert err is None and not w.sim.naked()
        st = w.state()
        assert set(w.sim.pos) == set(st["positions"]), "exchange and state disagree"
        for s, p in w.sim.pos.items():
            assert abs(p["qty"] - st["positions"][s]["qty"]) < 1e-12
    finally:
        w.close()


def bug_entry_timeout_after_fill_doubles_the_position(tb, cb):
    """M2: the entry order times out although it was filled -> nothing in the state -> the next run buys again."""
    w = World(tb, ["BTC"])
    try:
        w.sim.post_faults.append(_once(lambda m, s, p: ccxt.RequestTimeout("sim: timeout after the fill") if _is_entry(m, p) else None))
        err, _ = w.run(0)
        assert err is None, f"run() crashed: {type(err).__name__}: {err}"
        assert not w.sim.naked(), f"naked position: {w.sim.naked()}"
        assert set(w.sim.pos) == set(w.state()["positions"]) == {"BTC/USDT:USDT"}
        q0 = w.sim.pos["BTC/USDT:USDT"]["qty"]
        err, _ = w.run(0, offset=37 * MIN)
        err2, _ = w.run(1)
        assert err is None and err2 is None and w.sim.pos["BTC/USDT:USDT"]["qty"] == q0, "position was doubled"
    finally:
        w.close()


def bug_zero_lot_size_kills_the_run(tb, cb):
    """M3: risk too small for one lot -> ccxt.amount_to_precision raises InvalidOrder -> symbols after it are never processed."""
    w = World(tb, ["BTC", "ETH", "SOL"], equity=300.0)       # 0.25% = $0.75 < one 0.01 ETH lot of risk
    try:
        err, lines = w.run(0)
        assert err is None, f"run() crashed: {type(err).__name__}: {str(err)[:90]}"
        assert "SOL/USDT:USDT" in w.state()["last_bar"], "SOL was never processed"
        assert any("ETH/USDT:USDT" in x and "below exchange minimum" in x for x in lines)
    finally:
        w.close()


def bug_enters_on_top_of_an_unmanaged_position(tb, cb):
    """M4: a position the bot does not track (manual trade, lost state, unknown order outcome) is bought again."""
    w = World(tb, ["BTC"])
    try:
        w.sim.advance(START + 7 * MIN)
        w.sim.pos["BTC/USDT:USDT"] = {"side": "long", "qty": 0.002, "entry": w.sim.price("BTC/USDT:USDT")}
        err, lines = w.run(0)
        assert err is None
        assert w.sim.pos["BTC/USDT:USDT"]["qty"] == 0.002, f"bot added to it: qty {w.sim.pos['BTC/USDT:USDT']['qty']}"
        assert any("not managed by the bot" in x for x in lines)
    finally:
        w.close()


def bug_empty_positions_reply_books_phantom_stops_and_reenters(tb, cb):
    """S1: one empty fetch_positions() answer -> every position is journalled as stopped out and opened a second time."""
    w = World(tb)
    try:
        assert w.run(0)[0] is None
        qty = {s: p["qty"] for s, p in w.sim.pos.items()}
        n_fills = len(w.sim.fills)
        assert len(qty) == 3
        w.sim.positions_glitch = 1
        err, lines = w.run(1)
        assert err is None
        assert not w.trades(), f"phantom exits journalled: {[t['reason'] for t in w.trades()]}"
        assert {s: p["qty"] for s, p in w.sim.pos.items()} == qty and len(w.sim.fills) == n_fills, "orders were sent"
        assert set(w.state()["positions"]) == set(qty)
        assert sum("stop order is still open" in x for x in lines) == 3
    finally:
        w.close()


def bug_gapped_stop_is_journalled_at_the_stop_price(tb, cb):
    """S2: the journal books every exchange stop at exactly -1.00 R, whatever the real fill was."""
    cs = {(R.usym("BTC"), "1d"): synth_daily("BTC", 11)}
    w = World(tb, ["BTC"], candles=cs)
    try:
        assert w.run(0)[0] is None
        stop = w.state()["positions"]["BTC/USDT:USDT"]["stop"]
        rows = w.sim.c[("BTC/USDT:USDT", "1d")]
        i = int(np.searchsorted(rows[:, 0], START + 2 * DAY))
        rows[i - 2:i, 3] = np.maximum(rows[i - 2:i, 3], stop * 1.01)          # no stop before the gap day
        old_close = rows[i, 4]
        rows[i, 1], rows[i, 3], rows[i, 4] = stop * 0.90, stop * 0.88, stop * 0.89   # opens 10% below the stop
        rows[i, 2] = stop * 0.905
        rows[i + 1:, 1:5] *= rows[i, 4] / old_close                          # the market stays down there
        err, _ = w.run(3)
        assert err is None
        t = [x for x in w.trades() if x["reason"].startswith("stop")][0]
        real = [x for x in w.sim.trips if not x["open"]][0]["exit"]
        assert abs(float(t["exit"]) / real - 1) < 1e-3, f"journal exit {float(t['exit']):.1f}, real fill {real:.1f}"
        assert float(t["R_est"]) < -2.0, f"R_est {t['R_est']} for a fill 10% through the stop"
    finally:
        w.close()


def bug_cancelled_stop_order_is_never_noticed(tb, cb):
    """S3: the stop order disappears (cancelled by hand / by the exchange) -> the bot never checks, position stays naked."""
    w = World(tb, ["BTC"])
    try:
        assert w.run(0)[0] is None
        sid = w.state()["positions"]["BTC/USDT:USDT"]["stop_order"]
        w.sim.orders[sid]["status"] = "canceled"
        assert w.sim.naked()
        err, lines = w.run(1)
        assert err is None and "BTC/USDT:USDT" in w.sim.pos
        assert not w.sim.naked(), "position is still without a stop after the next run"
        assert any("stop order was missing" in x for x in lines)
    finally:
        w.close()


def bug_crash_sends_no_telegram(tb, cb):
    """S4: the Telegram summary is sent at the very end of run(); a crash is silent."""
    w = World(tb, ["BTC"])
    argv = sys.argv
    try:
        def boom(*a, **k):
            raise RuntimeError("boom")
        sys.argv = ["tsmom_bot", "--mode", "paper"]
        with R.harness(tb, w.sim, w.dir, extra=[(tb, "run", boom), (tb, "load_env", lambda *a, **k: None)]) as captured:
            try:
                tb.main()
            except RuntimeError:
                pass
        assert any("CRASHED" in text and "boom" in text for _, text in captured), "no Telegram message about the crash"
    finally:
        sys.argv = argv
        w.close()


def bug_late_run_is_silent(tb, cb):
    """S5: cron in the server's local time zone / downtime -> the bot trades a signal that is ~a day old, silently."""
    w = World(tb, ["BTC"])
    try:
        err, lines = w.run(0, offset=23 * 3600 * 1000 + 7 * MIN)      # 23:07 UTC = 00:07 in UTC+1
        assert err is None
        assert any("late run" in x for x in lines), "no warning that the signal candle closed 23 h ago"
    finally:
        w.close()


def bug_hedge_mode_mismatch_is_silent(tb, cb):
    """S6: account in hedge mode, HEDGE_MODE=0 -> every order is rejected, the run dies without a message."""
    w = World(tb, ["BTC"], account_hedged=True)
    try:
        err, lines = w.run(0, hedged=False)
        assert any("position mode" in x for x in lines), f"no warning (run error: {type(err).__name__ if err else None})"
        assert err is None and not w.sim.pos
    finally:
        w.close()


def bug_market_exit_is_journalled_at_the_ticker_price(tb, cb):
    """C1: z-flip / time exits are journalled with the ticker seen BEFORE the order, not with the fill."""
    j = _synthetic_tsmom(tb, "live")["journal"]
    rows = j[(j["status"] == "closed") & ~j["reason"].str.startswith("stop")]
    assert len(rows) >= 1, "the synthetic world has no market exit"
    worst = float((rows["exit_bot"] / rows["exit"] - 1).abs().max())
    assert worst < 1e-9, f"journal exit differs from the real fill by {worst * 1e4:.1f} bps"


def bug_paper_stop_is_not_checked_on_missed_days(tb, cb):
    """S8: after a missed run the candle-based stop check looks only at the LAST closed candle; a stop that was
    pierced on a skipped day is ignored and the paper position lives on."""
    w = World(tb, ["BTC"])
    try:
        assert w.run(0, mode="paper")[0] is None
        stop = w.state("paper")["positions"]["BTC/USDT:USDT"]["stop"]
        rows = w.sim.c[("BTC/USDT:USDT", "1d")]
        i0 = int(np.searchsorted(rows[:, 0], START))
        rows[i0:i0 + 4, 3] = np.maximum(rows[i0:i0 + 4, 3], stop * 1.01)
        rows[i0 + 1, 3] = stop * 0.98                       # the candle of 2 Oct pierces the stop ...
        assert w.run(1, mode="paper")[0] is None
        err, _ = w.run(3, mode="paper")                     # ... and the run of 3 Oct (which reads it) never happens
        assert err is None
        assert "BTC/USDT:USDT" not in w.state("paper")["positions"] or \
            w.state("paper")["positions"]["BTC/USDT:USDT"]["entry_bar"] > START, "stop on the skipped day was ignored"
        t = w.trades("paper")
        assert t and t[0]["reason"] == "stop", f"journal: {[x['reason'] for x in t]}"
    finally:
        w.close()


class _Killed(BaseException):
    """The process is killed (scheduler timeout, OOM, reboot): not an Exception, nothing may catch it."""


def bug_kill_between_exit_and_entry_books_a_phantom_stop(tb, cb):
    """S9: an exit is executed and journalled, then the process dies inside the entry of the same run. The state
    file still holds the closed position -> the next run books it again as stop(exchange) at -1 R."""
    w = World(tb, ["BTC"])
    try:
        rows = w.sim.c[("BTC/USDT:USDT", "1d")]
        i0 = int(np.searchsorted(rows[:, 0], START))
        rows[i0 + 1 - 72, 1:5] *= 3.0                       # the 72-day base of 2 Oct: z flips from +4 to about -3
        assert w.run(0)[0] is None and w.run(1)[0] is None
        assert w.state()["positions"]["BTC/USDT:USDT"]["side"] == "long"
        w.sim.faults.append(lambda m, s, p: _Killed("sim: killed") if _is_entry(m, p) else None)
        w.sim.advance(START + 2 * DAY + 7 * MIN)
        with R.harness(tb, w.sim, w.dir):
            try:
                tb.run("live", w.symbols, 0.25, 3.0, 15.0, 3, False)
                raise AssertionError("the synthetic world did not reach the entry order")
            except _Killed:
                pass
        assert [t["reason"] for t in w.trades()] == ["z_flip"] and not w.sim.pos
        w.sim.faults.clear()
        err, _ = w.run(2, offset=37 * MIN)                  # the retry
        assert err is None
        assert [t["reason"] for t in w.trades()] == ["z_flip"], f"journal: {[t['reason'] for t in w.trades()]}"
        assert w.state()["positions"]["BTC/USDT:USDT"]["side"] == "short" and not w.sim.naked()
    finally:
        w.close()


def bug_data_errors_end_with_exit_code_zero(tb, cb):
    """S10: a symbol that could not be read ("data error") leaves exit code 0 -> cron / deploy/tick.py see a
    successful run and do not retry. For the crowd bot this hid a total failure (HTTP 400 on every symbol)."""
    w = World(tb, ["BTC", "ETH"])
    argv = sys.argv
    try:
        orig = w.sim.fetch_ohlcv

        def flaky(symbol, *a, **k):
            if symbol.startswith("ETH"):
                raise ccxt.NetworkError("sim: bingx 100410 system busy")
            return orig(symbol, *a, **k)
        w.sim.fetch_ohlcv = flaky
        w.sim.advance(START + 7 * MIN)
        code = 0
        sys.argv = ["tsmom_bot", "--mode", "paper", "--symbols", "BTC", "ETH"]
        with R.harness(tb, w.sim, w.dir, extra=[(tb, "load_env", lambda *a, **k: None)], env={"PAPER_EQUITY": 1000}):
            try:
                tb.main()
            except SystemExit as e:
                code = e.code
        assert "BTC/USDT:USDT" in w.state("paper")["positions"], "the healthy symbol must still be traded"
        assert code not in (0, None), "tsmom: exit code 0 although ETH was not processed"
        # crowd bot: Binance refuses every request
        bases, cs, series = _crowd_world(1)
        sim = R.SimExchange(cs, MARKETS)
        sim.now = START + 7 * MIN

        def refused(url, timeout=None):
            raise urllib.error.HTTPError(url, 451, "Unavailable For Legal Reasons", {}, io.BytesIO(b"{}"))
        fake = types.SimpleNamespace(request=types.SimpleNamespace(urlopen=refused), parse=urllib.parse, error=urllib.error)
        d = tempfile.mkdtemp(prefix="test_replay_")
        code = 0
        sys.argv = ["crowd_bot", "--symbols", "BTC"]
        try:
            with R.harness(cb, sim, d, extra=[(cb, "urllib", fake), (cb, "load_env", lambda *a, **k: None)], env={"PAPER_EQUITY": 1000}):
                try:
                    cb.main()
                except SystemExit as e:
                    code = e.code
        finally:
            shutil.rmtree(d, ignore_errors=True)
        assert code not in (0, None), "crowd: exit code 0 although no symbol had data"
    finally:
        sys.argv = argv
        w.close()


def bug_crowd_reads_a_snapshot_older_than_the_backtest_did(tb, cb):
    """S11: the backtest lagged window-START stamps by 6 minutes (snapshot of [close-10, close-5)). The REST
    endpoint stamps the window END, so the same lag on REST stamps reads the snapshot before that one.
    The bot fed with REST-like stamps must take the trades of the frozen rule."""
    bases, cs, series = _crowd_world()                        # series: REST-like, stamp = end of the window
    sim = R.SimExchange(cs, MARKETS)
    res = R.replay_crowd("2026-10-01", symbols=tuple(bases), sim=sim, ratio_series=series, bots=(None, cb))
    j = res["journal"]
    closed = j[j["status"] == "closed"]
    frozen = _crowd_batch_reference(cb, cs, series, bases, R.ms(res["end"]), 5 * MIN)
    want = {(b, R.iso(e["t_entry"]), e["reason"]) for b in bases for e in frozen[b]}
    got = set(zip(closed["symbol"], closed["entry_time"], closed["reason"]))
    assert len(want) >= 10
    assert got == want, f"{len(want - got)} trades of the frozen rule missing, {len(got - want)} extra (of {len(want)})"


def _crowd_harness(cb, sim, series, model="observed"):
    src = R.RatioSource(sim, 0, 0, series=series, model=model)
    fake = types.SimpleNamespace(request=types.SimpleNamespace(urlopen=src.urlopen), parse=urllib.parse, error=urllib.error)
    d = tempfile.mkdtemp(prefix="test_replay_")
    return src, d, R.harness(cb, sim, d, extra=[(cb, "urllib", fake)], env={"PAPER_EQUITY": 1000, "CROWD_RISK_PCT": 0.25})


def bug_crowd_first_run_is_refused_by_binance(tb, cb):
    """M5: fetch_ratio asks for 31 days; the endpoint serves 30 -> HTTP 400 on every run, the cache never fills."""
    bases, cs, series = _crowd_world(1)
    sim = R.SimExchange(cs, MARKETS)
    sim.now = START + 7 * MIN
    src, d, h = _crowd_harness(cb, sim, series)
    try:
        with h:
            cache = cb.fetch_ratio("BTC", {})
        ts = np.array(sorted(int(k) for k in cache))
        assert len(ts) and (ts[-1] - ts[0]) / DAY > 29.5, f"history {(ts[-1] - ts[0]) / DAY:.1f} days"
        assert np.diff(ts).max() == 5 * MIN and ts[-1] > sim.now - 6 * MIN
        assert src.requests <= 20
    finally:
        shutil.rmtree(d, ignore_errors=True)


def bug_crowd_gap_after_downtime(tb, cb):
    """M5: the endpoint returns the LATEST 500 rows, so after >41 h of downtime the cache gets a hole
    and bars inside it silently use a stale ratio."""
    bases, cs, series = _crowd_world(1)
    sim = R.SimExchange(cs, MARKETS)
    sim.now = START + 7 * MIN
    ts, val = series["BTC"]
    old = {str(int(t)): float(v) for t, v in zip(ts, val) if sim.now - 20 * DAY <= t <= sim.now - 3 * DAY}
    src, d, h = _crowd_harness(cb, sim, series)
    try:
        with h:
            cache = cb.fetch_ratio("BTC", dict(old))
        got = np.array(sorted(int(k) for k in cache))
        assert np.diff(got).max() == 5 * MIN, f"hole of {np.diff(got).max() / 3600000:.1f} h in the ratio cache"
    finally:
        shutil.rmtree(d, ignore_errors=True)


def bug_crowd_one_bad_symbol_loses_the_whole_run(tb, cb):
    """S7: an exception while processing one symbol aborts run() before the state is saved."""
    bases, cs, series = _crowd_world(2)
    sim = R.SimExchange(cs, MARKETS)
    orig = sim.fetch_ohlcv
    sim.fetch_ohlcv = lambda symbol, *a, **k: [] if symbol.startswith("BTC") else orig(symbol, *a, **k)
    src = R.RatioSource(sim, 0, 0, series=series)
    d = tempfile.mkdtemp(prefix="test_replay_")
    try:
        sim.now = START + 7 * MIN
        err = None
        with R.harness(cb, sim, d, extra=[(cb, "fetch_ratio", src.ideal_fetch)], env={"PAPER_EQUITY": 1000}):
            try:
                cb.run(bases)
            except Exception as e:  # noqa: BLE001
                err = e
        assert err is None, f"run() crashed: {type(err).__name__}: {err}"
        st = json.load(open(os.path.join(d, "state_crowd_paper.json")))
        assert "ETH" in st["last_bar"], "ETH was not processed / state not saved"
    finally:
        shutil.rmtree(d, ignore_errors=True)


REPLAY_TESTS = [test_sim_precision_matches_ccxt, test_forming_candle_hides_the_future,
                test_tsmom_replay_is_deterministic_and_books_balance, test_tsmom_paper_replay_equals_backtest_engine,
                test_rerun_same_candle_is_a_noop, test_live_stop_is_matched_on_mark_candles,
                test_downtime_does_not_double_enter, test_crowd_tick_loop_equals_one_batch_pass,
                test_ratio_endpoint_emulation, test_api_round_reproduces_recorded_api_values,
                test_reconcile_roundtrip_and_detects_differences, test_reconcile_accepts_server_sync_copies,
                test_reconcile_crowd_counts_add_up,
                test_real_candles_paper_replay_equals_engine]
BUG_TESTS = [bug_env_example_values_keep_their_inline_comments, bug_stop_order_rejected_leaves_naked_position,
             bug_entry_timeout_after_fill_doubles_the_position, bug_zero_lot_size_kills_the_run,
             bug_enters_on_top_of_an_unmanaged_position, bug_crowd_first_run_is_refused_by_binance,
             bug_crowd_gap_after_downtime, bug_empty_positions_reply_books_phantom_stops_and_reenters,
             bug_gapped_stop_is_journalled_at_the_stop_price, bug_cancelled_stop_order_is_never_noticed,
             bug_crash_sends_no_telegram, bug_late_run_is_silent, bug_hedge_mode_mismatch_is_silent,
             bug_crowd_one_bad_symbol_loses_the_whole_run, bug_paper_stop_is_not_checked_on_missed_days,
             bug_kill_between_exit_and_entry_books_a_phantom_stop, bug_data_errors_end_with_exit_code_zero,
             bug_crowd_reads_a_snapshot_older_than_the_backtest_did, bug_market_exit_is_journalled_at_the_ticker_price]


def _run(fn, tb, cb):
    buf = io.StringIO()
    try:
        with contextlib.redirect_stdout(buf):
            note = fn(tb, cb)
        return True, note or ""
    except AssertionError as e:
        return False, str(e).splitlines()[0][:150] if str(e) else "assertion failed"
    except Exception as e:  # noqa: BLE001
        tb_last = traceback.extract_tb(e.__traceback__)[-1]
        return False, f"{type(e).__name__}: {str(e)[:100]} ({os.path.basename(tb_last.filename)}:{tb_last.lineno})"


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    key = argv[argv.index("-k") + 1] if "-k" in argv else ""
    pick = lambda fs: [f for f in fs if key in f.__name__]            # noqa: E731
    tb0, cb0 = R.load_bots()
    applied = (not os.path.exists(R.PATCH_FILE)) or R.patch_already_applied()
    patched_dir = None
    if not applied:
        patched_dir = R.patched_copy()
        tb1, cb1 = R.load_bots(patched_dir)
    bad = 0
    print("REPLAY tests (bots as they are)")
    for f in pick(REPLAY_TESTS):
        ok, note = _run(f, tb0, cb0)
        bad += not ok
        print(f"  {'ok  ' if ok else 'FAIL'} {f.__name__}  {note}")
    if not applied:
        print("REPLAY tests on the patched copy (the patch must not change clean behaviour)")
        for f in pick(REPLAY_TESTS):
            ok, note = _run(f, tb1, cb1)
            bad += not ok
            print(f"  {'ok  ' if ok else 'FAIL'} {f.__name__}  {note}")
    print("BUG tests" + (" (patch already applied: must pass)" if applied else " (must FAIL on the current files and PASS with the patch)"))
    for f in pick(BUG_TESTS):
        ok0, note0 = _run(f, tb0, cb0)
        if applied:
            bad += not ok0
            print(f"  {'ok  ' if ok0 else 'FAIL'} {f.__name__}  {note0}")
            continue
        ok1, note1 = _run(f, tb1, cb1)
        good = (not ok0) and ok1
        bad += not good
        print(f"  {'ok  ' if good else 'FAIL'} {f.__name__}")
        print(f"         current: {'passes (bug NOT demonstrated)' if ok0 else 'fails - ' + note0}")
        print(f"         patched: {'passes' if ok1 else 'FAILS - ' + note1}")
    if patched_dir:
        shutil.rmtree(patched_dir.rsplit(os.sep + "trading" + os.sep, 1)[0], ignore_errors=True)
    print("ALL OK" if not bad else f"{bad} PROBLEM(S)")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
