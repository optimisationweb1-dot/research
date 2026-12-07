#!/usr/bin/env python3
"""Deterministic replay of the two forward-test bots: what SHOULD they have done since launch?

The replay does not re-implement the bots. It runs the real entry points
    live.tsmom_bot.run(mode, symbols, risk_pct, max_open_risk_pct, dd_halt_pct, leverage, hedged)
    live.crowd_bot.run(symbols)
once per simulated cron tick against a simulated exchange (SimExchange) and a simulated clock, with a
separate state directory. Everything the bots decide (signal_from_candles, sizing, risk cap, drawdown
halt, last_bar bookkeeping, reconciliation, record_trade, crowd_bot.signals / process_symbol) is the
live code itself. Only the outside world is replaced:

    make_exchange()            -> SimExchange: BingX candles from a local cache (fetched with ccxt, the
                                  bots' own source), real BingX market limits/precisions, a matching
                                  engine for market and STOP_MARKET reduce-only orders, wallet balance
    now_utc() / time.time()    -> simulated clock (daily 00:07 UTC for TSMOM, every 4h at :07 for crowd)
    telegram()                 -> captured (never sent)
    crowd_bot.fetch_ratio()    -> Binance long/short account ratio rebuilt from the data.binance.vision
                                  archive (see RATIO below); with --ratio api the bot's own fetch_ratio
                                  runs against an emulation of the REST endpoint as observed on 2026-12-07

APPROXIMATIONS (every place where the replay cannot be exact)
  A1 ticker price at the run   = open of the candle that is forming at the run time (the daily open for
                                 the 00:07 run). The real bot uses the last price ~7 minutes later.
  A2 market fills              = ticker price * (1 +/- slip), slip 2 bps, taker fee 0.05% (BingX VIP0 fee
                                 rates as returned by the BingX contracts endpoint). Real fills differ.
  A3 live stops                = STOP_MARKET triggers when the daily MARK-price candle (BingX mark klines;
                                 last-price candle if mark is missing) touches the stop; fill = stop price
                                 (or the candle open if it gapped through) * (1 -/+ slip). Intraday time
                                 of the trigger is unknown at daily resolution; the stop is assumed to
                                 exist for the whole candle of the entry day (it is placed ~00:07).
  A4 paper stops               = as the bot does it: checked once a day on the closed last-price candle.
  A5 funding payments          = NOT simulated (the bots do not account for them either).
  A6 market limits/precisions  = BingX values at the time the cache was built (not as of each day).
  A7 one run per tick          = the 00:37 retry of the cron line is not simulated (it is a no-op after a
                                 successful 00:07 run and crashes the same way after a crashed one).
  A8 crowd ratio (RATIO)       = archive column count_long_short_ratio, re-stamped to the REST API's
                                 convention and rounded like the API (4-decimal account shares); see
                                 ratio_api_like(). Days whose archive stamp convention is unknown
                                 fall back to the documented switch dates.
  A9 exchange behaviour        = SimExchange accepts every well-formed order. Rejections, partial fills,
                                 outages, ADL and liquidations are not simulated (fault injection exists
                                 for the tests only).

CLI
    python3 -m live.replay fetch                      # refresh the BingX cache (needs network)
    python3 -m live.replay tsmom --start 2026-10-01 --equity 1000 --risk 0.25 --symbols BTC ETH
    python3 -m live.replay crowd --start 2026-10-01
    python3 -m live.replay sweep --from 2026-10-01 --to 2026-10-14 --symbols BTC ETH
    python3 -m live.replay xcheck --start 2026-10-01  # cross-check against bt.engine on Binance data
    python3 -m live.replay ratio-check                # archive vs REST long/short ratio (needs the API)
    python3 -m live.replay all                        # everything used by results/replay_2026Q4.md
See live/REPLAY.md.
"""
import argparse
import contextlib
import csv
import importlib
import io
import json
import math
import os
import shutil
import subprocess
import sys
import tempfile
import time as _time
import traceback
import types
import urllib.parse
from datetime import datetime, timezone

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
TRADING = os.path.dirname(HERE)
CACHE = os.path.join(TRADING, "data", "bingx")              # gitignored
RESULTS = os.path.join(TRADING, "results")
MARKETS_SNAPSHOT = os.path.join(RESULTS, "replay_markets_bingx.json")
PATCH_FILE = os.path.join(RESULTS, "replay_bot_patches.diff")
DAY, H4, MIN = 86400000, 4 * 3600000, 60000
RUN_OFFSET = 7 * MIN                                         # cron runs at :07
TF_MS = {"1d": DAY, "4h": H4}
ALL20 = ("BTC ETH SOL XRP DOGE BNB ADA AVAX LINK LTC "
         "APT ARB ATOM BCH DOT ETC FIL NEAR OP UNI").split()
MAIN10 = ALL20[:10]


def ms(x):
    """'2026-10-01' / '2026-10-01T00:07' / Timestamp / int ms -> int ms (UTC)."""
    if isinstance(x, (int, np.integer)):
        return int(x)
    t = pd.Timestamp(x)
    t = t.tz_localize("UTC") if t.tzinfo is None else t.tz_convert("UTC")
    return int(t.timestamp() * 1000)


def iso(t, fmt="%Y-%m-%d %H:%M"):
    return datetime.fromtimestamp(int(t) / 1000, timezone.utc).strftime(fmt)


def usym(base):
    return f"{base}/USDT:USDT"


# =========================================================================== BingX cache

_EX = None


def _ccxt_bingx():
    """The bots' own exchange factory (public endpoints only), markets loaded once per process."""
    global _EX
    if _EX is None:
        from live.tsmom_bot import make_exchange   # honours CA_BUNDLE (proxied sandboxes); TLS is always verified
        ex = make_exchange(keys=False)
        _retry(ex.load_markets)
        _EX = ex
    return _EX


def _retry(fn, tries=10, what=""):
    import ccxt
    for k in range(tries):
        try:
            return fn()
        except (ccxt.NetworkError, ccxt.OperationFailed) as e:   # BingX 100410 "system busy" = rate limit
            if k == tries - 1:
                raise
            _time.sleep(min(30, 2.0 * (k + 1)))
    raise RuntimeError(what)


_MK_KEYS = ("id", "symbol", "base", "quote", "settle", "type", "spot", "swap", "future", "option", "contract",
            "linear", "inverse", "active", "contractSize", "precision", "limits", "taker", "maker")


def bingx_markets(refresh=False, symbols=ALL20):
    """ccxt market dicts (without 'info') for the given bases. Order of preference: cache -> network ->
    the small snapshot committed under results/ (so the replay and the tests run offline)."""
    path = os.path.join(CACHE, "markets.json")
    if not refresh and os.path.exists(path):
        mk = json.load(open(path))
        if all(usym(b) in mk["markets"] for b in symbols):
            return mk
    try:
        ex = _ccxt_bingx()
        out = {"fetched": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "source": "ccxt bingx load_markets", "markets": {}}
        for b in sorted(set(symbols) | set(ALL20)):
            m = ex.markets.get(usym(b))
            if m:
                d = {k: m.get(k) for k in _MK_KEYS}
                d["fees_info"] = {k: m["info"].get(k) for k in ("takerFeeRate", "makerFeeRate", "tradeMinQuantity", "tradeMinUSDT")}
                out["markets"][usym(b)] = d
        os.makedirs(CACHE, exist_ok=True)
        json.dump(out, open(path, "w"), indent=1)
        return out
    except Exception:
        if os.path.exists(MARKETS_SNAPSHOT):
            return json.load(open(MARKETS_SNAPSHOT))
        raise


def bingx_candles(base, tf, since, price="last", refresh=False, need_until=None):
    """[[open_ms, o, h, l, c, v], ...] oldest first, including the candle that is forming now.
    Cached in data/bingx/<tf>[_mark]/<BASE>.csv; re-fetched when the cache does not reach `since` or
    `need_until`. Mark-price klines are stamped by BingX with the candle CLOSE time - 1 ms; they are
    re-stamped here to the open time."""
    sub = tf + ("_mark" if price == "mark" else "")
    path = os.path.join(CACHE, sub, f"{base}.csv")
    step = TF_MS[tf]
    since = int(since) // step * step
    rows = None
    if os.path.exists(path) and not refresh:
        rows = [[float(x) for x in r] for r in csv.reader(open(path))]
        for r in rows:
            r[0] = int(r[0])
        ok = rows and rows[0][0] <= since and (need_until is None or rows[-1][0] + step > need_until)
        if not ok:
            rows = None
    if rows is None:
        ex = _ccxt_bingx()
        out, cur = {}, since
        params = {"price": "mark"} if price == "mark" else {}
        while True:
            got = _retry(lambda: ex.fetch_ohlcv(usym(base), tf, since=cur, limit=1000, params=dict(params)))
            for r in got:
                t = int(r[0])
                if price == "mark":
                    t = (t + 1) - step if (t + 1) % step == 0 else t // step * step
                out[t] = [t] + [float(x) for x in r[1:6]]
            if len(got) < 1000:
                break
            cur = max(out) + step
            _time.sleep(0.3)
        rows = [out[k] for k in sorted(out) if k >= since]
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", newline="") as f:
            csv.writer(f).writerows(rows)
        _time.sleep(0.4)
    return rows


def fetch_all(start, symbols=ALL20, crowd_symbols=MAIN10, refresh=True, log=print):
    """Refresh everything the replay needs: markets, 1d last + mark candles (TSMOM), 4h candles (crowd)."""
    s = ms(start)
    bingx_markets(refresh=refresh, symbols=symbols)
    for b in symbols:
        a = bingx_candles(b, "1d", s - 170 * DAY, refresh=refresh)
        try:
            m = bingx_candles(b, "1d", s - 5 * DAY, price="mark", refresh=refresh)
        except Exception as e:      # mark klines are optional (A3 falls back to last-price candles)
            m = []
            log(f"{b}: mark klines unavailable ({e})")
        log(f"{b} 1d: {len(a)} candles {iso(a[0][0])}..{iso(a[-1][0])}; mark {len(m)}")
    for b in crowd_symbols:
        a = bingx_candles(b, "4h", s - 75 * DAY, refresh=refresh)
        log(f"{b} 4h: {len(a)} candles {iso(a[0][0])}..{iso(a[-1][0])}")


# =========================================================================== bots (original or patched copy)

def load_bots(bot_dir=None):
    """(tsmom_bot, crowd_bot) modules. bot_dir=None -> the real live package. Otherwise a directory with
    (possibly patched) copies of tsmom_bot.py and crowd_bot.py, imported as an isolated `live` package so
    that crowd_bot's `from live.tsmom_bot import ...` binds to the copy, not to the original."""
    if bot_dir is None:
        from live import crowd_bot, tsmom_bot
        return tsmom_bot, crowd_bot
    saved = {k: sys.modules.pop(k) for k in list(sys.modules) if k == "live" or k.startswith("live.")}
    pkg = types.ModuleType("live")
    pkg.__path__ = [bot_dir]
    sys.modules["live"] = pkg
    try:
        tb = importlib.import_module("live.tsmom_bot")
        cb = importlib.import_module("live.crowd_bot")
    finally:
        for k in [k for k in sys.modules if k == "live" or k.startswith("live.")]:
            del sys.modules[k]
        sys.modules.update(saved)
    return tb, cb


def patched_copy(diff=PATCH_FILE, dest=None):
    """Copy live/tsmom_bot.py and live/crowd_bot.py into a temporary tree and apply the proposed diff
    there (the real files are never touched). Returns the directory to pass to load_bots().
    If the diff is already applied to the real files, the copy is returned unchanged."""
    root = dest or tempfile.mkdtemp(prefix="replay_patched_")
    d = os.path.join(root, "trading", "live")
    os.makedirs(d, exist_ok=True)
    for f in ("tsmom_bot.py", "crowd_bot.py"):
        shutil.copy(os.path.join(HERE, f), os.path.join(d, f))
    open(os.path.join(d, "__init__.py"), "w").close()
    r = subprocess.run(["patch", "-p1", "--forward", "-d", root, "-i", os.path.abspath(diff)],
                       capture_output=True, text=True)
    if r.returncode != 0:
        rev = subprocess.run(["patch", "-p1", "-R", "--dry-run", "-d", root, "-i", os.path.abspath(diff)],
                             capture_output=True, text=True)
        if rev.returncode != 0:
            raise RuntimeError(f"cannot apply {diff}:\n{r.stdout}\n{r.stderr}")
    for f in os.listdir(d):
        if f.endswith((".orig", ".rej")):
            os.remove(os.path.join(d, f))
    return d


def patch_already_applied(diff=PATCH_FILE):
    root = tempfile.mkdtemp(prefix="replay_chk_")
    try:
        d = os.path.join(root, "trading", "live")
        os.makedirs(d)
        for f in ("tsmom_bot.py", "crowd_bot.py"):
            shutil.copy(os.path.join(HERE, f), os.path.join(d, f))
        r = subprocess.run(["patch", "-p1", "-R", "--dry-run", "-d", root, "-i", os.path.abspath(diff)],
                           capture_output=True, text=True)
        return r.returncode == 0
    finally:
        shutil.rmtree(root, ignore_errors=True)


# =========================================================================== simulated exchange

class SimExchange:
    """Stand-in for ccxt.bingx inside the bots. Public side: candles truncated to the simulated clock,
    ticker, real precision/limit rules (delegated to a ccxt.bingx instance with the cached markets).
    Private side (TSMOM --mode live): one-way or hedge account, market orders, STOP_MARKET reduce-only
    orders that trigger on the candles, wallet balance in USDT."""

    def __init__(self, candles, markets, mark=None, equity=1000.0, taker=0.0005, slip=0.0002,
                 account_hedged=False, create_returns_average=False):
        import ccxt
        self._ccxt = ccxt
        self._px = ccxt.bingx({"options": {"defaultType": "swap"}})
        self._px.set_markets({k: dict(v) for k, v in markets.items()})
        self.markets = self._px.markets
        self.c = {k: np.asarray(v, dtype=float) for k, v in candles.items()}     # (symbol, tf) -> rows
        self.mark = {k: np.asarray(v, dtype=float) for k, v in (mark or {}).items()}
        self.now = 0
        self.taker, self.slip = taker, slip
        self.account_hedged = account_hedged
        self.create_returns_average = create_returns_average
        self.balance = float(equity)
        self.pos = {}            # symbol -> {"side","qty","entry"}
        self.orders = {}         # id -> order dict
        self.fills = []          # every execution: dict(time, symbol, side, qty, price, fee, kind, order, pnl)
        self.trips = []          # round trips: one dict per position from flat to flat (the replay's "truth")
        self.calls = []          # (now, method, symbol) - private API calls, for tests
        self.faults = []         # callables (method, symbol, params) -> Exception | None, checked BEFORE the call acts
        self.post_faults = []    # same, checked AFTER a market order was executed ("timeout after the fill")
        self.positions_glitch = 0   # tests: the next N fetch_positions() calls return an empty list
        self.last_symbol = None
        self._oid = 1000
        self._stops_checked_until = {}

    # ---- clock ----------------------------------------------------------------------------------
    def advance(self, now_ms):
        """Move the clock; resting stop orders are matched against every candle that closed meanwhile."""
        now_ms = int(now_ms)
        for o in [o for o in self.orders.values() if o["status"] == "open" and o["kind"] == "stop"]:
            self._match_stop(o, now_ms)
        self.now = now_ms

    def _rows(self, symbol, tf):
        return self.c.get((symbol, tf))

    def _match_stop(self, o, now_ms):
        sym = o["symbol"]
        rows = self.mark.get((sym, "1d"))
        last = self._rows(sym, "1d")
        if last is None:
            return
        t0 = o["created"] // DAY * DAY            # candle in which the stop was placed (A3)
        for r in last[(last[:, 0] >= max(t0, o.get("checked", 0))) & (last[:, 0] + DAY <= now_ms)]:
            t = int(r[0])
            o["checked"] = t + DAY
            mr = None
            if rows is not None and len(rows):
                i = np.searchsorted(rows[:, 0], t)
                if i < len(rows) and int(rows[i, 0]) == t:
                    mr = rows[i]
            trig = mr if mr is not None else r
            sell = o["side"] == "sell"            # sell stop protects a long
            hit = trig[3] <= o["stopPrice"] if sell else trig[2] >= o["stopPrice"]
            if not hit:
                continue
            gap = trig[1] < o["stopPrice"] if sell else trig[1] > o["stopPrice"]
            px = (trig[1] if gap else o["stopPrice"]) * (1 - self.slip if sell else 1 + self.slip)
            p = self.pos.get(sym)
            if not p:                              # reduce-only stop without a position: BingX cancels it
                o["status"] = "canceled"
                return
            qty = min(o["amount"], p["qty"])
            self._execute(sym, o["side"], qty, px, "stop", o["id"], t_exec=t + DAY - 1, reduce=True)
            o.update(status="closed", average=px, filled=qty, lastTradeTimestamp=t + DAY - 1, trigger_day=t)
            return

    # ---- public API -----------------------------------------------------------------------------
    def load_markets(self, reload=False, params=None):
        return self.markets

    def amount_to_precision(self, symbol, amount):
        return self._px.amount_to_precision(symbol, amount)

    def price_to_precision(self, symbol, price):
        return self._px.price_to_precision(symbol, price)

    def fetch_ohlcv(self, symbol, timeframe="1d", since=None, limit=None, params=None):
        self.last_symbol = symbol
        rows = self._rows(symbol, timeframe)
        if rows is None:
            raise self._ccxt.BadSymbol(f"sim: no {timeframe} candles for {symbol}")
        step = TF_MS[timeframe]
        rows = rows[rows[:, 0] <= self.now]
        if since is not None:
            rows = rows[rows[:, 0] >= since]
        if limit:
            rows = rows[-int(limit):]
        out = [[int(r[0])] + [float(x) for x in r[1:6]] for r in rows]
        if out and out[-1][0] + step > self.now:   # the forming candle: only its open is known (A1)
            o = out[-1][1]
            out[-1] = [out[-1][0], o, o, o, o, 0.0]
        return out

    def price(self, symbol):
        """Last price at the simulated time = open of the forming candle (finest timeframe cached)."""
        for tf in ("4h", "1d"):
            rows = self._rows(symbol, tf)
            if rows is None:
                continue
            i = np.searchsorted(rows[:, 0], self.now, side="right") - 1
            if i < 0:
                continue
            forming = rows[i, 0] + TF_MS[tf] > self.now
            return float(rows[i, 1] if forming else rows[i, 4])
        raise self._ccxt.BadSymbol(f"sim: no price for {symbol}")

    def fetch_ticker(self, symbol, params=None):
        self.last_symbol = symbol
        return {"symbol": symbol, "last": self.price(symbol), "timestamp": self.now}

    # ---- private API ----------------------------------------------------------------------------
    def _call(self, method, symbol=None, params=None):
        self.calls.append((self.now, method, symbol))
        for f in list(self.faults):
            e = f(method, symbol, params or {})
            if e is not None:
                raise e

    def fetch_balance(self, params=None):
        self._call("fetch_balance")
        used = sum(p["qty"] * p["entry"] for p in self.pos.values()) / 3.0
        return {"info": {}, "total": {"USDT": self.balance}, "free": {"USDT": self.balance - used},
                "used": {"USDT": used}, "USDT": {"total": self.balance, "free": self.balance - used, "used": used}}

    def fetch_positions(self, symbols=None, params=None):
        self._call("fetch_positions")
        if self.positions_glitch > 0:
            self.positions_glitch -= 1
            return []
        return [{"symbol": s, "contracts": p["qty"], "side": p["side"], "entryPrice": p["entry"],
                 "hedged": self.account_hedged, "info": {}}
                for s, p in self.pos.items() if p["qty"] > 0 and (not symbols or s in symbols)]

    def fetch_position_mode(self, symbol=None, params=None):
        self._call("fetch_position_mode", symbol)
        return {"info": {}, "hedged": self.account_hedged}

    def set_leverage(self, leverage, symbol=None, params=None):
        self._call("set_leverage", symbol, params)
        return {"leverage": leverage, "symbol": symbol}

    def _next_id(self):
        self._oid += 1
        return str(self._oid)

    def _execute(self, symbol, side, qty, px, kind, oid, t_exec=None, reduce=False):
        fee = px * qty * self.taker
        p = self.pos.get(symbol)
        pnl = 0.0
        want = "long" if side == "buy" else "short"
        if p and p["side"] != want:                # closing (netting; the bots never flip in one order)
            d = 1 if p["side"] == "long" else -1
            q = min(qty, p["qty"])
            pnl = d * (px - p["entry"]) * q
            p["qty"] = round(p["qty"] - q, 12)
            if p["qty"] <= 0:
                del self.pos[symbol]
            rest = qty - q
            if rest > 1e-12 and not reduce:
                self.pos[symbol] = {"side": want, "qty": rest, "entry": px}
        elif reduce:
            raise self._ccxt.InvalidOrder("sim: reduce-only order would increase the position")
        elif p:
            tot = p["qty"] + qty
            p["entry"] = (p["entry"] * p["qty"] + px * qty) / tot
            p["qty"] = tot
        else:
            self.pos[symbol] = {"side": want, "qty": qty, "entry": px}
        self.balance += pnl - fee
        self._trip(symbol, want, qty, px, fee, pnl, kind, int(t_exec if t_exec is not None else self.now))
        self.fills.append({"time": int(t_exec if t_exec is not None else self.now), "symbol": symbol, "side": side,
                           "qty": qty, "price": px, "fee": fee, "kind": kind, "order": oid, "pnl": pnl,
                           "balance": self.balance})

    def _trip(self, symbol, want, qty, px, fee, pnl, kind, t):
        cur = next((x for x in reversed(self.trips) if x["symbol"] == symbol and x["open"]), None)
        if cur is None or cur["side"] == want:          # opening or adding
            if cur is None:
                cur = {"symbol": symbol, "side": want, "qty": 0.0, "entry": 0.0, "entry_time": t, "fees": 0.0,
                       "pnl": 0.0, "exit": None, "exit_time": None, "exit_kind": None, "open": True, "closed_qty": 0.0,
                       "adds": 0}
                self.trips.append(cur)
            else:
                cur["adds"] += 1
            cur["entry"] = (cur["entry"] * cur["qty"] + px * qty) / (cur["qty"] + qty)
            cur["qty"] += qty
            cur["fees"] += fee
            return
        q = min(qty, cur["qty"] - cur["closed_qty"])    # reducing
        cur["exit"] = ((cur["exit"] or 0.0) * cur["closed_qty"] + px * q) / (cur["closed_qty"] + q)
        cur["closed_qty"] += q
        cur["fees"] += fee
        cur["pnl"] += pnl
        cur["exit_time"], cur["exit_kind"] = t, kind
        if cur["closed_qty"] >= cur["qty"] - 1e-12:
            cur["open"] = False

    def create_order(self, symbol, type, side, amount, price=None, params=None):
        params = dict(params or {})
        self.last_symbol = symbol
        self._call("create_order", symbol, params)
        mk = self.markets[symbol]
        amount = float(self._px.amount_to_precision(symbol, amount))       # ccxt truncates, raises on zero
        stop_px = params.get("stopLossPrice")
        hedged = bool(params.get("hedged"))
        reduce = bool(params.get("reduceOnly")) or stop_px is not None
        if hedged != self.account_hedged:          # BingX rejects positionSide that does not fit the account mode
            raise self._ccxt.BadRequest('bingx {"code":109400,"msg":"positionSide does not match the position mode"} (sim)')
        if amount < (mk["limits"]["amount"]["min"] or 0):
            raise self._ccxt.InvalidOrder(f'bingx {{"code":101400,"msg":"The minimum order amount is {mk["limits"]["amount"]["min"]}"}} (sim)')
        oid = self._next_id()
        if stop_px is not None:
            stop_px = float(self._px.price_to_precision(symbol, stop_px))
            last = self.price(symbol)
            if (side == "sell" and stop_px >= last) or (side == "buy" and stop_px <= last):
                raise self._ccxt.InvalidOrder("sim: stop price is on the wrong side of the market")
            p = self.pos.get(symbol)
            if not p or p["side"] != ("long" if side == "sell" else "short"):
                raise self._ccxt.InvalidOrder("sim: reduce-only stop without a position to reduce")
            o = {"id": oid, "symbol": symbol, "type": "STOP_MARKET", "side": side, "amount": amount, "kind": "stop",
                 "stopPrice": stop_px, "status": "open", "average": None, "filled": 0.0, "created": self.now,
                 "reduceOnly": True, "info": {}}
            self.orders[oid] = o
            return {k: o[k] for k in ("id", "symbol", "type", "side", "amount", "status", "average", "info")}
        if type != "market":
            raise self._ccxt.NotSupported("sim: only market and stop-market orders")
        last = self.price(symbol)
        px = last * (1 + self.slip if side == "buy" else 1 - self.slip)
        if reduce:
            p = self.pos.get(symbol)
            if not p or p["side"] != ("long" if side == "sell" else "short"):
                raise self._ccxt.InvalidOrder('bingx {"code":80001,"msg":"no position to reduce"} (sim)')
            amount = min(amount, p["qty"])
        self._execute(symbol, side, amount, px, "market", oid, reduce=reduce)
        o = {"id": oid, "symbol": symbol, "type": "MARKET", "side": side, "amount": amount, "kind": "market",
             "status": "closed", "average": px, "filled": amount, "created": self.now, "reduceOnly": reduce,
             "lastTradeTimestamp": self.now, "info": {}}
        self.orders[oid] = o
        for f in list(self.post_faults):
            e = f("create_order", symbol, params)
            if e is not None:
                raise e
        out = {k: o[k] for k in ("id", "symbol", "type", "side", "amount", "status", "info")}
        # BingX answers a swap market order without avgPrice -> ccxt returns average=None
        out["average"] = px if self.create_returns_average else None
        return out

    def fetch_order(self, id, symbol=None, params=None):
        self._call("fetch_order", symbol)
        o = self.orders.get(str(id))
        if not o:
            raise self._ccxt.OrderNotFound(f"sim: order {id}")
        return {k: o.get(k) for k in ("id", "symbol", "type", "side", "amount", "status", "average", "filled",
                                      "stopPrice", "lastTradeTimestamp", "info")}

    def cancel_order(self, id, symbol=None, params=None):
        self._call("cancel_order", symbol)
        o = self.orders.get(str(id))
        if not o or o["status"] != "open":
            raise self._ccxt.OrderNotFound(f"sim: order {id} is not open")
        o["status"] = "canceled"
        return {"id": o["id"], "status": "canceled"}

    def fetch_open_orders(self, symbol=None, since=None, limit=None, params=None):
        self._call("fetch_open_orders", symbol)
        return [{k: o.get(k) for k in ("id", "symbol", "type", "side", "amount", "status", "stopPrice", "reduceOnly", "info")}
                for o in self.orders.values() if o["status"] == "open" and (symbol is None or o["symbol"] == symbol)]

    # ---- helpers for the reports ------------------------------------------------------------------
    def unrealized(self):
        return sum((1 if p["side"] == "long" else -1) * (self.price(s) - p["entry"]) * p["qty"] for s, p in self.pos.items())

    def naked(self):
        """Symbols with a position but without a resting stop that covers the full quantity."""
        out = []
        for s, p in self.pos.items():
            cover = sum(o["amount"] for o in self.orders.values()
                        if o["status"] == "open" and o["kind"] == "stop" and o["symbol"] == s
                        and o["side"] == ("sell" if p["side"] == "long" else "buy"))
            if cover + 1e-12 < p["qty"]:
                out.append((s, p["qty"], cover))
        return out


def build_sim(symbols, start, tfs=("1d",), equity=1000.0, with_mark=True, **kw):
    s = ms(start)
    mk = bingx_markets(symbols=symbols)["markets"]
    candles, mark = {}, {}
    for b in symbols:
        if usym(b) not in mk:
            continue
        if "1d" in tfs:
            candles[(usym(b), "1d")] = bingx_candles(b, "1d", s - 170 * DAY)
            if with_mark:
                try:
                    mark[(usym(b), "1d")] = bingx_candles(b, "1d", s - 5 * DAY, price="mark")
                except Exception:
                    pass
        if "4h" in tfs:
            candles[(usym(b), "4h")] = bingx_candles(b, "4h", s - 75 * DAY)
    return SimExchange(candles, {k: v for k, v in mk.items()}, mark=mark, equity=equity, **kw)


# =========================================================================== harness

class _Clock:
    """Replacement for the `time` module inside the bots."""
    def __init__(self, sim):
        self.sim = sim

    def time(self):
        return self.sim.now / 1000.0

    def sleep(self, s):
        return None


@contextlib.contextmanager
def harness(mod, sim, state_dir, extra=None, env=None, quiet=True):
    """Point one bot module at the simulated world. Restores everything on exit."""
    saved, captured = {}, []

    def setattr_(m, name, val):
        saved.setdefault((m, name), getattr(m, name, None))
        setattr(m, name, val)

    # crowd_bot imports log/record_trade from its tsmom_bot; those functions read STATE_DIR/now_utc from
    # the globals of the module that defines them, so that namespace is patched as well
    src = mod.record_trade.__globals__
    os.makedirs(state_dir, exist_ok=True)
    for m in [mod]:
        setattr_(m, "STATE_DIR", state_dir)
        setattr_(m, "make_exchange", lambda keys=True: sim)
        setattr_(m, "telegram", lambda msg: captured.append((sim.now, msg)))
        if hasattr(m, "time"):
            setattr_(m, "time", _Clock(sim))
        if hasattr(m, "now_utc"):
            setattr_(m, "now_utc", lambda: datetime.fromtimestamp(sim.now / 1000, timezone.utc))
    g_saved = {}
    if src is not vars(mod):                          # functions defined in another module (crowd -> tsmom)
        for name, val in (("STATE_DIR", state_dir),
                          ("now_utc", lambda: datetime.fromtimestamp(sim.now / 1000, timezone.utc))):
            g_saved[name] = src.get(name)
            src[name] = val
    for (m, name, val) in (extra or []):
        setattr_(m, name, val)
    env_saved = {k: os.environ.get(k) for k in (env or {})}
    os.environ.update({k: str(v) for k, v in (env or {}).items()})
    buf = io.StringIO()
    try:
        with (contextlib.redirect_stdout(buf) if quiet else contextlib.nullcontext()):
            yield captured
    finally:
        for (m, name), val in saved.items():
            setattr(m, name, val)
        for name, val in g_saved.items():
            src[name] = val
        for k, v in env_saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


def _to_ms(x):
    """DatetimeIndex / datetime Series (any unit, tz-aware) -> int64 ms array."""
    idx = pd.DatetimeIndex(x)
    idx = idx.tz_localize("UTC") if idx.tz is None else idx.tz_convert("UTC")
    return np.asarray((idx - pd.Timestamp("1970-01-01", tz="UTC")) // pd.Timedelta(milliseconds=1), dtype=np.int64)


def _read_csv_rows(path):
    if not os.path.exists(path):
        return []
    with open(path, newline="") as f:
        return list(csv.DictReader(f))


# =========================================================================== TSMOM replay

def replay_tsmom(start, end=None, symbols=("BTC", "ETH"), equity=1000.0, risk=0.25, max_open_risk=3.0,
                 dd_halt=15.0, mode="live", hedged=False, leverage=3, bot_dir=None, state_dir=None,
                 account_hedged=None, sim=None, skip_days=(), keep_state=False, label=""):
    """Run live.tsmom_bot.run() once per day at 00:07 UTC from `start` to the last closed daily candle.

    mode='live'  -> BingXBroker against SimExchange (what the real-money bot should have done)
    mode='paper' -> PaperBroker (what `--mode paper` should have printed)
    skip_days    -> iterable of 'YYYY-MM-DD' on which the cron run is skipped (downtime experiments)
    Returns dict(journal, curve, events, state, state_dir, sim, messages)."""
    tb, _ = load_bots(bot_dir)
    s0 = ms(start) // DAY * DAY
    if sim is None:
        sim = build_sim(symbols, s0, tfs=("1d",), equity=equity,
                        account_hedged=hedged if account_hedged is None else account_hedged)
    ref = sim._rows(usym(symbols[0]), "1d")
    last_open = int(ref[-1, 0])                                   # the forming (or last cached) candle
    e0 = min(ms(end) // DAY * DAY, last_open) if end else last_open
    own_dir = state_dir is None
    state_dir = state_dir or tempfile.mkdtemp(prefix="replay_tsmom_")
    skip = {ms(d) // DAY * DAY for d in skip_days}
    events, curve, msgs_all = [], [], []
    env = {"PAPER_EQUITY": equity}
    with harness(tb, sim, state_dir, env=env) as captured:
        day = s0
        while day <= e0:
            now = day + RUN_OFFSET
            sim.advance(now)
            crashed = None
            if day in skip:
                events.append({"time": iso(now), "event": "skipped_run", "symbol": "", "detail": "simulated downtime"})
            else:
                n0 = len(captured)
                try:
                    tb.run(mode, list(symbols), risk, max_open_risk, dd_halt, leverage, hedged)
                except Exception as e:      # cron would log the traceback and exit; nothing is sent to Telegram
                    crashed = f"{type(e).__name__}: {e}"
                    events.append({"time": iso(now), "event": "CRASH", "symbol": sim.last_symbol or "",
                                   "detail": crashed[:300]})
                for _, text in captured[n0:]:
                    msgs_all.append((now, text))
                    for line in text.splitlines():
                        for key in ("skipped", "WARNING", "HALTED", "data error", "not listed", "closed by exchange stop",
                                    "ALERT", "naked", "FAILED"):
                            if key in line:
                                events.append({"time": iso(now), "event": key.strip(), "symbol": line.split()[0], "detail": line[:300]})
                                break
            st = tb.load_state(mode)
            if mode == "live":
                wallet, unreal = sim.balance, sim.unrealized()
            else:
                wallet = st.get("paper_cash") if st.get("paper_cash") is not None else equity
                unreal = sum((1 if p["side"] == "long" else -1) * (sim.price(k) - p["entry"]) * p["qty"]
                             for k, p in st["positions"].items())
            open_risk = sum(abs(p["entry"] - p["stop"]) * p["qty"] for p in st["positions"].values())
            curve.append({"date": iso(day, "%Y-%m-%d"), "wallet": round(wallet, 4), "unrealized": round(unreal, 4),
                          "equity_mtm": round(wallet + unreal, 4), "n_open": len(st["positions"]),
                          "open_risk_usd": round(open_risk, 4), "n_exchange_positions": len(sim.pos) if mode == "live" else "",
                          "naked": ";".join(f"{s}:{q:g}/{c:g}" for s, q, c in sim.naked()) if mode == "live" else "",
                          "crash": crashed or ""})
            day += DAY
        state = tb.load_state(mode)
        trades = _read_csv_rows(os.path.join(state_dir, f"trades_{mode}.csv"))
    journal = _tsmom_journal(trades, state, sim, mode, equity, e0 + RUN_OFFSET, label)
    out = {"journal": journal, "curve": pd.DataFrame(curve), "events": pd.DataFrame(events, columns=["time", "event", "symbol", "detail"]),
           "state": state, "state_dir": state_dir, "sim": sim, "messages": msgs_all, "mode": mode,
           "start": iso(s0, "%Y-%m-%d"), "end": iso(e0, "%Y-%m-%d"), "equity0": equity}
    if own_dir and not keep_state:
        shutil.rmtree(state_dir, ignore_errors=True)
        out["state_dir"] = None
    return out


def _tsmom_journal(trades, state, sim, mode, equity0, end_ms, label):
    """One row per position the BOT knows about (closed: its trades CSV; open: its state file).
    live mode : prices, fees and P&L are the simulated executions (SimExchange round trips);
                R_bot / pnl_bot / exit_bot are what the bot itself wrote to trades_live.csv.
    paper mode: prices are the bot's own paper fills; fees = PAPER_FEE on both sides."""
    fee = sim.taker
    trips = {}
    for tr in sim.trips:
        trips.setdefault(tr["symbol"], []).append(tr)
    stop_day = {o["id"]: o.get("trigger_day") for o in sim.orders.values() if o["kind"] == "stop" and o["status"] == "closed"}
    bot_rows = [dict(t, _open=False) for t in trades] + [dict(p, _open=True) for p in state["positions"].values()]
    per_sym = {}
    for r in bot_rows:
        per_sym.setdefault(r["symbol"], []).append(r)
    rows = []
    for sym, lst in per_sym.items():
        lst.sort(key=lambda r: str(r["entry_time"]))
        tl = trips.get(sym, [])
        paired = mode == "live" and len(tl) == len(lst)
        for i, t in enumerate(lst):
            d = 1 if t["side"] == "long" else -1
            qty, entry, stop = float(t["qty"]), float(t["entry"]), float(t["stop"])
            is_open = t["_open"]
            exit_bot = float("nan") if is_open else float(t["exit"])
            exit_px = sim.price(sym) if is_open else exit_bot
            fees = (entry + exit_px) * qty * fee
            gross = d * (exit_px - entry) * qty
            note = ""
            if paired:
                tr = tl[i]
                entry, qty = tr["entry"], tr["qty"]
                if not is_open and not tr["open"]:
                    exit_px, gross, fees = tr["exit"], tr["pnl"], tr["fees"]
                else:
                    gross = d * (exit_px - entry) * qty
                    fees = tr["fees"] + exit_px * qty * fee
                if tr["adds"]:
                    note = f"position was added to {tr['adds']}x on the exchange"
                if is_open != tr["open"]:
                    note = "bot and exchange disagree whether the position is open"
            elif mode == "live":
                note = "bot journal and exchange executions do not pair up"
            risk_usd = abs(entry - stop) * qty
            sd = stop_day.get(str(t.get("stop_order") or ""))
            rows.append({"scenario": label, "symbol": sym.split("/")[0], "side": t["side"],
                         "signal_bar": iso(int(float(t["entry_bar"])), "%Y-%m-%d"), "z_entry": float(t["z_entry"]),
                         "entry_time": str(t["entry_time"])[:16].replace("T", " "), "entry": entry, "qty": qty, "stop": stop,
                         "risk_usd": round(risk_usd, 4), "risk_planned": float(t["risk_usd"]),
                         "exit_time": "" if is_open else str(t["exit_time"])[:16].replace("T", " "),
                         "stop_day": iso(sd, "%Y-%m-%d") if sd is not None and not is_open else "",
                         "exit": exit_px, "reason": "OPEN (marked to market)" if is_open else t["reason"],
                         "fees": round(fees, 4), "pnl_usd": round(gross - fees, 4),
                         "R": round((gross - fees) / risk_usd, 4) if risk_usd else float("nan"),
                         "R_bot": float("nan") if is_open else float(t["R_est"]),
                         "pnl_bot": float("nan") if is_open else float(t["pnl_est"]), "exit_bot": exit_bot,
                         "status": "open" if is_open else "closed", "note": note})
    for sym, tl in trips.items():                       # exchange positions the bot does not know about
        if mode == "live" and len(tl) != len(per_sym.get(sym, [])):
            for tr in tl[len(per_sym.get(sym, [])):]:
                rows.append({"scenario": label, "symbol": sym.split("/")[0], "side": tr["side"], "signal_bar": "",
                             "z_entry": float("nan"), "entry_time": iso(tr["entry_time"]), "entry": tr["entry"], "qty": tr["qty"],
                             "stop": float("nan"), "risk_usd": float("nan"), "risk_planned": float("nan"),
                             "exit_time": "" if tr["open"] else iso(tr["exit_time"]), "stop_day": "",
                             "exit": tr["exit"] if not tr["open"] else sim.price(sym), "reason": "UNMANAGED exchange position",
                             "fees": round(tr["fees"], 4), "pnl_usd": round(tr["pnl"] - tr["fees"], 4), "R": float("nan"),
                             "R_bot": float("nan"), "pnl_bot": float("nan"), "exit_bot": float("nan"),
                             "status": "open" if tr["open"] else "closed", "note": "not in the bot's state/journal"})
    closed = sorted([r for r in rows if r["status"] == "closed"], key=lambda r: (r["exit_time"], r["entry_time"], r["symbol"]))
    opened = sorted([r for r in rows if r["status"] == "open"], key=lambda r: (r["entry_time"], r["symbol"]))
    eq = equity0
    for r in closed:
        eq += r["pnl_usd"]
        r["equity_after"] = round(eq, 4)
    for r in opened:
        r["equity_after"] = float("nan")
    cols = ["scenario", "symbol", "side", "signal_bar", "z_entry", "entry_time", "entry", "qty", "stop", "risk_usd",
            "risk_planned", "exit_time", "stop_day", "exit", "reason", "fees", "pnl_usd", "R", "R_bot", "pnl_bot",
            "exit_bot", "equity_after", "status", "note"]
    return pd.DataFrame(closed + opened, columns=cols)


# =========================================================================== crowd ratio (RATIO, A8)

# data.binance.vision `metrics` stamps: 'T' = row stamped T covers [T, T+5m) and is published by the REST
# API with timestamp T+5m; 'E' = archive stamp == REST timestamp. Verified 2026-12-07 on BTC/ETH/DOGE,
# 2026-11-07..12-05, against /futures/data/globalLongShortAccountRatio (see results/replay_2026Q4.md).
STAMP_RUNS_FALLBACK = [("2024-01-01", "2025-09-16", "E"), ("2025-09-17", "2025-09-30", "T"),
                       ("2025-10-01", "2026-02-04", "E"), ("2026-02-05", "2026-11-15", "T"),
                       ("2026-11-16", "2099-12-31", "E")]


def _metrics_frame(base, lo_ms, hi_ms):
    """Archive rows (ts, count_long_short_ratio) for [lo, hi). Uses trading/data/metrics/<SYM>.parquet when
    it reaches back to `lo`, otherwise downloads the daily files from data.binance.vision into the replay
    cache (data/bingx/metrics/, gitignored)."""
    sym = base + "USDT"
    main = os.path.join(TRADING, "data", "metrics", f"{sym}.parquet")
    alt = os.path.join(CACHE, "metrics", f"{sym}.parquet")
    for path in (main, alt):
        if os.path.exists(path):
            df = pd.read_parquet(path, columns=["ts", "count_long_short_ratio"])
            t = _to_ms(df["ts"])
            if len(t) and t.min() <= lo_ms + DAY:
                m = (t >= lo_ms) & (t < hi_ms)
                return pd.DataFrame({"ts": t[m], "ratio": df["count_long_short_ratio"].to_numpy(float)[m]})
    from bt.data import _metrics_day           # read-only reuse of the project's downloader
    parts = []
    d = pd.Timestamp(lo_ms, unit="ms").floor("D")
    while d.value // 10 ** 6 < hi_ms:
        p = _metrics_day(sym, d.strftime("%Y-%m-%d"))
        if p is not None:
            parts.append(p)
        d += pd.Timedelta(days=1)
    if not parts:
        raise FileNotFoundError(f"no metrics archive for {sym}")
    df = pd.concat(parts)
    df["ts"] = pd.to_datetime(df["create_time"], utc=True)
    df = df[["ts", "count_long_short_ratio"]].drop_duplicates("ts").sort_values("ts")
    df["count_long_short_ratio"] = pd.to_numeric(df["count_long_short_ratio"], errors="coerce")
    os.makedirs(os.path.dirname(alt), exist_ok=True)
    df.to_parquet(alt, index=False)
    t = _to_ms(df["ts"])
    m = (t >= lo_ms) & (t < hi_ms)
    return pd.DataFrame({"ts": t[m], "ratio": df["count_long_short_ratio"].to_numpy(float)[m]})


def stamp_flags(base, days):
    """{day_ms: 'T'|'E'} for the given UTC days. Detected from the archive itself when the 5m klines are
    cached (strategies.forward_metrics_harmonize.day_flags), otherwise from STAMP_RUNS_FALLBACK."""
    flags = {}
    try:
        from strategies.forward_metrics_harmonize import day_flags
        f, _, _ = day_flags(base + "USDT")
        for d, v in zip(_to_ms(f.index), f.to_numpy()):
            flags[int(d)] = v
    except Exception:
        pass
    out = {}
    for d in days:
        v = flags.get(int(d), "?")
        if v not in ("T", "E"):
            ds = iso(d, "%Y-%m-%d")
            v = next((c for a, b, c in STAMP_RUNS_FALLBACK if a <= ds <= b), "E")
        out[int(d)] = v
    return out


def api_round(r):
    """The REST endpoint publishes longAccount/shortAccount rounded to 4 decimals and their quotient
    rounded to 4 decimals; the archive keeps 6 decimals of the ratio. Reproduces the API value."""
    r = np.asarray(r, dtype=float)
    L = np.round(r / (1 + r), 4)
    S = np.round(1 - L, 4)
    with np.errstate(divide="ignore", invalid="ignore"):
        return np.round(L / S, 4)


_RATIO_CACHE = {}


def ratio_api_like(base, lo_ms, hi_ms, stamps="api", rounding=True):
    """(ts_ms sorted, ratio) as the REST endpoint would have served it.
    stamps='api'     -> archive stamps moved to the REST convention (+5 min on 'T' days)
    stamps='archive' -> raw archive stamps (what the backtest engine sees)
    stamps='+5'/'-5' -> raw stamps shifted by a constant (sensitivity)"""
    key = (base, lo_ms, hi_ms, stamps, rounding)
    if key in _RATIO_CACHE:
        return _RATIO_CACHE[key]
    df = _metrics_frame(base, lo_ms - DAY, hi_ms + DAY)
    ts = df["ts"].to_numpy(np.int64)
    val = df["ratio"].to_numpy(float)
    if stamps == "api":
        days = ts // DAY * DAY
        fl = stamp_flags(base, np.unique(days))
        shift = np.array([5 * MIN if fl[int(d)] == "T" else 0 for d in days], dtype=np.int64)
        ts = ts + shift
    elif stamps in ("+5", "-5"):
        ts = ts + int(stamps) * MIN
    order = np.argsort(ts, kind="stable")
    ts, val = ts[order], val[order]
    keep = np.concatenate([ts[1:] != ts[:-1], [True]])       # convention switch duplicates one stamp: keep the later row
    ts, val = ts[keep], val[keep]
    if rounding:
        val = api_round(val)
    ok = np.isfinite(val) & (ts >= lo_ms) & (ts < hi_ms)
    _RATIO_CACHE[key] = (ts[ok], val[ok])
    return _RATIO_CACHE[key]


class RatioSource:
    """Archive-backed stand-ins for the Binance endpoint used by crowd_bot.

    ideal_fetch  replaces crowd_bot.fetch_ratio and does what that function was MEANT to do: the cache
                 holds every 5-minute snapshot of the last ~30 days, updated incrementally, 40 days kept.
    urlopen      emulates GET /futures/data/globalLongShortAccountRatio as observed on 2026-12-07
                 (www.binance.com host): startTime older than 30 days -> HTTP 400 code -1130; the reply is
                 always the LATEST `limit` rows inside [startTime, endTime]; a snapshot stamped T is
                 published ~10 s after T. Used with --ratio api to run the bot's own fetch_ratio."""
    PUBLISH_DELAY = 15 * 1000
    HISTORY = 30 * DAY

    def __init__(self, sim, lo_ms, hi_ms, stamps="api", rounding=True, model="observed", history_days=31, series=None):
        self.sim, self.lo, self.hi = sim, lo_ms, hi_ms
        self.override = series      # {base: (ts_ms, ratio)} - synthetic data for the tests
        self.stamps, self.rounding, self.model = stamps, rounding, model
        self.history_days = history_days
        self.requests = 0

    def series(self, base):
        if self.override is not None:
            return self.override[base]
        return ratio_api_like(base, self.lo, self.hi, self.stamps, self.rounding)

    def ideal_fetch(self, symbol, cache):
        now = self.sim.now
        ts, val = self.series(symbol)
        start = max([int(k) for k in cache] + [now - self.history_days * DAY]) + 1
        a, b = np.searchsorted(ts, start, "left"), np.searchsorted(ts, now - self.PUBLISH_DELAY, "right")
        for i in range(a, b):
            cache[str(int(ts[i]))] = float(val[i])
        cutoff = now - 40 * DAY
        return {k: v for k, v in cache.items() if int(k) >= cutoff}

    def urlopen(self, url, timeout=None):
        import urllib.error
        self.requests += 1
        q = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)
        base = q["symbol"][0].replace("USDT", "")
        limit = int(q.get("limit", ["30"])[0])
        now = self.sim.now
        st = int(q["startTime"][0]) if "startTime" in q else None
        en = int(q["endTime"][0]) if "endTime" in q else None
        if self.model in ("observed", "strict30") and st is not None and st <= now - self.HISTORY:
            body = b'{"msg":"parameter \'startTime\' is invalid.","code":-1130}'
            raise urllib.error.HTTPError(url, 400, "Bad Request", {}, io.BytesIO(body))
        ts, val = self.series(base)
        lo = max(st if st is not None else 0, now - self.HISTORY)
        hi = min(en if en is not None else now, now - self.PUBLISH_DELAY)
        a, b = np.searchsorted(ts, lo, "left"), np.searchsorted(ts, hi, "right")
        idx = range(a, b)
        if self.model == "documented_asc":        # what crowd_bot.fetch_ratio assumes: oldest `limit` rows first
            idx = idx[:limit]
        else:                                     # observed: latest `limit` rows of the range
            idx = idx[-limit:] if limit else idx
        rows = [{"symbol": base + "USDT", "longShortRatio": f"{val[i]:.4f}", "timestamp": int(ts[i])} for i in idx]
        return _Resp(json.dumps(rows).encode())


class _Resp(io.BytesIO):
    status = 200

    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.close()
        return False


# =========================================================================== crowd replay

def replay_crowd(start, end=None, symbols=tuple(MAIN10), equity=1000.0, risk=0.25, ratio="ideal", stamps="api",
                 rounding=True, api_model="observed", bot_dir=None, state_dir=None, sim=None, skip_runs=(),
                 keep_state=False, label="", history_days=31, ratio_series=None):
    """Run live.crowd_bot.run() every 4 hours at :07 UTC from `start` to the last closed 4h candle for
    which the ratio archive exists. Returns dict(journal, curve, events, state_dir, sim, messages)."""
    _, cb = load_bots(bot_dir)
    s0 = ms(start) // H4 * H4
    if sim is None:
        sim = build_sim(symbols, s0, tfs=("4h",), equity=equity, with_mark=False)
    ref = sim._rows(usym(symbols[0]), "4h")
    last_open = int(ref[-1, 0])
    lo = s0 - 45 * DAY
    src = RatioSource(sim, lo, last_open + H4, stamps=stamps, rounding=rounding, model=api_model,
                      history_days=history_days, series=ratio_series)
    hi_data = min(int(src.series(b)[0][-1]) for b in symbols)
    e0 = min(last_open, (hi_data + 5 * MIN) // H4 * H4)           # last tick whose closing snapshot is archived
    if end:
        e0 = min(e0, ms(end) // H4 * H4)
    own_dir = state_dir is None
    state_dir = state_dir or tempfile.mkdtemp(prefix="replay_crowd_")
    extra = []
    if ratio == "ideal":
        extra.append((cb, "fetch_ratio", src.ideal_fetch))
    else:
        fake = types.SimpleNamespace(request=types.SimpleNamespace(urlopen=src.urlopen),
                                     parse=urllib.parse, error=__import__("urllib.error").error)
        extra.append((cb, "urllib", fake))
    skip = {ms(x) // H4 * H4 for x in skip_runs}
    events, curve, msgs_all, qty_book = [], [], [], {}
    st_path = os.path.join(state_dir, "state_crowd_paper.json")
    with harness(cb, sim, state_dir, extra=extra, env={"PAPER_EQUITY": equity, "CROWD_RISK_PCT": risk}) as captured:
        tick = s0
        while tick <= e0:
            now = tick + RUN_OFFSET
            sim.advance(now)
            crashed = None
            if tick not in skip:
                n0 = len(captured)
                try:
                    cb.run(list(symbols))
                except Exception as e:
                    crashed = f"{type(e).__name__}: {e}"
                    events.append({"time": iso(now), "event": "CRASH", "symbol": sim.last_symbol or "", "detail": crashed[:300]})
                for _, text in captured[n0:]:
                    msgs_all.append((now, text))
                    for line in text.splitlines():
                        if "data error" in line or "pct n/a" in line:
                            events.append({"time": iso(now), "event": "data error" if "data error" in line else "pct n/a",
                                           "symbol": line.split()[0].rstrip(":"), "detail": line[:200]})
            st = json.load(open(st_path)) if os.path.exists(st_path) else {"equity": equity, "positions": {}}
            unreal = 0.0
            for b, p in st["positions"].items():
                qty_book[(b, int(p["t0"]))] = p
                unreal += p["dir"] * (sim.price(usym(b)) - p["entry"]) * p["qty"]
            if tick % DAY == 0 or tick == e0:
                curve.append({"date": iso(tick, "%Y-%m-%d %H:%M"), "wallet": round(st["equity"], 4), "unrealized": round(unreal, 4),
                              "equity_mtm": round(st["equity"] + unreal, 4), "n_open": len(st["positions"]),
                              "crash": crashed or ""})
            tick += H4
        trades = _read_csv_rows(os.path.join(state_dir, "trades_crowd_paper.csv"))
        state = json.load(open(st_path)) if os.path.exists(st_path) else {"equity": equity, "positions": {}, "pending": {}, "last_bar": {}}
    rows, eq = [], equity
    for t in trades:
        p = qty_book.get((t["symbol"], int(float(t["t_entry"]))), {})
        entry, exit_px, d = float(t["entry"]), float(t["exit"]), int(float(t["dir"]))
        rows.append({"scenario": label, "symbol": t["symbol"], "side": "long" if d > 0 else "short",
                     "entry_time": iso(int(float(t["t_entry"]))), "entry": entry, "qty": p.get("qty", float("nan")),
                     "stop": p.get("stop", float("nan")), "target": p.get("target", float("nan")),
                     "risk_usd": round(abs(entry - p["stop"]) * p["qty"], 4) if p else float("nan"),
                     "exit_time": iso(int(float(t["t_exit_bar"])) + (H4 if t["reason"] == "time" else 0)),
                     "exit_bar": iso(int(float(t["t_exit_bar"]))), "exit": exit_px, "reason": t["reason"],
                     "pnl_usd": float(t["pnl"]), "R": float(t["R"]), "status": "closed"})
    rows.sort(key=lambda r: (r["exit_bar"], r["entry_time"]))
    for r in rows:
        eq += r["pnl_usd"]
        r["equity_after"] = round(eq, 4)
    for b, p in state.get("positions", {}).items():
        px = sim.price(usym(b))
        risk_usd = abs(p["entry"] - p["stop"]) * p["qty"]
        pnl = p["dir"] * (px - p["entry"]) * p["qty"] - (p["entry"] + px) * p["qty"] * cb.TAKER
        rows.append({"scenario": label, "symbol": b, "side": "long" if p["dir"] > 0 else "short", "entry_time": iso(p["t0"]),
                     "entry": p["entry"], "qty": p["qty"], "stop": p["stop"], "target": p["target"], "risk_usd": round(risk_usd, 4),
                     "exit_time": "", "exit_bar": "", "exit": px, "reason": "OPEN (marked to market)",
                     "pnl_usd": round(pnl, 4), "R": round(pnl / risk_usd, 4), "status": "open", "equity_after": float("nan")})
    cols = ["scenario", "symbol", "side", "entry_time", "entry", "qty", "stop", "target", "risk_usd", "exit_time", "exit_bar",
            "exit", "reason", "pnl_usd", "R", "equity_after", "status"]
    out = {"journal": pd.DataFrame(rows, columns=cols), "curve": pd.DataFrame(curve),
           "events": pd.DataFrame(events, columns=["time", "event", "symbol", "detail"]), "state": state,
           "state_dir": state_dir, "sim": sim, "messages": msgs_all, "start": iso(s0), "end": iso(e0), "equity0": equity,
           "ratio_requests": src.requests}
    if own_dir and not keep_state:
        shutil.rmtree(state_dir, ignore_errors=True)
        out["state_dir"] = None
    return out


# =========================================================================== statistics

def tstats(R, when):
    """n, avg R, naive t, day- and week-clustered t (clusters by entry day / ISO week), sum R."""
    R = np.asarray(R, dtype=float)
    ok = np.isfinite(R)
    R = R[ok]
    n = len(R)
    out = {"n": int(n), "avg_R": None, "sum_R": None, "win_pct": None, "t_naive": None, "t_day": None, "t_week": None,
           "n_days": 0, "n_weeks": 0}
    if n == 0:
        return out
    w = pd.DatetimeIndex(pd.to_datetime(np.asarray(when)[ok], utc=True))
    out.update(avg_R=round(float(R.mean()), 3), sum_R=round(float(R.sum()), 2), win_pct=round(100 * float((R > 0).mean()), 1))
    if n > 1 and R.std(ddof=1) > 0:
        out["t_naive"] = round(float(R.mean() / R.std(ddof=1) * math.sqrt(n)), 2)
    for name, key in (("day", w.floor("1D")), ("week", w.tz_localize(None).to_period("W"))):
        e = pd.Series(R - R.mean()).groupby(np.asarray(key.astype(str))).sum().to_numpy()
        out[f"n_{name}s"] = int(len(e))
        if len(e) > 1:
            se = math.sqrt((e ** 2).sum() * len(e) / (len(e) - 1)) / n
            out[f"t_{name}"] = round(float(R.mean() / se), 2) if se > 0 else None
    return out


def summarize_replay(res):
    j = res["journal"]
    closed = j[j["status"] == "closed"]
    opn = j[j["status"] == "open"]
    c = res["curve"]
    st = tstats(closed["R"], closed["entry_time"]) if len(closed) else tstats([], [])
    eq_end = float(c["equity_mtm"].iloc[-1]) if len(c) else res["equity0"]
    peak = np.maximum.accumulate(c["equity_mtm"].to_numpy()) if len(c) else np.array([res["equity0"]])
    dd = float(((peak - c["equity_mtm"].to_numpy()) / peak).max() * 100) if len(c) else 0.0
    return {"start": res["start"], "end": res["end"], "closed": int(len(closed)), "open": int(len(opn)),
            "pnl_closed_usd": round(float(closed["pnl_usd"].sum()), 2), "pnl_open_usd": round(float(opn["pnl_usd"].sum()), 2),
            "wallet_end": round(float(c["wallet"].iloc[-1]), 2) if len(c) else res["equity0"],
            "equity_end_mtm": round(eq_end, 2), "pnl_total_usd": round(eq_end - res["equity0"], 2),
            "max_dd_pct_mtm": round(dd, 2), "crash_days": int((c["crash"] != "").sum()) if len(c) else 0,
            "stats_closed": st,
            "stats_all_incl_open": tstats(j["R"], j["entry_time"]) if len(j) else tstats([], [])}


# =========================================================================== cross-check with bt.engine

def _engine_frame_bingx(base, tf, start_ms, upto_ms):
    rows = np.asarray(bingx_candles(base, tf, start_ms - 170 * DAY), dtype=float)
    rows = rows[rows[:, 0] + TF_MS[tf] <= upto_ms]
    df = pd.DataFrame(rows[:, 1:6], columns=["open", "high", "low", "close", "volume"],
                      index=pd.to_datetime(rows[:, 0].astype("int64"), unit="ms", utc=True))
    df["close_time"] = df.index + pd.Timedelta(milliseconds=TF_MS[tf])
    return df


def engine_tsmom(symbols, start, end_ms, source="binance", cold=True):
    """Frozen backtest: strategies.trend_momentum.tsmom(K=72, z0=0.5) through bt.engine.simulate.
    cold=True  -> entries allowed only from the bar that closes right before `start` (a bot started flat)
    cold=False -> the engine has been running since 2023 (positions opened earlier are carried in)"""
    import strategies.trend_momentum as tm
    from bt.data import load
    from bt.engine import Costs, simulate
    s0 = ms(start) // DAY * DAY
    out = []
    for b in symbols:
        if source == "binance":
            df = load(b + "USDT", "1d")
            df = df[df["close_time"] <= pd.Timestamp(end_ms, unit="ms", tz="UTC")]
        else:
            df = _engine_frame_bingx(b, "1d", s0, end_ms)
        if cold:
            first_sig = int(np.searchsorted(_to_ms(df.index), s0 - DAY))
            orig = tm._mirror

            def masked(d, gl, gs, *a, _k=first_sig, **kw):
                gl, gs = np.array(gl, bool), np.array(gs, bool)
                gl[:_k] = False
                gs[:_k] = False
                return orig(d, gl, gs, *a, **kw)
            tm._mirror = masked
            try:
                sig = tm.tsmom(df, K=72, z0=0.5)
            finally:
                tm._mirror = orig
        else:
            sig = tm.tsmom(df, K=72, z0=0.5)
        tr = simulate(df, sig, Costs(), getattr(tm.tsmom, "MAX_HOLD", None), None, b)
        out.append(tr)
    tr = pd.concat(out, ignore_index=True) if out else pd.DataFrame()
    if len(tr):
        tr = tr[tr["t_exit"] >= pd.Timestamp(s0, unit="ms", tz="UTC")].reset_index(drop=True)
    return tr


def engine_crowd(symbols, start, end_ms):
    """Frozen backtest: strategies.funding_positioning.rcrowd_4h(src='level', pct=0.9) on Binance bars +
    archive metrics (6 min lag), trades entered from `start`."""
    import strategies.funding_positioning as fp
    from bt.data import load
    from bt.engine import Costs, simulate
    out = []
    for b in symbols:
        df = load(b + "USDT", "4h", start="2026-01-01", metrics=True)
        df = df[df["close_time"] <= pd.Timestamp(end_ms, unit="ms", tz="UTC")]
        sig = fp.rcrowd_4h(df, src="level", pct=0.9)
        out.append(simulate(df, sig, Costs(), fp.rcrowd_4h.MAX_HOLD, None, b))
    tr = pd.concat(out, ignore_index=True) if out else pd.DataFrame()
    if len(tr):
        tr = tr[tr["t_entry"] >= pd.Timestamp(ms(start), unit="ms", tz="UTC")].reset_index(drop=True)
    return tr


def engine_stats(tr):
    if tr is None or len(tr) == 0:
        return tstats([], [])
    return tstats(tr["R"], tr["t_entry"])


def match_trades(journal, eng, tol_ms):
    """Pair replay rows with engine trades by symbol + direction + entry time (within tol)."""
    used, pairs = set(), []
    for i, r in journal.iterrows():
        te = ms(r["entry_time"])
        d = 1 if r["side"] == "long" else -1
        best = None
        for k, e in eng.iterrows():
            if k in used or e["symbol"] != r["symbol"] or int(e["dir"]) != d:
                continue
            dt = abs(int(e["t_entry"].timestamp() * 1000) - te)
            if dt <= tol_ms and (best is None or dt < best[1]):
                best = (k, dt)
        if best:
            used.add(best[0])
            pairs.append((i, best[0]))
    only_replay = [i for i in journal.index if i not in {a for a, _ in pairs}]
    only_engine = [k for k in eng.index if k not in used]
    return pairs, only_replay, only_engine
