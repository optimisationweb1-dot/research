#!/usr/bin/env python3
"""Synthetic logger data with planted effects (or pure noise) to validate the evaluation toolkit.

The generator writes the SAME on-disk formats as the loggers (v1 by default, v2 on request) plus 5m prices,
with realistic defects: error snapshots, a truncated last line, a multi-hour outage, Bybit sides inverted as
in logger v1, OKX rows without usd.

    python3 -m live.analysis.synth --out /tmp/synth --days 120 --effect strong   # one dataset
    python3 -m live.analysis.synth --power --reps 24 --workers 2                 # size / power table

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
    files = {}
    ex_pick = rng.random(len(liq_rows))
    sub_s = rng.integers(0, 299, len(liq_rows))
    hdr = "recv_ts,exchange,symbol,side_liquidated,price,qty,usd"
    hdr2 = hdr + ",event_ts,qty_coin,v"
    for (k, coin, side, usd), u, ss in zip(liq_rows, ex_pick, sub_s):
        j = k // 3
        if out_lo <= j < out_hi:
            continue
        t = idx[k] + pd.Timedelta(seconds=int(ss))
        price = closes[coin][k]
        ts = t.isoformat(timespec="milliseconds")
        if u < 0.5:
            qty = usd / (OKX_CT[coin] * price)
            row = f"{ts},okx,{coin}-USDT-SWAP,{side},{price:.4f},{qty:.2f}," + (f"{usd:.2f}" if fmt == "v2" else "")
        elif u < 0.8:
            wrong = side if fmt == "v2" else ("short" if side == "long" else "long")      # logger v1 bug
            row = f"{ts},bybit,{coin}USDT,{wrong},{price:.4f},{usd / price:.6f},{usd:.2f}"
        else:
            row = f"{ts},binance,{coin}USDT,{side},{price:.4f},{usd / price:.6f},{usd:.2f}"
        if fmt == "v2":
            row += f",{ts},{usd / price:.6f},2"
        files.setdefault(f"liq_{t:%Y-%m-%d}.csv", []).append(row)
    for name, lines in files.items():
        with open(os.path.join(state, "liq", name), "w") as f:
            f.write((hdr2 if fmt == "v2" else hdr) + "\n" + "\n".join(lines) + "\n")
    if defects:
        last = sorted(files)[-1]
        with open(os.path.join(state, "liq", last), "a") as f:
            f.write("2026-09-28T23:59:59.000+00:00,okx,BTC-USDT-SW")                      # killed mid-write
        open(os.path.join(state, "liq", "liq_2026-01-01.csv"), "w").close()               # empty file
    truth.update(days=days, effect=eff, seed=seed)
    return truth


# ------------------------------------------------------------------ size / power study

def _one(args):
    effect, seed, days, root = args
    from . import run_all
    out = os.path.join(root, f"{effect}_{seed}")
    t = time.time()
    generate(out, days=days, seed=seed, effect=effect)
    res, _ = run_all.run(state=os.path.join(out, "state"), prices_src="dir:" + os.path.join(out, "prices"),
                         secondary=False, quiet=True)
    rows = []
    for fam in res.values():
        for tst in fam["tests"]:
            conf = tst.get("conf") or {}
            from . import common as C
            tc, _w = C.decision_t(conf)
            rows.append({"effect": effect, "seed": seed, "id": tst["id"], "verdict": tst["verdict"],
                         "est_full": (tst.get("full") or {}).get("est"), "t_conf": tc, "p_conf": conf.get("p"),
                         "est_conf": conf.get("est"), "n": tst.get("n")})
    shutil.rmtree(out, ignore_errors=True)
    return rows, time.time() - t


def power_study(reps=24, days=120, workers=2, root=None, effects=("noise", "moderate", "strong")):
    from concurrent.futures import ProcessPoolExecutor
    root = root or os.path.join(os.environ.get("TMPDIR", "/tmp"), "logger_toolkit_power")
    os.makedirs(root, exist_ok=True)
    jobs = [(e, 1000 + s, days, root) for e in effects for s in range(reps)]
    rows, t0 = [], time.time()
    with ProcessPoolExecutor(max_workers=min(workers, 2)) as ex:
        for i, (r, dt) in enumerate(ex.map(_one, jobs)):
            rows += r
            print(f"{i + 1}/{len(jobs)} {jobs[i][0]} seed {jobs[i][1]} {dt:.0f}s (elapsed {time.time() - t0:.0f}s)",
                  flush=True)
    df = pd.DataFrame(rows)
    df["detected"] = df["verdict"].isin(["CANDIDATE", "CONFIRMED_STAT"])
    df["confirmed"] = df["verdict"] == "CONFIRMED_STAT"
    df["insufficient"] = df["verdict"] == "INSUFFICIENT"
    summ = df.groupby(["id", "effect"]).agg(runs=("seed", "count"), confirmed=("confirmed", "mean"),
                                            candidate_or_better=("detected", "mean"),
                                            insufficient=("insufficient", "mean"),
                                            mean_est_conf=("est_conf", "mean"), mean_t_conf=("t_conf", "mean"),
                                            mean_n=("n", "mean")).reset_index()
    return df, summ


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", default=None)
    ap.add_argument("--days", type=int, default=120)
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--effect", default="strong", choices=list(EFFECTS))
    ap.add_argument("--fmt", default="v1", choices=["v1", "v2"])
    ap.add_argument("--power", action="store_true")
    ap.add_argument("--reps", type=int, default=24)
    ap.add_argument("--workers", type=int, default=2)
    ap.add_argument("--csv", default=None, help="where to write the power table (csv)")
    a = ap.parse_args()
    if a.power:
        df, summ = power_study(a.reps, a.days, a.workers, a.out)
        print(summ.to_string(index=False))
        if a.csv:
            summ.round(4).to_csv(a.csv, index=False)
            df.round(5).to_csv(os.path.splitext(a.csv)[0] + "_runs.csv", index=False)
        return
    if not a.out:
        sys.exit("--out is required")
    print(generate(a.out, a.days, a.seed, a.effect, a.fmt))


if __name__ == "__main__":
    main()
