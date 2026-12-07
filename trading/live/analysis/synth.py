#!/usr/bin/env python3
"""Synthetic logger data with planted effects (or pure noise) to validate the evaluation toolkit.

The generator writes the SAME on-disk formats as the loggers (v1 by default, v2 on request) plus 5m prices,
with realistic defects: error snapshots, a truncated last line, a multi-hour outage, Bybit sides inverted as
in logger v1, OKX rows without usd.

    python3 -m live.analysis.synth --out /tmp/synth --days 124 --effect strong   # one dataset (look at day 120)
    python3 -m live.analysis.synth --power --reps 24 --workers 2                 # size / power table at the look
    python3 -m live.analysis.synth --schedule-null                               # false positives: daily vs one look
    python3 -m live.analysis.synth --mechanical-null                             # L1/L2 controls: old vs amended
    python3 -m live.analysis.synth --shuffle-null                                # A9 shuffle placebo vs the old p

Planted effects (all zero for --effect noise):
    bounce   mean reversal (fraction) over the next hour after a real GEX level is touched
    vol      log multiplier of volatility while net gamma (Deribit BTC, all) is negative
    ar       momentum (+) in negative gamma / reversal (-) in positive gamma of hourly returns
    whale    next-day drift per 1 sd of the whales' daily net flow, in daily sigmas
    liq_rev  mean reversal (fraction) over the next hour after a liquidation cascade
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

EFFECTS = {
    "noise": {"bounce": 0.0, "vol": 0.0, "ar": 0.0, "whale": 0.0, "liq_rev": 0.0},
    "moderate": {"bounce": 0.0025, "vol": math.log(1.25), "ar": 0.2, "whale": 0.25, "liq_rev": 0.0030},
    "strong": {"bounce": 0.0050, "vol": math.log(1.6), "ar": 0.4, "whale": 0.5, "liq_rev": 0.0060},
}
COINS = {"BTC": 60000.0, "ETH": 2500.0, "SOL": 150.0}
SIG0 = 0.0012                      # 5m sigma (about 2% per day)
OKX_CT = {"BTC": 0.01, "ETH": 0.1, "SOL": 1.0}
START = pd.Timestamp("2026-06-01", tz="UTC")


def _round_up(x, step):
    return math.ceil(x / step) * step


def _round_dn(x, step):
    return math.floor(x / step) * step


class LevelBook:
    """Walls and zero gamma per bucket for one currency, updated at every snapshot like real ones:
    reset once a day, moved outward when price trades through them."""

    def __init__(self, rng, step):
        self.rng, self.step = rng, step
        self.lv = {}

    def reset(self, p):
        r, s = self.rng, self.step
        self.lv = {
            "0dte": {"call_wall": _round_up(p * 1.004, s / 2) + (s / 2) * int(r.integers(0, 2)),
                     "put_wall": _round_dn(p * 0.996, s / 2) - (s / 2) * int(r.integers(0, 2)),
                     "zero_gamma": p * (1 + r.normal(0, 0.008))},
            "1dte": {"call_wall": _round_up(p * 1.008, s) + s * int(r.integers(0, 2)),
                     "put_wall": _round_dn(p * 0.992, s) - s * int(r.integers(0, 2)),
                     "zero_gamma": p * (1 + r.normal(0, 0.012))},
            "all": {"call_wall": _round_up(p * 1.05, s) + s * int(r.integers(0, 4)),
                    "put_wall": _round_dn(p * 0.95, s) - s * int(r.integers(0, 4)),
                    "zero_gamma": p * (1 + r.normal(0, 0.02))},
        }

    def roll(self, p):
        for b, s in (("0dte", self.step / 2), ("1dte", self.step), ("all", self.step)):
            d = self.lv[b]
            if p >= d["call_wall"]:
                d["call_wall"] = _round_up(p * 1.003, s)
            if p <= d["put_wall"]:
                d["put_wall"] = _round_dn(p * 0.997, s)

    def all_levels(self):
        return [v for d in self.lv.values() for v in d.values()]


def _lv(x, spot):
    return {"level": round(x, 1), "pts": round(x - spot, 1), "pct": round(100 * (x - spot) / spot, 2)}


def generate(out, days=120, seed=1, effect="noise", fmt="v1", n_dir=16, defects=True):
    """Write <out>/state/{gex,hl,liq} and <out>/prices/<COIN>.csv. Returns dict with ground truth counters."""
    eff = dict(EFFECTS[effect]) if isinstance(effect, str) else dict(effect)
    rng = np.random.default_rng(seed)
    n = days * 288
    idx = pd.date_range(START, periods=n, freq="5min")
    state = os.path.join(out, "state")
    for sub in ("gex", "hl", "liq"):
        os.makedirs(os.path.join(state, sub), exist_ok=True)
    os.makedirs(os.path.join(out, "prices"), exist_ok=True)
    n_snap = n // 3
    truth = {"touches": 0, "cascades": 0, "news": 0}

    # ---------------- regimes (per 15-min snapshot), shared by all coins
    def chain(p_flip):
        s = np.empty(n_snap, int)
        cur = 1 if rng.random() < 0.5 else -1
        for j in range(n_snap):
            if rng.random() < p_flip:
                cur = -cur
            s[j] = cur
        return s
    sign = {b: chain(1 / 192) for b in ("all", "0dte", "1dte")}
    net = {b: sign[b] * np.abs(rng.normal(25e6, 8e6, n_snap)) for b in sign}

    # ---------------- whales: informed daily flow per coin
    wallets = [f"0x{'%040x' % int(rng.integers(1, 2 ** 62))}" for _ in range(n_dir + 3 + 2 + 9)]
    kinds = ["dir"] * n_dir + ["mm"] * 3 + ["basket"] * 2 + ["idle"] * 9
    flow = {c: rng.normal(0, 1, days) for c in COINS}             # g[day]: applied at 23:30 of that day
    w_weight = rng.dirichlet(np.ones(n_dir))
    unit = {c: 2e6 / COINS[c] for c in COINS}                    # coins per unit of flow per wallet weight
    pos = {c: rng.normal(0, 3, len(wallets)) * unit[c] * (np.array(kinds) == "dir") for c in COINS}
    dummy = [f"C{i:02d}" for i in range(14)]

    # ---------------- per-coin simulation
    px = {}
    liq_rows = []           # (bar, coin, side_true, usd)
    snaps_gex = [dict() for _ in range(n_snap)]
    pos_hist = {c: np.zeros((n_snap, len(wallets))) for c in COINS}
    day_sigma = SIG0 * math.sqrt(288)
    for coin, p0 in COINS.items():
        step = {"BTC": 1000.0, "ETH": 50.0, "SOL": 5.0}[coin]
        book = LevelBook(rng, step)
        o = np.empty(n)
        h = np.empty(n)
        lo = np.empty(n)
        c = np.empty(n)
        r_hist = np.zeros(n)
        drift = np.zeros(n + 400)
        eps = rng.normal(0, 1, n)
        wick = np.abs(rng.normal(0, 0.35, (n, 2)))
        shock_u = rng.random(n)
        shock_m = rng.uniform(0.005, 0.012, n)
        shock_s = np.where(rng.random(n) < 0.5, 1, -1)
        base_liq = rng.lognormal(math.log(4000), 1.0, (n, 2))
        base_cnt = rng.random((n, 2)) < 0.5
        p = p0
        cur_levels = None
        for k in range(n):
            j = k // 3
            hour = (k % 288) / 12.0
            if k % 288 == 96 or k == 0:                # daily reset at 08:00 UTC
                book.reset(p)
            if k % 3 == 0:                              # snapshot j is taken during bar 3j, from the state at its open
                book.roll(p)
                if coin in ("BTC", "ETH"):
                    d = {"spot": round(p, 2)}
                    for b in ("all", "0dte", "1dte"):
                        lv = book.lv[b]
                        d[b] = {"net_gex_usd_per_1pct": int(net[b][j] * (1.0 if coin == "BTC" else 0.1)),
                                "regime": "positive" if net[b][j] > 0 else "negative",
                                "zero_gamma": _lv(lv["zero_gamma"], p), "call_wall": _lv(lv["call_wall"], p),
                                "put_wall": _lv(lv["put_wall"], p),
                                "top_strikes": [[lv["call_wall"], 1000000], [lv["put_wall"], -1000000]]}
                    d["expiry_0dte"] = str(idx[k].floor("1D") + pd.Timedelta(hours=8))
                    d["expiry_1dte"] = str(idx[k].floor("1D") + pd.Timedelta(hours=32))
                    d["strikes_top40"] = [[book.lv["all"]["call_wall"], 3000000], [book.lv["all"]["put_wall"], -3000000]]
                    snaps_gex[j][f"deribit_{coin}"] = d
                    if coin == "BTC":
                        snaps_gex[j]["_lv"] = [x for x in book.all_levels()]
                pos_snapshot = j
                # whales: informed flow at 23:30, small noise trades otherwise
                day = k // 288
                if k % 288 == 282:
                    pos[coin][:n_dir] += flow[coin][day] * unit[coin] * 6 * w_weight
                elif rng.random() < 0.05:
                    w = int(rng.integers(0, n_dir))
                    pos[coin][w] += rng.normal(0, 0.15) * unit[coin]
                pos_hist[coin][pos_snapshot] = pos[coin]
            if coin == "BTC" and k % 3 == 1:
                cur_levels = snaps_gex[j]["_lv"]        # usable by the analysis from bar 3j+1
            neg = sign["all"][max((k - 1) // 3, 0)] < 0
            sig = SIG0 * (1 + 0.3 * math.sin(2 * math.pi * hour / 24)) * math.exp(eff["vol"] if neg else 0.0)
            r = sig * eps[k] + drift[k]
            if eff["ar"] and k >= 12:
                r += (eff["ar"] if neg else -eff["ar"]) * r_hist[k - 12:k].sum() / 12
            # whales' informed flow -> next-day drift
            dprev = k // 288 - 1
            if eff["whale"] and dprev >= 0:
                r += eff["whale"] * flow[coin][dprev] * day_sigma / 288
            # liquidation cascade / news shock (same size, only the cascade carries liquidations and reverses)
            casc = 0
            if shock_u[k] < 3 / 288:
                casc = int(shock_s[k])
                r += -casc * shock_m[k]
                truth["cascades"] += 1
                for q in range(1, 13):
                    drift[k + q] += casc * eff["liq_rev"] / 12
            elif shock_u[k] < 6 / 288:
                r += -int(shock_s[k]) * shock_m[k]
                truth["news"] += 1
            o[k] = p
            c[k] = p * math.exp(r)
            h[k] = max(o[k], c[k]) * (1 + wick[k, 0] * sig)
            lo[k] = min(o[k], c[k]) * (1 - wick[k, 1] * sig)
            r_hist[k] = r
            # planted bounce off real levels (same touch definition as the analysis, without the cool-down)
            if coin == "BTC" and eff["bounce"] and cur_levels and k >= 12:
                prev = o[k]
                for lvl in cur_levels:
                    d_ = 1 if prev < lvl else -1 if prev > lvl else 0
                    if d_ == 1 and h[k] >= lvl * (1 - 0.0005) and c[max(k - 12, 0):k].min() <= lvl * (1 - 0.003):
                        hit = True
                    elif d_ == -1 and lo[k] <= lvl * (1 + 0.0005) and c[max(k - 12, 0):k].max() >= lvl * (1 + 0.003):
                        hit = True
                    else:
                        hit = False
                    if hit:
                        truth["touches"] += 1
                        for q in range(1, 13):
                            drift[k + q] += -d_ * eff["bounce"] / 12
                        break
            # liquidation rows of this bar
            for si, side in enumerate(("long", "short")):
                if base_cnt[k, si]:
                    liq_rows.append((k, coin, side, float(base_liq[k, si])))
            if casc:
                side = "long" if casc == 1 else "short"
                for _ in range(6):
                    liq_rows.append((k, coin, side, float(rng.lognormal(math.log(350000), 0.5))))
            p = c[k]
        px[coin] = pd.DataFrame({"ts": idx, "open": o, "high": h, "low": lo, "close": c, "volume": 1.0})
        px[coin].to_csv(os.path.join(out, "prices", f"{coin}.csv"), index=False)

    # ---------------- outage and defects
    out_lo = int(n_snap * 0.37)
    out_hi = out_lo + (24 if defects else 0)            # 6 hours without snapshots
    snap_ts = idx[::3] + pd.Timedelta(seconds=120)

    # ---------------- gex files
    files = {}
    for j in range(n_snap):
        if out_lo <= j < out_hi:
            continue
        s = snaps_gex[j]
        s.pop("_lv", None)
        ts = snap_ts[j]
        rec = {"ts": ts.isoformat(timespec="seconds")}
        if fmt == "v2":
            rec["v"] = 2
        rec["deribit_BTC"] = s.get("deribit_BTC")
        rec["deribit_ETH"] = s.get("deribit_ETH")
        if defects and rng.random() < 0.01:
            rec["deribit_ETH"] = {"error": "timed out"}
        btc = rec["deribit_BTC"]["spot"]
        if defects and rng.random() < 0.15:
            rec["ibit"] = {"error": "HTTP Error 403: Forbidden"}
        else:
            ratio = 1750.0 * (1 + 0.001 * math.sin(j / 50))
            ib = {"cboe_timestamp": ts.strftime("%Y-%m-%d %H:%M:%S"), "ibit_price": round(btc / ratio, 2),
                  "btc_per_ibit_ratio": ratio, "expiry_0dte": "x", "expiry_1dte": "y"}
            for b in ("all", "0dte", "1dte"):
                cw = round(_round_up(btc * 1.02, 1750) / 100) * 100
                pw = round(_round_dn(btc * 0.98, 1750) / 100) * 100
                ib[b] = {"net_gex_usd_per_1pct": int(net[b][j] * 0.8 + rng.normal(0, 3e6)),
                         "call_wall_btc": cw, "put_wall_btc": pw, "strikes_top20": [[cw, 5000000], [pw, -5000000]]}
            rec["ibit"] = ib
        files.setdefault(f"{ts:%Y-%m}.jsonl", []).append(json.dumps(rec))
    for name, lines in files.items():
        with open(os.path.join(state, "gex", name), "w") as f:
            f.write("\n".join(lines) + "\n")
            if defects:
                f.write('{"ts": "2026-06-30T23:59:00+00:00", "deribit_BTC": {"spot": 6')      # killed mid-write

    # ---------------- hl files (v1 rows)
    files = {}
    closes = {c: px[c]["close"].to_numpy() for c in COINS}
    static_mm = [",".join(f'{{"coin": "{d}", "szi": {(-1) ** i * 1000.0}, "value_usd": 50000.0}}'
                          for i, d in enumerate(dummy)) for _ in range(3)]
    static_basket = ",".join(f'{{"coin": "{d}", "szi": -1000.0, "value_usd": 80000.0}}' for d in dummy)
    for j in range(n_snap):
        if out_lo <= j < out_hi:
            continue
        ts = snap_ts[j].isoformat(timespec="seconds")
        k = min(3 * j, n - 1)
        lines = files.setdefault(f"positions_{snap_ts[j]:%Y-%m}.jsonl", [])
        for w, (a, kind) in enumerate(zip(wallets, kinds)):
            if kind == "idle":
                body = ""
            elif kind == "mm":
                body = static_mm[w - n_dir]
            elif kind == "basket":
                body = static_basket
            else:
                body = ",".join(f'{{"coin": "{c}", "szi": {pos_hist[c][j, w]:.6f}, '
                                f'"value_usd": {abs(pos_hist[c][j, w]) * closes[c][k]:.2f}}}' for c in COINS)
            extra = ', "v": 2, "sel": "av", "flags": []' if fmt == "v2" else ""
            lines.append(f'{{"ts": "{ts}", "address": "{a}", "account_value": "1000000.0", "positions": [{body}]{extra}}}')
    for name, lines in files.items():
        with open(os.path.join(state, "hl", name), "w") as f:
            f.write("\n".join(lines) + "\n")
            if defects:
                f.write('{"ts": "2026-06-30T23:59:00+00:00", "address": "0xdead", "positions": [{"coin": "BT')

    # ---------------- liq files (v1: 7 columns, OKX usd empty, Bybit side inverted)
    # OKX publishes ~40% of its rows hours late (prereg amendment A3): such a row is RECEIVED 3-26 h after the
    # liquidation, so it lands in a later file/bar; v2 rows carry the true exchange time in event_ts
    files = {}
    ex_pick = rng.random(len(liq_rows))
    sub_s = rng.integers(0, 299, len(liq_rows))
    late_s = np.where(rng.random(len(liq_rows)) < (0.4 if defects else 0.0), rng.uniform(3 * 3600, 26 * 3600, len(liq_rows)), 0.0)
    t_end = idx[-1] + pd.Timedelta(minutes=5)
    hdr = "recv_ts,exchange,symbol,side_liquidated,price,qty,usd"
    hdr2 = hdr + ",event_ts,qty_coin,v"
    for (k, coin, side, usd), u, ss, lag in zip(liq_rows, ex_pick, sub_s, late_s):
        j = k // 3
        if out_lo <= j < out_hi:
            continue
        t_ev = idx[k] + pd.Timedelta(seconds=int(ss))
        t = t_ev + pd.Timedelta(seconds=float(lag if u < 0.5 else 0.0) + 1.5)          # receive time
        if t >= t_end:
            continue
        price = closes[coin][k]
        ts = t.isoformat(timespec="milliseconds")
        ets = t_ev.isoformat(timespec="milliseconds")
        if u < 0.5:
            qty = usd / (OKX_CT[coin] * price)
            row = f"{ts},okx,{coin}-USDT-SWAP,{side},{price:.4f},{qty:.2f}," + (f"{usd:.2f}" if fmt == "v2" else "")
        elif u < 0.8:
            wrong = side if fmt == "v2" else ("short" if side == "long" else "long")      # logger v1 bug
            row = f"{ts},bybit,{coin}USDT,{wrong},{price:.4f},{usd / price:.6f},{usd:.2f}"
        else:
            row = f"{ts},binance,{coin}USDT,{side},{price:.4f},{usd / price:.6f},{usd:.2f}"
        if fmt == "v2":
            row += f",{ets},{usd / price:.6f},2"
        files.setdefault(f"liq_{t:%Y-%m-%d}.csv", []).append(row)
    for name, lines in files.items():
        with open(os.path.join(state, "liq", name), "w") as f:
            f.write((hdr2 if fmt == "v2" else hdr) + "\n" + "\n".join(lines) + "\n")
    if defects:
        last = sorted(files)[-1]
        with open(os.path.join(state, "liq", last), "a") as f:
            f.write("2026-09-28T23:59:59.000+00:00,okx,BTC-USDT-SW")                      # killed mid-write
        open(os.path.join(state, "liq", "liq_2026-01-01.csv"), "w").close()               # empty file
    truth.update(days=days, effect=eff, seed=seed, late_okx_rows=int(((late_s > 0) & (ex_pick < 0.5)).sum()))
    return truth


# ------------------------------------------------------------------ size / power study

def _one(args):
    """One synthetic dataset -> the verdicts of the scheduled look at day 120 (amendment A7), primary tests only."""
    effect, seed, days, root = args
    from . import common as C
    from . import run_all
    out = os.path.join(root, f"{effect}_{seed}")
    t = time.time()
    generate(out, days=days, seed=seed, effect=effect)
    res, _ = run_all.run(state=os.path.join(out, "state"), prices_src="dir:" + os.path.join(out, "prices"),
                         secondary=False, quiet=True, explore=False)
    rows = []
    for fam, fz in res.confirmatory["frozen"]["families"].items():
        for tid, tst in fz["tests"].items():
            conf = tst.get("conf") or {}
            tc, _w = C.decision_t(conf)
            rows.append({"effect": effect, "seed": seed, "id": tid, "verdict": tst["verdict"], "look": tst["look_day"],
                         "est_full": (tst.get("full") or {}).get("est"), "t_conf": tc, "p_conf": conf.get("p"),
                         "est_conf": conf.get("est"), "n": tst.get("n")})
    shutil.rmtree(out, ignore_errors=True)
    return rows, time.time() - t


def power_study(reps=24, days=124, workers=2, root=None, effects=("noise", "moderate", "strong"), runs_csv=None):
    """Size / power of the scheduled look (day 120). runs_csv: append every finished dataset there and skip the
    datasets already in it (a killed run continues where it stopped)."""
    from concurrent.futures import ProcessPoolExecutor
    root = root or os.path.join(os.environ.get("TMPDIR", "/tmp"), "logger_toolkit_power")
    os.makedirs(root, exist_ok=True)
    jobs = [(e, 1000 + s, days, root) for e in effects for s in range(reps)]
    done = pd.DataFrame()
    if runs_csv and os.path.exists(runs_csv):
        done = pd.read_csv(runs_csv)
        have = set(zip(done["effect"], done["seed"]))
        jobs = [j for j in jobs if (j[0], j[1]) not in have]
    rows, t0 = [], time.time()
    with ProcessPoolExecutor(max_workers=min(workers, 2)) as ex:
        for i, (r, dt) in enumerate(ex.map(_one, jobs)):
            rows += r
            if runs_csv:
                pd.DataFrame(r).to_csv(runs_csv, mode="a", header=not os.path.exists(runs_csv), index=False)
            print(f"{i + 1}/{len(jobs)} {jobs[i][0]} seed {jobs[i][1]} {dt:.0f}s (elapsed {time.time() - t0:.0f}s)",
                  flush=True)
    df = pd.concat([done, pd.DataFrame(rows)], ignore_index=True) if len(done) else pd.DataFrame(rows)
    df["detected"] = df["verdict"].isin(["CANDIDATE", "CONFIRMED_STAT"])
    df["confirmed"] = df["verdict"] == "CONFIRMED_STAT"
    df["insufficient"] = df["verdict"] == "INSUFFICIENT"
    summ = df.groupby(["id", "effect"]).agg(runs=("seed", "count"), confirmed=("confirmed", "mean"),
                                            candidate_or_better=("detected", "mean"),
                                            insufficient=("insufficient", "mean"),
                                            mean_est_conf=("est_conf", "mean"), mean_t_conf=("t_conf", "mean"),
                                            mean_n=("n", "mean")).reset_index()
    return df, summ


# ------------------------------------------------------------------ amendment A7: false positives of the schedule

def schedule_null_study(sims=200_000, rates=(0.5, 1.0, 2.0, 5.0, 10.0), tau=0.3, seed=7, chunk=10_000,
                        daily_from=40, daily_to=None, n_flip=1000):
    """Null (no effect) false-positive rate of CONFIRMED_STAT under three look schedules.
    Model: events per day ~ Poisson(rate); outcome N(0, 1) plus a common day shock N(0, tau^2) (clustered by day).
    A look counts only if the L-type minimum holds (>= 60 EXP and >= 40 CONF events, >= 15 CONF days). Two rules:
      t      - |day-clustered t on CONF| >= 3 and the same sign on EXP (placebo and economic size ignored: upper bound)
      t+p    - the same AND a placebo p <= 0.003: an exact day-level sign-flip randomisation of the CONF day sums
               (n_flip draws, p = (1 + #) / (1 + n_flip)) - the analogue of the pre-registered placebo tests
    Schedules:
      daily  - the pre-amendment job: a look every day from day `daily_from` to the last look day (any hit counts)
      single - one look at day 120 only
      sched  - amendment A7: the first of days 120 / 180 / 240 at which the minimum holds
    Returns a DataFrame (rate, schedule, rule) with the rate, its Monte-Carlo standard error and the share of runs that
    reached a valid look."""
    from . import common as C
    rng = np.random.default_rng(seed)
    days = max(C.LOOK_DAYS)
    daily_to = daily_to or days
    rows = []
    for rate in rates:
        hits = {(k, r): 0 for k in ("daily", "single", "sched") for r in ("t", "t+p")}
        valid = {"daily": 0, "single": 0, "sched": 0}
        done = 0
        while done < sims:
            m = min(chunk, sims - done)
            n = rng.poisson(rate, (m, days)).astype(float)
            day_eff = rng.normal(0, tau, (m, days))
            S = rng.normal(0, 1, (m, days)) * np.sqrt(n) + n * day_eff        # sum of the day's outcomes
            z = np.zeros((m, 1))
            cN, cS = np.hstack([z, n.cumsum(1)]), np.hstack([z, S.cumsum(1)])
            cS2, cSn, cN2 = np.hstack([z, (S * S).cumsum(1)]), np.hstack([z, (S * n).cumsum(1)]), np.hstack([z, (n * n).cumsum(1)])
            cG = np.hstack([z, (n > 0).cumsum(1)])

            def part(a, b):
                N = cN[:, b] - cN[:, a]
                Ss = cS[:, b] - cS[:, a]
                with np.errstate(invalid="ignore", divide="ignore"):
                    mu = Ss / N
                    e2 = (cS2[:, b] - cS2[:, a]) - 2 * mu * (cSn[:, b] - cSn[:, a]) + mu * mu * (cN2[:, b] - cN2[:, a])
                    G = cG[:, b] - cG[:, a]
                    se = np.sqrt(np.maximum(e2, 0) * G / np.maximum(G - 1, 1)) / N
                    t = mu / se
                return N, mu, t, G

            def look(D):
                cut = int(round(0.6 * D))
                ne, me, _te, _ge = part(0, cut)
                nc, mc, tc, gc = part(cut, D)
                ok = (ne >= 60) & (nc >= 40) & (gc >= 15)
                hit_t = ok & np.isfinite(tc) & (np.abs(tc) >= C.T_STAR) & (np.sign(me) == np.sign(mc))
                hit_p = np.zeros(m, bool)
                idx = np.flatnonzero(hit_t)
                if len(idx):
                    sc = S[idx, cut:D]
                    flips = rng.choice([-1.0, 1.0], (n_flip, D - cut))
                    draws = np.abs(sc @ flips.T)
                    obs = np.abs(sc.sum(1))[:, None]
                    pv = (1 + (draws >= obs - 1e-12).sum(1)) / (1 + n_flip)
                    hit_p[idx] = pv <= C.P_STAR
                return ok, hit_t, hit_p
            anyh = {"t": np.zeros(m, bool), "t+p": np.zeros(m, bool)}
            any_ok = np.zeros(m, bool)
            for D in range(daily_from, daily_to + 1):
                ok, ht, hp = look(D)
                anyh["t"] |= ht
                anyh["t+p"] |= hp
                any_ok |= ok
            for r in anyh:
                hits[("daily", r)] += int(anyh[r].sum())
            valid["daily"] += int(any_ok.sum())
            ok, ht, hp = look(C.LOOK_DAYS[0])
            hits[("single", "t")] += int(ht.sum())
            hits[("single", "t+p")] += int(hp.sum())
            valid["single"] += int(ok.sum())
            decided = np.zeros(m, bool)
            for D in C.LOOK_DAYS:
                ok, ht, hp = look(D)
                use = ok & ~decided
                hits[("sched", "t")] += int((ht & use).sum())
                hits[("sched", "t+p")] += int((hp & use).sum())
                decided |= ok
            valid["sched"] += int(decided.sum())
            done += m
        for (k, r), h in hits.items():
            p = h / sims
            rows.append({"rate_per_day": rate, "schedule": k, "rule": r, "sims": sims, "hits": h, "fpr": p,
                         "mc_se": math.sqrt(max(p * (1 - p), 1.0 / sims) / sims),
                         "share_with_valid_look": valid[k] / sims})
    return pd.DataFrame(rows)


# ------------------------------------------------------------------ amendment A4: controls under a mechanical null

def mechanical_arrays(days=120, seed=1, cont=0.3, sig=SIG0, sharp=4.0):
    """Price-only world: 5m returns with occasional sharp bars that are followed by a CONTINUATION of `cont` x the bar's
    move over the next hour (a pure price effect); liquidations are a noisy mechanical function of the bar's own move
    (no information beyond price). Returns (close, bars dict for coin 'BTC')."""
    rng = np.random.default_rng(seed)
    n = days * 288
    r = rng.normal(0, sig, n) * np.exp(0.3 * np.sin(np.arange(n) * 2 * np.pi / 288))
    shock = rng.random(n) < 6 / 288
    r[shock] += rng.choice([-1, 1], shock.sum()) * rng.uniform(4, 10, shock.sum()) * sig
    for k in np.flatnonzero(np.abs(r) > sharp * sig):
        r[k + 1:k + 13] += cont * r[k] / 12
    c = 60000 * np.exp(np.cumsum(r))
    sd = pd.Series(np.r_[np.nan, np.diff(np.log(c))]).rolling(288, min_periods=144).std().to_numpy()
    x = np.r_[np.nan, np.diff(np.log(c))] / sd
    bars = {}
    for side, sgn in (("long", -1), ("short", 1)):
        z = np.nan_to_num(np.maximum(0, sgn * x))
        bars[("BTC", side)] = rng.lognormal(math.log(4000), 1.0, n) * (rng.random(n) < 0.5) + \
            3e4 * z ** 3 * rng.lognormal(0, 0.8, n)
    return c, bars


def _l_stats(tab, col="y1h"):
    from . import common as C
    if tab is None or len(tab) == 0:
        return {"n": 0, "est": float("nan"), "t_day": float("nan")}
    d = (tab[col] - tab[col + "_plac"]).to_numpy(float)
    st = C.mean_stats(d, tab["t"])
    return {"n": st["n"], "est": st["est"], "t_day": st["t_day"]}


def mechanical_null_study(source="real", window_days=120, seed=3, coin_sets=(("BTC", "ETH", "SOL"),)):
    """L1 / L2 under the null 'liquidations carry no information beyond price': per window, liquidations are a
    mechanical function of each bar's own move (3e4 * (|r| / sigma24)^3 * lognormal noise + background); compare the
    pre-amendment controls (match_placebo_v0) with the amended past-only controls (match_controls). source='real':
    5m closes from trading/data/klines/5m (local research data, 2023-2026), non-overlapping windows, one pooled test
    per coin set (like BTC+ETH+SOL); 'synth': mechanical_arrays() worlds with a planted price-only continuation."""
    from . import common as C
    from . import liq_eval as L
    rng = np.random.default_rng(seed)
    rows = []

    def worlds():
        if source != "real":
            for i in range(8):
                c, bars = mechanical_arrays(window_days, seed + i)
                yield f"synth{i}", {"BTC": (pd.date_range(START, periods=len(c), freq="5min"), c, bars)}
            return
        root = os.path.join(os.path.dirname(C.LIVE), "data", "klines", "5m")
        for coins in coin_sets:
            px = {}
            for c in coins:
                d = pd.read_parquet(os.path.join(root, f"{c}USDT.parquet"), columns=["open_time", "close"])
                px[c] = pd.Series(d["close"].to_numpy(float), index=pd.to_datetime(d["open_time"], unit="ms", utc=True))
            first, last = max(p.index[0] for p in px.values()), min(p.index[-1] for p in px.values())
            for st in pd.date_range(first.ceil("1D") + pd.Timedelta(days=1), last - pd.Timedelta(days=window_days),
                                    freq=f"{window_days}D"):
                en = st + pd.Timedelta(days=window_days)
                w = {}
                for c in coins:
                    p = px[c][(px[c].index >= st) & (px[c].index < en)]
                    cl = p.to_numpy(float)
                    lr = np.r_[np.nan, np.diff(np.log(cl))]
                    x = lr / pd.Series(lr).rolling(288, min_periods=144).std().to_numpy()
                    bars = {}
                    for side, sgn in (("long", -1), ("short", 1)):
                        zz = np.nan_to_num(np.maximum(0, sgn * x))
                        bars[(c, side)] = rng.lognormal(math.log(4000), 1.0, len(cl)) * (rng.random(len(cl)) < 0.5) + \
                            3e4 * zz ** 3 * rng.lognormal(0, 0.8, len(cl))
                    w[c] = (p.index, cl, bars)
                yield f"{'+'.join(coins)} {st.date()}", w
    for name, w in worlds():
        tabs = {"v0": [], "amended": []}
        for c, (idx, cl, bars) in w.items():
            frame = pd.DataFrame({"open": cl, "high": cl, "low": cl, "close": cl}, index=idx)
            cov = np.ones(len(cl), bool)
            for key, matcher in (("v0", L.match_placebo_v0), ("amended", L.match_controls)):
                tabs[key].append(L.cascade_table(bars, cov, {c: frame}, [c], matcher=matcher))
        for key, parts in tabs.items():
            parts = [t for t in parts if len(t)]
            tab = pd.concat(parts, ignore_index=True) if parts else None
            for col in ("y1h", "y4h"):
                st = _l_stats(tab, col)
                rows.append({"window": name, "design": key, "test": "L1" if col == "y1h" else "L2",
                             "events": 0 if tab is None else len(tab), **st})
    return pd.DataFrame(rows)


def shuffle_null_study(worlds=8, days=120, draws=100, seed=3, source="synth", windows=None):
    """Amendment A9: the liquidation-shuffle placebo under the price-only null. Per world: the observed CONF t of L1/L2
    (past-only controls, A4), the mean / sd of the placebo t, the equal-tailed shuffle p and, for comparison, the
    pre-A9 within-set permutation p. source='synth': mechanical_arrays() worlds (a planted price-only continuation after
    sharp bars, so the A4 controls are biased); the full study on real prices is results/loggers_amend2_null.py."""
    from . import common as C
    from . import liq_eval as L
    rows = []
    for i in range(worlds):
        c, bars = mechanical_arrays(days, seed + i)
        idx = pd.date_range(START, periods=len(c), freq="5min")
        frame = pd.DataFrame({"open": c, "high": c, "low": c, "close": c}, index=idx)
        cov = np.ones(len(c), bool)
        tab = L.cascade_table(bars, cov, {"BTC": frame}, ["BTC"])
        t0, t1 = idx[0], idx[-1]
        dr = L.shuffle_placebo(bars, cov, {"BTC": frame}, ["BTC"], C.split_bounds(t0, t1)[1], n_draws=draws)
        part = C.part_of(tab["t"], t0, t1)
        for tid, col in (("L1", "y1h"), ("L2", "y4h")):
            h = L.HORIZONS[col]
            r = L.cascade_test(tid, "", tab, col, t0, t1, 1.0, days, placebo=dr[(L.Z_CASCADE, h)])
            ok = np.isfinite((tab[col] - tab[col + "_plac"]).to_numpy()) & (part == "CONF")
            rows.append({"world": i, "test": tid, "t_day": r["conf"]["t_day"], "p_shuffle": r["conf"]["p"],
                         "placebo_mean": float(np.nanmean(dr[(L.Z_CASCADE, h)])),
                         "placebo_sd": float(np.nanstd(dr[(L.Z_CASCADE, h)])),
                         "p_sets": L._perm_p_sets(list(tab.loc[ok, col + "_set"]), r["conf"]["est"]),
                         "verdict": r["verdict"]})
    return pd.DataFrame(rows)


def summarize_null(df):
    """Mean / sd of t across windows with Monte-Carlo errors; share of windows with |t| >= 2 and >= 3."""
    out = []
    for (test, design), g in df.groupby(["test", "design"]):
        t = g["t_day"].to_numpy(float)
        t = t[np.isfinite(t)]
        k = len(t)
        s2, s3 = float((np.abs(t) >= 2).mean()), float((np.abs(t) >= 3).mean())
        out.append({"test": test, "design": design, "windows": k, "mean_est_bp": 1e4 * g["est"].mean(),
                    "mean_t": t.mean(), "se_mean_t": t.std(ddof=1) / math.sqrt(k), "sd_t": t.std(ddof=1),
                    "share_abs_t_ge_2": s2, "se_share2": math.sqrt(max(s2 * (1 - s2), 1 / k) / k),
                    "share_abs_t_ge_3": s3, "matched_share": float((g["n"] / g["events"]).mean())})
    return pd.DataFrame(out)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", default=None)
    ap.add_argument("--days", type=int, default=124)
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--effect", default="strong", choices=list(EFFECTS))
    ap.add_argument("--fmt", default="v1", choices=["v1", "v2"])
    ap.add_argument("--power", action="store_true")
    ap.add_argument("--reps", type=int, default=24)
    ap.add_argument("--workers", type=int, default=2)
    ap.add_argument("--csv", default=None, help="where to write the power table (csv)")
    ap.add_argument("--schedule-null", action="store_true", help="false-positive rate: daily looks vs one look (A7)")
    ap.add_argument("--sims", type=int, default=200_000)
    ap.add_argument("--mechanical-null", action="store_true", help="L1/L2 controls under a no-information null (A4)")
    ap.add_argument("--source", default="real", choices=["real", "synth"])
    ap.add_argument("--coin-sets", default="BTC,ETH,SOL", help="';'-separated coin triples for --mechanical-null")
    ap.add_argument("--shuffle-null", action="store_true", help="A9 liquidation-shuffle placebo under the price-only null")
    a = ap.parse_args()
    if a.shuffle_null:
        df = shuffle_null_study()
        print(df.round(4).to_string(index=False))
        if a.csv:
            df.to_csv(a.csv, index=False)
        return
    if a.schedule_null:
        df = schedule_null_study(a.sims)
        print(df.to_string(index=False))
        if a.csv:
            df.to_csv(a.csv, index=False)
        return
    if a.mechanical_null:
        df = mechanical_null_study(a.source, coin_sets=tuple(tuple(x.split(",")) for x in a.coin_sets.split(";")))
        print(df.round(5).to_string(index=False))
        print(summarize_null(df).round(4).to_string(index=False))
        if a.csv:
            df.to_csv(a.csv, index=False)
        return
    if a.power:
        runs = os.path.splitext(a.csv)[0] + "_runs.csv" if a.csv else None
        df, summ = power_study(a.reps, a.days, a.workers, a.out, runs_csv=runs)
        print(summ.to_string(index=False))
        if a.csv:
            summ.round(4).to_csv(a.csv, index=False)
        return
    if not a.out:
        sys.exit("--out is required")
    print(generate(a.out, a.days, a.seed, a.effect, a.fmt))


if __name__ == "__main__":
    main()
