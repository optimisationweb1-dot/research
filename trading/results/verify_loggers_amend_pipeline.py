#!/usr/bin/env python3
"""Verifier: END-TO-END null through run_all (the job the server runs daily) on logger-format files.

Each dataset: a random 250-day stretch of REAL BTC/ETH/SOL 5m prices (2023-2026) and logger files (v2 formats) written
by the verifier's own generator, all with NO information about future prices:
  gex  15-min snapshots, Deribit BTC/ETH; net gamma sign = Markov chain (mean regime 2 days); walls = round strikes
       near price (reset daily, moved outward when crossed); zero gamma = price x (1 + noise); IBIT errors
  hl   15-min snapshots of 20 wallets: 12 directional (random-walk positions independent of prices, 2 of them stop
       trading after a drawdown = 'liquidated' wallets), 2 market makers (14 coins, two-sided), 1 basket, 5 idle
  liq  liquidations = noisy function of each bar's own move in sigma units (price-only), split over OKX/Bybit/Binance;
       40% of OKX rows published 3-26 h late (event_ts kept, as logger v2 writes)
run_all.run(explore=False, now=T0+250 d) computes every scheduled look (A7) exactly as the daily job would on that
day; the frozen verdicts (primary + up to 3 secondary per family) are collected. Mode --daily replays the job day by
day on one dataset and checks that the frozen file is written once per look and never changes afterwards.

    cd trading && nice -n 15 python3 results/verify_loggers_amend_pipeline.py --n 30
    cd trading && nice -n 15 python3 results/verify_loggers_amend_pipeline.py --daily 1
"""
import argparse
import json
import math
import os
import shutil
import sys
import time

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import verify_loggers_amend_lib as V  # noqa: E402

from live.analysis import run_all  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "verify_loggers_amend_pipeline.csv")
SCR = os.environ.get("VERIFY_SCRATCH", "/tmp/claude-0/s/914018208470/scratchpad/vpipe")
COINS = ("BTC", "ETH", "SOL")
DAYS = 250
OKX_CT = {"BTC": 0.01, "ETH": 0.1, "SOL": 1.0}


def _lv(x, spot):
    return {"level": round(float(x), 1), "pts": round(float(x - spot), 1), "pct": round(100 * float(x - spot) / spot, 2)}


def gen(root, start, seed):
    rng = np.random.default_rng(seed)
    st = os.path.join(root, "state")
    pxd = os.path.join(root, "prices")
    for sub in ("gex", "hl", "liq"):
        os.makedirs(os.path.join(st, sub), exist_ok=True)
    os.makedirs(pxd, exist_ok=True)
    end = start + pd.Timedelta(days=DAYS)
    px = {}
    for c in COINS:
        p = V.px_slice(c, start - pd.Timedelta(days=10), end + pd.Timedelta(days=4)).ffill()
        px[c] = p
        out = p.reset_index().rename(columns={"index": "ts"})
        out["volume"] = 1.0
        out.to_csv(os.path.join(pxd, f"{c}.csv"), index=False)
    # ---------------- gex
    ts = pd.date_range(start, end - pd.Timedelta(minutes=15), freq="15min")
    n = len(ts)
    sign = {}
    for b in ("all", "0dte", "1dte"):
        s = np.empty(n)
        cur = 1 if rng.random() < 0.5 else -1
        flips = rng.random(n) < 1 / 192
        for j in range(n):
            if flips[j]:
                cur = -cur
            s[j] = cur
        sign[b] = s
    lines = {}
    lvstate = {}
    for cur_coin, steps in (("BTC", (500.0, 1000.0, 1000.0)), ("ETH", (25.0, 50.0, 50.0))):
        spot = px[cur_coin]["open"].reindex(ts.floor("5min")).to_numpy()
        lvstate[cur_coin] = (spot, [])
        cur = {}
        for j in range(n):
            x = spot[j]
            if j == 0 or (ts[j].hour == 8 and ts[j].minute == 0):
                for b, step, lo_, hi_ in (("0dte", steps[0], 0.002, 0.012), ("1dte", steps[1], 0.004, 0.02),
                                          ("all", steps[2], 0.02, 0.08)):
                    cur[b] = {"call_wall": math.ceil(x * (1 + rng.uniform(lo_, hi_)) / step) * step,
                              "put_wall": math.floor(x * (1 - rng.uniform(lo_, hi_)) / step) * step,
                              "zero_gamma": x * (1 + rng.normal(0, 0.01 if b != "all" else 0.02)), "step": step}
            for b in ("0dte", "1dte", "all"):
                d = cur[b]
                if x >= d["call_wall"]:
                    d["call_wall"] = math.ceil(x * 1.003 / d["step"]) * d["step"]
                if x <= d["put_wall"]:
                    d["put_wall"] = math.floor(x * 0.997 / d["step"]) * d["step"]
            lvstate[cur_coin][1].append({b: dict(cur[b]) for b in cur})
    for j in range(n):
        t = ts[j] + pd.Timedelta(seconds=120)
        rec = {"ts": t.isoformat(timespec="seconds"), "v": 2}
        for cur_coin in ("BTC", "ETH"):
            spot, lvs = lvstate[cur_coin]
            d = {"spot": round(float(spot[j]), 2)}
            for b in ("all", "0dte", "1dte"):
                L = lvs[j][b]
                net = sign[b][j] * abs(rng.normal(25e6, 8e6)) * (1.0 if cur_coin == "BTC" else 0.1)
                d[b] = {"net_gex_usd_per_1pct": int(net), "regime": "positive" if net > 0 else "negative",
                        "zero_gamma": _lv(L["zero_gamma"], spot[j]), "call_wall": _lv(L["call_wall"], spot[j]),
                        "put_wall": _lv(L["put_wall"], spot[j])}
            rec[f"deribit_{cur_coin}"] = d
        rec["ibit"] = {"error": "HTTP Error 403: Forbidden"}
        lines.setdefault(f"{t:%Y-%m}.jsonl", []).append(json.dumps(rec))
    for name, ls in lines.items():
        with open(os.path.join(st, "gex", name), "w") as f:
            f.write("\n".join(ls) + "\n")
    # ---------------- hl
    kinds = ["dir"] * 12 + ["mm"] * 2 + ["basket"] + ["idle"] * 5
    addr = [f"0x{int(rng.integers(1, 2 ** 62)):040x}" for _ in kinds]
    unit = {c: 1.5e6 / float(px[c]["open"].iloc[0]) for c in COINS}
    pos = {c: rng.normal(0, 2, len(kinds)) * unit[c] for c in COINS}
    dead_at = {0: int(n * rng.uniform(0.3, 0.7)), 1: int(n * rng.uniform(0.3, 0.7))}    # 'liquidated' wallets
    dummy = [f"C{i:02d}" for i in range(14)]
    mm_body = ",".join(f'{{"coin": "{d}", "szi": {(-1) ** i * 1000.0}, "value_usd": 60000.0}}' for i, d in enumerate(dummy))
    bk_body = ",".join(f'{{"coin": "{d}", "szi": -1000.0, "value_usd": 80000.0}}' for d in dummy)
    closes = {c: px[c]["close"].reindex(ts.floor("5min")).to_numpy() for c in COINS}
    lines = {}
    for j in range(n):
        for c in COINS:
            step = rng.normal(0, 0.08, 12) * unit[c]
            big = rng.random(12) < 0.01
            step[big] += rng.normal(0, 2.0, big.sum()) * unit[c]
            pos[c][:12] += step
        t = (ts[j] + pd.Timedelta(seconds=180)).isoformat(timespec="seconds")
        L = lines.setdefault(f"positions_{ts[j]:%Y-%m}.jsonl", [])
        for w, (a, k) in enumerate(zip(addr, kinds)):
            if k == "idle" or (w in dead_at and j >= dead_at[w]):
                body = ""
            elif k == "mm":
                body = mm_body
            elif k == "basket":
                body = bk_body
            else:
                body = ",".join(f'{{"coin": "{c}", "szi": {pos[c][w]:.6f}, "value_usd": {abs(pos[c][w]) * closes[c][j]:.2f}}}'
                                for c in COINS)
            L.append(f'{{"ts": "{t}", "address": "{a}", "account_value": "1000000.0", "positions": [{body}], "v": 2, '
                     f'"sel": "av", "flags": []}}')
    for name, ls in lines.items():
        with open(os.path.join(st, "hl", name), "w") as f:
            f.write("\n".join(ls) + "\n")
    # ---------------- liq (mechanical, price-only)
    files = {}
    t_end = end
    for c in COINS:
        p = px[c][(px[c].index >= start) & (px[c].index < end)]
        u = V.mech_liq(p, "own", rng)
        idx = p.index
        close = p["close"].to_numpy()
        for side in ("long", "short"):
            usd = u[side]
            ks = np.flatnonzero(usd > 1.0)
            nrow = np.minimum(1 + (usd[ks] / 2e5).astype(int), 6)
            for k, m in zip(ks, nrow):
                part = rng.dirichlet(np.ones(m)) * usd[k]
                for q in part:
                    ev = idx[k] + pd.Timedelta(seconds=float(rng.uniform(0, 299)))
                    e = rng.random()
                    ex = "okx" if e < 0.5 else ("bybit" if e < 0.8 else "binance")
                    lag = rng.uniform(3 * 3600, 26 * 3600) if (ex == "okx" and rng.random() < 0.4) else rng.uniform(0.5, 4)
                    rt = ev + pd.Timedelta(seconds=float(lag))
                    if rt >= t_end:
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


def collect(res, start, seed):
    rows = []
    for fam, fz in res.confirmatory["frozen"]["families"].items():
        for tid, s in fz["tests"].items():
            conf = s.get("conf") or {}
            rep = s.get("replication") or {}
            rows.append({"seed": seed, "start": start.isoformat(), "family": fam, "id": tid, "primary": s.get("primary", True),
                         "verdict": s["verdict"], "look_day": s.get("look_day"), "est_conf": conf.get("est"),
                         "t_week": conf.get("t_week"), "t_day": conf.get("t_day"), "n_weeks": conf.get("n_weeks"),
                         "p_conf": conf.get("p"), "n": s.get("n"), "rep_verdict": rep.get("verdict", ""),
                         "rep_due": rep.get("due", ""), "attribution": s.get("attribution", "")})
    return rows


def starts(n, seed=11):
    rng = np.random.default_rng(seed)
    first = pd.Timestamp("2023-01-15", tz="UTC")
    last = pd.Timestamp("2026-12-05", tz="UTC") - pd.Timedelta(days=DAYS + 6)
    span = (last - first).days
    return [first + pd.Timedelta(days=int(d)) for d in rng.integers(0, span, n)]


def batch(n):
    done = set()
    if os.path.exists(OUT):
        d = pd.read_csv(OUT)
        done = set(d["seed"])
    for i, s0 in enumerate(starts(n)):
        seed = 500 + i
        if seed in done:
            continue
        t = time.time()
        root = os.path.join(SCR, f"ds{seed}")
        shutil.rmtree(root, ignore_errors=True)
        st, pxd = gen(root, s0, seed)
        tg = time.time() - t
        res, _txt = run_all.run(state=st, prices_src="dir:" + pxd, secondary=True, quiet=True,
                                now=s0 + pd.Timedelta(days=DAYS), explore=False)
        rows = collect(res, s0, seed)
        if not rows:
            rows = [{"seed": seed, "start": s0.isoformat(), "family": "", "id": "", "verdict": "NONE"}]
        pd.DataFrame(rows).to_csv(OUT, mode="a", header=not os.path.exists(OUT), index=False)
        shutil.rmtree(root, ignore_errors=True)
        print(f"dataset {i} seed {seed} start {s0.date()} gen {tg:.0f}s total {time.time() - t:.0f}s "
              + " ".join(f"{r['id']}:{r['verdict'][:4]}@{r.get('look_day')}" for r in rows if r.get("primary", True) is True),
              flush=True)


def daily(seed_i):
    """Replay the daily job on one dataset; record the frozen file after every run."""
    s0 = starts(seed_i + 1)[seed_i]
    seed = 900 + seed_i
    root = os.path.join(SCR, f"daily{seed}")
    shutil.rmtree(root, ignore_errors=True)
    st, pxd = gen(root, s0, seed)
    path = os.path.join(st, run_all.FROZEN_NAME)
    log = []
    days = sorted(set(list(range(100, 251, 15)) + list(range(118, 129)) + list(range(178, 188)) + list(range(238, 248))))
    explore_days = {60, 122, 123, 124, 200}
    prev = None
    for d in sorted(set(days) | explore_days):
        now = s0 + pd.Timedelta(days=d, hours=1, minutes=30)
        t = time.time()
        res, txt = run_all.run(state=st, prices_src="dir:" + pxd, secondary=True, quiet=True, now=now,
                               explore=d in explore_days, out=os.path.join(root, "report.md"))
        raw = open(path).read() if os.path.exists(path) else ""
        fz = json.loads(raw) if raw else {"families": {}}
        bad = [ln for ln in txt.splitlines() if ln.startswith("| ") and ("CONFIRMED_STAT |" in ln or "CANDIDATE |" in ln)]
        sec3 = txt.split("## 3.")[1].split("## 4.")[0] if "## 3." in txt else ""
        sec3_bad = ("CONFIRMED" in sec3) or ("CANDIDATE" in sec3.replace("CANDIDATE —", ""))
        rec = {"day": d, "explore": d in explore_days, "sec": round(time.time() - t, 1),
               "looks": {f: sorted(v.get("looks", {}).keys()) for f, v in fz.get("families", {}).items()},
               "frozen_tests": {f: {k: (x["verdict"], x["look_day"], x.get("computed_at")) for k, x in v.get("tests", {}).items()}
                                for f, v in fz.get("families", {}).items()},
               "verdict_rows_in_report": len(bad), "verdict_words_in_exploratory_section": bool(sec3_bad),
               "changed_since_prev": prev is not None and raw != prev}
        prev = raw
        log.append(rec)
        print(json.dumps({k: rec[k] for k in ("day", "explore", "sec", "looks", "verdict_rows_in_report",
                                               "verdict_words_in_exploratory_section", "changed_since_prev")}), flush=True)
        if d in explore_days:
            shutil.copy(os.path.join(root, "report.md"), os.path.join(root, f"report_day{d}.md"))
    with open(os.path.join(HERE, "verify_loggers_amend_daily.json"), "w") as f:
        json.dump({"start": s0.isoformat(), "seed": seed, "runs": log}, f, indent=1, default=str)
    return root


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=0)
    ap.add_argument("--daily", type=int, default=None)
    a = ap.parse_args()
    if a.daily is not None:
        print(daily(a.daily))
    if a.n:
        batch(a.n)


if __name__ == "__main__":
    main()
