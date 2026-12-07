"""Exchange feeds: message parsers (pure, unit-tested on recorded messages) and websocket/REST loops.

Normalised records
    trade: (venue, coin, side, px, size_in_coins, ts_ms, taker, maker, trade_id)   side = AGGRESSOR side buy/sell
    liq:   (venue, coin, side_liquidated, px, usd, ts_ms)                           side_liquidated = long/short

Status of each path (2026-12-07):
    Hyperliquid, OKX      tested live from the build sandbox (US cloud)
    Binance, Bybit        implemented from the official docs, NOT run: both refuse US IPs. Verify on the EU server.

Docs used (read 2026-12-07):
    Hyperliquid WS  trades subscription; users = [buyer, seller]; side B = the taker bought, A = the taker sold
                    (confirmed against userFills.crossed for the same trade ids)
    OKX WS          wss://ws.okx.com/ws/v5/public (443 works; docs list 8443), channels trades /
                    liquidation-orders; sz is in CONTRACTS -> coins = sz * ctVal (public/instruments)
    Binance         wss://fstream.binance.com/market/stream?streams=<s>@aggTrade/.../!forceOrder@arr
                    ("Important WebSocket Change Notice": since 2026-04-23 aggTrade and forceOrder are served
                    only under /market; the old unprefixed URLs deliver /public streams only)
    Bybit           wss://stream.bybit.com/v5/public/linear, topics publicTrade.<SYMBOL>, allLiquidation.<SYMBOL>
"""
import asyncio
import json
import random
import time

from . import hl as hlrest

HL_WS = "wss://api.hyperliquid.xyz/ws"
OKX_WS = "wss://ws.okx.com/ws/v5/public"
BINANCE_WS = "wss://fstream.binance.com/market/stream?streams="
BYBIT_WS = "wss://stream.bybit.com/v5/public/linear"
OKX_REST = "https://www.okx.com"
BINGX_REST = "https://open-api.bingx.com"


# ------------------------------------------------------------------ parsers

def parse_hl(msg):
    """Hyperliquid WS message -> list of trades."""
    if not isinstance(msg, dict) or msg.get("channel") != "trades" or not isinstance(msg.get("data"), list):
        return []
    out = []
    for t in msg["data"]:
        try:
            users = t.get("users") or [None, None]
            buy = t["side"] == "B"
            taker, maker = (users[0], users[1]) if buy else (users[1], users[0])
            out.append(("hl", t["coin"], "buy" if buy else "sell", float(t["px"]), float(t["sz"]), int(t["time"]),
                        taker, maker, t.get("tid")))
        except Exception:
            continue
    return out


def okx_coin(inst_id):
    return inst_id.split("-", 1)[0]


def parse_okx(msg, ctvals):
    """OKX WS message -> (trades, liqs). ctvals: {instId: (ctVal, ctType)}; unknown instruments are skipped."""
    trades, liqs = [], []
    if not isinstance(msg, dict) or not isinstance(msg.get("data"), list) or not isinstance(msg.get("arg"), dict):
        return trades, liqs
    ch = msg["arg"].get("channel")
    if ch == "trades":
        for t in msg.get("data") or []:
            try:
                inst = t["instId"]
                cv = ctvals.get(inst)
                if cv is None:
                    continue
                px, sz = float(t["px"]), float(t["sz"])
                coins = sz * cv[0] if cv[1] != "inverse" else sz * cv[0] / px
                trades.append(("okx", okx_coin(inst), t["side"], px, coins, int(t["ts"]), None, None,
                               t.get("tradeId")))
            except Exception:
                continue
    elif ch == "liquidation-orders":
        for item in msg.get("data") or []:
            if not isinstance(item, dict):
                continue
            inst = item.get("instId", "")
            cv = ctvals.get(inst)
            if cv is None:
                continue
            for x in item.get("details") or []:
                try:
                    px, sz = float(x["bkPx"]), float(x["sz"])
                    usd = sz * cv[0] * px if cv[1] != "inverse" else sz * cv[0]
                    side = x.get("posSide")
                    if side not in ("long", "short"):      # net mode: order side sell -> a long was closed
                        side = "long" if x.get("side") == "sell" else "short"
                    liqs.append(("okx", okx_coin(inst), side, px, usd, int(x["ts"])))
                except Exception:
                    continue
    return trades, liqs


def _strip_quote(sym):
    for q in ("USDT", "USDC", "USD"):
        if sym.endswith(q):
            return sym[:-len(q)]
    return sym


def parse_binance(msg):
    """Binance USD-M combined-stream message -> (trades, liqs). UNTESTED live (geo-blocked in the sandbox)."""
    trades, liqs = [], []
    d = msg.get("data", msg) if isinstance(msg, dict) else None
    if not isinstance(d, dict):
        return trades, liqs
    try:
        if d.get("e") == "aggTrade":
            # m = True: the buyer is the maker -> the aggressor SOLD
            trades.append(("binance", _strip_quote(d["s"]), "sell" if d["m"] else "buy", float(d["p"]),
                           float(d["q"]), int(d["T"]), None, None, d.get("a")))
        elif d.get("e") == "forceOrder":
            o = d["o"]
            px, qty = float(o.get("ap") or o["p"]), float(o.get("z") or o["q"])
            sym = o["s"]
            if o.get("st") == 2 or "USD_" in sym:
                # COIN-M contract on the all-market stream (Binance change log: st 1 = USD-M, 2 = COIN-M): qty is
                # in contracts of 100 USD (BTC) or 10 USD (others). Not seen in the recorded sample: UNVERIFIED live.
                coin = sym.split("USD", 1)[0]
                usd = qty * (100.0 if coin == "BTC" else 10.0)
            else:
                coin, usd = _strip_quote(sym), px * qty
            # liquidation ORDER side SELL -> a long position was liquidated
            liqs.append(("binance", coin, "long" if o["S"] == "SELL" else "short", px, usd,
                         int(o.get("T") or d.get("E"))))
    except Exception:
        pass
    return trades, liqs


def parse_bybit(msg):
    """Bybit v5 public linear message -> (trades, liqs). UNTESTED live (geo-blocked in the sandbox)."""
    trades, liqs = [], []
    if not isinstance(msg, dict):
        return trades, liqs
    topic = msg.get("topic") or ""
    data = msg.get("data")
    if not isinstance(data, list):
        return trades, liqs
    if topic.startswith("publicTrade."):
        for t in data:
            try:
                if t.get("BT"):
                    continue          # block trades are negotiated off-book, not aggressive prints
                trades.append(("bybit", _strip_quote(t["s"]), "buy" if t["S"] == "Buy" else "sell", float(t["p"]),
                               float(t["v"]), int(t["T"]), None, None, t.get("i")))
            except Exception:
                continue
    elif topic.startswith("allLiquidation."):
        for x in data:
            try:
                px, qty = float(x["p"]), float(x["v"])
                # S = side of the liquidated POSITION per Bybit docs ("Buy: a long position has been liquidated")
                liqs.append(("bybit", _strip_quote(x["s"]), "long" if x["S"] == "Buy" else "short", px, px * qty,
                             int(x["T"])))
            except Exception:
                continue
    return trades, liqs


# ------------------------------------------------------------------ REST snapshots (blocking; call via to_thread)

def okx_ctvals():
    d = hlrest.http_json(f"{OKX_REST}/api/v5/public/instruments?instType=SWAP")
    out = {}
    for i in d.get("data") or []:
        try:
            out[i["instId"]] = (float(i["ctVal"]) * float(i.get("ctMult") or 1), i.get("ctType") or "linear")
        except Exception:
            continue
    return out


def okx_market(coins):
    """-> {coin: {oi_coins, px, rate, interval_h}} for <COIN>-USDT-SWAP."""
    want = {f"{c}-USDT-SWAP": c for c in coins}
    out = {c: {} for c in coins}
    oi = hlrest.http_json(f"{OKX_REST}/api/v5/public/open-interest?instType=SWAP")
    for x in oi.get("data") or []:
        c = want.get(x.get("instId"))
        if c:
            try:
                out[c]["oi_coins"] = float(x["oiCcy"])
                out[c]["px"] = float(x["oiUsd"]) / float(x["oiCcy"]) if float(x["oiCcy"]) else None
            except Exception:
                pass
    fr = hlrest.http_json(f"{OKX_REST}/api/v5/public/funding-rate?instId=ANY")
    for x in fr.get("data") or []:
        c = want.get(x.get("instId"))
        if c:
            try:
                out[c]["rate"] = float(x["fundingRate"])
                out[c]["interval_h"] = (int(x["nextFundingTime"]) - int(x["fundingTime"])) / 3.6e6
            except Exception:
                pass
    return out


def bingx_market(coins):
    """-> {coin: {oi_coins, px, rate, interval_h}} for <COIN>-USDT perpetuals (open interest is quoted in USDT)."""
    out = {c: {} for c in coins}
    want = {f"{c}-USDT": c for c in coins}
    pi = hlrest.http_json(f"{BINGX_REST}/openApi/swap/v2/quote/premiumIndex")
    for x in pi.get("data") or []:
        c = want.get(x.get("symbol"))
        if c:
            try:
                out[c]["px"] = float(x["markPrice"])
                out[c]["rate"] = float(x["lastFundingRate"])
                out[c]["interval_h"] = float(x.get("fundingIntervalHours") or 8)
            except Exception:
                pass
    for c in coins:
        try:
            d = hlrest.http_json(f"{BINGX_REST}/openApi/swap/v2/quote/openInterest?symbol={c}-USDT", timeout=10)
            usd = float((d.get("data") or {}).get("openInterest") or 0)
            if usd and out[c].get("px"):
                out[c]["oi_coins"] = usd / out[c]["px"]
        except Exception:
            continue
    return out


def hl_market(coins):
    ctx = hlrest.meta_ctxs()
    out = {}
    for c in coins:
        x = ctx.get(c)
        out[c] = {"oi_coins": x["oi_coins"], "px": x["mark"], "rate": x["funding_1h"], "interval_h": 1.0} if x else {}
    return out


# ------------------------------------------------------------------ websocket plumbing

class Source:
    """Health counters of one feed (shown in heartbeat.json and in the digest)."""

    def __init__(self, name):
        self.name = name
        self.connected = False
        self.last_msg = 0.0
        self.msgs = 0
        self.reconnects = 0
        self.errors = 0
        self.bad = 0
        self.last_error = ""
        self.since = 0.0

    def snapshot(self, now):
        return {"connected": self.connected, "last_msg_age": round(now - self.last_msg, 1) if self.last_msg else None,
                "msgs": self.msgs, "reconnects": self.reconnects, "errors": self.errors, "bad_msgs": self.bad,
                "last_error": self.last_error}


async def ws_forever(src, url, subscribe, handle, stop, ping=None, ping_every=20.0, stale_after=90.0,
                     max_backoff=120.0, log=print):
    """Connect, subscribe, feed every text frame to handle(raw); reconnect with exponential backoff + jitter.

    A connection with no frame for stale_after seconds is treated as dead and re-opened. Malformed frames are
    counted (src.bad) and skipped: nothing a server sends can stop the loop.
    """
    import websockets  # imported here so that the pure logic and the tests do not need the package

    delay = 1.0
    while not stop.is_set():
        t0 = time.time()
        try:
            async with websockets.connect(url, ping_interval=None, max_size=2 ** 22, open_timeout=20,
                                          close_timeout=5) as ws:
                for m in subscribe():
                    await ws.send(m)
                src.connected, src.since = True, time.time()
                last_rx = last_ping = time.time()
                while not stop.is_set():
                    try:
                        raw = await asyncio.wait_for(ws.recv(), timeout=5.0)
                    except asyncio.TimeoutError:
                        raw = None
                    now = time.time()
                    if raw is not None:
                        last_rx = now
                        src.last_msg = now
                        src.msgs += 1
                        try:
                            handle(raw)
                        except Exception as e:          # never let one message kill the feed
                            src.bad += 1
                            if src.bad <= 5 or src.bad % 1000 == 0:
                                log(f"{src.name}: bad message #{src.bad}: {e!r} {str(raw)[:120]!r}")
                    if ping and now - last_ping >= ping_every:
                        last_ping = now
                        await ws.send(ping)
                    if now - last_rx > stale_after:
                        raise TimeoutError(f"no data for {stale_after:.0f}s")
        except asyncio.CancelledError:
            raise
        except Exception as e:
            src.errors += 1
            src.last_error = f"{type(e).__name__}: {str(e)[:160]}"
            if src.errors <= 3 or src.errors % 20 == 0:
                log(f"{src.name}: connection error #{src.errors}: {src.last_error}")
        finally:
            src.connected = False
        if stop.is_set():
            break
        delay = 1.0 if time.time() - t0 > 60 else min(delay * 2, max_backoff)
        src.reconnects += 1
        try:
            await asyncio.wait_for(stop.wait(), timeout=delay * (0.7 + 0.6 * random.random()))
        except asyncio.TimeoutError:
            pass


def hl_subscriptions(coins):
    return [json.dumps({"method": "subscribe", "subscription": {"type": "trades", "coin": c}}) for c in coins]


def okx_subscriptions(coins, liquidations=True):
    args = [{"channel": "trades", "instId": f"{c}-USDT-SWAP"} for c in coins]
    if liquidations:
        args.append({"channel": "liquidation-orders", "instType": "SWAP"})
    return [json.dumps({"op": "subscribe", "args": args})]


def binance_url(coins, liquidations=True):
    streams = [f"{c.lower()}usdt@aggTrade" for c in coins]
    if liquidations:
        streams.append("!forceOrder@arr")
    return BINANCE_WS + "/".join(streams)


def bybit_subscriptions(coins, liquidations=True):
    args = [f"publicTrade.{c}USDT" for c in coins]
    if liquidations:
        args += [f"allLiquidation.{c}USDT" for c in coins]
    # Bybit accepts at most 10 args per subscribe request on some categories: send in chunks
    return [json.dumps({"op": "subscribe", "args": args[i:i + 10]}) for i in range(0, len(args), 10)]
