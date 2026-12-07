#!/usr/bin/env python3
"""Second verifier of A9: END-TO-END runs of the daily job (live.analysis.run_all.run) on logger-format files written
by the verifier's OWN generator, on real BTC/ETH/SOL 5m prices, with NO information about future prices:
  gex : net gamma sign of Deribit BTC 'all' = price-only rule (even seeds: price below its 7-day mean, 10% blocks
        flipped; odd seeds: 7-day realized vol above its 30-day median); 0dte/1dte Markov; walls = round strike beyond
        the trailing 24h high / low, zero gamma = 24h mid-range (price-only S/R levels)
  hl  : 20 wallets; 12 directional wallets FOLLOW the 3-day price trend (+ persistent noise), 2 of them stop at random
        ('liquidated'), 2 two-sided market makers, 1 basket, 5 idle
  liq : 'brk' mechanism (breaks of the trailing 24h low / high, price-only) split over OKX / Bybit / Binance; 40% of
        OKX rows published 3-26 h late (event_ts kept, as logger v2 writes)
  sparse=True adds logger outages (gex days 10-90, hl days 20-56, liq days 30-75) so that the day-120 look is
        INSUFFICIENT for several tests and the fallback looks (180 / 240) decide.
Modes:
  --batch N [--sparse]   run_all.run(explore=False, now=T0 + look + 4 d) -> frozen verdicts -> CSV (resumable)
  --daily                the daily job day by day (explore=True) over 1..140 days: checks no CONFIRMED/CANDIDATE before
                         the look, no would-be verdict in the JSON, frozen file written once per look and never changed
  --trunc                physical truncation test: evaluate(cutoff) on the full folder == on a folder cut at the cutoff ==
                         with prices after cutoff + 4 days replaced by garbage (all numbers incl. A9 placebo p, floors)
"""
import argparse
import json
import math
import os
import re
import shutil
import sys
import time

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import verify_loggers_amend2_lib as X  # noqa: E402

from live.analysis import common as C  # noqa: E402
from live.analysis import gex_eval as G  # noqa: E402
from live.analysis import liq_eval as L  # noqa: E402
from live.analysis import run_all  # noqa: E402
from live.analysis import whales_eval as W  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
SCR = os.environ.get("VERIFY2_SCRATCH", "/tmp/claude-0/s/914018208470/scratchpad/v2/e2e")
COINS = ("BTC", "ETH", "SOL")
OKX_CT = {"BTC": 0.01, "ETH": 0.1, "SOL": 1.0}


def _lv(x, spot):
    return {"level": round(float(x), 1), "pts": round(float(x - spot), 1), "pct": round(100 * float(x - spot) / spot, 2)}


def gen(root, start, seed, days, sparse=False, plant=False):
    rng = np.random.default_rng(X.seed_of("e2e", start.isoformat(), seed, days, sparse))
    st, pxd = os.path.join(root, "state"), os.path.join(root, "prices")
    for sub in ("gex", "hl", "liq"):
        os.makedirs(os.path.join(st, sub), exist_ok=True)
    os.makedirs(pxd, exist_ok=True)
    end = start + pd.Timedelta(days=days)
    out_days = {"gex": (10, 90), "hl": (20, 56), "liq": (30, 75)} if sparse else {}

    def down(fam, t):
        if fam not in out_days:
            return False
        a, b = out_days[fam]
        return start + pd.Timedelta(days=a) <= t < start + pd.Timedelta(days=b)
    px = {}
    for c in COINS:
        px[c] = X.px_slice(c, start - pd.Timedelta(days=40), end + pd.Timedelta(days=5)).ffill()
    # ---------------- gex
    ts = pd.date_range(start, end - pd.Timedelta(minutes=15), freq="15min") + pd.Timedelta(seconds=120)
    n = len(ts)
    model = "markov" if plant else ("mech7" if seed % 2 == 0 else "mechvol")
    sgn = {"all": X.gamma_sign(model, ts, px["BTC"], rng), "0dte": X.gamma_sign("markov", ts, px["BTC"], rng),
           "1dte": X.gamma_sign("markov", ts, px["BTC"], rng)}
    if plant:          # POSITIVE CONTROL: BTC 5m returns x 1.6 while the logged gamma is negative (strong G2 effect)
        q = px["BTC"]
        si = C.asof_index(ts, q.index)
        neg = np.where(si >= 0, sgn["all"][np.clip(si, 0, None)] < 0, False)
        r = np.diff(np.log(q["close"].to_numpy(float)), prepend=np.nan)
        r = np.where(neg, 1.6 * r, r)
        px["BTC"] = X._rebuild(q, r)
    for c in COINS:
        o = px[c][px[c].index >= start - pd.Timedelta(days=10)].reset_index().rename(columns={"index": "ts"})
        o["volume"] = 1.0
        o.to_csv(os.path.join(pxd, f"{c}.csv"), index=False)
    bar = ts.floor("5min") - C.BAR
    lines = {}
    lv = {}
    for cur in ("BTC", "ETH"):
        p = px[cur]
        spot = p["close"].reindex(bar).to_numpy()
        hi24 = p["high"].rolling(288, min_periods=200).max().reindex(bar).to_numpy()
        lo24 = p["low"].rolling(288, min_periods=200).min().reindex(bar).to_numpy()
        step = 1000.0 if cur == "BTC" else 50.0
        L_ = {b: {"call_wall": np.empty(n), "put_wall": np.empty(n), "zero_gamma": np.empty(n)} for b in G.BUCKETS}
        state = {}
        for j in range(n):
            for b, m in (("0dte", 0.0), ("1dte", 0.003), ("all", 0.02)):
                if j == 0 or ts[j].minute < 15:
                    state[(b, "c")] = math.ceil(hi24[j] * (1 + m) / step) * step
                    state[(b, "p")] = math.floor(lo24[j] * (1 - m) / step) * step
                if spot[j] >= state[(b, "c")]:
                    state[(b, "c")] = math.ceil(spot[j] * 1.003 / step) * step
                if spot[j] <= state[(b, "p")]:
                    state[(b, "p")] = math.floor(spot[j] * 0.997 / step) * step
                L_[b]["call_wall"][j], L_[b]["put_wall"][j] = state[(b, "c")], state[(b, "p")]
                L_[b]["zero_gamma"][j] = 0.5 * (hi24[j] + lo24[j])
        lv[cur] = (spot, L_)
    for j in range(n):
        if down("gex", ts[j]):
            continue
        rec = {"ts": ts[j].isoformat(timespec="seconds"), "v": 2}
        for cur in ("BTC", "ETH"):
            spot, L_ = lv[cur]
            d = {"spot": round(float(spot[j]), 2)}
            for b in G.BUCKETS:
                s = sgn[b][j] if cur == "BTC" else (1 if rng.random() < 0.6 else -1)
                net = s * abs(rng.normal(25e6, 8e6)) * (1.0 if cur == "BTC" else 0.1)
                d[b] = {"net_gex_usd_per_1pct": int(net), "regime": "positive" if net > 0 else "negative",
                        **{t: _lv(L_[b][t][j], spot[j]) for t in G.TYPES}}
            rec[f"deribit_{cur}"] = d
        rec["ibit"] = {"error": "HTTP Error 403: Forbidden"}
        lines.setdefault(f"{ts[j]:%Y-%m}.jsonl", []).append(json.dumps(rec))
    for name, ls in lines.items():
        with open(os.path.join(st, "gex", name), "w") as f:
            f.write("\n".join(ls) + "\n")
    # ---------------- hl (trend-following directional wallets: no information beyond the past price path)
    kinds = ["dir"] * 12 + ["mm"] * 2 + ["basket"] + ["idle"] * 5
    addr = [f"0x{int(rng.integers(1, 2 ** 62)):040x}" for _ in kinds]
    unit = {c: 1.5e6 / float(px[c]["open"].iloc[-1]) for c in COINS}
    beta = rng.uniform(0.5, 2.0, 12)
    noise = {c: np.zeros(12) for c in COINS}
    dead_at = {0: int(n * rng.uniform(0.3, 0.7)), 1: int(n * rng.uniform(0.3, 0.7))}
    tr = {}
    for c in COINS:
        cl = px[c]["close"]
        r3 = np.log(cl / cl.shift(864))
        s3 = np.log(cl).diff().rolling(2016, min_periods=1000).std() * math.sqrt(864)
        tr[c] = np.tanh((r3 / s3).reindex(bar).to_numpy())
        if plant:      # POSITIVE CONTROL: wallets lean into the NEXT 24h return (planted whale skill, W2/W1)
            f24 = np.log(cl.shift(-288) / cl)
            tr[c] = np.tanh(3 * (f24 / (s3 / math.sqrt(3))).reindex(bar).to_numpy())
    closes = {c: px[c]["close"].reindex(bar).to_numpy() for c in COINS}
    dummy = [f"C{i:02d}" for i in range(14)]
    mm_body = ",".join(f'{{"coin": "{d}", "szi": {(-1) ** i * 1000.0}, "value_usd": 60000.0}}' for i, d in enumerate(dummy))
    bk_body = ",".join(f'{{"coin": "{d}", "szi": -1000.0, "value_usd": 80000.0}}' for d in dummy)
    lines = {}
    for j in range(n):
        for c in COINS:
            noise[c] = 0.995 * noise[c] + rng.normal(0, 0.1, 12)
        if down("hl", ts[j]):
            continue
        t = (ts[j] + pd.Timedelta(seconds=60)).isoformat(timespec="seconds")
        Ls = lines.setdefault(f"positions_{ts[j]:%Y-%m}.jsonl", [])
        for w, (a, k) in enumerate(zip(addr, kinds)):
            if k == "idle" or (w in dead_at and j >= dead_at[w]):
                body = ""
            elif k == "mm":
                body = mm_body
            elif k == "basket":
                body = bk_body
            else:
                parts = []
                for c in COINS:
                    sz = unit[c] * (beta[w] * np.nan_to_num(tr[c][j]) + noise[c][w])
                    parts.append(f'{{"coin": "{c}", "szi": {sz:.6f}, "value_usd": {abs(sz) * closes[c][j]:.2f}}}')
                body = ",".join(parts)
            Ls.append(f'{{"ts": "{t}", "address": "{a}", "account_value": "1000000.0", "positions": [{body}], "v": 2, '
                      f'"sel": "av", "flags": []}}')
    for name, ls in lines.items():
        with open(os.path.join(st, "hl", name), "w") as f:
            f.write("\n".join(ls) + "\n")
    # ---------------- liq ('brk', price-only)
    files = {}
    for c in COINS:
        full = px[c]
        u = X.mech_liq2(full, "brk", rng)
        m = (full.index >= start) & (full.index < end)
        idx = full.index[m]
        close = full["close"].to_numpy()[m]
        for side in ("long", "short"):
            usd = u[side][m]
            ks = np.flatnonzero(usd > 1.0)
            nrow = np.minimum(1 + (usd[ks] / 2e5).astype(int), 6)
            for k, mm in zip(ks, nrow):
                for q in rng.dirichlet(np.ones(mm)) * usd[k]:
                    ev = idx[k] + pd.Timedelta(seconds=float(rng.uniform(0, 299)))
                    e = rng.random()
                    ex = "okx" if e < 0.5 else ("bybit" if e < 0.8 else "binance")
                    lag = rng.uniform(3 * 3600, 26 * 3600) if (ex == "okx" and rng.random() < 0.4) else rng.uniform(0.5, 4)
                    rt = ev + pd.Timedelta(seconds=float(lag))
                    if rt >= end or down("liq", rt) or down("liq", ev):
                        continue
                    pr = float(close[k])
                    sym = f"{c}-USDT-SWAP" if ex == "okx" else f"{c}USDT"
                    qty = q / (OKX_CT[c] * pr) if ex == "okx" else q / pr
                    row = (f"{rt.isoformat(timespec='milliseconds')},{ex},{sym},{side},{pr:.4f},{qty:.4f},{q:.2f},"
                           f"{ev.isoformat(timespec='milliseconds')},{q / pr:.6f},2")
                    files.setdefault(f"liq_{rt:%Y-%m-%d}_v2.csv", []).append((rt.value, row))
    hdr = "recv_ts,exchange,symbol,side_liquidated,price,qty,usd,event_ts,qty_coin,v"
    for name, rows in files.items():
        rows.sort()
        with open(os.path.join(st, "liq", name), "w") as f:
            f.write(hdr + "\n" + "\n".join(r for _, r in rows) + "\n")
    return st, pxd


# ------------------------------------------------------------------ batch: frozen verdicts at the scheduled looks

OUT = os.path.join(HERE, "verify_loggers_amend2_e2e.csv")


def e2e_starts(n, days, seed=23):
    rng = np.random.default_rng(seed)
    first = pd.Timestamp("2023-02-20", tz="UTC")
    last = pd.Timestamp("2026-12-05", tz="UTC") - pd.Timedelta(days=days + 6)
    return [first + pd.Timedelta(days=int(d)) for d in rng.integers(0, (last - first).days, n)]


def batch(n, sparse):
    days = 190 if sparse else 126
    done = set()
    if os.path.exists(OUT):
        d = pd.read_csv(OUT)
        done = set(zip(d["seed"], d["sparse"]))
    for i, s0 in enumerate(e2e_starts(n, days, 23 + int(sparse))):
        seed = 3000 + i + (500 if sparse else 0)
        if (seed, sparse) in done:
            continue
        t = time.time()
        root = os.path.join(SCR, f"b{seed}")
        shutil.rmtree(root, ignore_errors=True)
        st, pxd = gen(root, s0, seed, days, sparse)
        tg = time.time() - t
        res, _txt = run_all.run(state=st, prices_src="dir:" + pxd, secondary=True, quiet=True,
                                now=s0 + pd.Timedelta(days=days - 1), explore=False,
                                out=os.path.join(root, "report.md"))
        rows = []
        for fam, fz in res.confirmatory["frozen"]["families"].items():
            for tid, s in fz["tests"].items():
                conf = s.get("conf") or {}
                rows.append({"seed": seed, "sparse": sparse, "start": s0.isoformat(), "family": fam, "id": tid,
                             "primary": s.get("primary", True), "verdict": s["verdict"], "look_day": s.get("look_day"),
                             "est_conf": conf.get("est"), "t_day": conf.get("t_day"), "n_days": conf.get("n_days"),
                             "t_crit": (s.get("crit") or {}).get("t_confirm"), "p": conf.get("p"),
                             "p_floor": conf.get("p_floor"), "why": s.get("why", "")[:160],
                             "looks": ",".join(sorted(fz["looks"].keys(), key=int)),
                             "hashes": len((fz["looks"].get(str(s.get("look_day"))) or {}).get("hashes") or {})})
        if not rows:
            rows = [{"seed": seed, "sparse": sparse, "start": s0.isoformat(), "family": "", "id": "", "verdict": "NONE"}]
        pd.DataFrame(rows).to_csv(OUT, mode="a", header=not os.path.exists(OUT), index=False)
        shutil.rmtree(root, ignore_errors=True)
        print(f"ds {i} seed {seed} sparse {sparse} {s0.date()} gen {tg:.0f}s total {time.time() - t:.0f}s "
              + " ".join(f"{r['id']}:{str(r['verdict'])[:4]}@{r.get('look_day')}" for r in rows if r.get("primary") is True),
              flush=True)


# ------------------------------------------------------------------ daily replay

VERDICT_RE = re.compile(r"CONFIRMED|CANDIDATE|Bonferroni|t crit|placebo p <=|A9:|A9\.7:|not separable|beyond the bar")


def _walk_strings(o, path=""):
    if isinstance(o, dict):
        for k, v in o.items():
            yield from _walk_strings(v, f"{path}.{k}")
    elif isinstance(o, list):
        for i, v in enumerate(o):
            yield from _walk_strings(v, f"{path}[{i}]")
    elif isinstance(o, str):
        yield path, o


def _ts_of_line(ln, jsonl):
    if jsonl:
        i = ln.find('"ts": "')
        return ln[i + 7:ln.find('"', i + 7)]
    return ln.split(",", 1)[0]


def sync_until(src_state, dst_state, src_px, dst_px, now):
    """Materialize the logger files as the server would have them at `now` (records strictly before now) and prices
    up to the last closed 5m bar before now."""
    lim = now.isoformat()
    for sub in ("gex", "hl", "liq"):
        for nm in sorted(os.listdir(os.path.join(src_state, sub))):
            a, b = os.path.join(src_state, sub, nm), os.path.join(dst_state, sub, nm)
            jsonl = nm.endswith(".jsonl")
            with open(a) as f:
                ls = f.read().splitlines()
            head = [] if jsonl else ls[:1]
            body = ls if jsonl else ls[1:]
            body = [x for x in body if x.strip()]
            if not body or _ts_of_line(body[0], jsonl) >= lim:
                continue
            keep = body if _ts_of_line(body[-1], jsonl) < lim else [x for x in body if _ts_of_line(x, jsonl) < lim]
            with open(b, "w") as f:
                f.write("\n".join(head + keep) + "\n")
    for nm in os.listdir(src_px):
        d = pd.read_csv(os.path.join(src_px, nm))
        t = pd.to_datetime(d["ts"], utc=True)
        d[(t + C.BAR <= now).to_numpy()].to_csv(os.path.join(dst_px, nm), index=False)


def daily(days_total=140, step_early=1, seed=4242, start=None, plant=False, days_list=None):
    s0 = start or pd.Timestamp("2024-03-11", tz="UTC")
    root = os.path.join(SCR, f"daily{seed}{'p' if plant else ''}")
    log_path = os.path.join(HERE, f"verify_loggers_amend2_daily{'_plant' if plant else ''}.jsonl")
    done = set()
    if os.path.exists(log_path):
        for ln in open(log_path):
            done.add(json.loads(ln)["day"])
    src = os.path.join(root, "src")
    if not os.path.exists(os.path.join(src, "state")):
        gen(src, s0, seed, days_total, plant=plant)
    st, pxd_all = os.path.join(root, "state"), os.path.join(src, "prices")
    pxd = os.path.join(root, "prices")
    for sub in ("gex", "hl", "liq"):
        os.makedirs(os.path.join(st, sub), exist_ok=True)
    os.makedirs(pxd, exist_ok=True)
    frozen_path = os.path.join(st, run_all.FROZEN_NAME)
    prev_raw = open(frozen_path).read() if os.path.exists(frozen_path) else None
    for d in (days_list or range(1, days_total + 1, step_early)):
        if d in done:
            continue
        now = s0 + pd.Timedelta(days=d, hours=0, minutes=40)      # the job runs daily at 00:40 UTC
        sync_until(os.path.join(src, "state"), st, pxd_all, pxd, now)   # the server has only records before `now`
        t = time.time()
        out = os.path.join(root, "report.md")
        res, txt = run_all.run(state=st, prices_src="dir:" + pxd, secondary=True, quiet=True, now=now, explore=True,
                               out=out)
        js = json.load(open(os.path.splitext(out)[0] + ".json"))
        raw = open(frozen_path).read() if os.path.exists(frozen_path) else None
        fz = json.loads(raw) if raw else {"families": {}}
        # verdict words: anywhere in the report except the final-verdict section 2 rows of frozen looks
        sec2 = txt.split("## 3.")[0]
        rest = txt[len(sec2):]
        rows_verdict = [ln for ln in txt.splitlines() if ln.startswith("|") and ("CONFIRMED_STAT" in ln or "CANDIDATE" in ln)]
        leak_rest = [ln for ln in rest.splitlines() if re.search(r"CONFIRMED_STAT|CANDIDATE|≥ 3[,.]\d|p ≤ 0[,.]003", ln)]
        expl = js.get("exploratory_results", {})
        bad_json = []
        for fam, r in expl.items():
            for tt in r.get("tests", []) + r.get("secondary", []):
                if tt.get("verdict") not in ("EXPLORATORY", "INSUFFICIENT"):
                    bad_json.append(f"{fam}.{tt.get('id')}.verdict={tt.get('verdict')}")
                if "attribution" in tt:
                    bad_json.append(f"{fam}.{tt.get('id')}.attribution")
                if tt.get("verdict") == "EXPLORATORY" and tt.get("why") != run_all.EXPLORE_WHY:
                    bad_json.append(f"{fam}.{tt.get('id')}.why")
        str_hits = [(p, s[:80]) for p, s in _walk_strings(expl) if VERDICT_RE.search(s)]
        look_days = {f: sorted(int(k) for k in v.get("looks", {})) for f, v in fz.get("families", {}).items()}
        n_frozen = {f: {k: x["verdict"] for k, x in v.get("tests", {}).items()} for f, v in fz.get("families", {}).items()}
        changed = prev_raw is not None and raw != prev_raw
        new_file = prev_raw is None and raw is not None
        rec = {"day": d, "sec": round(time.time() - t, 1), "looks": look_days, "frozen": n_frozen,
               "verdict_rows_in_report": len(rows_verdict), "verdict_like_outside_sec2": leak_rest[:3],
               "json_bad_fields": bad_json[:5], "json_verdict_strings": str_hits[:5], "frozen_changed": changed,
               "frozen_created": new_file, "report_lines": len(txt.splitlines())}
        prev_raw = raw
        with open(log_path, "a") as f:
            f.write(json.dumps(rec, default=str) + "\n")
        if d in (60, 119, 120, 122, 123, 124, 130, 140):
            shutil.copy(out, os.path.join(root, f"report_day{d}.md"))
            shutil.copy(os.path.splitext(out)[0] + ".json", os.path.join(root, f"report_day{d}.json"))
        print(json.dumps({k: rec[k] for k in ("day", "sec", "looks", "verdict_rows_in_report", "frozen_changed",
                                               "frozen_created")}), flush=True)


# ------------------------------------------------------------------ physical truncation (E2E, with the A9 placebo)

def _numbers(r):
    out = {}
    for t in r.get("tests", []) + r.get("secondary", []):
        for part in ("full", "exp", "conf"):
            st = t.get(part) or {}
            for k in ("n", "est", "t_day", "t_week", "p", "p_floor", "placebo_t_mean", "n_events", "n_real", "n_plac",
                      "share_neg"):
                v = st.get(k)
                if v is not None:
                    out[f"{t['id']}.{part}.{k}"] = float(v) if v == v else None
        out[f"{t['id']}.verdict"] = t.get("verdict")
        if "trend_phi" in t:
            out[f"{t['id']}.trend_phi"] = t["trend_phi"] if t["trend_phi"] == t["trend_phi"] else None
    return out


def _cut_folder(st, dst, cut):
    shutil.rmtree(dst, ignore_errors=True)
    shutil.copytree(st, dst)
    for root, _d, files in os.walk(dst):
        for nm in files:
            p = os.path.join(root, nm)
            if nm.endswith(".jsonl"):
                keep = [ln for ln in open(p) if ln.strip() and pd.Timestamp(json.loads(ln)["ts"]) < cut]
                open(p, "w").write("".join(keep))
            elif nm.startswith("liq_") and nm.endswith(".csv"):
                ls = open(p).read().splitlines()
                keep = [ls[0]] + [ln for ln in ls[1:] if pd.Timestamp(ln.split(",")[0]) < cut]
                open(p, "w").write("\n".join(keep) + "\n")


def trunc(seed=777, days=130, look=120):
    s0 = pd.Timestamp("2025-06-02", tz="UTC")
    root = os.path.join(SCR, f"trunc{seed}")
    shutil.rmtree(root, ignore_errors=True)
    st, pxd = gen(root, s0, seed, days)
    cut = s0 + pd.Timedelta(days=look)
    gdir = os.path.join(root, "prices_garbage")
    os.makedirs(gdir, exist_ok=True)
    rng = np.random.default_rng(5)
    for c in C.PRIMARY_COINS:
        d = pd.read_csv(os.path.join(pxd, f"{c}.csv"))
        t = pd.to_datetime(d["ts"], utc=True)
        m = (t > cut + pd.Timedelta(days=4)).to_numpy()
        for col in ("open", "high", "low", "close"):
            d.loc[m, col] = d.loc[m, col] * np.exp(rng.normal(0, 0.05, m.sum()))
        d.to_csv(os.path.join(gdir, f"{c}.csv"), index=False)
    tdir = os.path.join(root, "state_cut")
    _cut_folder(st, tdir, cut)
    res = {}
    for fam in ("gex", "hl", "liq"):
        runs = {}
        for name, folder, pdir in (("full", st, pxd), ("cut_folder", tdir, pxd), ("garbage_prices", st, gdir)):
            prices = C.Prices("dir:" + pdir)
            f = os.path.join(folder, fam)
            t = time.time()
            if fam == "gex":
                r = G.evaluate(f, prices, True, cutoff=cut)
            elif fam == "hl":
                r = W.evaluate(f, prices, None, True, cutoff=cut)
            else:
                r = L.evaluate(f, prices, None, True, allow_network=False, cutoff=cut)
            runs[name] = _numbers(r)
            print(fam, name, f"{time.time() - t:.0f}s", flush=True)
        a = runs["full"]
        diffs = {}
        for name in ("cut_folder", "garbage_prices"):
            b = runs[name]
            bad = [k for k in set(a) | set(b) if not (a.get(k) == b.get(k) or (
                isinstance(a.get(k), float) and isinstance(b.get(k), float)
                and math.isclose(a[k], b[k], rel_tol=1e-9, abs_tol=1e-12)))]
            diffs[name] = sorted(bad)
        prim = {k: v for k, v in a.items() if k.split(".")[0] in ("G1", "G2", "G3", "G4", "W1", "W2", "L1", "L2")
                and (k.endswith("verdict") or k.endswith("conf.p") or k.endswith("conf.p_floor"))}
        res[fam] = {"numbers_compared": len(a), "diff_vs_cut_folder": diffs["cut_folder"][:20],
                    "n_diff_vs_cut_folder": len(diffs["cut_folder"]),
                    "diff_vs_garbage_prices": diffs["garbage_prices"][:20],
                    "n_diff_vs_garbage_prices": len(diffs["garbage_prices"]), "primary": prim,
                    "placebo_p_numbers": sum(1 for k, v in a.items() if k.endswith(".p") and v is not None)}
    with open(os.path.join(HERE, "verify_loggers_amend2_trunc_e2e.json"), "w") as f:
        json.dump(res, f, indent=1, default=str)
    print(json.dumps(res, indent=1, default=str))
    shutil.rmtree(root, ignore_errors=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--batch", type=int, default=0)
    ap.add_argument("--sparse", action="store_true")
    ap.add_argument("--daily", action="store_true")
    ap.add_argument("--daily-days", type=int, default=140)
    ap.add_argument("--trunc", action="store_true")
    ap.add_argument("--daily-plant", action="store_true")
    a = ap.parse_args()
    if a.daily_plant:
        daily(140, seed=4343, plant=True, days_list=[1, 20, 40, 60, 80, 100] + list(range(110, 141)))
    if a.trunc:
        trunc()
    if a.daily:
        daily(a.daily_days)
    if a.batch:
        batch(a.batch, a.sparse)


if __name__ == "__main__":
    main()
