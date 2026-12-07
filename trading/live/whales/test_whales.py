"""Tests of the whale monitor and the digest.

    python3 -m live.whales.test_whales              offline: unit tests + replay of recorded real messages
    python3 -m live.whales.test_whales --live 180   additionally: live end-to-end smoke (Telegram printed to stdout)

Fixtures (live/whales/fixtures/) are verbatim messages recorded on 2026-12-07 from Hyperliquid, OKX, Binance and
Bybit websockets and REST endpoints; the first line of every .jsonl.gz says how it was recorded.
"""
import asyncio
import contextlib
import csv
import gzip
import http.server
import io
import json
import math
import os
import random
import re
import sys
import tempfile
import threading
import time
import traceback
import urllib.parse
import urllib.request
from html.parser import HTMLParser

from . import core, digest, feeds, hl, notify
from .config import CoinMap, Config
from .monitor import LiqCsvTail, Monitor, WeightBudget, smoke_config

FX = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures")
ADVICE = re.compile(r"покупай|продавай|рекоменд|советуем|стоит (купить|продать)|входи(те)? в|сигнал на (покупку|продажу)"
                    r"|\bbuy\b|\bsell\b|\blong now\b|открывай", re.I)


def fx_lines(name):
    out = []
    with gzip.open(os.path.join(FX, name), "rt", encoding="utf-8") as f:
        for i, line in enumerate(f):
            o = json.loads(line)
            if i == 0 and "_fixture" in o:
                continue
            out.append(o)
    return out


def fx_rest():
    with gzip.open(os.path.join(FX, "rest_samples.json.gz"), "rt") as f:
        return json.load(f)


def approx(a, b, rel=1e-9):
    return abs(a - b) <= rel * max(1.0, abs(a), abs(b))


def test_cfg(tmp, **kw):
    cfg = Config.from_env({})
    cfg.state_dir = tmp
    cfg.tg_stub = "stdout"
    for k, v in kw.items():
        setattr(cfg, k, v)
    return cfg


class Collect:
    """Telegram stand-in that remembers what it was asked to send."""
    mode = "stub"

    def __init__(self):
        self.texts, self.sent, self.failed = [], 0, 0

    def send(self, text):
        self.texts.append(text)
        self.sent += 1
        return True


# ------------------------------------------------------------------ core: thresholds

def t_rolling_quantile():
    rnd = random.Random(1)
    rq = core.RollingQuantile()
    vals = [math.exp(rnd.gauss(8.0, 2.0)) for _ in range(50000)]
    now = 1_000_000.0
    for i, v in enumerate(vals):
        rq.add(now - (i % 86000), v)
    s = sorted(vals)
    for q in (0.5, 0.99, 0.999):
        exact = s[int(q * len(s))]
        est = rq.quantile(q, now)
        assert abs(est / exact - 1) < 0.12, (q, est, exact)
    k10 = rq.top_k_value(10, now)
    assert s[-30] < k10 <= s[-1] * 1.11, (k10, s[-10])
    assert rq.count(now) == 50000
    # the window slides: one day later only fresh samples count
    rq.add(now + 86400 + 7200, 5.0)
    assert rq.count(now + 86400 + 7200) == 1
    assert len(rq.buckets) <= 26                      # bounded memory
    # persistence round trip
    rq2 = core.RollingQuantile.load(json.loads(json.dumps(rq.dump())))
    assert rq2.count(now + 86400 + 7200) == 1
    assert core.RollingQuantile().quantile(0.9, now) is None
    rq.add(now, float("nan"))
    rq.add(now, -5)                                   # ignored, no crash


def t_threshold_book():
    floors, tgf = CoinMap.parse("BTC:1000000", 100000), CoinMap.parse("BTC:3000000", 300000)
    tb = core.ThresholdBook(0.999, floors, tgf, tg_per_day=4, min_samples=1000, cold_mult=3.0)
    now = 5_000_000.0
    t = tb.get("hl", "BTC", now)
    assert t == {"detect": 3_000_000.0, "notify": 3_000_000.0, "n": 0, "warm": False}, t
    rnd = random.Random(2)
    for i in range(20000):
        tb.observe("hl", "BTC", now - rnd.random() * 80000, math.exp(rnd.gauss(8, 2.2)))
    t = tb.get("hl", "BTC", now)
    assert t["warm"] and t["n"] == 20000
    assert t["detect"] >= 1_000_000 and t["notify"] >= max(3_000_000, t["detect"])
    # a coin with tiny trades: the floor rules, however many samples
    for i in range(5000):
        tb.observe("okx", "LTC", now - i, 500 + i % 100)
    t = tb.get("okx", "LTC", now)
    assert t["detect"] == 100000 and t["notify"] == 300000, t
    # a coin with huge trades: the quantile rules and the Telegram bar is the rarer size
    for i in range(50000):
        tb.observe("binance", "BTC", now - (i % 80000), 1e5 * (1 + i % 1000))
    t = tb.get("binance", "BTC", now)
    assert 0.85e8 < t["detect"] <= 1.12e8 and t["notify"] >= t["detect"], t
    tb2 = core.ThresholdBook(0.999, floors, tgf, 4, 1000, 3.0)
    tb2.load(json.loads(json.dumps(tb.dump())))
    assert approx(tb2.get("binance", "BTC", now)["detect"], t["detect"])


# ------------------------------------------------------------------ core: aggregation

def t_aggregator():
    ag = core.FillAggregator(gap_ms=3000, max_ms=30000)
    A, B = "0xaaa", "0xbbb"
    out = []

    def add(taker, side, px, sz, ts, recv, maker="0xm"):
        c = ag.add(("BTC", side, taker), "hl", "BTC", side, taker, px, sz, ts, recv, maker)
        if c:
            out.append(c)
    add(A, "buy", 100.0, 1.0, 1000, 1.0)
    add(A, "buy", 101.0, 2.0, 1500, 1.5, maker="0xm2")       # same taker within the gap -> merged
    add(B, "buy", 100.5, 5.0, 1600, 1.6)                     # another taker -> separate cluster
    add(A, "sell", 100.0, 1.0, 1700, 1.7)                    # other side -> separate
    assert len(ag.pending) == 3 and not out
    add(A, "buy", 102.0, 1.0, 9000, 9.0)                     # gap > 3 s -> closes the first cluster
    assert len(out) == 1
    c = out[0]
    assert (c.n, c.sz, c.taker) == (2, 3.0, A) and approx(c.usd, 100 + 202) and approx(c.vwap, 302 / 3)
    assert (c.t0, c.t1, c.px0, c.px1, c.hi, c.lo) == (1000, 1500, 100.0, 101.0, 101.0, 100.0)
    assert c.makers == {"0xm": 100.0, "0xm2": 202.0}
    # flush by the local receive clock
    assert not ag.flush(recv_now=4.0)
    closed = ag.flush(recv_now=5.3)                          # B and A-sell silent for > 3 s + grace
    assert sorted(x.taker + x.side for x in closed) == [A + "sell", B + "buy"]
    assert len(ag.flush(recv_now=13.0)) == 1 and not ag.pending
    # max duration: a taker that never pauses still produces an event every max_ms
    ag = core.FillAggregator(gap_ms=3000, max_ms=30000)
    closed = [ag.add(("X",), "hl", "BTC", "buy", A, 100.0, 1.0, t * 1000, float(t)) for t in range(0, 65)]
    assert sum(1 for x in closed if x) == 2
    # bounded memory
    ag = core.FillAggregator(200, 3000, max_pending=10)
    for i in range(100):
        ag.add(("k", i), "okx", "BTC", "buy", None, 1.0, 1.0, 1000, 1.0)
    assert len(ag.pending) == 10
    assert len(ag.flush(2.0, force=True)) == 10


# ------------------------------------------------------------------ core: positions

def _pos(szi, px, entry=None, liq=None, lev=10):
    return {"szi": szi, "usd": abs(szi) * px, "px": px, "entry": entry or px, "liq": liq, "lev": lev, "upnl": 0.0}


def t_position_tracker():
    pt = core.PositionTracker(min_usd=500_000, cooldown_s=600)
    a = "0xw"
    assert pt.update(a, {"BTC": _pos(100, 50000)}, 0) == []          # first snapshot = baseline
    assert pt.update(a, {"BTC": _pos(100, 55000)}, 60) == []         # price moved, size did not
    ev = pt.update(a, {"BTC": _pos(160, 50000)}, 120)
    assert len(ev) == 1 and ev[0]["action"] == "increased" and approx(ev[0]["delta_usd"], 3_000_000)
    assert ev[0]["side"] == "long" and ev[0]["flow"] == "buy" and approx(ev[0]["new_usd"], 8_000_000)
    # inside the cooldown a further change is not reported yet ... but it accumulates
    assert pt.update(a, {"BTC": _pos(180, 50000)}, 180) == []
    ev = pt.update(a, {"BTC": _pos(200, 50000)}, 800)
    assert len(ev) == 1 and approx(ev[0]["delta_usd"], 2_000_000) and approx(ev[0]["old_usd"], 8_000_000)
    assert 600 < ev[0]["since_s"] < 700
    # small trims never fire
    assert pt.update(a, {"BTC": _pos(199, 50000)}, 2000) == []
    # reduce, flip, close, open: flips / closes / opens ignore the cooldown
    ev = pt.update(a, {"BTC": _pos(100, 50000)}, 3000)
    assert ev[0]["action"] == "reduced" and ev[0]["flow"] == "sell"
    ev = pt.update(a, {"BTC": _pos(-50, 50000)}, 3010)
    assert ev[0]["action"] == "flipped" and ev[0]["side"] == "short" and ev[0]["side_before"] == "long"
    ev = pt.update(a, {}, 3020)
    assert ev[0]["action"] == "closed" and ev[0]["side_before"] == "short" and approx(ev[0]["old_usd"], 2_500_000)
    ev = pt.update(a, {"ETH": _pos(-2000, 1500)}, 3030)
    assert ev[0]["action"] == "opened" and ev[0]["coin"] == "ETH" and ev[0]["side"] == "short"
    # a small new position is remembered so that later growth reads "increased", not "opened"
    assert pt.update(a, {"ETH": _pos(-2000, 1500), "SOL": _pos(100, 60)}, 3040) == []
    ev = pt.update(a, {"ETH": _pos(-2000, 1500), "SOL": _pos(20100, 60)}, 3050)
    assert ev[0]["action"] == "increased" and ev[0]["coin"] == "SOL"
    pt2 = core.PositionTracker(500_000, 600)
    pt2.load(json.loads(json.dumps(pt.dump())))
    assert pt2.base[a]["SOL"][0] == 20100
    pt.forget(a)
    assert a not in pt.base
    for old, new, want in ((0, 1, "opened"), (1, 0, "closed"), (1, -1, "flipped"), (1, 2, "increased"),
                           (-2, -1, "reduced"), (1, 1, None)):
        assert core.classify_change(old, new) == want


def t_parse_clearinghouse():
    r = fx_rest()["hl_clearinghouseState"]
    acct, pos = core.parse_clearinghouse(r["0x7fdafde5cfb5465924316eced2d3715494c517d1"])
    assert acct > 1e6 and len(pos) > 5
    b = pos["BTC"]
    assert b["szi"] < 0 and b["usd"] > 1e6 and b["entry"] > 0 and b["liq"] > b["px"] > 0   # a short: liq above mark
    acct, pos = core.parse_clearinghouse(r["0xa822a9ceb6d6cb5b565bd10098abcfa9cf18d748"])
    assert pos == {} and acct < 1e6                    # leaderboard #1 ($13B) has no perp position
    for bad in ({}, {"assetPositions": [None, {}, {"position": {"coin": "X"}}, {"position": {"coin": "Y", "szi": "abc"}}],
                     "marginSummary": {"accountValue": "oops"}}):
        assert core.parse_clearinghouse(bad) == (0.0, {})


def t_wallet_label():
    L = core.wallet_label
    # measured examples (2026-12-07): HFT with a tiny book and $1.3B/day
    assert L(None, 92e6, 39605e6, 844e6, gross=0.27e6, acct=0.32e6) == "mm"
    # directional whale: $100M of positions, $70M/day
    assert L(None, 39e6, 2109e6, 41e6, gross=103.8e6, acct=25.8e6) == "trader"
    # very active but holding a big book: not a market maker by the turnover rule
    assert L(None, 88.8e6, 18059e6, 540e6, gross=116e6, acct=42e6) == "trader"
    # no perp account known: fall back to leaderboard turnover
    assert L(None, 112e6, 24815e6, 547e6) == "mm"
    assert L(None, 13e9, 0.0, 0.0) == "trader"
    assert L("vault", 1e8, 0, 0, gross=5e7, acct=6e7) == "vault"
    assert L("vault", 1e8, 0, 0, forced_mm=True) == "mm"
    assert L(None, None, None, None, maker_fills=500, two_sided=0.8) == "mm"
    assert L(None, None, None, None, maker_fills=500, two_sided=0.1) == "trader"


# ------------------------------------------------------------------ core: liquidations / OI / funding

def t_burst_detector():
    bd = core.BurstDetector(60.0, CoinMap.parse("BTC:1000000 ALL:2000000", 300000), cooldown_s=300)
    t = 1000.0
    assert bd.add("BTC", "long", 400_000, t, "okx") == []
    assert bd.add("BTC", "short", 900_000, t + 1, "okx") == []       # other side does not add up
    ev = bd.add("BTC", "long", 700_000, t + 10, "bybit")
    assert len(ev) == 1 and ev[0]["coin"] == "BTC" and ev[0]["usd"] == 1_100_000 and ev[0]["n"] == 2
    assert ev[0]["venues"] == {"okx": 400000, "bybit": 700000} and ev[0]["max_usd"] == 700_000
    assert bd.add("BTC", "long", 300_000, t + 20, "okx") == []       # same burst, not doubled
    ev = bd.add("BTC", "long", 900_000, t + 30, "binance")           # 2.3M >= 2 x 1.1M -> escalation
    assert [e["coin"] for e in ev] == ["BTC", "ALL"] and ev[0]["usd"] == 2_300_000
    # after the window passes the sum starts from zero
    assert bd.add("BTC", "long", 500_000, t + 200, "okx") == []
    # an untracked coin only feeds the all-coins aggregate
    ev = bd.add("PEPE", "short", 2_500_000, t + 400, "okx", tracked=False)
    assert [e["coin"] for e in ev] == ["ALL"] and ev[0]["side"] == "short"


def t_oi_jump():
    d = core.OIJumpDetector(window_s=900, pct=3.0, min_usd=5e6, cooldown_s=1800)
    t, px = 10_000.0, 50_000.0
    for i in range(16):
        assert d.update("hl", "BTC", t + 60 * i, 10_000.0, px) is None
    assert d.update("hl", "BTC", t + 960, 10_400.0, px) is None      # first sample over the bar: wait
    e = d.update("hl", "BTC", t + 1020, 10_420.0, px * 0.99)         # confirmed by the next one
    assert e and 4.1 < e["pct"] < 4.3 and e["d_usd"] > 2e7 and -1.1 < e["px_pct"] < -0.9
    assert d.update("hl", "BTC", t + 1080, 10_430.0, px) is None     # cooldown
    # one bad API value does not fire
    d = core.OIJumpDetector(900, 3.0, 5e6, 1800)
    for i in range(16):
        d.update("okx", "ETH", t + 60 * i, 500_000.0, 1500.0)
    assert d.update("okx", "ETH", t + 960, 900_000.0, 1500.0) is None
    assert d.update("okx", "ETH", t + 1020, 500_100.0, 1500.0) is None
    assert d.update("okx", "ETH", t + 1080, 500_200.0, 1500.0) is None
    # price-only move with flat OI (in coins) is not an OI jump; garbage is ignored
    assert d.update("okx", "ETH", t + 1140, 500_200.0, 3000.0) is None
    assert d.update("okx", "ETH", t + 1200, None, 1500.0) is None and d.update("okx", "ETH", t + 1260, 0, 0) is None


def t_funding():
    assert approx(core.funding_apr(0.0001, 8), 10.95)
    assert approx(core.funding_apr(0.0000125, 1), 10.95)
    fw = core.FundingWatch(apr_thr=40, cooldown_s=8 * 3600)
    assert fw.update("okx", "BTC", 0.0001, 8, 0) is None
    e = fw.update("okx", "DOGE", -0.0006, 8, 0)
    assert e and approx(e["apr"], -65.7)
    assert fw.update("okx", "DOGE", -0.0007, 8, 3600) is None        # cooldown, not 1.5x larger
    assert fw.update("okx", "DOGE", -0.0010, 8, 7200) is not None    # escalation
    assert fw.update("okx", "DOGE", 0.0010, 8, 7300) is not None     # sign flip
    assert fw.update("hl", "X", None, 1, 0) is None


# ------------------------------------------------------------------ core: router and texts

def _ev(kind="cex_print", coin="BTC", usd=5e6, **kw):
    e = {"kind": kind, "venue": "okx", "coin": coin, "side": "buy", "usd": usd, "n": 10, "vwap": 47000.0,
         "dur_s": 0.2, "thr": 1e6}
    e.update(kw)
    return e


def t_router():
    cfg = Config.from_env({"WHALES_TG_BUSY_MULT": "1", "WHALES_TG_MAX_PER_HOUR": "4"})
    r = core.AlertRouter(cfg)
    t = 100_000.0
    assert r.submit(_ev(usd=2e6), 3e6, t) == "quiet"
    assert r.submit(_ev(usd=4e6), 3e6, t) == "queued"
    assert r.submit(_ev(usd=5e6), 3e6, t + 10) == "cooldown"              # same kind+coin, not 2x larger
    assert r.submit(_ev(usd=8e6, venue="binance"), 3e6, t + 20) == "queued"   # escalation (>= 2x), ignores cooldown
    assert r.submit(_ev(coin="ETH", usd=4e6), 3e6, t + 20) == "queued"    # other coin: own cooldown
    assert r.submit(_ev(usd=5e6, label="mm", kind="hl_position"), 2e6, t) == "mm"
    assert r.submit(_ev(usd=5e6, dup=True, kind="hl_position"), 2e6, t) == "dup"
    assert r.tick(t + 30) is None                                         # batch window (45 s) not over
    text = r.tick(t + 46)
    assert text and text.count("серия рыночных покупок") == 3 and text.endswith(core.DISCLAIMER)
    assert text.index("$8.00M") < text.index("$4.00M")                    # largest first
    assert r.tick(t + 47) is None
    # urgent: >= 3x the Telegram threshold goes out after tg_urgent_sec
    assert r.submit(_ev(coin="SOL", usd=10e6), 3e6, t + 100) == "queued"
    assert r.tick(t + 103) is None and r.tick(t + 106)
    # hourly cap: 4 messages per rolling hour, then silence; expired events are counted
    for i in range(2):
        assert r.submit(_ev(coin=f"C{i}", usd=4e6), 3e6, t + 200 + i * 100) == "queued"
        assert r.tick(t + 200 + i * 100 + 50)
    assert len(r.sent) == 4
    assert r.submit(_ev(coin="XRP", usd=4e6), 3e6, t + 500) == "queued"
    assert r.tick(t + 600) is None                                        # cap reached
    assert r.tick(t + 500 + cfg.tg_max_age_sec + 1) is None and r.dropped == 1
    assert r.submit(_ev(coin="ADA", usd=4e6), 3e6, t + 3700) == "queued"
    text = r.tick(t + 3750)                                               # an hour later the cap has freed
    assert text and "Не показано из-за лимита сообщений: 1" in text
    # more events than fit: the rest is summarised
    r = core.AlertRouter(cfg)
    for i in range(10):
        r.submit(_ev(coin=f"K{i}", usd=4e6 + i), 3e6, t)
    text = r.tick(t + 50)
    assert text.count("серия рыночных") == cfg.tg_max_items and "ещё событий: 4" in text
    # mute file / night mode
    r.muted = True
    assert r.submit(_ev(coin="Z", usd=9e9), 3e6, t) == "muted"
    cfg2 = Config.from_env({"WHALES_TG_NIGHT": "23-07", "WHALES_TG_NIGHT_MULT": "3"})
    r = core.AlertRouter(cfg2)
    night, day = 86400 * 100 + 2 * 3600, 86400 * 100 + 12 * 3600
    assert r.submit(_ev(usd=4e6), 3e6, night) == "night" and r.submit(_ev(usd=10e6), 3e6, night) == "queued"
    assert r.submit(_ev(coin="ETH", usd=4e6), 3e6, day) == "queued"
    assert core.in_night(23, "23-07") and core.in_night(3, "23-07") and not core.in_night(7, "23-07")
    assert not core.in_night(5, "garbage")


def t_router_busy():
    """Every message sent in the last hour raises the bar by tg_busy_mult: a busy market gets pickier, not louder."""
    cfg = Config.from_env({})
    assert cfg.tg_busy_mult == 1.5 and cfg.tg_max_per_hour == 6
    r = core.AlertRouter(cfg)
    t, sent = 0.0, 0
    for i in range(40):                       # a 4 M event on a new coin every minute for 40 minutes, threshold 3 M
        st = r.submit(_ev(coin=f"C{i}", usd=4e6), 3e6, t)
        if r.tick(t + 50):
            sent += 1
        t += 60
        assert st == ("queued" if i == 0 else "busy"), (i, st)      # after one message the bar is 4.5 M
    assert sent == 1
    assert r.submit(_ev(coin="BIG", usd=5e6), 3e6, t) == "queued" and r.tick(t + 50)        # >= 4.5 M passes
    assert r.submit(_ev(coin="BIG2", usd=6e6), 3e6, t + 60) == "busy"                       # bar is now 6.75 M
    assert r.submit(_ev(coin="BIG3", usd=7e6), 3e6, t + 60) == "queued"
    assert r.submit(_ev(coin="LATER", usd=4e6), 3e6, t + 3 * 3600) == "queued"              # an hour of silence resets it


def t_router_dedupe():
    cfg = Config.from_env({})
    r = core.AlertRouter(cfg)
    t = 0.0
    # liquidation burst escalating 2M -> 4M -> 9M inside one batch: only the largest line is sent;
    # the all-coins line is dropped when one coin explains it
    for usd in (2e6, 4e6, 9e6):
        r.submit({"kind": "liq_burst", "venue": "multi", "coin": "BTC", "side": "long", "usd": usd, "n": 5,
                  "max_usd": usd / 2, "venues": {"bybit": usd}, "window_s": 60}, 1e6, t)
    r.submit({"kind": "liq_burst", "venue": "multi", "coin": "ALL", "side": "long", "usd": 9.5e6, "n": 7,
              "max_usd": 4e6, "venues": {"bybit": 9.5e6}, "window_s": 60}, 1e6, t)
    text = r.tick(t + 50)
    assert text.count("Ликвидации") == 1 and "$9.00M" in text and "по всем монетам" not in text, text


def all_sample_events():
    w = {"addr": "0x7fdafde5cfb5465924316eced2d3715494c517d1", "name": "BobbyBigSize", "rank": 47, "acct": 26.9e6,
         "label": "trader"}
    return [
        {"kind": "hl_trade", "venue": "hl", "coin": "BTC", "side": "sell", "usd": 3_200_000, "sz": 67.4, "n": 117,
         "vwap": 47512.0, "dur_s": 0.4, "thr": 1_200_000, "taker": w["addr"], "wallet": w, "action": "increased",
         "after": {"side": "short", "usd": 57_700_000, "entry": 50880.0, "liq": 67330.0, "lev": 30},
         "makers_tracked": [{"addr": "0xf5d81a135f756ca16544e53c20fc20643ec3ad53", "usd": 900000, "name": None}]},
        {"kind": "hl_trade", "venue": "hl", "coin": "ETH", "side": "buy", "usd": 1_500_000, "sz": 1000.0, "n": 3,
         "vwap": 1500.0, "dur_s": 4.0, "thr": 500000, "taker": "0x00000000000000000000000000000000000000aa",
         "after": {"usd": 0}, "action": "closed"},
        {"kind": "cex_print", "venue": "okx", "coin": "ETH", "side": "sell", "usd": 2_581_171, "n": 71,
         "vwap": 1478.2, "dur_s": 0.231, "thr": 2_000_000},
        {"kind": "hl_position", "venue": "hl", "coin": "BTC", "addr": w["addr"], "wallet": w, "action": "increased",
         "side": "short", "delta_usd": 3_200_000, "new_usd": 57_700_000, "old_usd": 54_500_000, "entry": 50880.0,
         "liq": 67330.0, "lev": 30, "since_s": 240},
        {"kind": "hl_position", "venue": "hl", "coin": "SOL", "addr": w["addr"], "wallet": w, "action": "opened",
         "side": "long", "delta_usd": 2_100_000, "new_usd": 2_100_000, "old_usd": 0, "entry": 61.7, "liq": 40.1, "lev": 5},
        {"kind": "hl_position", "venue": "hl", "coin": "ZEC", "addr": w["addr"], "wallet": dict(w, label="mm"),
         "action": "closed", "side": "short", "side_before": "short", "delta_usd": 12_300_000, "new_usd": 0,
         "old_usd": 12_300_000},
        {"kind": "hl_position", "venue": "hl", "coin": "ETH", "addr": w["addr"], "wallet": w, "action": "flipped",
         "side": "long", "side_before": "short", "delta_usd": 9e6, "new_usd": 4e6, "old_usd": 5e6, "entry": 1480.0},
        {"kind": "hl_position", "venue": "hl", "coin": "ETH", "addr": w["addr"], "wallet": w, "action": "reduced",
         "side": "short", "delta_usd": 2e6, "new_usd": 15.8e6, "old_usd": 17.8e6, "entry": 1604.0, "liq": 3473.0},
        {"kind": "liq_burst", "venue": "multi", "coin": "BTC", "side": "long", "usd": 4_300_000, "n": 37,
         "max_usd": 900_000, "venues": {"okx": 1_200_000, "bybit": 3_100_000}, "window_s": 60},
        {"kind": "liq_burst", "venue": "multi", "coin": "ALL", "side": "short", "usd": 16_200_000, "n": 158,
         "max_usd": 8_430_000, "venues": {"binance": 15_500_000}, "window_s": 60},
        {"kind": "oi_jump", "venue": "hl", "coin": "SOL", "pct": 4.2, "d_usd": 18e6, "oi_usd": 440e6, "px_pct": -1.1,
         "window_s": 900},
        {"kind": "oi_jump", "venue": "bingx", "coin": "BTC", "pct": -5.0, "d_usd": -48e6, "oi_usd": 917e6,
         "px_pct": 2.0, "window_s": 900},
        {"kind": "funding_extreme", "venue": "okx", "coin": "DOGE", "rate": -0.00062, "interval_h": 8, "apr": -67.9},
        {"kind": "funding_extreme", "venue": "hl", "coin": "HYPE", "rate": 0.0001, "interval_h": 1, "apr": 87.6},
        {"kind": "service", "text": "источник okx молчит 10 мин"},
    ]


def t_render_events():
    texts = [core.render_event(e) for e in all_sample_events()]
    for tx in texts:
        assert tx and not ADVICE.search(tx), tx
    j = "\n".join(texts)
    for frag in ("один участник продал по рынку на $3.20M", "кошелёк #47 BobbyBigSize 0x7fda…17d1 (счёт $26.9M)",
                 "нарастил позицию, теперь: шорт $57.7M, вход 50 880, ликвидация 67 330, плечо 30x",
                 "встречная сторона", "закрыл позицию, теперь: позиции нет", "OKX ETH: серия рыночных продаж на $2.58M",
                 "увеличил шорт BTC на $3.20M, теперь $57.7M", "изменение за 4 мин", "открыл лонг SOL на $2.10M",
                 "закрыл шорт ZEC ($12.3M)", "[вероятно маркет-мейкер]", "перевернул позицию ETH: был шорт $5.00M, стал лонг $4.00M",
                 "сократил шорт ETH на $2.00M, осталось $15.8M", "принудительно закрыто лонгов на $4.30M за 60 с (37 шт.",
                 "Bybit $3.10M, OKX $1.20M", "Ликвидации по всем монетам: принудительно закрыто шортов на $16.2M",
                 "Открытый интерес Hyperliquid SOL: +4.2% за 15 мин (+$18.0M, теперь $440.0M), цена за это время -1.1%",
                 "Открытый интерес BingX BTC: -5.0%", "Фандинг OKX DOGE: -0.0620% за 8 ч (-68% годовых) — шорты платят лонгам",
                 "лонги платят шортам"):
        assert frag in j, frag
    assert core.fmt_usd(1234) == "$1k" and core.fmt_usd(-2.5e9) == "-$2.50B" and core.fmt_usd(None) == "н/д"
    assert core.fmt_px(47516.0) == "47 516" and core.fmt_px(0.06635) == "0.06635" and core.fmt_px(61.7) == "61.700"
    assert core.fmt_dur(0.2) == "<1 с" and core.fmt_dur(240) == "4 мин" and core.fmt_dur(7200) == "2.0 ч"


# ------------------------------------------------------------------ parsers on recorded messages

def t_parse_hl_recorded():
    rows = fx_lines("hl_ws_trades.jsonl.gz")
    trades, others = [], 0
    for o in rows:
        msg = json.loads(o["raw"])
        tr = feeds.parse_hl(msg)
        trades += tr
        others += not tr
    assert len(trades) > 1000 and others >= 5, (len(trades), others)      # subscription acks are not trades
    coins = {t[1] for t in trades}
    assert {"BTC", "ETH", "SOL", "HYPE"} <= coins
    raw = next(json.loads(o["raw"]) for o in rows if '"side":"B"' in o["raw"])
    t0 = next(t for t in raw["data"] if t["side"] == "B")
    p = feeds.parse_hl({"channel": "trades", "data": [t0]})[0]
    # users = [buyer, seller]; side B: the buyer is the taker (verified live against userFills.crossed)
    assert p[2] == "buy" and p[6] == t0["users"][0] and p[7] == t0["users"][1]
    t1 = dict(t0, side="A")
    p = feeds.parse_hl({"channel": "trades", "data": [t1]})[0]
    assert p[2] == "sell" and p[6] == t0["users"][1] and p[7] == t0["users"][0]
    for v, c, s, px, sz, ts, taker, maker, tid in trades:
        assert v == "hl" and s in ("buy", "sell") and px > 0 and sz > 0 and ts > 1.7e12 and taker.startswith("0x")
    # malformed input never raises
    for bad in (None, [], "x", {}, {"channel": "trades"}, {"channel": "trades", "data": [{}, {"coin": "BTC"}, 5,
                {"coin": "BTC", "side": "B", "px": "abc", "sz": "1", "time": 1, "users": []}]}):
        try:
            assert feeds.parse_hl(bad) == []
        except AttributeError:
            raise AssertionError(f"parse_hl raised on {bad!r}")


def okx_ctvals_fixture():
    out = {}
    for i in fx_rest()["okx_instruments"]["data"]:
        out[i["instId"]] = (float(i["ctVal"]) * float(i.get("ctMult") or 1), i["ctType"])
    return out


def t_parse_okx_recorded():
    cv = okx_ctvals_fixture()
    assert cv["BTC-USDT-SWAP"] == (0.01, "linear") and cv["BTC-USD-SWAP"] == (100.0, "inverse")
    trades, n_msg = [], 0
    for o in fx_lines("okx_ws_trades.jsonl.gz"):
        if o["raw"] == "pong":
            continue
        tr, lq = feeds.parse_okx(json.loads(o["raw"]), cv)
        trades += tr
        n_msg += 1
    assert len(trades) > 1000 and n_msg > 1000
    btc = [t for t in trades if t[1] == "BTC"]
    assert btc and all(40_000 < t[3] < 60_000 and 0 < t[4] < 500 for t in btc)       # px, size in BTC (not contracts)
    assert {t[2] for t in trades} == {"buy", "sell"}
    # liquidations: OKX publishes part of them hours after the fact
    liqs, lags = [], []
    for o in fx_lines("okx_ws_liquidations.jsonl.gz"):
        tr, lq = feeds.parse_okx(json.loads(o["raw"]), cv)
        for x in lq:
            liqs.append(x)
            lags.append(o["recv"] - x[5] / 1000.0)
    assert liqs and all(x[2] in ("long", "short") and x[4] > 0 for x in liqs)
    late = sum(1 for g in lags if g > 120)
    assert late >= 1 and min(lags) < 30, (late, min(lags))
    # inverse contract: USD = contracts x ctVal
    msg = {"arg": {"channel": "liquidation-orders"}, "data": [{"instId": "BTC-USD-SWAP", "details": [
        {"bkPx": "47000", "sz": "50", "posSide": "long", "side": "sell", "ts": "1796619692830"}]}]}
    assert feeds.parse_okx(msg, cv)[1][0][2:5] == ("long", 47000.0, 5000.0)
    msg["data"][0]["details"][0]["posSide"] = "net"
    assert feeds.parse_okx(msg, cv)[1][0][2] == "long"                               # order side sell closes a long
    for bad in (None, {}, {"data": None}, {"arg": {"channel": "trades"}, "data": [{"instId": "BTC-USDT-SWAP"}, 7]},
                {"arg": {"channel": "liquidation-orders"}, "data": [{"instId": "BTC-USDT-SWAP", "details": [{}]}]},
                {"event": "error", "msg": "x"}):
        try:
            assert feeds.parse_okx(bad, cv) == ([], [])
        except (AttributeError, TypeError):
            raise AssertionError(f"parse_okx raised on {bad!r}")


def t_parse_binance_recorded():
    trades, liqs = [], []
    for o in fx_lines("binance_ws.jsonl.gz"):
        tr, lq = feeds.parse_binance(json.loads(o["raw"]))
        trades += tr
        liqs += lq
    assert len(trades) > 1000 and len(liqs) >= 10
    assert {t[1] for t in trades} == {"BTC", "ETH", "SOL"} and {t[2] for t in trades} == {"buy", "sell"}
    raw = json.loads(next(o["raw"] for o in fx_lines("binance_ws.jsonl.gz") if "aggTrade" in o["raw"]))
    t = feeds.parse_binance(raw)[0][0]
    assert t[2] == ("sell" if raw["data"]["m"] else "buy")          # m: the buyer is the maker -> aggressor sold
    eth = next(x for x in liqs if x[1] == "ETH")
    # recorded: ETHUSDT forceOrder S=SELL at ap 1486.86 while the market traded 1486.86 -> a long was closed
    assert eth[2] == "long" and approx(eth[4], 1486.86 * 0.992, 1e-3)
    # COIN-M contracts ride on the same all-market stream (st = 2): qty is in contracts of 100 USD (BTC) / 10 USD.
    # Synthetic message (none in the recording), built from the documented payload.
    cm = {"stream": "!forceOrder@arr", "data": {"e": "forceOrder", "E": 1, "o": {
        "s": "BTCUSD_PERP", "S": "BUY", "q": "30", "p": "47000", "ap": "47010", "z": "30", "T": 1796620801107, "st": 2}}}
    assert feeds.parse_binance(cm)[1] == [("binance", "BTC", "short", 47010.0, 3000.0, 1796620801107)]
    cm["data"]["o"].update(s="ETHUSD_PERP", st=2)
    assert feeds.parse_binance(cm)[1][0][1:5] == ("ETH", "short", 47010.0, 300.0)
    assert feeds.parse_binance({"data": {"e": "forceOrder", "o": {}}}) == ([], [])
    assert feeds.parse_binance(None) == ([], []) and feeds.parse_binance({"result": None, "id": 1}) == ([], [])


def t_parse_bybit_recorded():
    trades, liqs = [], []
    for o in fx_lines("bybit_ws.jsonl.gz"):
        tr, lq = feeds.parse_bybit(json.loads(o["raw"]))
        trades += tr
        liqs += lq
    assert len(trades) > 500 and len(liqs) >= 1
    assert {t[1] for t in trades} <= {"BTC", "ETH", "SOL"} and {t[2] for t in trades} == {"buy", "sell"}
    # recorded: allLiquidation ETHUSDT S=Buy, bankruptcy price 1483.50 while trades printed 1487.4 ->
    # the bankruptcy price is BELOW the market, so the liquidated position was a LONG (as the Bybit docs say)
    assert liqs[0][:4] == ("bybit", "ETH", "long", 1483.5)
    assert feeds.parse_bybit({"topic": "publicTrade.BTCUSDT", "data": [{"BT": True, "s": "BTCUSDT", "S": "Buy",
                                                                       "p": "1", "v": "1", "T": 1}]}) == ([], [])
    for bad in (None, {}, {"topic": "publicTrade.X", "data": "oops"}, {"op": "pong"},
                {"topic": "allLiquidation.X", "data": [{}]}):
        assert feeds.parse_bybit(bad) == ([], [])


def t_subscriptions():
    assert json.loads(feeds.hl_subscriptions(["BTC"])[0]) == {"method": "subscribe", "subscription": {"type": "trades", "coin": "BTC"}}
    a = json.loads(feeds.okx_subscriptions(["BTC", "ETH"])[0])["args"]
    assert {"channel": "trades", "instId": "ETH-USDT-SWAP"} in a and {"channel": "liquidation-orders", "instType": "SWAP"} in a
    assert feeds.binance_url(["BTC", "ETH"]) == ("wss://fstream.binance.com/market/stream?streams="
                                                  "btcusdt@aggTrade/ethusdt@aggTrade/!forceOrder@arr")
    b = [json.loads(x) for x in feeds.bybit_subscriptions(["BTC", "ETH", "SOL", "XRP", "DOGE", "BNB"])]
    assert all(len(x["args"]) <= 10 for x in b) and sum(len(x["args"]) for x in b) == 12


def t_leaderboard_stream():
    with gzip.open(os.path.join(FX, "hl_leaderboard_sample.json.gz"), "rb") as f:
        raw = f.read()
    ref = json.loads(raw)["leaderboardRows"]
    rows = list(hl.iter_leaderboard_rows(io.BytesIO(raw), chunk=37))      # tiny chunks: rows split everywhere
    assert rows == ref and len(rows) >= 100
    assert list(hl.iter_leaderboard_rows(io.BytesIO(b'{"x":1}'))) == []
    assert list(hl.iter_leaderboard_rows(io.BytesIO(b'{"leaderboardRows":[{"a":1},{"b":'))) == [{"a": 1}]
    lb = hl.fetch_leaderboard(top_n=20, fp=io.BytesIO(raw))
    assert lb["rows"] == len(ref) and len(lb["top"]) == 20 and lb["top"][0]["rank"] == 1
    avs = [s["av"] for s in lb["top"]]
    assert avs == sorted(avs, reverse=True)
    assert all(s["month_vlm"] > 0 for s in lb["top_active"]) and len(lb["top_active"]) <= 20
    # the finding behind top_active: most of the largest accounts did not trade perps at all in 30 days
    assert sum(1 for s in lb["top"] if s["month_vlm"] == 0) >= 10
    assert "0x7fdafde5cfb5465924316eced2d3715494c517d1" in lb["known"]


def t_rest_parsers():
    r = fx_rest()
    real = hl.http_json

    def fake(url, payload=None, timeout=20):
        if payload and payload.get("type") == "metaAndAssetCtxs":
            return r["hl_metaAndAssetCtxs"]
        if "instruments" in url:
            return r["okx_instruments"]
        if "open-interest" in url:
            return r["okx_open_interest"]
        if "funding-rate" in url:
            return r["okx_funding_rate_any"]
        if "premiumIndex" in url:
            return r["bingx_premiumIndex"]
        if "openInterest" in url:
            return r["bingx_openInterest_BTC"] if "BTC-USDT" in url else {"code": 0, "data": {}}
        raise AssertionError(url)
    hl.http_json = fake
    try:
        cv = feeds.okx_ctvals()
        assert cv["DOGE-USDT-SWAP"] == (1000.0, "linear")
        m = feeds.okx_market(["BTC", "ETH", "NOPE"])
        assert m["BTC"]["oi_coins"] > 1000 and 40_000 < m["BTC"]["px"] < 60_000 and m["BTC"]["interval_h"] == 8.0
        assert abs(m["BTC"]["rate"]) < 0.01 and m["NOPE"] == {}
        b = feeds.bingx_market(["BTC", "ETH"])
        assert b["BTC"]["oi_coins"] > 1000 and b["BTC"]["interval_h"] == 8 and "oi_coins" not in b["ETH"]
        h = feeds.hl_market(["BTC", "ETH", "NOPE"])
        assert h["BTC"]["oi_coins"] > 1000 and h["BTC"]["interval_h"] == 1.0 and h["NOPE"] == {}
    finally:
        hl.http_json = real


# ------------------------------------------------------------------ websocket loop against a local server

def t_ws_reconnect():
    """Garbage frames, a dropped connection and a silent server: the loop survives, reconnects and stops cleanly."""
    import websockets

    async def run():
        conns = []

        async def handler(ws, *_):
            conns.append(1)
            n = len(conns)
            await ws.recv()                                  # the subscription
            if n == 1:
                await ws.send("not json at all")
                await ws.send(json.dumps({"k": 1}))
                await ws.send(b"\xff\xfe")
                await ws.close()                             # server drops us
            elif n == 2:
                await ws.send(json.dumps({"k": 2}))
                await ws.wait_closed()                       # then goes silent -> stale watchdog
            else:
                try:
                    while True:
                        await ws.send(json.dumps({"k": 3}))
                        await asyncio.sleep(0.05)
                except websockets.exceptions.ConnectionClosed:
                    pass
        server = await websockets.serve(handler, "127.0.0.1", 0)
        port = server.sockets[0].getsockname()[1]
        src, got, stop, logs = feeds.Source("t"), [], asyncio.Event(), []

        def handle(raw):
            got.append(json.loads(raw)["k"])                 # raises on garbage: must be contained
        task = asyncio.ensure_future(feeds.ws_forever(src, f"ws://127.0.0.1:{port}", lambda: ["sub"], handle, stop,
                                                      ping="ping", ping_every=0.2, stale_after=1.5,
                                                      max_backoff=0.3, log=logs.append))
        t0 = time.time()
        while 3 not in got and time.time() - t0 < 20:
            await asyncio.sleep(0.05)
        connected = src.connected
        stop.set()
        await asyncio.wait_for(task, 10)
        server.close()
        await server.wait_closed()
        return src, got, logs, connected
    src, got, logs, connected = asyncio.run(run())
    assert 1 in got and 2 in got and 3 in got, got
    assert src.bad == 2 and src.reconnects >= 2 and src.errors >= 1 and connected and not src.connected
    assert any("bad message" in x for x in logs) and any("no data" in x for x in logs), logs


# ------------------------------------------------------------------ monitor: replay of recorded streams

def t_monitor_replay():
    """Recorded Hyperliquid + OKX + Binance + Bybit messages through the real pipeline, Telegram collected."""
    rest = fx_rest()
    whale = "0x7fdafde5cfb5465924316eced2d3715494c517d1"

    async def run(tmp):
        cfg = smoke_config(test_cfg(tmp))
        cfg.venues = []
        cfg.tg_max_per_hour = 1000
        sender = Collect()
        now = [0.0]
        mon = Monitor(cfg, sender, clock=lambda: now[0])
        mon.okx_ctvals = okx_ctvals_fixture()
        calls = []

        async def fake_call(kind, addr, timeout=15.0):
            calls.append((kind, addr))
            return rest["hl_clearinghouseState"][whale]
        mon.hl_call = fake_call
        streams = [(o["recv"], mon._handle_hl, o["raw"]) for o in fx_lines("hl_ws_trades.jsonl.gz")]
        streams += [(o["recv"], mon._handle_okx, o["raw"]) for o in fx_lines("okx_ws_trades.jsonl.gz")]
        streams += [(o["recv"], mon._handle_okx, o["raw"]) for o in fx_lines("okx_ws_liquidations.jsonl.gz")]
        streams += [(o["recv"], mon._handle_binance, o["raw"]) for o in fx_lines("binance_ws.jsonl.gz")]
        streams += [(o["recv"], mon._handle_bybit, o["raw"]) for o in fx_lines("bybit_ws.jsonl.gz")]
        streams.sort(key=lambda x: x[0])
        texts = []
        last_tick = 0.0
        for recv, fn, raw in streams:
            now[0] = recv
            fn(raw)
            if recv - last_tick > 0.25:
                last_tick = recv
                mon.flush_clusters()
                await asyncio.sleep(0)
                t = mon.router.tick(recv)
                if t:
                    texts.append(t)
        now[0] += 60
        mon.flush_clusters(force=True)
        for _ in range(5):
            await asyncio.sleep(0)
        mon.flush_liq_minutes(force=True)
        t = mon.router.tick(now[0] + 100)
        if t:
            texts.append(t)
        mon.save_state()
        return mon, texts, calls

    with tempfile.TemporaryDirectory() as tmp:
        mon, texts, calls = asyncio.run(run(tmp))
        c = mon.counters
        assert c["trades"] > 5000 and c["clusters"] > 500, dict(c)
        assert c["ev_hl_trade"] >= 3 and c["ev_cex_print"] >= 3, dict(c)
        assert c["liqs_late"] >= 1 and c["liqs"] >= 5, dict(c)
        files = sorted(os.listdir(mon.out))
        evf = [f for f in files if f.startswith("events_")]
        assert evf and any(f.startswith("liq_1m_") for f in files) and "thresholds.json" in files, files
        evs = []
        for f in evf:
            with open(os.path.join(mon.out, f), encoding="utf-8") as fh:
                evs += [json.loads(line) for line in fh]              # every line is valid JSON
        kinds = {e["kind"] for e in evs}
        assert {"hl_trade", "cex_print"} <= kinds, kinds
        for e in evs:
            assert e["v"] == 1 and e["tg"] in ("queued", "quiet", "busy", "cooldown", "mm", "dup", "night", "muted") \
                and e["ts"].endswith("Z") and e["usd"] > 0 and e["coin"] and e["venue"], e
        venues = {e["venue"] for e in evs if e["kind"] == "cex_print"}
        assert {"okx", "binance", "bybit"} <= venues, venues
        ht = [e for e in evs if e["kind"] == "hl_trade"]
        assert all(e["taker"].startswith("0x") and e["usd"] >= e["thr"] for e in ht)
        enriched = [e for e in ht if e.get("after")]
        assert enriched and calls and enriched[0]["wallet"]["acct"] > 1e6 and enriched[0]["after"]["usd"] > 0
        # the largest recorded Hyperliquid cluster: one address sold ~$1.6M of BTC in 117 fills
        big = max(ht, key=lambda e: e["usd"])
        assert big["coin"] == "BTC" and big["side"] == "sell" and 1.5e6 < big["usd"] < 1.7e6 and big["n"] >= 100, big
        assert big["taker"] == "0x4a84f5a6e336b4f90c417c981d88c04fbeefa262"
        # and the largest OKX cluster: ETH sells of ~$2.6M (cut into <= 3 s pieces)
        okx_eth = max((e for e in evs if e["kind"] == "cex_print" and e["venue"] == "okx" and e["coin"] == "ETH"),
                      key=lambda e: e["usd"])
        assert okx_eth["side"] == "sell" and okx_eth["usd"] > 2.0e6, okx_eth
        assert texts and all(t.endswith(core.DISCLAIMER) for t in texts)
        joined = "\n".join(texts)
        assert "один участник" in joined and "серия рыночных" in joined and not ADVICE.search(joined)
        # late OKX liquidations went to the statistics file flagged late=1 and never formed a burst
        with open(os.path.join(mon.out, [f for f in files if f.startswith("liq_1m_")][0])) as fh:
            rows = list(csv.DictReader(fh))
        assert any(r["late"] == "1" for r in rows) and all(float(r["usd"]) >= 0 for r in rows)
        # replaying the same messages again changes nothing: trade ids / liquidations are de-duplicated
        n_tr, n_liq = c["trades"], c["liqs"] + c["liqs_late"]
        o = fx_lines("hl_ws_trades.jsonl.gz")[20]
        mon.clock = lambda: o["recv"]
        mon._handle_hl(o["raw"])
        o = fx_lines("okx_ws_liquidations.jsonl.gz")[0]
        mon._handle_okx(o["raw"])
        assert c["trades"] == n_tr and c["liqs"] + c["liqs_late"] == n_liq
        # restart: thresholds and baselines come back from disk
        mon2 = Monitor(test_cfg(tmp, venues=[]), Collect())
        assert mon2.thr.rq and set(mon2.thr.rq) == set(mon.thr.rq)


def t_monitor_positions():
    rest = fx_rest()
    addr = "0x7fdafde5cfb5465924316eced2d3715494c517d1"
    st0 = rest["hl_clearinghouseState"][addr]

    def changed(mult_btc=1.0, drop=None, add=None):
        st = json.loads(json.dumps(st0))
        for ap in st["assetPositions"]:
            p = ap["position"]
            if p["coin"] == "BTC":
                p["szi"] = str(float(p["szi"]) * mult_btc)
                p["positionValue"] = str(float(p["positionValue"]) * mult_btc)
        if drop:
            st["assetPositions"] = [ap for ap in st["assetPositions"] if ap["position"]["coin"] != drop]
        if add:
            st["assetPositions"].append({"type": "oneWay", "position": add})
        return st

    async def run(tmp):
        cfg = test_cfg(tmp, venues=[])
        t = [1000.0]
        sender = Collect()
        mon = Monitor(cfg, sender, clock=lambda: t[0])
        w = mon.wallets[addr] = mon._new_wallet(addr, "top", "BobbyBigSize", rank=47, lb_av=39.2e6, month_vlm=2109e6)
        mm = "0x" + "1" * 40
        wm = mon.wallets[mm] = mon._new_wallet(mm, "top", None, rank=5, lb_av=1e6, month_vlm=150e9)

        def snap(wal, st):
            acct, pos = core.parse_clearinghouse(st)
            mon._apply_snapshot(wal, acct, pos, t[0])
        snap(w, st0)
        snap(wm, st0)
        assert mon.counters["ev_hl_position"] == 0 and w["label"] == "trader" and wm["label"] == "mm"
        t[0] += 60
        snap(w, changed(1.15))            # short grows 15% (~$8.7M): sent
        snap(wm, changed(1.15))           # same change by a "likely market maker": logged, not sent
        t[0] += 60
        snap(w, changed(1.15, drop="ZEC"))                     # closes ZEC
        first = mon.router.tick(t[0] + 50)
        t[0] += 700
        snap(w, changed(1.17, drop="ZEC"))                     # +1.7% of the position, ~$1.2M: logged only (too small relatively)
        t[0] += 700
        snap(w, changed(1.17, drop="ZEC", add={"coin": "NEWCOIN", "szi": "30000000", "positionValue": "3000000",
                                               "entryPx": "0.1", "liquidationPx": None, "leverage": {"value": 5}}))
        text = first + "\n" + mon.router.tick(t[0] + 100)
        return mon, text
    with tempfile.TemporaryDirectory() as tmp:
        mon, text = asyncio.run(run(tmp))
        with open(os.path.join(mon.out, sorted(f for f in os.listdir(mon.out) if f.startswith("events_"))[0])) as fh:
            evs = [json.loads(x) for x in fh]
        by = {}
        for e in evs:
            by.setdefault((e["addr"][:6], e["coin"], e["action"]), e)        # first event per key
        e = by[("0x7fda", "BTC", "increased")]
        assert e["tg"] == "queued" and e["side"] == "short" and 8e6 < e["usd"] < 9.5e6 and e["wallet"]["rank"] == 47
        assert by[("0x1111", "BTC", "increased")]["tg"] == "mm"
        assert by[("0x7fda", "ZEC", "closed")]["tg"] == "queued"
        small = [x for x in evs if x["addr"].startswith("0x7fda") and x["coin"] == "BTC" and x["usd"] < 2e6]
        assert small and small[0]["tg"] == "quiet" and small[0]["rel"] < 0.1
        assert by[("0x7fda", "NEWCOIN", "opened")]["tg"] == "queued"
        assert "кошелёк #47 BobbyBigSize" in text and "увеличил шорт BTC" in text and "закрыл шорт ZEC" in text
        assert "открыл лонг NEWCOIN на $3.00M" in text and "маркет-мейкер" not in text and not ADVICE.search(text)


def t_wallet_registry():
    """Tracked set = logger's list (tolerant to extra fields) + active top + .env extras + discovered wallets."""
    with gzip.open(os.path.join(FX, "hl_leaderboard_sample.json.gz"), "rb") as f:
        lb = hl.fetch_leaderboard(top_n=15, fp=io.BytesIO(f.read()))
    extra, ignored = "0x" + "e" * 40, lb["top_active"][0]["addr"]
    with tempfile.TemporaryDirectory() as tmp:
        os.makedirs(os.path.join(tmp, "hl"))
        with open(os.path.join(tmp, "hl", "leaderboard_top.json"), "w") as f:
            json.dump([{"address": lb["top"][0]["addr"].upper().replace("0X", "0x"), "account_value": 1.3e10, "name": None,
                        "perp_value": 7260.1, "new_field": [1, 2]},
                       {"address": "0x" + "c" * 40, "account_value": "12345.6", "name": "FromLogger"},
                       {"address": "not-an-address"}, "garbage", {"ethAddress": "0x" + "d" * 40}], f)
        top = hl.load_logger_top(tmp)
        assert [t["addr"] for t in top] == [lb["top"][0]["addr"], "0x" + "c" * 40, "0x" + "d" * 40] and top[1]["av"] == 12345.6
        assert hl.load_logger_top(os.path.join(tmp, "nope")) == []
        # logger v2 meta file (optional): roles, HLP family and its extended list are reused
        assert hl.load_logger_meta(tmp) == {"roles": {}, "hlp": set(), "ext": []}
        os.makedirs(os.path.join(tmp, "hl", "meta"))
        vault, child, ext = "0x" + "a1" * 20, "0x" + "b2" * 20, "0x" + "c3" * 20
        with open(os.path.join(tmp, "hl", "meta", "leaderboard_2026-12-07.json"), "w") as f:
            json.dump({"ts": "x", "v": 2, "hlp_family": [child.upper().replace("0X", "0x")], "wallets": [
                {"address": vault, "sel": "av", "role": "vault", "flags": ["vault"], "account_value": 5e7},
                {"address": ext, "sel": "ext", "role": "user", "flags": [], "account_value": 2e7, "name": "Ext"},
                {"address": child, "sel": "ext", "role": None, "flags": ["vault", "mm_turnover"]}, "junk", {"address": 5}],
                "future_key": 1}, f)
        with open(os.path.join(tmp, "hl", "meta", "leaderboard_2026-12-06.json"), "w") as f:
            f.write("{broken")
        meta = hl.load_logger_meta(tmp)
        assert meta["roles"] == {vault: "vault", ext: "user", child: "vault"} and meta["hlp"] == {child}
        assert [e["addr"] for e in meta["ext"]] == [ext, child]

        async def run():
            cfg = test_cfg(tmp, venues=[], extra_addrs={extra: "MyFund"}, ignore_addrs={ignored: None})
            mon = Monitor(cfg, Collect())
            mon.known = lb["known"]
            found = "0x" + "f" * 40
            mon.wallets[found] = mon._new_wallet(found, "found", "Discovered")
            mon.wallets[found]["last_big"] = mon.clock()
            mon.pos.base["0x" + "9" * 40] = {"BTC": [1.0, 0.0, 1.0]}          # stale baseline of a dropped wallet
            mon.roles.update(meta["roles"])
            mon.hlp_family = meta["hlp"]
            mon.set_wallets(lb, top, meta["ext"])
            return mon, found
        mon, found = asyncio.run(run())
        w = mon.wallets
        assert w[ext]["name"] == "Ext" and w[ext]["src"] == "active" and w[ext]["label"] == "trader"
        assert w[child]["label"] == "mm" and w[child]["role"] == "vault"          # HLP child vault: market maker by design
        assert w["0x" + "c" * 40]["name"] == "FromLogger" and w["0x" + "c" * 40]["src"] == "top" and w["0x" + "c" * 40]["rank"] == 2
        assert w[extra]["name"] == "MyFund" and w[extra]["src"] == "extra" and found in w and ignored not in w
        assert sum(1 for x in w.values() if x["src"] == "active") >= 10 and "0x" + "9" * 40 not in mon.pos.base
        assert all(x["label"] in ("trader", "mm", "vault") for x in w.values())
        assert any(x["label"] == "mm" for x in w.values())                  # HFT accounts of the real leaderboard


def t_whale_aggregate():
    """hl_agg_*.csv: discovered wallets are left out, labels stay fixed between daily refreshes, and `rev` changes
    exactly when the set of directional wallets changes (so the digest never compares different groups)."""
    async def run(tmp):
        t = [1000.0]
        mon = Monitor(test_cfg(tmp, venues=[]), Collect(), clock=lambda: t[0])
        A, B, F = "0x" + "a" * 40, "0x" + "b" * 40, "0x" + "f" * 40
        wa = mon.wallets[A] = mon._new_wallet(A, "top", "Whale", lb_av=5e7, month_vlm=1e8)
        wb = mon.wallets[B] = mon._new_wallet(B, "active", "HFT", lb_av=1e6, month_vlm=9e10)
        wf = mon.wallets[F] = mon._new_wallet(F, "found")
        mon._apply_snapshot(wa, 3e7, {"BTC": _pos(-1000, 50000)}, t[0])
        mon._apply_snapshot(wb, 1e6, {"BTC": _pos(10, 50000), "ETH": _pos(-100, 1500)}, t[0])
        mon._apply_snapshot(wf, 2e6, {"BTC": _pos(500, 50000)}, t[0])
        assert (wa["label"], wb["label"], wf["label"]) == ("trader", "mm", "trader")
        mon.append_whale_agg()
        rev1 = mon.agg_rev
        # the whale goes flat: turnover / book is now huge, but the label was fixed at the first snapshot
        t[0] += 900
        mon._apply_snapshot(wa, 3e6, {"BTC": _pos(-400, 51000)}, t[0])
        assert wa["label"] == "trader"
        mon.append_whale_agg()
        assert mon.agg_rev == rev1
        # daily refresh re-evaluates labels: if the split changes, rev moves on
        t[0] += 900
        wb["month_vlm"] = 1e6
        wb["label_fixed"] = False
        mon._apply_snapshot(wb, 1e6, {"BTC": _pos(10, 51000)}, t[0])
        assert wb["label"] == "trader"
        mon.append_whale_agg()
        mon.save_state()
        return mon, rev1
    with tempfile.TemporaryDirectory() as tmp:
        mon, rev1 = asyncio.run(run(tmp))
        with open(os.path.join(mon.out, [f for f in os.listdir(mon.out) if f.startswith("hl_agg_")][0])) as fh:
            rows = list(csv.DictReader(fh))
        btc = [r for r in rows if r["coin"] == "BTC" and r["grp"] == "dir"]
        assert [float(r["net_coins"]) for r in btc] == [-1000.0, -400.0, -390.0]          # found wallet (+500) never counted
        assert [float(r["px"]) for r in btc] == [50000.0, 51000.0, 51000.0]
        assert [int(r["rev"]) for r in btc] == [rev1, rev1, rev1 + 1]
        allg = [r for r in rows if r["coin"] == "BTC" and r["grp"] == "all"]
        assert float(allg[0]["net_coins"]) == -990.0 and float(allg[0]["net_usd"]) == -990 * 50000
        mon2 = Monitor(test_cfg(tmp, venues=[]), Collect())
        assert mon2.agg_rev == mon.agg_rev and mon2.agg_sig == mon.agg_sig              # survives a restart


def t_leaderboard_refresh():
    """Fresh cache -> no download; stale cache -> download; download fails -> keep the previous list, retry in 10 min."""
    with gzip.open(os.path.join(FX, "hl_leaderboard_sample.json.gz"), "rb") as f:
        lb = hl.fetch_leaderboard(top_n=10, fp=io.BytesIO(f.read()))
    real = hl.fetch_leaderboard

    async def run(tmp, age, fail):
        os.makedirs(os.path.join(tmp, "whales"), exist_ok=True)
        with open(os.path.join(tmp, "whales", "leaderboard.json"), "w") as f:
            json.dump(dict(lb, ts=time.time() - age), f)
        calls = []

        def fake(top_n):
            calls.append(top_n)
            if fail:
                raise OSError("down")
            return dict(lb, ts=time.time())
        hl.fetch_leaderboard = fake
        mon = Monitor(test_cfg(tmp, venues=[]), Collect())
        await mon.refresh_leaderboard()
        return len(calls), len(mon.wallets), time.time() - mon.lb_ts
    try:
        for age, fail, want_calls, lo, hi in ((100, False, 0, 99, 110), (90000, False, 1, 0, 5), (90000, True, 1, 85790, 85810)):
            with tempfile.TemporaryDirectory() as tmp:
                calls, n, lb_age = asyncio.run(run(tmp, age, fail))
                assert calls == want_calls and n == 20 and lo <= lb_age <= hi, (age, fail, calls, n, lb_age)
    finally:
        hl.fetch_leaderboard = real


def t_monitor_market_events():
    async def run(tmp):
        t = [50_000.0]
        cfg = test_cfg(tmp, venues=[])
        mon = Monitor(cfg, Collect(), clock=lambda: t[0])
        for i in range(18):
            mon.on_market("hl", {"SOL": {"px": 60.0, "oi_coins": 4_000_000.0, "rate": 0.0000125, "interval_h": 1.0}}, t[0])
            t[0] += 60
        for i in range(3):
            mon.on_market("hl", {"SOL": {"px": 59.0, "oi_coins": 4_300_000.0 + i, "rate": 0.00012, "interval_h": 1.0},
                                 "BTC": {}}, t[0])
            t[0] += 60
        return mon
    with tempfile.TemporaryDirectory() as tmp:
        mon = asyncio.run(run(tmp))
        assert mon.counters["ev_oi_jump"] == 1 and mon.counters["ev_funding_extreme"] == 1, dict(mon.counters)
        assert mon.market["hl:SOL"]["oi_usd"] > 2.5e8 and approx(mon.market["hl:SOL"]["apr"], 105.12)
        mon.append_market_hist()
        assert any(f.startswith("market_") and f.endswith(".csv") for f in os.listdir(mon.out))


def t_liq_csv_tail():
    """Alternative liquidation source: the CSV of loggers/liq_logger.py, v1 and v2 formats."""
    from datetime import datetime, timezone
    with tempfile.TemporaryDirectory() as tmp:
        now = 1796620000.0
        day = f"{datetime.fromtimestamp(now, timezone.utc):%Y-%m-%d}"
        path = os.path.join(tmp, f"liq_{day}.csv")
        with open(path, "w") as f:                               # a day file started by the v1 logger
            f.write("recv_ts,exchange,symbol,side_liquidated,price,qty,usd\n")
            f.write("2026-12-07T05:00:00.000+00:00,okx,BTC-USDT-SWAP,long,47000,10,\n")
        tail = LiqCsvTail(tmp, okx_ctvals_fixture())
        assert tail.poll(now) == []                              # rows that existed before start are skipped
        with open(path, "a") as f:
            f.write("2026-12-07T05:06:40.000+00:00,okx,BTC-USDT-SWAP,short,47000,10,\n")
            f.write("2026-12-07T05:06:41.000+00:00,bybit,ETHUSDT,short,1500,2,3000.0\n")   # v1 Bybit: side inverted
            f.write("2026-12-07T05:06:42.000+00:00,binance,SOLUSDT,short,60,100,6000\n")
            f.write("broken,row\n")
            f.write("2026-12-07T05:06:43.000+00:00,okx,UNKNOWN-USDT-SWAP,long,1,1,\n")
            f.write("2026-12-07T05:06:44.000+00:00,okx,ETH-USDT-SWAP,long,1500")        # incomplete line
        got = tail.poll(now)
        assert [(g[0], g[1], g[2], g[4]) for g in got] == [("okx", "BTC", "short", 4700.0), ("bybit", "ETH", "long", 3000.0),
                                                           ("binance", "SOL", "short", 6000.0)], got
        assert got[0][5] == 1796620000000
        with open(path, "a") as f:
            f.write(",1,\n")
        assert len(tail.poll(now)) == 1
        # the v2 logger appears mid-day: it writes liq_<day>_v2.csv with three more columns (and correct sides)
        with open(os.path.join(tmp, f"liq_{day}_v2.csv"), "w") as f:
            f.write("recv_ts,exchange,symbol,side_liquidated,price,qty,usd,event_ts,qty_coin,v\n")
            f.write("2026-12-07T05:10:00.000+00:00,bybit,ETHUSDT,long,1500,2,3000.0,2026-12-07T05:09:59.500+00:00,2,2\n")
            f.write("2026-12-07T05:10:01.000+00:00,okx,BTC-USDT-SWAP,long,47000,10,4700.0,2026-12-06T15:00:00.000+00:00,0.1,2\n")
        got = tail.poll(now)
        assert [(g[0], g[2], g[4], g[5]) for g in got] == [("bybit", "long", 3000.0, 1796620199500),
                                                           ("okx", "long", 4700.0, 1796569200000)], got
        # next day: a pure v2 file with an unknown extra column
        with open(os.path.join(tmp, f"liq_{datetime.fromtimestamp(now + 86400, timezone.utc):%Y-%m-%d}.csv"), "w") as f:
            f.write("recv_ts,exchange,symbol,side_liquidated,price,qty,usd,event_ts,qty_coin,v,extra\n")
            f.write("2026-12-08T05:06:41.000+00:00,bybit,ETHUSDT,long,1500,2,3000.0,1796706401000,2,2,zzz\n")
        got = tail.poll(now + 86400)
        assert got == [("bybit", "ETH", "long", 1500.0, 3000.0, 1796706401000)], got
        assert len(tail.files) == 1                              # yesterday's files are forgotten
        # the digest falls back to these files when the monitor has no liquidation statistics of its own
        os.makedirs(os.path.join(tmp, "st", "liq"))
        for name in os.listdir(tmp):
            if name.startswith("liq_"):
                os.replace(os.path.join(tmp, name), os.path.join(tmp, "st", "liq", name))
        lq = digest.load_liquidations(os.path.join(tmp, "st"), now + 600, 24)
        assert lq["source"] == "logger" and lq["by_coin"]["ETH"] == [6000.0, 0.0], lq      # v1 Bybit row flipped to long
        assert lq["by_coin"]["SOL"] == [0.0, 6000.0] and lq["by_coin"]["BTC"][0] == 4700.0


def t_graceful_shutdown():
    async def run(tmp):
        mon = Monitor(test_cfg(tmp, venues=[], heartbeat_sec=0.2), Collect())
        mon.router.submit(_ev(usd=9e9), 3e6, mon.clock())
        await mon.run(duration=0.7)
        return mon
    with tempfile.TemporaryDirectory() as tmp:
        mon = asyncio.run(run(tmp))
        hb = json.load(open(os.path.join(mon.out, "heartbeat.json")))
        assert hb["stopped"] is True and hb["uptime_s"] >= 0 and hb["telegram"]["mode"] == "stub"
        with open(os.path.join(mon.out, sorted(f for f in os.listdir(mon.out) if f.startswith("events_"))[0])) as fh:
            evs = [json.loads(x) for x in fh]
        assert [e["what"] for e in evs if e["kind"] == "service"] == ["start", "stop"]
        assert mon.sender.sent == 1                       # the queued alert was flushed on the way out
        assert os.path.exists(os.path.join(mon.out, "wallets.json"))


def t_weight_budget():
    async def run():
        b = WeightBudget(600)
        t0 = time.monotonic()
        for _ in range(30):
            await b.take(2)                               # burst allowance: 60 tokens
        fast = time.monotonic() - t0
        await b.take(2)
        b.penalize(0.3)
        t1 = time.monotonic()
        await b.take(2)
        return fast, time.monotonic() - t1, b
    fast, slow, b = asyncio.run(run())
    assert fast < 0.2 and slow >= 0.25 and b.rate < b.base
    for _ in range(20):
        b.recover()
    assert b.rate == b.base


# ------------------------------------------------------------------ telegram

class _FakeTelegram(http.server.BaseHTTPRequestHandler):
    calls = []
    fail_first = 0

    def do_POST(self):
        body = self.rfile.read(int(self.headers.get("Content-Length", 0)))
        _FakeTelegram.calls.append((self.path, self.headers.get("Content-Type", ""), body))
        if _FakeTelegram.fail_first > 0:
            _FakeTelegram.fail_first -= 1
            out, code = json.dumps({"ok": False, "error_code": 429, "parameters": {"retry_after": 0.05}}).encode(), 429
        else:
            out, code = b'{"ok":true,"result":{}}', 200
        self.send_response(code)
        self.send_header("Content-Length", str(len(out)))
        self.end_headers()
        self.wfile.write(out)

    def log_message(self, *a):
        pass


def t_telegram():
    assert notify.split_text("a" * 10) == ["a" * 10]
    parts = notify.split_text("\n\n".join(["x" * 1500] * 5))
    assert len(parts) == 3 and all(len(p) <= notify.LIMIT for p in parts)
    assert all(len(p) <= notify.LIMIT for p in notify.split_text("y" * 9000))
    buf = io.StringIO()
    tg = notify.Telegram(stub="stdout", out=buf)
    assert tg.mode == "stub" and tg.send("привет") and "привет" in buf.getvalue() and tg.sent == 1
    assert notify.Telegram().mode == "off" and notify.Telegram().send("x") is False
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _FakeTelegram)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    real = notify.API
    try:
        notify.API = f"http://127.0.0.1:{srv.server_address[1]}"
        tg = notify.Telegram("123:SECRET", "-100500")
        _FakeTelegram.calls.clear()
        assert tg.mode == "telegram" and tg.send("Кит: BTC $3.2M")
        path, ctype, body = _FakeTelegram.calls[-1]
        q = urllib.parse.parse_qs(body.decode())
        assert path == "/bot123:SECRET/sendMessage" and q["chat_id"] == ["-100500"] and q["text"] == ["Кит: BTC $3.2M"]
        _FakeTelegram.fail_first = 1                          # HTTP 429 once: waits retry_after and retries
        assert tg.send("again") and len(_FakeTelegram.calls) == 3
        with tempfile.NamedTemporaryFile(suffix=".png") as f:
            f.write(b"\x89PNG\r\n\x1a\nfakepng")
            f.flush()
            assert tg.send_photo(f.name, "подпись")
        path, ctype, body = _FakeTelegram.calls[-1]
        assert path.endswith("/sendPhoto") and ctype.startswith("multipart/form-data; boundary=")
        assert b"\x89PNG\r\n\x1a\nfakepng" in body and "подпись".encode() in body and b'name="chat_id"' in body
        assert tg.send_photo("/nonexistent.png") is False
        _FakeTelegram.fail_first = 5                          # persistent failure: False, no exception
        assert tg.send("x") is False and tg.failed >= 2
    finally:
        srv.shutdown()
        srv.server_close()
    try:
        notify.API = "http://127.0.0.1:9"                     # nothing listens: connection refused
        tg = notify.Telegram("123:SECRET", "1", timeout=2)
        assert tg.send("x") is False and "SECRET" not in tg.last_error
    finally:
        notify.API = real


def t_monitor_survives_telegram_failure():
    class Boom:
        mode, sent, failed = "telegram", 0, 0

        def send(self, text):
            raise RuntimeError("telegram is down")

    async def run(tmp):
        mon = Monitor(test_cfg(tmp, venues=[], heartbeat_sec=0.2, tg_batch_sec=0.1), Boom())
        mon.router.submit(_ev(usd=9e6), 3e6, mon.clock())
        await mon.run(duration=1.6)
        return mon
    with tempfile.TemporaryDirectory() as tmp:
        mon = asyncio.run(run(tmp))
        assert mon.counters["tg_fail"] >= 1 and mon.counters["loop_crash"] == 0


# ------------------------------------------------------------------ digest

def sample_state(tmp, now):
    """A small but complete state directory: every input the digest knows about."""
    from datetime import datetime, timezone
    out = os.path.join(tmp, "whales")
    os.makedirs(out)
    for sub in ("hl", "gex", "liq"):
        os.makedirs(os.path.join(tmp, sub))
    day, mon = datetime.fromtimestamp(now, timezone.utc).strftime("%Y-%m-%d"), datetime.fromtimestamp(now, timezone.utc).strftime("%Y-%m")

    def iso(t):
        return datetime.fromtimestamp(t, timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")
    with open(os.path.join(out, f"events_{day}.jsonl"), "w", encoding="utf-8") as f:
        for i, e in enumerate(all_sample_events()):
            e = dict(e, ts=iso(now - 600 * i - 60), recv=now - 600 * i - 60, v=1, tg="queued" if i % 2 else "quiet")
            if e["kind"] == "hl_position":
                e["usd"] = e["delta_usd"]
                e["label"] = (e.get("wallet") or {}).get("label")
            f.write(json.dumps(e, ensure_ascii=False) + "\n")
        f.write("this line is broken\n")
    with open(os.path.join(out, f"hl_agg_{mon}.csv"), "w") as f:
        f.write("ts,coin,grp,net_usd,long_usd,short_usd,n_long,n_short,net_coins,px,rev\n")
        # the price rises 2% between snapshots while positions change by a known number of coins
        for k, t in enumerate((now - 5 * 3600, now - 4 * 3600, now - 300)):
            for coin, coins, px0 in (("BTC", -5000 - 200 * k, 46000.0), ("ETH", -100000 + 3000 * k, 1450.0),
                                     ("HYPE", 270000, 61.0), ("SOL", -800000, 60.0)):
                px = px0 * (1 + 0.02 * k)
                net, lg = coins * px, 100e6
                f.write(f"{iso(t)},{coin},dir,{net},{lg},{lg - net},12,20,{coins},{px},3\n")
                f.write(f"{iso(t)},{coin},all,{net * 2},{lg},{lg - net * 2},15,30,{coins * 2},{px},3\n")
    with open(os.path.join(tmp, "hl", f"agg_{mon}.csv"), "w") as f:
        f.write("ts,coin,net_usd,long_usd,short_usd,n_long,n_short\n")
        for t in (now - 4.2 * 3600, now - 600):
            f.write(f"{iso(t).replace('Z', '+00:00')},BTC,-590000000,300000000,890000000,20,31\n")
            f.write(f"{iso(t).replace('Z', '+00:00')},ETH,-807000000,100000000,907000000,11,35\n")
    with open(os.path.join(out, f"liq_1m_{day}.csv"), "w") as f:
        f.write("minute,venue,coin,side_liquidated,usd,n,late\n")
        for h in range(24):
            t = iso(now - h * 3600 - 120)[:16] + "Z"
            f.write(f"{t},bybit,BTC,long,{1e6 * (1 + h % 5)},12,0\n{t},okx,ETH,short,{4e5 * (1 + h % 3)},3,1\n")
    gex = {"ts": iso(now - 900), "deribit_BTC": {"spot": 47500.0, "all": {
        "net_gex_usd_per_1pct": -152000000, "regime": "negative", "zero_gamma": {"level": 52029.0, "pts": 4529, "pct": 9.5},
        "call_wall": {"level": 50000.0, "pts": 2500, "pct": 5.3}, "put_wall": {"level": 45000.0, "pts": -2500, "pct": -5.3},
        "top_strikes": [[45000.0, -5]]}, "0dte": {"call_wall": {"level": 48000.0}, "put_wall": {"level": 47000.0},
                                                   "zero_gamma": None}, "strikes_top40": [], "new_field": 1},
        "deribit_ETH": {"error": "timeout"},
        "ibit": {"ibit_price": 27.0, "all": {"net_gex_usd_per_1pct": 182000000, "call_wall_btc": 49800.0,
                                             "put_wall_btc": 44000.0}}}
    with open(os.path.join(tmp, "gex", f"{mon}.jsonl"), "w") as f:
        f.write(json.dumps({"ts": iso(now - 1800), "deribit_BTC": {"error": "x"}}) + "\n" + json.dumps(gex) + "\n")
    rnd = random.Random(7)
    cache, r = {}, 1.5
    t = int(now * 1000) // 300000 * 300000 - 35 * 86400 * 1000
    while t < now * 1000:
        r = max(0.4, min(4.0, r * math.exp(rnd.gauss(0, 0.004))))
        cache[str(t)] = round(r, 4)
        t += 300000
    with open(os.path.join(tmp, "state_crowd_paper.json"), "w") as f:
        json.dump({"equity": 1003.2, "positions": {"ETH": {"dir": -1, "entry": 1500.0, "stop": 1560.0, "target": 1380.0}},
                   "pending": {}, "last_bar": {}, "ratio_cache": {"BTC": cache, "ETH": dict(list(cache.items())[:50])}}, f)
    with open(os.path.join(tmp, "state_live.json"), "w") as f:
        json.dump({"equity": 987.5, "positions": {"BTC/USDT:USDT": {"side": "short", "entry": 61000.0, "stop": 68000.0}}}, f)
    with open(os.path.join(out, "heartbeat.json"), "w") as f:
        json.dump({"ts": now - 20, "uptime_s": 300000, "rss_mb": 45.0, "sources": {
            "hl": {"connected": True, "last_msg_age": 0.2, "msgs": 10, "reconnects": 1, "last_error": ""},
            "okx": {"connected": False, "last_msg_age": 900.0, "msgs": 5, "reconnects": 7, "last_error": "TimeoutError"},
            "hl_rest": {"connected": True, "last_msg_age": 2.0, "msgs": 3, "reconnects": 0, "last_error": ""}}}, f)
    with open(os.path.join(out, "market_last.json"), "w") as f:
        json.dump({"ts": now - 30, "market": {"hl:BTC": {"px": 47500.0, "oi_usd": 2400000000, "apr": 10.95},
                                              "okx:ETH": {"px": 1480.0, "oi_usd": 1030000000, "apr": -8.1},
                                              "bingx:SOL": {"px": 61.0, "oi_usd": None, "apr": None}}}, f)
    return cache


class _Balanced(HTMLParser):
    VOID = {"meta", "img", "br", "hr", "input", "link"}

    def __init__(self):
        super().__init__()
        self.stack, self.errors, self.text = [], [], []

    def handle_starttag(self, tag, attrs):
        if tag not in self.VOID:
            self.stack.append(tag)

    def handle_endtag(self, tag):
        if not self.stack or self.stack[-1] != tag:
            self.errors.append(tag)
        else:
            self.stack.pop()

    def handle_data(self, data):
        self.text.append(data)


def t_digest_render():
    now = 1796620000.0
    with tempfile.TemporaryDirectory() as tmp:
        cache = sample_state(tmp, now)
        cfg = test_cfg(tmp)
        d = digest.build(cfg, 4.0, now=now, network=False)
        kl = fx_rest()["bingx_klines_1d_BTC"]["data"]
        closes = [float(x["close"]) for x in sorted(kl, key=lambda x: x["time"])]
        d["price"] = {"BTC": {"px": 47500.0, "chg_4h": 2.4, "chg_24h": 8.5, "chg_7d": -20.6,
                              "series": [(now - (168 - i) * 3600, 60000 - 75 * i + 900 * math.sin(i / 9)) for i in range(169)]},
                      "ETH": {"px": 1480.0, "chg_4h": 2.9, "chg_24h": 7.0, "chg_7d": -11.3, "series": []}}
        d["tsmom"] = {"BTC": digest.tsmom_z(closes[:-1]), "ETH": -1.86, "SOL": 0.7}
        assert d["events"]["n"] == len(all_sample_events()) and d["events"]["by_kind"]["hl_position"] == 5
        assert d["positions_mm"] == 1 and len(d["positions"]) == 4
        assert d["whales"]["own"] and d["whales"]["logger"] and d["liq"]["source"] == "monitor"
        assert d["gex"]["BTC"]["call_wall"] == 50000.0 and d["gex"]["IBIT"]["put_wall"] == 44000.0 and "ETH" not in d["gex"]
        assert 0.0 <= d["crowd"]["BTC"]["pct"] <= 1.0 and "ETH" not in d["crowd"]
        rows, w = digest.whale_rows(d)
        btc = next(r for r in rows if r["coin"] == "BTC")
        # net now: -5400 BTC at 47 840. Change vs the snapshot ~4 h earlier: -200 BTC valued at today's price;
        # the 2% price move alone (which would add another ~-$4.9M in dollar terms) is not counted
        assert approx(btc["net"], -5400 * 47840.0) and approx(btc["d_net"], -200 * 47840.0) and btc["how"] == "flow"
        eth = next(r for r in rows if r["coin"] == "ETH")
        assert approx(eth["d_net"], 3000 * 1450.0 * 1.04) and digest.change_note(rows).startswith("изменение — это изменение размера")
        # the group of wallets changed between the snapshots (rev differs): no change is reported
        w2 = {"own": {"ts": now, "age_s": 0, "ref_ts": now - 3600, "now": {"BTC": (-2e8, 1e8, 3e8, 5, 9, -4000.0, 50000.0, 4.0)},
                      "ref": {"BTC": (-2.5e8, 1e8, 3.5e8, 5, 9, -5000.0, 50000.0, 3.0)}}}
        r2, _ = digest.whale_rows({"whales": w2})
        assert r2[0]["d_net"] is None and "менялся состав" in digest.change_note(r2)
        # the logger's file has no coin counts: dollars, flagged as including the price move
        w3 = {"logger": {"ts": now, "age_s": 0, "ref_ts": now - 3600, "now": {"BTC": (-2e8, 1e8, 3e8, 5, 9, None, None, None)},
                         "ref": {"BTC": (-2.5e8, 1e8, 3.5e8, 5, 9, None, None, None)}}}
        r3, _ = digest.whale_rows({"whales": w3})
        assert approx(r3[0]["d_net"], 5e7) and "включает движение цены" in digest.change_note(r3)
        text = digest.render_text(d)
        assert len(text) < 4000, len(text)
        for frag in ("Сводка за 4 ч", "наблюдения, не сигналы", "BTC: нетто шорт $258.3M", "изменение за 3.9 ч -$9.57M", "без эффекта движения цены",
                     "Крупнейшие изменения позиций", "BobbyBigSize", "Крупнейшие рыночные сделки",
                     "Ликвидации за 4 ч: лонгов", "GEX BTC (Deribit, 15 мин назад): call wall 50 000 (+5.3%)",
                     "IBIT: call wall 49 800", "Толпа (Binance long/short", "Тренд TSMOM z (72 дн): BTC",
                     "live: позиций 1 (BTC шорт)", "НЕТ СВЯЗИ: OKX", digest.HONESTY):
            assert frag in text, frag
        assert not ADVICE.search(text), ADVICE.search(text)
        assert "маркет-мейкер" not in text.split("Крупнейшие рыночные сделки")[0].split("Крупнейшие изменения позиций")[1]
        png, dash = digest.write_outputs(cfg, d)
        assert png and os.path.getsize(png) > 30_000
        with open(png, "rb") as f:
            assert f.read(8) == b"\x89PNG\r\n\x1a\n"
        page = open(dash, encoding="utf-8").read()
        assert 50_000 < len(page) < 2_000_000 and digest.HONESTY in page and "data:image/png;base64," in page
        assert not re.search(r"""(src|href)\s*=\s*['"]https?://""", page) and "<script" not in page   # offline, no JS
        p = _Balanced()
        p.feed(page)
        assert not p.errors and not p.stack, (p.errors[:5], p.stack[:5])
        body = " ".join(p.text)
        for frag in ("Позиции крупных кошельков Hyperliquid", "Уровни GEX", "Толпа и тренд", "Позиции ботов",
                     "Открытый интерес и фандинг", "Состояние сбора данных", "Что означают слова", "BobbyBigSize"):
            assert frag in body, frag
        assert not ADVICE.search(body)
        # daily variant
        d24 = digest.build(cfg, 24.0, now=now, network=False)
        t24 = digest.render_text(d24)
        assert "Суточная сводка за 24 ч" in t24 and digest.HONESTY in t24 and len(t24) < 4000
        # crowd percentile equals the frozen bot's rule
        try:
            import numpy as np
            from live import crowd_bot as cb
        except Exception as e:                                # ccxt / numpy missing: the comparison is skipped
            print(f"    (skipped comparison with live.crowd_bot: {type(e).__name__})")
        else:
            ts = np.array(sorted(int(k) for k in cache), dtype=np.int64)
            vals = np.array([cache[str(k)] for k in ts], float)
            last_close = int(d["crowd"]["BTC"]["bar_close"] * 1000)
            closes_t = [last_close - i * cb.BAR_MS for i in range(250, -1, -1)]
            x = np.array([cb.ratio_at(ts, vals, t) for t in closes_t])
            ref = cb.roll_pct(np.log(np.where(x > 0, x, np.nan)))[-1]
            assert approx(ref, d["crowd"]["BTC"]["pct"], 1e-12), (ref, d["crowd"]["BTC"]["pct"])


def t_tsmom_matches_bot():
    kl = fx_rest()["bingx_klines_1d_BTC"]["data"]
    rows = sorted(([int(x["time"]), float(x["open"]), float(x["high"]), float(x["low"]), float(x["close"]), 0.0]
                   for x in kl), key=lambda r: r[0])[:-1]
    z = digest.tsmom_z([r[4] for r in rows])
    assert z is not None and -6 < z < 6
    assert digest.tsmom_z([1.0] * 50) is None
    try:
        from live import tsmom_bot
    except Exception as e:
        print(f"    (skipped comparison with live.tsmom_bot: {type(e).__name__})")
        return
    assert approx(tsmom_bot.signal_from_candles(rows)["z"], z, 1e-12)
    assert (digest.K, digest.VOL_DAYS) == (tsmom_bot.K, tsmom_bot.VOL_DAYS)


def t_digest_empty_state():
    with tempfile.TemporaryDirectory() as tmp:
        cfg = test_cfg(tmp)
        d = digest.build(cfg, 4.0, now=1796620000.0, network=False)
        text = digest.render_text(d)
        assert "Позиции китов: нет данных" in text and "GEX: нет данных" in text and "нет данных" in text
        assert "монитор: нет данных" in text and digest.HONESTY in text
        png, dash = digest.write_outputs(cfg, d)
        assert png and os.path.getsize(png) > 5_000 and digest.HONESTY in open(dash, encoding="utf-8").read()


def t_digest_server_localhost_only():
    with tempfile.TemporaryDirectory() as tmp:
        cfg = test_cfg(tmp)
        srv = digest.make_server(cfg, 0)
        try:
            host, port = srv.server_address[:2]
            assert host == "127.0.0.1"
            threading.Thread(target=srv.serve_forever, daemon=True).start()
            opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
            try:
                opener.open(f"http://127.0.0.1:{port}/", timeout=5)
                raise AssertionError("expected 404 before the first digest")
            except urllib.error.HTTPError as e:
                assert e.code == 404
            with open(os.path.join(tmp, "dashboard.html"), "w") as f:
                f.write("<html>ok</html>")
            assert opener.open(f"http://127.0.0.1:{port}/dashboard.html", timeout=5).read() == b"<html>ok</html>"
            for path in ("/../.env", "/whales/wallets.json", "/state_live.json"):
                try:
                    opener.open(f"http://127.0.0.1:{port}{path}", timeout=5)
                    raise AssertionError(f"{path} must not be served")
                except urllib.error.HTTPError as e:
                    assert e.code == 404
        finally:
            srv.shutdown()
            srv.server_close()


def t_config():
    c = Config.from_env({"WHALES_COINS": "btc, eth", "WHALES_FLOOR_USD": "BTC:2000000 *:50000 junk x:y",
                         "WHALES_TG_MAX_PER_HOUR": "2", "WHALES_Q": "oops", "WHALES_INCLUDE_MM": "1",
                         "WHALES_EXTRA_ADDRS": "0x" + "a" * 40 + ":Fund  0xshort 0x" + "B" * 40,
                         "TELEGRAM_BOT_TOKEN": "t", "TELEGRAM_CHAT_ID": "1", "WHALES_TG_CHAT_ID": "2"})
    assert c.coins == ["BTC", "ETH"] and c.floors.of("BTC") == 2e6 and c.floors.of("DOGE") == 5e4
    assert c.tg_max_per_hour == 2 and c.q == 0.999 and c.include_mm and c.tg_chat == "2"
    assert c.extra_addrs == {"0x" + "a" * 40: "Fund", "0x" + "b" * 40: None}
    d = Config.from_env({})
    assert d.tg_floors.of("BTC") == 5e6 and d.liq_tg.of("ALL") == 1e7 and d.out_dir.endswith(os.path.join("state", "whales"))
    assert d.tg_floors.of("LTC") == 1e6 and "bingx" in d.venues and d.tg_max_per_hour == 6
    # every variable documented in env.example is one the code reads, and the example is valid
    src = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "config.py")).read()
    env = {}
    with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "env.example"), encoding="utf-8") as f:
        for line in f:
            line = line.strip().lstrip("# ").strip()
            m = re.match(r"^((?:WHALES|TELEGRAM)_[A-Z_]+)=(.*)$", line)
            if m:
                env[m.group(1)] = m.group(2).split(" #")[0].strip()
    assert len(env) > 25
    for k in env:
        assert f'"{k}"' in src, f"{k} is documented in env.example but not read by config.py"
    Config.from_env(env)


# ------------------------------------------------------------------ runner

TESTS = [t_rolling_quantile, t_threshold_book, t_aggregator, t_position_tracker, t_parse_clearinghouse, t_wallet_label,
         t_burst_detector, t_oi_jump, t_funding, t_router, t_router_busy, t_router_dedupe, t_render_events, t_parse_hl_recorded,
         t_parse_okx_recorded, t_parse_binance_recorded, t_parse_bybit_recorded, t_subscriptions, t_leaderboard_stream,
         t_rest_parsers, t_ws_reconnect, t_monitor_replay, t_monitor_positions, t_wallet_registry,
         t_whale_aggregate, t_leaderboard_refresh, t_monitor_market_events, t_liq_csv_tail,
         t_graceful_shutdown, t_weight_budget, t_telegram, t_monitor_survives_telegram_failure, t_digest_render,
         t_tsmom_matches_bot, t_digest_empty_state, t_digest_server_localhost_only, t_config]


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    only = [a for a in argv if not a.startswith("--") and not a.replace(".", "").isdigit()]
    failed = 0
    t00 = time.time()
    for fn in TESTS:
        if only and not any(o in fn.__name__ for o in only):
            continue
        t0 = time.time()
        buf = io.StringIO()
        try:
            with contextlib.redirect_stdout(buf):
                fn()
            print(f"PASS {fn.__name__[2:]:38s} {time.time() - t0:5.2f}s")
        except Exception:
            failed += 1
            print(f"FAIL {fn.__name__[2:]}")
            traceback.print_exc()
            tail = buf.getvalue()[-1500:]
            if tail:
                print("--- captured output (tail) ---\n" + tail)
    print(f"{'ALL TESTS PASSED' if not failed else str(failed) + ' TEST(S) FAILED'} in {time.time() - t00:.1f}s")
    if "--live" in argv and not failed:
        i = argv.index("--live")
        secs = float(argv[i + 1]) if i + 1 < len(argv) else 180.0
        from .monitor import smoke
        with tempfile.TemporaryDirectory() as tmp:
            cfg = Config.from_env({})
            cfg.state_dir = tmp
            ok = asyncio.run(smoke(cfg, secs))
            cfg.tg_stub = "stdout"
            d = digest.build(cfg, 4.0)
            print("\n===== DIGEST FROM THE LIVE SMOKE STATE =====")
            tg = notify.from_config(cfg)
            tg.send(digest.render_text(d))
            png, dash = digest.write_outputs(cfg, d)
            tg.send_photo(png, "digest")
            print(f"dashboard: {os.path.getsize(dash)} bytes")
        print("LIVE SMOKE " + ("PASSED" if ok else "FAILED"))
        failed += 0 if ok else 1
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
