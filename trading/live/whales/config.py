"""Settings of the whale monitor. Everything is read from the environment (live/.env, then live/whales/.env).

Every knob has a default chosen for a single person watching the market from Telegram with a small account:
few, large, batched alerts. See env.example for the commented list.
"""
import os
from dataclasses import dataclass, field

HERE = os.path.dirname(os.path.abspath(__file__))
LIVE_DIR = os.path.dirname(HERE)
DEFAULT_STATE_DIR = os.path.join(LIVE_DIR, "state")


def load_env(paths=None):
    """Load KEY=VALUE files into os.environ without overriding variables that are already set."""
    for path in paths or (os.path.join(LIVE_DIR, ".env"), os.path.join(HERE, ".env")):
        if not os.path.exists(path):
            continue
        with open(path, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                k, v = line.split("=", 1)
                v = v.split(" #", 1)[0].strip().strip('"').strip("'")
                os.environ.setdefault(k.strip(), v)


class CoinMap(dict):
    """'BTC:1000000 ETH:500000 *:100000' -> per-coin numbers with a '*' default."""

    @classmethod
    def parse(cls, text, default):
        m = cls()
        m["*"] = float(default)
        for tok in (text or "").replace(",", " ").split():
            if ":" not in tok:
                continue
            k, v = tok.split(":", 1)
            try:
                m[k.strip().upper() if k.strip() != "*" else "*"] = float(v)
            except ValueError:
                continue
        return m

    def of(self, coin):
        return self.get(coin, self["*"])


def _f(env, key, default):
    try:
        return float(env.get(key, default))
    except (TypeError, ValueError):
        return float(default)


def _i(env, key, default):
    return int(_f(env, key, default))


def _addr_list(text):
    """'0xabc:name 0xdef' -> {addr_lower: name_or_None}"""
    out = {}
    for tok in (text or "").replace(",", " ").split():
        a, _, name = tok.partition(":")
        a = a.strip().lower()
        if a.startswith("0x") and len(a) == 42:
            out[a] = name or None
    return out


@dataclass
class Config:
    # ---- general
    coins: list = field(default_factory=lambda: "BTC ETH SOL XRP DOGE BNB ADA AVAX LINK LTC HYPE".split())
    venues: list = field(default_factory=lambda: ["hl", "okx", "binance", "bybit", "bingx"])
    state_dir: str = DEFAULT_STATE_DIR
    # ---- large-trade detection (logged to events_*.jsonl)
    q: float = 0.999                 # dynamic threshold: this quantile of clustered trade notional, trailing 24h
    floors: CoinMap = None           # USD floor of the detection threshold
    min_samples: int = 2000          # below this many samples the threshold is "cold"
    cold_mult: float = 3.0           # cold threshold = floor * cold_mult
    agg_gap_sec: float = 3.0         # Hyperliquid: fills of one taker closer than this are one event
    agg_max_sec: float = 30.0
    cex_gap_ms: float = 200.0        # CEX: same-side prints closer than this are one cluster
    cex_max_sec: float = 3.0
    # ---- Telegram gating (anti-spam)
    tg_per_day: float = 4.0          # Telegram threshold = size seen about N times per coin per venue per 24h
    tg_floors: CoinMap = None
    tg_cooldown_sec: float = 900.0   # per kind+coin
    tg_escalate: float = 2.0         # an event this many times larger than the last alerted one ignores the cooldown
    tg_max_per_hour: int = 6         # messages per hour, hard cap
    tg_busy_mult: float = 1.5        # every message sent in the last hour raises the Telegram bar by this factor
    tg_batch_sec: float = 45.0       # events are collected this long and sent as one message
    tg_urgent_sec: float = 5.0       # events >= tg_urgent_mult * Telegram threshold wait only this long
    tg_urgent_mult: float = 3.0
    tg_max_items: int = 6            # events listed per message, the rest is summarised
    tg_max_age_sec: float = 900.0    # queued events older than this are dropped from Telegram (still in the log)
    tg_night: str = ""               # "23-07" (UTC hours): during these hours only events >= tg_night_mult * threshold
    tg_night_mult: float = 3.0
    # ---- Hyperliquid wallets
    top_n: int = 100
    pos_poll_sec: float = 60.0
    pos_idle_poll_sec: float = 900.0
    pos_min_usd: float = 500_000.0   # position change logged
    pos_tg_usd: float = 2_000_000.0  # position change sent to Telegram ...
    pos_tg_frac: float = 0.10        # ... if it is also >= this share of the wallet's position in that coin
    pos_tg_big_mult: float = 5.0     # ... or >= pos_tg_usd * this (always sent)
    pos_cooldown_sec: float = 600.0  # per wallet+coin; changes accumulate in between
    include_mm: bool = False         # send market-maker / vault events to Telegram too
    mm_turnover: float = 20.0        # daily volume / max(positions, account) above this -> "likely market maker"
    extra_addrs: dict = field(default_factory=dict)
    ignore_addrs: dict = field(default_factory=dict)
    mm_addrs: dict = field(default_factory=dict)
    discover: bool = True            # start tracking wallets that make a large taker trade
    discover_min_acct: float = 1_000_000.0
    discover_max: int = 100
    hl_weight_per_min: float = 400.0  # our share of the 1200/min IP budget (loggers share the same IP)
    # ---- liquidations
    liq_source: str = "ws"           # ws | csv | off
    liq_window_sec: float = 60.0
    liq_floors: CoinMap = None
    liq_tg: CoinMap = None
    liq_max_lag_sec: float = 120.0   # OKX publishes part of its liquidations hours late: those never form a burst
    liq_cooldown_sec: float = 300.0
    # ---- open interest / funding
    oi_poll_sec: float = 60.0
    oi_window_min: float = 15.0
    oi_pct: float = 3.0
    oi_tg_pct: float = 5.0
    oi_min_usd: float = 5_000_000.0
    oi_cooldown_sec: float = 1800.0
    funding_poll_sec: float = 300.0
    funding_apr: float = 40.0
    funding_tg_apr: float = 80.0
    funding_cooldown_sec: float = 8 * 3600.0
    # ---- health
    stale_sec: float = 180.0
    heartbeat_sec: float = 30.0
    # ---- telegram transport
    tg_token: str = ""
    tg_chat: str = ""
    tg_stub: str = ""                # "stdout" -> print instead of sending

    def __post_init__(self):
        self.floors = self.floors or CoinMap.parse(
            "BTC:1000000 ETH:500000 SOL:250000 XRP:250000 HYPE:250000", 100_000)
        self.tg_floors = self.tg_floors or CoinMap.parse(
            "BTC:5000000 ETH:3000000 SOL:1500000 XRP:1500000 HYPE:1500000 DOGE:1500000 BNB:1500000", 1_000_000)
        self.liq_floors = self.liq_floors or CoinMap.parse("BTC:500000 ETH:500000 ALL:2000000", 200_000)
        self.liq_tg = self.liq_tg or CoinMap.parse("BTC:3000000 ETH:3000000 ALL:10000000", 1_000_000)

    @property
    def out_dir(self):
        return os.path.join(self.state_dir, "whales")

    @classmethod
    def from_env(cls, env=None):
        e = os.environ if env is None else env
        d = cls()
        c = cls(
            coins=[x.upper() for x in e.get("WHALES_COINS", " ".join(d.coins)).replace(",", " ").split()],
            venues=[x.lower() for x in e.get("WHALES_VENUES", " ".join(d.venues)).replace(",", " ").split()],
            state_dir=e.get("WHALES_STATE_DIR", d.state_dir),
            q=_f(e, "WHALES_Q", d.q),
            floors=CoinMap.parse(e.get("WHALES_FLOOR_USD", ""), 100_000) if e.get("WHALES_FLOOR_USD") else None,
            min_samples=_i(e, "WHALES_MIN_SAMPLES", d.min_samples),
            cold_mult=_f(e, "WHALES_COLD_MULT", d.cold_mult),
            agg_gap_sec=_f(e, "WHALES_AGG_GAP_SEC", d.agg_gap_sec),
            agg_max_sec=_f(e, "WHALES_AGG_MAX_SEC", d.agg_max_sec),
            cex_gap_ms=_f(e, "WHALES_CEX_GAP_MS", d.cex_gap_ms),
            cex_max_sec=_f(e, "WHALES_CEX_MAX_SEC", d.cex_max_sec),
            tg_per_day=_f(e, "WHALES_TG_PER_DAY", d.tg_per_day),
            tg_floors=CoinMap.parse(e.get("WHALES_TG_FLOOR_USD", ""), 1_000_000) if e.get("WHALES_TG_FLOOR_USD") else None,
            tg_cooldown_sec=_f(e, "WHALES_TG_COOLDOWN_SEC", d.tg_cooldown_sec),
            tg_escalate=_f(e, "WHALES_TG_ESCALATE", d.tg_escalate),
            tg_max_per_hour=_i(e, "WHALES_TG_MAX_PER_HOUR", d.tg_max_per_hour),
            tg_busy_mult=max(1.0, _f(e, "WHALES_TG_BUSY_MULT", d.tg_busy_mult)),
            tg_batch_sec=_f(e, "WHALES_TG_BATCH_SEC", d.tg_batch_sec),
            tg_urgent_sec=_f(e, "WHALES_TG_URGENT_SEC", d.tg_urgent_sec),
            tg_urgent_mult=_f(e, "WHALES_TG_URGENT_MULT", d.tg_urgent_mult),
            tg_max_items=_i(e, "WHALES_TG_MAX_ITEMS", d.tg_max_items),
            tg_max_age_sec=_f(e, "WHALES_TG_MAX_AGE_SEC", d.tg_max_age_sec),
            tg_night=e.get("WHALES_TG_NIGHT", d.tg_night),
            tg_night_mult=_f(e, "WHALES_TG_NIGHT_MULT", d.tg_night_mult),
            top_n=_i(e, "WHALES_TOP_N", d.top_n),
            pos_poll_sec=_f(e, "WHALES_POS_POLL_SEC", d.pos_poll_sec),
            pos_idle_poll_sec=_f(e, "WHALES_POS_IDLE_POLL_SEC", d.pos_idle_poll_sec),
            pos_min_usd=_f(e, "WHALES_POS_MIN_USD", d.pos_min_usd),
            pos_tg_usd=_f(e, "WHALES_POS_TG_USD", d.pos_tg_usd),
            pos_tg_frac=_f(e, "WHALES_POS_TG_FRAC", d.pos_tg_frac),
            pos_tg_big_mult=_f(e, "WHALES_POS_TG_BIG_MULT", d.pos_tg_big_mult),
            pos_cooldown_sec=_f(e, "WHALES_POS_COOLDOWN_SEC", d.pos_cooldown_sec),
            include_mm=e.get("WHALES_INCLUDE_MM", "0") == "1",
            mm_turnover=_f(e, "WHALES_MM_TURNOVER", d.mm_turnover),
            extra_addrs=_addr_list(e.get("WHALES_EXTRA_ADDRS", "")),
            ignore_addrs=_addr_list(e.get("WHALES_IGNORE_ADDRS", "")),
            mm_addrs=_addr_list(e.get("WHALES_MM_ADDRS", "")),
            discover=e.get("WHALES_DISCOVER", "1") == "1",
            discover_min_acct=_f(e, "WHALES_DISCOVER_MIN_ACCT", d.discover_min_acct),
            discover_max=_i(e, "WHALES_DISCOVER_MAX", d.discover_max),
            hl_weight_per_min=_f(e, "WHALES_HL_WEIGHT_PER_MIN", d.hl_weight_per_min),
            liq_source=e.get("WHALES_LIQ_SOURCE", d.liq_source).lower(),
            liq_window_sec=_f(e, "WHALES_LIQ_WINDOW_SEC", d.liq_window_sec),
            liq_floors=CoinMap.parse(e.get("WHALES_LIQ_FLOOR_USD", ""), 200_000) if e.get("WHALES_LIQ_FLOOR_USD") else None,
            liq_tg=CoinMap.parse(e.get("WHALES_LIQ_TG_USD", ""), 1_000_000) if e.get("WHALES_LIQ_TG_USD") else None,
            liq_max_lag_sec=_f(e, "WHALES_LIQ_MAX_LAG_SEC", d.liq_max_lag_sec),
            liq_cooldown_sec=_f(e, "WHALES_LIQ_COOLDOWN_SEC", d.liq_cooldown_sec),
            oi_poll_sec=_f(e, "WHALES_OI_POLL_SEC", d.oi_poll_sec),
            oi_window_min=_f(e, "WHALES_OI_WINDOW_MIN", d.oi_window_min),
            oi_pct=_f(e, "WHALES_OI_PCT", d.oi_pct),
            oi_tg_pct=_f(e, "WHALES_OI_TG_PCT", d.oi_tg_pct),
            oi_min_usd=_f(e, "WHALES_OI_MIN_USD", d.oi_min_usd),
            oi_cooldown_sec=_f(e, "WHALES_OI_COOLDOWN_SEC", d.oi_cooldown_sec),
            funding_poll_sec=_f(e, "WHALES_FUNDING_POLL_SEC", d.funding_poll_sec),
            funding_apr=_f(e, "WHALES_FUNDING_APR", d.funding_apr),
            funding_tg_apr=_f(e, "WHALES_FUNDING_TG_APR", d.funding_tg_apr),
            funding_cooldown_sec=_f(e, "WHALES_FUNDING_COOLDOWN_SEC", d.funding_cooldown_sec),
            stale_sec=_f(e, "WHALES_STALE_SEC", d.stale_sec),
            heartbeat_sec=_f(e, "WHALES_HEARTBEAT_SEC", d.heartbeat_sec),
            tg_token=e.get("TELEGRAM_BOT_TOKEN", ""),
            tg_chat=e.get("WHALES_TG_CHAT_ID") or e.get("TELEGRAM_CHAT_ID", ""),
            tg_stub=e.get("WHALES_TG_STUB", ""),
        )
        return c
