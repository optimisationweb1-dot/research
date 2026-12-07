#!/usr/bin/env python3
"""Snapshot GEX levels every run (cron every 15 min) to build a history that does not exist for free.

Sources:
  - Deribit BTC/ETH options (public API) via trading/gex_levels.py (all expiries, 0DTE, 1DTE)
  - IBIT options (BlackRock BTC ETF, ~half of BTC options OI by press reports) via CBOE delayed quotes JSON
    (15-min delayed, gamma supplied by CBOE; check CBOE terms of use before relying on it). IBIT strikes are
    converted to BTC-price equivalents with the ratio BTC spot / IBIT price.
Output: live/state/gex/YYYY-MM.jsonl, one JSON object per snapshot.

Format v2 (2026-12, backward compatible: every v1 key is still written with the same meaning; v2 only ADDS keys):
  top level      "v": 2, "elapsed_s"
  deribit_<CUR>  "raw": per bucket (all / 0dte / 1dte):
                     n, oi_call, oi_put            number of options, open interest in coins
                     gamma_call, gamma_put         UNSIGNED USD gamma per 1% move of all calls / all puts
                     strikes: [[strike, gamma_call, gamma_put, oi_call, oi_put], ...] within +-GEX_RAW_SPAN of spot
                 "raw"["by_expiry"]: [[expiry_iso, n, oi_call, oi_put, gamma_call, gamma_put], ...]
                 With these, any dealer-sign convention s_c, s_p in {+1, -1} can be evaluated later:
                 net = s_c * gamma_call + s_p * gamma_put. v1 "net_gex_usd_per_1pct" is s_c = +1, s_p = -1.
  ibit           "raw": same per-bucket structure, strikes in IBIT dollars (NOT converted), plus
                     n_no_gamma (options with OI but no CBOE gamma), dte0_days / dte1_days
                 "fresh": true when the US market is open (15-min delay included) and the IBIT price moved
                     since the previous snapshot. When it is false, the v1 ratio BTC spot / IBIT price mixes a
                     live BTC price with a stale IBIT close, so v1 "call_wall_btc"/"put_wall_btc" drift with BTC.
                 "btc_per_ibit_ref": median of the last <= 20 FRESH ratios (BTC per IBIT share is almost
                     constant), "call_wall_btc_ref"/"put_wall_btc_ref" per bucket: walls converted with it.
                 "http_date", "http_last_modified": response headers (to pin down the CBOE timestamp time zone)
  errors         {"error", "error_type", "http_status"} instead of data, as in v1 (v1 had only "error")
Full option chain (for recomputing zero gamma under other conventions): live/state/gex/chain/YYYY-MM-DD.jsonl.gz,
one line per currency every GEX_CHAIN_EVERY_MIN minutes (default 60, 0 = off):
  {"ts", "src", "spot", "cols": ["expiry", "strike", "cp", "oi", "iv"(, "gamma")], "opts": [[...], ...]}

  python3 -m live.loggers.gex_logger              # one snapshot
  python3 -m live.loggers.gex_logger --compact    # gzip month files older than the current month (opt-in)
"""
import gzip
import json
import os
import statistics
import sys
import time
import urllib.request
from collections import defaultdict
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
import gex_levels as G  # noqa: E402

from live.loggers._util import compact_dir, err_info, read_json, write_json_atomic  # noqa: E402

OUT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "state", "gex")
CBOE = "https://cdn.cboe.com/api/global/delayed_quotes/options/IBIT.json"
LOGGER_V = 2
RAW_SPAN = float(os.environ.get("GEX_RAW_SPAN", "0.35"))
CHAIN_EVERY_MIN = int(os.environ.get("GEX_CHAIN_EVERY_MIN", "60"))


# ------------------------------------------------------------------ raw inputs (v2)

def raw_bucket(rows, center, span=RAW_SPAN):
    """rows: iterable of (strike, cp, oi, usd_gamma_per_1pct). Unsigned call/put sums and per-strike detail."""
    acc = defaultdict(lambda: [0.0, 0.0, 0.0, 0.0])
    n = 0
    for k, cp, oi, g in rows:
        a = acc[k]
        n += 1
        if cp == "C":
            a[0] += g
            a[2] += oi
        else:
            a[1] += g
            a[3] += oi
    lo, hi = center * (1 - span), center * (1 + span)
    return {"n": n,
            "oi_call": round(sum(a[2] for a in acc.values()), 2), "oi_put": round(sum(a[3] for a in acc.values()), 2),
            "gamma_call": round(sum(a[0] for a in acc.values())), "gamma_put": round(sum(a[1] for a in acc.values())),
            "strikes": [[k, round(a[0]), round(a[1]), round(a[2], 2), round(a[3], 2)]
                        for k, a in sorted(acc.items()) if lo <= k <= hi]}


def _deribit_rows(opts, spot):
    return [(o["k"], o["cp"], o["oi"], G.bs_gamma(spot, o["k"], o["t"], o["iv"]) * o["oi"] * spot * spot * 0.01)
            for o in opts]


def deribit_snapshot(cur, chain_out=None):
    spot, opts = G.load(cur)
    exps = sorted({o["expiry"] for o in opts})
    now = datetime.now(timezone.utc)
    near = [e for e in exps if (e - now).total_seconds() < 86400]
    e0 = near[0] if near else None
    e1 = next((e for e in exps if e != e0), None)
    by_k = G.gex_by_strike(opts, spot)
    top = sorted(by_k.items(), key=lambda kv: -abs(kv[1]))[:40]
    snap = {"spot": spot, "all": G.levels(opts, spot),
            "0dte": G.levels([o for o in opts if o["expiry"] == e0], spot) if e0 else None,
            "1dte": G.levels([o for o in opts if o["expiry"] == e1], spot) if e1 else None,
            "expiry_0dte": e0, "expiry_1dte": e1,
            "strikes_top40": [[k, round(v)] for k, v in top]}
    # ---- v2 additions
    try:
        raw = {"all": raw_bucket(_deribit_rows(opts, spot), spot)}
        if e0:
            raw["0dte"] = raw_bucket(_deribit_rows([o for o in opts if o["expiry"] == e0], spot), spot)
        if e1:
            raw["1dte"] = raw_bucket(_deribit_rows([o for o in opts if o["expiry"] == e1], spot), spot)
        by_e = []
        for e in exps:
            b = raw_bucket(_deribit_rows([o for o in opts if o["expiry"] == e], spot), spot)
            by_e.append([e.isoformat(), b["n"], b["oi_call"], b["oi_put"], b["gamma_call"], b["gamma_put"]])
        raw["by_expiry"] = by_e
        raw["span"] = RAW_SPAN
        snap["raw"] = raw
        if chain_out is not None:
            chain_out.append({"src": f"deribit_{cur}", "spot": spot, "cols": ["expiry", "strike", "cp", "oi", "iv"],
                              "opts": [[o["expiry"].strftime("%Y-%m-%dT%H"), o["k"], o["cp"], o["oi"],
                                        round(o["iv"], 4)] for o in opts]})
    except Exception as e:  # noqa: BLE001 - v2 extras must never cost us the v1 snapshot
        snap["raw"] = err_info(e)
    return snap


def parse_occ(sym):
    # IBIT260930C00030000 -> (date, 'C', 30.0)
    root = sym[:-15]
    d, cp, k = sym[len(root):len(root) + 6], sym[-9], int(sym[-8:]) / 1000
    return datetime.strptime(d, "%y%m%d").date(), cp, k


def _nth_sunday(year, month, n):
    d = datetime(year, month, 1)
    d += timedelta(days=(6 - d.weekday()) % 7)
    return d + timedelta(days=7 * (n - 1))


def us_market_open_delayed(ts):
    """True if CBOE 15-min delayed quotes are moving at UTC time ts: Mon-Fri 09:45-16:15 New York time
    (US DST: second Sunday of March .. first Sunday of November). Exchange holidays are NOT known here;
    the caller also requires the price to have moved."""
    naive = ts.astimezone(timezone.utc).replace(tzinfo=None)
    dst = _nth_sunday(naive.year, 3, 2) + timedelta(hours=7) <= naive < _nth_sunday(naive.year, 11, 1) + timedelta(hours=6)
    ny = naive - timedelta(hours=4 if dst else 5)
    return ny.weekday() < 5 and (9, 45) <= (ny.hour, ny.minute) <= (16, 15)


def ibit_snapshot(btc_spot, now=None, payload=None, state_path=None, chain_out=None):
    """payload: already parsed CBOE JSON (tests); otherwise it is downloaded."""
    hdr = {}
    if payload is None:
        req = urllib.request.Request(CBOE, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=60) as r:
            hdr = {"http_date": r.headers.get("Date"), "http_last_modified": r.headers.get("Last-Modified")}
            d = json.load(r)
    else:
        d = payload
    now = now or datetime.now(timezone.utc)
    data = d["data"]
    s = float(data["current_price"])
    ratio = btc_spot / s
    today = now.date()
    groups = {"all": defaultdict(float), "0dte": defaultdict(float), "1dte": defaultdict(float)}
    exps = sorted({parse_occ(o["option"])[0] for o in data["options"] if o.get("open_interest")})
    fut = [e for e in exps if e >= today]
    e0 = fut[0] if fut else None
    e1 = fut[1] if len(fut) > 1 else None
    rows = {"all": [], "0dte": [], "1dte": []}
    n_no_gamma, chain = 0, []
    for o in data["options"]:
        oi, g = float(o.get("open_interest") or 0), float(o.get("gamma") or 0)
        if oi and not g:
            n_no_gamma += 1
        if not oi or not g:
            continue
        exp, cp, k = parse_occ(o["option"])
        if exp < today:
            continue
        gex_abs = g * oi * 100 * s * s * 0.01
        gex = gex_abs * (1 if cp == "C" else -1)
        kb = round(k * ratio, -2)
        groups["all"][kb] += gex
        rows["all"].append((k, cp, oi, gex_abs))
        chain.append([exp.isoformat(), k, cp, oi, o.get("iv"), g])
        if exp == e0:
            groups["0dte"][kb] += gex
            rows["0dte"].append((k, cp, oi, gex_abs))
        if exp == e1:
            groups["1dte"][kb] += gex
            rows["1dte"].append((k, cp, oi, gex_abs))
    out = {"cboe_timestamp": d.get("timestamp"), "ibit_price": s, "btc_per_ibit_ratio": ratio,
           "expiry_0dte": str(e0), "expiry_1dte": str(e1)}
    for name, gk in groups.items():
        above = {k: v for k, v in gk.items() if k > btc_spot}
        below = {k: v for k, v in gk.items() if k < btc_spot}
        out[name] = {"net_gex_usd_per_1pct": round(sum(gk.values())),
                     "call_wall_btc": max(above, key=above.get) if above else None,
                     "put_wall_btc": min(below, key=below.get) if below else None,
                     "strikes_top20": [[k, round(v)] for k, v in sorted(gk.items(), key=lambda kv: -abs(kv[1]))[:20]]}
    # ---- v2 additions
    try:
        out.update(hdr)
        st_path = state_path or os.path.join(OUT, "ibit_ratio_state.json")
        st = read_json(st_path, {}) or {}
        prev = st.get("last_price")
        fresh = us_market_open_delayed(now) and prev is not None and abs(float(prev) - s) > 1e-9
        hist = list(st.get("fresh_ratios") or [])
        if fresh:
            hist = (hist + [[now.isoformat(timespec="seconds"), ratio]])[-20:]
        ref = statistics.median(x[1] for x in hist) if hist else None
        out["fresh"] = bool(fresh)
        out["btc_per_ibit_ref"] = ref
        out["btc_spot_used"] = btc_spot
        raw = {"span": RAW_SPAN, "n_no_gamma": n_no_gamma,
               "dte0_days": (e0 - today).days if e0 else None, "dte1_days": (e1 - today).days if e1 else None}
        for name in ("all", "0dte", "1dte"):
            raw[name] = raw_bucket(rows[name], s)
            if ref:
                net = defaultdict(float)
                for k, cp, _oi, gabs in rows[name]:
                    net[k] += gabs if cp == "C" else -gabs
                above = {k: v for k, v in net.items() if k * ref > btc_spot}
                below = {k: v for k, v in net.items() if k * ref < btc_spot}
                out[name]["call_wall_btc_ref"] = round(max(above, key=above.get) * ref, 1) if above else None
                out[name]["put_wall_btc_ref"] = round(min(below, key=below.get) * ref, 1) if below else None
                out[name]["call_wall_ibit"] = max(above, key=above.get) if above else None
                out[name]["put_wall_ibit"] = min(below, key=below.get) if below else None
        out["raw"] = raw
        write_json_atomic(st_path, {"last_price": s, "last_ts": now.isoformat(timespec="seconds"),
                                    "last_cboe_timestamp": d.get("timestamp"), "fresh_ratios": hist})
        if chain_out is not None:
            chain_out.append({"src": "ibit", "spot": s, "cols": ["expiry", "strike", "cp", "oi", "iv", "gamma"],
                              "opts": chain})
    except Exception as e:  # noqa: BLE001 - v2 extras must never cost us the v1 snapshot
        out["raw"] = err_info(e)
    return out


def chain_due(ts):
    """Write the full chain when this run is the first one inside a GEX_CHAIN_EVERY_MIN window."""
    if CHAIN_EVERY_MIN <= 0:
        return False
    marker = os.path.join(OUT, "chain", ".last")
    slot = int(ts.timestamp() // (CHAIN_EVERY_MIN * 60))
    return (read_json(marker, {}) or {}).get("slot") != slot


def write_chain(ts, chain):
    if not chain:
        return
    folder = os.path.join(OUT, "chain")
    os.makedirs(folder, exist_ok=True)
    with gzip.open(os.path.join(folder, f"{ts:%Y-%m-%d}.jsonl.gz"), "at") as f:
        for c in chain:
            f.write(json.dumps({"ts": ts.isoformat(timespec="seconds"), **c}, default=str) + "\n")
    write_json_atomic(os.path.join(folder, ".last"), {"slot": int(ts.timestamp() // (CHAIN_EVERY_MIN * 60))})


def compact(now=None, dry_run=False):
    """gzip YYYY-MM.jsonl of months before the current one. Opt-in: other tools may expect plain .jsonl."""
    cur = f"{(now or datetime.now(timezone.utc)):%Y-%m}"
    return compact_dir(OUT, r"(\d{4}-\d{2})\.jsonl", lambda m: m.group(1) < cur, dry_run)


def main():
    if "--compact" in sys.argv:
        for name, a, b in compact(dry_run="--dry-run" in sys.argv):
            print("gzip", name, a, "->", b)
        return
    t0 = time.time()
    ts = datetime.now(timezone.utc)
    snap = {"ts": ts.isoformat(timespec="seconds"), "v": LOGGER_V}
    chain = [] if chain_due(ts) else None
    for cur in ("BTC", "ETH"):
        for attempt in (1, 2):
            try:
                snap[f"deribit_{cur}"] = deribit_snapshot(cur, chain)
                break
            except Exception as e:  # noqa: BLE001
                snap[f"deribit_{cur}"] = err_info(e)
                if attempt == 1:
                    time.sleep(3)
    try:
        snap["ibit"] = ibit_snapshot(snap["deribit_BTC"]["spot"], now=ts, chain_out=chain)
    except Exception as e:  # noqa: BLE001
        snap["ibit"] = err_info(e)
    snap["elapsed_s"] = round(time.time() - t0, 2)
    os.makedirs(OUT, exist_ok=True)
    with open(os.path.join(OUT, f"{ts:%Y-%m}.jsonl"), "a") as f:
        f.write(json.dumps(snap, default=str) + "\n")
    try:
        write_chain(ts, chain)
    except Exception as e:  # noqa: BLE001
        print("chain write error:", repr(e)[:200])
    if os.environ.get("GEX_GZIP_PAST_MONTHS") == "1":
        compact(ts)
    b = snap.get("deribit_BTC", {})
    print(ts.isoformat(timespec="seconds"), "BTC", b.get("spot"), "0dte",
          (b.get("0dte") or {}).get("call_wall"), "| IBIT all call wall",
          (snap.get("ibit", {}).get("all") or {}).get("call_wall_btc"),
          "| ibit", "ok" if "error" not in snap.get("ibit", {}) else snap["ibit"].get("error"))


if __name__ == "__main__":
    main()
