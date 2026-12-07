#!/usr/bin/env python3
"""Liquidations logger: long-running process (systemd), writes live/state/liq/liq_YYYY-MM-DD.csv.

Streams (public, no keys):
  OKX     wss://ws.okx.com/ws/v5/public   channel liquidation-orders, instType SWAP (all symbols)
  Bybit   wss://stream.bybit.com/v5/public/linear  allLiquidation.<SYMBOL> (every liquidation)
  Binance wss://fstream.binance.com/market/ws/!forceOrder@arr  (only the largest per symbol per second)
Columns: recv_ts, exchange, symbol, side_liquidated (long/short), price, qty, usd.
Reconnects with backoff. Bybit and Binance block US IPs; run on the EU server.

Format v2 (2026-12). The seven v1 columns keep their names and order; v2 appends three:
  event_ts   exchange timestamp of the liquidation (ISO, UTC, ms); recv_ts is our receive time
  qty_coin   quantity in base coins (v1 qty stays as the exchange reports it: OKX = contracts)
  v          2
A day file that was started by the v1 logger keeps its 7-column header, so v2 rows of that day go to
liq_YYYY-MM-DD_v2.csv (same folder, same liq_*.csv glob, consistent header per file).
Changes of meaning against v1 - the reason `v` exists:
  OKX     usd is now filled: sz * ctVal * price (linear) or sz * ctVal (inverse); ctVal comes from the
          public instruments endpoint, cached in meta/okx_instruments.json and refreshed every 6 h.
  Bybit   v1 wrote the side INVERTED. Official docs, field S: "Position side. Buy, Sell. When you receive
          a Buy update, this means that a long position has been liquidated"
          (https://bybit-exchange.github.io/docs/v5/websocket/public/all-liquidation, read 2026-12-07).
          v2 writes long for Buy. Rows of v1 files must be flipped for Bybit (live.analysis does it).
  Binance (1) the liquidation stream now lives under the routed path /market; the v1 URL
          wss://fstream.binance.com/ws/... is a legacy URL that Binance decommissions ("Important WebSocket
          Change Notice", developers.binance.com, read 2026-12-07) - v2 tries /market/ws first and falls
          back to the legacy path, rotating when a connection stays silent for LIQ_SILENCE_ROTATE_MIN.
          A URL that has delivered liquidations in this process is "proven": the logger reconnects to it
          after a disconnect instead of rotating (the legacy path accepts the connection and then stays
          silent - checked 2026-12-07 - so rotating on every reconnect, e.g. Binance's forced disconnect
          every 24 h, would cost 30 minutes of data each time), and it leaves a proven URL only after
          PROVEN_SILENCE_MULT x LIQ_SILENCE_ROTATE_MIN of silence.
          (2) the all-market stream carries COIN-M symbols too (field st: 1 = UM, 2 = CM). For CM qty is in
          contracts: usd = qty * 100 (BTC) or qty * 10 (others); v1 multiplied contracts by price.
Heartbeat (so that silence is distinguishable from death): every LIQ_HEARTBEAT_MIN minutes (default 5) one
stdout line and one row per exchange in meta/heartbeat_YYYY-MM.csv:
  ts, exchange, connected, url, msgs_total, rows_total, msgs_since_hb, rows_since_hb, last_msg_age_s,
  reconnects, last_error
"msgs" counts every frame including pongs, so connected=1 with msgs_since_hb>0 and rows_since_hb=0 means
"alive, no liquidations". A connection with no frame for LIQ_STALE_S (default 90 s; OKX and Bybit answer
our pings) is dropped and re-opened.
NOT testable from a US IP: live Bybit and Binance streams. Their parsers are tested against the payload
examples of the official docs and a local stub server (python3 -m live.loggers.test_loggers).
"""
import asyncio
import csv
import json
import os
import sys
import time
from datetime import datetime, timezone

import websockets

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from live.loggers._util import http_json, read_json, write_json_atomic  # noqa: E402

OUT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "state", "liq")
BYBIT_SYMBOLS = os.environ.get("LIQ_BYBIT_SYMBOLS", "BTCUSDT ETHUSDT SOLUSDT XRPUSDT DOGEUSDT BNBUSDT ADAUSDT "
                                "AVAXUSDT LINKUSDT LTCUSDT HYPEUSDT SUIUSDT").split()
V1_HEADER = ["recv_ts", "exchange", "symbol", "side_liquidated", "price", "qty", "usd"]
HEADER = V1_HEADER + ["event_ts", "qty_coin", "v"]
LOGGER_V = 2
HB_HEADER = ["ts", "exchange", "connected", "url", "msgs_total", "rows_total", "msgs_since_hb", "rows_since_hb",
             "last_msg_age_s", "reconnects", "last_error"]
HEARTBEAT_MIN = float(os.environ.get("LIQ_HEARTBEAT_MIN", "5"))
STALE_S = float(os.environ.get("LIQ_STALE_S", "90"))
SILENCE_ROTATE_MIN = float(os.environ.get("LIQ_SILENCE_ROTATE_MIN", "30"))
BINANCE_POLL_S = 60.0
PROVEN_SILENCE_MULT = 6.0     # a URL that already delivered data is left only after this many silence windows
RECONNECT_MIN_S = 2.0
URLS = {
    "okx": [os.environ.get("LIQ_OKX_URL", "wss://ws.okx.com/ws/v5/public")],
    "bybit": [os.environ.get("LIQ_BYBIT_URL", "wss://stream.bybit.com/v5/public/linear")],
    "binance": os.environ.get("LIQ_BINANCE_URLS", "wss://fstream.binance.com/market/ws/!forceOrder@arr "
                              "wss://fstream.binance.com/ws/!forceOrder@arr").split(),
}
OKX_INSTRUMENTS = "https://www.okx.com/api/v5/public/instruments?instType=SWAP"
STATS = {}
_OKX_INST = {"ts": 0.0, "map": {}}
_PATH_CACHE = {}
PROVEN = {}                   # exchange -> set of URLs that delivered at least one data row in this process


def now():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def ms_iso(ms):
    try:
        return datetime.fromtimestamp(int(ms) / 1000, timezone.utc).isoformat(timespec="milliseconds")
    except (TypeError, ValueError, OverflowError, OSError):
        return ""


def stat(name):
    return STATS.setdefault(name, {"connected": 0, "url": "", "msgs": 0, "rows": 0, "msgs_hb": 0, "rows_hb": 0,
                                   "last_msg": None, "last_data": None, "reconnects": 0, "last_error": ""})


# ------------------------------------------------------------------ output

def day_path(day):
    """liq_<day>.csv, or liq_<day>_v2.csv when the plain file was started by the v1 logger (7 columns)."""
    if day in _PATH_CACHE:
        return _PATH_CACHE[day]
    path = os.path.join(OUT, f"liq_{day}.csv")
    if os.path.exists(path):
        with open(path, newline="") as f:
            first = f.readline().strip().split(",")
        if first != HEADER:
            path = os.path.join(OUT, f"liq_{day}_v2.csv")
    _PATH_CACHE.clear()
    _PATH_CACHE[day] = path
    return path


def write(row):
    os.makedirs(OUT, exist_ok=True)
    path = day_path(f"{datetime.now(timezone.utc):%Y-%m-%d}")
    new = not os.path.exists(path)
    with open(path, "a", newline="") as f:
        w = csv.writer(f)
        if new:
            w.writerow(HEADER)
        w.writerow(row)


def write_heartbeat():
    ts = datetime.now(timezone.utc)
    path = os.path.join(OUT, "meta", f"heartbeat_{ts:%Y-%m}.csv")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    new = not os.path.exists(path)
    parts = []
    with open(path, "a", newline="") as f:
        w = csv.writer(f)
        if new:
            w.writerow(HB_HEADER)
        for name, s in sorted(STATS.items()):
            age = "" if s["last_msg"] is None else round(time.time() - s["last_msg"], 1)
            w.writerow([ts.isoformat(timespec="seconds"), name, s["connected"], s["url"], s["msgs"], s["rows"],
                        s["msgs_hb"], s["rows_hb"], age, s["reconnects"], s["last_error"][:120]])
            parts.append(f"{name}: conn={s['connected']} msgs+{s['msgs_hb']} rows+{s['rows_hb']} age={age}s "
                         f"reconn={s['reconnects']}")
            s["msgs_hb"] = s["rows_hb"] = 0
    print(ts.isoformat(timespec="seconds"), "heartbeat |", " | ".join(parts), flush=True)


# ------------------------------------------------------------------ parsers (pure, unit-tested)

def okx_instruments(force=False):
    """instId -> {ctVal, ctType, ctValCcy}. Network at most every 6 h; falls back to the cached file."""
    path = os.path.join(OUT, "meta", "okx_instruments.json")
    if not force and _OKX_INST["map"] and time.time() - _OKX_INST["ts"] < 6 * 3600:
        return _OKX_INST["map"]
    try:
        d = http_json(OKX_INSTRUMENTS, timeout=30, tries=2)
        m = {x["instId"]: {"ctVal": float(x["ctVal"]) * float(x.get("ctMult") or 1), "ctType": x.get("ctType"),
                           "ctValCcy": x.get("ctValCcy")}
             for x in d.get("data", []) if x.get("ctVal")}
        if m:
            write_json_atomic(path, {"ts": now(), "source": OKX_INSTRUMENTS, "instruments": m})
            _OKX_INST.update(ts=time.time(), map=m)
            return m
    except Exception as e:  # noqa: BLE001 - keep the stream alive; usd stays empty for unknown instruments
        print(now(), "okx instruments error:", repr(e)[:200], flush=True)
    if not _OKX_INST["map"]:
        _OKX_INST["map"] = (read_json(path, {}) or {}).get("instruments", {})
    _OKX_INST["ts"] = time.time() - 6 * 3600 + 600   # retry in 10 minutes
    return _OKX_INST["map"]


def okx_usd(inst, px, sz):
    """(usd, qty_coin) for sz contracts at price px, or ("", "") when the instrument is unknown."""
    if not inst or not px:
        return "", ""
    if inst.get("ctType") == "inverse":          # ctVal in USD
        usd = sz * inst["ctVal"]
        return round(usd, 2), round(usd / px, 8)
    coins = sz * inst["ctVal"]                    # linear: ctVal in base coins
    return round(coins * px, 2), round(coins, 8)


def parse_okx(d, instruments, recv=None):
    rows = []
    for item in d.get("data", []) or []:
        inst = instruments.get(item.get("instId"))
        for x in item.get("details", []) or []:
            px, sz = float(x["bkPx"]), float(x["sz"])
            side = x.get("posSide")
            if side not in ("long", "short"):     # net mode: order side sell closes a long
                side = "long" if x.get("side") == "sell" else "short"
            usd, coins = okx_usd(inst, px, sz)
            rows.append([recv or now(), "okx", item["instId"], side, px, sz, usd, ms_iso(x.get("ts")), coins, LOGGER_V])
    return rows


def parse_bybit(d, recv=None):
    rows = []
    data = d.get("data")
    for x in data if isinstance(data, list) else []:
        # S = side of the liquidated POSITION: Buy -> a long was liquidated (official docs, see module docstring)
        side = "long" if x.get("S") == "Buy" else "short"
        px, qty = float(x["p"]), float(x["v"])
        rows.append([recv or now(), "bybit", x["s"], side, px, qty, round(px * qty, 2), ms_iso(x.get("T")), qty,
                     LOGGER_V])
    return rows


def _first_pos(*vals):
    """First value that parses to a positive number. Binance sends ap/z as the STRING "0" while the
    liquidation order is not filled yet, and a non-empty string is truthy, so `a or b` would keep the zero."""
    last = 0.0
    for v in vals:
        try:
            last = float(v)
        except (TypeError, ValueError):
            continue
        if last > 0:
            return last
    return last


def parse_binance(d, recv=None):
    rows = []
    for ev in d if isinstance(d, list) else [d]:
        ev = ev.get("data", ev) if isinstance(ev, dict) else {}     # combined-stream wrapper
        o = ev.get("o") or {}
        if not o:
            continue
        # S = side of the liquidation ORDER: SELL closes a long
        side = "short" if o.get("S") == "BUY" else "long"
        px, qty = _first_pos(o.get("ap"), o.get("p")), _first_pos(o.get("z"), o.get("q"))
        if o.get("st") == 2 or str(o.get("s", "")).endswith("_PERP") or "USD_" in str(o.get("s", "")):
            usd = qty * (100 if str(o.get("s", "")).startswith("BTC") else 10)   # COIN-M: qty in contracts
            coins = usd / px if px else ""
        else:
            usd, coins = px * qty, qty
        rows.append([recv or now(), "binance", o["s"], side, px, qty, round(usd, 2), ms_iso(o.get("T")),
                     round(coins, 8) if coins != "" else "", LOGGER_V])
    return rows


# ------------------------------------------------------------------ streams

def _got(name, n_rows):
    s = stat(name)
    s["msgs"] += 1
    s["msgs_hb"] += 1
    s["last_msg"] = time.time()
    if n_rows:
        s["rows"] += n_rows
        s["rows_hb"] += n_rows
        s["last_data"] = time.time()
        PROVEN.setdefault(name, set()).add(s["url"])


def _handle(name, parse, msg, *args):
    """Parse one frame and write its rows. A frame that cannot be parsed is counted and skipped: dropping the
    connection for it would lose data during the reconnect backoff."""
    try:
        rows = parse(json.loads(msg), *args)
        for r in rows:
            write(r)
        n = len(rows)
    except Exception as e:  # noqa: BLE001
        s = stat(name)
        s["bad"] = s.get("bad", 0) + 1
        if s["bad"] <= 5 or s["bad"] % 1000 == 0:
            print(now(), name, f"bad frame #{s['bad']}:", repr(e)[:120], repr(msg)[:160], flush=True)
        n = 0
    _got(name, n)


async def _recv(ws, name, timeout=STALE_S):
    try:
        return await asyncio.wait_for(ws.recv(), timeout)
    except asyncio.TimeoutError:
        raise RuntimeError(f"{name}: no frame for {timeout:.0f}s - reconnecting") from None


async def _pinger(ws, text, every=20):
    while True:
        await asyncio.sleep(every)
        await ws.send(text)


async def okx(url):
    inst = await asyncio.to_thread(okx_instruments)
    async with websockets.connect(url, ping_interval=20) as ws:
        stat("okx").update(connected=1, url=url)
        await ws.send(json.dumps({"op": "subscribe", "args": [{"channel": "liquidation-orders", "instType": "SWAP"}]}))
        task = asyncio.create_task(_pinger(ws, "ping"))
        try:
            while True:
                msg = await _recv(ws, "okx")
                if msg == "pong":
                    _got("okx", 0)
                    continue
                if time.time() - _OKX_INST["ts"] > 6 * 3600:
                    inst = await asyncio.to_thread(okx_instruments)
                _handle("okx", parse_okx, msg, inst)
        finally:
            task.cancel()


async def bybit(url):
    async with websockets.connect(url, ping_interval=None) as ws:
        stat("bybit").update(connected=1, url=url)
        await ws.send(json.dumps({"op": "subscribe", "args": [f"allLiquidation.{s}" for s in BYBIT_SYMBOLS]}))
        task = asyncio.create_task(_pinger(ws, json.dumps({"op": "ping"})))
        try:
            while True:
                _handle("bybit", parse_bybit, await _recv(ws, "bybit"))
        finally:
            task.cancel()


async def binance(url):
    # Binance sends no application frames while nothing is liquidated; the library answers its protocol pings
    # and our own keepalive (ping_interval) detects a dead socket. Silence on a healthy socket for
    # SILENCE_ROTATE_MIN means "wrong path" (legacy vs /market): raise so that forever() rotates the URL.
    async with websockets.connect(url, ping_interval=20, ping_timeout=30) as ws:
        stat("binance").update(connected=1, url=url)
        t_conn = time.time()
        while True:
            try:
                msg = await asyncio.wait_for(ws.recv(), BINANCE_POLL_S)
            except asyncio.TimeoutError:
                last = stat("binance")["last_data"] or 0
                proven = url in PROVEN.get("binance", ())
                limit_min = SILENCE_ROTATE_MIN * (PROVEN_SILENCE_MULT if proven else 1.0)
                if time.time() - max(last, t_conn) > limit_min * 60:
                    PROVEN.get("binance", set()).discard(url)      # give the other URLs a chance again
                    raise RuntimeError(f"binance: no data for {limit_min:.0f} min on {url} - rotating") from None
                continue
            _handle("binance", parse_binance, msg)


async def forever(name, fn):
    delay, k = RECONNECT_MIN_S, 0
    urls = URLS[name]
    while True:
        t0 = time.time()
        try:
            await fn(urls[k % len(urls)])
        except Exception as e:  # noqa: BLE001 - reconnect on anything
            stat(name)["last_error"] = f"{now()} {repr(e)[:160]}"
            print(now(), name, "error:", repr(e)[:200], flush=True)
        s = stat(name)
        s["connected"] = 0
        s["reconnects"] += 1
        if urls[k % len(urls)] not in PROVEN.get(name, ()):
            k += 1                                 # next URL (only Binance has more than one); a proven URL is kept
        delay = RECONNECT_MIN_S if time.time() - t0 > 300 else min(delay * 2, 300)
        await asyncio.sleep(delay)


async def heartbeat():
    while True:
        await asyncio.sleep(HEARTBEAT_MIN * 60)
        try:
            write_heartbeat()
        except Exception as e:  # noqa: BLE001
            print(now(), "heartbeat error:", repr(e)[:200], flush=True)


async def main():
    enabled = os.environ.get("LIQ_EXCHANGES", "okx bybit binance").split()
    streams = [(n, f) for n, f in (("okx", okx), ("bybit", bybit), ("binance", binance)) if n in enabled]
    for n, _ in streams:
        stat(n)
    print(now(), "liq_logger v2 start:", " ".join(n for n, _ in streams), flush=True)
    tasks = [forever(n, f) for n, f in streams]
    if HEARTBEAT_MIN > 0:
        tasks.append(heartbeat())
    await asyncio.gather(*tasks)


if __name__ == "__main__":
    asyncio.run(main())
