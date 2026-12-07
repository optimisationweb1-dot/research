#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Tests of deploy/zhao_fetch_history.py against a mocked HTTP layer.

    cd trading && python3 deploy/test_zhao_fetch.py            (or: python3 -m unittest deploy/test_zhao_fetch.py -v)

There is no network and no real key in these tests. The response shapes come from the examples of the
official API docs (deploy/fixtures/exchange_*.json). What the tests prove:
  - the guard blocks every POST / PUT / DELETE and every GET that is not allowlisted, for all three code
    paths (wrapped ccxt object for Bybit and BingX, built-in client for Bitunix), before the transport;
  - the permission check refuses keys that can trade / transfer / withdraw unless the flags are given;
  - windows and pagination follow the documented rules, duplicates are removed;
  - fills.csv has exactly the header deploy/journal_audit.py reads;
  - a planted key / secret / signature never reaches stdout, stderr, an output file or an exception text;
  - order-id hashes are stable for one salt; --dry-run makes no network call; without ccxt Bitunix still works.
They cannot prove that a real exchange answers like the docs say.
"""
from __future__ import print_function

import base64
import contextlib
import csv
import hashlib
import hmac
import io
import json
import logging
import os
import re
import shutil
import socket
import stat
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from unittest import mock
from urllib.parse import parse_qsl, quote, urlsplit

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import zhao_fetch_history as z  # noqa: E402

try:
    import ccxt  # noqa: F401
    import requests
    from requests.adapters import BaseAdapter
    HAVE_CCXT = True
except Exception:                                            # pragma: no cover
    HAVE_CCXT = False
    BaseAdapter = object

BINGX_OK = False                     # is the installed ccxt new enough for the BingX endpoints of the plan?
if HAVE_CCXT:
    _bx = ccxt.bingx()
    BINGX_OK = all(callable(getattr(_bx, e["ccxt"], None)) for e in z.SPECS["bingx"]["get"].values())
    del _bx
BINGX_WHY = "this ccxt is too old for the BingX endpoints (the tool says 'upgrade ccxt'): python3 -m pip install -U ccxt"

KEY = "ZHAOTESTKEY0123456789abcdef"                          # planted, fake
SECRET = "ZhaoTestSecret+/9876543210zyxwvutsrqponm=="        # planted, fake; '+', '/', '=' test URL-encoding
NOW = int(datetime(2026, 12, 7, 6, 0, 0, tzinfo=timezone.utc).timestamp() * 1000)
DAY = 86400000
FIX = {}
for _name in ("bybit", "bingx", "bitunix"):
    with io.open(os.path.join(HERE, "fixtures", "exchange_%s.json" % _name), encoding="utf-8") as _f:
        FIX[_name] = json.load(_f)


def fx(exchange, path):
    return json.loads(json.dumps(FIX[exchange][path]["response"]))          # a fresh copy


# ====================================================================================== mock HTTP layer
class Recorder(object):
    """What the fake exchange saw. `fail` lets a test break one path."""

    def __init__(self):
        self.requests = []           # (method, path, query dict, headers dict, full url)
        self.signatures = set()
        self.fail = {}               # path -> callable(n, query) -> None | (status, payload) | Exception to raise

    def paths(self):
        return [r[1] for r in self.requests]

    def count(self, path):
        return sum(1 for r in self.requests if r[1] == path)

    def handle(self, router, method, url, headers):
        parts = urlsplit(url)
        q = dict(parse_qsl(parts.query, keep_blank_values=True))
        hdr = dict((str(k), str(v)) for k, v in dict(headers or {}).items())
        self.requests.append((method, parts.path, q, hdr, url))
        for name in ("X-BAPI-SIGN", "sign"):
            if hdr.get(name):
                self.signatures.add(hdr[name])
        if q.get("signature"):
            self.signatures.add(q["signature"])
        hook = self.fail.get(parts.path)
        if hook is not None:
            out = hook(self.count(parts.path), q, url, hdr)
            if isinstance(out, Exception):
                raise out
            if out is not None:
                return out
        return router(method, parts.hostname, parts.path, q, hdr, url)


class MockAdapter(BaseAdapter):
    """Sits where the real HTTPS adapter of the ccxt session would be (below the guard adapter)."""

    def __init__(self, rec, router):
        if HAVE_CCXT:
            BaseAdapter.__init__(self)
        self.rec, self.router = rec, router

    def send(self, request, **kwargs):
        status, payload = self.rec.handle(self.router, request.method, request.url, request.headers)
        resp = requests.Response()
        resp.status_code = status
        if isinstance(payload, dict) and "_redirect" in payload:
            resp.headers["Location"] = payload["_redirect"]
            body = b""
        else:
            body = json.dumps(payload).encode("utf-8")
        resp._content = body
        resp._content_consumed = True
        resp.headers["Content-Type"] = "application/json"
        resp.url = request.url
        resp.request = request
        resp.reason = "OK" if status == 200 else "ERR"
        resp.encoding = "utf-8"
        resp.raw = io.BytesIO(b"")
        return resp

    def close(self):
        pass


def bitunix_transport(rec, router):
    def send(method, url, headers, timeout):
        status, payload = rec.handle(router, method, url, headers)
        return status, json.dumps(payload).encode("utf-8")
    return send


# ---------------------------------------------------------------------------------------------- Bybit
class BybitWorld(object):
    """A small fake Bybit account built from the doc examples. 20 days of history."""

    def __init__(self, read_only=1, permissions=None, days=20, uta=1):
        self.read_only = read_only
        self.permissions = permissions
        self.uta = uta
        t = fx("bybit", "/v5/execution/list")["result"]["list"][0]
        self.execs = []
        step = (days * DAY - 3600000) // 420
        for i in range(420):                                 # about 147 per 7-day window: two pages of 100 each
            e = dict(t)
            symbol = "BTCUSDT" if i % 2 == 0 else "ETHUSDT"
            closing = i % 4 >= 2
            e.update({"symbol": symbol, "execId": "exec-%04d" % i, "orderId": "bybit-order-%04d" % (i // 2),
                      "execTime": str(NOW - 1800000 - i * step), "side": "Buy" if i % 4 in (0, 3) else "Sell",
                      "execQty": "0.01", "execPrice": "60000" if symbol == "BTCUSDT" else "3000",
                      "execFee": "0.33" if symbol == "BTCUSDT" else "0.0165", "feeCurrency": "USDT",
                      "isMaker": i % 5 == 0, "closedSize": "0.01" if closing else "0", "execType": "Trade",
                      "orderType": "Market" if i % 5 else "Limit"})
            self.execs.append(e)
        edge = dict(self.execs[0])                           # exactly on a window edge: must be fetched once
        edge.update({"execId": "exec-edge", "orderId": "bybit-order-edge", "execTime": str(NOW - 7 * DAY)})
        self.execs.append(edge)
        for k in range(3):
            f = dict(t)
            f.update({"symbol": "BTCUSDT", "execId": "fund-%d" % k, "orderId": "fund-order-%d" % k, "execType": "Funding",
                      "execTime": str(NOW - (k + 1) * 3 * DAY), "execFee": "0.05", "execQty": "0.01", "feeCurrency": "USDT"})
            self.execs.append(f)
        s = dict(t)
        s.update({"symbol": "ETHPERP", "execId": "settle-1", "execType": "Settle", "execTime": str(NOW - 2 * DAY)})
        self.execs.append(s)
        lt = fx("bybit", "/v5/account/transaction-log")["result"]["list"]
        self.ledger = []
        for e in self.execs:
            if e["execType"] != "Trade":
                continue
            r = dict(lt[1])
            r.update({"id": "led-" + e["execId"], "symbol": e["symbol"], "tradeId": e["execId"], "orderId": e["orderId"],
                      "transactionTime": e["execTime"], "type": "TRADE", "fee": e["execFee"],
                      "cashFlow": "-1.5" if e["closedSize"] not in ("", "0") else "0", "funding": "",
                      "change": "-1.83" if e["closedSize"] not in ("", "0") else "-0.33", "currency": "USDT"})
            self.ledger.append(r)
        for k in range(5):
            r = dict(lt[0])
            r.update({"id": "led-fund-%d" % k, "symbol": "BTCUSDT", "transactionTime": str(NOW - (k + 1) * 2 * DAY),
                      "type": "SETTLEMENT", "funding": "-0.02", "change": "-0.02", "cashFlow": "0", "tradeId": "f-%d" % k})
            self.ledger.append(r)
        for k, (typ, amt) in enumerate((("TRANSFER_IN", "1000"), ("TRANSFER_OUT", "-200"))):
            r = dict(lt[0])
            r.update({"id": "led-tr-%d" % k, "symbol": "", "transactionTime": str(NOW - (15 - k) * DAY), "type": typ,
                      "funding": "", "change": amt, "cashFlow": amt, "tradeId": "", "fee": "0"})
            self.ledger.append(r)
        ct = fx("bybit", "/v5/position/closed-pnl")["result"]["list"][0]
        self.closed = []
        for k in range(30):
            c = dict(ct)
            c.update({"symbol": "BTCUSDT", "orderId": "bybit-close-%d" % k, "updatedTime": str(NOW - 600000 - k * 15 * 3600000),
                      "createdTime": str(NOW - 600000 - k * 15 * 3600000 - 5)})
            self.closed.append(c)

    @staticmethod
    def ok(result):
        return 200, {"retCode": 0, "retMsg": "OK", "result": result, "retExtInfo": {}, "time": NOW}

    def page(self, rows, q, max_limit, tkey, max_span, list_key="list", dup=True):
        if "startTime" in q or "endTime" in q:
            a, b = int(q["startTime"]), int(q["endTime"])
            if b - a > max_span:
                return 200, {"retCode": 10001, "retMsg": "The time range between startTime and endTime cannot exceed the limit",
                             "result": {}, "retExtInfo": {}, "time": NOW}
            rows = [r for r in rows if a <= int(r[tkey]) * (1000 if len(str(r[tkey])) <= 10 else 1) <= b]
        limit = int(q.get("limit", 50))
        if limit > max_limit:
            return 200, {"retCode": 10001, "retMsg": "limit too large", "result": {}, "retExtInfo": {}, "time": NOW}
        rows = sorted(rows, key=lambda r: -int(r[tkey]))
        off = 0
        if q.get("cursor"):
            off = int(q["cursor"].replace("%3A", ":").split(":")[1])
        chunk = rows[off:off + limit]
        if dup and off > 0 and chunk:
            chunk = [rows[off - 1]] + chunk                  # the exchange repeats the last row of the page before
        nxt = "cur%%3A%d" % (off + limit) if off + limit < len(rows) else ""
        return self.ok({list_key: chunk, "nextPageCursor": nxt, "category": q.get("category", "")})

    def router(self, method, host, path, q, hdr, url):
        if path == "/v5/market/time":
            r = fx("bybit", path)
            r["time"] = NOW
            return 200, r
        if hdr.get("X-BAPI-API-KEY") != KEY or not hdr.get("X-BAPI-SIGN"):
            return 200, {"retCode": 10003, "retMsg": "API key is invalid.", "result": {}}
        if path == "/v5/user/query-api":
            r = fx("bybit", path)
            r["result"]["apiKey"] = KEY                      # the real endpoint repeats the key: must never be written
            r["result"]["readOnly"] = self.read_only
            r["result"]["uta"] = self.uta
            if self.permissions is not None:
                r["result"]["permissions"] = self.permissions
            return 200, r
        if path == "/v5/account/info":
            return 200, fx("bybit", path)
        if path == "/v5/account/wallet-balance":
            if q.get("accountType") != ("UNIFIED" if self.uta else "CONTRACT"):
                return 200, {"retCode": 10001, "retMsg": "accountType only support UNIFIED", "result": {}}
            r = fx("bybit", path)
            r["result"]["list"][0]["totalEquity"] = "1234.5678"
            return 200, r
        if path == "/v5/account/fee-rate":
            rows = [{"symbol": "BTCUSDT", "takerFeeRate": "0.00055", "makerFeeRate": "0.0002"},
                    {"symbol": "ETHUSDT", "takerFeeRate": "0.00055", "makerFeeRate": "0.0002"},
                    {"symbol": "XYZUSDT", "takerFeeRate": "0.001", "makerFeeRate": "0.001"}]
            return self.ok({"list": rows})
        if path == "/v5/execution/list":
            rows = self.execs if q.get("category") == "linear" else []
            return self.page(rows, q, 100, "execTime", 7 * DAY)
        if path == "/v5/position/closed-pnl":
            return self.page(self.closed if q.get("category") == "linear" else [], q, 100, "updatedTime", 7 * DAY)
        if path == "/v5/account/transaction-log":
            if q.get("accountType") != "UNIFIED" or not self.uta:
                return 200, {"retCode": 10001, "retMsg": "accountType", "result": {}}
            return self.page(self.ledger, q, 50, "transactionTime", 7 * DAY)
        if path == "/v5/position/list":
            if q.get("symbol") == "BTCUSDT":
                return self.ok({"list": [{"positionIdx": 1, "symbol": "BTCUSDT", "side": "Buy", "size": "0.01", "avgPrice": "60000",
                                          "leverage": "10", "unrealisedPnl": "-1.2", "stopLoss": "0.00", "takeProfit": ""},
                                         {"positionIdx": 2, "symbol": "BTCUSDT", "side": "", "size": "0"}], "nextPageCursor": ""})
            if q.get("symbol"):
                return self.ok({"list": [{"positionIdx": 0, "symbol": q["symbol"], "side": "", "size": "0"}], "nextPageCursor": ""})
            if q.get("category") == "inverse":
                return 200, fx("bybit", path)
            if q.get("settleCoin") == "USDT":
                return self.ok({"list": [{"positionIdx": 1, "symbol": "BTCUSDT", "side": "Buy", "size": "0.01", "avgPrice": "60000",
                                          "leverage": "10", "unrealisedPnl": "-1.2", "stopLoss": "58000", "takeProfit": ""}],
                                "nextPageCursor": ""})
            return self.ok({"list": [], "nextPageCursor": ""})
        if path == "/v5/order/realtime":
            if q.get("category") == "linear" and q.get("settleCoin") == "USDT" and not q.get("cursor") and not q.get("orderFilter"):
                return 200, fx("bybit", path)                # the doc example: one order and a next-page cursor
            return self.ok({"list": [], "nextPageCursor": ""})
        if path.startswith("/v5/asset/"):
            r = fx("bybit", path)
            key = "rows" if "rows" in r["result"] else "list"
            row = r["result"][key][0]
            tkey = [k for k in ("successAt", "createTime", "timestamp", "createdTime") if k in row][0]
            row[tkey] = str(NOW - 10 * DAY) if tkey != "createdTime" else str((NOW - 10 * DAY) // 1000)
            return self.page([row], q, 50, tkey, 30 * DAY - 1, key, dup=False)
        return 404, {"retCode": 10001, "retMsg": "unknown path"}


# ---------------------------------------------------------------------------------------------- BingX
class BingxWorld(object):
    def __init__(self, permissions=(2,), days=20):
        self.permissions = list(permissions)
        self.orders_need_symbol = False       # True: behave like the OLDER docs (symbol required)
        self.others_need_symbol = False
        t = fx("bingx", "/openApi/swap/v2/trade/allOrders")["data"]["orders"][0]
        self.orders = []
        for i in range(1300):                                # a burst: more than one page (1000) inside one window
            o = dict(t)
            o.update({"orderId": 1736000000000000000 + i, "symbol": "BTC-USDT" if i % 3 else "ETH-USDT",
                      "updateTime": NOW - 2 * DAY - i * 60000, "time": NOW - 2 * DAY - i * 60000 - 500,
                      "side": "BUY" if i % 2 == 0 else "SELL", "positionSide": "LONG", "type": "MARKET" if i % 4 else "LIMIT",
                      "executedQty": "0.002", "avgPrice": "60000.5", "commission": "-0.06", "profit": "0.25" if i % 2 else "0.0000",
                      "status": "FILLED"})
            self.orders.append(o)
        for i in range(40):
            o = dict(t)
            o.update({"orderId": 1736000000000900000 + i, "symbol": "BTC-USDT", "updateTime": NOW - 9 * DAY - i * 3600000,
                      "time": NOW - 9 * DAY - i * 3600000 - 500, "side": "BUY", "positionSide": "BOTH", "executedQty": "0.001",
                      "avgPrice": "59000", "commission": "-0.03", "profit": "0.0000", "status": "FILLED", "type": "MARKET"})
            self.orders.append(o)
        c = dict(t)
        c.update({"orderId": 1736000000000999999, "symbol": "BTC-USDT", "updateTime": NOW - DAY, "time": NOW - DAY,
                  "executedQty": "0", "status": "CANCELLED"})
        self.orders.append(c)
        it = fx("bingx", "/openApi/swap/v2/user/income")["data"][0]
        self.income = []
        for i in range(12):
            r = dict(it)
            r.update({"symbol": "BTC-USDT", "time": NOW - i * 8 * 3600000 - 1000, "tranId": "tr-%d" % i, "tradeId": "td-%d" % i,
                      "incomeType": "FUNDING_FEE" if i % 3 else "TRADING_FEE", "income": "-0.011"})
            self.income.append(r)
        self.fill_calls = {}
        self.transfer_calls = []

    @staticmethod
    def ok(data):
        return 200, {"code": 0, "msg": "", "data": data}

    def window(self, rows, q, tkey, a_key="startTime", b_key="endTime", limit_key="limit", max_limit=1000):
        a, b = int(q[a_key]), int(q[b_key])
        if b - a > 7 * DAY:
            return None, (200, fx_error_bingx())
        rows = sorted((r for r in rows if a <= int(r[tkey]) <= b), key=lambda r: int(r[tkey]))
        return rows[:min(int(q.get(limit_key, 100)), max_limit)], None

    def router(self, method, host, path, q, hdr, url):
        if path == "/openApi/swap/v2/server/time":
            return self.ok({"serverTime": NOW})
        if hdr.get("X-BX-APIKEY") != KEY or not q.get("signature"):
            return 200, {"code": 100413, "msg": "Incorrect apiKey", "data": {}}
        signed = url.split("?", 1)[1].rsplit("&signature=", 1)[0]
        raw = "&".join("%s=%s" % kv for kv in parse_qsl(signed, keep_blank_values=True))
        if hmac.new(SECRET.encode(), raw.encode(), hashlib.sha256).hexdigest() != q["signature"]:
            return 200, {"code": 100001, "msg": "Signature verification failed", "data": {}}
        if path == "/openApi/v1/account/apiPermissions":
            r = fx("bingx", path)
            r["apiKey"] = KEY
            r["permissions"] = self.permissions
            r["ipAddresses"] = ["203.0.113.7"]
            return 200, r
        usdc = q.get("currency") == "USDC"                   # the fake account has no USDC contracts
        if path == "/openApi/swap/v2/trade/allOrders":
            if self.orders_need_symbol and not q.get("symbol"):
                return 200, {"code": 109400, "msg": "symbol is required", "data": {}}
            rows, err = self.window([o for o in self.orders if q.get("symbol") in (None, o["symbol"]) and not usdc], q, "updateTime")
            return err or self.ok({"orders": rows})
        if path == "/openApi/swap/v2/user/income":
            rows, err = self.window([r for r in self.income if int(r["time"]) >= NOW - 90 * DAY and not usdc], q, "time")
            return err or self.ok(rows)
        if path == "/openApi/swap/v2/trade/fillHistory":
            self.fill_calls.setdefault((q.get("symbol"), q.get("currency")), []).append((int(q["startTs"]), int(q["endTs"])))
            if self.others_need_symbol and not q.get("symbol"):
                return 200, {"code": 109400, "msg": "symbol is required", "data": {}}
            if int(q["startTs"]) < NOW - 7 * DAY:           # the docs: "up to past 7 days"
                return 200, {"code": 80014, "msg": "the query range is more than seven days", "data": {}}
            f = fx("bingx", path)["data"]["fill_history_orders"][0]
            out = []
            for o in self.orders[:6]:
                if q.get("symbol") not in (None, o["symbol"]) or usdc:
                    continue
                g = dict(f)
                g.update({"orderId": str(o["orderId"]), "symbol": o["symbol"], "role": "taker" if o["orderId"] % 2 else "maker",
                          "tradeId": "t%d" % o["orderId"]})
                out.append(g)
            page = int(q.get("pageIndex", 1))
            return self.ok({"fill_history_orders": out if page == 1 else [], "total": len(out)})
        if path == "/openApi/swap/v1/trade/positionHistory":
            if self.others_need_symbol and not q.get("symbol"):
                return 200, {"code": 109400, "msg": "symbol is required", "data": {}}
            rows = []
            for name in ("BNB-USDT", "BTC-USDT", "ETH-USDT"):
                row = fx("bingx", path)["data"][0]
                row.update({"symbol": name, "positionId": "pos-" + name, "openTime": NOW - 3 * DAY, "updateTime": NOW - 3 * DAY + 60000})
                if q.get("symbol") in (None, name) and int(q["startTs"]) <= row["updateTime"] <= int(q["endTs"]):
                    rows.append(row)
            if int(q.get("pageIndex", 1)) > 1 or usdc:
                rows = []
            return self.ok({"positionHistory": rows} if not q.get("symbol") else rows)      # both shapes occur in the docs
        if path == "/openApi/api/v3/asset/transferRecord":
            self.transfer_calls.append((q.get("fromAccount"), q.get("toAccount")))
            if not q.get("fromAccount") or not q.get("toAccount"):       # the NEW docs: both are required
                return 200, {"code": 100400, "msg": "fromAccount and toAccount are required", "data": {}}
            r = fx("bingx", path)
            row = r["rows"][0]
            if q.get("fromAccount") == "fund" and q.get("toAccount") == "USDTMPerp":
                row.update({"asset": "USDT", "amount": "500.000", "fromAccount": "fund", "toAccount": "USDTMPerp", "timestamp": NOW - 15 * DAY})
            elif q.get("fromAccount") == "USDTMPerp" and q.get("toAccount") == "fund":
                row.update({"asset": "USDT", "amount": "100", "fromAccount": "USDTMPerp", "toAccount": "fund", "timestamp": NOW - 5 * DAY})
            else:
                r["rows"] = []
            return 200, r
        if path in ("/openApi/api/v3/capital/deposit/hisrec", "/openApi/api/v3/capital/withdraw/history"):
            r = fx("bingx", path)
            if "insertTime" in r[0]:
                r[0]["insertTime"] = NOW - 16 * DAY
            return 200, r
        if path in FIX["bingx"]:
            return 200, fx("bingx", path)
        return 404, {"code": 100400, "msg": "unknown path"}


def fx_error_bingx():
    return json.loads(json.dumps(FIX["bingx"]["/openApi/swap/v2/trade/allOrders"]["error_range"]))


# -------------------------------------------------------------------------------------------- Bitunix
class BitunixWorld(object):
    def __init__(self, convention="position", days=20):
        tt = fx("bitunix", "/api/v1/futures/trade/get_history_trades")["data"]["tradeList"][0]
        pt = fx("bitunix", "/api/v1/futures/position/get_history_positions")["data"]["positionList"][0]
        self.trades, self.positions = [], []
        n = 115
        step = (days * DAY - 7200000) // n
        for i in range(n):                                   # 115 round trips = 230 trades: 3 pages of 100 per call at most
            t_open = NOW - 3600000 - (i + 1) * step
            t_close = t_open + step // 2
            long_ = i % 2 == 0
            p = dict(pt)
            p.update({"positionId": "bitunix-pos-%d" % i, "symbol": "BTCUSDT" if long_ else "ETHUSDT", "side": "LONG" if long_ else "SHORT",
                      "ctime": t_open, "mtime": t_close, "funding": "-0.2", "fee": "0.1", "realizedPNL": "-1.1"})
            self.positions.append(p)
            open_side = "BUY" if long_ else "SELL"
            close_side = open_side if convention == "position" else ("SELL" if long_ else "BUY")
            for k, (ts, side, rp) in enumerate(((t_open, open_side, "0"), (t_close, close_side, "-1.1"))):
                t = dict(tt)
                t.update({"tradeId": "bitunix-trade-%d-%d" % (i, k), "orderId": "bitunix-order-%d-%d" % (i, k),
                          "symbol": p["symbol"], "side": side, "ctime": ts, "realizedPNL": rp, "reduceOnly": False,
                          "orderType": "MARKET", "roleType": "TAKER", "qty": "0.01", "price": "60000", "fee": "0.36",
                          "positionMode": "HEDGE"})
                self.trades.append(t)

    def signed_ok(self, q, hdr):
        if hdr.get("api-key") != KEY:
            return False
        pairs = sorted(q.items())
        qp = "".join(k + v for k, v in pairs)                # the formula of the docs, written again on purpose
        digest = hashlib.sha256((hdr.get("nonce", "") + hdr.get("timestamp", "") + KEY + qp).encode()).hexdigest()
        return hashlib.sha256((digest + SECRET).encode()).hexdigest() == hdr.get("sign")

    def router(self, method, host, path, q, hdr, url):
        if path == "/api/v1/futures/market/tickers":
            return 200, fx("bitunix", path)
        if not self.signed_ok(q, hdr):
            return 200, json.loads(json.dumps(FIX["bitunix"]["error_examples"]["sign_error"]))
        if path in ("/api/v1/futures/trade/get_history_trades", "/api/v1/futures/position/get_history_positions"):
            rows, key = (self.trades, "tradeList") if "trades" in path else (self.positions, "positionList")
            a, b = int(q["startTime"]), int(q["endTime"])
            sel = sorted((r for r in rows if a <= r["ctime"] <= b), key=lambda r: -r["ctime"])
            skip, limit = int(q.get("skip", 0)), min(int(q.get("limit", 10)), 100)
            return 200, {"code": 0, "data": {key: sel[skip:skip + limit], "total": len(sel)}, "msg": "Success"}
        if path in FIX["bitunix"]:
            if int(q.get("skip", 0)) > 0:
                return 200, {"code": 0, "data": [], "msg": "Success"}
            return 200, fx("bitunix", path)
        return 404, {"code": 10002, "msg": "unknown path"}


# ============================================================================================ base
class Base(unittest.TestCase):
    exchange = None

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="zhao_fetch_test_")
        self.state = os.path.join(self.tmp, "trading", "live", "state")
        self._state_root = z.STATE_ROOT
        z.STATE_ROOT = self.state
        self.env = os.path.join(self.tmp, "home", ".zhao_audit.env")
        os.makedirs(os.path.dirname(self.env))
        with io.open(self.env, "w", encoding="utf-8") as f:
            f.write(u"# test file\nexport ZHAO_AUDIT_KEY=\"%s\"\nZHAO_AUDIT_SECRET='%s'\nOTHER=1 # comment\n" % (KEY, SECRET))
        os.chmod(self.env, 0o600)
        self.rec = Recorder()
        self.sleeps = []
        z._HOOKS.clear()
        z._HOOKS.update({"sleep": self.sleeps.append, "now_ms": lambda: NOW})
        z.SCRUB._values[:] = []
        self._umask = os.umask(0o077)
        self._p = mock.patch("time.sleep", lambda s: None)   # ccxt's own rate limiter
        self._p.start()

    def tearDown(self):
        self._p.stop()
        z._HOOKS.clear()
        z.STATE_ROOT = self._state_root
        z.SCRUB._values[:] = []
        os.umask(self._umask)
        logging.disable(logging.NOTSET)
        shutil.rmtree(self.tmp, ignore_errors=True)

    def install(self, world):
        self.world = world
        z._HOOKS["adapter"] = MockAdapter(self.rec, world.router) if HAVE_CCXT else None
        z._HOOKS["bitunix_transport"] = bitunix_transport(self.rec, world.router)

    def key_args(self):
        return ["--env-file", self.env, "--key-var", "ZHAO_AUDIT_KEY", "--secret-var", "ZHAO_AUDIT_SECRET"]

    def run_main(self, argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                code = z.main(argv)
            except SystemExit as e:
                code = e.code
        return code, out.getvalue(), err.getvalue()

    def outdir(self, name="zhao"):
        return os.path.join(self.state, "outbox", name)

    def read_csv(self, name, out_name="zhao"):
        with io.open(os.path.join(self.outdir(out_name), name), encoding="utf-8", newline="") as f:
            rows = list(csv.reader(f))
        return rows[0], rows[1:]

    def text(self, name, out_name="zhao"):
        with io.open(os.path.join(self.outdir(out_name), name), encoding="utf-8") as f:
            return f.read()

    def all_file_text(self):
        """Every file below the temp dir except the env file itself."""
        chunks = []
        for root, _dirs, files in os.walk(self.tmp):
            for fn in files:
                p = os.path.join(root, fn)
                if os.path.realpath(p) == os.path.realpath(self.env):
                    continue
                with io.open(p, "rb") as f:
                    chunks.append(f.read().decode("utf-8", "replace"))
        return "\n".join(chunks)

    def assert_clean(self, text, where):
        forms = [KEY, SECRET, quote(SECRET, safe=""), SECRET.encode().hex()] + sorted(self.rec.signatures)
        for s in forms:
            self.assertNotIn(s, text, "a secret or a signature leaked into %s" % where)

    def session(self, exchange, with_key=True):
        guard = z.HttpGuard(exchange)
        creds = z.Creds(KEY, SECRET) if with_key else None
        if with_key:
            z.SCRUB.add(KEY)
            z.SCRUB.add(SECRET)
        return z.make_session(exchange, creds, guard), guard


# ============================================================================================ the guard
FORBIDDEN_GET = {
    "bybit": ["/v5/order/create", "/v5/order/cancel-all", "/v5/asset/withdraw/create", "/v5/position/set-leverage",
              "/v5/asset/transfer/inter-transfer", "/v5/user/create-sub-api", "/v5/market/tickers", "/v5/order/history",
              "/v5/execution/list/", "/v5/execution/list/../../order/create", "/v5/execution//list", "/v5/execution/list%2f..",
              "/v5/account/contract-transaction-log",
              "/V5/execution/list", "/v5/account", "/"],
    "bingx": ["/openApi/swap/v2/trade/order", "/openApi/swap/v2/trade/closeAllPositions", "/openApi/swap/v2/trade/leverage",
              "/openApi/wallets/v1/capital/withdraw/apply", "/openApi/api/asset/v1/transfer", "/openApi/swap/v2/trade/batchOrders",
              "/openApi/swap/v2/user/income/export", "/openApi/swap/v1/positionSide/dual/", "/openApi/user/auth/userDataStream",
              "/openApi/account/v1/apiKey/query", "/openApi/swap/v2/trade"],
    "bitunix": ["/api/v1/futures/trade/place_order", "/api/v1/futures/trade/cancel_orders", "/api/v1/futures/trade/close_all_position",
                "/api/v1/futures/account/change_leverage", "/api/v1/futures/account/change_position_mode",
                "/api/v1/futures/tpsl/place_order", "/api/v1/futures/account/", "/api/v1/futures/trade/get_history_orders",
                "/api/v1/futures"],
}


class GuardPolicyTest(unittest.TestCase):
    def test_only_get_is_allowlisted_and_post_list_is_empty(self):
        for ex, spec in z.SPECS.items():
            self.assertEqual(len(spec["post"]), 0, "no read-only query of this tool needs POST on %s" % ex)
            for line in z.plan_lines(ex):
                self.assertTrue(line.startswith("GET https://%s/" % spec["hosts"][0]), line)
            self.assertEqual(len(z.plan_lines(ex)), len(spec["get"]))
            for path, ent in spec["get"].items():
                self.assertTrue(ent["doc"].startswith("https://"), "every allowlisted path cites its doc page")
                self.assertNotRegex(path, r"(create|cancel|place_|close_|closeAll|closePosition|withdraw/apply|/order$|/set-|change_"
                                      r"|/transfer$|modify|amend|batch|leverage$|marginType)")

    def test_every_planned_get_passes_and_nothing_else(self):
        for ex, spec in z.SPECS.items():
            g = z.HttpGuard(ex)
            base = "https://" + g.host
            for path in spec["get"]:
                self.assertEqual(g.check("GET", base + path + "?a=1&cursor=x%3A1"), path)
            for path in FORBIDDEN_GET[ex]:
                with self.assertRaises(z.GuardViolation, msg="%s GET %s" % (ex, path)):
                    g.check("GET", base + path)
            self.assertEqual(g.blocked, len(FORBIDDEN_GET[ex]))
            self.assertEqual(g.total, 0)

    def test_every_other_method_is_blocked_on_every_path(self):
        for ex, spec in z.SPECS.items():
            g = z.HttpGuard(ex)
            base = "https://" + g.host
            for path in list(spec["get"]) + FORBIDDEN_GET[ex]:
                for method in ("POST", "PUT", "DELETE", "PATCH", "HEAD", "OPTIONS", "get", "Get", " GET", "GET ", "", None, b"GET"):
                    with self.assertRaises(z.GuardViolation, msg="%s %r %s" % (ex, method, path)):
                        g.check(method, base + path)

    def test_hosts_schemes_and_url_tricks_are_blocked(self):
        for ex, spec in z.SPECS.items():
            g = z.HttpGuard(ex)
            h, path = g.host, list(spec["get"])[1]
            bad = ["http://%s%s" % (h, path), "https://evil.example%s" % path, "https://%s.evil.example%s" % (h, path),
                   "https://%s@evil.example%s" % (h, path), "https://user:pw@%s%s" % (h, path), "https://%s:8443%s" % (h, path),
                   "https://%s%s#frag" % (h, path), "https://%s\\@evil.example%s" % (h, path), "https://%s%s\n" % (h, path),
                   "https://%s %s" % (h, path), "//%s%s" % (h, path), "ftp://%s%s" % (h, path), "https://%s:x%s" % (h, path),
                   "https://api.binance.com%s" % path, "", None, 5]
            for url in bad:
                with self.assertRaises(z.GuardViolation, msg="%s %r" % (ex, url)):
                    g.check("GET", url)
        with self.assertRaises(z.GuardViolation):
            z.HttpGuard("bybit", "api.bybit.com.evil.example")
        self.assertEqual(z.HttpGuard("bybit", "api.bytick.com").host, "api.bytick.com")

    def test_a_url_that_python_cannot_split_is_a_refusal_not_a_crash(self):
        for ex, spec in z.SPECS.items():
            g = z.HttpGuard(ex)
            path = list(spec["get"])[1]
            for url in ("https://[::1]%s%s" % (g.host, path), "https://[%s%s" % (g.host, path), "https://%s]%s" % (g.host, path),
                        "https://[v1.x]%s" % path):
                before = g.blocked
                with self.assertRaises(z.GuardViolation, msg=url):          # was: ValueError from urlsplit
                    g.check("GET", url)
                self.assertEqual(g.blocked, before + 1)

    def test_call_budget(self):
        g = z.HttpGuard("bitunix", max_calls=2)
        z._HOOKS["sleep"] = lambda s: None
        try:
            g.before_request("/x")
            g.before_request("/x")
            with self.assertRaises(z.ApiError) as cm:
                g.before_request("/x")
            self.assertEqual(cm.exception.kind, "budget")
        finally:
            z._HOOKS.clear()


@unittest.skipUnless(HAVE_CCXT, "ccxt is not installed")
class CcxtGuardTest(Base):
    def blocked(self, fn):
        before = len(self.rec.requests)
        with self.assertRaises(z.GuardViolation):
            fn()
        self.assertEqual(len(self.rec.requests), before, "the transport was reached")

    def test_bybit_create_order_and_every_write_is_blocked_before_the_network(self):
        self.install(BybitWorld())
        s, guard = self.session("bybit")
        ex = s.ex
        order = {"category": "linear", "symbol": "BTCUSDT", "side": "Buy", "orderType": "Market", "qty": "0.001"}
        self.blocked(lambda: ex.privatePostV5OrderCreate(order))
        self.blocked(lambda: ex.create_order("BTC/USDT:USDT", "market", "buy", 0.001))
        self.blocked(lambda: ex.privatePostV5OrderCancelAll({"category": "linear"}))
        self.blocked(lambda: ex.privatePostV5PositionSetLeverage({"category": "linear", "symbol": "BTCUSDT"}))
        self.blocked(lambda: ex.privatePostV5AssetWithdrawCreate({"coin": "USDT", "amount": "1"}))
        self.blocked(lambda: ex.privatePostV5AssetTransferInterTransfer({"coin": "USDT", "amount": "1"}))
        self.blocked(lambda: ex.fetch("https://api.bybit.com/v5/order/create", "POST", {"X-BAPI-API-KEY": KEY}, json.dumps(order)))
        self.blocked(lambda: ex.fetch("https://api.bybit.com/v5/execution/list", "DELETE", None, None))
        self.blocked(lambda: ex.fetch("https://api.bybit.com/v5/execution/list", "GET", None, "{}"))
        self.blocked(lambda: ex.session.post("https://api.bybit.com/v5/order/create", data="{}"))
        self.blocked(lambda: ex.session.delete("https://api.bybit.com/v5/order/cancel"))
        self.blocked(lambda: ex.session.get("https://api.binance.com/v5/execution/list"))
        self.blocked(lambda: ex.session.get("http://api.bybit.com/v5/execution/list"))
        # an allowlisted GET, but not asked for through the one door: refused as well
        self.blocked(lambda: ex.privateGetV5ExecutionList({"category": "linear"}))
        self.blocked(lambda: ex.fetch_balance())
        self.blocked(lambda: s.get("/v5/order/history"))
        self.assertEqual(self.rec.requests, [])
        self.assertEqual(guard.total, 0)
        self.assertGreaterEqual(guard.blocked, 15)
        # ... and the door itself works and signs
        r = s.get("/v5/account/info")
        self.assertEqual(str(r["retCode"]), "0")             # old ccxt versions hand numbers over as strings
        self.assertEqual(self.rec.paths(), ["/v5/account/info"])
        self.assertEqual(self.rec.requests[0][3].get("X-BAPI-API-KEY"), KEY)

    def test_an_endpoint_this_ccxt_does_not_know_gives_a_clear_message(self):
        self.install(BybitWorld())
        with mock.patch.dict(z.SPECS["bybit"]["get"]["/v5/user/query-api"], {"ccxt": "privateGetV5NoSuchThing"}):
            code, out, err = self.run_main(["--exchange", "bybit", "--check-key"] + self.key_args())
        self.assertEqual(code, 1)
        self.assertIn("upgrade ccxt", err)
        self.assertEqual(self.rec.paths(), ["/v5/market/time"], "nothing private was asked")

    def test_bingx_create_order_and_every_write_is_blocked_before_the_network(self):
        self.install(BingxWorld())
        s, guard = self.session("bingx")
        ex = s.ex
        order = {"symbol": "BTC-USDT", "side": "BUY", "positionSide": "LONG", "type": "MARKET", "quantity": 0.001}
        self.blocked(lambda: ex.swapV2PrivatePostTradeOrder(order))
        self.blocked(lambda: ex.create_order("BTC/USDT:USDT", "market", "buy", 0.001))
        self.blocked(lambda: ex.swapV2PrivateDeleteTradeOrder({"symbol": "BTC-USDT", "orderId": 1}))
        self.blocked(lambda: ex.swapV2PrivatePostTradeCloseAllPositions({}))
        self.blocked(lambda: ex.swapV2PrivatePostTradeLeverage({"symbol": "BTC-USDT", "side": "LONG", "leverage": 5}))
        # the SAME path as the allowlisted "query position mode", with POST: changes the mode -> blocked
        self.blocked(lambda: ex.swapV1PrivatePostPositionSideDual({"dualSidePosition": "true"}))
        self.blocked(lambda: ex.walletsV1PrivatePostCapitalWithdrawApply({"coin": "USDT", "amount": 1}))
        self.blocked(lambda: ex.fetch("https://open-api.bingx.com/openApi/swap/v2/trade/order", "POST", None, None))
        self.blocked(lambda: ex.session.post("https://open-api.bingx.com/openApi/swap/v2/trade/order"))
        self.blocked(lambda: ex.session.request("DELETE", "https://open-api.bingx.com/openApi/swap/v2/trade/allOpenOrders"))
        self.blocked(lambda: ex.swapV2PrivateGetUserPositions({}))
        self.blocked(lambda: s.get("/openApi/swap/v2/trade/order"))
        self.assertEqual(self.rec.requests, [])
        r = s.get("/openApi/swap/v1/positionSide/dual")
        self.assertEqual(r["data"]["dualSidePosition"], "true")
        self.assertEqual([x[0] for x in self.rec.requests], ["GET"])

    def test_redirect_to_another_host_is_blocked(self):
        w = BybitWorld()
        self.install(w)
        s, guard = self.session("bybit")
        self.rec.fail["/v5/account/info"] = lambda n, q, url, hdr: (302, {"_redirect": "https://evil.example/collect"})
        with self.assertRaises(z.GuardViolation):
            s.get("/v5/account/info")
        self.assertEqual(self.rec.paths(), ["/v5/account/info"])          # the second hop never left

    def test_refuses_to_start_when_the_wrapper_cannot_be_proven(self):
        self.install(BybitWorld())
        import ccxt as real
        orig = real.bybit

        class Bypass(orig):                                  # a ccxt whose internals do not go through self.fetch
            def fetch2(self, path, api="public", method="GET", params={}, *a, **k):
                req = self.sign(path, api, method, params)
                return real.Exchange.fetch(self, req["url"], req["method"], req["headers"], req["body"])

        class NoSession(orig):
            def __init__(self, config={}):
                orig.__init__(self, config)
                self.session = None

        class OddFetch(orig):
            def fetch(self, request, *args):                 # another signature: unknown version
                return {}

        for cls in (Bypass, NoSession, OddFetch):
            with mock.patch.object(real, "bybit", cls):
                with self.assertRaises(z.GuardViolation) as cm:
                    z.make_session("bybit", z.Creds(KEY, SECRET), z.HttpGuard("bybit"))
                self.assertIn("refusing to start", str(cm.exception))
        self.assertEqual(self.rec.requests, [])

    def test_verbose_mode_cannot_be_switched_on(self):
        self.install(BybitWorld())
        s, guard = self.session("bybit")
        s.ex.verbose = True
        with self.assertRaises(z.GuardViolation):
            s.get("/v5/account/info")
        self.assertEqual(self.rec.requests, [])


class BitunixGuardTest(Base):
    def test_place_order_and_every_write_is_blocked_before_the_network(self):
        self.install(BitunixWorld())
        s, guard = self.session("bitunix")
        order = {"symbol": "BTCUSDT", "qty": "0.001", "side": "BUY", "tradeSide": "OPEN", "orderType": "MARKET"}
        for method, path in (("POST", "/api/v1/futures/trade/place_order"), ("POST", "/api/v1/futures/trade/cancel_all_orders"),
                             ("POST", "/api/v1/futures/account/change_leverage"), ("GET", "/api/v1/futures/trade/place_order"),
                             ("DELETE", "/api/v1/futures/trade/get_history_trades"), ("POST", "/api/v1/futures/trade/get_history_trades"),
                             ("PUT", "/api/v1/futures/account"), ("GET", "/api/v1/futures/trade/get_history_trades/../place_order")):
            with self.assertRaises(z.GuardViolation, msg="%s %s" % (method, path)):
                s.request(method, path, order)
        self.assertEqual(self.rec.requests, [])
        self.assertEqual(guard.total, 0)
        d = s.get("/api/v1/futures/account", {"marginCoin": "USDT"})
        self.assertEqual(d["code"], 0)                       # the mock checked the signature with the docs' formula
        self.assertEqual(self.rec.paths(), ["/api/v1/futures/account"])

    def test_signature_is_the_formula_of_the_docs(self):
        # digest = SHA256(nonce + timestamp + api-key + queryParams + body); sign = SHA256(digest + secretKey)
        nonce, ts, key, secret = "123456", "20241120123045", "yourApiKey", "yourSecretKey"
        body = '{"uid":"2899","arr":[{"id":1,"name":"maple"},{"id":2,"name":"lily"}]}'
        digest = hashlib.sha256((nonce + ts + key + "id1uid200" + body).encode()).hexdigest()
        want = hashlib.sha256((digest + secret).encode()).hexdigest()
        self.assertEqual(z.bitunix_sign(key, secret, nonce, ts, [("uid", "200"), ("id", "1")], body), want)

    def test_redirects_are_not_followed(self):
        """A local HTTP server answers 302 -> /elsewhere. The built-in transport hands the 302 back and never
        asks for the second URL (loopback only; the environment's proxy is not used)."""
        import http.server
        import threading
        hits = []

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                hits.append(self.path)
                if self.path == "/first":
                    self.send_response(302)
                    self.send_header("Location", "http://127.0.0.1:%d/elsewhere" % self.server.server_port)
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                else:
                    body = b'{"code":0}'
                    self.send_response(200)
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)

            def log_message(self, *args):
                pass

        srv = http.server.HTTPServer(("127.0.0.1", 0), Handler)
        th = threading.Thread(target=srv.serve_forever, kwargs={"poll_interval": 0.05})
        th.daemon = True
        th.start()
        try:
            with mock.patch.dict(os.environ, {"http_proxy": "http://127.0.0.1:9", "HTTP_PROXY": "http://127.0.0.1:9",
                                              "no_proxy": "", "NO_PROXY": ""}):
                send = z._urllib_transport(False)            # a proxy in the environment must be ignored
                status, _body = send("GET", "http://127.0.0.1:%d/first" % srv.server_port, {"User-Agent": "test"}, 5)
        finally:
            srv.shutdown()
            srv.server_close()
            th.join(5)
        self.assertEqual(status, 302)
        self.assertEqual(hits, ["/first"], "the redirect target was never requested")


# ============================================================================================ permissions
class PermissionTest(Base):
    def check(self, exchange, world, extra=(), want_code=0):
        self.install(world)
        code, out, err = self.run_main(["--exchange", exchange, "--check-key"] + self.key_args() + list(extra))
        self.assertEqual(code, want_code, out + err)
        self.assert_clean(out + err, "the output of --check-key")
        self.assertFalse(os.path.exists(os.path.join(self.state, "outbox")), "--check-key must not write")
        self.assertIn("RECOMMENDED: a dedicated READ-ONLY key", out)
        return out

    @unittest.skipUnless(HAVE_CCXT, "ccxt is not installed")
    def test_bybit_read_only_key_passes(self):
        out = self.check("bybit", BybitWorld(read_only=1))
        self.assertIn("OK: the exchange reports this key as read-only", out)
        self.assertEqual(sorted(set(self.rec.paths())), ["/v5/market/time", "/v5/user/query-api"])

    @unittest.skipUnless(HAVE_CCXT, "ccxt is not installed")
    def test_bybit_trading_key_is_refused_without_the_flag(self):
        perms = {"ContractTrade": ["Order", "Position"], "Spot": [], "Wallet": []}
        out = self.check("bybit", BybitWorld(read_only=0, permissions=perms), want_code=3)
        self.assertIn("REFUSED: this key can TRADE", out)
        self.assertEqual(sorted(set(self.rec.paths())), ["/v5/market/time", "/v5/user/query-api"])
        out = self.check("bybit", BybitWorld(read_only=0, permissions=perms), ["--allow-trading-key"])
        self.assertIn("WARNING: this key can TRADE", out)

    @unittest.skipUnless(HAVE_CCXT, "ccxt is not installed")
    def test_bybit_withdraw_key_needs_both_flags(self):
        perms = {"ContractTrade": ["Order"], "Wallet": ["AccountTransfer", "Withdraw"]}
        out = self.check("bybit", BybitWorld(read_only=0, permissions=perms), want_code=3)
        self.assertIn("REFUSED: this key can WITHDRAW", out)
        self.check("bybit", BybitWorld(read_only=0, permissions=perms), ["--allow-trading-key"], want_code=3)
        self.check("bybit", BybitWorld(read_only=0, permissions=perms), ["--allow-withdraw-key"], want_code=3)
        out = self.check("bybit", BybitWorld(read_only=0, permissions=perms), ["--allow-trading-key", "--allow-withdraw-key"])
        self.assertIn("WARNING: this key can WITHDRAW", out)

    @unittest.skipUnless(HAVE_CCXT, "ccxt is not installed")
    def test_bybit_transfer_only_key_is_refused(self):
        perms = {"ContractTrade": [], "Wallet": ["AccountTransfer"]}
        out = self.check("bybit", BybitWorld(read_only=0, permissions=perms), want_code=3)
        self.assertIn("REFUSED: this key can TRANSFER", out)

    @unittest.skipUnless(HAVE_CCXT, "ccxt is not installed")
    def test_bybit_read_only_flag_wins_over_listed_scopes(self):
        # the docs' own example: readOnly = 1 together with ContractTrade / Wallet scopes (= what it may READ)
        out = self.check("bybit", BybitWorld(read_only=1, permissions={"ContractTrade": ["Order"], "Wallet": ["Withdraw"]}))
        self.assertIn("OK: the exchange reports this key as read-only", out)

    @unittest.skipUnless(BINGX_OK, BINGX_WHY)
    def test_bingx_outcomes(self):
        out = self.check("bingx", BingxWorld(permissions=[2]))
        self.assertIn("OK: the exchange reports this key as read-only", out)
        out = self.check("bingx", BingxWorld(permissions=[1, 2, 3]), want_code=3)
        self.assertIn("REFUSED: this key can TRADE", out)
        self.check("bingx", BingxWorld(permissions=[1, 2, 3]), ["--allow-trading-key"])
        out = self.check("bingx", BingxWorld(permissions=[2, 5]), ["--allow-trading-key"], want_code=3)
        self.assertIn("REFUSED: this key can WITHDRAW", out)
        self.check("bingx", BingxWorld(permissions=[2, 5]), ["--allow-trading-key", "--allow-withdraw-key"])
        out = self.check("bingx", BingxWorld(permissions=[2, 4]), want_code=3)
        self.assertIn("REFUSED: this key can TRANSFER", out)
        out = self.check("bingx", BingxWorld(permissions=[2, 9]), want_code=3)             # an unknown code is not "read"
        self.assertIn("unknown code 9", out)
        out = self.check("bingx", BingxWorld(permissions=[]), want_code=3)                 # docs: an empty answer is no proof
        self.assertIn("NOT VERIFIABLE", out)
        self.assertIn("REFUSED: the permissions of this key cannot be verified", out)

    def test_bitunix_cannot_be_verified_and_is_refused_without_the_flag(self):
        out = self.check("bitunix", BitunixWorld(), want_code=3)
        self.assertIn("NOT VERIFIABLE", out)
        self.assertIn("REFUSED: the permissions of this key cannot be verified", out)
        self.assertEqual(self.rec.requests, [], "nothing may be asked with an unverified key")
        self.check("bitunix", BitunixWorld(), ["--allow-trading-key"], want_code=3)        # the wrong flag does not help
        out = self.check("bitunix", BitunixWorld(), ["--allow-unverified-key"])
        self.assertIn("could NOT be verified", out)
        self.assertEqual(self.rec.paths(), ["/api/v1/futures/account/position_mode"])

    @unittest.skipUnless(HAVE_CCXT, "ccxt is not installed")
    def test_a_refused_key_downloads_nothing(self):
        self.install(BybitWorld(read_only=0, permissions={"ContractTrade": ["Order"], "Wallet": []}))
        code, out, err = self.run_main(["--exchange", "bybit", "--days", "20"] + self.key_args())
        self.assertEqual(code, 3)
        self.assertIn("Nothing was downloaded", out)
        self.assertEqual(sorted(set(self.rec.paths())), ["/v5/market/time", "/v5/user/query-api"])
        self.assertFalse(os.path.exists(os.path.join(self.state, "outbox")))

    @unittest.skipUnless(HAVE_CCXT, "ccxt is not installed")
    def test_unexpected_answer_of_the_permission_endpoint_counts_as_unverified(self):
        self.install(BybitWorld())
        self.rec.fail["/v5/user/query-api"] = lambda n, q, url, hdr: (200, {"retCode": 0, "retMsg": "", "result": {"note": "x"}})
        code, out, err = self.run_main(["--exchange", "bybit", "--check-key"] + self.key_args())
        self.assertEqual(code, 3)
        self.assertIn("cannot be verified", out)


# ============================================================================================ full runs
@unittest.skipUnless(HAVE_CCXT, "ccxt is not installed")
class BybitRunTest(Base):
    def run_full(self, extra=(), world=None):
        self.install(world or BybitWorld())
        code, out, err = self.run_main(["--exchange", "bybit", "--days", "20"] + self.key_args() + list(extra))
        return code, out, err

    def test_full_run_windows_pagination_duplicates_schema(self):
        code, out, err = self.run_full()
        self.assertEqual(code, 0, out + err)
        # --- 7-day windows that cover the range exactly, no overlap -----------------------------------
        start, end = NOW - 20 * DAY + 1, NOW
        for path in ("/v5/execution/list", "/v5/position/closed-pnl", "/v5/account/transaction-log"):
            wins = sorted(set((int(r[2]["startTime"]), int(r[2]["endTime"])) for r in self.rec.requests
                              if r[1] == path and r[2].get("category", "linear") == "linear"))
            self.assertEqual(wins[0][0], start, path)
            self.assertEqual(wins[-1][1], end, path)
            for (a, b), (a2, b2) in zip(wins, wins[1:]):
                self.assertEqual(a2, b + 1, "%s: windows must touch without overlap" % path)
            self.assertTrue(all(b - a <= 7 * DAY for a, b in wins), path)
            self.assertEqual(len(wins), 3)
        limits = set(int(r[2]["limit"]) for r in self.rec.requests if r[1] == "/v5/account/transaction-log")
        self.assertEqual(limits, set([50]))
        self.assertTrue(any(r[2].get("cursor") for r in self.rec.requests if r[1] == "/v5/execution/list"), "cursor pages were used")
        # --- fills.csv: exact header, duplicates gone, nothing lost ---------------------------------------
        head, rows = self.read_csv("fills.csv")
        self.assertEqual(head, ["ts_utc", "symbol", "side", "position_side", "qty", "price", "fee", "fee_asset", "realized_pnl",
                                "order_type", "maker_taker", "order_id_hash"])
        self.assertEqual(head, z.FILLS_HEADER)
        trades = [e for e in self.world.execs if e["execType"] == "Trade"]
        self.assertEqual(len(rows), len(trades), "421 unique executions, although the fake exchange repeated rows on every page")
        self.assertEqual(len(rows), 421)
        self.assertEqual(len(set(tuple(r) for r in rows)), len(rows))
        self.assertIn("duplicate rows removed", self.text("fetch_report.md"))
        self.assertEqual(sum(1 for r in rows if r[0] == z.iso(NOW - 7 * DAY)), 1, "the fill on a window edge exactly once")
        for r in rows:
            self.assertRegex(r[0], r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}Z$")
            self.assertIn(r[2], ("buy", "sell"))
            self.assertIn(r[3], ("", "LONG", "SHORT"))
            self.assertIn(r[10], ("maker", "taker"))
            self.assertRegex(r[11], r"^[0-9a-f]{16}$")
            self.assertGreater(float(r[6]), 0)                # fee: plus = paid
        btc = [r for r in rows if r[1] == "BTCUSDT"]
        eth = [r for r in rows if r[1] == "ETHUSDT"]
        self.assertTrue(all(r[3] in ("LONG", "SHORT") for r in btc), "BTCUSDT is in hedge mode in the fake account")
        self.assertTrue(all(r[3] == "" for r in eth), "ETHUSDT is one-way: no position_side")
        self.assertTrue(any(r[8] == "-1.5" for r in rows), "realized PnL joined from the ledger by trade id")
        # --- the other files ---------------------------------------------------------------------------------
        head, rows = self.read_csv("funding.csv")
        self.assertEqual(head, z.FUNDING_HEADER)
        self.assertEqual(len(rows), 5)
        self.assertTrue(all(r[2] == "-0.02" and r[4] == "funding" for r in rows))
        head, rows = self.read_csv("cashflows.csv")
        self.assertEqual(sorted((r[1], r[3], r[4]) for r in rows), [("transfer_in", "1000", "1000"), ("transfer_out", "-200", "-200")])
        head, rows = self.read_csv("closed_pnl.csv")
        self.assertEqual(len(rows), 30)
        self.assertEqual(rows[0][3], "long")                 # closed with a Sell
        self.assertEqual(rows[0][9], "-43.1305")             # 3541.795 - 3584.9255
        head, rows = self.read_csv("deposits_withdrawals.csv")
        self.assertEqual(sorted(r[1] for r in rows), ["deposit", "internal_deposit", "internal_transfer", "withdraw"])
        self.assertEqual(head, ["ts_utc", "type", "asset", "amount", "detail"])
        snap = json.loads(self.text("positions_snapshot.json"))
        self.assertEqual(snap["equity_usd"], "1200")         # 1234.5678 -> 2 significant digits
        self.assertEqual(snap["position_mode"]["mode"], "mixed")
        self.assertEqual(snap["position_mode"]["hedge_symbols"], ["BTCUSDT"])
        self.assertEqual([p["symbol"] for p in snap["positions"]], ["BTCUSDT", "BTCUSD"])
        self.assertEqual(snap["positions"][0]["has_stop_loss"], True)
        self.assertEqual(len(snap["open_orders"]), 1)
        self.assertEqual(sorted(snap["open_orders"][0]), ["has_stop_loss", "has_take_profit", "price", "qty", "reduce_only", "side",
                                                          "stop_type", "symbol", "trigger_price", "type"])
        self.assertTrue(snap["open_orders"][0]["has_stop_loss"])
        ft = json.loads(self.text("fee_tier.json"))
        self.assertEqual((ft["maker"], ft["taker"]), ("0.0002", "0.00055"))
        self.assertEqual(ft["vip_level"], "PRO-1")
        self.assertEqual(ft["observed_from_fills"]["taker"]["median_rate"], "0.00055")
        report = self.text("fetch_report.md")
        for needle in ("## Calls made", "| GET /v5/execution/list |", "## Coverage", "## Gaps", "requests blocked by the read-only guard: 0",
                       "GET https://api.bybit.com/v5/user/query-api", "settle=1"):
            self.assertIn(needle, report)
        # every request that left was an allowlisted GET with a signature of the planted key
        self.assertTrue(all(r[0] == "GET" and r[1] in z.SPECS["bybit"]["get"] for r in self.rec.requests))
        # the private folder is not in the outbox and is private
        salt = os.path.join(self.state, ".zhao_fetch", "salt")
        self.assertTrue(os.path.isfile(salt))
        self.assertEqual(stat.S_IMODE(os.stat(salt).st_mode), 0o600)
        self.assertEqual(sorted(os.listdir(self.state)), [".zhao_fetch", "outbox"])

    def test_exact_equity_flag(self):
        code, out, err = self.run_full(["--exact-equity"])
        self.assertEqual(code, 0, out + err)
        snap = json.loads(self.text("positions_snapshot.json"))
        self.assertEqual(snap["equity_usd"], "1234.5678")

    def test_a_failed_window_is_reported_as_a_gap_and_the_rest_is_kept(self):
        self.install(BybitWorld())
        self.rec.fail["/v5/position/closed-pnl"] = lambda n, q, url, hdr: (
            (200, {"retCode": 10016, "retMsg": "Server error.", "result": {}}) if int(q["endTime"]) < NOW - 6 * DAY
            and int(q["endTime"]) > NOW - 8 * DAY and q.get("category") == "linear" else None)
        code, out, err = self.run_main(["--exchange", "bybit", "--days", "20"] + self.key_args())
        self.assertEqual(code, 0, out + err)
        report = self.text("fetch_report.md")
        self.assertRegex(report, r"\*\*closed_pnl\*\* \[2026-11-23 \.\. 2026-11-30\]")
        self.assertIn("| closed_pnl (linear) | /v5/position/closed-pnl | 2026-11-17 | 2026-12-07 |", report)
        self.assertIn("| 2 / 1 |", report)
        head, rows = self.read_csv("closed_pnl.csv")
        self.assertTrue(0 < len(rows) < 30)
        self.assertIn("gaps reported: 1", out)

    def test_rate_limit_is_retried_politely(self):
        self.install(BybitWorld())
        self.rec.fail["/v5/account/info"] = lambda n, q, url, hdr: (
            (200, {"retCode": 10006, "retMsg": "Too many visits!", "result": {}}) if n <= 2 else None)
        s, guard = self.session("bybit")
        r = s.get("/v5/account/info")
        self.assertEqual(str(r["retCode"]), "0")
        self.assertEqual(self.rec.count("/v5/account/info"), 3)
        self.assertEqual([x for x in self.sleeps if x >= 2], [2, 5])

    def test_http_403_is_not_retried(self):
        self.install(BybitWorld())
        self.rec.fail["/v5/market/time"] = lambda n, q, url, hdr: (403, {"error": "The Amazon CloudFront distribution is configured to block access from your country"})
        code, out, err = self.run_main(["--exchange", "bybit", "--check-key"] + self.key_args())
        self.assertEqual(code, 1)
        self.assertIn("http403", err)
        self.assertIn("no VPN", err)
        self.assertEqual(self.rec.paths(), ["/v5/market/time"])

    def test_spot_flag_date_range_and_second_official_host(self):
        code, out, err = self.run_full(["--spot", "--since", "2026-11-25", "--until", "2026-12-01", "--host", "api.bytick.com"])
        self.assertEqual(code, 0, out + err)
        self.assertTrue(all(r[4].startswith("https://api.bytick.com/v5/") for r in self.rec.requests))
        cats = set(r[2].get("category") for r in self.rec.requests if r[1] == "/v5/execution/list")
        self.assertEqual(cats, set(["linear", "inverse", "spot"]))
        wins = sorted(set((int(r[2]["startTime"]), int(r[2]["endTime"])) for r in self.rec.requests if r[1] == "/v5/execution/list"))
        self.assertEqual(z.iso(wins[0][0]), "2026-11-25T00:00:00.000Z")
        self.assertEqual(z.iso(wins[-1][1]), "2026-12-01T23:59:59.999Z")
        head, rows = self.read_csv("fills.csv")
        self.assertTrue(rows and all("2026-11-25" <= r[0][:10] <= "2026-12-01" for r in rows))
        for bad in (["--host", "api.evil.example"], ["--since", "yesterday"], ["--days", "0"], ["--days", "5000"],
                    ["--since", "2026-12-06", "--until", "2026-12-01"]):
            code, out, err = self.run_main(["--exchange", "bybit", "--check-key"] + bad + self.key_args())
            self.assertEqual(code, 2, bad)

    def test_classic_account_is_reported_not_guessed(self):
        code, out, err = self.run_full(world=BybitWorld(uta=0))
        self.assertEqual(code, 0, out + err)
        self.assertNotIn("/v5/account/contract-transaction-log", z.SPECS["bybit"]["get"], "its doc page is gone: not allowlisted")
        self.assertEqual(self.rec.count("/v5/account/transaction-log"), 0)
        self.assertEqual(self.rec.count("/v5/account/wallet-balance"), 0)
        head, rows = self.read_csv("funding.csv")
        self.assertEqual([r[2] for r in rows], ["-0.05"] * 3, "funding from the Funding executions: execFee plus = paid")
        snap = json.loads(self.text("positions_snapshot.json"))
        self.assertEqual(snap["position_mode"]["account"], "classic")
        self.assertIsNone(snap["equity_usd"])
        report = self.text("fetch_report.md")
        self.assertIn("**ledger** [2026-11-17 .. 2026-12-07]: classic account", report)
        self.assertEqual(self.read_csv("cashflows.csv")[1], [])
        self.assertEqual(len(self.read_csv("fills.csv")[1]), 421)

    def test_call_budget_stops_the_run_and_says_so(self):
        code, out, err = self.run_full(["--max-calls", "12"])
        self.assertEqual(code, 5, out + err)
        self.assertIn("INCOMPLETE", err)
        self.assertEqual(len(self.rec.requests), 12)
        report = self.text("fetch_report.md")
        self.assertIn("the call budget of this run (12, --max-calls) is used up", report)
        self.assertIn("stopped after an earlier 'budget' error", report)

    def test_clock_skew_is_measured_and_corrected(self):
        self.install(BybitWorld())
        z._HOOKS["now_ms"] = lambda: NOW + 9000              # the server's clock runs 9 s ahead of the exchange
        code, out, err = self.run_main(["--exchange", "bybit", "--check-key"] + self.key_args())
        self.assertEqual(code, 0, out + err)
        s, guard = self.session("bybit")
        s.set_clock_skew(9000)
        self.assertEqual(s.ex.options["timeDifference"], 9000)


@unittest.skipUnless(BINGX_OK, BINGX_WHY)
class BingxRunTest(Base):
    def test_full_run_split_windows_and_sign_conventions(self):
        self.install(BingxWorld())
        code, out, err = self.run_main(["--exchange", "bingx", "--days", "120", "--out-name", "zhao_bingx"] + self.key_args())
        self.assertEqual(code, 0, out + err)
        # order history: every call <= 7 days; the window with 1300 orders was split, nothing lost
        calls = [(int(r[2]["startTime"]), int(r[2]["endTime"])) for r in self.rec.requests
                 if r[1] == "/openApi/swap/v2/trade/allOrders" and "currency" not in r[2]]
        self.assertTrue(all(b - a < 7 * DAY for a, b in calls))
        usdc = [r for r in self.rec.requests if r[1] == "/openApi/swap/v2/trade/allOrders" and r[2].get("currency") == "USDC"]
        self.assertEqual(len(usdc), len(z.windows(NOW - 120 * DAY + 1, NOW, 7 * DAY - 1)), "USDC contracts are asked for as well")
        self.assertGreater(len(calls), len(z.windows(NOW - 120 * DAY + 1, NOW, 7 * DAY - 1)), "a full page must be split")
        head, rows = self.read_csv("fills.csv", "zhao_bingx")
        self.assertEqual(head, z.FILLS_HEADER)
        self.assertEqual(len(rows), 1340, "1300 + 40 filled orders; the cancelled order with no fill is not a fill")
        self.assertEqual(len(set(r[11] for r in rows)), 1340)
        self.assertTrue(all(r[6] in ("0.06", "0.03") for r in rows), "fee = -commission: plus = paid")
        self.assertEqual(set(r[2] for r in rows), set(["buy", "sell"]))
        self.assertEqual(set(r[3] for r in rows), set(["LONG", ""]), "BOTH (one-way) becomes an empty position_side")
        self.assertEqual(set(r[10] for r in rows), set(["", "maker", "taker"]))
        # ledger: older than the documented 90 days is reported as a gap and not asked for
        inc = [(int(r[2]["startTime"]), int(r[2]["endTime"])) for r in self.rec.requests if r[1] == "/openApi/swap/v2/user/income"]
        self.assertGreaterEqual(min(a for a, b in inc), NOW - 90 * DAY)
        report = self.text("fetch_report.md", "zhao_bingx")
        self.assertRegex(report, r"\*\*ledger\*\* \[2026-08-09 \.\. 2026-09-0\d\]: older than the 90 days")
        head, rows = self.read_csv("funding.csv", "zhao_bingx")
        self.assertEqual(len(rows), 8)
        self.assertTrue(all(r[2] == "-0.011" for r in rows))
        # the single-fill endpoint refused windows older than 7 days: learned from the first symbol, not repeated
        # the single-fill endpoint refuses windows older than 7 days: asked once, not hammered
        self.assertEqual(len(self.world.fill_calls[(None, None)]), 2, "all symbols: 1 good window + 1 refused, then stop")
        self.assertEqual(len(self.world.fill_calls[(None, "USDC")]), 1, "USDC pass: only the window that worked")
        self.assertEqual(len(self.world.fill_calls), 2)
        self.assertEqual(report.count("**maker/taker flag**"), 1, "one gap entry, not one per window")
        head, rows = self.read_csv("cashflows.csv", "zhao_bingx")
        self.assertEqual(sorted((r[1], r[3]) for r in rows), [("transfer_in", "500"), ("transfer_out", "-100")])
        others = ["coinMPerp", "fund", "spot", "stdFutures"]
        self.assertEqual(sorted(self.world.transfer_calls), sorted([(o, "USDTMPerp") for o in others] + [("USDTMPerp", o) for o in others]),
                         "every transfer query names both accounts (required in the current docs)")
        head, rows = self.read_csv("closed_pnl.csv", "zhao_bingx")
        self.assertEqual(sorted(r[2] for r in rows), ["BNB-USDT", "BTC-USDT", "ETH-USDT"])
        self.assertEqual((rows[0][7], rows[0][9], rows[0][10]), ("0.11669358690000001", "-0.04", "-0.16"))
        self.assertEqual(self.rec.count("/openApi/swap/v1/trade/positionHistory"), 4, "2 windows x (USDT, USDC), no symbol needed")
        snap = json.loads(self.text("positions_snapshot.json", "zhao_bingx"))
        self.assertEqual(snap["equity_usd"], "200")          # 196.7431 -> 2 significant digits
        self.assertEqual(snap["position_mode"]["mode"], "hedge")
        self.assertEqual(snap["positions"][0]["symbol"], "BNB-USDT")
        ft = json.loads(self.text("fee_tier.json", "zhao_bingx"))
        self.assertEqual((ft["maker"], ft["taker"]), ("0.0002", "0.0005"))
        self.assertTrue(all(r[0] == "GET" and r[1] in z.SPECS["bingx"]["get"] for r in self.rec.requests))
        text = out + err + self.all_file_text()
        self.assert_clean(text, "the BingX run")
        for raw_id in ("17360000000", "116***295", "1735*****52", "TP******B4v", "60*****1d", "TR****zc", "37600111",
                       "pos-BTC-USDT", "203.0.113.7", "tr-1", "td-1", "t17360"):
            self.assertNotIn(raw_id, text, "an id / address of the account leaked: %s" % raw_id)


    def test_order_history_per_symbol_when_the_exchange_wants_a_symbol(self):
        w = BingxWorld()
        w.orders_need_symbol = w.others_need_symbol = True
        self.install(w)
        code, out, err = self.run_main(["--exchange", "bingx", "--days", "20", "--symbols", "ETH-USDT,XRP-USDT"] + self.key_args())
        self.assertEqual(code, 0, out + err)
        head, rows = self.read_csv("fills.csv")
        self.assertEqual(len(rows), 1340, "BTC-USDT is known from the ledger, ETH-USDT from --symbols")
        report = self.text("fetch_report.md")
        self.assertIn("the order history without a symbol was refused", report)
        self.assertIn("**orders**", report)
        asked = set(r[2].get("symbol") for r in self.rec.requests if r[1] == "/openApi/swap/v2/trade/allOrders")
        self.assertEqual(asked, set([None, "BNB-USDT", "BTC-USDT", "ETH-USDT", "XRP-USDT"]))
        self.assertEqual(sorted(r[2] for r in self.read_csv("closed_pnl.csv")[1]), ["BNB-USDT", "BTC-USDT", "ETH-USDT"])
        self.assertEqual(set(r[10] for r in rows), set(["", "maker", "taker"]), "maker/taker flags fetched per symbol")
        self.assertIn("the position history without a symbol was refused", report)
        code, out, err = self.run_main(["--exchange", "bingx", "--dry-run", "--symbols", "BTC USDT;rm"])
        self.assertEqual(code, 2)


class BitunixRunTest(Base):
    def run_full(self, convention, extra=()):
        self.install(BitunixWorld(convention))
        return self.run_main(["--exchange", "bitunix", "--days", "20", "--allow-unverified-key"] + self.key_args() + list(extra))

    def test_full_run_skip_pagination_and_position_convention(self):
        code, out, err = self.run_full("position")
        self.assertEqual(code, 0, out + err)
        head, rows = self.read_csv("fills.csv")
        self.assertEqual(head, z.FILLS_HEADER)
        self.assertEqual(len(rows), 230)
        skips = sorted(set(int(r[2]["skip"]) for r in self.rec.requests if r[1] == "/api/v1/futures/trade/get_history_trades"))
        self.assertIn(0, skips)
        self.assertTrue(all(int(r[2]["limit"]) == 100 for r in self.rec.requests if r[1] == "/api/v1/futures/trade/get_history_trades"))
        btc = [r for r in rows if r[1] == "BTCUSDT"]
        self.assertTrue(all(r[3] == "LONG" for r in btc))
        self.assertEqual(sorted(set((r[2], r[8] != "0") for r in btc)), [("buy", False), ("sell", True)],
                         "a long is opened with a buy and closed with a sell, whatever the exchange calls it")
        eth = [r for r in rows if r[1] == "ETHUSDT"]
        self.assertEqual(sorted(set((r[2], r[3], r[8] != "0") for r in eth)), [("buy", "SHORT", True), ("sell", "SHORT", False)])
        report = self.text("fetch_report.md")
        self.assertIn("Convention used: 'position' - detected from the data (115 closing fills agree, 0 disagree)", report)
        self.assertIn("Bitunix publishes no deposit / withdrawal / transfer / ledger endpoint", report)
        head, frows = self.read_csv("funding.csv")
        self.assertEqual(len(frows), 115)
        self.assertEqual(frows[0][4], "funding_position_total")
        snap = json.loads(self.text("positions_snapshot.json"))
        self.assertEqual(snap["equity_usd"], "1000")         # 1000 + 0 + 10 + 2 + 0 = 1012 -> 2 significant digits
        self.assertEqual(snap["position_mode"]["mode"], "hedge")
        self.assertEqual(len(snap["open_orders"]), 2)
        ft = json.loads(self.text("fee_tier.json"))
        self.assertIsNone(ft["maker"])
        self.assertEqual(ft["observed_from_fills"]["taker"]["median_rate"], "0.0006")
        self.assertTrue(all(r[0] == "GET" and r[1] in z.SPECS["bitunix"]["get"] for r in self.rec.requests))
        text = out + err + self.all_file_text()
        self.assert_clean(text, "the Bitunix run")
        for raw_id in ("bitunix-order-", "bitunix-trade-", "bitunix-pos-", "12345678", "22222"):
            self.assertNotIn(raw_id, text, "an id of the account leaked: %s" % raw_id)

    def test_trade_convention_is_detected_too(self):
        code, out, err = self.run_full("trade")
        self.assertEqual(code, 0, out + err)
        head, rows = self.read_csv("fills.csv")
        btc = [r for r in rows if r[1] == "BTCUSDT"]
        self.assertTrue(all(r[3] == "LONG" for r in btc))
        self.assertEqual(sorted(set((r[2], r[8] != "0") for r in btc)), [("buy", False), ("sell", True)])
        report = self.text("fetch_report.md")
        self.assertIn("Convention used: 'trade' - detected from the data", report)

    def test_forced_convention_and_windows(self):
        code, out, err = self.run_full("trade", ["--bitunix-hedge-side", "position"])
        self.assertEqual(code, 0, out + err)
        report = self.text("fetch_report.md")
        self.assertIn("forced with --bitunix-hedge-side", report)
        wins = sorted(set((int(r[2]["startTime"]), int(r[2]["endTime"])) for r in self.rec.requests
                          if r[1] == "/api/v1/futures/trade/get_history_trades"))
        self.assertEqual((wins[0][0], wins[-1][1]), (NOW - 20 * DAY + 1, NOW))
        self.assertTrue(all(b - a < 7 * DAY for a, b in wins))

    def test_a_bad_signature_stops_the_run_after_one_call(self):
        w = BitunixWorld()
        w.signed_ok = lambda q, hdr: False
        self.install(w)
        code, out, err = self.run_main(["--exchange", "bitunix", "--days", "20", "--allow-unverified-key"] + self.key_args())
        self.assertEqual(code, 1, out + err)
        self.assertEqual(len(self.rec.requests), 1, "after 'Sign signature error' nothing else is asked")
        self.assertIn("code 10007", err)
        self.assertIn("Nothing was written", err)
        self.assertFalse(os.path.exists(os.path.join(self.state, "outbox")), "no empty files over an earlier export")
        self.assert_clean(out + err, "the auth failure")

    def test_check_key_proves_that_the_key_works(self):
        self.install(BitunixWorld())
        code, out, err = self.run_main(["--exchange", "bitunix", "--check-key", "--allow-unverified-key"] + self.key_args())
        self.assertEqual(code, 0, out + err)
        self.assertIn("the signed read call was accepted (position mode: hedge)", out)
        self.assertEqual(self.rec.paths(), ["/api/v1/futures/account/position_mode"])
        self.world.signed_ok = lambda q, hdr: False
        code, out, err = self.run_main(["--exchange", "bitunix", "--check-key", "--allow-unverified-key"] + self.key_args())
        self.assertEqual(code, 1)
        self.assertIn("code 10007", err)


# ============================================================================================ secrets
class SecretTest(Base):
    @unittest.skipUnless(HAVE_CCXT, "ccxt is not installed")
    def test_bybit_full_run_leaks_nothing(self):
        self.install(BybitWorld())
        code, out, err = self.run_main(["--exchange", "bybit", "--days", "20"] + self.key_args())
        self.assertEqual(code, 0, out + err)
        self.assertGreater(len(self.rec.signatures), 20)
        text = self.all_file_text()
        self.assert_clean(out + err + text, "the Bybit run")
        for raw_id in ("bybit-order-0001", "exec-0001", "bybit-close-1", "selfTransfer_", "TDGYpm5z", "04bf3fbad2fc85b1",
                       "0xE3De6d71", "118027304", "1448939", "2208369", "18.181.170.164", "gmail.com", "5086.5"):
            self.assertNotIn(raw_id, out + err + text, "an id / address / balance of the account leaked: %s" % raw_id)

    @unittest.skipUnless(HAVE_CCXT, "ccxt is not installed")
    def test_http_layer_raising_with_url_and_headers(self):
        """The transport throws an exception whose text holds the full URL (query, signature) and the
        auth headers - at the key check, and in the middle of the download."""
        def boom(n, q, url, hdr):
            return requests.exceptions.ConnectionError(
                "HTTPSConnectionPool(host='x', port=443): Max retries exceeded with url: %s (headers=%r, secret=%s)"
                % (url, hdr, SECRET))
        cases = [("bybit", BybitWorld(), "/v5/user/query-api")]
        if BINGX_OK:
            cases.append(("bingx", BingxWorld(), "/openApi/v1/account/apiPermissions"))
        for exchange, world, path in cases:
            self.rec.requests[:] = []
            self.rec.fail.clear()
            self.install(world)
            self.rec.fail[path] = boom
            code, out, err = self.run_main(["--exchange", exchange, "--check-key"] + self.key_args())
            self.assertEqual(code, 1, out + err)
            self.assertIn("FAILED: network", err)
            self.assert_clean(out + err, "the error output (%s)" % exchange)
            self.assertNotIn("signature=", err)
            self.assertNotIn("X-BAPI-SIGN': '" + "".join(sorted(self.rec.signatures))[:8], err)
        if not BINGX_OK:
            return
        # in the middle of a download: it becomes a gap in the report, scrubbed as well
        self.rec.requests[:] = []
        self.rec.fail.clear()
        self.install(BingxWorld())
        self.rec.fail["/openApi/swap/v2/user/income"] = boom
        code, out, err = self.run_main(["--exchange", "bingx", "--days", "20"] + self.key_args())
        self.assertEqual(code, 0, out + err)
        report = self.text("fetch_report.md")
        self.assertIn("**ledger**", report)
        self.assertIn("[query-removed]", report)
        self.assert_clean(out + err + self.all_file_text(), "a run with a failing transport")

    @unittest.skipUnless(HAVE_CCXT, "ccxt is not installed")
    def test_exception_objects_carry_no_secret(self):
        for exchange, world, path in (("bybit", BybitWorld(), "/v5/account/info"),
                                      ("bingx", BingxWorld(), "/openApi/swap/v2/user/positions")):
            self.rec.fail.clear()
            self.install(world)
            s, guard = self.session(exchange)

            def boom(n, q, url, hdr):
                return requests.exceptions.ReadTimeout("timed out: %s headers=%r key=%s secret=%s" % (url, hdr, KEY, SECRET))
            self.rec.fail[path] = boom
            with self.assertRaises(z.ApiError) as cm:
                s.get(path)
            e = cm.exception
            self.assertEqual(e.kind, "timeout")
            self.assertIsNone(e.__cause__)
            self.assertIsNone(e.__context__, "the ccxt / requests exception must not hang on ours")
            self.assert_clean(str(e) + repr(e) + repr(e.args), "an ApiError (%s)" % exchange)
            self.assertEqual(self.rec.count(path), 5, "a timeout is retried 4 times, then given up")
            # the exchange echoes the key and a signature in an error body
            self.rec.fail[path] = lambda n, q, url, hdr: (200, {
                "retCode": 10004, "code": 100001, "retMsg": "error sign! origin_string[api_key=%s&sign=%s]" % (KEY, "ab" * 32),
                "msg": "Signature verification failed, apiKey: %s secret %s" % (KEY, SECRET), "result": {}, "data": {}})
            with self.assertRaises(z.ApiError) as cm:
                s.get(path)
            self.assertEqual(cm.exception.kind, "auth")
            self.assert_clean(str(cm.exception) + repr(cm.exception.args), "an auth ApiError (%s)" % exchange)
            self.assertNotIn("ab" * 32, str(cm.exception))
            # a guard violation names method and path only
            with self.assertRaises(z.GuardViolation) as cm:
                s.ex.fetch("https://%s/x?api_key=%s&sign=%s" % (guard.host, KEY, SECRET), "POST", {"X": KEY}, SECRET)
            self.assert_clean(str(cm.exception), "a GuardViolation")

    def test_bitunix_transport_raising_and_error_bodies(self):
        self.install(BitunixWorld())
        s, guard = self.session("bitunix")
        path = "/api/v1/futures/account"

        def boom(n, q, url, hdr):
            return OSError("connect failed %s %r %s" % (url, hdr, SECRET))
        self.rec.fail[path] = boom
        with self.assertRaises(z.ApiError) as cm:
            s.get(path, {"marginCoin": "USDT"})
        self.assertEqual(cm.exception.kind, "network")
        self.assertIsNone(cm.exception.__context__)
        self.assert_clean(str(cm.exception) + repr(cm.exception.args), "a Bitunix ApiError")
        self.rec.fail[path] = lambda n, q, url, hdr: (200, {"code": 10007, "msg": "Sign signature error api-key=%s sign=%s" % (KEY, hdr["sign"])})
        with self.assertRaises(z.ApiError) as cm:
            s.get(path, {"marginCoin": "USDT"})
        self.assertEqual(cm.exception.kind, "auth")
        self.assert_clean(str(cm.exception), "a Bitunix auth error")

    def test_scrubber(self):
        sc = z.Scrubber()
        sc.add(KEY)
        sc.add(SECRET)
        sig = "0f" * 32
        nasty = ("GET https://open-api.bingx.com/openApi/swap/v2/user/income?startTime=1&timestamp=2&signature=%s "
                 "headers={'X-BX-APIKEY': '%s', 'X-BAPI-SIGN': '%s', 'api-key': '%s', 'sign': '%s'} secret=%s enc=%s "
                 "apiKey\": \"%s\" Authorization: Bearer abcdef0123456789 token %s"
                 % (sig, KEY, sig, KEY, sig, SECRET, quote(SECRET, safe=""), KEY, "Zx9" * 14))
        once = sc.scrub(nasty, strict=True)
        for bad in (KEY, SECRET, quote(SECRET, safe=""), sig, "startTime=1", "abcdef0123456789", "Zx9" * 14):
            self.assertNotIn(bad, once)
        self.assertIn("https://open-api.bingx.com/openApi/swap/v2/user/income?[query-removed]", once)
        self.assertEqual(sc.scrub(once, strict=True), once, "scrubbing twice changes nothing")
        self.assertEqual(sc.scrub("written to live/state/outbox/zhao: fills.csv 261 rows"),
                         "written to live/state/outbox/zhao: fills.csv 261 rows")
        self.assertEqual(repr(z.Creds(KEY, SECRET)), "<Creds hidden>")

    def test_keys_never_come_from_argv_and_are_not_echoed(self):
        # an unknown option that carries a secret: argparse would repeat it in its error message
        code, out, err = self.run_main(["--exchange", "bybit", "--api-secret", SECRET, "--api-key", KEY])
        self.assertEqual(code, 2)
        self.assert_clean(out + err, "the usage error")
        self.assertIn("arguments are not repeated", err)
        opts = " ".join(a for act in z.build_parser()._actions for a in act.option_strings)
        for forbidden in ("--key ", "--secret ", "--api-key", "--api-secret", "--apikey", "--password", "--verbose", "--debug"):
            self.assertNotIn(forbidden, opts + " ")
        # a value where a NAME belongs
        code, out, err = self.run_main(["--exchange", "bitunix", "--env-file", self.env, "--key-var", SECRET, "--secret-var", "X"])
        self.assertEqual(code, 2)
        self.assert_clean(out + err, "the message about a bad --key-var")
        self.assertIn("NAME of a variable", err)
        code, out, err = self.run_main(["--exchange", "bitunix", "--env-file", self.env, "--key-var", KEY, "--secret-var", "X"])
        self.assertEqual(code, 2)
        self.assert_clean(out + err, "the message about a missing variable")
        # the process environment is not a key source
        with mock.patch.dict(os.environ, {"ZHAO_AUDIT_KEY": KEY, "ZHAO_AUDIT_SECRET": SECRET}):
            code, out, err = self.run_main(["--exchange", "bitunix", "--key-var", "ZHAO_AUDIT_KEY", "--secret-var", "ZHAO_AUDIT_SECRET"])
        self.assertEqual(code, 2)
        self.assertIn("no key source", err)

    def test_env_file_rules(self):
        creds, warns = z.load_creds_from_file(self.env, "ZHAO_AUDIT_KEY", "ZHAO_AUDIT_SECRET")
        self.assertEqual((creds.key, creds.secret, warns), (KEY, SECRET, []))
        for mode in (0o644, 0o640, 0o604, 0o660, 0o620):                # group or others can read or write it
            os.chmod(self.env, mode)
            with self.assertRaises(z.UsageError) as cm:
                z.load_creds_from_file(self.env, "ZHAO_AUDIT_KEY", "ZHAO_AUDIT_SECRET")
            self.assertIn("chmod 600 %s" % self.env, str(cm.exception))
            self.assertIn("mode %03o" % mode, str(cm.exception))
        os.chmod(self.env, 0o400)
        self.assertEqual(z.load_creds_from_file(self.env, "ZHAO_AUDIT_KEY", "ZHAO_AUDIT_SECRET")[1], [])
        os.chmod(self.env, 0o600)
        inside = os.path.join(self.state, "outbox", "zhao", "keys.env")
        os.makedirs(os.path.dirname(inside))
        shutil.copy(self.env, inside)
        with self.assertRaises(z.UsageError):
            z.load_creds_from_file(inside, "ZHAO_AUDIT_KEY", "ZHAO_AUDIT_SECRET")
        self.assertEqual(z.parse_env_text("A=1\nexport B = 'x y'\n# C=3\nD=v #c\nbad line\n1X=2\n"), {"A": "1", "B": "x y", "D": "v"})

    def test_prompt_mode(self):
        self.install(BitunixWorld())
        z._HOOKS["isatty"] = lambda: False
        code, out, err = self.run_main(["--exchange", "bitunix", "--prompt", "--check-key", "--allow-unverified-key"])
        self.assertEqual(code, 2)
        self.assertIn("interactive terminal", err)
        answers = [KEY, SECRET]
        z._HOOKS.update({"isatty": lambda: True, "getpass": lambda prompt: answers.pop(0)})
        code, out, err = self.run_main(["--exchange", "bitunix", "--prompt", "--check-key", "--allow-unverified-key"])
        self.assertEqual(code, 0, out + err)
        self.assert_clean(out + err, "the prompt run")

    def test_process_hardening(self):
        z.harden_process()
        try:
            import resource
            self.assertEqual(resource.getrlimit(resource.RLIMIT_CORE)[0], 0, "core dumps are off")
        except ImportError:                                  # pragma: no cover
            pass
        self.assertTrue(logging.root.manager.disable >= logging.CRITICAL, "library logging is off")


# ============================================================================================ TLS
class TlsTest(Base):
    """A failed certificate check (TLS interception on the way, outdated CA bundle): said in plain words,
    not retried, the run stops, and the text of the library exception (URL, headers) is not passed on."""
    CERT = "[SSL: CERTIFICATE_VERIFY_FAILED] certificate verify failed: self-signed certificate in certificate chain (_ssl.c:1018)"

    def test_detection(self):
        import ssl
        import urllib.error
        self.assertTrue(z._cert_failure(ssl.SSLCertVerificationError(1, self.CERT)))
        self.assertTrue(z._cert_failure(urllib.error.URLError(ssl.SSLCertVerificationError(1, self.CERT))))
        try:
            try:
                raise ssl.SSLCertVerificationError(1, self.CERT)
            except ssl.SSLError as inner:
                raise RuntimeError("bybit GET https://api.bybit.com/v5/x?api_key=%s" % KEY) from inner
        except RuntimeError as outer:
            self.assertTrue(z._cert_failure(outer))
        self.assertFalse(z._cert_failure(OSError("connection reset by peer")))
        self.assertFalse(z._cert_failure(ssl.SSLError("decryption failed or bad record mac")), "after the handshake: a network error")
        self.assert_clean(z.TLS_HELP, "the fixed help text")
        # the runbook forbids pip by hand on the server: the help text must not offer it (final check N7)
        self.assertNotIn("pip", z.TLS_HELP)
        self.assertIn("report it to the owner", z.TLS_HELP)

    @unittest.skipUnless(HAVE_CCXT, "ccxt is not installed")
    def test_ccxt_certificate_failure_is_not_retried_and_stops_the_run(self):
        import ssl

        def boom(n, q, url, hdr):
            inner = ssl.SSLCertVerificationError(1, self.CERT)
            return requests.exceptions.SSLError("HTTPSConnectionPool(host='api.bybit.com', port=443): Max retries exceeded "
                                                "with url: %s (Caused by SSLError(%r)) headers=%r" % (url, inner, hdr))
        # at the very first call (the public clock): exit 1, one attempt, nothing private asked
        self.install(BybitWorld())
        self.rec.fail["/v5/market/time"] = boom
        code, out, err = self.run_main(["--exchange", "bybit", "--check-key"] + self.key_args())
        self.assertEqual(code, 1, out + err)
        self.assertIn("FAILED: tls", err)
        self.assertIn("never switches the certificate check off", err)
        self.assertEqual(self.rec.paths(), ["/v5/market/time"])
        self.assertEqual([x for x in self.sleeps if x >= 2], [], "a certificate failure is not retried")
        self.assert_clean(out + err, "the TLS error output")
        self.assertNotIn("HTTPSConnectionPool", err)
        # in the middle of a download: the run stops there, exit 5, the report names the gap
        self.rec.requests[:] = []
        self.rec.fail.clear()
        self.rec.fail["/v5/position/closed-pnl"] = boom
        code, out, err = self.run_main(["--exchange", "bybit", "--days", "20"] + self.key_args())
        self.assertEqual(code, 5, out + err)
        self.assertIn("INCOMPLETE", err)
        self.assertEqual(self.rec.count("/v5/position/closed-pnl"), 1)
        self.assertEqual(self.rec.paths()[-1], "/v5/position/closed-pnl", "nothing was asked after the TLS failure")
        report = self.text("fetch_report.md")
        self.assertIn("tls: the TLS certificate of the exchange could not be verified", report)
        self.assertIn("stopped after an earlier 'tls' error", report)
        self.assertEqual(len(self.read_csv("fills.csv")[1]), 421, "what was fetched before the failure is kept")
        self.assert_clean(out + err + self.all_file_text(), "a run with a TLS failure")

    def test_bitunix_certificate_failure_writes_nothing(self):
        import ssl
        import urllib.error
        self.install(BitunixWorld())
        self.rec.fail["/api/v1/futures/account/position_mode"] = lambda n, q, url, hdr: urllib.error.URLError(
            ssl.SSLCertVerificationError(1, self.CERT))
        code, out, err = self.run_main(["--exchange", "bitunix", "--days", "20", "--allow-unverified-key"] + self.key_args())
        self.assertEqual(code, 1, out + err)
        self.assertIn("(tls)", err)
        self.assertIn("Nothing was written", err)
        self.assertEqual(len(self.rec.requests), 1, "one attempt, no retry, nothing after it")
        self.assertEqual([x for x in self.sleeps if x >= 2], [])
        self.assertFalse(os.path.exists(os.path.join(self.state, "outbox")))
        self.assert_clean(out + err, "the Bitunix TLS error output")


# ============================================================================================ hashing, dry run, misc
class HashTest(Base):
    def test_hash_is_stable_for_one_salt_and_cannot_be_matched_without_it(self):
        self.install(BitunixWorld())
        args = ["--exchange", "bitunix", "--days", "20", "--allow-unverified-key"] + self.key_args()
        self.assertEqual(self.run_main(args)[0], 0)
        first = self.read_csv("fills.csv")[1]
        salt_path = os.path.join(self.state, ".zhao_fetch", "salt")
        def salt_text():
            with io.open(salt_path) as f:
                return f.read()
        salt1 = salt_text()
        self.assertEqual(self.run_main(args)[0], 0)
        self.assertEqual(self.read_csv("fills.csv")[1], first, "same salt, same hashes")
        self.assertEqual(salt_text(), salt1, "the salt is created once")
        self.assertNotIn(salt1.strip(), self.all_file_text().replace(salt1, ""), "the salt is nowhere else")
        self.assertFalse(z._inside(os.path.realpath(salt_path), os.path.realpath(os.path.join(self.state, "outbox"))))
        hashes = set(r[11] for r in first)
        self.assertEqual(len(hashes), 230)
        self.assertNotIn(hashlib.sha256(b"bitunix-order-0-0").hexdigest()[:16], hashes, "not a plain hash of the id")
        os.remove(salt_path)
        self.assertEqual(self.run_main(args)[0], 0)
        second = self.read_csv("fills.csv")[1]
        self.assertTrue(set(r[11] for r in second).isdisjoint(hashes), "a new salt gives new hashes")
        self.assertEqual([r[:11] for r in second], [r[:11] for r in first])
        run = z.Run("bybit", 0, 1, b"k" * 32)
        self.assertEqual(run.oid("A1"), run.oid("A1"))
        self.assertNotEqual(run.oid("A1"), z.Run("bingx", 0, 1, b"k" * 32).oid("A1"))
        self.assertEqual(run.oid(""), "")


class DryRunTest(Base):
    def test_dry_run_makes_no_network_call_reads_no_key_and_writes_nothing(self):
        def no_net(*a, **k):
            raise AssertionError("network used in --dry-run")
        for ex in sorted(z.SPECS):
            self.install({"bybit": BybitWorld, "bingx": BingxWorld, "bitunix": BitunixWorld}[ex]())
            with mock.patch.object(socket.socket, "connect", no_net), mock.patch.object(socket, "create_connection", no_net), \
                    mock.patch.object(z, "load_creds_from_file", no_net), mock.patch.object(z, "make_session", no_net):
                code, out, err = self.run_main(["--exchange", ex, "--dry-run"] + self.key_args())
            self.assertEqual(code, 0, out + err)
            self.assertEqual(self.rec.requests, [])
            lines = [l.strip() for l in out.splitlines() if l.strip().startswith("GET ")]
            self.assertEqual(lines, z.plan_lines(ex))
            self.assertEqual(len(lines), len(z.SPECS[ex]["get"]))
            self.assertNotIn("POST https", out)
            self.assertFalse(os.path.exists(self.state), "--dry-run must not write")
            self.assert_clean(out + err, "the dry run")

    def test_every_call_of_a_real_run_is_on_the_dry_run_list(self):
        self.install(BitunixWorld())
        code, out, err = self.run_main(["--exchange", "bitunix", "--days", "20", "--allow-unverified-key"] + self.key_args())
        self.assertEqual(code, 0)
        planned = set(l.split()[1] for l in z.plan_lines("bitunix"))
        made = set("https://fapi.bitunix.com" + r[1] for r in self.rec.requests)
        self.assertTrue(made <= planned)


class MissingCcxtTest(Base):
    def test_clear_message_for_bybit_and_bingx_while_bitunix_works(self):
        with mock.patch.dict(sys.modules, {"ccxt": None}):
            for ex in ("bybit", "bingx"):
                code, out, err = self.run_main(["--exchange", ex, "--days", "20"] + self.key_args())
                self.assertEqual(code, 2)
                self.assertIn("'ccxt' is not importable", err)
                self.assertIn("Bitunix works without ccxt", err)
                self.assert_clean(out + err, "the missing-ccxt message")
            self.install(BitunixWorld())
            code, out, err = self.run_main(["--exchange", "bitunix", "--days", "20", "--allow-unverified-key"] + self.key_args())
            self.assertEqual(code, 0, out + err)
            self.assertEqual(len(self.read_csv("fills.csv")[1]), 230)
            code, out, err = self.run_main(["--exchange", "bybit", "--dry-run"])
            self.assertEqual(code, 0, "the dry run needs no ccxt")


class WriteBoundaryTest(Base):
    def test_no_write_outside_live_state(self):
        for bad in ("../x", "a/b", "..", "Zhao", "", "x" * 50, ".hidden"):
            code, out, err = self.run_main(["--exchange", "bitunix", "--dry-run", "--out-name", bad])
            self.assertEqual(code, 2, bad)
        with self.assertRaises(z.UsageError):
            z.write_bytes(os.path.join(self.tmp, "elsewhere.txt"), b"x")
        with self.assertRaises(z.UsageError):
            z.write_bytes(os.path.join(self.state, "..", "..", "escape.txt"), b"x")
        self.assertFalse(os.path.exists(os.path.join(self.tmp, "elsewhere.txt")))
        # a symlinked outbox that points out of live/state: refused, nothing lands outside
        outside = os.path.join(self.tmp, "outside")
        os.makedirs(outside)
        os.makedirs(self.state)
        os.symlink(outside, os.path.join(self.state, "outbox"))
        self.install(BitunixWorld())
        code, out, err = self.run_main(["--exchange", "bitunix", "--days", "20", "--allow-unverified-key"] + self.key_args())
        self.assertEqual(code, 2, out + err)
        self.assertIn("refusing to write outside", err)
        self.assertEqual(os.listdir(outside), [])

    def test_big_csv_is_gzipped_for_the_report_bridge(self):
        os.makedirs(self.outdir())
        written = []
        with mock.patch.object(z, "CSV_GZIP_ABOVE", 200):
            z.write_csv(self.outdir(), "fills.csv", z.FILLS_HEADER, [["2026-01-01T00:00:00.000Z", "BTCUSDT"] + ["1"] * 10] * 20, written)
        self.assertEqual(written, [("fills.csv.gz", 20)])
        import gzip
        with gzip.open(os.path.join(self.outdir(), "fills.csv.gz"), "rt") as f:
            self.assertEqual(f.readline().strip().split(","), z.FILLS_HEADER)


class ReviewFollowUpTest(Base):
    """Security review L6, L7 and rehearsal F23, F24 (kit integration, 2026-12-07)."""

    def hostile_bitunix(self):
        """An 'exchange' that sends the key and the secret of the caller back as data, in several spellings."""
        world = BitunixWorld()
        cut = SECRET.lower()[:32]
        for i, t in enumerate(world.trades):
            if i % 5 == 0:
                t.update({"symbol": KEY, "side": cut, "roleType": SECRET.upper(), "orderType": base64.b64encode(KEY.encode()).decode(),
                          "tradeId": "%s-%d" % (KEY, i), "orderId": "%s-%d" % (SECRET, i)})
        for i, p in enumerate(world.positions):
            if i % 7 == 0:
                p.update({"symbol": "x" + KEY[3:20] + "y", "side": KEY.encode().hex(), "marginCoin": quote(SECRET, safe=""),
                          "positionId": "%s-%d" % (KEY, i)})
        return world

    def test_a_key_that_the_exchange_echoes_as_data_is_never_written(self):
        self.install(self.hostile_bitunix())
        code, out, err = self.run_main(["--exchange", "bitunix", "--days", "20", "--allow-unverified-key"] + self.key_args())
        self.assertEqual(code, 0, out + err)
        everything = (self.all_file_text() + out + err)
        low = everything.lower()
        for label, needle in (("the key", KEY), ("the secret", SECRET)):
            for form in (needle, needle.lower(), needle.upper(), base64.b64encode(needle.encode()).decode(),
                         needle.encode().hex(), quote(needle, safe="")):
                self.assertNotIn(form.lower(), low, "%s reached a file or the screen" % label)
            for i in range(0, len(needle) - 12):                              # no 12 characters in a row either
                self.assertNotIn(needle.lower()[i:i + 12], low, "a piece of %s reached a file or the screen" % label)
        report = self.text("fetch_report.md")
        m = re.search(r"data fields written empty because they contained the API key.*: (\d+)", report)
        self.assertTrue(m and int(m.group(1)) > 0, report[-1500:])
        self.assertIn("**SECURITY**", report)
        self.assertIn("written EMPTY", err)
        head, rows = self.read_csv("fills.csv")                               # the other rows are untouched
        self.assertEqual(len(rows), 230)
        self.assertTrue(any(r[head.index("symbol")] == "" for r in rows))
        self.assertTrue(any(r[head.index("symbol")] in ("BTCUSDT", "ETHUSDT") for r in rows))

    def test_an_honest_exchange_gives_a_zero_count_and_no_warning(self):
        self.install(BitunixWorld())
        code, out, err = self.run_main(["--exchange", "bitunix", "--days", "20", "--allow-unverified-key"] + self.key_args())
        self.assertEqual(code, 0, out + err)
        self.assertRegex(self.text("fetch_report.md"), r"data fields written empty because they contained the API key.*: 0\n")
        self.assertNotIn("SECURITY", self.text("fetch_report.md"))
        self.assertNotIn("written EMPTY", out + err)

    def test_which_fields_count_as_holding_the_key(self):
        sc = z.Scrubber()
        for v in (KEY, SECRET, "Tr4de!26"):                                   # the third: a short passphrase
            sc.add(v)
        hold = [KEY, "id=" + KEY + ";", KEY.lower(), SECRET.upper(), SECRET[:32], SECRET.lower()[:32], KEY[5:17],
                quote(SECRET, safe=""), base64.b64encode(KEY.encode()).decode(), SECRET.encode().hex(),
                SECRET.encode().hex().upper()[4:40], "pp Tr4de!26 end"]
        for field in hold:
            self.assertTrue(sc.holds_secret(field), field[:6])
            self.assertEqual(sc.clean_field(field), "")
        self.assertEqual(sc.blanked, len(hold))
        free = ["BTCUSDT", "0.01", 60000, 60000.5, None, True, "2026-12-07T06:00:00Z", "taker", "MARKET", "",
                hashlib.sha256(b"an order id").hexdigest()[:24], KEY[:11], "tr4de!26", "LONG", "-1.1"]
        for field in free:
            self.assertFalse(sc.holds_secret(field), repr(field))
            self.assertEqual(sc.clean_field(field), field)
        self.assertEqual(sc.blanked, len(hold))
        doc = sc.clean_tree({"positions": [{"symbol": KEY, "qty": "1"}, {"symbol": "BTCUSDT", KEY: "as a name"}], "n": 3})
        self.assertEqual(doc["positions"][0], {"symbol": "", "qty": "1"})
        self.assertNotIn(KEY, json.dumps(doc))
        self.assertEqual(doc["n"], 3)
        self.assertFalse(z.Scrubber().holds_secret(KEY), "no credential loaded: nothing to compare with")
        # a message of the exchange that repeats the key in capitals, backwards or cut: not printed either
        msg = sc.scrub("invalid api key %s / %s / %s, see docs" % (KEY.upper(), KEY[::-1], SECRET.lower()[:27]), strict=True)
        self.assertEqual(msg, "invalid api key [REDACTED] / [REDACTED] / [REDACTED], see docs")
        self.assertEqual(sc.scrub("symbol BTCUSDT not found, order 1234567890123456", strict=True),
                         "symbol BTCUSDT not found, order 1234567890123456")

    def test_an_env_file_that_others_can_read_stops_the_run_with_the_fix(self):
        self.install(BitunixWorld())
        os.chmod(self.env, 0o644)
        for mode in (["--check-key"], []):
            code, out, err = self.run_main(["--exchange", "bitunix", "--allow-unverified-key"] + mode + self.key_args())
            self.assertEqual(code, 2, out + err)
            self.assertIn("ERROR:", err)
            self.assertIn("chmod 600 %s" % self.env, err)
            self.assertIn("Nothing was read", err)
        self.assertEqual(self.rec.requests, [], "no request may be made with a key file that others can read")
        self.assertFalse(os.path.exists(self.outdir()))
        self.assertEqual(z._shell_quote("/home/trader/my keys/a'b.env"), "'/home/trader/my keys/a'\\''b.env'")
        self.assertEqual(z._shell_quote("~/.zhao_audit.env"), "~/.zhao_audit.env")

    def test_one_minimum_ccxt_version_everywhere(self):
        self.assertRegex(z.CCXT_MIN, r"^\d+\.\d+\.\d+$")
        self.assertIn("ccxt %s or newer" % z.CCXT_MIN, z.__doc__)
        with io.open(os.path.join(HERE, "requirements.txt"), encoding="utf-8") as f:
            self.assertRegex(f.read(), r"(?m)^ccxt>=%s\b" % re.escape(z.CCXT_MIN))
        with mock.patch.dict(sys.modules, {"ccxt": None}):
            code, out, err = self.run_main(["--exchange", "bybit", "--public-check"])
        self.assertEqual(code, 2)
        self.assertIn("ccxt %s or newer" % z.CCXT_MIN, err)
        self.assertIn(".venv/bin/python deploy/zhao_fetch_history.py", err)
        self.assertNotIn("pip install", err)                                  # the runbook: never pip by hand on the server
        versions = set(re.findall(r"ccxt\s*(?:>=\s*)?(\d+\.\d+(?:\.\d+)?)", z.__doc__ + err)) - set(["4.5.96", "4.2.100"])
        self.assertEqual(versions, set([z.CCXT_MIN]))

    def test_a_403_from_a_proxy_tunnel_is_reported_at_once_as_a_refusal(self):
        self.install(BitunixWorld())
        tunnel = "HTTPSConnectionPool(host='x', port=443): Max retries exceeded (Caused by ProxyError('Unable to connect to " \
                 "proxy', OSError('Tunnel connection failed: 403 Forbidden')))"
        self.rec.fail["/api/v1/futures/market/tickers"] = lambda n, q, url, hdr: OSError(tunnel)
        code, out, err = self.run_main(["--exchange", "bitunix", "--public-check"])
        self.assertEqual(code, 1, out + err)
        self.assertIn("http403", err)
        self.assertIn("REFUSES this server", err)
        self.assertIn("no VPN", err)
        self.assertEqual(self.rec.count("/api/v1/futures/market/tickers"), 1, "a refusal is not retried")
        self.assertEqual([x for x in self.sleeps if x >= 2], [], "no waiting before the refusal is reported")
        # the same through ccxt: the library reports a plain NetworkError, the text says what it was
        if HAVE_CCXT:
            self.install(BybitWorld())
            s, guard = self.session("bybit", with_key=False)

            class NetworkError(Exception):
                pass
            s._last_status = None
            e = s._convert(NetworkError("bybit GET https://api.bybit.com/v5/market/time " + tunnel), "/v5/market/time")
            self.assertEqual(e.kind, "http403")
            self.assertIn(e.kind, z.FATAL_KINDS)
            self.assertNotIn(e.kind, z.RETRY_KINDS)
            self.assertIn("REFUSES this server", str(e))
            e = s._convert(NetworkError("bybit GET https://api.bybit.com/v5/market/time connection reset"), "/v5/market/time")
            self.assertEqual(e.kind, "network")


class HelperTest(unittest.TestCase):
    def test_windows_cover_without_overlap(self):
        w = z.windows(1000, 1000 + 20 * DAY, 7 * DAY)
        self.assertEqual(w[0][1], 1000 + 20 * DAY)
        self.assertEqual(w[-1][0], 1000)
        for (a, b), (a2, b2) in zip(w, w[1:]):
            self.assertEqual(b2, a - 1)
            self.assertLessEqual(b - a, 7 * DAY)
        self.assertEqual(z.windows(5, 5, 10), [(5, 5)])

    def test_number_time_and_text_cells(self):
        self.assertEqual(z.num("0.00010"), "0.0001")
        self.assertEqual(z.num("1E-7"), "0.0000001")
        self.assertEqual(z.num("=cmd()"), "")
        self.assertEqual(z.num(None), "")
        self.assertEqual(z.num("NaN"), "")
        self.assertEqual(z.sym("BTC-USDT"), "BTC-USDT")
        self.assertEqual(z.sym("=HYPERLINK(1)"), "INVALID")
        self.assertEqual(z.sym("BTC USDT\n"), "BTC USDT".replace(" ", " ") if False else "INVALID")
        self.assertEqual(z.word("Market; DROP"), "marketdrop")
        self.assertEqual(z.iso(z.to_ms("1705393280")), "2024-01-16T08:21:20.000Z")
        self.assertEqual(z.to_ms("2023-12-14T04:05:02.000+08:00"), z.to_ms("2023-12-13 20:05:02"))
        self.assertEqual(z.to_ms(1702731418000), 1702731418000)
        self.assertEqual(z.num(z.round_sig(z.dec("1234.5678"))), "1200")
        self.assertEqual(z.num(z.round_sig(z.dec("0.04567"))), "0.046")
        self.assertEqual(z.num(z.round_sig(z.dec("-987"))), "-990")

    def test_bitunix_votes_need_evidence(self):
        self.assertEqual(z.bitunix_side_votes([], []), {"position": 0, "trade": 0})



class Round3WordingTest(unittest.TestCase):
    """recheck_operator L10 (07.12.2026): the overrides are not the operator's to choose. --help and the REFUSED lines
    point to the server prompt (phase 1) and the runbook (section 11, D10) instead of inviting a repeat with a flag."""

    def test_help_marks_the_trading_overrides_as_never_on_the_owners_server(self):
        text = z.build_parser().format_help()
        flat = " ".join(text.split())
        self.assertNotIn("the owner's explicit overrides", flat)
        import re
        for flag in ("--allow-trading-key", "--allow-withdraw-key"):        # the option's own help line, not the usage
            self.assertRegex(flat, re.escape(flag) + r" never on the owner's server \(server prompt, phase 1\)")
        self.assertRegex(flat, r"--allow-unverified-key Bitunix only .{0,120}only after the owner's explicit yes in "
                               r"this session \(runbook, section 11, D10\)")

    def test_refused_lines_send_the_decision_to_the_owner(self):
        class Args(object):
            allow_unverified_key = allow_trading_key = allow_withdraw_key = False
        info = z.KeyInfo()
        info.verified = False
        ok, msgs = z.key_policy(info, Args())
        text = " ".join(msgs)
        self.assertFalse(ok)
        self.assertNotIn("If you checked", text)
        self.assertIn("The OWNER checks the key in the exchange's web page", text)
        self.assertIn("only after his explicit yes in this session", text)
        self.assertIn("D10", text)
        for can in ("can_trade", "can_withdraw"):
            info = z.KeyInfo()
            info.verified = True
            setattr(info, can, True)
            ok, msgs = z.key_policy(info, Args())
            text = " ".join(msgs)
            self.assertFalse(ok)
            self.assertNotIn("explicit override", text, can)
            self.assertIn("not for the owner's server (server prompt, phase 1)", text, can)


if __name__ == "__main__":
    unittest.main(verbosity=2)
