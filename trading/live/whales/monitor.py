#!/usr/bin/env python3
"""Whale monitor: long-running service that turns public market data into a few readable Telegram alerts.

What it watches (public data only, no API keys):
    hl_trade         large taker trades on Hyperliquid (one address, fills within a few seconds merged),
                     with the wallet's account size and its position after the trade
    hl_position      position changes of tracked Hyperliquid wallets (top of the public leaderboard, wallets
                     that just made a large trade, addresses listed in .env): opened/increased/reduced/closed/flipped
    cex_print        large same-side bursts of aggressive trades on OKX / Binance / Bybit
    liq_burst        liquidation bursts (OKX, Bybit, Binance)
    oi_jump          open-interest jumps (Hyperliquid, OKX, BingX)
    funding_extreme  extreme funding rates (Hyperliquid, OKX, BingX)

Every detected event is appended to live/state/whales/events_YYYY-MM-DD.jsonl (field "tg" says whether it was
sent to Telegram or why not). Telegram gets only what passes the anti-spam router (core.AlertRouter).

These are OBSERVATIONS, not validated trading signals (see README.md). Nothing here places orders.

Run:
    python3 -m live.whales.monitor                 service (started by the kit scheduler, trading/deploy/jobs.conf)
    python3 -m live.whales.monitor --check         one-shot connectivity check of every source
    python3 -m live.whales.monitor --test-telegram send one test message
    python3 -m live.whales.monitor --smoke 180     live end-to-end run with low thresholds, Telegram printed
"""
import argparse
import asyncio
import csv
import hashlib
import json
import os
import resource
import signal
import sys
import time
from collections import defaultdict, deque
from datetime import datetime, timezone

from . import feeds, hl, notify
from .config import Config, CoinMap, load_env
from .core import (SCHEMA_VERSION, AlertRouter, BurstDetector, FillAggregator, FundingWatch, OIJumpDetector,
                   PositionTracker, ThresholdBook, classify_change, funding_apr, parse_clearinghouse, wallet_label)


def iso(ts):
    return datetime.fromtimestamp(ts, timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def log(msg):
    print(f"{datetime.now(timezone.utc):%Y-%m-%d %H:%M:%S}Z {msg}", flush=True)


def write_json_atomic(path, obj):
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        json.dump(obj, f, separators=(",", ":"))
    os.replace(tmp, path)


class EventLog:
    """Append-only research log: one JSON object per line, one file per UTC day."""

    def __init__(self, out_dir):
        self.out_dir = out_dir
        os.makedirs(out_dir, exist_ok=True)
        self.written = 0
        self.bytes = 0

    def write(self, ev, now):
        line = json.dumps(ev, ensure_ascii=False, separators=(",", ":"), default=str) + "\n"
        path = os.path.join(self.out_dir, f"events_{datetime.fromtimestamp(now, timezone.utc):%Y-%m-%d}.jsonl")
        try:
            with open(path, "a", encoding="utf-8") as f:
                f.write(line)
            self.written += 1
            self.bytes += len(line.encode())
        except OSError as e:     # a full disk must not stop the alerts
            log(f"event log write failed: {e}")


class WeightBudget:
    """Token bucket for Hyperliquid REST weights (shared IP limit: 1200/min; we use cfg.hl_weight_per_min)."""

    def __init__(self, per_min):
        self.base = self.rate = per_min / 60.0
        self.cap = max(60.0, per_min / 10.0)      # small burst allowance
        self.tokens = self.cap
        self.t = time.monotonic()

    def penalize(self, seconds):
        """After an HTTP 429: stay silent for about this long and slow down (the IP budget is shared)."""
        self.rate = max(self.base / 4.0, self.rate * 0.7)
        self.tokens = min(self.tokens, -seconds * self.rate)

    def recover(self):
        """Called about once a minute: creep back to the configured rate."""
        self.rate = min(self.base, self.rate * 1.1)

    async def take(self, weight):
        while True:
            now = time.monotonic()
            self.tokens = min(self.cap, self.tokens + (now - self.t) * self.rate)
            self.t = now
            if self.tokens >= weight or weight > self.cap:
                self.tokens -= weight
                return
            await asyncio.sleep(min(5.0, (weight - self.tokens) / self.rate))


class Monitor:
    def __init__(self, cfg, sender, clock=time.time):
        self.cfg, self.sender, self.clock = cfg, sender, clock
        self.out = cfg.out_dir
        os.makedirs(self.out, exist_ok=True)
        self.coins = list(cfg.coins)
        self.coin_set = set(self.coins)
        self.thr = ThresholdBook(cfg.q, cfg.floors, cfg.tg_floors, cfg.tg_per_day, cfg.min_samples, cfg.cold_mult)
        self.agg_hl = FillAggregator(cfg.agg_gap_sec * 1000, cfg.agg_max_sec * 1000)
        self.agg_cex = FillAggregator(cfg.cex_gap_ms, cfg.cex_max_sec * 1000)
        self.router = AlertRouter(cfg)
        self.pos = PositionTracker(cfg.pos_min_usd, cfg.pos_cooldown_sec)
        self.liq = BurstDetector(cfg.liq_window_sec, cfg.liq_floors, cfg.liq_cooldown_sec)
        self.oi = OIJumpDetector(cfg.oi_window_min * 60, cfg.oi_pct, cfg.oi_min_usd, cfg.oi_cooldown_sec)
        self.fund = FundingWatch(cfg.funding_apr, cfg.funding_cooldown_sec)
        self.events = EventLog(self.out)
        self.sources = {v: feeds.Source(v) for v in ("hl", "okx", "binance", "bybit") if v in cfg.venues}
        self.rest = {v: feeds.Source(v + "_rest") for v in ("hl", "okx", "bingx") if v in cfg.venues}
        self.budget = WeightBudget(cfg.hl_weight_per_min)
        self.wallets = {}            # addr -> dict (tracked wallets)
        self.known = {}              # addr -> [lb_account_value, day_vlm, month_vlm, name]
        self.roles = {}              # addr -> role (persisted; userRole costs 60 weight)
        self.lb_ts = 0.0
        self.okx_ctvals = {}
        self.market = {}             # "venue:coin" -> latest {oi_usd, apr, px, ts}
        self.counters = defaultdict(int)
        self.hl_tids = {}            # coin -> (set, deque) recent trade ids
        self.okx_last_tid = {}
        self.liq_seen = set()
        self.liq_seen_q = deque(maxlen=20000)
        self.liq_min = defaultdict(lambda: [0.0, 0])   # (minute, venue, coin, side) -> [usd, n]
        self.enrich_sem = asyncio.Semaphore(2)
        self.enrich_pending = 0
        self.stop = asyncio.Event()
        self.started = self.clock()
        self.down_alerted = {}
        self.hlp_family = set()
        self.first_agg = False
        self.agg_sig, self.agg_rev = "", 0
        self.tasks = set()
        self._load_state()

    # ------------------------------------------------------------------ persistence

    def _path(self, name):
        return os.path.join(self.out, name)

    def _load_state(self):
        try:
            with open(self._path("thresholds.json")) as f:
                self.thr.load(json.load(f))
        except (OSError, ValueError):
            pass
        try:
            with open(self._path("wallets.json")) as f:
                d = json.load(f)
            self.roles = dict(d.get("roles") or {})
            self.agg_sig, self.agg_rev = str(d.get("agg_sig") or ""), int(d.get("agg_rev") or 0)
            self.pos.load(d.get("positions"))
            for addr, w in (d.get("wallets") or {}).items():
                if w.get("src") == "found":
                    self.wallets[addr] = self._new_wallet(addr, "found", w.get("name"), acct=w.get("acct"))
                    self.wallets[addr]["last_big"] = w.get("last_big", 0.0)
                    self.wallets[addr]["added"] = w.get("added", 0.0)
        except (OSError, ValueError, AttributeError):
            pass

    def save_state(self):
        try:
            write_json_atomic(self._path("thresholds.json"), self.thr.dump())
            ws = {a: {k: w.get(k) for k in ("name", "rank", "src", "label", "role", "acct", "lb_av", "month_vlm",
                                           "gross", "npos", "last_big", "added", "last_poll")}
                  for a, w in self.wallets.items()}
            write_json_atomic(self._path("wallets.json"),
                              {"ts": self.clock(), "wallets": ws, "roles": self.roles, "agg_sig": self.agg_sig,
                               "agg_rev": self.agg_rev, "positions": self.pos.dump()})
        except OSError as e:
            log(f"state save failed: {e}")

    # ------------------------------------------------------------------ events

    def emit(self, ev, notify_at, magnitude=None, key=None, urgent_at=None):
        now = self.clock()
        ev.setdefault("ts", iso(now))
        status = self.router.submit(ev, notify_at, now, magnitude=magnitude, key=key, urgent_at=urgent_at)
        ev["tg"] = status
        ev["v"] = SCHEMA_VERSION
        ev["recv"] = round(now, 3)
        self.events.write(ev, now)
        self.counters["ev_" + ev["kind"]] += 1
        return status

    # ------------------------------------------------------------------ trades

    def _hl_dup(self, coin, tid):
        if tid is None:
            return False
        s = self.hl_tids.get(coin)
        if s is None:
            s = self.hl_tids[coin] = (set(), deque())
        if tid in s[0]:
            return True
        s[0].add(tid)
        s[1].append(tid)
        if len(s[1]) > 6000:
            s[0].discard(s[1].popleft())
        return False

    def on_trades(self, trades, recv):
        for venue, coin, side, px, sz, ts, taker, maker, tid in trades:
            if recv * 1000.0 - ts > 300000.0:       # snapshot of old trades after (re)connect
                self.counters["trades_stale"] += 1
                continue
            if venue == "hl":
                if self._hl_dup(coin, tid):
                    continue
                closed = self.agg_hl.add((coin, side, taker), venue, coin, side, taker, px, sz, ts, recv, maker)
            else:
                if venue == "okx" and tid is not None:
                    try:
                        t = int(tid)
                        if t <= self.okx_last_tid.get(coin, 0):
                            continue
                        self.okx_last_tid[coin] = t
                    except ValueError:
                        pass
                closed = self.agg_cex.add((venue, coin, side), venue, coin, side, None, px, sz, ts, recv)
            self.counters["trades"] += 1
            if closed is not None:
                self.on_cluster(closed)

    def flush_clusters(self, force=False):
        now = self.clock()
        for c in self.agg_hl.flush(now, force) + self.agg_cex.flush(now, force):
            self.on_cluster(c, sync=force)

    def on_cluster(self, c, sync=False):
        now = self.clock()
        thr = self.thr.get(c.venue, c.coin, now)
        self.thr.observe(c.venue, c.coin, now, c.usd)
        self.counters["clusters"] += 1
        if c.usd < thr["detect"]:
            return
        ev = {"kind": "hl_trade" if c.venue == "hl" else "cex_print", "venue": c.venue, "coin": c.coin,
              "side": c.side, "usd": round(c.usd), "sz": c.sz, "n": c.n, "vwap": c.vwap, "px_first": c.px0,
              "px_last": c.px1, "dur_s": round((c.t1 - c.t0) / 1000.0, 3), "ts": iso(c.t1 / 1000.0),
              "thr": round(thr["detect"]), "thr_tg": round(thr["notify"]), "thr_n": thr["n"], "warm": thr["warm"]}
        if c.venue != "hl":
            self.emit(ev, thr["notify"])
            return
        ev["taker"] = c.taker
        if c.makers:
            top = sorted(c.makers.items(), key=lambda kv: -kv[1])[:5]
            ev["makers"] = [[a, round(u)] for a, u in top]
            tracked = [{"addr": a, "usd": round(u), "name": self.wallets[a].get("name"),
                        "label": self.wallets[a].get("label")}
                       for a, u in top if a in self.wallets and u >= 0.2 * c.usd]
            if tracked:
                ev["makers_tracked"] = tracked
        if sync or self.enrich_pending >= 50:
            self._finish_hl_trade(ev, c, thr, None)
        else:
            self.enrich_pending += 1
            t = asyncio.ensure_future(self._enrich_hl_trade(ev, c, thr))
            self.tasks.add(t)
            t.add_done_callback(self.tasks.discard)

    def _wallet_info(self, addr, acct=None, gross=None):
        w = self.wallets.get(addr)
        k = self.known.get(addr)
        info = {"addr": addr}
        if w:
            info.update(name=w.get("name"), rank=w.get("rank"), label=w.get("label"), acct=acct or w.get("acct"))
        else:
            label = wallet_label(self.roles.get(addr), k[0] if k else None, k[2] if k else None, k[1] if k else None,
                                 self.cfg.mm_turnover, forced_mm=self._forced_mm(addr), gross=gross, acct=acct)
            info.update(name=k[3] if k else None, label=label, acct=acct)
        if k:
            info["lb_av"] = k[0]
            info["month_vlm"] = k[2]
        return info

    async def _enrich_hl_trade(self, ev, c, thr):
        st = None
        try:
            async def fetch():
                async with self.enrich_sem:
                    return await self.hl_call("clearinghouseState", c.taker, timeout=8.0)
            st = await asyncio.wait_for(fetch(), 10.0)      # never hold an alert back for longer than this
        except Exception:
            self.counters["enrich_fail"] += 1
        finally:
            self.enrich_pending -= 1
        try:
            self._finish_hl_trade(ev, c, thr, st)
        except Exception as e:
            log(f"hl_trade emit failed: {e!r}")

    def _finish_hl_trade(self, ev, c, thr, st):
        now = self.clock()
        addr = c.taker
        acct, positions = (None, None)
        if st is not None:
            acct, positions = parse_clearinghouse(st)
            p = positions.get(c.coin)
            new = p["szi"] if p else 0.0
            signed = c.sz if c.side == "buy" else -c.sz
            old = new - signed
            if abs(old) < 0.01 * abs(signed):
                old = 0.0
            ev["action"] = classify_change(old, new)       # inferred: position after minus this trade
            ev["after"] = ({"side": "long" if new > 0 else "short", "usd": round(p["usd"]), "entry": p["entry"],
                            "liq": p["liq"], "lev": p["lev"]} if p else {"usd": 0})
        w = self.wallets.get(addr)
        if w is not None and positions is not None:
            self._apply_snapshot(w, acct, positions, now, track=False)
        info = self._wallet_info(addr, acct, sum(p["usd"] for p in positions.values()) if positions else None)
        ev["wallet"] = info
        ev["label"] = info.get("label")
        notify_at = thr["notify"]
        if w is not None and w.get("label") != "mm":
            notify_at = min(notify_at, max(thr["detect"], self.cfg.pos_tg_usd))   # tracked wallet: lower bar
        status = self.emit(ev, notify_at, urgent_at=thr["notify"] * self.cfg.tg_urgent_mult)
        if positions is None:
            return
        if w is not None:
            w["last_big"] = now
            if status == "queued":      # already reported as a trade: do not repeat it as a position change
                self._rebase(addr, c.coin, positions, now)
        elif self.cfg.discover and addr and addr not in self.cfg.ignore_addrs and info.get("label") != "mm":
            gross = sum(p["usd"] for p in positions.values())
            if max(acct or 0.0, gross / 5.0) >= self.cfg.discover_min_acct:
                self._discover(addr, info.get("name"), acct, positions, now)

    # ------------------------------------------------------------------ wallets

    def _new_wallet(self, addr, src, name=None, rank=None, lb_av=None, month_vlm=None, day_vlm=None, acct=None):
        return {"addr": addr, "src": src, "name": name, "rank": rank, "lb_av": lb_av, "month_vlm": month_vlm,
                "day_vlm": day_vlm, "role": self.roles.get(addr), "label": "trader", "acct": acct, "npos": None,
                "gross": None, "last_poll": 0.0, "last_big": 0.0, "added": self.clock(), "label_fixed": False,
                "positions": {}}

    def _relabel(self, w):
        """Labels are sticky: provisional from the leaderboard, fixed at the wallet's first snapshot after each
        daily list refresh. A label that flipped with every poll would make the 'directional whales' aggregate
        (hl_agg_*.csv) jump when a large wallet moves in or out of the group."""
        a = w["addr"]
        w["role"] = w.get("role") or self.roles.get(a)
        w["label"] = wallet_label(w.get("role"), w.get("lb_av"), w.get("month_vlm"), w.get("day_vlm"),
                                  self.cfg.mm_turnover, forced_mm=self._forced_mm(a), gross=w.get("gross"),
                                  acct=w.get("acct"))

    def _forced_mm(self, addr):
        """Operator's list, the HLP protocol vault and its child vaults (they make markets by design)."""
        return addr in self.cfg.mm_addrs or addr in hl.KNOWN_VAULTS or addr in self.hlp_family

    def _discover(self, addr, name, acct, positions, now):
        found = [w for w in self.wallets.values() if w["src"] == "found"]
        if len(found) >= self.cfg.discover_max:
            victim = min(found, key=lambda w: w["last_big"])
            self.wallets.pop(victim["addr"], None)
            self.pos.forget(victim["addr"])
        w = self.wallets[addr] = self._new_wallet(addr, "found", name, acct=acct)
        w["last_big"] = now
        k = self.known.get(addr)
        if k:
            w.update(lb_av=k[0], day_vlm=k[1], month_vlm=k[2])
        self._apply_snapshot(w, acct, positions, now)      # first snapshot = baseline, no events; fixes the label
        self.counters["wallets_found"] += 1

    def set_wallets(self, lb, logger_top, logger_ext=()):
        """Rebuild the tracked set: logger list (or our own top by account value) + active top + extras + found."""
        now = self.clock()
        new = {}

        def add(addr, src, s):
            if addr in self.cfg.ignore_addrs or addr in new:
                return
            old = self.wallets.get(addr)
            w = old if old else self._new_wallet(addr, src)
            w.update(src=src if not old or old["src"] == "found" else old["src"], name=s.get("name") or w.get("name"),
                     rank=s.get("rank") or w.get("rank"))
            k = self.known.get(addr)
            if k:
                w.update(lb_av=k[0], day_vlm=k[1], month_vlm=k[2], name=w.get("name") or k[3])
            elif s.get("av"):
                w.update(lb_av=s.get("av"), month_vlm=s.get("month_vlm"), day_vlm=s.get("day_vlm"))
            new[addr] = w

        for s in logger_top or (lb or {}).get("top") or []:
            add(s["addr"], "top", s)
        for s in list((lb or {}).get("top_active") or []) + list(logger_ext):
            add(s["addr"], "active", dict(s, rank=None))
        for addr, name in self.cfg.extra_addrs.items():
            add(addr, "extra", {"name": name})
        for addr, w in self.wallets.items():
            if w["src"] == "found" and addr not in new and now - max(w["last_big"], w["added"]) < 7 * 86400:
                new[addr] = w
        self.wallets = new
        for addr in [a for a in self.pos.base if a not in new]:
            self.pos.forget(addr)
        for w in new.values():           # called once a day: labels are re-evaluated at the next snapshot
            if w["npos"] is None:
                self._relabel(w)         # provisional label until the first snapshot
            w["label_fixed"] = False

    def _rebase(self, addr, coin, positions, now):
        base = self.pos.base.get(addr)
        if base is None:
            return
        p = positions.get(coin)
        if p:
            base[coin] = [p["szi"], now, p["px"]]
        else:
            base.pop(coin, None)
        self.pos.last_event[(addr, coin)] = now

    def _apply_snapshot(self, w, acct, positions, now, track=True):
        w["acct"] = acct
        w["npos"] = len(positions)
        w["gross"] = sum(p["usd"] for p in positions.values())
        w["positions"] = {c: [p["szi"], round(p["usd"])] for c, p in positions.items()}
        addr = w["addr"]
        if not track:
            return
        w["last_poll"] = now
        if not w.get("label_fixed"):
            self._relabel(w)
            w["label_fixed"] = True
        cfg = self.cfg
        for ch in self.pos.update(addr, positions, now):
            rel = ch["delta_usd"] / max(ch["old_usd"], ch["new_usd"], 1.0)
            notable = (ch["action"] in ("opened", "closed", "flipped") or rel >= cfg.pos_tg_frac
                       or ch["delta_usd"] >= cfg.pos_tg_usd * cfg.pos_tg_big_mult)
            ev = {"kind": "hl_position", "venue": "hl", "coin": ch["coin"], "addr": addr, "action": ch["action"],
                  "side": ch["side"], "side_before": ch["side_before"], "flow": ch["flow"],
                  "usd": round(ch["delta_usd"]), "delta_usd": round(ch["delta_usd"]),
                  "old_usd": round(ch["old_usd"]), "new_usd": round(ch["new_usd"]), "old_szi": ch["old_szi"],
                  "new_szi": ch["new_szi"], "px": ch["px"], "entry": ch["entry"], "liq": ch["liq"], "lev": ch["lev"],
                  "since_s": round(ch["since_s"], 1) if ch["since_s"] is not None else None,
                  "rel": round(rel, 4), "wallet": self._wallet_info(addr, acct), "label": w.get("label")}
            self.emit(ev, cfg.pos_tg_usd if notable else float("inf"), key=("hl_position", addr, ch["coin"]),
                      urgent_at=cfg.pos_tg_usd * cfg.pos_tg_big_mult)

    async def hl_call(self, kind, addr, timeout=15.0):
        await self.budget.take(hl.WEIGHT.get(kind, 20))
        fn = hl.clearinghouse if kind == "clearinghouseState" else hl.user_role
        src = self.rest["hl"] if "hl" in self.rest else feeds.Source("hl_rest")
        try:
            res = await asyncio.wait_for(asyncio.to_thread(fn, addr), timeout)
            src.msgs += 1
            src.last_msg = time.time()
            src.connected = True
            return res
        except Exception as e:
            src.errors += 1
            code = getattr(e, "code", None)
            src.last_error = f"{kind}: {type(e).__name__}{' ' + str(code) if code else ''}"
            if code == 429:
                self.counters["hl_429"] += 1
                self.budget.penalize(15.0)
            raise

    async def wallets_loop(self):
        cfg = self.cfg
        while not self.stop.is_set():
            # 1) leaderboard refresh (daily); 2) poll due wallets
            if self.clock() - self.lb_ts > 86400:
                await self.refresh_leaderboard()
            now = self.clock()
            due = []
            for w in self.wallets.values():
                active = w["npos"] is None or w["npos"] > 0 or now - w["last_big"] < 6 * 3600
                if now - w["last_poll"] >= (cfg.pos_poll_sec if active else cfg.pos_idle_poll_sec):
                    due.append(w)
            due.sort(key=lambda w: w["last_poll"])
            for w in due:
                if self.stop.is_set():
                    break
                try:
                    st = await self.hl_call("clearinghouseState", w["addr"])
                    acct, positions = parse_clearinghouse(st)
                    self._apply_snapshot(w, acct, positions, self.clock())
                    self.counters["polls"] += 1
                except Exception:
                    self.counters["poll_fail"] += 1
                    w["last_poll"] = self.clock() - cfg.pos_poll_sec / 2      # retry in half a cycle
            await self._sleep(1.0 if due else 2.0)

    async def roles_loop(self):
        """Resolve vault/user roles slowly (userRole weighs 60); results are cached on disk forever."""
        await self._sleep(60)
        while not self.stop.is_set():
            todo = [w for w in self.wallets.values() if w.get("role") is None and w.get("npos")]
            if not todo:
                await self._sleep(120)
                continue
            w = max(todo, key=lambda x: x.get("gross") or 0)
            try:
                role = await self.hl_call("userRole", w["addr"])
                w["role"] = self.roles[w["addr"]] = role or "user"
                if w["label"] != "mm":
                    w["label"] = "vault" if role == "vault" else "trader"     # never changes the mm / non-mm split
            except Exception:
                w["role"] = "unknown"
            await self._sleep(30)

    async def refresh_leaderboard(self):
        cache = self._path("leaderboard.json")
        lb, fresh = None, False
        try:
            if os.path.exists(cache):
                with open(cache) as f:
                    lb = json.load(f)
                fresh = self.clock() - float(lb.get("ts") or 0) < 86400
        except (OSError, ValueError, AttributeError, TypeError):
            lb = None
        if not fresh:
            try:
                lb = await asyncio.wait_for(asyncio.to_thread(hl.fetch_leaderboard, self.cfg.top_n), 180)
                write_json_atomic(cache, lb)
                fresh = True
                log(f"leaderboard: {lb['rows']} rows, kept {len(lb['known'])} large accounts")
            except Exception as e:
                # keep working with the previous list (if any) and try again in 10 minutes
                log(f"leaderboard fetch failed ({type(e).__name__}); "
                    f"{'using the previous list' if lb else 'no list yet'}, retry in 10 min")
        if lb is not None:
            self.known = {a: v for a, v in (lb.get("known") or {}).items()}
        self.lb_ts = float(lb.get("ts") or 0) if fresh else self.clock() - 86400 + 600
        logger_top = hl.load_logger_top(self.cfg.state_dir)
        meta = hl.load_logger_meta(self.cfg.state_dir)        # optional: what the logger already resolved
        for a, role in meta["roles"].items():
            self.roles.setdefault(a, role)
        self.hlp_family = meta["hlp"]
        self.set_wallets(lb, logger_top, meta["ext"])
        labels = defaultdict(int)
        for w in self.wallets.values():
            labels[w["label"]] += 1
        log(f"tracking {len(self.wallets)} wallets ({dict(labels)}); logger list: {len(logger_top)}")

    # ------------------------------------------------------------------ liquidations

    def on_liqs(self, liqs, recv):
        for venue, coin, side, px, usd, ts in liqs:
            key = (venue, coin, side, ts, round(usd))
            if key in self.liq_seen:
                continue
            if len(self.liq_seen_q) == self.liq_seen_q.maxlen:
                self.liq_seen.discard(self.liq_seen_q[0])
            self.liq_seen_q.append(key)
            self.liq_seen.add(key)
            late = recv - ts / 1000.0 > self.cfg.liq_max_lag_sec
            m = self.liq_min[(int(ts // 60000) * 60, venue, coin, side, late)]
            m[0] += usd
            m[1] += 1
            self.counters["liqs_late" if late else "liqs"] += 1
            if late:
                continue                     # published long after the fact: statistics only, never a burst
            for b in self.liq.add(coin, side, usd, ts / 1000.0, venue, tracked=coin in self.coin_set):
                ev = {"kind": "liq_burst", "venue": "multi", "coin": b["coin"], "side": b["side"],
                      "usd": round(b["usd"]), "n": b["n"], "max_usd": round(b["max_usd"]), "venues": b["venues"],
                      "window_s": b["window_s"], "thr": round(b["thr"]), "ts": iso(b["t1"])}
                self.emit(ev, self.cfg.liq_tg.of(b["coin"]))

    def flush_liq_minutes(self, force=False):
        now = self.clock()
        cut = int(now // 60) * 60 - 60
        rows = [(k, v) for k, v in self.liq_min.items() if force or k[0] < cut or k[4]]
        if not rows:
            return
        path = self._path(f"liq_1m_{datetime.fromtimestamp(now, timezone.utc):%Y-%m-%d}.csv")
        try:
            new = not os.path.exists(path)
            with open(path, "a", newline="") as f:
                wr = csv.writer(f)
                if new:
                    wr.writerow(["minute", "venue", "coin", "side_liquidated", "usd", "n", "late"])
                for k, v in sorted(rows):
                    wr.writerow([iso(k[0])[:16] + "Z", k[1], k[2], k[3], round(v[0]), v[1], int(k[4])])
        except OSError as e:
            log(f"liq csv write failed: {e}")
        for k, _ in rows:
            del self.liq_min[k]

    async def liq_csv_loop(self):
        """Alternative liquidation source: tail the CSV written by loggers/liq_logger.py."""
        tail = LiqCsvTail(os.path.join(self.cfg.state_dir, "liq"), self.okx_ctvals)
        while not self.stop.is_set():
            try:
                liqs = tail.poll(self.clock())
                if liqs:
                    self.on_liqs(liqs, self.clock())
            except Exception as e:
                self.counters["liq_csv_err"] += 1
                if self.counters["liq_csv_err"] <= 3:
                    log(f"liq csv tail error: {e!r}")
            await self._sleep(2.0)

    # ------------------------------------------------------------------ feeds

    def _handle_hl(self, raw):
        self.on_trades(feeds.parse_hl(json.loads(raw)), self.clock())

    def _handle_okx(self, raw):
        if raw == "pong":
            return
        trades, liqs = feeds.parse_okx(json.loads(raw), self.okx_ctvals)
        if trades:
            self.on_trades(trades, self.clock())
        if liqs and self.cfg.liq_source == "ws":
            self.on_liqs(liqs, self.clock())

    def _handle_binance(self, raw):
        trades, liqs = feeds.parse_binance(json.loads(raw))
        if trades:
            self.on_trades(trades, self.clock())
        if liqs and self.cfg.liq_source == "ws":
            self.on_liqs(liqs, self.clock())

    def _handle_bybit(self, raw):
        trades, liqs = feeds.parse_bybit(json.loads(raw))
        if trades:
            self.on_trades(trades, self.clock())
        if liqs and self.cfg.liq_source == "ws":
            self.on_liqs(liqs, self.clock())

    async def okx_feed(self):
        while not self.okx_ctvals and not self.stop.is_set():
            try:
                self.okx_ctvals = await asyncio.wait_for(asyncio.to_thread(feeds.okx_ctvals), 40)
            except Exception as e:
                self.sources["okx"].last_error = f"instruments: {type(e).__name__}"
                self.sources["okx"].errors += 1
                await self._sleep(30)
        liq = self.cfg.liq_source == "ws"
        await feeds.ws_forever(self.sources["okx"], feeds.OKX_WS, lambda: feeds.okx_subscriptions(self.coins, liq),
                               self._handle_okx, self.stop, ping="ping", ping_every=20, log=log)

    def feed_tasks(self):
        cfg, liq = self.cfg, self.cfg.liq_source == "ws"
        out = []
        if "hl" in self.sources:
            out.append(feeds.ws_forever(self.sources["hl"], feeds.HL_WS, lambda: feeds.hl_subscriptions(self.coins),
                                        self._handle_hl, self.stop, ping=json.dumps({"method": "ping"}),
                                        ping_every=30, log=log))
            out += [self.wallets_loop(), self.roles_loop()]
        if "okx" in self.sources:
            out.append(self.okx_feed())
        if "binance" in self.sources:
            out.append(feeds.ws_forever(self.sources["binance"], feeds.binance_url(self.coins, liq), lambda: [],
                                        self._handle_binance, self.stop, max_backoff=300, log=log))
        if "bybit" in self.sources:
            out.append(feeds.ws_forever(self.sources["bybit"], feeds.BYBIT_WS,
                                        lambda: feeds.bybit_subscriptions(self.coins, liq), self._handle_bybit,
                                        self.stop, ping=json.dumps({"op": "ping"}), ping_every=20,
                                        max_backoff=300, log=log))
        if cfg.liq_source == "csv":
            out.append(self.liq_csv_loop())
        return out

    # ------------------------------------------------------------------ market (OI / funding)

    def on_market(self, venue, data, now):
        for coin, x in data.items():
            if not x:
                continue
            px, oi = x.get("px"), x.get("oi_coins")
            rate, ih = x.get("rate"), x.get("interval_h")
            self.market[f"{venue}:{coin}"] = {"px": px, "oi_coins": oi, "oi_usd": round(oi * px) if oi and px else None,
                                              "rate": rate, "interval_h": ih, "apr": funding_apr(rate, ih),
                                              "ts": round(now)}
            j = self.oi.update(venue, coin, now, oi, px)
            if j:
                ev = dict(j, kind="oi_jump", usd=round(abs(j["d_usd"])), d_usd=round(j["d_usd"]),
                          oi_usd=round(j["oi_usd"]), pct=round(j["pct"], 3), px_pct=round(j["px_pct"], 3))
                self.emit(ev, self.cfg.oi_tg_pct, magnitude=abs(j["pct"]))
            f = self.fund.update(venue, coin, rate, ih, now)
            if f:
                ev = dict(f, kind="funding_extreme", apr=round(f["apr"], 2))
                self.emit(ev, self.cfg.funding_tg_apr, magnitude=abs(f["apr"]))

    async def market_loop(self):
        fns = {"hl": feeds.hl_market, "okx": feeds.okx_market, "bingx": feeds.bingx_market}
        last_hist = 0.0
        while not self.stop.is_set():
            t0 = self.clock()
            for venue, src in self.rest.items():
                try:
                    if venue == "hl":
                        await self.budget.take(20)
                    data = await asyncio.wait_for(asyncio.to_thread(fns[venue], self.coins), 45)
                    src.msgs += 1
                    src.last_msg = time.time()
                    src.connected = True
                    self.on_market(venue, data, self.clock())
                except Exception as e:
                    src.errors += 1
                    src.connected = False
                    src.last_error = f"{type(e).__name__}: {str(e)[:100]}"
            try:
                write_json_atomic(self._path("market_last.json"), {"ts": self.clock(), "market": self.market})
                if self.clock() - last_hist >= 3600:
                    last_hist = self.clock()
                    self.append_market_hist()
            except OSError as e:
                log(f"market write failed: {e}")
            await self._sleep(max(5.0, self.cfg.oi_poll_sec - (self.clock() - t0)))

    def append_market_hist(self):
        now = self.clock()
        path = self._path(f"market_{datetime.fromtimestamp(now, timezone.utc):%Y-%m}.csv")
        new = not os.path.exists(path)
        with open(path, "a", newline="") as f:
            wr = csv.writer(f)
            if new:
                wr.writerow(["ts", "venue", "coin", "px", "oi_coins", "oi_usd", "funding_rate", "interval_h", "apr"])
            for key, m in sorted(self.market.items()):
                venue, coin = key.split(":", 1)
                wr.writerow([iso(now)[:19] + "Z", venue, coin, m.get("px"), m.get("oi_coins"), m.get("oi_usd"),
                             m.get("rate"), m.get("interval_h"), None if m.get("apr") is None else round(m["apr"], 2)])

    def append_whale_agg(self):
        """Per-coin net exposure of tracked wallets, split by label (all / directional = without 'mm')."""
        now = self.clock()
        # wallets discovered from trades join and leave all the time: they are not part of the aggregate
        members = sorted((a, w.get("label") == "mm") for a, w in self.wallets.items() if w["src"] != "found")
        sig = hashlib.sha1(json.dumps(members).encode()).hexdigest()[:12]
        if sig != self.agg_sig:          # the group changed: net values before and after are not comparable
            self.agg_sig = sig
            self.agg_rev += 1
        agg = defaultdict(lambda: [0.0, 0.0, 0, 0, 0.0])
        px = {}
        for w in self.wallets.values():
            if w["src"] == "found":
                continue
            groups = ("all",) if w.get("label") == "mm" else ("all", "dir")
            for coin, (szi, usd) in (w.get("positions") or {}).items():
                if szi and w["last_poll"] >= px.get(coin, (0.0, 0.0))[1]:
                    px[coin] = (usd / abs(szi), w["last_poll"])       # price from the freshest snapshot
                for g in groups:
                    a = agg[(coin, g)]
                    a[4] += szi
                    if szi > 0:
                        a[0] += usd
                        a[2] += 1
                    else:
                        a[1] += usd
                        a[3] += 1
        if not agg:
            return
        path = self._path(f"hl_agg_{datetime.fromtimestamp(now, timezone.utc):%Y-%m}.csv")
        new = not os.path.exists(path)
        with open(path, "a", newline="") as f:
            wr = csv.writer(f)
            if new:
                wr.writerow(["ts", "coin", "grp", "net_usd", "long_usd", "short_usd", "n_long", "n_short", "net_coins",
                             "px", "rev"])
            for (coin, g), a in sorted(agg.items(), key=lambda kv: -(kv[1][0] + kv[1][1])):
                if a[0] + a[1] >= 1e6 or coin in self.coin_set:
                    wr.writerow([iso(now)[:19] + "Z", coin, g, round(a[0] - a[1]), round(a[0]), round(a[1]), a[2], a[3],
                                 f"{a[4]:.8g}", f"{px.get(coin, (0.0, 0.0))[0]:.8g}", self.agg_rev])

    # ------------------------------------------------------------------ housekeeping loops

    async def _sleep(self, sec):
        try:
            await asyncio.wait_for(self.stop.wait(), timeout=sec)
        except asyncio.TimeoutError:
            pass

    async def flush_loop(self):
        while not self.stop.is_set():
            try:
                self.flush_clusters()
            except Exception as e:
                log(f"flush error: {e!r}")
            await self._sleep(0.25)

    async def send(self, text):
        try:
            return await asyncio.wait_for(asyncio.to_thread(self.sender.send, text), 60)
        except Exception as e:          # Telegram must never stop the service
            self.counters["tg_fail"] += 1
            log(f"telegram send failed: {type(e).__name__}")
            return False

    async def router_loop(self):
        mute_file = self._path("MUTE")
        while not self.stop.is_set():
            self.router.muted = os.path.exists(mute_file)
            text = self.router.tick(self.clock())
            if text:
                ok = await self.send(text)
                self.counters["tg_ok" if ok else "tg_not_sent"] += 1
            await self._sleep(1.0)

    def heartbeat(self):
        now = self.clock()
        thr = {}
        for c in self.coins[:6]:
            for v in self.sources:
                t = self.thr.get(v, c, now)
                thr[f"{v}:{c}"] = [round(t["detect"]), round(t["notify"]), t["n"]]
        labels = defaultdict(int)
        for w in self.wallets.values():
            labels[w["label"]] += 1
        return {"ts": round(now, 1), "iso": iso(now), "uptime_s": round(now - self.started),
                "pid": os.getpid(), "rss_mb": round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024, 1),
                "cpu_s": round(sum(os.times()[:2]), 1),
                "sources": {n: s.snapshot(now) for n, s in list(self.sources.items()) + [
                    (k + "_rest", v) for k, v in self.rest.items()]},
                "counters": dict(self.counters), "router": dict(self.router.stats),
                "telegram": {"mode": self.sender.mode, "sent": self.sender.sent, "failed": self.sender.failed},
                "events_written": self.events.written, "events_bytes": self.events.bytes,
                "wallets": {"tracked": len(self.wallets), "labels": dict(labels),
                            "with_positions": sum(1 for w in self.wallets.values() if w.get("npos"))},
                "thresholds": thr, "pending_clusters": len(self.agg_hl.pending) + len(self.agg_cex.pending)}

    async def health_loop(self):
        cfg = self.cfg
        last_save = last_agg = last_log = self.clock()
        while not self.stop.is_set():
            await self._sleep(cfg.heartbeat_sec)
            now = self.clock()
            try:
                self.flush_liq_minutes()
                hb = self.heartbeat()
                write_json_atomic(self._path("heartbeat.json"), hb)
                if now - last_log >= 300:
                    last_log = now
                    c = self.counters
                    log(f"alive: trades {c['trades']}, clusters {c['clusters']}, events {self.events.written}, "
                        f"tg sent {self.sender.sent}, polls {c['polls']}, rss {hb['rss_mb']} MB, "
                        + ", ".join(f"{n}={'up' if s.connected else 'DOWN'}" for n, s in self.sources.items()))
                if now - last_save >= 300:
                    last_save = now
                    self.save_state()
                polled = bool(self.wallets) and all(w["npos"] is not None for w in self.wallets.values())
                if now - last_agg >= 900 or (not self.first_agg and polled):
                    last_agg = now
                    self.first_agg = self.first_agg or polled
                    self.append_whale_agg()
                self.budget.recover()
                await self.check_sources(now)
            except Exception as e:
                log(f"health loop error: {e!r}")

    async def check_sources(self, now):
        """One Telegram note when a feed has been silent for 10 minutes, one when it is back."""
        for name, s in self.sources.items():
            silent = now - (s.last_msg or self.started)
            if silent > max(600.0, self.cfg.stale_sec) and not self.down_alerted.get(name):
                self.down_alerted[name] = now
                text = (f"источник {name} молчит {silent / 60:.0f} мин "
                        f"({s.last_error or 'нет данных'}); события этой площадки сейчас не отслеживаются")
                self.events.write({"kind": "service", "what": "source_down", "venue": name, "text": text,
                                   "ts": iso(now), "v": SCHEMA_VERSION}, now)
                await self.send("[whale monitor] " + text)
            elif silent < 60 and self.down_alerted.get(name):
                gap = now - self.down_alerted.pop(name)
                text = f"источник {name} снова работает (перерыв около {gap / 60:.0f} мин)"
                self.events.write({"kind": "service", "what": "source_up", "venue": name, "text": text,
                                   "ts": iso(now), "v": SCHEMA_VERSION}, now)
                await self.send("[whale monitor] " + text)

    # ------------------------------------------------------------------ run

    async def run(self, duration=None):
        now = self.clock()
        self.events.write({"kind": "service", "what": "start", "ts": iso(now), "v": SCHEMA_VERSION,
                           "coins": self.coins, "venues": list(self.sources)}, now)
        log(f"whale monitor started: coins={' '.join(self.coins)} venues={' '.join(self.sources)} "
            f"telegram={self.sender.mode} state={self.out}")
        loop = asyncio.get_running_loop()
        for sig in (signal.SIGTERM, signal.SIGINT):
            try:
                loop.add_signal_handler(sig, self.stop.set)
            except (NotImplementedError, RuntimeError):
                pass
        coros = self.feed_tasks() + [self.flush_loop(), self.router_loop(), self.health_loop()]
        if self.rest:
            coros.append(self.market_loop())
        tasks = [asyncio.ensure_future(self._guard(c)) for c in coros]
        if duration:
            await self._sleep(duration)
            self.stop.set()
        else:
            await self.stop.wait()
        log("stopping...")
        done, pending = await asyncio.wait(tasks, timeout=10)
        for t in pending:
            t.cancel()
        await asyncio.gather(*pending, return_exceptions=True)
        if self.tasks:
            await asyncio.wait(list(self.tasks), timeout=5)
        try:
            self.flush_clusters(force=True)
            self.flush_liq_minutes(force=True)
            text = self.router.tick(self.clock() + self.cfg.tg_batch_sec + 1)   # send what is still queued
            if text:
                await self.send(text)
            self.append_whale_agg()
            self.save_state()
            now = self.clock()
            write_json_atomic(self._path("heartbeat.json"), dict(self.heartbeat(), stopped=True))
            self.events.write({"kind": "service", "what": "stop", "ts": iso(now), "v": SCHEMA_VERSION}, now)
        except Exception as e:
            log(f"shutdown error: {e!r}")
        log("stopped")

    async def _guard(self, coro):
        """A crashed loop is logged and the service keeps running with the remaining loops."""
        try:
            await coro
        except asyncio.CancelledError:
            pass
        except Exception as e:
            self.counters["loop_crash"] += 1
            log(f"loop crashed: {e!r}")


class LiqCsvTail:
    """Tail of loggers/liq_logger.py output. Columns are read by header name, unknown ones are ignored.

    Logger v2 writes liq_YYYY-MM-DD.csv, or liq_YYYY-MM-DD_v2.csv when the day file was started by the v1
    logger; both are followed. v1 rows (no "v" column) of Bybit have the side inverted (see liq_logger.py):
    they are flipped here.
    """

    def __init__(self, liq_dir, okx_ctvals=None):
        self.dir, self.ctvals = liq_dir, okx_ctvals if okx_ctvals is not None else {}
        self.files = {}              # path -> [position, header]
        self.started = False

    def poll(self, now):
        day = f"{datetime.fromtimestamp(now, timezone.utc):%Y-%m-%d}"
        out = []
        for path in (os.path.join(self.dir, f"liq_{day}.csv"), os.path.join(self.dir, f"liq_{day}_v2.csv")):
            if not os.path.exists(path):
                continue
            st = self.files.get(path)
            with open(path, newline="") as f:
                head = f.readline()
                if not head.endswith("\n"):
                    continue
                if st is None:
                    # files that exist at start-up are read from their end (old rows are not live);
                    # files created later (date rollover) are read from the first row
                    st = self.files[path] = [f.tell() if self.started else os.path.getsize(path),
                                             next(csv.reader([head]))]
                f.seek(st[0])
                while True:
                    line = f.readline()
                    if not line or not line.endswith("\n"):
                        break
                    st[0] = f.tell()
                    try:
                        rec = self.parse_row(dict(zip(st[1], next(csv.reader([line])))))
                        if rec:
                            out.append(rec)
                    except Exception:
                        continue
        self.started = True
        for p in [p for p in self.files if day not in p]:
            del self.files[p]
        return out

    def parse_row(self, row):
        venue = (row.get("exchange") or "").lower()
        sym = row.get("symbol") or ""
        side = row.get("side_liquidated")
        if side not in ("long", "short") or not venue:
            return None
        if venue == "bybit" and not row.get("v"):
            side = "short" if side == "long" else "long"
        px, qty = float(row.get("price") or 0), float(row.get("qty") or 0)
        usd = float(row["usd"]) if row.get("usd") not in (None, "") else None
        coin = feeds.okx_coin(sym) if venue == "okx" else feeds._strip_quote(sym.split("_")[0])
        if usd is None:
            cv = self.ctvals.get(sym)
            if cv is None:
                return None
            usd = qty * cv[0] * px if cv[1] != "inverse" else qty * cv[0]
        ts = row.get("event_ts") or row.get("recv_ts")
        try:
            ts_ms = float(ts)
        except (TypeError, ValueError):
            try:
                ts_ms = datetime.fromisoformat(str(ts).replace("Z", "+00:00")).timestamp() * 1000
            except ValueError:
                return None
        if ts_ms < 1e11:
            ts_ms *= 1000
        return (venue, coin, side, px, usd, int(ts_ms))


# ------------------------------------------------------------------ CLI helpers

async def check(cfg):
    """One-shot connectivity report: which sources work from THIS machine."""
    import websockets
    ok = {}

    async def ws_probe(name, url, subs, want):
        try:
            async with websockets.connect(url, ping_interval=None, open_timeout=15, close_timeout=3) as ws:
                for m in subs:
                    await ws.send(m)
                t0 = time.time()
                while time.time() - t0 < 15:
                    raw = await asyncio.wait_for(ws.recv(), timeout=15)
                    if want(raw):
                        return True, "data received"
                return False, "connected, but no trade data in 15 s"
        except Exception as e:
            return False, f"{type(e).__name__}: {str(e)[:120]}"

    coins = cfg.coins[:2]
    probes = {
        "hl ws": ws_probe("hl", feeds.HL_WS, feeds.hl_subscriptions(coins), lambda r: '"trades"' in r and '"px"' in r),
        "okx ws": ws_probe("okx", feeds.OKX_WS, feeds.okx_subscriptions(coins, False), lambda r: '"tradeId"' in r),
        "binance ws": ws_probe("binance", feeds.binance_url(coins, False), [], lambda r: "aggTrade" in r),
        "bybit ws": ws_probe("bybit", feeds.BYBIT_WS, feeds.bybit_subscriptions(coins, False),
                             lambda r: "publicTrade" in r and '"data"' in r),
    }
    for name, res in zip(probes, await asyncio.gather(*probes.values())):
        ok[name] = res
    for name, fn in (("hl rest", lambda: len(feeds.hl_market(coins))), ("okx rest", lambda: len(feeds.okx_market(coins))),
                     ("bingx rest", lambda: len(feeds.bingx_market(coins))),
                     ("hl leaderboard", lambda: hl.fetch_leaderboard(5)["rows"])):
        try:
            ok[name] = (True, f"ok ({await asyncio.wait_for(asyncio.to_thread(fn), 120)})")
        except Exception as e:
            ok[name] = (False, f"{type(e).__name__}: {str(e)[:120]}")
    tg = notify.from_config(cfg)
    ok["telegram"] = (tg.configured, "token and chat id are set" if tg.configured else "TELEGRAM_BOT_TOKEN / TELEGRAM_CHAT_ID not set")
    for name, (good, note) in ok.items():
        print(f"{'OK  ' if good else 'FAIL'} {name:15s} {note}")
    return all(v[0] for k, v in ok.items() if k.split()[0] in ("hl", "okx"))


def smoke_config(cfg):
    """Low thresholds so that a few minutes of a quiet market still exercise every path."""
    cfg.floors = CoinMap.parse("BTC:60000 ETH:40000", 15000)
    cfg.tg_floors = CoinMap.parse("BTC:120000 ETH:80000", 30000)
    cfg.min_samples, cfg.cold_mult = 50, 1.0
    cfg.tg_cooldown_sec, cfg.tg_batch_sec, cfg.tg_max_per_hour, cfg.tg_busy_mult = 20.0, 15.0, 60, 1.0
    cfg.pos_min_usd, cfg.pos_tg_usd, cfg.pos_cooldown_sec = 20_000.0, 50_000.0, 30.0
    cfg.liq_floors = CoinMap.parse("ALL:500", 200)
    cfg.liq_tg = CoinMap.parse("ALL:1000", 500)
    cfg.liq_max_lag_sec = 120.0
    cfg.oi_window_min, cfg.oi_pct, cfg.oi_tg_pct, cfg.oi_min_usd, cfg.oi_poll_sec = 1.0, 0.02, 0.05, 10_000.0, 20.0
    cfg.funding_apr, cfg.funding_tg_apr = 3.0, 8.0
    cfg.heartbeat_sec = 10.0
    cfg.include_mm = True
    cfg.discover_min_acct = 50_000.0
    cfg.tg_stub = "stdout"
    return cfg


async def smoke(cfg, seconds):
    cfg = smoke_config(cfg)
    sender = notify.from_config(cfg)
    mon = Monitor(cfg, sender)
    await mon.run(duration=seconds)
    hb = mon.heartbeat()
    kinds = {k[3:]: v for k, v in mon.counters.items() if k.startswith("ev_")}
    print("\n===== SMOKE SUMMARY =====")
    print(json.dumps({"seconds": seconds, "sources": hb["sources"], "trades": mon.counters["trades"],
                      "clusters": mon.counters["clusters"], "events_by_kind": kinds, "router": hb["router"],
                      "telegram_stub_messages": sender.sent, "wallets": hb["wallets"], "rss_mb": hb["rss_mb"],
                      "cpu_s": hb["cpu_s"], "events_bytes": hb["events_bytes"],
                      "liqs": mon.counters["liqs"], "liqs_late": mon.counters["liqs_late"],
                      "polls": mon.counters["polls"]}, indent=1, default=str))
    need = {"hl msgs": hb["sources"].get("hl", {}).get("msgs", 0) > 0,
            "okx msgs": hb["sources"].get("okx", {}).get("msgs", 0) > 0,
            "hl_trade events": kinds.get("hl_trade", 0) > 0, "cex_print events": kinds.get("cex_print", 0) > 0,
            "telegram stub got messages": sender.sent > 0, "wallet polls": mon.counters["polls"] > 0}
    for k, v in need.items():
        print(("PASS " if v else "FAIL ") + k)
    return all(need.values())


def main(argv=None):
    load_env()
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--check", action="store_true", help="connectivity check of every source, then exit")
    ap.add_argument("--test-telegram", action="store_true", help="send one test message, then exit")
    ap.add_argument("--smoke", type=float, metavar="SEC", help="live run with low thresholds, Telegram to stdout")
    ap.add_argument("--state-dir", help="override WHALES_STATE_DIR")
    ap.add_argument("--stub", action="store_true", help="print Telegram messages instead of sending")
    a = ap.parse_args(argv)
    cfg = Config.from_env()
    if a.state_dir:
        cfg.state_dir = a.state_dir
    if a.stub:
        cfg.tg_stub = "stdout"
    if a.check:
        sys.exit(0 if asyncio.run(check(cfg)) else 1)
    if a.test_telegram:
        tg = notify.from_config(cfg)
        ok = tg.send("Whale monitor: тестовое сообщение. Если вы его видите, Telegram настроен верно.")
        print("sent" if ok else f"NOT sent ({tg.last_error or 'TELEGRAM_BOT_TOKEN / TELEGRAM_CHAT_ID not set'})")
        sys.exit(0 if ok else 1)
    if a.smoke:
        sys.exit(0 if asyncio.run(smoke(cfg, a.smoke)) else 1)
    sender = notify.from_config(cfg)
    if sender.mode == "off":
        log("Telegram is not configured: events are only written to the log files")

    async def amain():
        await Monitor(cfg, sender).run()
    asyncio.run(amain())


if __name__ == "__main__":
    main()
