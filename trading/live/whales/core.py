"""Pure logic of the whale monitor: no network, no clock of its own (time is passed in), fully unit-testable.

    RollingQuantile   trailing-24h distribution of trade sizes in fixed memory (hourly log-spaced histograms)
    ThresholdBook     dynamic "what is large" per venue+coin: detection quantile and Telegram rate threshold
    FillAggregator    merges fills of one taker (or one same-side burst on a CEX) into a single event
    PositionTracker   turns consecutive wallet snapshots into opened/increased/reduced/closed/flipped events
    BurstDetector     liquidation bursts in a sliding window
    OIJumpDetector    open-interest jumps
    FundingWatch      funding extremes
    AlertRouter       anti-spam: quiet thresholds, cooldowns, batching, hourly cap
    render_event      Russian, descriptive (never advisory) text of an event
"""
import math
from collections import defaultdict, deque

SCHEMA_VERSION = 1
DISCLAIMER = "Наблюдение, не торговый сигнал."


# ------------------------------------------------------------------ rolling quantile

class RollingQuantile:
    """Distribution of positive values over a trailing window, in fixed memory.

    Values go into log-spaced bins (per_decade bins per factor of 10, i.e. ~10% resolution at 24) inside
    time buckets of bucket_s seconds; buckets older than window_s are dropped. Memory does not depend on
    the number of samples.
    """

    def __init__(self, window_s=86400, bucket_s=3600, lo=10.0, hi=1e10, per_decade=24):
        self.window_s, self.bucket_s, self.lo, self.per_decade = window_s, bucket_s, lo, per_decade
        self.nb = int(round(math.log10(hi / lo) * per_decade))
        self.buckets = {}  # bucket id -> list of counts

    def _bin(self, v):
        i = int(math.log10(v / self.lo) * self.per_decade)
        return 0 if i < 0 else self.nb - 1 if i >= self.nb else i

    def _edge(self, i):
        return self.lo * 10 ** (i / self.per_decade)

    def _first_live(self, now):
        return int(now // self.bucket_s) - int(self.window_s // self.bucket_s)

    def add(self, ts, v):
        if not (v > 0) or v != v:
            return
        b = int(ts // self.bucket_s)
        arr = self.buckets.get(b)
        if arr is None:
            arr = self.buckets[b] = [0] * self.nb
            first = self._first_live(ts)
            for old in [k for k in self.buckets if k < first]:
                del self.buckets[old]
        arr[self._bin(v)] += 1

    def _merged(self, now):
        first = self._first_live(now)
        out = [0] * self.nb
        for b, arr in self.buckets.items():
            if b >= first:
                for i, c in enumerate(arr):
                    if c:
                        out[i] += c
        return out

    def count(self, now):
        first = self._first_live(now)
        return sum(sum(arr) for b, arr in self.buckets.items() if b >= first)

    def coverage(self, now):
        """Fraction of the window for which we have data (0..1)."""
        first = self._first_live(now)
        live = [b for b in self.buckets if b >= first]
        if not live:
            return 0.0
        return max(0.0, min(1.0, (now - min(live) * self.bucket_s) / self.window_s))

    def top_k_value(self, k, now):
        """Value v such that about k samples of the window are >= v (None when the window is empty)."""
        hist = self._merged(now)
        n = sum(hist)
        if n == 0:
            return None
        k = max(1.0, min(float(k), float(n)))
        acc = 0.0
        for i in range(self.nb - 1, -1, -1):
            c = hist[i]
            if not c:
                continue
            if acc + c >= k:
                frac = (k - acc) / c           # share of this bin that lies above v
                return self._edge(i + 1) * (self._edge(i) / self._edge(i + 1)) ** frac
            acc += c
        return self.lo

    def quantile(self, q, now):
        n = self.count(now)
        if n == 0:
            return None
        return self.top_k_value(n * (1.0 - q), now)

    def dump(self):
        return {"window_s": self.window_s, "bucket_s": self.bucket_s, "lo": self.lo, "per_decade": self.per_decade,
                "nb": self.nb, "buckets": {str(b): {str(i): c for i, c in enumerate(arr) if c}
                                           for b, arr in self.buckets.items()}}

    @classmethod
    def load(cls, d):
        rq = cls(d.get("window_s", 86400), d.get("bucket_s", 3600), d.get("lo", 10.0), per_decade=d.get("per_decade", 24))
        rq.nb = int(d.get("nb", rq.nb))
        for b, sparse in (d.get("buckets") or {}).items():
            arr = [0] * rq.nb
            for i, c in sparse.items():
                if 0 <= int(i) < rq.nb:
                    arr[int(i)] = int(c)
            rq.buckets[int(b)] = arr
        return rq


class ThresholdBook:
    """Dynamic thresholds per (venue, coin).

    detect  = max(floor, q-quantile of clustered trade notional over the trailing 24h)
    notify  = max(tg_floor, size that occurred about tg_per_day times in the trailing 24h, detect)
    While fewer than min_samples samples exist the threshold is "cold": floor * cold_mult.
    """

    def __init__(self, q, floors, tg_floors, tg_per_day, min_samples=2000, cold_mult=3.0):
        self.q, self.floors, self.tg_floors, self.tg_per_day = q, floors, tg_floors, tg_per_day
        self.min_samples, self.cold_mult = min_samples, cold_mult
        self.rq = {}

    def _rq(self, venue, coin):
        key = f"{venue}:{coin}"
        r = self.rq.get(key)
        if r is None:
            r = self.rq[key] = RollingQuantile()
        return r

    def observe(self, venue, coin, ts, usd):
        self._rq(venue, coin).add(ts, usd)

    def get(self, venue, coin, now):
        r = self._rq(venue, coin)
        n = r.count(now)
        floor, tg_floor = self.floors.of(coin), self.tg_floors.of(coin)
        if n < self.min_samples:
            detect = max(floor * self.cold_mult, r.quantile(self.q, now) or 0.0)
            return {"detect": detect, "notify": max(tg_floor, detect), "n": n, "warm": False}
        detect = max(floor, r.quantile(self.q, now))
        k = max(1.0, self.tg_per_day * r.coverage(now))
        notify = max(tg_floor, detect, r.top_k_value(k, now))
        return {"detect": detect, "notify": notify, "n": n, "warm": True}

    def dump(self):
        return {k: r.dump() for k, r in self.rq.items()}

    def load(self, d):
        for k, v in (d or {}).items():
            try:
                self.rq[k] = RollingQuantile.load(v)
            except Exception:
                continue


# ------------------------------------------------------------------ fill aggregation

class Cluster:
    __slots__ = ("venue", "coin", "side", "taker", "usd", "sz", "n", "t0", "t1", "px0", "px1", "hi", "lo",
                 "makers", "recv0", "recv1")

    def __init__(self, venue, coin, side, taker, px, sz, ts_ms, recv):
        self.venue, self.coin, self.side, self.taker = venue, coin, side, taker
        self.usd, self.sz, self.n = px * sz, sz, 1
        self.t0 = self.t1 = ts_ms
        self.px0 = self.px1 = self.hi = self.lo = px
        self.makers = None
        self.recv0 = self.recv1 = recv

    def add(self, px, sz, ts_ms, recv):
        self.usd += px * sz
        self.sz += sz
        self.n += 1
        if ts_ms > self.t1:
            self.t1 = ts_ms
        self.px1 = px
        if px > self.hi:
            self.hi = px
        if px < self.lo:
            self.lo = px
        self.recv1 = recv

    def add_maker(self, maker, usd, cap=64):
        if maker is None:
            return
        if self.makers is None:
            self.makers = {}
        if maker in self.makers or len(self.makers) < cap:
            self.makers[maker] = self.makers.get(maker, 0.0) + usd

    @property
    def vwap(self):
        return self.usd / self.sz if self.sz else self.px1


class FillAggregator:
    """Merge fills with the same key into one cluster.

    A fill joins the open cluster of its key when its exchange timestamp is within gap_ms of the cluster's
    last fill and the cluster is younger than max_ms; otherwise the old cluster is closed and a new one
    starts. flush() closes clusters that stayed silent (measured on the local receive clock).
    Hyperliquid key = (coin, side, taker address) -> "one participant"; CEX key = (venue, coin, side) ->
    "one same-side burst" (no identities on a CEX: a cluster can be several participants).
    """

    def __init__(self, gap_ms, max_ms, max_pending=5000, grace_s=0.5):
        self.gap_ms, self.max_ms, self.max_pending, self.grace_s = gap_ms, max_ms, max_pending, grace_s
        self.pending = {}

    def add(self, key, venue, coin, side, taker, px, sz, ts_ms, recv, maker=None):
        """Returns the cluster closed by this fill (or None)."""
        closed = None
        c = self.pending.get(key)
        if c is not None and (ts_ms - c.t1 > self.gap_ms or ts_ms - c.t0 > self.max_ms or ts_ms < c.t0 - self.gap_ms):
            closed, c = c, None
        if c is None:
            if len(self.pending) >= self.max_pending and key not in self.pending:
                return closed  # bounded memory: refuse new keys until flush() frees space
            c = self.pending[key] = Cluster(venue, coin, side, taker, px, sz, ts_ms, recv)
        else:
            c.add(px, sz, ts_ms, recv)
        if maker is not None:
            c.add_maker(maker, px * sz)
        return closed

    def flush(self, recv_now, force=False):
        gap_s, max_s = self.gap_ms / 1000.0 + self.grace_s, self.max_ms / 1000.0 + self.grace_s
        out = []
        for key in [k for k, c in self.pending.items()
                    if force or recv_now - c.recv1 > gap_s or recv_now - c.recv0 > max_s]:
            out.append(self.pending.pop(key))
        return out


# ------------------------------------------------------------------ wallet positions

def parse_clearinghouse(st):
    """Hyperliquid clearinghouseState -> (account_value, {coin: position}). Tolerant to missing fields."""
    try:
        acct = float((st.get("marginSummary") or {}).get("accountValue") or 0)
    except (TypeError, ValueError):
        acct = 0.0
    pos = {}
    for ap in st.get("assetPositions") or []:
        p = ap.get("position") if isinstance(ap, dict) else None
        if not p:
            continue
        try:
            szi = float(p["szi"])
            val = abs(float(p.get("positionValue") or 0))
        except (KeyError, TypeError, ValueError):
            continue
        if szi == 0:
            continue

        def num(x):
            try:
                return float(x)
            except (TypeError, ValueError):
                return None
        pos[p["coin"]] = {"szi": szi, "usd": val, "px": val / abs(szi) if szi else None,
                          "entry": num(p.get("entryPx")), "liq": num(p.get("liquidationPx")),
                          "lev": (p.get("leverage") or {}).get("value"), "upnl": num(p.get("unrealizedPnl"))}
    return acct, pos


def classify_change(old, new):
    """old/new signed sizes -> opened | closed | flipped | increased | reduced | None"""
    if old == new:
        return None
    if old == 0:
        return "opened"
    if new == 0:
        return "closed"
    if (old > 0) != (new > 0):
        return "flipped"
    return "increased" if abs(new) > abs(old) else "reduced"


class PositionTracker:
    """Detects position changes of tracked wallets from consecutive snapshots.

    The change is measured in COINS against a per-coin baseline (the size at the last reported event, or
    the first snapshot), so price moves alone never produce an event and a slow TWAP accumulates into one
    event per cooldown instead of one per poll.
    """

    def __init__(self, min_usd, cooldown_s):
        self.min_usd, self.cooldown_s = min_usd, cooldown_s
        self.base = {}       # addr -> {coin: [szi, ts, px]}
        self.last_event = {}  # (addr, coin) -> ts

    def forget(self, addr):
        self.base.pop(addr, None)
        for k in [k for k in self.last_event if k[0] == addr]:
            del self.last_event[k]

    def update(self, addr, positions, now):
        base = self.base.get(addr)
        if base is None:
            self.base[addr] = {c: [p["szi"], now, p["px"]] for c, p in positions.items()}
            return []
        out = []
        for coin in set(base) | set(positions):
            b = base.get(coin)
            p = positions.get(coin)
            old = b[0] if b else 0.0
            new = p["szi"] if p else 0.0
            action = classify_change(old, new)
            if action is None:
                continue
            px = (p["px"] if p else None) or (b[2] if b else None)
            if not px:
                continue
            delta_usd = abs(new - old) * px
            if delta_usd < self.min_usd:
                if b is None:           # small new position: remember it so that later growth is "increased"
                    base[coin] = [new, now, px]
                elif not p:
                    del base[coin]      # small position closed
                continue
            last = self.last_event.get((addr, coin))
            if action in ("increased", "reduced") and last is not None and now - last < self.cooldown_s:
                continue                # keep the baseline: the change keeps accumulating
            out.append({"addr": addr, "coin": coin, "action": action,
                        "old_szi": old, "new_szi": new, "px": px,
                        "delta_usd": delta_usd, "old_usd": abs(old) * px, "new_usd": abs(new) * px,
                        "side": "long" if (new or old) > 0 else "short",
                        "side_before": None if old == 0 else ("long" if old > 0 else "short"),
                        "flow": "buy" if new > old else "sell",
                        "entry": p["entry"] if p else None, "liq": p["liq"] if p else None,
                        "lev": p["lev"] if p else None, "since_s": now - b[1] if b else None})
            self.last_event[(addr, coin)] = now
            if p:
                base[coin] = [new, now, px]
            else:
                base.pop(coin, None)
        if len(self.last_event) > 20000:
            cut = now - 2 * self.cooldown_s
            self.last_event = {k: v for k, v in self.last_event.items() if v > cut}
        return out

    def dump(self):
        return {"base": self.base}

    def load(self, d):
        for addr, coins in ((d or {}).get("base") or {}).items():
            try:
                self.base[addr] = {c: [float(v[0]), float(v[1]), float(v[2])] for c, v in coins.items()}
            except Exception:
                continue


def wallet_label(role=None, lb_account_value=None, month_vlm=None, day_vlm=None, mm_turnover=20.0,
                 forced_mm=False, maker_fills=0, two_sided=0.0, gross=None, acct=None):
    """mm | vault | trader. 'mm' is a heuristic label ("likely market maker / HFT"), never a fact.

    mm when any of:
      - listed by the operator (WHALES_MM_ADDRS) or a known protocol vault (HLP);
      - daily volume (30-day volume / 30) >= mm_turnover x max(open positions, perp account value): the book is
        turned over many times a day. Measured 2026-12-07 on 100 large active accounts: obvious HFT/MM sit at
        300-3000x, directional whales below 2x, so the default 20 leaves a wide margin on both sides;
      - the perp account is unknown/empty and 30-day volume >= 100 x leaderboard account value;
      - in our own stream it rests two-sided quotes (>= 300 maker fills, buys and sells balanced >= 50%).
    vault: Hyperliquid userRole says "vault" (a pooled account; shown as a label, not excluded).
    """
    if forced_mm:
        return "mm"
    daily = (month_vlm or 0.0) / 30.0 if month_vlm else (day_vlm or 0.0)
    book = max(gross or 0.0, acct or 0.0)
    if book > 0:
        if daily >= 1e6 and daily / book >= mm_turnover:
            return "mm"
    elif (lb_account_value or 0.0) > 0 and (month_vlm or 0.0) / lb_account_value >= 100.0:
        return "mm"
    if maker_fills >= 300 and two_sided >= 0.5:
        return "mm"
    return "vault" if role == "vault" else "trader"


# ------------------------------------------------------------------ liquidations / OI / funding

class BurstDetector:
    """Liquidation bursts: sum of liquidated USD per (coin, side) inside a sliding window.

    threshold = max(floor(coin), 95th percentile of this key's non-empty window sums over the trailing 24h).
    Fires once per burst; fires again only after cooldown_s or when the burst doubles.
    'ALL' is the sum over every coin.
    """

    def __init__(self, window_s, floors, cooldown_s=300.0, refire_mult=2.0, q=0.95, min_samples=100):
        self.window_s, self.floors, self.cooldown_s, self.refire_mult = window_s, floors, cooldown_s, refire_mult
        self.q, self.min_samples = q, min_samples
        self.win = defaultdict(deque)     # (coin, side) -> deque[(ts, usd, venue)]
        self.fired = {}                   # key -> (ts, usd)
        self.rq = {}                      # key -> RollingQuantile of tumbling-window sums
        self.tumble = {}                  # key -> [bucket_id, sum]

    def threshold(self, key, now):
        thr = self.floors.of(key[0])
        r = self.rq.get(key)
        if r is not None and r.count(now) >= self.min_samples:
            thr = max(thr, r.quantile(self.q, now))
        return thr

    def _tumble(self, key, ts, usd):
        b = int(ts // self.window_s)
        t = self.tumble.get(key)
        if t is None or t[0] != b:
            if t is not None and t[1] > 0:
                r = self.rq.get(key)
                if r is None:
                    r = self.rq[key] = RollingQuantile()
                r.add(t[0] * self.window_s, t[1])
            self.tumble[key] = [b, usd]
        else:
            t[1] += usd

    def add(self, coin, side, usd, ts, venue, tracked=True):
        """Returns a list of burst events (0..2: the coin itself and 'ALL')."""
        out = []
        keys = [(coin, side)] if tracked else []
        keys.append(("ALL", side))
        for key in keys:
            self._tumble(key, ts, usd)
            w = self.win[key]
            w.append((ts, usd, venue))
            while w and w[0][0] < ts - self.window_s:
                w.popleft()
            total = sum(x[1] for x in w)
            thr = self.threshold(key, ts)
            if total < thr:
                continue
            last = self.fired.get(key)
            if last and ts - last[0] < self.cooldown_s and total < self.refire_mult * last[1]:
                continue
            self.fired[key] = (ts, total)
            venues = defaultdict(float)
            for x in w:
                venues[x[2]] += x[1]
            out.append({"coin": key[0], "side": side, "usd": total, "n": len(w), "max_usd": max(x[1] for x in w),
                        "venues": {k: round(v) for k, v in venues.items()}, "window_s": self.window_s,
                        "thr": thr, "t0": w[0][0], "t1": ts})
        if len(self.win) > 4000:   # bounded: drop idle keys
            for k in [k for k, w in self.win.items() if not w or w[-1][0] < ts - 10 * self.window_s]:
                del self.win[k]
        return out


class OIJumpDetector:
    """Open-interest change over window_s, measured in COINS (so that price moves do not count).

    Fires when |change| >= pct percent and >= min_usd on two consecutive samples (one bad API value cannot
    fire), then waits cooldown_s unless the move doubles.
    """

    def __init__(self, window_s=900.0, pct=3.0, min_usd=5e6, cooldown_s=1800.0, maxlen=400):
        self.window_s, self.pct, self.min_usd, self.cooldown_s = window_s, pct, min_usd, cooldown_s
        self.hist = defaultdict(lambda: deque(maxlen=maxlen))
        self.pending = {}
        self.fired = {}

    def update(self, venue, coin, ts, oi_coins, px):
        if not (oi_coins and oi_coins > 0 and px and px > 0):
            return None
        key = (venue, coin)
        h = self.hist[key]
        if h and ts <= h[-1][0]:
            return None
        h.append((ts, oi_coins, px))
        ref = None
        for x in h:                       # oldest sample inside the window
            if x[0] >= ts - self.window_s:
                ref = x
                break
        if ref is None or ts - ref[0] < 0.8 * self.window_s:
            self.pending.pop(key, None)
            return None
        pct = (oi_coins / ref[1] - 1.0) * 100.0
        d_usd = (oi_coins - ref[1]) * px
        if abs(pct) < self.pct or abs(d_usd) < self.min_usd:
            self.pending.pop(key, None)
            return None
        prev = self.pending.get(key)
        self.pending[key] = pct
        if prev is None or (prev > 0) != (pct > 0):
            return None                   # wait for confirmation by the next sample
        last = self.fired.get(key)
        if last and ts - last[0] < self.cooldown_s and abs(pct) < 2.0 * abs(last[1]):
            return None
        self.fired[key] = (ts, pct)
        return {"venue": venue, "coin": coin, "pct": pct, "d_usd": d_usd, "oi_usd": oi_coins * px,
                "px_pct": (px / ref[2] - 1.0) * 100.0, "window_s": ts - ref[0], "px": px}


def funding_apr(rate, interval_h):
    """Funding rate per interval -> annualised percent."""
    if rate is None or not interval_h:
        return None
    return rate * (8760.0 / interval_h) * 100.0


class FundingWatch:
    def __init__(self, apr_thr=40.0, cooldown_s=8 * 3600.0):
        self.apr_thr, self.cooldown_s = apr_thr, cooldown_s
        self.fired = {}

    def update(self, venue, coin, rate, interval_h, ts):
        apr = funding_apr(rate, interval_h)
        if apr is None or abs(apr) < self.apr_thr:
            return None
        key = (venue, coin)
        last = self.fired.get(key)
        if last and ts - last[0] < self.cooldown_s and abs(apr) < 1.5 * abs(last[1]) and (apr > 0) == (last[1] > 0):
            return None
        self.fired[key] = (ts, apr)
        return {"venue": venue, "coin": coin, "rate": rate, "interval_h": interval_h, "apr": apr}


# ------------------------------------------------------------------ formatting (Russian, descriptive)

VENUE_NAME = {"hl": "Hyperliquid", "okx": "OKX", "binance": "Binance", "bybit": "Bybit", "bingx": "BingX"}


def fmt_usd(x):
    if x is None:
        return "н/д"
    a = abs(x)
    sign = "-" if x < 0 else ""
    if a >= 1e9:
        return f"{sign}${a / 1e9:.2f}B"
    if a >= 1e6:
        return f"{sign}${a / 1e6:.1f}M" if a >= 1e7 else f"{sign}${a / 1e6:.2f}M"
    if a >= 1e3:
        return f"{sign}${a / 1e3:.0f}k"
    return f"{sign}${a:.0f}"


def fmt_px(x):
    if x is None:
        return "н/д"
    a = abs(x)
    if a >= 1000:
        return f"{x:,.0f}".replace(",", " ")
    if a >= 100:
        return f"{x:.1f}"
    if a >= 1:
        return f"{x:.3f}"
    return f"{x:.4g}"


def fmt_qty(x, coin=""):
    a = abs(x)
    s = f"{a:,.0f}".replace(",", " ") if a >= 1000 else f"{a:.1f}" if a >= 10 else f"{a:.3g}"
    return f"{s} {coin}".strip()


def fmt_dur(sec):
    if sec is None:
        return ""
    if sec < 1:
        return "<1 с"
    if sec < 90:
        return f"{sec:.0f} с"
    if sec < 5400:
        return f"{sec / 60:.0f} мин"
    if sec < 172800:
        return f"{sec / 3600:.1f} ч"
    return f"{sec / 86400:.0f} дн"


def short_addr(a):
    return f"{a[:6]}…{a[-4:]}" if a and len(a) > 12 else (a or "?")


SIDE_RU = {"long": "лонг", "short": "шорт"}
LABEL_RU = {"mm": "вероятно маркет-мейкер", "vault": "vault (пул)", "trader": "", None: ""}


def wallet_line(w):
    """w: dict with addr, name, rank, acct, label -> 'кошелёк #12 Name 0xabcd…1234 (счёт $26.9M)'"""
    if not w:
        return ""
    parts = ["кошелёк"]
    if w.get("rank"):
        parts.append(f"#{w['rank']}")
    if w.get("name"):
        parts.append(str(w["name"])[:24])
    parts.append(short_addr(w.get("addr")))
    s = " ".join(parts)
    if w.get("acct"):
        s += f" (счёт {fmt_usd(w['acct'])})"
    lab = LABEL_RU.get(w.get("label"), "")
    if lab:
        s += f" [{lab}]"
    return s


def position_phrase(p):
    """p: {side, usd, entry, liq, lev} -> 'лонг $12.0M, вход 47 100, ликвидация 41 200, плечо 20x'"""
    if not p or not p.get("usd"):
        return "позиции нет"
    s = f"{SIDE_RU[p['side']]} {fmt_usd(p['usd'])}"
    if p.get("entry"):
        s += f", вход {fmt_px(p['entry'])}"
    if p.get("liq"):
        s += f", ликвидация {fmt_px(p['liq'])}"
    if p.get("lev"):
        s += f", плечо {p['lev']}x"
    return s


def render_event(ev):
    """One event -> 1-3 lines of plain Russian text describing WHAT HAPPENED (no advice, no forecasts)."""
    k = ev.get("kind")
    coin = ev.get("coin", "?")
    venue = VENUE_NAME.get(ev.get("venue"), ev.get("venue") or "")
    if k == "hl_trade":
        verb = "купил" if ev["side"] == "buy" else "продал"
        lines = [f"{venue} {coin}: один участник {verb} по рынку на {fmt_usd(ev['usd'])} "
                 f"({fmt_qty(ev['sz'], coin)}) за {fmt_dur(ev.get('dur_s', 0))}, сделок: {ev.get('n', 1)}, "
                 f"ср. цена {fmt_px(ev.get('vwap'))}"]
        w = ev.get("wallet") or {"addr": ev.get("taker")}
        tail = wallet_line(w)
        if ev.get("after") is not None:
            act = {"opened": "открыл позицию", "increased": "нарастил позицию", "reduced": "сократил позицию",
                   "closed": "закрыл позицию", "flipped": "перевернул позицию"}.get(ev.get("action"), "")
            tail += f"; {act + ', ' if act else ''}теперь: {position_phrase(ev['after'])}"
        lines.append("  " + tail)
        mk = ev.get("makers_tracked")
        if mk:
            lines.append("  встречная сторона (лимитные заявки): " + ", ".join(
                f"{short_addr(m['addr'])}{' ' + m['name'] if m.get('name') else ''} {fmt_usd(m['usd'])}" for m in mk[:3]))
        lines.append(f"  порог «крупно» сейчас: {fmt_usd(ev.get('thr'))}")
        return "\n".join(lines)
    if k == "cex_print":
        what = "рыночных покупок" if ev["side"] == "buy" else "рыночных продаж"
        return (f"{venue} {coin}: серия {what} на {fmt_usd(ev['usd'])} за {fmt_dur(ev.get('dur_s', 0))} "
                f"(сделок: {ev.get('n', 1)}, ср. цена {fmt_px(ev.get('vwap'))}; порог «крупно» "
                f"{fmt_usd(ev.get('thr'))})")
    if k == "hl_position":
        w = ev.get("wallet") or {"addr": ev.get("addr")}
        side = SIDE_RU.get(ev.get("side"), "")
        a = ev.get("action")
        if a == "opened":
            what = f"открыл {side} {coin} на {fmt_usd(ev['delta_usd'])}"
        elif a == "increased":
            what = f"увеличил {side} {coin} на {fmt_usd(ev['delta_usd'])}, теперь {fmt_usd(ev['new_usd'])}"
        elif a == "reduced":
            what = f"сократил {side} {coin} на {fmt_usd(ev['delta_usd'])}, осталось {fmt_usd(ev['new_usd'])}"
        elif a == "closed":
            what = f"закрыл {SIDE_RU.get(ev.get('side_before'), side)} {coin} ({fmt_usd(ev['old_usd'])})"
        else:
            what = (f"перевернул позицию {coin}: был {SIDE_RU.get(ev.get('side_before'), '?')} "
                    f"{fmt_usd(ev['old_usd'])}, стал {side} {fmt_usd(ev['new_usd'])}")
        line = f"Hyperliquid, {wallet_line(w)}: {what}"
        extra = []
        if ev.get("entry") and a != "closed":
            extra.append(f"вход {fmt_px(ev['entry'])}")
        if ev.get("liq") and a != "closed":
            extra.append(f"ликвидация {fmt_px(ev['liq'])}")
        if ev.get("lev") and a != "closed":
            extra.append(f"плечо {ev['lev']}x")
        if ev.get("since_s") and ev["since_s"] > 90:
            extra.append(f"изменение за {fmt_dur(ev['since_s'])}")
        return line + ("\n  " + ", ".join(extra) if extra else "")
    if k == "liq_burst":
        who = "лонгов" if ev["side"] == "long" else "шортов"
        scope = "по всем монетам" if coin == "ALL" else coin
        ven = ", ".join(f"{VENUE_NAME.get(v, v)} {fmt_usd(u)}" for v, u in sorted(
            (ev.get("venues") or {}).items(), key=lambda kv: -kv[1]))
        s = (f"Ликвидации {scope}: принудительно закрыто {who} на {fmt_usd(ev['usd'])} за "
             f"{fmt_dur(ev.get('window_s', 60))} ({ev.get('n', 0)} шт., крупнейшая {fmt_usd(ev.get('max_usd'))})")
        return s + (f"\n  {ven}" if ven else "")
    if k == "oi_jump":
        sign = "+" if ev["pct"] > 0 else ""
        s = (f"Открытый интерес {venue} {coin}: {sign}{ev['pct']:.1f}% за {fmt_dur(ev.get('window_s', 900))} "
             f"({'+' if ev['d_usd'] > 0 else ''}{fmt_usd(ev['d_usd'])}, теперь {fmt_usd(ev.get('oi_usd'))})")
        if ev.get("px_pct") is not None:
            s += f", цена за это время {ev['px_pct']:+.1f}%"
        return s
    if k == "funding_extreme":
        payer = "лонги платят шортам" if ev["apr"] > 0 else "шорты платят лонгам"
        return (f"Фандинг {venue} {coin}: {ev['rate'] * 100:+.4f}% за {ev['interval_h']:g} ч "
                f"({ev['apr']:+.0f}% годовых) — {payer}")
    if k == "service":
        return f"[служебное] {ev.get('text', '')}"
    return f"{k}: {coin}"


# ------------------------------------------------------------------ alert router (anti-spam)

def in_night(hour_utc, spec):
    """spec '23-07' -> True when hour is inside the (possibly wrapping) UTC range."""
    try:
        a, b = (int(x) for x in spec.split("-"))
    except Exception:
        return False
    return (a <= hour_utc < b) if a <= b else (hour_utc >= a or hour_utc < b)


class AlertRouter:
    """Decides what reaches Telegram. Everything else stays in the event log only.

    submit(ev, notify_usd) -> status string stored in the event log:
        queued     will be sent in the next batch
        quiet      below the Telegram threshold
        night      below the (raised) night threshold
        busy       below the bar raised by recent messages (bar = threshold x tg_busy_mult ^ messages in the last hour)
        cooldown   same kind+coin alerted recently and this event is not tg_escalate times larger
        mm         wallet labelled "likely market maker" (excluded unless WHALES_INCLUDE_MM=1)
        dup        same wallet+coin was just reported as a trade
        muted      MUTE file present
    tick(now) -> text of the batch to send, or None. One message per batch; at most tg_max_per_hour messages
    per rolling hour; queued events older than tg_max_age_sec are dropped and counted.
    """

    def __init__(self, cfg):
        self.cfg = cfg
        self.queue = deque(maxlen=500)
        self.last = {}            # cooldown key -> (ts, usd)
        self.sent = deque()       # ts of sent messages
        self.dropped = 0
        self.stats = defaultdict(int)
        self.muted = False

    def submit(self, ev, notify_usd, now, magnitude=None, key=None, urgent_at=None):
        """magnitude: number compared with notify_usd (defaults to ev['usd'])."""
        mag = ev.get("usd") if magnitude is None else magnitude
        key = key or (ev.get("kind"), ev.get("coin"))
        status = self._decide(ev, mag, notify_usd, now, key)
        self.stats[status] += 1
        if status == "queued":
            self.last[key] = (now, mag)
            thr = urgent_at if urgent_at is not None else notify_usd * self.cfg.tg_urgent_mult
            self.queue.append({"ev": ev, "t": now, "score": mag / notify_usd if notify_usd else 1.0,
                               "urgent": mag >= thr})
            if len(self.last) > 5000:
                cut = now - 4 * self.cfg.tg_cooldown_sec
                self.last = {k: v for k, v in self.last.items() if v[0] > cut}
        return status

    def _decide(self, ev, mag, notify_usd, now, key):
        cfg = self.cfg
        if self.muted:
            return "muted"
        if ev.get("label") == "mm" and not cfg.include_mm:
            return "mm"
        if ev.get("dup"):
            return "dup"
        if mag is None or notify_usd is None or mag < notify_usd:
            return "quiet"
        if cfg.tg_night and in_night(int(now // 3600) % 24, cfg.tg_night) and mag < notify_usd * cfg.tg_night_mult:
            return "night"
        while self.sent and now - self.sent[0] > 3600:
            self.sent.popleft()
        if self.sent and mag < notify_usd * cfg.tg_busy_mult ** len(self.sent):
            return "busy"                 # the busier the hour, the larger an event must be
        last = self.last.get(key)
        if last and now - last[0] < cfg.tg_cooldown_sec and mag < cfg.tg_escalate * last[1]:
            return "cooldown"
        return "queued"

    @staticmethod
    def _dedupe(items):
        """Inside one batch keep only the largest event per (kind, venue, coin, side, wallet); drop the
        all-coins liquidation line when one coin explains >= 80% of it."""
        seen, out = set(), []
        for x in items:                      # already sorted by score, largest first
            e = x["ev"]
            k = (e.get("kind"), e.get("venue"), e.get("coin"), e.get("side"), e.get("addr") or e.get("taker"))
            if k in seen:
                continue
            seen.add(k)
            out.append(x)
        coin_liq = {}
        for x in out:
            e = x["ev"]
            if e.get("kind") == "liq_burst" and e.get("coin") != "ALL":
                coin_liq[e.get("side")] = max(coin_liq.get(e.get("side"), 0.0), e.get("usd") or 0.0)
        return [x for x in out if not (x["ev"].get("kind") == "liq_burst" and x["ev"].get("coin") == "ALL"
                                       and coin_liq.get(x["ev"].get("side"), 0.0) >= 0.8 * (x["ev"].get("usd") or 0.0))]

    def tick(self, now):
        cfg = self.cfg
        while self.queue and now - self.queue[0]["t"] > cfg.tg_max_age_sec:
            self.queue.popleft()
            self.dropped += 1
        if not self.queue:
            return None
        waited = now - self.queue[0]["t"]
        urgent = any(x["urgent"] and now - x["t"] >= cfg.tg_urgent_sec for x in self.queue)
        if waited < cfg.tg_batch_sec and not urgent:
            return None
        while self.sent and now - self.sent[0] > 3600:
            self.sent.popleft()
        if len(self.sent) >= cfg.tg_max_per_hour:
            return None               # hourly cap: keep the queue, old items expire above
        items = self._dedupe(sorted(self.queue, key=lambda x: -x["score"]))
        self.queue.clear()
        head, rest = items[:cfg.tg_max_items], items[cfg.tg_max_items:]
        lines = [render_event(x["ev"]) for x in head]
        if rest:
            total = sum((x["ev"].get("usd") or 0) for x in rest)
            lines.append(f"…и ещё событий: {len(rest)} (в сумме {fmt_usd(total)}) — см. dashboard")
        if self.dropped:
            lines.append(f"Не показано из-за лимита сообщений: {self.dropped} (все записаны в журнал)")
            self.dropped = 0
        lines.append(DISCLAIMER)
        self.sent.append(now)
        self.stats["messages"] += 1
        return "\n\n".join(lines)
