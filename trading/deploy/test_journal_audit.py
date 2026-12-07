#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Tests for deploy/journal_audit.py. Standard library only (unittest), Python 3.8+.

    python3 deploy/test_journal_audit.py                     # all tests (a few seconds)
    python3 deploy/test_journal_audit.py -v Classification   # one class
    python3 deploy/test_journal_audit.py --regen             # rewrite the synthetic fixtures (deterministic)
    python3 deploy/test_journal_audit.py --regen-engine      # rewrite the bt.engine fixture (needs pandas, pyarrow
                                                             # and the price cache trading/data; read-only use)

Fixtures: deploy/fixtures/journal_*.csv, small synthetic journals with a known ground truth. The ground truth
of every number that is asserted is recomputed here from the CSV with separate, simple code, or is written by
hand next to the assertion, or comes from bt/engine.py (journal_engine_*.csv).
Nothing here touches the network, exchange keys, or files outside a temporary directory.
"""
import ast
import contextlib
import csv
import gzip
import importlib.util
import io
import itertools
import json
import math
import os
import random
import shutil
import stat
import subprocess
import sys
import tempfile
import threading
import unittest
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
FIX = os.path.join(HERE, "fixtures")
TOOL = os.path.join(HERE, "journal_audit.py")
_spec = importlib.util.spec_from_file_location("journal_audit", TOOL)
ja = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(ja)

T0 = 1785715200          # 2026-08-03 00:00:00 UTC


def fx(name):
    return os.path.join(FIX, name)


# =================================================================================== fixture generators
TRADE_HEAD = ["ts_open_utc", "ts_close_utc", "symbol", "side", "qty", "entry_price", "exit_price", "fee_usd",
              "funding_usd", "pnl_usd_net", "exit_reason", "order_type_entry", "order_type_exit", "leverage",
              "strategy_tag"]
FILL_HEAD = ["ts_utc", "symbol", "side", "position_side", "qty", "price", "fee", "fee_asset", "realized_pnl",
             "order_type", "maker_taker", "order_id_hash"]


def _iso(t):
    import datetime as _dt
    return _dt.datetime.fromtimestamp(t, _dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def gen_trades(seed, n, mean_bps, sd_bps, funding):
    """n round trips of 1000 USD notional. The gross return of a trade is normal noise with standard deviation
    sd_bps, re-centred so that the sample mean is exactly mean_bps. Fees: 5 bps per side."""
    rng = random.Random(seed)
    rets = [rng.gauss(0.0, sd_bps) for _ in range(n)]
    m = sum(rets) / n
    rets = [r - m + mean_bps for r in rets]
    t, rows = float(T0), []
    for i in range(n):
        t += rng.expovariate(1.0 / (5.2 * 3600))
        hold = rng.uniform(4 * 60, 150 * 60)
        sym, px0 = rng.choice([("BTC-USDT", 80000.0)] * 3 + [("ETH-USDT", 3000.0)] * 2 + [("SOL-USDT", 150.0)])
        entry = round(px0 * (1 + rng.uniform(-0.05, 0.05)), 2)
        side = rng.choice(["long", "short"])
        d = 1 if side == "long" else -1
        exit_ = round(entry * (1 + d * rets[i] / 1e4), 6)
        qty = round(1000.0 / entry, 6)
        gross = d * qty * (exit_ - entry)
        fee = round(qty * (entry + exit_) * 0.0005, 6)
        fund = round(-0.004 * hold / 3600.0, 6) if funding else 0.0
        net = round(gross - fee + fund, 6)
        win = rets[i] > 0
        rows.append([_iso(int(t)), _iso(int(t + hold)), sym, side, "%.6f" % qty, "%.2f" % entry, "%.6f" % exit_,
                     "%.6f" % fee, "%.6f" % fund, "%.6f" % net, "tp" if win else "stop", "market",
                     "limit" if win else "market", "10", "zhao-v1" if i < n // 2 else "zhao-v2"])
    return TRADE_HEAD, rows


HEDGE_FLIP = [
    # BTC, hedge mode. LONG: two buys (average 79500), partial close +5, final close -7.5 -> gross -2.5
    ["2026-11-01T10:00:00Z", "BTC-USDT", "buy", "LONG", "0.010", "80000", "0.40", "USDT", "0", "market", "taker", "a1"],
    ["2026-11-01T10:05:00Z", "BTC-USDT", "buy", "LONG", "0.010", "79000", "0.395", "USDT", "0", "limit", "maker", "a2"],
    ["2026-11-01T11:00:00Z", "BTC-USDT", "sell", "LONG", "0.005", "80500", "0.20125", "USDT", "5", "market", "taker", "a3"],
    ["2026-11-01T12:00:00Z", "BTC-USDT", "sell", "LONG", "0.015", "79000", "0.5925", "USDT", "-7.5", "market", "taker", "a4"],
    # BTC SHORT at the same time: gross +10
    ["2026-11-01T10:30:00Z", "BTC-USDT", "sell", "SHORT", "0.020", "80200", "0.802", "USDT", "0", "market", "taker", "b1"],
    ["2026-11-01T13:00:00Z", "BTC-USDT", "buy", "SHORT", "0.020", "79700", "0.797", "USDT", "10", "market", "taker", "b2"],
    # ETH, one-way mode: long 1.0, then a sell of 2.5 = close 1.0 (+30) and FLIP to short 1.5,
    # then a partial close of 1.0 (+20); short 0.5 stays open at the end of the journal
    ["2026-11-02T09:00:00Z", "ETH-USDT", "buy", "BOTH", "1.0", "3000", "1.5", "USDT", "0", "market", "taker", "c1"],
    ["2026-11-02T10:00:00Z", "ETH-USDT", "sell", "BOTH", "2.5", "3030", "3.7875", "USDT", "30", "market", "taker", "c2"],
    ["2026-11-02T11:00:00Z", "ETH-USDT", "buy", "BOTH", "1.0", "3010", "1.505", "USDT", "20", "market", "taker", "c3"],
    # SOL: a close of a LONG that was opened before the journal starts -> orphan, never a trade
    ["2026-11-02T12:00:00Z", "SOL-USDT", "sell", "LONG", "3", "150", "0.225", "USDT", "-4", "market", "taker", "d1"],
]
FEE_ASSETS = [
    # BTC: entry fee paid in BTC (0.000004 BTC * 80000 = 0.32 USD), exit fee in USDT. gross +10, fees 0.725
    ["2026-11-03T10:00:00Z", "BTCUSDT", "buy", "", "0.01", "80000", "0.000004", "BTC", "", "market", "taker", "f1"],
    ["2026-11-03T11:00:00Z", "BTCUSDT", "sell", "", "0.01", "81000", "0.405", "USDT", "", "market", "taker", "f2"],
    # ETH: entry fee paid in BNB (cannot be converted from this file), exit fee in USDT. gross -10
    ["2026-11-03T12:00:00Z", "ETHUSDT", "buy", "", "1", "3000", "0.002", "BNB", "", "market", "taker", "f3"],
    ["2026-11-03T13:00:00Z", "ETHUSDT", "sell", "", "1", "2990", "1.495", "USDT", "", "market", "taker", "f4"],
    # SOL: fees in USDC (taken 1:1). gross +10, fees 1.505
    ["2026-11-03T14:00:00Z", "SOLUSDT", "buy", "", "10", "150", "0.75", "USDC", "", "limit", "maker", "f5"],
    ["2026-11-03T15:00:00Z", "SOLUSDT", "sell", "", "10", "151", "0.755", "USDC", "", "limit", "maker", "f6"],
]
# three round trips, written with three kinds of timestamps (UTC instants below)
TS_FILLS = [
    (1793707500, "BTCUSDT", "buy", "0.01", "80000", "0.4"),      # 2026-11-03 12:05:00 UTC
    (1793712930, "BTCUSDT", "sell", "0.01", "80400", "0.402"),   # 2026-11-03 13:35:30 UTC
    (1793745000, "ETHUSDT", "sell", "1", "3000", "1.5"),         # 2026-11-03 22:30:00 UTC
    (1793754600, "ETHUSDT", "buy", "1", "3012", "1.506"),        # 2026-11-04 01:10:00 UTC
    (1793862000, "SOLUSDT", "buy", "10", "150", "0.75"),         # 2026-11-05 07:00:00 UTC
    (1793864700, "SOLUSDT", "sell", "10", "151.2", "0.756"),     # 2026-11-05 07:45:00 UTC
]
# BingX swap positionHistory, field names as in the API (values synthetic and self-consistent:
# netProfit = realisedProfit + positionCommission + totalFunding)
BINGX_POS_HEAD = ["positionId", "symbol", "isolated", "positionSide", "openTime", "updateTime", "avgPrice",
                  "avgClosePrice", "realisedProfit", "netProfit", "positionAmt", "closePositionAmt", "leverage",
                  "closeAllPositions", "positionCommission", "totalFunding"]
BINGX_POS = [
    ["1900000000000000001", "LTC-USDT", "false", "LONG", "1793707500000", "1793880300000", "95.18", "129.48",
     "102.9", "99.6416", "3.0", "3.0", "6", "true", "-0.33699", "-2.92141"],
    ["1900000000000000002", "BTC-USDT", "true", "SHORT", "1793900000000", "1793903600000", "80000", "80400",
     "-4.0", "-4.8020", "0.01", "0.01", "10", "true", "-0.802", "0"],
]
# BingX swap fills, field names of allFillOrders / fillHistory (commission negative = paid, time with +0800)
BINGX_FILL_HEAD = ["volume", "price", "amount", "commission", "currency", "orderId", "tradeId", "filledTime",
                   "side", "positionSide", "role", "realisedPNL", "symbol"]
BINGX_FILL = [
    ["0.01", "80000", "800.0", "-0.4", "USDT", "1900000000000000101", "9001",
     "2026-11-03T20:05:00.000+0800", "BUY", "LONG", "taker", "0", "BTC-USDT"],
    ["0.01", "80400", "804.0", "-0.402", "USDT", "1900000000000000102", "9002",
     "2026-11-03T21:35:30.000+0800", "SELL", "LONG", "taker", "4.0", "BTC-USDT"],
    ["0.01", "80400", "804.0", "-0.402", "USDT", "1900000000000000102", "9002",
     "2026-11-03T21:35:30.000+0800", "SELL", "LONG", "taker", "4.0", "BTC-USDT"],          # duplicate row
]
# Bitunix futures get_history_trades, field names as in the API docs. HEDGE mode has no position-side
# column: it follows from side + reduceOnly.
BITUNIX_TRADE_HEAD = ["tradeId", "orderId", "symbol", "qty", "positionMode", "marginMode", "leverage", "price",
                      "side", "orderType", "effect", "clientId", "reduceOnly", "status", "fee", "realizedPNL",
                      "ctime", "roleType"]
BITUNIX_TRADE = [
    ["7001", "5001", "BTCUSDT", "0.01", "HEDGE", "CROSS", "20", "80000", "BUY", "MARKET", "GTC", "", "false",
     "FILLED", "0.48", "0", "1793707500000", "TAKER"],
    ["7002", "5002", "BTCUSDT", "0.02", "HEDGE", "CROSS", "20", "80100", "SELL", "MARKET", "GTC", "", "false",
     "FILLED", "0.9612", "0", "1793708000000", "TAKER"],
    ["7003", "5003", "BTCUSDT", "0.01", "HEDGE", "CROSS", "20", "80300", "SELL", "LIMIT", "POST_ONLY", "", "true",
     "FILLED", "0.1606", "3", "1793710000000", "MAKER"],
    ["7004", "5004", "BTCUSDT", "0.02", "HEDGE", "CROSS", "20", "80000", "BUY", "MARKET", "GTC", "", "true",
     "FILLED", "0.96", "2", "1793712000000", "TAKER"],
]
BITUNIX_POS_HEAD = ["positionId", "symbol", "maxQty", "entryPrice", "closePrice", "liqQty", "side", "marginMode",
                    "positionMode", "leverage", "fee", "funding", "realizedPNL", "liqPrice", "ctime", "mtime"]
BITUNIX_POS = [
    ["880001", "ETHUSDT", "2", "3000", "3015", "0", "LONG", "ISOLATION", "ONE_WAY", "10", "7.218", "-0.5", "30",
     "2700", "1793707500000", "1793715000000"],
    ["880002", "ETHUSDT", "1", "3010", "3020", "0", "SHORT", "ISOLATION", "ONE_WAY", "10", "3.618", "0.2", "-10",
     "3300", "1793720000000", "1793723600000"],
]


def _write_csv(name, head, rows):
    with io.open(fx(name), "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(head)
        w.writerows(rows)


def regen():
    if not os.path.isdir(FIX):
        os.makedirs(FIX)
    _write_csv("journal_trades_noise.csv", *gen_trades(11, 300, 0.0, 40.0, True))
    _write_csv("journal_trades_costs_killed.csv", *gen_trades(12, 300, 6.0, 30.0, False))
    _write_csv("journal_trades_negative_edge.csv", *gen_trades(13, 300, -7.0, 30.0, False))
    _write_csv("journal_fills_hedge_flip.csv", FILL_HEAD, HEDGE_FLIP)
    _write_csv("journal_fills_fee_assets.csv", FILL_HEAD, FEE_ASSETS)
    head = ["time", "symbol", "side", "qty", "price", "fee"]
    _write_csv("journal_ts_ms.csv", head, [[str(t * 1000)] + list(r) for (t, *r) in TS_FILLS])
    _write_csv("journal_ts_s.csv", head, [[str(t)] + list(r) for (t, *r) in TS_FILLS])
    import datetime as _dt
    local = [[_dt.datetime.fromtimestamp(t + 7200, _dt.timezone.utc).strftime("%Y-%m-%d %H:%M:%S")] + list(r)
             for (t, *r) in TS_FILLS]                          # wall clock of UTC+2 (Chisinau in winter), no offset
    _write_csv("journal_ts_local.csv", head, local)
    _write_csv("journal_empty.csv", TRADE_HEAD, [])
    _write_csv("journal_one_trade.csv", TRADE_HEAD, [
        ["2026-11-03T12:05:00Z", "2026-11-03T13:35:30Z", "BTC-USDT", "long", "0.01", "80000", "79600", "0.798",
         "-0.05", "-4.848", "stop", "market", "market", "10", "zhao-v1"]])
    _write_csv("journal_bingx_position_history.csv", BINGX_POS_HEAD, BINGX_POS)
    _write_csv("journal_bingx_fills.csv", BINGX_FILL_HEAD, BINGX_FILL)
    _write_csv("journal_bitunix_history_trades.csv", BITUNIX_TRADE_HEAD, BITUNIX_TRADE)
    _write_csv("journal_bitunix_history_positions.csv", BITUNIX_POS_HEAD, BITUNIX_POS)
    print("fixtures written to %s" % FIX)


# ----- bt.engine fixture: real engine trades turned into fills, with the engine's own totals as ground truth
ENGINE_SYMBOLS = ("BTCUSDT", "ETHUSDT", "SOLUSDT")
ENGINE_PERIOD = ("2026-03-01", "2026-09-01")
ENGINE_NOTIONAL = 1000.0


def engine_available():
    try:
        import pandas  # noqa: F401
        import pyarrow  # noqa: F401
    except Exception:
        return False
    root = os.path.dirname(HERE)
    return all(os.path.isfile(os.path.join(root, "data", "klines", "5m", s + ".parquet")) for s in ENGINE_SYMBOLS)


def engine_fills():
    """Run strategies/mean_reversion.py::wick_reject (market entries) through bt/engine.py three times: with the
    base costs, with zero fees, and with maker fees on both sides (slippage unchanged, so the trades are the same).
    Returns (fill rows, expected dict). The expected numbers come from the engine's own ret_pct column."""
    root = os.path.dirname(HERE)
    if root not in sys.path:
        sys.path.insert(0, root)
    from bt.data import load
    from bt.engine import Costs, simulate
    from strategies.mean_reversion import wick_reject
    base = Costs()
    variants = {"base": base, "zero": Costs(taker=0.0, maker=0.0, slippage=base.slippage),
                "maker": Costs(taker=base.maker, maker=base.maker, slippage=base.slippage)}
    rows, exp = [], {"trades": 0, "net_usd": 0.0, "net_zero_fee_usd": 0.0, "net_maker_fee_usd": 0.0, "wins": 0,
                     "turnover_usd": 0.0, "taker_turnover_usd": 0.0}
    for sym in ENGINE_SYMBOLS:
        df = load(sym, "15m", start=ENGINE_PERIOD[0], end=ENGINE_PERIOD[1])
        sig = wick_reject(df, lim=-1)
        tr = {k: simulate(df, sig, c, wick_reject.MAX_HOLD, wick_reject.LIMIT_TTL, sym) for k, c in variants.items()}
        assert len(tr["base"]) == len(tr["zero"]) == len(tr["maker"])
        for i in range(len(tr["base"])):
            b = tr["base"].iloc[i]
            entry, exit_, d = float(b["entry"]), float(b["exit"]), int(b["dir"])
            assert entry == float(tr["zero"].iloc[i]["entry"]) and exit_ == float(tr["maker"].iloc[i]["exit"])
            qty = ENGINE_NOTIONAL / entry
            target = (b["reason"] == "target")
            fee_in = qty * entry * base.taker
            fee_out = qty * exit_ * (base.maker if target else base.taker)
            t_in, t_out = int(b["t_entry"].timestamp()), int(b["t_exit"].timestamp())
            n = exp["trades"]
            rows.append([t_in, 2 * n, sym, "buy" if d > 0 else "sell", repr(qty), repr(entry), repr(fee_in),
                         "USDT", "market", "taker"])
            rows.append([t_out, 2 * n + 1, sym, "sell" if d > 0 else "buy", repr(qty), repr(exit_), repr(fee_out),
                         "USDT", "limit" if target else "market", "maker" if target else "taker"])
            exp["trades"] += 1
            exp["net_usd"] += qty * entry * float(b["ret_pct"]) / 100.0
            exp["net_zero_fee_usd"] += qty * entry * float(tr["zero"].iloc[i]["ret_pct"]) / 100.0
            exp["net_maker_fee_usd"] += qty * entry * float(tr["maker"].iloc[i]["ret_pct"]) / 100.0
            exp["wins"] += 1 if float(b["ret_pct"]) > 0 else 0
            exp["turnover_usd"] += qty * (entry + exit_)
            exp["taker_turnover_usd"] += qty * entry + (0.0 if target else qty * exit_)
    rows.sort(key=lambda r: (r[0], r[1]))
    out = [[_iso(r[0])] + r[2:] for r in rows]
    exp["fees_usd"] = exp["net_zero_fee_usd"] - exp["net_usd"]
    return out, exp


ENGINE_HEAD = ["ts_utc", "symbol", "side", "qty", "price", "fee", "fee_asset", "order_type", "maker_taker"]


def regen_engine():
    if not engine_available():
        sys.exit("pandas / pyarrow / trading/data are not available here: the engine fixture was not rewritten")
    rows, exp = engine_fills()
    _write_csv("journal_engine_fills.csv", ENGINE_HEAD, rows)
    _write_csv("journal_engine_expected.csv", ["key", "value"], [[k, repr(v)] for k, v in sorted(exp.items())])
    print("engine fixture: %d trades, engine net %.4f, zero-fee net %.4f" % (exp["trades"], exp["net_usd"],
                                                                         exp["net_zero_fee_usd"]))


# =================================================================================== helpers
def audit(path, *extra):
    """Run the tool in-process (extra = more journal files and options).
    -> (exit code, result dict or None, markdown, stderr)."""
    tmp = tempfile.mkdtemp(prefix="ja_test_")
    try:
        out_json, out_md = os.path.join(tmp, "r.json"), os.path.join(tmp, "r.md")
        so, se = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(so), contextlib.redirect_stderr(se):
            rc = ja.main([path, "--out-json", out_json, "--out-md", out_md, "--quiet"] + list(extra))
        res = md = None
        if os.path.isfile(out_json):
            with io.open(out_json, encoding="utf-8") as f:
                res = json.load(f)
            with io.open(out_md, encoding="utf-8") as f:
                md = f.read()
        return rc, res, md, se.getvalue()
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def read_text(path):
    with io.open(path, encoding="utf-8") as f:
        return f.read()


def read_bytes(path):
    with open(path, "rb") as f:
        return f.read()


def truth_trades(name):
    """Independent recomputation from a canonical trades fixture."""
    g = f = fu = net = turn = notional = 0.0
    wins = n = 0
    with io.open(fx(name), encoding="utf-8") as fh:
        for r in csv.DictReader(fh):
            d = 1 if r["side"] == "long" else -1
            q, e, x = float(r["qty"]), float(r["entry_price"]), float(r["exit_price"])
            g += d * q * (x - e)
            f += float(r["fee_usd"])
            fu += float(r["funding_usd"])
            net += float(r["pnl_usd_net"])
            turn += q * (e + x)
            notional += q * e
            wins += 1 if float(r["pnl_usd_net"]) > 0 else 0
            n += 1
    return {"n": n, "gross": g, "fees": f, "funding": fu, "net": net, "turnover": turn, "notional": notional,
            "wins": wins}


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="ja_test_")
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def write(self, name, text, mode="w"):
        p = os.path.join(self.tmp, name)
        if "b" in mode:
            with open(p, mode) as f:
                f.write(text)
        else:
            with io.open(p, mode, encoding="utf-8", newline="") as f:
                f.write(text)
        return p

    def ok(self, path, *extra):
        rc, res, md, err = audit(path, *extra)
        self.assertEqual(rc, 0, err)
        self.assertIsNotNone(res, err)
        self.assertLessEqual(len(md.splitlines()), ja.MAX_MD_LINES)
        return res, md

    def near(self, a, b, tol=1e-6):
        self.assertIsNotNone(a)
        self.assertLessEqual(abs(a - b), tol * max(1.0, abs(b)), "%r != %r" % (a, b))


# =================================================================================== classification fixtures
class Classification(Base):
    def check_numbers(self, name, res):
        t, S = truth_trades(name), res["summary"]
        self.assertEqual(S["trades"], t["n"])
        # the journal's own net is rounded to 1e-6 per trade, so sums agree with the price-based truth to 1e-3
        self.near(S["gross_usd"], t["gross"], 1e-3)
        self.near(S["fees_usd"], t["fees"])
        self.near(S["funding_usd"], t["funding"])
        self.near(S["net_usd"], t["net"])
        self.near(S["costs_usd"], t["gross"] - t["net"], 1e-3)
        self.near(S["turnover_usd"], t["turnover"])
        self.near(S["fee_bps_per_side"], 1e4 * t["fees"] / t["turnover"])
        self.near(S["win_rate_pct"], 100.0 * t["wins"] / t["n"])
        self.near(S["expectancy_usd"], t["net"] / t["n"])
        self.near(S["expectancy_bps_of_notional"], 1e4 * t["net"] / t["notional"])
        self.near(S["gross_edge_bps_of_notional"], 1e4 * t["gross"] / t["notional"], 1e-3)
        self.near(S["round_trip_cost_bps"], 1e4 * (t["gross"] - t["net"]) / t["notional"], 1e-3)
        self.near(S["breakeven_win_rate_pct"], 100.0 / (1.0 + S["payoff_ratio"]))
        W = res["what_if"]
        self.near(W["zero_fees_net_usd"], t["net"] + t["fees"])
        self.near(W["maker_fees_net_usd"], t["net"] + t["fees"] - t["turnover"] * 2.0 / 1e4)
        self.assertEqual(res["reconciliation"]["status"], "OK")
        return t, S

    def test_pure_noise_with_fees_is_no_edge(self):
        res, md = self.ok(fx("journal_trades_noise.csv"))
        t, S = self.check_numbers("journal_trades_noise.csv", res)
        C = res["classification"]
        self.assertEqual(C["label"], "NO-EDGE", C)
        self.assertLess(abs(C["t_gross_per_trade"]), 2.0)
        self.assertLess(abs(t["gross"]), 1.0)                    # the fixture is centred on zero
        self.assertLess(S["net_usd"], -290)                      # 300 trades x about 1 USD of fees
        self.near(S["fee_bps_per_side"], 5.0, 1e-3)
        self.assertGreater(S["costs_pct_of_net_loss"], 99.0)     # the whole loss is costs
        self.assertLess(S["costs_pct_of_net_loss"], 101.0)
        self.assertLess(S["funding_usd"], 0)
        self.assertIn("Вердикт: NO-EDGE", md)
        self.assertIn("уплачен", md)
        self.near(S["taker_share_pct"], 100.0 * (1 - 0.5 * S["gross_win_rate_pct"] / 100.0), 0.02)

    def test_positive_gross_edge_killed_by_fees(self):
        res, md = self.ok(fx("journal_trades_costs_killed.csv"))
        t, S = self.check_numbers("journal_trades_costs_killed.csv", res)
        C = res["classification"]
        self.assertEqual(C["label"], "COSTS-KILLED", C)
        self.assertGreaterEqual(C["t_gross_per_trade"], 2.0)
        self.assertGreater(S["gross_usd"], 150)                  # 300 x 1000 USD x 6 bps = 180
        self.assertLess(S["net_usd"], -100)
        self.assertGreater(S["costs_pct_of_net_loss"], 100.0)
        self.near(S["gross_edge_bps_of_notional"], 6.0, 0.01)
        self.near(S["round_trip_cost_bps"], 10.0, 0.01)
        self.assertGreater(res["what_if"]["zero_fees_net_usd"], 0)
        self.assertGreater(res["what_if"]["maker_fees_net_usd"], 0)      # 6 bps edge > 4 bps maker round trip

    def test_negative_gross_edge(self):
        res, md = self.ok(fx("journal_trades_negative_edge.csv"))
        t, S = self.check_numbers("journal_trades_negative_edge.csv", res)
        C = res["classification"]
        self.assertEqual(C["label"], "NEGATIVE-EDGE", C)
        self.assertLessEqual(C["t_gross_per_trade"], -2.0)
        self.assertLess(S["gross_usd"], -150)
        self.assertLess(res["what_if"]["zero_fees_net_usd"], 0)          # still a loss with no fees at all
        self.assertLess(S["costs_pct_of_net_loss"], 100.0)

    def test_half_the_trades_what_if(self):
        res, _ = self.ok(fx("journal_trades_noise.csv"))
        H, S = res["what_if"]["half_trades"], res["summary"]
        self.assertEqual((H["draws"], H["trades_in_half"]), (200, 150))
        self.assertLess(abs(H["median_net_usd"] - S["net_usd"] / 2.0), 0.1 * abs(S["net_usd"]))
        self.assertLess(H["p05_net_usd"], H["median_net_usd"])
        self.assertLess(H["median_net_usd"], H["p95_net_usd"])
        self.assertEqual(H["share_of_draws_positive_pct"], 0.0)
        again, _ = self.ok(fx("journal_trades_noise.csv"))
        self.assertEqual(again["what_if"], res["what_if"])               # same seed, same answer

    def test_tables_and_flags(self):
        res, md = self.ok(fx("journal_trades_noise.csv"))
        T = res["tables"]
        self.assertEqual(sum(r["n"] for r in T["symbol"]), 300)
        self.assertEqual(sum(r["n"] for r in T["hour_utc"]), 300)
        self.assertEqual(sum(r["n"] for r in T["weekday"]), 300)
        self.assertEqual([r["key"] for r in T["side"]], ["long", "short"])
        self.assertEqual(set(r["key"] for r in T["strategy_tag"]), {"zhao-v1", "zhao-v2"})
        self.assertEqual(set(r["key"] for r in T["exit_reason"]), {"tp", "stop"})
        for name in T:
            for r in T[name]:
                self.assertEqual(r["too_few"], r["n"] < 30, (name, r))
        self.near(sum(r["net_usd"] for r in T["month"]), res["summary"]["net_usd"])
        self.assertTrue(any(r["too_few"] for r in T["hour_utc"]))
        self.assertIn("(мало)", md)
        sub = res["subsets"]
        self.assertGreater(sub["subsets_tested"], 5)
        self.assertGreater(sub["bonferroni_t"], 2.5)
        self.assertIn("поправкой на число сравнений", md)

    def test_rule_thresholds(self):
        g = [1.0, -1.0] * 20
        self.assertEqual(ja.classify(29, g[:29], 0.0, -5.0, 29, 0.1, 5.0)["label"], "INSUFFICIENT-DATA")
        self.assertEqual(ja.classify(40, g[:10], 0.0, -5.0, 10, 0.1, 5.0)["label"], "INSUFFICIENT-DATA")
        self.assertEqual(ja.classify(40, g, 0.0, -5.0, 40, None, 5.0)["label"], "INSUFFICIENT-DATA")
        self.assertEqual(ja.classify(40, g, -9.0, -15.0, 40, -2.0, 6.0)["label"], "NEGATIVE-EDGE")
        self.assertEqual(ja.classify(40, g, -9.0, None, 0, -2.0, None)["label"], "NEGATIVE-EDGE")
        self.assertEqual(ja.classify(40, g, -9.0, -15.0, 40, -1.99, 6.0)["label"], "NO-EDGE")
        self.assertEqual(ja.classify(40, g, 9.0, -1.0, 40, 1.99, 10.0)["label"], "NO-EDGE")
        self.assertEqual(ja.classify(40, g, 9.0, None, 0, 1.0, None)["label"], "NO-EDGE")
        self.assertEqual(ja.classify(40, g, 9.0, -1.0, 40, 2.0, 10.0)["label"], "COSTS-KILLED")
        self.assertEqual(ja.classify(40, g, 9.0, None, 0, 2.5, None)["label"], "INSUFFICIENT-DATA")
        self.assertEqual(ja.classify(40, g, 9.0, 0.0, 40, 2.5, 9.0)["label"], "NET-POSITIVE")
        self.assertEqual(ja.classify(40, g, 9.0, 3.0, 40, 0.5, 6.0)["label"], "NET-POSITIVE")
        self.assertEqual((ja.MIN_TRADES, ja.T_SIG), (30, 2.0))


# =================================================================================== fills -> round trips
class Fills(Base):
    def test_hedge_partial_closes_flip_open_position_orphan(self):
        res, md = self.ok(fx("journal_fills_hedge_flip.csv"), "--export-dir", os.path.join(self.tmp, "exp"))
        S = res["summary"]
        self.assertEqual(res["input"]["kind"], "fills")
        self.assertEqual(S["trades"], 3)
        self.near(S["gross_usd"], -2.5 + 10.0 + 30.0)
        self.near(S["fees_usd"], 1.58875 + 1.599 + (1.5 + 3.7875 * 1.0 / 2.5))
        self.near(S["net_usd"], 37.5 - 6.20275)
        self.assertIsNone(S["funding_usd"])                                # fills carry no funding: not zero
        self.near(S["turnover_usd"], (1590 + 1587.5) + (1604 + 1594) + (3000 + 3030))
        self.near(S["taker_share_pct"], 100.0 * (1 - 790.0 / 12405.5))
        self.assertEqual(S["taker_share_source"], "maker/taker column")
        with io.open(os.path.join(self.tmp, "exp", "trades.csv"), encoding="utf-8") as f:
            trips = list(csv.DictReader(f))
        by = {(t["symbol"], t["side"]): t for t in trips}
        long_btc = by[("BTCUSDT", "long")]
        self.near(float(long_btc["qty"]), 0.02)
        self.near(float(long_btc["entry_price"]), 79500.0)                 # average cost of the two buys
        self.near(float(long_btc["exit_price"]), 1587.5 / 0.02)
        self.near(float(long_btc["pnl_usd_gross"]), -2.5)
        self.near(float(long_btc["pnl_usd_net"]), -2.5 - 1.58875)
        self.assertEqual((long_btc["ts_open_utc"], long_btc["ts_close_utc"]),
                         ("2026-11-01T10:00:00Z", "2026-11-01T12:00:00Z"))
        self.near(float(by[("BTCUSDT", "short")]["pnl_usd_gross"]), 10.0)
        eth = by[("ETHUSDT", "long")]                                      # closed by the flip
        self.near(float(eth["pnl_usd_gross"]), 30.0)
        self.near(float(eth["fee_usd"]), 1.5 + 1.515)                      # 1.0 / 2.5 of the flipping fill's fee
        op = res["open_positions"]
        self.assertEqual(len(op), 1)
        self.assertEqual((op[0]["symbol"], op[0]["side"]), ("ETHUSDT", "short"))
        self.near(op[0]["qty"], 0.5)
        self.near(op[0]["avg_entry"], 3030.0)
        self.near(op[0]["realized_gross_so_far"], 20.0)
        self.assertIsNone(op[0]["unrealized"])
        self.assertEqual(res["orphans"]["count"], 1)
        self.near(res["orphans"]["qty_by_symbol"]["SOLUSDT"], 3.0)
        self.near(res["orphans"]["reported_pnl_usd"], -4.0)
        self.assertEqual(res["reconciliation"]["status"], "OK")            # exchange realized PnL = our gross
        self.assertEqual(res["reconciliation"]["column_meaning"], "gross (before fees)")
        self.assertEqual(res["classification"]["label"], "INSUFFICIENT-DATA")
        self.assertIn("Не закрыто на конец журнала: 1", md)
        self.assertIn("Закрытий без открытия", md)

    def test_export_is_whitelisted_and_order_ids_are_hashed(self):
        src = self.write("raw.csv", "ts_utc,symbol,side,qty,price,fee,orderId,uid,apiNote\n"
                         "2026-11-03T10:00:00Z,BTCUSDT,buy,0.01,80000,0.4,1900000000000000777,ACC-554433,secretnote\n"
                         "2026-11-03T11:00:00Z,BTCUSDT,sell,0.01,80100,0.4,1900000000000000778,ACC-554433,secretnote\n")
        exp = os.path.join(self.tmp, "exp")
        res, md = self.ok(src, "--export-dir", exp)
        blob = "".join(read_text(os.path.join(exp, n)) for n in ("fills.csv", "trades.csv"))
        blob += md + json.dumps(res)
        for leak in ("1900000000000000777", "1900000000000000778", "ACC-554433", "secretnote"):
            self.assertNotIn(leak, blob)
        with io.open(os.path.join(exp, "fills.csv"), encoding="utf-8") as f:
            rows = list(csv.DictReader(f))
        self.assertEqual(list(rows[0].keys()), FILL_HEAD)
        self.assertRegex(rows[0]["order_id_hash"], r"^[0-9a-f]{12}$")
        self.assertNotEqual(rows[0]["order_id_hash"], rows[1]["order_id_hash"])
        # the journal already lies in the export folder (written there by deploy/zhao_fetch_history.py):
        # fills.csv is the input and stays byte for byte, trades.csv is written next to it
        before = read_bytes(os.path.join(exp, "fills.csv"))
        os.unlink(os.path.join(exp, "trades.csv"))
        rc, again, _, err = audit(os.path.join(exp, "fills.csv"), "--export-dir", exp)
        self.assertEqual(rc, 0, err)
        self.assertIn("kept", err)
        self.assertEqual(read_bytes(os.path.join(exp, "fills.csv")), before)
        self.assertTrue(os.path.isfile(os.path.join(exp, "trades.csv")))
        self.near(again["summary"]["net_usd"], res["summary"]["net_usd"])               # the export reads back
        rc, _, _, err = audit(os.path.join(exp, "fills.csv"), "--out-md", os.path.join(exp, "fills.csv"))
        self.assertEqual(rc, 2)                                                         # a report over its input: no
        self.assertIn("Refusing to overwrite", err)
        self.assertEqual(read_bytes(os.path.join(exp, "fills.csv")), before)

    def test_fees_in_other_assets(self):
        res, md = self.ok(fx("journal_fills_fee_assets.csv"))
        S = res["summary"]
        self.assertEqual(S["trades"], 3)
        self.near(S["gross_usd"], 10.0)
        self.near(S["fees_usd"], (0.000004 * 80000 + 0.405) + 1.495 + (0.75 + 0.755))   # BNB part not included
        self.near(S["fees_other_assets"]["BNB"], 0.002)
        self.assertEqual(S["fees_incomplete_trades"], 1)
        self.assertIn("0,002000 BNB", md)
        self.assertIn("не пересчитана в доллары", md)
        self.assertTrue(any("USDC" in n for n in res["input"]["notes"]))
        res2, md2 = self.ok(fx("journal_fills_fee_assets.csv"), "--fee-asset-price", "BNB=650")
        self.near(res2["summary"]["fees_usd"], S["fees_usd"] + 0.002 * 650)
        self.assertIsNone(res2["summary"]["fees_other_assets"])
        self.assertEqual(res2["summary"]["fees_incomplete_trades"], 0)
        self.near(res2["summary"]["net_usd"], 10.0 - res2["summary"]["fees_usd"])

    def test_one_way_flip_and_scale_in(self):
        p = self.write("f.csv", "ts,symbol,side,qty,price,fee\n"
                       "1793707500,XUSDT,buy,2,100,0\n1793707600,XUSDT,buy,2,110,0\n"       # long 4 @ 105
                       "1793707700,XUSDT,sell,6,108,0\n"                                      # +12, flip to short 2 @ 108
                       "1793707800,XUSDT,buy,2,100,0\n")                                      # +16
        res, _ = self.ok(p)
        self.assertEqual(res["summary"]["trades"], 2)
        self.near(res["summary"]["gross_usd"], 28.0)
        self.assertEqual(res["open_positions"], [])
        self.assertEqual([r["n"] for r in res["tables"]["side"]], [1, 1])

    def test_newest_first_export_and_same_second_fills(self):
        rows = ["1793707500,XUSDT,buy,1,100,0.05", "1793707500,XUSDT,sell,1,101,0.05",   # in and out in one second
                "1793707600,XUSDT,sell,1,101,0.05", "1793707700,XUSDT,buy,1,99,0.05"]
        up = self.write("up.csv", "ts,symbol,side,qty,price,fee\n" + "\n".join(rows) + "\n")
        down = self.write("down.csv", "ts,symbol,side,qty,price,fee\n" + "\n".join(reversed(rows)) + "\n")
        a, _ = self.ok(up)
        b, _ = self.ok(down)
        self.assertEqual(a["summary"]["trades"], 2)
        self.near(a["summary"]["gross_usd"], 3.0)
        self.assertEqual(a["summary"]["gross_usd"], b["summary"]["gross_usd"])
        self.assertEqual([r["n"] for r in a["tables"]["side"]], [r["n"] for r in b["tables"]["side"]])

    def test_funding_file_is_allocated_to_open_round_trips(self):
        fund = self.write("funding.csv", "time,symbol,incomeType,income\n"
                          "2026-11-01T10:40:00Z,BTC-USDT,FUNDING_FEE,-0.30\n"   # LONG and SHORT both open: split
                          "2026-11-01T12:30:00Z,BTC-USDT,FUNDING_FEE,-0.10\n"   # only the SHORT is open
                          "2026-11-01T12:30:00Z,BTC-USDT,TRADING_FEE,-9.99\n"   # not funding: ignored
                          "2026-11-03T00:00:00Z,ETH-USDT,FUNDING_FEE,-0.25\n")  # no closed round trip then
        res, md = self.ok(fx("journal_fills_hedge_flip.csv"), "--funding", fund)
        S = res["summary"]
        self.near(S["funding_usd"], -0.40)
        self.near(S["net_usd"], 37.5 - 6.20275 - 0.40)
        self.near(res["funding_unallocated_usd"], -0.25)
        self.near(S["costs_usd"], 6.20275 + 0.40)
        self.assertIn("Фандинг вне закрытых сделок", md)
        # the layout written by deploy/zhao_fetch_history.py; a per-position total dated 30 s after the close
        fund2 = self.write("funding2.csv", "ts_utc,symbol,amount,asset,type\n"
                           "2026-11-01T13:00:30Z,BTCUSDT,-0.2,USDT,funding_position_total\n"
                           "2026-11-01T10:40:00Z,BTCUSDT,-0.3,USDT,funding\n")
        res2, _ = self.ok(fx("journal_fills_hedge_flip.csv"), "--funding", fund2)
        self.near(res2["summary"]["funding_usd"], -0.5)
        self.near(res2["funding_unallocated_usd"], 0.0)
        by_side = {r["key"]: r for r in res2["tables"]["side"]}
        self.near(by_side["short"]["net_usd"], 10.0 - 1.599 - 0.15 - 0.2)        # BTC short got the late row

    def test_several_export_files_are_read_as_one_journal(self):
        lines = read_text(fx("journal_ts_s.csv")).splitlines()
        head, rows = lines[0], lines[1:]
        a = self.write("2026-11a.csv", "\n".join([head] + rows[:3]) + "\n")       # the ETH short is opened here ...
        b = self.write("2026-11b.csv", "\n".join([head] + rows[2:]) + "\n")       # ... closed here; row 2 is in both
        one, _ = self.ok(fx("journal_ts_s.csv"))
        two, md = self.ok(a, b)
        self.assertEqual(two["summary"], one["summary"])
        self.assertEqual(two["open_positions"], [])
        self.assertEqual([f["rows"] for f in two["input"]["files"]], [3, 4])
        self.assertTrue(any("пересекаются: 1" in n for n in two["input"]["notes"]), two["input"]["notes"])
        self.assertIn("2026-11a.csv, 2026-11b.csv", md)
        lines = read_text(fx("journal_trades_noise.csv")).splitlines()
        a = self.write("t1.csv", "\n".join(lines[:181]) + "\n")
        b = self.write("t2.csv", "\n".join([lines[0]] + lines[151:]) + "\n")
        one, _ = self.ok(fx("journal_trades_noise.csv"))
        two, _ = self.ok(a, b)
        self.assertEqual(two["summary"]["trades"], 300)
        self.near(two["summary"]["net_usd"], one["summary"]["net_usd"])
        self.assertEqual(two["classification"]["label"], "NO-EDGE")
        rc, _, _, err = audit(a, fx("journal_ts_s.csv"))                          # round trips + fills: refuse
        self.assertEqual(rc, 2)
        self.assertIn("Audit them separately", err)

    def test_quantity_in_contracts_is_detected_from_the_value_column(self):
        p = self.write("c.csv", "time,symbol,side,size,price,value,fee\n"
                       "1793707500,BTCUSDT,buy,10,80000,800,0.4\n"           # 10 contracts of 0.001 BTC
                       "1793707600,BTCUSDT,sell,10,80500,805,0.4\n")
        res, md = self.ok(p)
        self.near(res["summary"]["gross_usd"], 5.0)
        self.near(res["summary"]["turnover_usd"], 1605.0)
        self.assertTrue(any("умножено на 0.001" in n for n in res["input"]["notes"]), res["input"]["notes"])

    def test_realized_pnl_column_that_includes_fees(self):
        # an exchange that books "-fee" as the realized PnL of an opening fill and "PnL - fee" on the close
        p = self.write("n.csv", "ts,symbol,side,qty,price,fee,realized_pnl\n"
                       "1793707500,XUSDT,buy,1,100,0.05,-0.05\n1793707600,XUSDT,sell,1,102,0.051,1.949\n"
                       "1793707700,XUSDT,sell,2,102,0.102,-0.102\n1793707800,XUSDT,buy,2,103,0.103,-2.103\n")
        res, _ = self.ok(p)
        self.assertEqual(res["summary"]["trades"], 2)                    # the opens are not taken for orphans
        self.assertEqual(res["orphans"]["count"], 0)
        self.near(res["summary"]["gross_usd"], 0.0)
        self.near(res["summary"]["net_usd"], -0.306)
        self.assertEqual(res["reconciliation"]["status"], "OK")
        self.assertEqual(res["reconciliation"]["column_meaning"], "net (after fees)")

    def test_mismatch_with_exchange_realized_pnl_is_reported(self):
        p = self.write("m.csv", "ts,symbol,side,qty,price,fee,realized_pnl\n"
                       "1793707500,XUSDT,buy,1,100,0,0\n1793707600,XUSDT,sell,1,110,0,25\n")   # 10 by prices, 25 reported
        res, md = self.ok(p)
        self.assertEqual(res["reconciliation"]["status"], "MISMATCH")
        self.assertIn("НЕ СХОДИТСЯ", md)
        self.assertTrue(any("не сходится" in w for w in res["input"]["warnings"]))


# =================================================================================== timestamps, formats
class Timestamps(Base):
    def test_three_timestamp_formats_give_the_same_journal(self):
        ms, _ = self.ok(fx("journal_ts_ms.csv"))
        s, _ = self.ok(fx("journal_ts_s.csv"))
        loc, md = self.ok(fx("journal_ts_local.csv"), "--tz", "+02:00")
        for res in (ms, s, loc):
            S = res["summary"]
            self.assertEqual(S["trades"], 3)
            self.assertEqual((S["period_start_utc"], S["period_end_utc"]), ("2026-11-03 12:05", "2026-11-05 07:45"))
            self.near(S["gross_usd"], 4.0 - 12.0 + 12.0)
            self.near(S["holding_seconds"]["median"], 5430.0)
            self.assertEqual([r["key"] for r in res["tables"]["hour_utc"]], ["07", "12", "22"])
            self.assertEqual([r["key"] for r in res["tables"]["weekday"]], ["Вт", "Чт"])
        self.assertEqual(ms["summary"], s["summary"])
        self.assertEqual(ms["summary"], loc["summary"])
        naive, md2 = self.ok(fx("journal_ts_local.csv"))                      # without --tz: taken as UTC, and said so
        self.assertEqual(naive["summary"]["period_start_utc"], "2026-11-03 14:05")
        self.assertIn("принято за UTC", md2)
        self.assertNotIn("принято за UTC", md)

    def test_named_time_zone(self):
        try:
            ja.make_tz("Europe/Chisinau")
        except ja.InputError:
            self.skipTest("no time zone database in this Python")
        res, _ = self.ok(fx("journal_ts_local.csv"), "--tz", "Europe/Chisinau")
        self.assertEqual(res["summary"]["period_start_utc"], "2026-11-03 12:05")
        summer = ja.parse_ts("2026-07-01 12:00:00", ja.make_tz("Europe/Chisinau"))
        self.assertEqual(summer, ja.parse_ts("2026-07-01T09:00:00Z"))         # EEST = UTC+3

    def test_parse_ts_variants(self):
        want = 1793707500.0
        for text in ("1793707500", "1793707500000", "1793707500000000", "1793707500000000000", "1793707500.0",
                     "2026-11-03T12:05:00Z", "2026-11-03 12:05:00", "2026-11-03T12:05:00+00:00",
                     "2026-11-03T20:05:00.000+0800", "2026-11-03 14:05:00+02:00", "2026/11/03 12:05",
                     "03.11.2026 12:05:00", "2026-11-03T12:05:00.000Z", "2026-11-03 12:05:00 UTC"):
            self.assertEqual(ja.parse_ts(text), want, text)
        self.assertEqual(ja.parse_ts("2026-11-03 12:05:00.250"), want + 0.25)
        self.assertEqual(ja.parse_ts("2026-11-03 14:05:00", ja.make_tz("UTC+2")), want)
        self.assertEqual(ja.parse_ts("2026-11-03 07:05:00", ja.make_tz("-05:00")), want)
        self.assertEqual(ja.parse_ts("11/03/2026 12:05:00", dayfirst=False), want)
        self.assertEqual(ja.parse_ts("03/11/2026 12:05:00", dayfirst=True), want)
        self.assertEqual(ja.parse_ts("25/11/2026 12:05:00"), want + 22 * 86400)          # 25 cannot be a month
        self.assertEqual(ja.parse_ts("03-11-2026 12:05", datefmt="%d-%m-%Y %H:%M"), want)
        self.assertLess(abs(ja.parse_ts("46329.50347222222") - want), 1.0)               # Excel serial date
        for bad in ("", "soon", "03/11/2026 12:05:00", "2026-13-40 00:00:00", "12345", "999999999999999999999",
                    "1999-01-01 00:00:00", "2201-01-01", "100000000"):
            with self.assertRaises(ValueError):
                ja.parse_ts(bad)

    def test_header_time_zone_hint_and_preamble_and_semicolons(self):
        text = ("Export of futures trade history;;;;;\nUID: 99887766;;;;;\n\n"
                "Time(UTC+8);Pair;Type;Filled;Avg Price;Fee\n"
                "2026-11-03 20:05:00;BTC-USDT;Open Long;0,01;80000,0;-0,4 USDT\n"
                "2026-11-03 21:35:30;BTC-USDT;Close Long;0,01;80400,0;-0,402 USDT\n")
        p = self.write("ui.csv", text)
        res, md = self.ok(p)
        S = res["summary"]
        self.assertEqual(S["trades"], 1)
        self.assertEqual(S["period_start_utc"], "2026-11-03 12:05")           # 20:05 at UTC+8
        self.near(S["gross_usd"], 4.0)
        self.near(S["fees_usd"], 0.802)                                       # minus sign = paid, "USDT" suffix read
        self.assertEqual(res["input"]["mapping"]["side"], "Type")
        self.assertNotIn("99887766", md + json.dumps(res))                    # the preamble never reaches the report
        self.assertTrue(any("UTC+8" in n for n in res["input"]["notes"]))
        self.assertTrue(any("знаком минус" in n for n in res["input"]["notes"]))

    def test_number_parser(self):
        cases = {"1,234.56": 1234.56, "1.234,56": 1234.56, "0,0012": 0.0012, "1,234": 1234.0, "(1.5)": -1.5,
                 "−2.5": -2.5, " 7 ": 7.0, "10x": 10.0, "5%": 5.0, "1e-3": 0.001, "$12.5": 12.5, "-0.4 USDT": -0.4}
        for text, want in cases.items():
            self.assertEqual(ja.num(text), want, text)
        for text in ("", "-", "n/a", "abc", "nan", None, "BUY"):
            self.assertIsNone(ja.num(text), text)
        self.assertEqual(ja.to_number("0.000004 BTC"), (0.000004, "BTC"))

    def test_side_parser(self):
        self.assertEqual(ja.parse_fill_side("Open Long"), ("buy", "LONG", None))
        self.assertEqual(ja.parse_fill_side("Close Long"), ("sell", "LONG", True))
        self.assertEqual(ja.parse_fill_side("open short"), ("sell", "SHORT", None))
        self.assertEqual(ja.parse_fill_side("Close Short"), ("buy", "SHORT", True))
        self.assertEqual(ja.parse_fill_side("BUY")[0], "buy")
        self.assertEqual(ja.parse_fill_side("Sell/Short")[0], "sell")
        self.assertEqual(ja.parse_fill_side("LIMIT")[0], None)
        self.assertEqual([ja.parse_trade_side(x) for x in ("LONG", "short", "Buy", "SELL", "1", "-1", "?")],
                         ["long", "short", "long", "short", "long", "short", None])
        self.assertEqual(ja.norm_symbol("BTC/USDT:USDT"), "BTCUSDT")
        self.assertEqual(ja.norm_symbol("btc-usdt-swap"), "BTCUSDT")
        self.assertEqual(ja.split_symbol("1000PEPEUSDT"), ("1000PEPE", "USDT"))

    def test_gzip_and_xlsx_inputs(self):
        with io.open(fx("journal_ts_s.csv"), "rb") as f:
            raw = f.read()
        gz = os.path.join(self.tmp, "j.csv.gz")
        with gzip.open(gz, "wb") as f:
            f.write(raw)
        a, _ = self.ok(gz)
        base, _ = self.ok(fx("journal_ts_s.csv"))
        self.assertEqual(a["summary"], base["summary"])
        rows = list(csv.reader(io.StringIO(raw.decode("utf-8"))))
        strings, cells = [], []
        for r, row in enumerate(rows, 1):
            out = []
            for c, val in enumerate(row):
                ref = "%s%d" % ("ABCDEF"[c], r)
                if ja._NUM_RE.match(val):
                    out.append('<c r="%s"><v>%s</v></c>' % (ref, val))
                else:
                    strings.append(val)
                    out.append('<c r="%s" t="s"><v>%d</v></c>' % (ref, len(strings) - 1))
            cells.append('<row r="%d">%s</row>' % (r, "".join(out)))
        ns = 'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"'
        xlsx = os.path.join(self.tmp, "j.xlsx")
        with zipfile.ZipFile(xlsx, "w") as z:
            z.writestr("xl/sharedStrings.xml", "<sst %s>%s</sst>" % (ns, "".join("<si><t>%s</t></si>" % s
                                                                               for s in strings)))
            z.writestr("xl/worksheets/sheet1.xml", "<worksheet %s><sheetData>%s</sheetData></worksheet>"
                       % (ns, "".join(cells)))
        b, _ = self.ok(xlsx)
        self.assertEqual(b["summary"], base["summary"])


# =================================================================================== exchange field names
class ExchangeFormats(Base):
    def test_bingx_position_history(self):
        res, md = self.ok(fx("journal_bingx_position_history.csv"))
        I, S = res["input"], res["summary"]
        self.assertEqual(I["kind"], "trades")
        self.assertIn("BingX swap positionHistory", I["format_detected"])
        m = I["mapping"]
        self.assertEqual((m["ts_open"], m["ts_close"], m["qty"], m["entry_price"], m["exit_price"], m["fee"],
                          m["funding"], m["pnl_net"], m["pnl_gross"], m["side"]),
                         ("openTime", "updateTime", "closePositionAmt", "avgPrice", "avgClosePrice",
                          "positionCommission", "totalFunding", "netProfit", "realisedProfit", "positionSide"))
        self.assertEqual(S["trades"], 2)
        self.near(S["net_usd"], 99.6416 - 4.8020)
        self.near(S["gross_usd"], 102.9 - 4.0)
        self.near(S["fees_usd"], 0.33699 + 0.802)                    # written as negative numbers by the exchange
        self.near(S["funding_usd"], -2.92141)
        self.assertEqual(res["reconciliation"]["status"], "OK")
        self.assertNotIn("1900000000000000001", md + json.dumps(res))

    def test_bingx_fills_negative_commission_offset_time_duplicates(self):
        res, md = self.ok(fx("journal_bingx_fills.csv"))
        I, S = res["input"], res["summary"]
        self.assertEqual(I["kind"], "fills")
        self.assertIn("BingX", I["format_detected"])
        self.assertEqual((I["mapping"]["qty"], I["mapping"]["notional"], I["mapping"]["fee"],
                          I["mapping"]["fee_asset"]), ("volume", "amount", "commission", "currency"))
        self.assertEqual(S["trades"], 1)                             # the duplicated tradeId was dropped
        self.assertEqual(I["fills"], 2)
        self.near(S["gross_usd"], 4.0)
        self.near(S["fees_usd"], 0.802)
        self.assertEqual(S["period_start_utc"], "2026-11-03 12:05")      # 20:05 at +0800
        self.assertEqual(S["taker_share_pct"], 100.0)
        self.assertNotIn("1900000000000000101", md + json.dumps(res))
        self.assertTrue(any("повторов" in n for n in I["notes"]))

    def test_bitunix_history_trades_hedge_from_reduce_only(self):
        res, md = self.ok(fx("journal_bitunix_history_trades.csv"))
        I, S = res["input"], res["summary"]
        self.assertEqual(I["kind"], "fills")
        self.assertIn("Bitunix", I["format_detected"])
        self.assertEqual(S["trades"], 2)                             # one LONG and one SHORT, open at the same time
        self.near(S["gross_usd"], 3.0 + 2.0)
        self.near(S["fees_usd"], 0.48 + 0.9612 + 0.1606 + 0.96)
        self.assertEqual([r["n"] for r in res["tables"]["side"]], [1, 1])
        self.assertEqual(res["reconciliation"]["status"], "OK")
        self.assertEqual(S["leverage_median"], 20)

    def test_bitunix_history_positions_pnl_is_gross(self):
        res, md = self.ok(fx("journal_bitunix_history_positions.csv"))
        I, S = res["input"], res["summary"]
        self.assertEqual(I["kind"], "trades")
        self.assertIn("Bitunix futures get_history_positions", I["format_detected"])
        self.near(S["gross_usd"], 30.0 - 10.0)
        self.near(S["fees_usd"], 7.218 + 3.618)
        self.near(S["funding_usd"], -0.3)
        self.near(S["net_usd"], 20.0 - 10.836 - 0.3)
        self.assertTrue(any("Bitunix" in n for n in I["notes"]))

    def test_ccxt_fetch_my_trades_dump(self):
        flat = ("id,order,timestamp,datetime,symbol,type,side,takerOrMaker,price,amount,cost,fee.cost,fee.currency\n"
                "t1,o1,1793707500000,2026-11-03T12:05:00.000Z,BTC/USDT:USDT,market,buy,taker,80000,0.01,800,0.4,USDT\n"
                "t2,o2,1793712930000,2026-11-03T13:35:30.000Z,BTC/USDT:USDT,limit,sell,maker,80400,0.01,804,0.1608,USDT\n")
        as_dict = ("id,order,timestamp,symbol,side,takerOrMaker,price,amount,cost,fee\n"
                   "t1,o1,1793707500000,BTC/USDT:USDT,buy,taker,80000,0.01,800,\"{'cost': 0.4, 'currency': 'USDT'}\"\n"
                   "t2,o2,1793712930000,BTC/USDT:USDT,sell,maker,80400,0.01,804,"
                   "\"{'cost': 0.1608, 'currency': 'USDT'}\"\n")
        for name, text in (("flat.csv", flat), ("dict.csv", as_dict)):
            res, _ = self.ok(self.write(name, text))
            I, S = res["input"], res["summary"]
            self.assertEqual((I["kind"], I["format_detected"]), ("fills", "ccxt fetch_my_trades dump"))
            self.assertEqual((I["mapping"]["qty"], I["mapping"]["notional"]), ("amount", "cost"))
            self.assertEqual(S["trades"], 1)
            self.near(S["gross_usd"], 4.0)
            self.near(S["fees_usd"], 0.5608)
            self.near(S["taker_share_pct"], 100.0 * 800 / 1604)
        self.assertEqual(ja.fee_number('{"cost": "-1.5e-3", "currency": "bnb"}'), (-0.0015, "BNB"))

    def test_map_option_and_show_mapping(self):
        p = self.write("odd.csv", "когда,монета,куда,сколько,почём,комса\n"
                       "2026-11-03 12:05:00,BTCUSDT,buy,0.01,80000,0.4\n2026-11-03 13:00:00,BTCUSDT,sell,0.01,80400,0.4\n")
        rc, res, md, err = audit(p)
        self.assertEqual(rc, 2)
        self.assertIn("Cannot tell what the columns", err)
        self.assertIn("--map", err)
        args = ["--map", "ts_utc=когда", "--map", "symbol=монета", "--map", "side=куда", "--map", "qty=сколько",
                "--map", "price=почём", "--map", "fee=комса"]
        res, md = self.ok(p, *args)
        self.near(res["summary"]["net_usd"], 4.0 - 0.8)
        so = io.StringIO()
        with contextlib.redirect_stdout(so):
            rc = ja.main([p, "--show-mapping"] + args)
        self.assertEqual(rc, 0)
        self.assertIn("kind: fills", so.getvalue())
        self.assertIn("'почём'", so.getvalue())
        rc, _, _, err = audit(p, "--map", "price=нет такой")
        self.assertEqual(rc, 2)
        self.assertIn("has no column", err)
        rc, _, _, err = audit(p, "--map", "volume_weighted=когда")
        self.assertEqual(rc, 2)
        self.assertIn("unknown field", err)

    def test_order_history_is_not_mistaken_for_round_trips(self):
        p = self.write("orders.csv", "symbol,orderId,side,positionSide,type,origQty,price,executedQty,avgPrice,"
                       "cumQuote,profit,commission,status,time,updateTime,leverage\n"
                       "BTC-USDT,1,BUY,LONG,MARKET,0.01,0,0.01,80000,800,0,-0.4,FILLED,1793707400000,1793707500000,10\n"
                       "BTC-USDT,2,SELL,LONG,LIMIT,0.01,81000,0,0,0,0,0,CANCELLED,1793707600000,1793707700000,10\n"
                       "BTC-USDT,3,SELL,LONG,MARKET,0.01,0,0.01,80400,804,4,-0.402,FILLED,1793712900000,1793712930000,10\n")
        res, md = self.ok(p)
        I, S = res["input"], res["summary"]
        self.assertEqual(I["kind"], "fills")
        self.assertEqual((I["mapping"]["ts"], I["mapping"]["qty"], I["mapping"]["price"]),
                         ("updateTime", "executedQty", "avgPrice"))
        self.assertEqual(I["mapping"]["order_type"], "type")
        self.assertEqual(S["trades"], 1)
        self.assertEqual(I["rows_skipped"], 1)                       # the cancelled order
        self.near(S["gross_usd"], 4.0)
        self.near(S["fees_usd"], 0.802)


# =================================================================================== missing data is never zero
class Honesty(Base):
    def test_empty_files(self):
        res, md = self.ok(fx("journal_empty.csv"))
        self.assertEqual(res["classification"]["label"], "INSUFFICIENT-DATA")
        self.assertEqual(res["summary"]["trades"], 0)
        for k in ("net_usd", "gross_usd", "fees_usd", "funding_usd", "win_rate_pct", "turnover_usd", "trades_per_day",
                  "max_drawdown_usd", "longest_losing_streak"):
            self.assertIsNone(res["summary"][k], k)
        self.assertIn("нет ни одной закрытой сделки", md)
        zero = self.write("zero.csv", "")
        res, md = self.ok(zero)
        self.assertEqual(res["classification"]["label"], "INSUFFICIENT-DATA")
        self.assertIn("Файл пуст", md)

    def test_one_trade(self):
        res, md = self.ok(fx("journal_one_trade.csv"))
        S = res["summary"]
        self.assertEqual(res["classification"]["label"], "INSUFFICIENT-DATA")
        self.assertIn("закрытых сделок 1", res["classification"]["evidence"])
        self.near(S["net_usd"], -4.848)
        self.near(S["gross_usd"], -4.0)
        self.near(S["fees_usd"], 0.798)
        self.near(S["funding_usd"], -0.05)
        self.near(S["stop_distance_pct_mean"], 0.5)
        self.assertEqual(S["stop_distance_source"], "trades closed by stop (exit_reason)")
        self.near(S["round_trip_cost_pct_of_stop"], 100.0 * (0.848 / 800.0 * 100) / 0.5)
        self.assertIsNone(S["payoff_ratio"])
        self.assertIsNone(res["what_if"]["half_trades"])
        self.assertEqual(S["longest_losing_streak"], 1)

    def test_journal_without_fees_reports_no_data_not_zero(self):
        head, rows = gen_trades(21, 60, 0.0, 40.0, False)
        keep = [head.index(c) for c in ("ts_open_utc", "ts_close_utc", "symbol", "side", "qty", "entry_price",
                                        "exit_price")]
        text = ",".join(head[i] for i in keep) + ",pnl\n"
        for r in rows:
            d = 1 if r[3] == "long" else -1
            text += ",".join(r[i] for i in keep) + ",%.6f\n" % (d * float(r[4]) * (float(r[6]) - float(r[5])))
        p = self.write("nofee.csv", text)
        res, md = self.ok(p)
        S, W = res["summary"], res["what_if"]
        self.assertIsNone(S["fees_usd"])
        self.assertIsNone(S["net_usd"])                      # a PnL equal to the price result is BEFORE fees
        self.assertIsNone(S["costs_usd"])
        self.assertIsNone(S["win_rate_pct"])
        self.assertIsNone(S["funding_usd"])
        self.assertIsNotNone(S["gross_usd"])
        self.assertIsNone(W["zero_fees_net_usd"])
        self.assertLess(W["taker_fees_net_usd_estimate"], S["gross_usd"])
        self.near(W["taker_fees_net_usd_estimate"], S["gross_usd"] - S["turnover_usd"] * 5e-4)
        self.assertEqual(res["classification"]["label"], "NO-EDGE")
        self.assertIn("Комиссий в журнале нет", res["classification"]["evidence"])
        self.assertIn("| Комиссии | нет данных |", md)
        self.assertIn("| Чистый результат (после комиссий и фандинга) | нет данных |", md)
        self.assertTrue(any("ДО комиссий" in w for w in res["input"]["warnings"]))

    def test_net_column_that_ignores_fees_is_caught(self):
        head, rows = gen_trades(22, 60, 0.0, 40.0, False)
        i_net, i_q, i_e, i_x, i_s = (head.index(c) for c in ("pnl_usd_net", "qty", "entry_price", "exit_price", "side"))
        for r in rows:                                       # the bot logs "net" without subtracting its fees
            r[i_net] = "%.6f" % ((1 if r[i_s] == "long" else -1) * float(r[i_q]) * (float(r[i_x]) - float(r[i_e])))
        p = self.write("lazy.csv", ",".join(head) + "\n" + "\n".join(",".join(r) for r in rows) + "\n")
        res, md = self.ok(p)
        S = res["summary"]
        self.assertTrue(any("комиссии не учитывает" in w for w in res["input"]["warnings"]))
        self.near(S["net_usd"], S["gross_usd"] - S["fees_usd"])
        self.assertLess(S["net_usd"], S["gross_usd"] - 50)

    def test_pnl_only_journal(self):
        p = self.write("pnl.csv", "closed_at,symbol,pnl,fee\n" + "".join(
            "2026-10-%02dT%02d:00:00Z,BTCUSDT,%s,0.5\n" % (1 + i % 28, i % 24, "1.5" if i % 3 else "-3.5")
            for i in range(45)))
        res, md = self.ok(p)
        S = res["summary"]
        self.assertEqual(S["trades"], 45)
        self.near(S["net_usd"], 30 * 1.5 - 15 * 3.5)
        self.near(S["gross_usd"], S["net_usd"] + 22.5)
        for k in ("turnover_usd", "expectancy_bps_of_notional", "holding_seconds", "taker_share_pct",
                  "stop_distance_pct_mean", "fee_bps_per_side", "turnover_per_day_x_equity"):
            self.assertIsNone(S[k], k)
        self.assertIsNone(res["what_if"]["maker_fees_net_usd"])
        self.assertIn("| Оборот | нет данных |", md)
        self.assertTrue(any("допущение" in n for n in res["input"]["notes"]))

    def test_account_id_in_file_name_and_free_text_reason(self):
        text = "ts_close_utc,symbol,pnl_usd_net,fee_usd,reason\n" + "".join(
            "2026-10-%02dT%02d:00:00Z,XUSDT,%d,0.1,model said %d things\n" % (1 + i % 28, i % 24, i % 5 - 2, i)
            for i in range(40))
        res, md = self.ok(self.write("Perp_Futures_History_UID88776655_2026-11.csv", text))
        self.assertNotIn("88776655", md + json.dumps(res))
        self.assertIn("UID[id]_2026-11.csv", md)
        self.assertEqual(res["tables"]["exit_reason"], [])               # 40 different texts are not a category
        self.assertTrue(any("свободный текст" in n for n in res["input"]["notes"]))

    def test_vst_demo_account_is_flagged(self):
        p = self.write("vst.csv", "ts,symbol,side,qty,price,fee,fee_asset\n"
                       "1793707500,BTC-USDT,buy,0.01,80000,0.4,VST\n1793707600,BTC-USDT,sell,0.01,80100,0.4,VST\n")
        res, md = self.ok(p)
        self.assertIn("демо-счёт", md)

    def test_bad_inputs_fail_in_plain_english(self):
        rc, _, _, err = audit(os.path.join(self.tmp, "nope.csv"))
        self.assertEqual(rc, 2)
        self.assertIn("File not found", err)
        junk = self.write("junk.csv", "a,b,c\n1,2,3\n")
        rc, _, _, err = audit(junk)
        self.assertEqual(rc, 2)
        self.assertIn("Cannot tell what the columns", err)
        bad = self.write("bad.csv", "ts,symbol,side,qty,price\n" + "".join(
            "sometime,BTCUSDT,buy,1,%d\n" % (100 + i) for i in range(12)))
        rc, _, _, err = audit(bad)
        self.assertEqual(rc, 2)
        self.assertIn("could not be read", err)
        self.assertIn("--show-mapping", err)
        noside = self.write("noside.csv", "ts,symbol,qty,price\n1793707500,BTCUSDT,1,100\n")
        rc, _, _, err = audit(noside)
        self.assertEqual(rc, 2)
        self.assertIn("no side column", err)
        rc, _, _, err = audit(fx("journal_ts_local.csv"), "--tz", "Mars/Olympus")
        self.assertEqual(rc, 2)
        self.assertIn("--tz", err)

    @unittest.skipUnless(hasattr(os, "mkfifo"), "no named pipes on this platform")
    def test_special_files_are_written_into_never_replaced(self):
        # --out-json /dev/null must not turn /dev/null into a regular file. Tested on a named pipe, which is safe.
        fifo = os.path.join(self.tmp, "pipe")
        os.mkfifo(fifo)
        got = []
        reader = threading.Thread(target=lambda: got.append(read_text(fifo)))
        reader.start()
        so, se = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(so), contextlib.redirect_stderr(se):
            rc = ja.main([fx("journal_one_trade.csv"), "--out-md", fifo, "--quiet"])
        reader.join(10)
        self.assertEqual(rc, 0, se.getvalue())
        self.assertTrue(stat.S_ISFIFO(os.stat(fifo).st_mode))                 # still the pipe, not a new file
        self.assertIn("Вердикт: INSUFFICIENT-DATA", got[0])
        self.assertEqual(os.listdir(self.tmp), ["pipe"])                      # and no temporary file left behind
        with contextlib.redirect_stdout(so), contextlib.redirect_stderr(se):
            rc = ja.main([fx("journal_one_trade.csv"), "--out-md", self.tmp, "--quiet"])
        self.assertEqual(rc, 2)
        self.assertIn("is a directory", se.getvalue())
        blocker = self.write("blocker", "x")                                  # a FILE where a folder is needed
        with contextlib.redirect_stdout(so), contextlib.redirect_stderr(se):
            rc = ja.main([fx("journal_one_trade.csv"), "--out-dir", os.path.join(blocker, "sub"), "--quiet"])
        self.assertEqual(rc, 2)
        self.assertIn("Cannot write", se.getvalue())
        self.assertEqual(read_text(blocker), "x")

    def test_signed_quantity_without_side_column(self):
        p = self.write("signed.csv", "ts,symbol,qty,price,fee\n1793707500,BTCUSDT,0.01,80000,0.4\n"
                       "1793707600,BTCUSDT,-0.01,80200,0.4\n")
        res, _ = self.ok(p)
        self.near(res["summary"]["gross_usd"], 2.0)

    def test_tool_writes_only_where_asked(self):
        d = os.path.join(self.tmp, "in")
        os.makedirs(d)
        src = os.path.join(d, "trades.csv")
        shutil.copy(fx("journal_one_trade.csv"), src)
        before = (os.listdir(d), read_bytes(src))
        so, se = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(so), contextlib.redirect_stderr(se):
            self.assertEqual(ja.main([src]), 0)                               # no --out-*: prints, writes nothing
        self.assertEqual((os.listdir(d), read_bytes(src)), before)
        self.assertIn("# Аудит журнала сделок", so.getvalue())
        out = os.path.join(self.tmp, "out")
        os.makedirs(out)
        keep = os.path.join(out, "journal_audit.md.tmp")                      # somebody else's file: not ours to touch
        with open(keep, "w") as f:
            f.write("mine")
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(ja.main([src, "--out-dir", out, "--quiet"]), 0)
            self.assertEqual(ja.main([src, "--out-dir", out, "--quiet"]), 0)  # safe to run twice
        self.assertEqual(sorted(os.listdir(out)), ["journal_audit.json", "journal_audit.md", "journal_audit.md.tmp"])
        self.assertEqual(read_text(keep), "mine")
        self.assertEqual(stat.S_IMODE(os.stat(os.path.join(out, "journal_audit.md")).st_mode), 0o600)
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(se):
            self.assertEqual(ja.main([src, "--out-md", src]), 2)
        self.assertEqual(read_bytes(src), before[1])


# =================================================================================== statistics
class Statistics(Base):
    def brute(self, n, q):
        """Exact distribution of the longest loss run by enumeration."""
        exp, tail = 0.0, [0.0] * (n + 2)
        for bits in itertools.product((0, 1), repeat=n):
            p = 1.0
            for b in bits:
                p *= q if b else (1 - q)
            longest = ja.longest_loss_streak(bits)
            exp += p * longest
            for length in range(1, longest + 1):
                tail[length] += p
        return exp, tail

    def test_longest_run_matches_enumeration(self):
        for n, q in ((6, 0.5), (10, 0.6), (12, 0.35)):
            exp, tail = self.brute(n, q)
            self.assertAlmostEqual(ja.expected_longest_run(n, q), exp, places=9)
            for length in range(1, n + 1):
                self.assertAlmostEqual(ja.prob_run_at_least(n, q, length), tail[length], places=9)
        self.assertEqual(ja.expected_longest_run(50, 0.0), 0.0)
        self.assertEqual(ja.expected_longest_run(50, 1.0), 50.0)
        self.assertEqual(ja.prob_run_at_least(10, 0.5, 11), 0.0)
        big = ja.prob_run_at_least(200000, 0.6, 30)                          # approximation branch
        self.assertTrue(0.0 < big < 0.1, big)
        self.assertTrue(600 < ja.expected_longest_run(100000, 0.99) < 800)   # log(n p) / log(1/q) is about 690

    def test_one_huge_trade_is_called_out(self):
        rows = "".join("2026-10-%02dT%02d:00:00Z,XUSDT,%s,0.1\n" % (1 + i % 28, i % 24, "1" if i % 2 else "-1")
                       for i in range(40)) + "2026-10-29T12:00:00Z,XUSDT,-60,0.1\n"
        res, md = self.ok(self.write("liq.csv", "ts_close_utc,symbol,pnl_usd_net,fee_usd\n" + rows))
        C = res["classification"]
        self.near(C["largest_trade_share_pct"], 100.0 * 59.9 / (20 * 1.1 + 20 * 0.9 + 59.9))
        self.assertTrue(any("Одна сделка" in c for c in C["caveats"]), C)
        self.assertIn("Оговорка: Одна сделка", md)

    def test_t_statistics(self):
        xs = [1.0, 2.0, 3.0, 4.0, 5.0]
        self.assertAlmostEqual(ja.tstat(xs), 3.0 / (math.sqrt(2.5) / math.sqrt(5)))
        self.assertIsNone(ja.tstat([2.0, 2.0, 2.0]))
        self.assertIsNone(ja.tstat([1.0]))
        self.assertAlmostEqual(ja.tstat_cluster(xs, [1, 2, 3, 4, 5]), ja.tstat(xs))    # one trade per day: same
        dup = xs + xs                                                         # the same days twice: no new information
        t_plain, t_cl = ja.tstat(dup), ja.tstat_cluster(dup, [1, 2, 3, 4, 5] * 2)
        self.assertGreater(t_plain, t_cl)
        self.assertEqual(ja.conservative_t(dup, [1, 2, 3, 4, 5] * 2)[0], t_cl)
        self.assertAlmostEqual(ja.welch_t([1.0, 2.0, 3.0], [1.0, 2.0, 3.0]), 0.0)
        self.assertEqual(ja.quantile([1.0, 2.0, 3.0, 4.0], 0.5), 2.5)

    def test_streak_drawdown_curve_in_a_report(self):
        pnl = [2, -1, -1, -1, 3, -4, 1]
        p = self.write("s.csv", "ts_close_utc,symbol,pnl_usd_net,fee_usd\n" + "".join(
            "2026-11-%02dT00:00:00Z,XUSDT,%d,0\n" % (i + 1, v) for i, v in enumerate(pnl)))
        res, md = self.ok(p)
        S = res["summary"]
        self.assertEqual(S["longest_losing_streak"], 3)
        self.near(S["max_drawdown_usd"], 4.0)                                 # peak +2 or +2, trough -2
        self.assertEqual((S["max_drawdown_from_utc"][:10], S["max_drawdown_to_utc"][:10]), ("2026-11-01", "2026-11-06"))
        self.near(S["equity_curve_end_usd"], -1.0)
        self.assertEqual(len(S["equity_curve_sparkline"]), 48)
        self.assertEqual((S["wins"], S["losses"]), (3, 4))
        self.near(S["avg_win_usd"], 2.0)
        self.near(S["avg_loss_usd"], -1.75)
        self.near(S["payoff_ratio"], 2.0 / 1.75)
        self.near(S["breakeven_win_rate_pct"], 100.0 * 1.75 / 3.75)
        self.near(S["profit_factor"], 6.0 / 7.0)
        self.near(S["losing_streak_p_value"], ja.prob_run_at_least(7, 4.0 / 7.0, 3))
        res2, md2 = self.ok(p, "--ascii", "--equity-usd", "50")
        self.assertRegex(res2["summary"]["equity_curve_sparkline"], r"^[_.\-=+*#@]+$")
        self.near(res2["summary"]["max_drawdown_pct_of_equity"], 8.0)

    def test_equity_cashflows_changes_and_equity_multiple(self):
        eq = self.write("equity.csv", "ts_utc,equity_usd\n2026-08-03T00:00:00Z,1000\n2026-09-01T00:00:00Z,900\n"
                        "2026-10-15T00:00:00Z,1100\n")
        cash = self.write("cashflows.csv", "ts_utc,amount_usd,type\n2026-09-10T00:00:00Z,500,deposit\n"
                          "2026-09-20T00:00:00Z,100,withdrawal\n")
        ch = self.write("changes.txt", "# git log --date=iso-strict --format='%ad %h %s'\n"
                        "2026-08-25T10:00:00+03:00 a1b2c3d stop 0.3% -> 0.5%\n2026-09-20 9f8e7d6 leverage 10 -> 20\n")
        res, md = self.ok(fx("journal_trades_noise.csv"), "--equity", eq, "--cashflows", cash, "--changes", ch,
                          "--other-costs-usd", "37.5")
        A, S = res["account_check"], res["summary"]
        self.near(A["change_usd"], 100.0)
        self.near(A["net_deposits_usd"], 400.0)
        self.near(A["account_result_usd"], -300.0)
        self.near(A["unexplained_usd"], -300.0 - A["journal_net_in_window_usd"])
        self.near(A["max_drawdown_pct"], 10.0)
        self.assertEqual(S["equity_source"], "equity file")
        self.near(S["turnover_per_day_x_equity"], S["turnover_per_day_usd"] / S["avg_equity_usd"])
        self.near(S["net_after_other_costs_usd"], S["net_usd"] - 37.5)
        P = res["parameter_changes"]
        self.assertEqual(len(P), 3)
        self.assertEqual(sum(r["n"] for r in P), 300)
        self.assertEqual(P[1]["from_utc"], "2026-08-25 07:00")
        self.assertIn("stop 0.3% - 0.5%", P[1]["label"])
        self.assertIsNotNone(P[1]["shift_t_vs_previous"])
        self.assertFalse(P[1]["shift_credible"])                              # pure noise: no credible shift
        self.assertIn("Смена параметров", md)
        self.assertIn("Сверка со счётом", md)
        self.assertIn("Прочие расходы", md)


# =================================================================================== report size, CLI, compatibility
class ReportAndCli(Base):
    def test_every_fixture_gives_a_report_of_at_most_150_lines(self):
        for name in sorted(os.listdir(FIX)):
            if name.startswith("journal_") and name.endswith(".csv") and "expected" not in name:
                args = ["--tz", "+02:00"] if "local" in name else []
                res, md = self.ok(fx(name), *args)                           # ok() asserts the line limit
                self.assertIn("## Вердикт: " + res["classification"]["label"], md)
                self.assertIn("## Как читать", md)

    def test_large_messy_journal_still_fits_150_lines(self):
        rng = random.Random(5)
        head = TRADE_HEAD
        rows = []
        syms = ["C%02dUSDT" % i for i in range(25)]
        t = float(T0) - 400 * 86400
        for i in range(3000):
            t += rng.expovariate(1.0 / (3.5 * 3600))
            hold = rng.choice([20, 200, 700, 2500, 9000, 50000, 300000, 900000])
            d = rng.choice([1, -1])
            entry = 100.0
            exit_ = entry * (1 + d * rng.gauss(0, 30) / 1e4)
            fee = 0.1
            net = d * 1.0 * (exit_ - entry) * 10 - fee
            rows.append([_iso(int(t)), _iso(int(t + hold)), rng.choice(syms), "long" if d > 0 else "short", "10",
                         "%.4f" % entry, "%.6f" % exit_, "%.4f" % fee, "0", "%.6f" % net,
                         rng.choice(["tp", "stop", "time", "signal", "manual", "liq"]), "market", "market", "5",
                         "tag%d" % (i % 7)])
        p = self.write("big.csv", ",".join(head) + "\n" + "\n".join(",".join(r) for r in rows) + "\n")
        ch = self.write("ch.txt", "".join("2026-%02d-01 change %d\n" % (m, m) for m in range(1, 12)))
        eq = self.write("eq.csv", "ts_utc,equity_usd\n2025-07-01,1000\n2026-12-01,800\n")
        res, md = self.ok(p, "--changes", ch, "--equity", eq, "--cashflows", self.write("c.csv", "ts,amount\n"))
        self.assertEqual(res["summary"]["trades"], 3000)
        self.assertEqual(len(res["tables"]["symbol"]), 25)                   # the JSON keeps the full tables
        self.assertGreaterEqual(len(res["tables"]["month"]), 12)
        self.assertEqual(len(res["tables"]["hour_utc"]), 24)
        self.assertIn("…ещё", md)
        self.assertLessEqual(max(len(l) for l in md.splitlines()), 1200)

    def test_cli_help_version_and_stdout(self):
        for flag in ("--help", "--version"):
            r = subprocess.run([sys.executable, TOOL, flag], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            self.assertEqual(r.returncode, 0, r.stderr)
        out = subprocess.run([sys.executable, TOOL, "--help"], stdout=subprocess.PIPE).stdout.decode("utf-8")
        for word in ("trades.csv", "fills.csv", "--map", "--tz", "COSTS-KILLED", "NO-EDGE", "NEGATIVE-EDGE",
                     "INSUFFICIENT-DATA", "Exit codes"):
            self.assertIn(word, out)
        env = dict(os.environ, LC_ALL="C", LANG="C", PYTHONIOENCODING="ascii")       # a bare server locale
        r = subprocess.run([sys.executable, TOOL, fx("journal_one_trade.csv")], stdout=subprocess.PIPE,
                           stderr=subprocess.PIPE, env=env)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("Вердикт: INSUFFICIENT-DATA", r.stdout.decode("utf-8"))
        r = subprocess.run([sys.executable, TOOL], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.assertEqual(r.returncode, 2)
        self.assertIn(b"Give the journal file", r.stderr)

    def test_source_is_python38_syntax_and_standard_library_only(self):
        for path in (TOOL, os.path.abspath(__file__)):
            with io.open(path, encoding="utf-8") as f:
                src = f.read()
            tree = ast.parse(src, filename=path, feature_version=(3, 8))
            if path != TOOL:
                continue
            mods = set()
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    mods.update(a.name.split(".")[0] for a in node.names)
                elif isinstance(node, ast.ImportFrom):
                    mods.add((node.module or "").split(".")[0])
            allowed = {"argparse", "csv", "gzip", "hashlib", "io", "json", "math", "os", "random", "re", "sys",
                       "tempfile", "zipfile", "collections", "datetime", "statistics", "xml", "dateutil"}   # dateutil: optional
            self.assertEqual(mods - allowed, set())
            for banned in ("socket", "urllib", "requests", "subprocess", "os.environ", "os.system", "getenv",
                           "eval(", "exec("):
                self.assertNotIn(banned, src, banned)


# =================================================================================== bt.engine cross-check
class EngineCrossCheck(Base):
    def compare(self, fills_path, exp):
        res, md = self.ok(fills_path)
        S, W = res["summary"], res["what_if"]
        self.assertEqual(S["trades"], int(exp["trades"]))
        self.assertEqual(res["open_positions"], [])
        self.near(S["net_usd"], exp["net_usd"], 1e-7)                        # the engine's own net (ret_pct)
        self.near(S["gross_usd"], exp["net_zero_fee_usd"], 1e-7)             # the engine run with zero fees
        self.near(S["fees_usd"], exp["fees_usd"], 1e-6)                      # their difference = the engine's fees
        self.near(W["zero_fees_net_usd"], exp["net_zero_fee_usd"], 1e-7)
        self.near(W["maker_fees_net_usd"], exp["net_maker_fee_usd"], 1e-7)   # the engine run with maker fees
        self.near(S["win_rate_pct"], 100.0 * exp["wins"] / exp["trades"], 1e-9)
        self.near(S["turnover_usd"], exp["turnover_usd"], 1e-9)
        self.near(S["taker_share_pct"], 100.0 * exp["taker_turnover_usd"] / exp["turnover_usd"], 1e-9)
        self.near(S["costs_pct_of_net_loss"], 100.0 * exp["fees_usd"] / abs(exp["net_usd"]), 1e-6)
        self.assertTrue(2.0 < S["fee_bps_per_side"] < 5.0)                   # a mix of taker 5 and maker 2
        return res

    def test_fixture_made_from_engine_trades(self):
        with io.open(fx("journal_engine_expected.csv"), encoding="utf-8") as f:
            exp = {r["key"]: float(r["value"]) for r in csv.DictReader(f)}
        self.assertGreaterEqual(exp["trades"], 200)
        res = self.compare(fx("journal_engine_fills.csv"), exp)
        # the research verdict for this family (REPORT.md: mean reversion = NO_EDGE, the loss is the costs)
        self.assertEqual(res["classification"]["label"], "NO-EDGE", res["classification"])
        self.assertLess(res["summary"]["net_usd"], 0)

    @unittest.skipUnless(engine_available() and not os.environ.get("JOURNAL_AUDIT_SKIP_ENGINE"),
                         "pandas / pyarrow / trading/data not available (or JOURNAL_AUDIT_SKIP_ENGINE is set)")
    def test_live_engine_run(self):
        rows, exp = engine_fills()
        p = os.path.join(self.tmp, "engine_fills.csv")
        with io.open(p, "w", encoding="utf-8", newline="") as f:
            w = csv.writer(f, lineterminator="\n")
            w.writerow(ENGINE_HEAD)
            w.writerows(rows)
        self.compare(p, exp)


if __name__ == "__main__":
    if "--regen" in sys.argv:
        regen()
    elif "--regen-engine" in sys.argv:
        regen_engine()
    else:
        unittest.main(verbosity=2)
