#!/usr/bin/env python3
"""Whale digest: one Telegram message + one PNG + a self-contained HTML dashboard (live/state/dashboard.html).

Run by cron (see README.md):
    python3 -m live.whales.digest               4-hour digest
    python3 -m live.whales.digest --daily       24-hour digest with more detail
    python3 -m live.whales.digest --stdout      print instead of sending to Telegram
    python3 -m live.whales.digest --no-network  only local files (no price / TSMOM / GEX fallback requests)
    python3 -m live.whales.digest --serve       show the dashboard on http://127.0.0.1:8787 (localhost only)

Inputs, all optional (a missing source becomes "нет данных" in the report):
    state/whales/events_*.jsonl, hl_agg_*.csv, liq_1m_*.csv, market_last.json, heartbeat.json   (monitor.py)
    state/hl/agg_*.csv, state/gex/*.jsonl, state/liq/liq_*.csv                                  (loggers)
    state/state_crowd_paper.json (crowd bot), state/state_live.json / state_paper.json (TSMOM bot)
    BingX public candles (price context and TSMOM z)

Everything here is an OBSERVATION. REPORT.md found no edge in volume/absorption signals; whale and GEX data have
not been evaluated yet. The digest never says what to do.
"""
import argparse
import base64
import csv
import glob
import html
import json
import math
import os
import sys
import time
from collections import defaultdict
from datetime import datetime, timedelta, timezone

from . import hl as hlrest
from . import notify
from .config import Config, load_env
from .core import (VENUE_NAME, fmt_dur, fmt_px, fmt_usd, render_event, short_addr)

HONESTY = ("Это наблюдения, а не проверенные торговые сигналы. По итогам исследования (REPORT.md, 30.09.2026) "
           "сигналы по объёму и поглощению преимущества не показали; данные по китам, ликвидациям и GEX ещё не "
           "проверялись. Сводка описывает, что произошло, и не говорит, что делать.")
BINGX = "https://open-api.bingx.com/openApi/swap/v3/quote/klines"
TSMOM_SYMBOLS = ("BTC ETH SOL XRP DOGE BNB ADA AVAX LINK LTC APT ARB ATOM BCH DOT ETC FIL NEAR OP UNI").split()
K, VOL_DAYS = 72, 30                   # frozen TSMOM parameters (live/tsmom_bot.py)
CROWD_LOOKBACK, CROWD_LAG_MS, BAR_MS = 180, 6 * 60 * 1000, 4 * 3600 * 1000   # frozen (live/crowd_bot.py)
BLUE, RED, INK, INK2, GRID, AXIS = "#257de0", "#ec4647", "#191919", "#666666", "#e7e7e7", "#c2c2c2"


# ------------------------------------------------------------------ small file helpers

def parse_ts(s):
    """ISO string or epoch (s / ms) -> epoch seconds, None when unparsable."""
    if s is None or s == "":
        return None
    try:
        x = float(s)
        return x / 1000.0 if x > 1e11 else x
    except (TypeError, ValueError):
        pass
    try:
        t = str(s).replace("Z", "+00:00")
        d = datetime.fromisoformat(t)
        if d.tzinfo is None:
            d = d.replace(tzinfo=timezone.utc)
        return d.timestamp()
    except ValueError:
        return None


def tail_rows(path, max_bytes=4_000_000):
    """Rows of a CSV as dicts, reading only the last max_bytes (header taken from the first line)."""
    try:
        size = os.path.getsize(path)
        with open(path, newline="", encoding="utf-8", errors="replace") as f:
            header = next(csv.reader([f.readline()]), None)
            if not header:
                return []
            if size > max_bytes:
                f.seek(size - max_bytes)
                f.readline()            # drop the partial line
            return [dict(zip(header, r)) for r in csv.reader(f) if r]
    except (OSError, StopIteration, csv.Error):
        return []


def last_json_line(path, max_bytes=400_000, skip=0):
    """The last complete JSON line of a .jsonl file (skip=N -> N lines before the last)."""
    try:
        size = os.path.getsize(path)
        with open(path, "rb") as f:
            f.seek(max(0, size - max_bytes * (skip + 1)))
            lines = f.read().decode("utf-8", "replace").splitlines()
    except OSError:
        return None
    good = []
    for ln in reversed(lines):
        ln = ln.strip()
        if not ln.startswith("{"):
            continue
        try:
            good.append(json.loads(ln))
        except ValueError:
            continue
        if len(good) > skip:
            return good[skip]
    return None


def month_files(pattern_dir, prefix, now, suffix):
    """Paths for the current and the previous month (files may not exist)."""
    d = datetime.fromtimestamp(now, timezone.utc)
    prev = (d.replace(day=1) - timedelta(days=1))
    return [os.path.join(pattern_dir, f"{prefix}{prev:%Y-%m}{suffix}"), os.path.join(pattern_dir, f"{prefix}{d:%Y-%m}{suffix}")]


def day_files(dirname, prefix, since, until, suffix):
    out, d = [], datetime.fromtimestamp(since, timezone.utc).date()
    end = datetime.fromtimestamp(until, timezone.utc).date()
    while d <= end:
        out.append(os.path.join(dirname, f"{prefix}{d:%Y-%m-%d}{suffix}"))
        d += timedelta(days=1)
    return out


def file_age(path, now):
    try:
        return now - os.path.getmtime(path)
    except OSError:
        return None


# ------------------------------------------------------------------ loaders

def load_events(out_dir, since, until):
    evs = []
    for path in day_files(out_dir, "events_", since - 86400, until, ".jsonl"):
        try:
            with open(path, encoding="utf-8", errors="replace") as f:
                for line in f:
                    try:
                        e = json.loads(line)
                    except ValueError:
                        continue
                    t = parse_ts(e.get("recv")) or parse_ts(e.get("ts"))
                    if t is not None and since <= t <= until and isinstance(e, dict):
                        e["_t"] = t
                        evs.append(e)
        except OSError:
            continue
    return evs


def _agg_snapshots(rows, grp=None):
    """rows of an agg csv -> {ts: {coin: (net, long, short, n_long, n_short, net_coins, px, rev)}}
    (the last three exist only in the monitor's own file)"""
    snaps = defaultdict(dict)
    for r in rows:
        if grp is not None and r.get("grp") != grp:
            continue
        t = parse_ts(r.get("ts"))
        if t is None or not r.get("coin"):
            continue
        def opt(key):
            try:
                return float(r[key])
            except (KeyError, TypeError, ValueError):
                return None
        try:
            snaps[t][r["coin"]] = (float(r["net_usd"]), float(r["long_usd"]), float(r["short_usd"]),
                                   int(float(r.get("n_long") or 0)), int(float(r.get("n_short") or 0)),
                                   opt("net_coins"), opt("px"), opt("rev"))
        except (KeyError, TypeError, ValueError):
            continue
    return snaps


def whale_net(state_dir, now, window_s):
    """Net exposure of tracked Hyperliquid wallets per coin, now and window_s ago.

    Prefers the monitor's own file (directional wallets = without 'likely market maker'); the logger's file
    (all top-100 wallets, market makers included) is reported next to it when present.
    """
    out = {"own": None, "logger": None}
    for name, files, grp in (("own", month_files(os.path.join(state_dir, "whales"), "hl_agg_", now, ".csv"), "dir"),
                             ("logger", month_files(os.path.join(state_dir, "hl"), "agg_", now, ".csv"), None)):
        rows = []
        for p in files:
            rows += tail_rows(p)
        snaps = _agg_snapshots(rows, grp)
        times = sorted(t for t in snaps if t <= now + 60)
        if not times:
            continue
        last = times[-1]
        before = [t for t in times if t <= last - window_s * 0.9]
        ref = before[-1] if before else (times[0] if times[0] < last else None)
        out[name] = {"ts": last, "age_s": now - last, "now": snaps[last], "ref_ts": ref,
                     "ref": snaps[ref] if ref is not None else None,
                     "series": {c: [(t, snaps[t][c][0]) for t in times[-400:] if c in snaps[t]]
                                for c in ("BTC", "ETH")}}
    return out


def load_liquidations(state_dir, now, hours=24):
    """-> {"source", "hourly": {hour_ts: [long_usd, short_usd]}, "by_coin": {coin: [long, short]} for `hours`}"""
    since = now - hours * 3600
    hourly = defaultdict(lambda: [0.0, 0.0])
    coins = defaultdict(lambda: [0.0, 0.0])
    venues = defaultdict(float)
    n = 0
    own = day_files(os.path.join(state_dir, "whales"), "liq_1m_", since, now, ".csv")
    for p in own:
        for r in tail_rows(p, 50_000_000):
            t = parse_ts(r.get("minute"))
            if t is None or not since <= t <= now:
                continue
            try:
                usd = float(r["usd"])
            except (KeyError, ValueError):
                continue
            i = 0 if r.get("side_liquidated") == "long" else 1
            hourly[int(t // 3600) * 3600][i] += usd
            coins[r.get("coin", "?")][i] += usd
            venues[r.get("venue", "?")] += usd
            n += 1
    source = "monitor"
    if n == 0:                       # fallback: raw logger rows that carry a USD value
        source = "logger"
        ldir = os.path.join(state_dir, "liq")
        for p in day_files(ldir, "liq_", since, now, ".csv") + day_files(ldir, "liq_", since, now, "_v2.csv"):
            for r in tail_rows(p, 50_000_000):
                t = parse_ts(r.get("event_ts")) or parse_ts(r.get("recv_ts"))
                if t is None or not since <= t <= now or r.get("usd") in (None, ""):
                    continue
                try:
                    usd = float(r["usd"])
                except ValueError:
                    continue
                side = r.get("side_liquidated")
                if side not in ("long", "short"):
                    continue
                if r.get("exchange") == "bybit" and not r.get("v"):     # logger v1 wrote Bybit sides inverted
                    side = "short" if side == "long" else "long"
                i = 0 if side == "long" else 1
                sym = r.get("symbol", "?")
                coin = sym.split("-")[0] if "-" in sym else sym.replace("USDT", "")
                hourly[int(t // 3600) * 3600][i] += usd
                coins[coin][i] += usd
                venues[r.get("exchange", "?")] += usd
                n += 1
    if n == 0:
        return None
    return {"source": source, "hourly": dict(hourly), "by_coin": dict(coins), "venues": dict(venues), "rows": n,
            "hours": hours}


def load_gex(state_dir, now, allow_network=True):
    """Latest GEX snapshot written by loggers/gex_logger.py; optional live Deribit fallback."""
    snap, age = None, None
    for p in reversed(month_files(os.path.join(state_dir, "gex"), "", now, ".jsonl")):
        snap = last_json_line(p)
        if snap:
            t = parse_ts(snap.get("ts"))
            age = now - t if t else None
            break
    src = "logger"
    if (snap is None or (age is not None and age > 6 * 3600)) and allow_network:
        try:                              # trading/gex_levels.py (read-only use)
            sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
            import gex_levels as G
            snap = {"ts": datetime.fromtimestamp(now, timezone.utc).isoformat()}
            for cur in ("BTC", "ETH"):
                spot, opts = G.load(cur)
                snap[f"deribit_{cur}"] = {"spot": spot, "all": G.levels(opts, spot)}
            age, src = 0.0, "live Deribit request (no IBIT)"
        except Exception:
            pass
    if not snap:
        return None
    out = {"age_s": age, "source": src, "ts": snap.get("ts")}
    for cur in ("BTC", "ETH"):
        d = snap.get(f"deribit_{cur}") or {}
        lv = d.get("all") or {}
        if not d.get("spot") or not lv:
            continue

        def level(x):
            return x.get("level") if isinstance(x, dict) else x
        out[cur] = {"spot": d["spot"], "net": lv.get("net_gex_usd_per_1pct"), "regime": lv.get("regime"),
                    "call_wall": level(lv.get("call_wall")), "zero_gamma": level(lv.get("zero_gamma")),
                    "put_wall": level(lv.get("put_wall"))}
        z = d.get("0dte") or {}
        if z:
            out[cur]["0dte"] = {"call_wall": level(z.get("call_wall")), "put_wall": level(z.get("put_wall")),
                                "zero_gamma": level(z.get("zero_gamma"))}
    ib = (snap.get("ibit") or {})
    al = ib.get("all") or {}
    if al:
        out["IBIT"] = {"net": al.get("net_gex_usd_per_1pct"), "call_wall": al.get("call_wall_btc"),
                       "put_wall": al.get("put_wall_btc"), "ibit_price": ib.get("ibit_price")}
    return out if any(k in out for k in ("BTC", "ETH")) else None


def roll_pct_last(xs, n=CROWD_LOOKBACK):
    """Percentile of the last value among the previous n values (same rule as live/crowd_bot.py roll_pct)."""
    if len(xs) <= n:
        return None
    x = xs[-1]
    w = [v for v in xs[-1 - n:-1] if v is not None and math.isfinite(v)]
    if len(w) < n // 2 or x is None or not math.isfinite(x):
        return None
    return (sum(1 for v in w if v < x) + 0.5 * sum(1 for v in w if v == x)) / len(w)


def crowd_percentiles(state_dir, now):
    """{coin: {"pct", "ratio", "age_s"}} from the crowd bot's ratio cache (Binance global long/short accounts)."""
    path = os.path.join(state_dir, "state_crowd_paper.json")
    try:
        with open(path) as f:
            st = json.load(f)
    except (OSError, ValueError):
        return None
    out = {}
    import bisect
    for coin, cache in (st.get("ratio_cache") or {}).items():
        try:
            pts = sorted((int(k), float(v)) for k, v in cache.items())
        except (TypeError, ValueError):
            continue
        if len(pts) < 100:
            continue
        ts = [p[0] for p in pts]
        last_close = (int(now * 1000) // BAR_MS) * BAR_MS
        last_close = min(last_close, ((ts[-1] + CROWD_LAG_MS) // BAR_MS) * BAR_MS)   # last bar the cache covers
        xs = []
        for i in range(CROWD_LOOKBACK, -1, -1):
            j = bisect.bisect_right(ts, last_close - i * BAR_MS - CROWD_LAG_MS) - 1
            xs.append(math.log(pts[j][1]) if j >= 0 and pts[j][1] > 0 else float("nan"))
        p = roll_pct_last(xs)
        if p is not None:
            out[coin] = {"pct": p, "ratio": pts[-1][1], "age_s": now - ts[-1] / 1000.0, "bar_close": last_close / 1000.0}
    return out or None


def tsmom_z(closes):
    """closes: CLOSED daily closes, oldest first -> z (same formula as live/tsmom_bot.py signal_from_candles)."""
    if len(closes) < K + VOL_DAYS + 1:
        return None
    lr = [math.log(closes[i] / closes[i - 1]) for i in range(1, len(closes))]
    w = lr[-VOL_DAYS:]
    m = sum(w) / len(w)
    sigma = math.sqrt(sum((x - m) ** 2 for x in w) / (len(w) - 1))
    if sigma <= 0:
        return None
    return math.log(closes[-1] / closes[-1 - K]) / (sigma * math.sqrt(K))


def bingx_klines(coin, interval, limit, tries=4):
    """Public BingX candles, oldest first. BingX answers bursts with an empty/"too frequent" body: retry politely."""
    rows = []
    for attempt in range(tries):
        try:
            d = hlrest.http_json(f"{BINGX}?symbol={coin}-USDT&interval={interval}&limit={limit}", timeout=15)
            rows = sorted(((int(x["time"]), float(x["open"]), float(x["high"]), float(x["low"]), float(x["close"]))
                           for x in d.get("data") or []), key=lambda r: r[0])
        except Exception:
            rows = []
        if rows:
            break
        time.sleep(0.6 * (attempt + 1))
    time.sleep(0.12)
    return rows


def price_context(coins, now):
    out = {}
    for c in coins:
        try:
            rows = bingx_klines(c, "1h", 200)
        except Exception:
            continue
        if len(rows) < 30:
            continue
        px = rows[-1][4]

        def chg(hours):
            t = (now - hours * 3600) * 1000
            past = [r for r in rows if r[0] <= t]
            return (px / past[-1][4] - 1) * 100 if past else None
        out[c] = {"px": px, "chg_4h": chg(4), "chg_24h": chg(24), "chg_7d": chg(168),
                  "series": [(r[0] / 1000.0, r[4]) for r in rows[-169:]]}
    return out or None


def tsmom_table(symbols, now):
    today = int(datetime.fromtimestamp(now, timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0).timestamp() * 1000)
    out = {}
    for c in symbols:
        try:
            rows = [r for r in bingx_klines(c, "1d", 150) if r[0] < today]
            z = tsmom_z([r[4] for r in rows])
            if z is not None:
                out[c] = z
        except Exception:
            continue
    return out or None


def bot_positions(state_dir):
    out = {}
    for mode in ("live", "paper"):
        try:
            with open(os.path.join(state_dir, f"state_{mode}.json")) as f:
                st = json.load(f)
            out[mode] = {"equity": st.get("equity"), "positions": [
                {"symbol": s.split("/")[0], "side": p.get("side"), "entry": p.get("entry"), "stop": p.get("stop")}
                for s, p in (st.get("positions") or {}).items()]}
        except (OSError, ValueError, AttributeError):
            continue
    try:
        with open(os.path.join(state_dir, "state_crowd_paper.json")) as f:
            st = json.load(f)
        out["crowd_paper"] = {"equity": st.get("equity"), "positions": [
            {"symbol": s, "side": "long" if p.get("dir", 0) > 0 else "short", "entry": p.get("entry"),
             "stop": p.get("stop")} for s, p in (st.get("positions") or {}).items()]}
    except (OSError, ValueError, AttributeError):
        pass
    return out or None


def load_json(path):
    try:
        with open(path) as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def data_health(state_dir, now):
    """When did each collector last write something (so that a dead logger is visible in the digest)."""
    def newest(pattern):
        files = glob.glob(pattern)
        if not files:
            return None
        p = max(files, key=os.path.getmtime)
        return {"file": os.path.basename(p), "age_s": now - os.path.getmtime(p), "size": os.path.getsize(p)}
    return {"монитор китов (events)": newest(os.path.join(state_dir, "whales", "events_*.jsonl")),
            "логгер Hyperliquid (hl/agg)": newest(os.path.join(state_dir, "hl", "agg_*.csv")),
            "логгер GEX": newest(os.path.join(state_dir, "gex", "*.jsonl")),
            "логгер ликвидаций": newest(os.path.join(state_dir, "liq", "liq_*.csv"))}


# ------------------------------------------------------------------ build

def build(cfg, window_h=4.0, now=None, network=True):
    now = now or time.time()
    sd, out_dir = cfg.state_dir, cfg.out_dir
    since = now - window_h * 3600
    evs = load_events(out_dir, since, now)
    by_kind = defaultdict(list)
    for e in evs:
        by_kind[e.get("kind")].append(e)
    trades = sorted(by_kind["hl_trade"] + by_kind["cex_print"], key=lambda e: -(e.get("usd") or 0))
    pos = sorted(by_kind["hl_position"], key=lambda e: -(e.get("usd") or 0))
    pos_dir = [e for e in pos if e.get("label") != "mm"]
    tg = defaultdict(int)
    for e in evs:
        tg[e.get("tg") or "-"] += 1
    flow = defaultdict(lambda: [0.0, 0.0, 0])        # coin -> [buy usd, sell usd, n] of large prints
    for e in trades:
        f = flow[e.get("coin", "?")]
        f[0 if e.get("side") == "buy" else 1] += e.get("usd") or 0
        f[2] += 1
    d = {"now": now, "window_h": window_h, "daily": window_h >= 24,
         "events": {"n": len(evs), "by_kind": {k: len(v) for k, v in by_kind.items() if k},
                    "tg": dict(tg)},
         "trades": trades[:12], "positions": pos_dir[:12], "positions_mm": len(pos) - len(pos_dir),
         "flow": dict(flow), "liq_bursts": sorted(by_kind["liq_burst"], key=lambda e: -(e.get("usd") or 0))[:6],
         "oi_jumps": sorted(by_kind["oi_jump"], key=lambda e: -abs(e.get("pct") or 0))[:6],
         "funding": sorted(by_kind["funding_extreme"], key=lambda e: -abs(e.get("apr") or 0))[:6],
         "service": by_kind["service"][-6:],
         "whales": whale_net(sd, now, window_h * 3600),
         "liq": load_liquidations(sd, now, 24),
         "liq_window": load_liquidations(sd, now, window_h),
         "gex": load_gex(sd, now, network),
         "crowd": crowd_percentiles(sd, now),
         "bots": bot_positions(sd),
         "market": (load_json(os.path.join(out_dir, "market_last.json")) or {}).get("market"),
         "heartbeat": load_json(os.path.join(out_dir, "heartbeat.json")),
         "health": data_health(sd, now),
         "price": price_context(("BTC", "ETH", "SOL"), now) if network else None,
         "tsmom": tsmom_table(TSMOM_SYMBOLS, now) if network else None}
    return d


# ------------------------------------------------------------------ text

def _pct(x, digits=1):
    return "н/д" if x is None else f"{x:+.{digits}f}%"


def _when(now, ts):
    return datetime.fromtimestamp(ts, timezone.utc).strftime("%d.%m %H:%M") if ts else "н/д"


def _net_phrase(net):
    return f"нетто {'лонг' if net >= 0 else 'шорт'} {fmt_usd(abs(net))}"


def whale_rows(d, top=6):
    w = (d.get("whales") or {}).get("own") or (d.get("whales") or {}).get("logger")
    if not w:
        return [], None
    rows = []
    for coin, v in sorted(w["now"].items(), key=lambda kv: -(kv[1][1] + kv[1][2]))[:top]:
        ref = (w.get("ref") or {}).get(coin)
        d_net, how = None, None
        if ref and v[5] is not None and ref[5] is not None and v[6]:
            if v[7] == ref[7]:
                d_net, how = (v[5] - ref[5]) * v[6], "flow"      # change in COINS at today's price: no price effect
            else:
                how = "regroup"                                   # the set of wallets changed in between
        elif ref:
            d_net, how = v[0] - ref[0], "usd"                     # logger file: dollars, price move included
        rows.append({"coin": coin, "net": v[0], "long": v[1], "short": v[2], "n_long": v[3], "n_short": v[4],
                     "d_net": d_net, "how": how})
    return rows, w


def change_note(rows):
    hows = {r["how"] for r in rows if r.get("how")}
    if "regroup" in hows:
        return "изменение не показано: за это время менялся состав группы кошельков"
    if "usd" in hows:
        return "изменение в долларах, включает движение цены"
    if "flow" in hows:
        return "изменение — это изменение размера позиций в монетах по текущей цене, без эффекта движения цены"
    return ""


def monitor_status(d):
    hb = d.get("heartbeat")
    if not hb:
        return "монитор: нет данных (сервис whale-monitor не запущен?)", False
    age = d["now"] - (hb.get("ts") or 0)
    if hb.get("stopped"):
        # the kit runs the monitor under deploy/tick.py, not systemd (whales/README.md, "Установка")
        return f"монитор ОСТАНОВЛЕН {fmt_dur(age)} назад (python3 deploy/tick.py --list)", False
    if age > 300:
        return f"монитор НЕ отвечает: последний сигнал жизни {fmt_dur(age)} назад", False
    src = hb.get("sources") or {}
    bad = [n for n, s in src.items() if not n.endswith("_rest") and
           (not s.get("connected") or (s.get("last_msg_age") or 0) > 180)]
    s = f"монитор работает {fmt_dur(hb.get('uptime_s') or 0)}, память {hb.get('rss_mb')} МБ"
    s += "; все источники на связи" if not bad else "; НЕТ СВЯЗИ: " + ", ".join(VENUE_NAME.get(b, b) for b in bad)
    return s, not bad


def render_text(d):
    now = d["now"]
    wh = d["window_h"]
    L = [f"{'Суточная сводка' if d['daily'] else 'Сводка'} за {wh:g} ч — {_when(now, now)} UTC",
         "(наблюдения, не сигналы)"]
    pr = d.get("price")
    if pr:
        L.append("")
        L.append("Цена: " + "; ".join(
            f"{c} {fmt_px(p['px'])} (" + (f"4ч {_pct(p['chg_4h'])}, " if wh <= 4 else "")
            + f"24ч {_pct(p['chg_24h'])}, 7д {_pct(p['chg_7d'])})" for c, p in pr.items()))
    rows, w = whale_rows(d, 8 if d["daily"] else 5)
    L.append("")
    if rows:
        own = (d["whales"] or {}).get("own") is not None
        who = "крупные кошельки Hyperliquid без маркет-мейкеров" if own else "топ-100 Hyperliquid, включая маркет-мейкеров"
        L.append(f"Позиции китов ({who}; данные {fmt_dur(w['age_s'])} назад):")
        span = fmt_dur(w["ts"] - w["ref_ts"]) if w.get("ref_ts") else ""
        for r in rows:
            ch = "" if r["d_net"] is None else f", изменение за {span} {'+' if r['d_net'] >= 0 else '-'}{fmt_usd(abs(r['d_net']))}"
            L.append(f"  {r['coin']}: {_net_phrase(r['net'])} (в лонге {r['n_long']}, в шорте {r['n_short']}){ch}")
        if change_note(rows):
            L.append(f"  ({change_note(rows)})")
    else:
        L.append("Позиции китов: нет данных (монитор и логгер Hyperliquid ещё не накопили историю)")
    if d["positions"]:
        L.append("")
        L.append(f"Крупнейшие изменения позиций за {wh:g} ч:")
        for e in d["positions"][:6 if d["daily"] else 4]:
            L.append("  " + render_event(e).replace("\n  ", "; ").replace("Hyperliquid, ", ""))
    if d["trades"]:
        L.append("")
        L.append(f"Крупнейшие рыночные сделки за {wh:g} ч:")
        for e in d["trades"][:6 if d["daily"] else 4]:
            side = "покупка" if e.get("side") == "buy" else "продажа"
            who = f", {short_addr(e.get('taker'))}" if e.get("taker") else ""
            L.append(f"  {VENUE_NAME.get(e.get('venue'), e.get('venue'))} {e.get('coin')}: {side} {fmt_usd(e.get('usd'))} "
                     f"по {fmt_px(e.get('vwap'))} в {_when(now, e.get('_t'))[0 if d['daily'] else -5:]}{who}")
    lq = d.get("liq_window")
    L.append("")
    if lq:
        tl = sum(v[0] for v in lq["by_coin"].values())
        ts_ = sum(v[1] for v in lq["by_coin"].values())
        top = sorted(lq["by_coin"].items(), key=lambda kv: -(kv[1][0] + kv[1][1]))[:4]
        L.append(f"Ликвидации за {wh:g} ч: лонгов {fmt_usd(tl)}, шортов {fmt_usd(ts_)} ("
                 + ", ".join(f"{c}: {fmt_usd(v[0])}/{fmt_usd(v[1])}" for c, v in top) + ")")
    else:
        L.append(f"Ликвидации за {wh:g} ч: нет данных")
    g = d.get("gex")
    if g and g.get("BTC"):
        b = g["BTC"]
        spot = (pr or {}).get("BTC", {}).get("px") or b["spot"]

        def lvl(name, x):
            return f"{name} {fmt_px(x)} ({(x / spot - 1) * 100:+.1f}%)" if x else f"{name} н/д"
        L.append("")
        L.append(f"GEX BTC (Deribit, {fmt_dur(g['age_s'] or 0)} назад): " + ", ".join(
            [lvl("call wall", b.get("call_wall")), lvl("zero gamma", b.get("zero_gamma")),
             lvl("put wall", b.get("put_wall"))]) + f"; режим {b.get('regime')}")
        if g.get("IBIT"):
            i = g["IBIT"]
            L.append("  IBIT: " + ", ".join([lvl("call wall", i.get("call_wall")), lvl("put wall", i.get("put_wall"))]))
    else:
        L.append("")
        L.append("GEX: нет данных")
    c = d.get("crowd")
    if c:
        L.append("")
        L.append("Толпа (Binance long/short, перцентиль за 30 дн; 1.00 = максимум лонгов): " + ", ".join(
            f"{k} {v['pct']:.2f}" for k, v in sorted(c.items(), key=lambda kv: -abs(kv[1]["pct"] - 0.5))[:8]))
    z = d.get("tsmom")
    if z:
        up = sum(1 for v in z.values() if v > 0.5)
        dn = sum(1 for v in z.values() if v < -0.5)
        L.append("")
        zs = ", ".join(f"{c} {z[c]:+.2f}" if c in z else f"{c} н/д" for c in ("BTC", "ETH"))
        L.append(f"Тренд TSMOM z (72 дн): {zs}; из {len(z)} монет z>0.5 у {up}, z<-0.5 у {dn}")
    b = d.get("bots")
    if b:
        parts = []
        for mode, st in b.items():
            ps = st.get("positions") or []
            parts.append(f"{mode}: позиций {len(ps)}" + (" (" + ", ".join(
                f"{p['symbol']} {'лонг' if p['side'] == 'long' else 'шорт'}" for p in ps[:8]) + ")" if ps else ""))
        L.append("Боты: " + "; ".join(parts))
    if d["oi_jumps"] or d["funding"]:
        L.append("")
        for e in d["oi_jumps"][:3] + d["funding"][:3]:
            L.append(render_event(e))
    L.append("")
    ev = d["events"]
    L.append(f"Событий за {wh:g} ч: {ev['n']} (в Telegram ушло {ev['tg'].get('queued', 0)}); {monitor_status(d)[0]}")
    L.append("")
    L.append(HONESTY)
    return "\n".join(L)


# ------------------------------------------------------------------ PNG

def render_png(d, path):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.dates as mdates
    import matplotlib.pyplot as plt
    from matplotlib.patches import Patch

    plt.rcParams.update({"font.family": "DejaVu Sans", "font.size": 9, "axes.edgecolor": AXIS, "axes.labelcolor": INK2,
                         "xtick.color": INK2, "ytick.color": INK2, "text.color": INK, "axes.titlesize": 10,
                         "axes.titleweight": "bold", "axes.titlelocation": "left", "figure.facecolor": "white",
                         "axes.facecolor": "white", "axes.spines.top": False, "axes.spines.right": False})
    fig = plt.figure(figsize=(11, 8.2), dpi=110)
    gs = fig.add_gridspec(2, 2, height_ratios=[1.15, 1], hspace=0.42, wspace=0.22, left=0.07, right=0.97, top=0.9, bottom=0.09)
    now = d["now"]
    wh = d["window_h"]
    fig.suptitle(f"Киты и рынок: сводка за {wh:g} ч — {_when(now, now)} UTC", x=0.07, y=0.975, ha="left",
                 fontsize=13, fontweight="bold")
    fig.text(0.07, 0.938, "Наблюдения, не проверенные сигналы. Публичные данные Hyperliquid, OKX, Binance, Bybit, Deribit.",
             fontsize=8.5, color=INK2)

    def empty(ax, title, msg="нет данных"):
        ax.set_title(title)
        ax.text(0.5, 0.5, msg, transform=ax.transAxes, ha="center", va="center", color=INK2)
        ax.set_xticks([])
        ax.set_yticks([])
        for s in ax.spines.values():
            s.set_visible(False)

    def style(ax, grid_axis="y"):
        ax.grid(axis=grid_axis, color=GRID, linewidth=0.8)
        ax.set_axisbelow(True)
        ax.tick_params(length=0)

    # --- A: BTC price, 7 days, with GEX levels
    ax = fig.add_subplot(gs[0, :])
    pr = (d.get("price") or {}).get("BTC")
    if pr and pr.get("series"):
        xs = [datetime.fromtimestamp(t, timezone.utc) for t, _ in pr["series"]]
        ys = [v for _, v in pr["series"]]
        ax.plot(xs, ys, color=BLUE, linewidth=2, solid_capstyle="round", solid_joinstyle="round")
        ax.axvspan(datetime.fromtimestamp(now - wh * 3600, timezone.utc), xs[-1], color=BLUE, alpha=0.07, linewidth=0)
        ax.plot([xs[-1]], [ys[-1]], "o", color=BLUE, markersize=7, markeredgecolor="white", markeredgewidth=2)
        lo, hi = min(ys), max(ys)
        pad = (hi - lo) * 0.08 or hi * 0.01
        g = (d.get("gex") or {}).get("BTC") or {}
        labels = [(ys[-1], f"BTC {fmt_px(ys[-1])}")]
        for name, key in (("call wall", "call_wall"), ("zero gamma", "zero_gamma"), ("put wall", "put_wall")):
            lv = g.get(key)
            if lv and lo - 6 * pad <= lv <= hi + 6 * pad:
                ax.axhline(lv, color=AXIS, linewidth=1)
                labels.append((lv, f"{name} {fmt_px(lv)}"))
                lo, hi = min(lo, lv), max(hi, lv)
        ax.set_ylim(lo - pad, hi + pad)
        # direct labels at the right edge, nudged apart so that they never overlap
        labels.sort()
        step = (hi - lo + 2 * pad) * 0.055
        placed = []
        for y, text in labels:
            yy = y if not placed or y - placed[-1] >= step else placed[-1] + step
            placed.append(yy)
            ax.annotate(text, xy=(xs[-1], y), xytext=(8, (yy - y) / (hi - lo + 2 * pad) * ax.bbox.height * 0.72),
                        textcoords="offset points", va="center", fontsize=8.5, color=INK,
                        fontweight="bold" if text.startswith("BTC") else "normal")
        ax.set_xlim(xs[0], xs[-1] + (xs[-1] - xs[0]) * 0.13)
        ax.xaxis.set_major_formatter(mdates.DateFormatter("%d.%m"))
        ax.xaxis.set_major_locator(mdates.DayLocator())
        ax.yaxis.set_major_formatter(plt.FuncFormatter(lambda v, _: f"{v / 1000:.0f}K"))
        style(ax)
        t = "BTC, 7 дней (час): " + (f"4ч {_pct(pr['chg_4h'])}, " if wh <= 4 else "") + f"24ч {_pct(pr['chg_24h'])}, 7д {_pct(pr['chg_7d'])}"
        ax.set_title(t + ("; серые линии — уровни GEX Deribit" if len(labels) > 1 else ""))
    else:
        empty(ax, "BTC, 7 дней", "нет данных о цене (нет сети?)")

    # --- B: whale net exposure per coin (diverging bars)
    ax = fig.add_subplot(gs[1, 0])
    rows, w = whale_rows(d, 8)
    if rows:
        rows = rows[::-1]
        ys = range(len(rows))
        vals = [r["net"] / 1e6 for r in rows]
        ax.barh(list(ys), vals, height=0.5, color=[BLUE if v >= 0 else RED for v in vals], linewidth=0)
        ax.axvline(0, color=AXIS, linewidth=1)
        m = max(abs(v) for v in vals) or 1
        for y, v, r in zip(ys, vals, rows):
            ax.text(v + (m * 0.03 if v >= 0 else -m * 0.03), y, fmt_usd(r["net"]), va="center",
                    ha="left" if v >= 0 else "right", fontsize=8.5, color=INK)
        ax.set_yticks(list(ys))
        ax.set_yticklabels([r["coin"] for r in rows])
        ax.set_xlim(-m * 1.5, m * 1.5)
        ax.xaxis.set_major_formatter(plt.FuncFormatter(lambda v, _: f"{v:.0f}M"))
        style(ax, "x")
        own = (d["whales"] or {}).get("own") is not None
        ax.set_title("Киты Hyperliquid: нетто-позиция, $" + (" (без маркет-мейкеров)" if own else " (топ-100, с ММ)"))
        ax.legend(handles=[Patch(color=BLUE, label="нетто лонг"), Patch(color=RED, label="нетто шорт")],
                  loc="lower right", frameon=False, fontsize=8, ncol=2, bbox_to_anchor=(1.0, -0.2))
    else:
        empty(ax, "Киты Hyperliquid: нетто-позиция", "нет данных (история ещё не накоплена)")

    # --- C: liquidations per hour, 24h (longs down, shorts up; one axis, USD millions)
    ax = fig.add_subplot(gs[1, 1])
    lq = d.get("liq")
    if lq and lq.get("hourly"):
        h0 = int(now // 3600) * 3600
        hours = [h0 - i * 3600 for i in range(23, -1, -1)]
        xs = [datetime.fromtimestamp(h, timezone.utc) for h in hours]
        longs = [-lq["hourly"].get(h, [0, 0])[0] / 1e6 for h in hours]
        shorts = [lq["hourly"].get(h, [0, 0])[1] / 1e6 for h in hours]
        wd = 0.028
        ax.bar(xs, shorts, width=wd, color=BLUE, linewidth=0, label="ликвидированы шорты (вверх)")
        ax.bar(xs, longs, width=wd, color=RED, linewidth=0, label="ликвидированы лонги (вниз)")
        ax.axhline(0, color=AXIS, linewidth=1)
        ax.xaxis.set_major_formatter(mdates.DateFormatter("%H:%M"))
        ax.xaxis.set_major_locator(mdates.HourLocator(interval=4))
        ax.yaxis.set_major_formatter(plt.FuncFormatter(lambda v, _: fmt_usd(abs(v) * 1e6)))
        style(ax)
        ax.set_title(f"Ликвидации по часам, 24 ч ({', '.join(sorted(VENUE_NAME.get(v, v) for v in lq['venues']))})")
        ax.legend(loc="lower right", frameon=False, fontsize=8, ncol=1, bbox_to_anchor=(1.0, -0.26))
    else:
        empty(ax, "Ликвидации по часам, 24 ч", "нет данных")
    fig.savefig(path, facecolor="white")
    plt.close(fig)
    return path


# ------------------------------------------------------------------ HTML dashboard

CSS = """
:root{color-scheme:light;--page:#f9f9f9;--surface:#fff;--ink:#191919;--ink2:#666;--grid:#e7e7e7;--blue:#257de0;--red:#ec4647;
--warn-bg:#fff6dd;--border:rgba(11,11,11,.10)}
@media (prefers-color-scheme:dark){:root:not([data-theme="light"]){color-scheme:dark;--page:#0b0b0b;--surface:#191919;--ink:#efefef;
--ink2:#9c9c9c;--grid:#303030;--blue:#338ced;--red:#eb6263;--warn-bg:#2b2410;--border:rgba(255,255,255,.10)}}
*{box-sizing:border-box}body{margin:0;background:var(--page);color:var(--ink);font:14px/1.45 system-ui,-apple-system,"Segoe UI",sans-serif}
main{max-width:1080px;margin:0 auto;padding:16px}h1{font-size:20px;margin:4px 0}h2{font-size:15px;margin:0 0 8px}
.sub{color:var(--ink2);font-size:13px}.card{background:var(--surface);border:1px solid var(--border);border-radius:8px;padding:14px;margin:12px 0;overflow-x:auto}
.warn{background:var(--warn-bg)}.kpis{display:grid;grid-template-columns:repeat(auto-fit,minmax(170px,1fr));gap:12px;margin:12px 0}
.kpi{background:var(--surface);border:1px solid var(--border);border-radius:8px;padding:12px}.kpi .l{color:var(--ink2);font-size:12px}
.kpi .v{font-size:22px;font-weight:600}.kpi .d{font-size:12px;color:var(--ink2)}
table{border-collapse:collapse;width:100%;font-size:13px}th,td{text-align:left;padding:5px 8px;border-bottom:1px solid var(--grid);vertical-align:top}
th{color:var(--ink2);font-weight:500}td.n,th.n{text-align:right;font-variant-numeric:tabular-nums;white-space:nowrap}
.dot{display:inline-block;width:9px;height:9px;border-radius:50%;margin-right:6px}.long{background:var(--blue)}.short{background:var(--red)}
img{max-width:100%;height:auto;background:#fff;border-radius:6px}.mono{font-family:ui-monospace,Menlo,Consolas,monospace;font-size:12px}
.bar{height:8px;border-radius:4px;display:inline-block;vertical-align:middle}
"""


def _e(x):
    return html.escape(str(x))


def _table(headers, rows, num_cols=()):
    if not rows:
        return '<p class="sub">нет данных</p>'
    th = "".join(f'<th class="{"n" if i in num_cols else ""}">{_e(h)}</th>' for i, h in enumerate(headers))
    body = "".join("<tr>" + "".join(f'<td class="{"n" if i in num_cols else ""}">{c}</td>' for i, c in enumerate(r)) + "</tr>"
                   for r in rows)
    return f"<table><thead><tr>{th}</tr></thead><tbody>{body}</tbody></table>"


def _side_dot(side):
    return f'<span class="dot {"long" if side in ("long", "buy") else "short"}"></span>'


def render_html(d, png_path=None):
    now, wh = d["now"], d["window_h"]
    pr = d.get("price") or {}
    P = []
    P.append(f"<h1>Киты и рынок</h1><div class='sub'>Сводка за {wh:g} ч, создана {_when(now, now)} UTC. "
             f"Файл статичный: обновляется при каждом запуске digest.</div>")
    P.append(f"<div class='card warn'><b>Как читать.</b> {_e(HONESTY)}</div>")
    # KPI row
    k = []
    for c in ("BTC", "ETH"):
        if c in pr:
            k.append((f"{c}, цена", fmt_px(pr[c]["px"]), f"24ч {_pct(pr[c]['chg_24h'])}, 7д {_pct(pr[c]['chg_7d'])}"))
    rows, w = whale_rows(d, 12)
    for r in rows:
        if r["coin"] == "BTC":
            ch = "" if r["d_net"] is None else (f"за {fmt_dur(w['ts'] - w['ref_ts'])} "
                                                f"{'+' if r['d_net'] >= 0 else '-'}{fmt_usd(abs(r['d_net']))}")
            k.append(("Киты HL, нетто BTC", ("лонг " if r["net"] >= 0 else "шорт ") + fmt_usd(abs(r["net"])), ch))
    lq = d.get("liq")
    if lq:
        k.append(("Ликвидации, 24 ч", fmt_usd(sum(v[0] + v[1] for v in lq["by_coin"].values())),
                  f"лонгов {fmt_usd(sum(v[0] for v in lq['by_coin'].values()))}, шортов {fmt_usd(sum(v[1] for v in lq['by_coin'].values()))}"))
    st, ok = monitor_status(d)
    k.append(("Монитор", "работает" if ok else "проверьте", st))
    P.append("<div class='kpis'>" + "".join(
        f"<div class='kpi'><div class='l'>{_e(a)}</div><div class='v'>{_e(b)}</div><div class='d'>{_e(c)}</div></div>"
        for a, b, c in k) + "</div>")
    if png_path and os.path.exists(png_path):
        with open(png_path, "rb") as f:
            b64 = base64.b64encode(f.read()).decode()
        P.append(f"<div class='card'><img alt='График: цена BTC с уровнями GEX, нетто-позиции китов, ликвидации по часам' "
                 f"src='data:image/png;base64,{b64}'><div class='sub'>Все числа графика продублированы в таблицах ниже.</div></div>")
    # whales
    own = (d.get("whales") or {}).get("own")
    logger = (d.get("whales") or {}).get("logger")
    if rows:
        m = max(abs(r["net"]) for r in rows) or 1
        trs = []
        for r in rows:
            bar = f"<span class='bar {'long' if r['net'] >= 0 else 'short'}' style='width:{max(2, abs(r['net']) / m * 120):.0f}px'></span>"
            lg = (logger or {}).get("now", {}).get(r["coin"]) if own else None
            trs.append([_e(r["coin"]), f"{bar} {'лонг' if r['net'] >= 0 else 'шорт'} {fmt_usd(abs(r['net']))}",
                        "н/д" if r["d_net"] is None else ("+" if r["d_net"] >= 0 else "-") + fmt_usd(abs(r["d_net"])),
                        fmt_usd(r["long"]), fmt_usd(r["short"]), f"{r['n_long']} / {r['n_short']}",
                        fmt_usd(lg[0]) if lg else "—"])
        src = ("монитор, без кошельков с пометкой «вероятно маркет-мейкер»" if own else
               "логгер hl_whales_logger: топ-100 по размеру счёта, включая маркет-мейкеров")
        cmp_ = (f", сравнение с {_when(now, w.get('ref_ts'))} UTC. {_e(change_note(rows)).capitalize()}." if w.get("ref_ts")
                else ". Изменение появится, когда накопится история")
        P.append(f"<div class='card'><h2>Позиции крупных кошельков Hyperliquid</h2><div class='sub'>Источник: {src}; "
                 f"снимок {fmt_dur(w['age_s'])} назад{cmp_}</div>"
                 + _table(["Монета", "Нетто", "Изменение" + (f" за {fmt_dur(w['ts'] - w['ref_ts'])}" if w.get("ref_ts") else ""),
                           "Лонги", "Шорты", "Кошельков лонг / шорт",
                           "Нетто топ-100 (логгер)"], trs, (2, 3, 4, 5, 6)) + "</div>")
    else:
        P.append("<div class='card'><h2>Позиции крупных кошельков Hyperliquid</h2><p class='sub'>нет данных: "
                 "монитор пишет первый снимок через 15 минут после запуска</p></div>")
    # position changes
    trs = []
    for e in d["positions"]:
        wl = e.get("wallet") or {}
        act = {"opened": "открыл", "increased": "увеличил", "reduced": "сократил", "closed": "закрыл",
               "flipped": "перевернул"}.get(e.get("action"), e.get("action"))
        name = (f"#{wl['rank']} " if wl.get("rank") else "") + (wl.get("name") or "")
        trs.append([_when(now, e.get("_t")), f"<span class='mono'>{_e(short_addr(e.get('addr')))}</span> {_e(name)}",
                    fmt_usd(wl.get("acct")), f"{_side_dot(e.get('side'))}{_e(act)} {'лонг' if e.get('side') == 'long' else 'шорт'} {_e(e.get('coin'))}",
                    fmt_usd(e.get("delta_usd")), fmt_usd(e.get("new_usd")), fmt_px(e.get("entry")), fmt_px(e.get("liq"))])
    P.append(f"<div class='card'><h2>Крупнейшие изменения позиций за {wh:g} ч</h2>"
             f"<div class='sub'>Кошельков с пометкой «вероятно маркет-мейкер» скрыто: {d.get('positions_mm', 0)}.</div>"
             + _table(["Время UTC", "Кошелёк", "Счёт", "Что сделал", "На сумму", "Стало", "Вход", "Ликвидация"], trs,
                      (2, 4, 5, 6, 7)) + "</div>")
    # prints
    trs = []
    for e in d["trades"]:
        wl = e.get("wallet") or {}
        who = f"<span class='mono'>{_e(short_addr(e.get('taker')))}</span> {fmt_usd(wl.get('acct')) if wl.get('acct') else ''}" if e.get("taker") else "—"
        trs.append([_when(now, e.get("_t")), _e(VENUE_NAME.get(e.get("venue"), e.get("venue"))), _e(e.get("coin")),
                    f"{_side_dot(e.get('side'))}{'покупка' if e.get('side') == 'buy' else 'продажа'}",
                    fmt_usd(e.get("usd")), fmt_px(e.get("vwap")), _e(e.get("n", "")), who])
    P.append(f"<div class='card'><h2>Крупнейшие рыночные сделки за {wh:g} ч</h2><div class='sub'>Hyperliquid: сделки одного "
             "адреса, слитые в одно событие. Биржи: серия сделок в одну сторону (участников может быть несколько).</div>"
             + _table(["Время UTC", "Площадка", "Монета", "Сторона", "Сумма", "Ср. цена", "Сделок", "Кошелёк / счёт"], trs,
                      (4, 5, 6)) + "</div>")
    # liquidations
    if lq:
        lw = d.get("liq_window") or {"by_coin": {}}
        trs = []
        for c, v in sorted(lq["by_coin"].items(), key=lambda kv: -(kv[1][0] + kv[1][1]))[:12]:
            v4 = lw["by_coin"].get(c, [0, 0])
            trs.append([_e(c), fmt_usd(v4[0]), fmt_usd(v4[1]), fmt_usd(v[0]), fmt_usd(v[1])])
        P.append(f"<div class='card'><h2>Ликвидации</h2><div class='sub'>Источник: {_e(lq['source'])}; площадки: "
                 f"{_e(', '.join(VENUE_NAME.get(v, v) for v in lq['venues']))}. OKX публикует часть ликвидаций с опозданием "
                 "на часы и не все; Binance — только крупнейшую за секунду на инструмент. Суммы занижены.</div>"
                 + _table(["Монета", f"Лонги, {wh:g} ч", f"Шорты, {wh:g} ч", "Лонги, 24 ч", "Шорты, 24 ч"], trs, (1, 2, 3, 4))
                 + "</div>")
    else:
        P.append("<div class='card'><h2>Ликвидации</h2><p class='sub'>нет данных</p></div>")
    # GEX
    g = d.get("gex")
    if g:
        trs = []
        for cur in ("BTC", "ETH"):
            b = g.get(cur)
            if not b:
                continue
            spot = pr.get(cur, {}).get("px") or b["spot"]
            for name, key in (("call wall", "call_wall"), ("zero gamma", "zero_gamma"), ("put wall", "put_wall")):
                lv = b.get(key)
                trs.append([f"{cur} Deribit", name, fmt_px(lv) if lv else "н/д",
                            f"{(lv / spot - 1) * 100:+.2f}%" if lv else "н/д",
                            f"{fmt_usd(b.get('net'))} на 1% ({_e(b.get('regime'))})" if key == "call_wall" else ""])
        if g.get("IBIT") and pr.get("BTC"):
            spot = pr["BTC"]["px"]
            for name, key in (("call wall", "call_wall"), ("put wall", "put_wall")):
                lv = g["IBIT"].get(key)
                trs.append(["BTC через IBIT (CBOE, задержка 15 мин)", name, fmt_px(lv) if lv else "н/д",
                            f"{(lv / spot - 1) * 100:+.2f}%" if lv else "н/д",
                            f"{fmt_usd(g['IBIT'].get('net'))} на 1%" if key == "call_wall" else ""])
        P.append(f"<div class='card'><h2>Уровни GEX</h2><div class='sub'>Источник: {_e(g['source'])}, снимок "
                 f"{fmt_dur(g.get('age_s') or 0)} назад. GEX — модель (дилеры в лонге по коллам и в шорте по путам), "
                 "уровни читать как зоны. В REPORT.md «прилипания» цены к страйкам не найдено.</div>"
                 + _table(["Рынок", "Уровень", "Цена", "От спота", "Суммарная гамма"], trs, (2, 3)) + "</div>")
    else:
        P.append("<div class='card'><h2>Уровни GEX</h2><p class='sub'>нет данных (логгер GEX не запущен и нет сети)</p></div>")
    # crowd + tsmom
    c, z = d.get("crowd") or {}, d.get("tsmom") or {}
    if c or z:
        trs = []
        for coin in sorted(set(c) | set(z), key=lambda x: (x not in ("BTC", "ETH"), x)):
            cp = c.get(coin)
            trs.append([_e(coin), f"{cp['pct']:.2f}" if cp else "—", f"{cp['ratio']:.2f}" if cp else "—",
                        f"{z[coin]:+.2f}" if coin in z else "—"])
        P.append("<div class='card'><h2>Толпа и тренд</h2><div class='sub'>Перцентиль long/short ratio Binance за 30 дней "
                 "(1.00 = максимум лонгов у толпы; бот «позиции толпы» смотрит на ≥0.90 и ≤0.10). TSMOM z — доходность за "
                 "72 дня в единицах волатильности (бот входит при |z|>0.5). Обе стратегии в исследовании — «слабые», "
                 "это контекст, а не сигнал.</div>"
                 + _table(["Монета", "Перцентиль толпы", "Long/short ratio", "TSMOM z"], trs, (1, 2, 3)) + "</div>")
    b = d.get("bots")
    if b:
        trs = []
        for mode, stt in b.items():
            for p in stt.get("positions") or []:
                trs.append([_e(mode), _e(p["symbol"]), f"{_side_dot(p['side'])}{'лонг' if p['side'] == 'long' else 'шорт'}",
                            fmt_px(p.get("entry")), fmt_px(p.get("stop"))])
        P.append("<div class='card'><h2>Позиции ботов</h2>" + _table(["Бот", "Монета", "Сторона", "Вход", "Стоп"], trs, (3, 4))
                 + "</div>")
    # OI / funding
    mk = d.get("market")
    if mk:
        trs = []
        for key, m in sorted(mk.items(), key=lambda kv: (kv[0].split(":")[1] not in ("BTC", "ETH"), kv[0].split(":")[1], kv[0])):
            venue, coin = key.split(":", 1)
            trs.append([_e(coin), _e(VENUE_NAME.get(venue, venue)), fmt_usd(m.get("oi_usd")),
                        "н/д" if m.get("apr") is None else f"{m['apr']:+.1f}%", fmt_px(m.get("px"))])
        P.append("<div class='card'><h2>Открытый интерес и фандинг</h2><div class='sub'>Фандинг пересчитан в проценты "
                 "годовых; плюс — лонги платят шортам.</div>"
                 + _table(["Монета", "Площадка", "Открытый интерес", "Фандинг, годовых", "Цена"], trs[:44], (2, 3, 4)) + "</div>")
    # other events
    oth = d["liq_bursts"] + d["oi_jumps"] + d["funding"]
    if oth:
        P.append(f"<div class='card'><h2>Всплески ликвидаций, скачки OI, экстремумы фандинга за {wh:g} ч</h2>"
                 + _table(["Время UTC", "Событие"], [[_when(now, e.get("_t")), _e(render_event(e)).replace("\n", "<br>")]
                                                       for e in sorted(oth, key=lambda e: e.get("_t") or 0)]) + "</div>")
    # health
    hb = d.get("heartbeat") or {}
    trs = []
    for n, s in (hb.get("sources") or {}).items():
        trs.append([_e(n), "на связи" if s.get("connected") else "нет связи",
                    "н/д" if s.get("last_msg_age") is None else fmt_dur(s["last_msg_age"]) + " назад",
                    _e(s.get("msgs")), _e(s.get("reconnects")), _e(s.get("last_error") or "")])
    hl_rows = [[_e(k), "нет файлов" if not v else fmt_dur(v["age_s"]) + " назад", "" if not v else _e(v["file"]),
                "" if not v else f"{v['size'] / 1e6:.2f} МБ"] for k, v in (d.get("health") or {}).items()]
    ev = d["events"]
    P.append(f"<div class='card'><h2>Состояние сбора данных</h2><div class='sub'>{_e(st)}. Событий за {wh:g} ч: {ev['n']} "
             f"({_e(', '.join(f'{k}: {v}' for k, v in sorted(ev['by_kind'].items())))}); решения по Telegram: "
             f"{_e(', '.join(f'{k}: {v}' for k, v in sorted(ev['tg'].items())))}.</div>"
             + _table(["Сборщик", "Последняя запись", "Файл", "Размер"], hl_rows, (3,))
             + ("<br>" + _table(["Источник", "Связь", "Последнее сообщение", "Сообщений", "Переподключений", "Последняя ошибка"],
                                trs, (3, 4)) if trs else "") + "</div>")
    P.append("<div class='card'><h2>Что означают слова</h2><div class='sub'>"
             "<b>Рыночная сделка</b> — кто-то купил или продал сразу по текущим ценам, не дожидаясь исполнения лимитной заявки. "
             "<b>Нетто-позиция</b> — лонги минус шорты отслеживаемых кошельков. "
             "<b>Ликвидация</b> — биржа принудительно закрыла позицию из-за нехватки залога. "
             "<b>Открытый интерес</b> — сумма всех открытых позиций на площадке. "
             "<b>Фандинг</b> — регулярный платёж между лонгами и шортами. "
             "<b>Вероятно маркет-мейкер</b> — эвристика по обороту, не факт.</div></div>")
    return (f"<!doctype html><html lang='ru'><head><meta charset='utf-8'><meta name='viewport' content='width=device-width,"
            f"initial-scale=1'><title>Киты и рынок</title><style>{CSS}</style></head><body><main>{''.join(P)}</main></body></html>")


# ------------------------------------------------------------------ output / CLI

def write_outputs(cfg, d, keep_days=7):
    os.makedirs(cfg.out_dir, exist_ok=True)
    png = os.path.join(cfg.out_dir, "digest_latest.png")
    try:
        render_png(d, png)
    except Exception as e:
        print(f"png failed: {e!r}", file=sys.stderr)
        png = None
    page = render_html(d, png)
    dash = os.path.join(cfg.state_dir, "dashboard.html")
    tmp = dash + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(page)
    os.replace(tmp, dash)
    return png, dash


def make_server(cfg, port=8787):
    """HTTP server for ONLY dashboard.html, bound ONLY to 127.0.0.1 (reach it through an SSH tunnel)."""
    import http.server
    path = os.path.join(cfg.state_dir, "dashboard.html")

    class H(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path.split("?")[0] not in ("/", "/dashboard.html"):
                self.send_error(404)
                return
            try:
                with open(path, "rb") as f:
                    body = f.read()
            except OSError:
                self.send_error(404, "dashboard.html not generated yet: run python3 -m live.whales.digest")
                return
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *a):
            pass
    return http.server.ThreadingHTTPServer(("127.0.0.1", port), H)


def serve(cfg, port=8787):
    srv = make_server(cfg, port)
    print(f"dashboard on http://127.0.0.1:{port}/ (localhost only; Ctrl+C to stop)")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.server_close()


def main(argv=None):
    load_env()
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--window", type=float, default=4.0, help="hours covered by the digest (default 4)")
    ap.add_argument("--daily", action="store_true", help="24-hour digest with more detail")
    ap.add_argument("--stdout", action="store_true", help="print the message instead of sending it")
    ap.add_argument("--no-telegram", action="store_true", help="write files only")
    ap.add_argument("--no-network", action="store_true", help="local files only")
    ap.add_argument("--state-dir")
    ap.add_argument("--serve", action="store_true", help="serve dashboard.html on 127.0.0.1 and exit on Ctrl+C")
    ap.add_argument("--port", type=int, default=8787)
    a = ap.parse_args(argv)
    cfg = Config.from_env()
    if a.state_dir:
        cfg.state_dir = a.state_dir
    if a.serve:
        return serve(cfg, a.port)
    if a.stdout:
        cfg.tg_stub = "stdout"
    d = build(cfg, 24.0 if a.daily else a.window, network=not a.no_network)
    text = render_text(d)
    png, dash = write_outputs(cfg, d)
    if a.no_telegram:
        print(text)
        print(f"\nPNG: {png}\nHTML: {dash}")
        return 0
    tg = notify.from_config(cfg)
    if tg.mode == "off":
        print(text)
        print(f"\nTelegram is not configured. PNG: {png}\nHTML: {dash}")
        return 0
    ok = tg.send(text)
    if png:
        ok = tg.send_photo(png, f"Сводка за {d['window_h']:g} ч. Наблюдения, не сигналы.") and ok
    print(f"digest sent={ok} png={png} html={dash}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
