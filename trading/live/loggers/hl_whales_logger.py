#!/usr/bin/env python3
"""Hyperliquid whale positions logger (cron every 15 min).

Hyperliquid is an on-chain perp exchange: every account's open positions are public. We take the top-N
accounts of the public leaderboard by account value (refreshed daily) and snapshot their positions via
the public info API (clearinghouseState). Output per run:
  live/state/hl/positions_YYYY-MM.jsonl  - raw positions of each tracked wallet
  live/state/hl/agg_YYYY-MM.csv          - per coin: whale net notional (long - short), #long, #short
No keys, read-only. Note: top accounts include vaults/market makers (e.g. HLP); their flow is not
'directional whale' flow - keep the address column to filter later.

Format v2 (2026-12). The two v1 files keep their names, columns, keys and meaning (same wallet set: top
HL_TOP_N by leaderboard accountValue). v2 only ADDS:
  positions_YYYY-MM.jsonl   extra keys per row: "v": 2, "sel": "av", "ntl" (perp notional), "n_pos",
                            "gross_usd", "net_usd", "flags" (see FLAGS)
  leaderboard_top.json      unchanged format; now refreshed on the first run of each UTC day
  meta/leaderboard_YYYY-MM-DD.json   the wallet lists used that day (who was tracked), per wallet:
                            address, sel ("av" = v1 list, "ext" = extended list), rank_av, account_value
                            (leaderboard, INCLUDES spot), name, day/week/month/allTime vlm and pnl, role
                            (API userRole), flags, spot (top spot balances [[coin, total, entryNtl], ...])
  meta/runs_YYYY-MM.jsonl   one line per run: ts, n_av, n_ext, n_ok, n_err, err (addresses that failed in
                            this run: their rows are MISSING, not flat), err_kinds ({"HTTP 429": n, ...}),
                            elapsed_s, list_date, list_stale
  ext/positions_YYYY-MM-DD.jsonl[.gz]   extended list (HL_EXT_N wallets, default 100): the largest accounts
                            that actually traded perps this month (leaderboard month volume > 0) and are not
                            in the v1 list. Why: v1 ranks by accountValue, which includes spot, so most of the
                            v1 top-100 are spot custody wallets with no perp positions at all.
                            Row: {"ts", "address", "account_value", "ntl", "flags",
                                  "pos": [[coin, szi, value_usd, entry, lev, liq_px, upnl], ...]}
                            Files older than yesterday are gzipped automatically (new files, nobody else reads them).
  ext/groups_YYYY-MM.csv    ts, coin, group, net_usd, long_usd, short_usd, n_long, n_short, net_coins
                            group: av (= agg csv), all (av + ext), nonmm (all minus flagged wallets)
FLAGS: "vault" (userRole == vault, or HLP and its child vaults), "mm_turnover" (leaderboard month volume /
accountValue >= 100), "two_sided_book" (this snapshot: >= 10 coins, both sides, |net| / gross <= 0.5).
Flags only mark wallets; nothing is dropped from the files.

Disk: v1 file ~90 KB per run (~260 MB / month). `--compact` (or HL_GZIP_PAST_MONTHS=1) gzips
positions_YYYY-MM.jsonl of months before the current one into positions_YYYY-MM.jsonl.gz and removes the
plain file. This is opt-in because other tools may expect the plain name; live.analysis reads both.

  python3 -m live.loggers.hl_whales_logger             # one snapshot
  python3 -m live.loggers.hl_whales_logger --compact [--dry-run]
"""
import csv
import json
import os
import sys
import time
import urllib.request
from collections import defaultdict
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from live.loggers._util import append_line, compact_dir, read_json, write_json_atomic  # noqa: E402

OUT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "state", "hl")
LEADERBOARD = "https://stats-data.hyperliquid.xyz/Mainnet/leaderboard"
INFO = "https://api.hyperliquid.xyz/info"
TOP_N = int(os.environ.get("HL_TOP_N", "100"))
EXT_N = int(os.environ.get("HL_EXT_N", "100"))
LOGGER_V = 2
HLP = "0xdfc24b077bc1425ad1dea75bcb6f8158e10df303"
MM_TURNOVER = 100.0          # month volume / account value
BOOK_MIN_COINS, BOOK_MAX_NET = 10, 0.5
GROUP_COINS = set("BTC ETH SOL HYPE XRP DOGE BNB ADA AVAX LINK LTC APT ARB ATOM BCH DOT ETC FIL NEAR OP UNI".split())
GROUP_MIN_GROSS = 1e6
PAUSE = float(os.environ.get("HL_PAUSE_S", "0.05"))


def post(payload, tries=2):
    last = None
    for k in range(tries):
        try:
            req = urllib.request.Request(INFO, data=json.dumps(payload).encode(),
                                         headers={"Content-Type": "application/json"})
            with urllib.request.urlopen(req, timeout=30) as r:
                return json.load(r)
        except Exception as e:  # noqa: BLE001 - retry, then let the caller record the failure
            last = e
            if k + 1 < tries:
                time.sleep(1.0 * (k + 1) ** 2)    # 1 s, 4 s: a 429 (weight limit per minute) needs more than 1 s
    raise last


def _err_kind(e):
    code = getattr(e, "code", None)
    return f"HTTP {code}" if code else type(e).__name__


def known_roles(meta, today):
    """address -> role from the wallet lists of previous days. userRole weighs 60 of the 1200 per minute
    Hyperliquid allows per IP (shared with the whale monitor), and a role (user / vault) practically never
    changes: only addresses without a known role are asked again."""
    out = {}
    names = sorted(n for n in (os.listdir(meta) if os.path.isdir(meta) else [])
                   if n.startswith("leaderboard_") and n.endswith(".json") and n < f"leaderboard_{today}.json")
    for name in names[-7:]:                     # oldest first: newer files overwrite
        for w in (read_json(os.path.join(meta, name)) or {}).get("wallets") or []:
            if w.get("role") and w.get("address"):
                out[w["address"].lower()] = w["role"]
    return out


def _f(x, default=0.0):
    try:
        return float(x)
    except (TypeError, ValueError):
        return default


def select_wallets(rows, top_n=TOP_N, ext_n=EXT_N):
    """rows: leaderboardRows. Returns the v1 list (top by accountValue) followed by the extended list."""
    rows = sorted(rows, key=lambda x: -_f(x.get("accountValue")))
    out, seen = [], set()

    def rec(x, sel, rank):
        wp = {}
        for item in x.get("windowPerformances") or []:
            try:
                wp[item[0]] = item[1]
            except Exception:  # noqa: BLE001 - schema drift: keep what we can
                pass
        av = _f(x.get("accountValue"))
        mv = _f((wp.get("month") or {}).get("vlm"))
        flags = ["mm_turnover"] if av > 0 and mv / av >= MM_TURNOVER else []
        return {"address": x["ethAddress"], "account_value": av, "name": x.get("displayName"), "sel": sel,
                "rank_av": rank, "flags": flags,
                **{f"{w}_{k}": _f((wp.get(w) or {}).get(k), None) for w in ("day", "week", "month", "allTime")
                   for k in ("vlm", "pnl")}}

    for i, x in enumerate(rows[:top_n]):
        out.append(rec(x, "av", i + 1))
        seen.add(x["ethAddress"])
    n = 0
    for i, x in enumerate(rows):
        if n >= ext_n:
            break
        if x["ethAddress"] in seen:
            continue
        r = rec(x, "ext", i + 1)
        if (r.get("month_vlm") or 0) > 0:
            out.append(r)
            n += 1
    return out


def enrich(wallets, roles=None):
    """Once a day: API role (only for addresses not in `roles`), HLP family, top spot balances.
    Failures leave the fields empty."""
    roles = roles or {}
    family = {HLP}
    try:
        vd = post({"type": "vaultDetails", "vaultAddress": HLP})
        family |= {a.lower() for a in ((vd.get("relationship") or {}).get("data") or {}).get("childAddresses", [])}
    except Exception:  # noqa: BLE001
        pass
    for w in wallets:
        a = w["address"]
        if roles.get(a.lower()):
            w["role"] = roles[a.lower()]
        else:
            try:
                w["role"] = (post({"type": "userRole", "user": a}, tries=1) or {}).get("role")
            except Exception:  # noqa: BLE001
                w["role"] = None
        if w.get("role") == "vault" or a.lower() in family:
            w["flags"] = sorted(set(w.get("flags", [])) | {"vault"})
        try:
            bal = (post({"type": "spotClearinghouseState", "user": a}, tries=1) or {}).get("balances", [])
            bal = sorted(bal, key=lambda b: -_f(b.get("entryNtl")))[:10]
            w["spot"] = [[b.get("coin"), _f(b.get("total")), round(_f(b.get("entryNtl")))] for b in bal
                         if _f(b.get("total")) > 0]
        except Exception:  # noqa: BLE001
            w["spot"] = None
        time.sleep(PAUSE)
    return sorted(family)


def wallet_lists(ts):
    """Lists for today (UTC). Returns (wallets, list_date, stale). Refreshes on the first run of each UTC day;
    on download failure falls back to the most recent list on disk."""
    meta = os.path.join(OUT, "meta")
    today = f"{ts:%Y-%m-%d}"
    path = os.path.join(meta, f"leaderboard_{today}.json")
    cached = read_json(path)
    if cached and cached.get("wallets"):
        return cached["wallets"], today, False
    try:
        with urllib.request.urlopen(LEADERBOARD, timeout=120) as r:
            rows = json.load(r)["leaderboardRows"]
        wallets = select_wallets(rows)
        family = enrich(wallets, known_roles(meta, today))
        write_json_atomic(path, {"ts": ts.isoformat(timespec="seconds"), "v": LOGGER_V, "source": LEADERBOARD,
                                 "n_rows_total": len(rows), "top_n": TOP_N, "ext_n": EXT_N,
                                 "hlp_family": family, "wallets": wallets})
        # v1 cache file, v1 format (list of the "av" wallets)
        write_json_atomic(os.path.join(OUT, "leaderboard_top.json"),
                          [{"address": w["address"], "account_value": w["account_value"], "name": w["name"]}
                           for w in wallets if w["sel"] == "av"])
        return wallets, today, False
    except Exception as e:  # noqa: BLE001 - keep logging with the previous list
        print(ts.isoformat(timespec="seconds"), "leaderboard refresh failed:", repr(e)[:200], flush=True)
    prev = sorted(n for n in (os.listdir(meta) if os.path.isdir(meta) else []) if n.startswith("leaderboard_"))
    for name in reversed(prev):
        cached = read_json(os.path.join(meta, name))
        if cached and cached.get("wallets"):
            return cached["wallets"], name[len("leaderboard_"):-len(".json")], True
    v1 = read_json(os.path.join(OUT, "leaderboard_top.json"))
    if v1:
        return [{**w, "sel": "av", "flags": []} for w in v1], "v1-cache", True
    raise RuntimeError("no wallet list: leaderboard download failed and nothing is cached")


def parse_state(st):
    """clearinghouseState -> (positions [v1 dicts], gross_usd, net_usd, n_long, n_short)."""
    pos, gross, net, nl, ns = [], 0.0, 0.0, 0, 0
    for ap in st.get("assetPositions", []) or []:
        p = ap.get("position") or {}
        if "coin" not in p:
            continue
        szi, val = _f(p.get("szi")), _f(p.get("positionValue"))
        pos.append({"coin": p["coin"], "szi": szi, "value_usd": val, "entry": p.get("entryPx"),
                    "upnl": p.get("unrealizedPnl"), "lev": (p.get("leverage") or {}).get("value"),
                    "liq_px": p.get("liquidationPx")})
        gross += val
        if szi > 0:
            net += val
            nl += 1
        elif szi < 0:
            net -= val
            ns += 1
    return pos, gross, net, nl, ns


def snapshot_flags(base_flags, n_pos, gross, net, nl, ns):
    flags = set(base_flags or [])
    if n_pos >= BOOK_MIN_COINS and nl and ns and gross > 0 and abs(net) / gross <= BOOK_MAX_NET:
        flags.add("two_sided_book")
    return sorted(flags)


def compact(now=None, dry_run=False, past_months=True):
    now = now or datetime.now(timezone.utc)
    done = []
    cutoff = f"{now - timedelta(days=1):%Y-%m-%d}"
    done += compact_dir(os.path.join(OUT, "ext"), r"positions_(\d{4}-\d{2}-\d{2})\.jsonl",
                        lambda m: m.group(1) < cutoff, dry_run)
    if past_months:
        cur = f"{now:%Y-%m}"
        done += compact_dir(OUT, r"positions_(\d{4}-\d{2})\.jsonl", lambda m: m.group(1) < cur, dry_run)
    return done


def main():
    if "--compact" in sys.argv:
        for name, a, b in compact(dry_run="--dry-run" in sys.argv):
            print("gzip", name, a, "->", b)
        return
    t0 = time.time()
    ts = datetime.now(timezone.utc)
    tss = ts.isoformat(timespec="seconds")
    os.makedirs(OUT, exist_ok=True)
    wallets, list_date, stale = wallet_lists(ts)
    groups = {g: defaultdict(lambda: {"net_usd": 0.0, "long_usd": 0.0, "short_usd": 0.0, "n_long": 0,
                                      "n_short": 0, "net_coins": 0.0}) for g in ("av", "all", "nonmm")}
    err, n_ok, kinds = [], 0, defaultdict(int)
    v1_lines, ext_lines = [], []
    for w in wallets:
        try:
            st = post({"type": "clearinghouseState", "user": w["address"]}, tries=3)
        except Exception as e:  # noqa: BLE001 - recorded in meta/runs; the wallet has no row in this snapshot
            err.append(w["address"])
            kinds[_err_kind(e)] += 1
            continue
        n_ok += 1
        pos, gross, net, nl, ns = parse_state(st)
        ms = st.get("marginSummary") or {}
        flags = snapshot_flags(w.get("flags"), len(pos), gross, net, nl, ns)
        for p in pos:
            sgn = 1 if p["szi"] > 0 else -1 if p["szi"] < 0 else 0
            for g in (["av"] if w["sel"] == "av" else []) + ["all"] + ([] if flags else ["nonmm"]):
                a = groups[g][p["coin"]]
                a["net_usd"] += sgn * p["value_usd"]
                a["net_coins"] += p["szi"]
                if sgn > 0:
                    a["long_usd"] += p["value_usd"]
                    a["n_long"] += 1
                elif sgn < 0:
                    a["short_usd"] += p["value_usd"]
                    a["n_short"] += 1
        if w["sel"] == "av":
            v1_lines.append(json.dumps({"ts": tss, "address": w["address"], "account_value": ms.get("accountValue"),
                                        "positions": pos, "v": LOGGER_V, "sel": "av", "ntl": ms.get("totalNtlPos"),
                                        "n_pos": len(pos), "gross_usd": round(gross), "net_usd": round(net),
                                        "flags": flags}))
        else:
            ext_lines.append(json.dumps({"ts": tss, "address": w["address"], "account_value": ms.get("accountValue"),
                                         "ntl": ms.get("totalNtlPos"), "flags": flags,
                                         "pos": [[p["coin"], p["szi"], round(p["value_usd"], 2), p["entry"], p["lev"],
                                                  p["liq_px"], p["upnl"]] for p in pos]}))
        time.sleep(PAUSE)
    # one write per file per run: a crash mid-run cannot leave a half snapshot
    if v1_lines:
        append_line(os.path.join(OUT, f"positions_{ts:%Y-%m}.jsonl"), "\n".join(v1_lines))
    if ext_lines:
        append_line(os.path.join(OUT, "ext", f"positions_{ts:%Y-%m-%d}.jsonl"), "\n".join(ext_lines))

    agg = groups["av"]
    path = os.path.join(OUT, f"agg_{ts:%Y-%m}.csv")
    new = not os.path.exists(path)
    with open(path, "a", newline="") as f:
        wr = csv.writer(f)
        if new:
            wr.writerow(["ts", "coin", "net_usd", "long_usd", "short_usd", "n_long", "n_short"])
        for coin, a in sorted(agg.items(), key=lambda kv: -abs(kv[1]["net_usd"])):
            wr.writerow([tss, coin, round(a["net_usd"]), round(a["long_usd"]),
                         round(a["short_usd"]), a["n_long"], a["n_short"]])
    gpath = os.path.join(OUT, "ext", f"groups_{ts:%Y-%m}.csv")
    os.makedirs(os.path.dirname(gpath), exist_ok=True)
    new = not os.path.exists(gpath)
    with open(gpath, "a", newline="") as f:
        wr = csv.writer(f)
        if new:
            wr.writerow(["ts", "coin", "group", "net_usd", "long_usd", "short_usd", "n_long", "n_short", "net_coins"])
        big = {c for c, a in groups["all"].items() if a["long_usd"] + a["short_usd"] >= GROUP_MIN_GROSS}
        for g, d in groups.items():
            for coin, a in sorted(d.items()):
                if coin in GROUP_COINS or coin in big:
                    wr.writerow([tss, coin, g, round(a["net_usd"]), round(a["long_usd"]), round(a["short_usd"]),
                                 a["n_long"], a["n_short"], round(a["net_coins"], 6)])
    append_line(os.path.join(OUT, "meta", f"runs_{ts:%Y-%m}.jsonl"), json.dumps({
        "ts": tss, "v": LOGGER_V, "n_av": sum(1 for w in wallets if w["sel"] == "av"),
        "n_ext": sum(1 for w in wallets if w["sel"] == "ext"), "n_ok": n_ok, "n_err": len(err), "err": err,
        "err_kinds": dict(kinds),
        "elapsed_s": round(time.time() - t0, 1), "list_date": list_date, "list_stale": stale}))
    try:
        compact(ts, past_months=os.environ.get("HL_GZIP_PAST_MONTHS") == "1")
    except Exception as e:  # noqa: BLE001
        print("compact error:", repr(e)[:200])
    top5 = sorted(agg.items(), key=lambda kv: -abs(kv[1]["net_usd"]))[:5]
    print(tss, f"wallets={len(wallets)} ok={n_ok} err={len(err)}",
          "; ".join(f"{c} net {a['net_usd']/1e6:+.1f}M ({a['n_long']}L/{a['n_short']}S)" for c, a in top5))


if __name__ == "__main__":
    main()
