#!/usr/bin/env python3
"""Tests of the loggers that need no exchange access: python3 -m live.loggers.test_loggers

Bybit and Binance are geo-blocked from US clouds, so their parsers are checked against the payload examples
of the official documentation (read 2026-12-07) and against a local stub WebSocket server.
"""
import asyncio
import csv
import gzip
import json
import os
import shutil
import tempfile
from datetime import datetime, timezone

import websockets

from live.loggers import _util, gex_logger, hl_whales_logger, liq_logger

# https://bybit-exchange.github.io/docs/v5/websocket/public/all-liquidation (response example)
BYBIT_DOC = {"topic": "allLiquidation.ROSEUSDT", "type": "snapshot", "ts": 1739502303204,
             "data": [{"T": 1739502302929, "s": "ROSEUSDT", "S": "Sell", "v": "20000", "p": "0.04499"}]}
# https://developers.binance.com/docs/derivatives/usds-margined-futures/websocket-market-streams/All-Market-Liquidation-Order-Streams
BINANCE_DOC = {"e": "forceOrder", "E": 1568014460893,
               "o": {"s": "BTCUSDT", "S": "SELL", "o": "LIMIT", "f": "IOC", "q": "0.014", "p": "9910", "ap": "9910",
                     "X": "FILLED", "l": "0.014", "z": "0.014", "T": 1568014460893, "ps": "BTCUSDT", "st": 1}}
# shape of a real OKX push / REST row seen on 2026-12-07
OKX_REAL = {"arg": {"channel": "liquidation-orders", "instType": "SWAP"},
            "data": [{"details": [{"bkLoss": "0", "bkPx": "47584.3", "ccy": "", "posSide": "short", "side": "buy",
                                   "sz": "0.51", "ts": "1796618767247"}],
                      "instFamily": "BTC-USDT", "instId": "BTC-USDT-SWAP", "instType": "SWAP", "uly": "BTC-USDT"}]}
INST = {"BTC-USDT-SWAP": {"ctVal": 0.01, "ctType": "linear"}, "BTC-USD-SWAP": {"ctVal": 100.0, "ctType": "inverse"}}


def test_parsers():
    r = liq_logger.parse_bybit(BYBIT_DOC, "t")[0]
    assert r[:7] == ["t", "bybit", "ROSEUSDT", "short", 0.04499, 20000.0, 899.8], r    # Sell -> a short was liquidated
    assert r[7].startswith("2025-02-14T03:05:02.929") and r[9] == 2
    buy = json.loads(json.dumps(BYBIT_DOC))
    buy["data"][0]["S"] = "Buy"
    assert liq_logger.parse_bybit(buy, "t")[0][3] == "long"                              # docs: Buy = long liquidated
    assert liq_logger.parse_bybit({"success": True, "ret_msg": "pong", "op": "ping"}) == []
    r = liq_logger.parse_binance(BINANCE_DOC, "t")[0]
    assert r[:7] == ["t", "binance", "BTCUSDT", "long", 9910.0, 0.014, 138.74], r         # SELL order closes a long
    cm = json.loads(json.dumps(BINANCE_DOC))
    cm["o"].update(s="BTCUSD_PERP", st=2, S="BUY", q="5", z="5", ap="50000")
    r = liq_logger.parse_binance(cm, "t")[0]
    assert r[3] == "short" and r[6] == 500.0 and abs(r[8] - 0.01) < 1e-9, r               # 5 contracts x $100
    assert liq_logger.parse_binance({"data": BINANCE_DOC, "stream": "!forceOrder@arr"}, "t")[0][2] == "BTCUSDT"
    assert liq_logger.parse_binance({"result": None, "id": 1}) == []
    nf = json.loads(json.dumps(BINANCE_DOC))
    nf["o"].update(ap="0", z="0", X="NEW")                                               # not filled yet: "0" strings
    r = liq_logger.parse_binance(nf, "t")[0]
    assert r[4] == 9910.0 and r[5] == 0.014 and r[6] == 138.74, r                         # falls back to p and q
    r = liq_logger.parse_okx(OKX_REAL, INST, "t")[0]
    assert r[:6] == ["t", "okx", "BTC-USDT-SWAP", "short", 47584.3, 0.51], r
    assert abs(r[6] - 0.51 * 0.01 * 47584.3) < 0.01 and abs(r[8] - 0.0051) < 1e-12        # usd from ctVal
    inv = json.loads(json.dumps(OKX_REAL))
    inv["data"][0].update(instId="BTC-USD-SWAP")
    inv["data"][0]["details"][0].update(sz="3", posSide="net", side="sell")
    r = liq_logger.parse_okx(inv, INST, "t")[0]
    assert r[3] == "long" and r[6] == 300.0, r                                           # inverse: 3 x $100; net mode
    unk = json.loads(json.dumps(OKX_REAL))
    unk["data"][0]["instId"] = "NEW-USDT-SWAP"
    assert liq_logger.parse_okx(unk, INST, "t")[0][6] == ""                               # unknown instrument: usd empty
    assert liq_logger.parse_okx({"event": "subscribe", "arg": {}}, INST) == []
    print("ok parsers: bybit (doc example), binance (doc example, COIN-M, combined wrapper), okx (real shape)")


def test_day_file():
    tmp = tempfile.mkdtemp()
    old = liq_logger.OUT
    try:
        liq_logger.OUT = tmp
        liq_logger._PATH_CACHE.clear()
        day = f"{datetime.now(timezone.utc):%Y-%m-%d}"
        with open(os.path.join(tmp, f"liq_{day}.csv"), "w") as f:          # file started by the v1 logger
            f.write(",".join(liq_logger.V1_HEADER) + "\n2026-01-01T00:00:00.000+00:00,okx,BTC-USDT-SWAP,long,1,1,\n")
        liq_logger.write(liq_logger.parse_bybit(BYBIT_DOC)[0])
        v1 = open(os.path.join(tmp, f"liq_{day}.csv")).read().splitlines()
        v2 = list(csv.reader(open(os.path.join(tmp, f"liq_{day}_v2.csv"))))
        assert len(v1) == 2 and v2[0] == liq_logger.HEADER and len(v2[1]) == len(liq_logger.HEADER)
        assert liq_logger.HEADER[:7] == liq_logger.V1_HEADER                # v1 columns unchanged, in place
        liq_logger.stat("okx").update(connected=1, msgs=5, rows=3, msgs_hb=5, rows_hb=3)
        liq_logger.write_heartbeat()
        hb = list(csv.reader(open(os.path.join(tmp, "meta", f"heartbeat_{day[:7]}.csv"))))
        assert hb[0] == liq_logger.HB_HEADER and any(r[1] == "okx" and r[2] == "1" for r in hb[1:])
    finally:
        liq_logger.OUT = old
        liq_logger._PATH_CACHE.clear()
        liq_logger.STATS.clear()
        shutil.rmtree(tmp)
    print("ok day file: v1-header file is left alone, v2 rows go to *_v2.csv; heartbeat file written")


async def _stub_streams():
    """Local stub servers: Bybit (expects subscribe + ping), Binance legacy path (silent), Binance /market (data)."""
    got = {"bybit_sub": None, "bybit_ping": 0}

    async def bybit_srv(ws):
        try:
            async for msg in ws:
                d = json.loads(msg)
                if d.get("op") == "subscribe":
                    got["bybit_sub"] = d["args"]
                    await ws.send(json.dumps({"success": True, "op": "subscribe"}))
                    await ws.send(json.dumps(BYBIT_DOC))
                elif d.get("op") == "ping":
                    got["bybit_ping"] += 1
                    await ws.send(json.dumps({"success": True, "ret_msg": "pong", "op": "ping"}))
        except websockets.ConnectionClosed:
            pass                                    # the client task is cancelled at the end of the test

    async def silent_srv(ws):
        await ws.wait_closed()

    async def market_srv(ws):
        await ws.send(json.dumps(BINANCE_DOC))
        await ws.wait_closed()

    tmp = tempfile.mkdtemp()
    old = (liq_logger.OUT, dict(liq_logger.URLS), liq_logger.SILENCE_ROTATE_MIN, liq_logger.BINANCE_POLL_S,
           liq_logger.RECONNECT_MIN_S)
    servers = [await websockets.serve(h, "127.0.0.1", 0) for h in (bybit_srv, silent_srv, market_srv)]
    ports = [s.sockets[0].getsockname()[1] for s in servers]
    try:
        liq_logger.OUT = tmp
        liq_logger._PATH_CACHE.clear()
        liq_logger.STATS.clear()
        liq_logger.PROVEN.clear()
        liq_logger.URLS["bybit"] = [f"ws://127.0.0.1:{ports[0]}"]
        liq_logger.URLS["binance"] = [f"ws://127.0.0.1:{ports[1]}/ws/!forceOrder@arr",       # silent, like a dead legacy path
                                      f"ws://127.0.0.1:{ports[2]}/market/ws/!forceOrder@arr"]
        liq_logger.SILENCE_ROTATE_MIN, liq_logger.BINANCE_POLL_S, liq_logger.RECONNECT_MIN_S = 0.01, 0.3, 0.1
        tasks = [asyncio.create_task(liq_logger.forever("bybit", liq_logger.bybit)),
                 asyncio.create_task(liq_logger.forever("binance", liq_logger.binance))]
        for _ in range(100):
            await asyncio.sleep(0.1)
            if liq_logger.stat("bybit")["rows"] and liq_logger.stat("binance")["rows"]:
                break
        for t in tasks:
            t.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        day = f"{datetime.now(timezone.utc):%Y-%m-%d}"
        rows = list(csv.DictReader(open(os.path.join(tmp, f"liq_{day}.csv"))))
        by = {r["exchange"]: r for r in rows}
        assert got["bybit_sub"] == [f"allLiquidation.{s}" for s in liq_logger.BYBIT_SYMBOLS], got
        assert by["bybit"]["side_liquidated"] == "short" and by["bybit"]["symbol"] == "ROSEUSDT"
        assert by["binance"]["side_liquidated"] == "long" and float(by["binance"]["usd"]) == 138.74
        s = liq_logger.stat("binance")
        assert s["reconnects"] >= 1 and "/market/ws/" in s["url"], s       # rotated away from the silent URL
        assert "no data" in s["last_error"]
    finally:
        liq_logger.OUT, urls, liq_logger.SILENCE_ROTATE_MIN, liq_logger.BINANCE_POLL_S, liq_logger.RECONNECT_MIN_S = old
        liq_logger.URLS.clear()
        liq_logger.URLS.update(urls)
        liq_logger._PATH_CACHE.clear()
        liq_logger.STATS.clear()
        for s in servers:
            s.close()
        shutil.rmtree(tmp)
    print("ok stub streams: bybit subscribe/parse/write, binance rotates from a silent URL to the next one")


async def _stub_sticky_and_bad_frames():
    """(1) A URL that delivered data is kept after a disconnect (review 2026-12-07: the legacy Binance path
    accepts connections and stays silent, so rotating on every reconnect cost 30 minutes of data each time).
    (2) A frame that cannot be parsed is skipped without dropping the connection."""
    hits = {"market": 0, "silent": 0, "bybit": 0}

    async def market_srv(ws):                       # delivers one liquidation, then drops the connection
        hits["market"] += 1
        await ws.send(json.dumps(BINANCE_DOC))
        await asyncio.sleep(0.05)
        await ws.close()

    async def silent_srv(ws):
        hits["silent"] += 1
        await ws.wait_closed()

    async def bybit_srv(ws):
        hits["bybit"] += 1
        try:
            async for msg in ws:
                if json.loads(msg).get("op") == "subscribe":
                    await ws.send("not json at all")
                    await ws.send(json.dumps({"topic": "allLiquidation.X", "data": [{"s": "X", "S": "Buy"}]}))  # no p / v
                    await ws.send(json.dumps(BYBIT_DOC))
        except websockets.ConnectionClosed:
            pass

    tmp = tempfile.mkdtemp()
    old = (liq_logger.OUT, dict(liq_logger.URLS), liq_logger.SILENCE_ROTATE_MIN, liq_logger.BINANCE_POLL_S,
           liq_logger.RECONNECT_MIN_S)
    servers = [await websockets.serve(h, "127.0.0.1", 0) for h in (market_srv, silent_srv, bybit_srv)]
    ports = [s.sockets[0].getsockname()[1] for s in servers]
    try:
        liq_logger.OUT = tmp
        liq_logger._PATH_CACHE.clear()
        liq_logger.STATS.clear()
        liq_logger.PROVEN.clear()
        liq_logger.URLS["binance"] = [f"ws://127.0.0.1:{ports[0]}/market/ws/!forceOrder@arr",
                                      f"ws://127.0.0.1:{ports[1]}/ws/!forceOrder@arr"]
        liq_logger.URLS["bybit"] = [f"ws://127.0.0.1:{ports[2]}"]
        liq_logger.SILENCE_ROTATE_MIN, liq_logger.BINANCE_POLL_S, liq_logger.RECONNECT_MIN_S = 5.0, 0.3, 0.05
        tasks = [asyncio.create_task(liq_logger.forever("binance", liq_logger.binance)),
                 asyncio.create_task(liq_logger.forever("bybit", liq_logger.bybit))]
        for _ in range(150):
            await asyncio.sleep(0.1)
            if hits["market"] >= 3 and liq_logger.stat("bybit")["rows"]:
                break
        for t in tasks:
            t.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        assert hits["market"] >= 3 and hits["silent"] == 0, hits            # reconnects go back to the working URL
        sb = liq_logger.stat("bybit")
        assert sb["rows"] == 1 and sb.get("bad") == 2 and sb["reconnects"] == 0 and hits["bybit"] == 1, (sb, hits)
    finally:
        liq_logger.OUT, urls, liq_logger.SILENCE_ROTATE_MIN, liq_logger.BINANCE_POLL_S, liq_logger.RECONNECT_MIN_S = old
        liq_logger.URLS.clear()
        liq_logger.URLS.update(urls)
        liq_logger._PATH_CACHE.clear()
        liq_logger.STATS.clear()
        liq_logger.PROVEN.clear()
        for s in servers:
            s.close()
        shutil.rmtree(tmp)
    print("ok stub streams: a URL that delivered data is kept after a disconnect; bad frames are skipped, no reconnect")


def _cboe_payload(price):
    def opt(exp, cp, k, oi, g):
        return {"option": f"IBIT{exp}{cp}{int(k * 1000):08d}", "open_interest": oi, "gamma": g, "iv": 0.6}
    return {"timestamp": "2026-12-04 20:59:58",
            "data": {"current_price": price, "options": [
                opt("261211", "C", 30.0, 1000, 0.05), opt("261211", "C", 32.0, 4000, 0.04),
                opt("261211", "P", 26.0, 3000, 0.05), opt("261211", "P", 28.5, 500, 0.06),
                opt("261218", "C", 35.0, 800, 0.02), opt("261218", "P", 25.0, 900, 0.02),
                opt("261204", "C", 30.0, 999, 0.5),                      # expired: must be ignored
                opt("261218", "C", 40.0, 100, 0.0)]}}                    # OI but no gamma: counted in n_no_gamma


def test_ibit():
    tmp = tempfile.mkdtemp()
    st = os.path.join(tmp, "ibit_state.json")
    try:
        mon = datetime(2026, 12, 7, 15, 30, tzinfo=timezone.utc)        # Monday 10:30 New York: market open
        sat = datetime(2026, 12, 5, 15, 30, tzinfo=timezone.utc)
        assert gex_logger.us_market_open_delayed(mon) and not gex_logger.us_market_open_delayed(sat)
        assert not gex_logger.us_market_open_delayed(datetime(2026, 12, 7, 14, 40, tzinfo=timezone.utc))   # 09:40 NY
        assert gex_logger.us_market_open_delayed(datetime(2026, 7, 6, 13, 50, tzinfo=timezone.utc))        # DST: 09:50 NY
        a = gex_logger.ibit_snapshot(49000.0, now=mon, payload=_cboe_payload(28.0), state_path=st)
        assert a["fresh"] is False and a["btc_per_ibit_ref"] is None     # first run: no previous price
        b = gex_logger.ibit_snapshot(49350.0, now=mon, payload=_cboe_payload(28.2), state_path=st)
        assert b["fresh"] is True and abs(b["btc_per_ibit_ref"] - 1750.0) < 1e-6
        # v1 fields: sign convention calls +, puts -; strike -> BTC = strike * ratio rounded to 100
        g_call = 0.04 * 4000 * 100 * 28.2 ** 2 * 0.01
        top = dict((k, v) for k, v in b["all"]["strikes_top20"])
        assert abs(top[round(32.0 * 1750, -2)] - round(g_call)) <= 1 and top[round(26.0 * 1750, -2)] < 0
        assert b["all"]["call_wall_btc"] == 56000.0 and b["all"]["put_wall_btc"] == 45500.0
        assert b["raw"]["n_no_gamma"] == 1 and b["raw"]["all"]["n"] == 6          # expired and gamma-less excluded
        assert b["raw"]["all"]["strikes"][0][:3] == [25.0, 0, round(0.02 * 900 * 100 * 28.2 ** 2 * 0.01)]
        assert b["raw"]["dte0_days"] == 4
        # weekend: BTC moved +10%, IBIT price frozen -> v1 walls drift with BTC, the *_ref walls do not
        c = gex_logger.ibit_snapshot(49350.0 * 1.10, now=sat, payload=_cboe_payload(28.2), state_path=st)
        assert c["fresh"] is False
        assert c["all"]["call_wall_btc"] == round(32.0 * 1750 * 1.10, -2)        # drifted by 10%
        assert c["all"]["call_wall_btc_ref"] == 56000.0 and c["all"]["call_wall_ibit"] == 32.0
    finally:
        shutil.rmtree(tmp)
    rb = gex_logger.raw_bucket([(100.0, "C", 2.0, 10.0), (100.0, "P", 3.0, 4.0), (500.0, "C", 1.0, 1.0)], 100.0, 0.35)
    assert rb == {"n": 3, "oi_call": 3.0, "oi_put": 3.0, "gamma_call": 11, "gamma_put": 4,
                  "strikes": [[100.0, 10, 4, 2.0, 3.0]]}
    print("ok ibit: sign convention, strike conversion, fresh flag, reference ratio fixes the off-hours drift")


def test_hl():
    rows = [{"ethAddress": f"0x{i:040x}", "accountValue": str(1e9 / (i + 1)),
             "windowPerformances": [["month", {"pnl": "1", "roi": "0", "vlm": "0" if i < 3 else str(1e12 if i == 4 else 1e6)}]],
             "displayName": None} for i in range(10)]
    sel = hl_whales_logger.select_wallets(rows, top_n=4, ext_n=3)
    assert [w["sel"] for w in sel] == ["av"] * 4 + ["ext"] * 3
    assert [w["rank_av"] for w in sel] == [1, 2, 3, 4, 5, 6, 7]          # ext = next accounts with month volume > 0
    assert sel[4]["flags"] == ["mm_turnover"] and sel[5]["flags"] == []
    sel2 = hl_whales_logger.select_wallets(rows[:3] + rows[5:], top_n=2, ext_n=2)
    assert [w["rank_av"] for w in sel2] == [1, 2, 4, 5]                  # rank 3 has no perp volume: skipped
    st = {"marginSummary": {"accountValue": "10", "totalNtlPos": "5"},
          "assetPositions": [{"type": "oneWay", "position": {"coin": c, "szi": str(s), "positionValue": "100",
                                                              "entryPx": "1", "leverage": {"type": "cross", "value": 3}}}
                             for c, s in [(f"C{i}", 1 if i % 2 else -1) for i in range(12)]]}
    pos, gross, net, nl, ns = hl_whales_logger.parse_state(st)
    assert len(pos) == 12 and gross == 1200 and net == 0 and nl == 6 and ns == 6
    assert set(pos[0]) == {"coin", "szi", "value_usd", "entry", "upnl", "lev", "liq_px"}      # v1 position keys
    assert hl_whales_logger.snapshot_flags([], 12, gross, net, nl, ns) == ["two_sided_book"]
    assert hl_whales_logger.snapshot_flags(["vault"], 2, 200, 200, 2, 0) == ["vault"]
    assert hl_whales_logger.parse_state({}) == ([], 0.0, 0.0, 0, 0)
    print("ok hl: wallet selection (v1 list + extended), state parser, market-maker flags")


def test_hl_roles_and_errors():
    """Review 2026-12-07: userRole (weight 60) is asked only for addresses without a known role; a snapshot
    request is retried with backoff and the error kind is recorded (45 of 200 roles and 7 of 200 snapshots were
    lost in one run here while another Hyperliquid client shared the IP)."""
    import urllib.error
    tmp = tempfile.mkdtemp()
    out0, post0, pause0, sleep0 = hl_whales_logger.OUT, hl_whales_logger.post, hl_whales_logger.PAUSE, hl_whales_logger.time.sleep
    try:
        meta = os.path.join(tmp, "meta")
        os.makedirs(meta)
        a1, a2, a3 = "0x" + "a" * 40, "0x" + "B" * 40, "0x" + "c" * 40
        with open(os.path.join(meta, "leaderboard_2026-12-05.json"), "w") as f:
            json.dump({"wallets": [{"address": a1, "role": "user"}, {"address": a2.lower(), "role": "vault"}]}, f)
        with open(os.path.join(meta, "leaderboard_2026-12-06.json"), "w") as f:
            json.dump({"wallets": [{"address": a1, "role": None}, {"address": a3, "role": None}]}, f)
        with open(os.path.join(meta, "leaderboard_2026-12-07.json"), "w") as f:     # today: not a source
            json.dump({"wallets": [{"address": a3, "role": "user"}]}, f)
        roles = hl_whales_logger.known_roles(meta, "2026-12-07")
        assert roles == {a1: "user", a2.lower(): "vault"}, roles
        calls = []

        def fake_post(payload, tries=2):
            calls.append(payload["type"])
            if payload["type"] == "userRole":
                return {"role": "user"}
            if payload["type"] == "vaultDetails":
                return {}
            return {"balances": []}
        hl_whales_logger.post, hl_whales_logger.PAUSE = fake_post, 0.0
        ws = [{"address": a, "flags": []} for a in (a1, a2, a3)]
        hl_whales_logger.enrich(ws, roles)
        assert calls.count("userRole") == 1, calls                      # only a3 is asked
        assert [w["role"] for w in ws] == ["user", "vault", "user"] and ws[1]["flags"] == ["vault"]
        # post(): 429 twice, then ok -> 3 tries with 1 s and 4 s pauses
        hl_whales_logger.post = post0
        waits, n = [], [0]

        class Resp:
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def read(self):
                return b'{"ok": 1}'

        def fake_urlopen(req, timeout=None):
            n[0] += 1
            if n[0] < 3:
                raise urllib.error.HTTPError(hl_whales_logger.INFO, 429, "Too Many Requests", {}, None)
            return Resp()
        u0 = hl_whales_logger.urllib.request.urlopen
        hl_whales_logger.urllib.request.urlopen, hl_whales_logger.time.sleep = fake_urlopen, waits.append
        try:
            assert hl_whales_logger.post({"type": "clearinghouseState"}, tries=3) == {"ok": 1} and waits == [1.0, 4.0]
            n[0] = -10
            try:
                hl_whales_logger.post({"type": "clearinghouseState"}, tries=3)
                raise AssertionError("must raise")
            except urllib.error.HTTPError as e:
                assert hl_whales_logger._err_kind(e) == "HTTP 429"
        finally:
            hl_whales_logger.urllib.request.urlopen = u0
        assert hl_whales_logger._err_kind(TimeoutError()) == "TimeoutError"
    finally:
        hl_whales_logger.OUT, hl_whales_logger.post, hl_whales_logger.PAUSE = out0, post0, pause0
        hl_whales_logger.time.sleep = sleep0
        shutil.rmtree(tmp)
    print("ok hl roles: known roles reused (userRole only for new addresses), 429 retried 1 s / 4 s, error kind recorded")


def test_compact():
    tmp = tempfile.mkdtemp()
    try:
        for name in ("positions_2026-10.jsonl", "positions_2026-11.jsonl", "positions_2026-12.jsonl", "agg_2026-10.csv"):
            with open(os.path.join(tmp, name), "w") as f:
                f.write('{"a": 1}\n' * 1000)
        dry = _util.compact_dir(tmp, r"positions_(\d{4}-\d{2})\.jsonl", lambda m: m.group(1) < "2026-12", dry_run=True)
        assert len(dry) == 2 and os.path.exists(os.path.join(tmp, "positions_2026-10.jsonl"))
        done = _util.compact_dir(tmp, r"positions_(\d{4}-\d{2})\.jsonl", lambda m: m.group(1) < "2026-12")
        names = sorted(os.listdir(tmp))
        assert names == ["agg_2026-10.csv", "positions_2026-10.jsonl.gz", "positions_2026-11.jsonl.gz",
                         "positions_2026-12.jsonl"], names
        assert all(b < a / 10 for _n, a, b in done)
        assert gzip.open(os.path.join(tmp, "positions_2026-10.jsonl.gz"), "rt").read() == '{"a": 1}\n' * 1000
        with open(os.path.join(tmp, "positions_2026-10.jsonl"), "w") as f:          # a late append after compaction
            f.write('{"a": 2}\n')
        _util.compact_dir(tmp, r"positions_(\d{4}-\d{2})\.jsonl", lambda m: m.group(1) < "2026-12")
        txt = gzip.open(os.path.join(tmp, "positions_2026-10.jsonl.gz"), "rt").read()
        assert txt.endswith('{"a": 2}\n') and txt.count("\n") == 1001
    finally:
        shutil.rmtree(tmp)
    print("ok compaction: past months gzipped and verified, current month untouched, late appends merged")


def main():
    test_parsers()
    test_day_file()
    asyncio.run(_stub_streams())
    asyncio.run(_stub_sticky_and_bad_frames())
    test_ibit()
    test_hl()
    test_hl_roles_and_errors()
    test_compact()
    print("ALL LOGGER TESTS PASSED")


if __name__ == "__main__":
    main()
