"""Hyperliquid public REST helpers (no keys): leaderboard, wallet state, roles, market contexts.

Blocking functions on purpose (stdlib urllib only); the monitor calls them through asyncio.to_thread.
Rate limits (Hyperliquid docs, "Rate limits and user limits", read 2026-12-07): 1200 weight per minute per IP;
clearinghouseState = 2, userRole = 60, other info requests = 20.
"""
import json
import os
import time
import urllib.request

INFO = "https://api.hyperliquid.xyz/info"
LEADERBOARD = "https://stats-data.hyperliquid.xyz/Mainnet/leaderboard"
UA = "whale-monitor/1.0"
WEIGHT = {"clearinghouseState": 2, "userRole": 60}
# Protocol vault that is on the leaderboard (HLP). userRole confirms the role for all other addresses.
KNOWN_VAULTS = {"0xdfc24b077bc1425ad1dea75bcb6f8158e10df303": "HLP vault"}


def http_json(url, payload=None, timeout=20):
    data = json.dumps(payload).encode() if payload is not None else None
    headers = {"User-Agent": UA}
    if data is not None:
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.load(r)


def info(payload, timeout=20):
    return http_json(INFO, payload, timeout)


def clearinghouse(addr):
    return info({"type": "clearinghouseState", "user": addr})


def user_role(addr):
    r = info({"type": "userRole", "user": addr})
    return r.get("role") if isinstance(r, dict) else None


def meta_ctxs():
    """-> {coin: {oi_coins, mark, funding_1h, day_ntl_vlm, oracle}} for listed perps."""
    d = info({"type": "metaAndAssetCtxs"})
    out = {}
    for u, c in zip(d[0]["universe"], d[1]):
        if u.get("isDelisted"):
            continue
        try:
            out[u["name"]] = {"oi_coins": float(c["openInterest"]), "mark": float(c["markPx"]),
                              "funding_1h": float(c["funding"]), "day_ntl_vlm": float(c.get("dayNtlVlm") or 0),
                              "oracle": float(c.get("oraclePx") or 0)}
        except (KeyError, TypeError, ValueError):
            continue
    return out


def iter_leaderboard_rows(fp, chunk=1 << 16):
    """Stream-parse {"leaderboardRows":[{...},{...}]} row by row.

    The file is ~40 MB (47k rows on 2026-12-07); json.load() of it needs ~350 MB of RAM, too much for a
    long-running service on a small VPS. This generator keeps only one chunk in memory.
    """
    dec = json.JSONDecoder()
    buf = ""
    started = False
    while True:
        data = fp.read(chunk)
        if isinstance(data, bytes):
            data = data.decode("utf-8", "replace")
        buf += data
        eof = not data
        if not started:
            i = buf.find('"leaderboardRows"')
            j = buf.find("[", i) if i >= 0 else -1
            if j < 0:
                if eof:
                    return
                continue
            buf = buf[j + 1:]
            started = True
        pos = 0
        n = len(buf)
        while True:
            while pos < n and buf[pos] in " \r\n\t,":
                pos += 1
            if pos >= n:
                break
            if buf[pos] == "]":
                return
            try:
                obj, end = dec.raw_decode(buf, pos)
            except ValueError:
                break                       # incomplete row: read more
            yield obj
            pos = end
        buf = buf[pos:]
        if eof:
            return


def _row_stats(row):
    wp = {}
    for item in row.get("windowPerformances") or []:
        try:
            wp[item[0]] = item[1]
        except Exception:
            continue

    def g(win, key):
        try:
            return float((wp.get(win) or {}).get(key) or 0)
        except (TypeError, ValueError):
            return 0.0
    return {"addr": str(row.get("ethAddress", "")).lower(), "av": float(row.get("accountValue") or 0),
            "name": row.get("displayName"), "day_vlm": g("day", "vlm"), "month_vlm": g("month", "vlm"),
            "month_pnl": g("month", "pnl"), "all_pnl": g("allTime", "pnl")}


def fetch_leaderboard(top_n=100, keep_av=1e6, keep_vlm=1e8, url=LEADERBOARD, fp=None, max_known=20000):
    """-> {"ts", "rows", "top": [...], "top_active": [...], "known": {addr: [av, day_vlm, month_vlm, name]}}

    top        - the largest accounts by leaderboard account value (same rule as loggers/hl_whales_logger.py)
    top_active - the largest accounts that traded perps in the last 30 days (month volume > 0)
    known      - every account with account value >= keep_av or 30-day volume >= keep_vlm: lets the monitor
                 label ANY address that shows up in a large trade (account size, turnover -> market-maker flag).
    NB: leaderboard accountValue is the whole account (spot, staking...), not the perp margin account: the
    largest "accounts" often have no perp position at all (checked 2026-12-07: #1 = $13.0B, perp account $7k;
    only 26 of the top 100 had any perp volume in 30 days). Hence top_active.
    """
    import heapq
    close = False
    if fp is None:
        req = urllib.request.Request(url, headers={"User-Agent": UA})
        fp = urllib.request.urlopen(req, timeout=120)
        close = True
    heap, heap_act, known, n = [], [], {}, 0
    try:
        for row in iter_leaderboard_rows(fp):
            try:
                s = _row_stats(row)
            except Exception:
                continue
            if not s["addr"].startswith("0x"):
                continue
            n += 1
            item = (s["av"], n, s)
            for h, ok in ((heap, True), (heap_act, s["month_vlm"] > 0)):
                if not ok:
                    continue
                if len(h) < top_n:
                    heapq.heappush(h, item)
                elif item[0] > h[0][0]:
                    heapq.heapreplace(h, item)
            if (s["av"] >= keep_av or s["month_vlm"] >= keep_vlm) and len(known) < max_known:
                known[s["addr"]] = [round(s["av"]), round(s["day_vlm"]), round(s["month_vlm"]), s["name"]]
    finally:
        if close:
            fp.close()
    top = [dict(x[2], rank=i) for i, x in enumerate(sorted(heap, key=lambda x: -x[0]), 1)]
    top_active = [dict(x[2], rank_active=i) for i, x in enumerate(sorted(heap_act, key=lambda x: -x[0]), 1)]
    return {"ts": time.time(), "rows": n, "top": top, "top_active": top_active, "known": known}


def load_logger_meta(state_dir):
    """Newest state/hl/meta/leaderboard_*.json of hl_whales_logger v2 (optional): roles already resolved there,
    the HLP vault family and the logger's extended wallet list. Empty result when the file is absent/unreadable."""
    import glob
    out = {"roles": {}, "hlp": set(), "ext": []}
    files = sorted(glob.glob(os.path.join(state_dir, "hl", "meta", "leaderboard_*.json")))
    if not files:
        return out
    try:
        with open(files[-1]) as f:
            d = json.load(f)
    except (OSError, ValueError):
        return out
    if not isinstance(d, dict):
        return out
    out["hlp"] = {str(a).lower() for a in d.get("hlp_family") or [] if isinstance(a, str)}
    for w in d.get("wallets") or []:
        if not isinstance(w, dict):
            continue
        a = str(w.get("address") or "").lower()
        if not (a.startswith("0x") and len(a) == 42):
            continue
        if w.get("role"):
            out["roles"][a] = w["role"]
        if "vault" in (w.get("flags") or []):
            out["roles"].setdefault(a, "vault")
        if w.get("sel") == "ext":
            try:
                av = float(w.get("account_value") or 0)
            except (TypeError, ValueError):
                av = 0.0
            out["ext"].append({"addr": a, "av": av, "name": w.get("name")})
    return out


def load_logger_top(state_dir):
    """Top-wallet list written by loggers/hl_whales_logger.py (tolerant to extra/missing fields)."""
    path = os.path.join(state_dir, "hl", "leaderboard_top.json")
    try:
        with open(path) as f:
            rows = json.load(f)
    except (OSError, ValueError):
        return []
    out = []
    for i, r in enumerate(rows if isinstance(rows, list) else [], 1):
        if not isinstance(r, dict):
            continue
        a = str(r.get("address") or r.get("ethAddress") or "").lower()
        if a.startswith("0x") and len(a) == 42:
            try:
                av = float(r.get("account_value") or r.get("accountValue") or 0)
            except (TypeError, ValueError):
                av = 0.0
            out.append({"addr": a, "av": av, "name": r.get("name") or r.get("displayName"), "rank": i})
    return out
