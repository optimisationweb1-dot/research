"""verify_loggers_amend3_r2: G2 power under rules A9r4 on effects planted IN PRICES (own design).
Gamma sign: 'mk12' = two-state Markov chain on the 15-min snapshots, mean dwell 12 h, share ~50% (no calendar);
'wkmix' = weekend calendar (Fri 08:00 -> Mon 00:00 UTC negative) with 35% of 6h blocks flipped (half calendar-aligned).
Effect: for every 4h G2 grid node T (UTC-midnight aligned) whose latest snapshot at or before T is negative, the 5m log
returns of the bars [T, T + 4 h) are multiplied by exp(b / 2) (ln RV of the next 4 h + b); OHLC rebuilt from the scaled
log moves relative to each bar's open. b = 0 is the in-design null. Real Binance BTC / ETH 5m prices 2023-2026; the
evaluation is the REAL gex_eval.evaluate + run_all.confirmatory (look 120 / 180 / 240, A9.9 replication, final).
    cd trading && OPENBLAS_NUM_THREADS=1 nice -n 15 python3 results/verify_loggers_amend3_r2_power.py
-> results/verify_loggers_amend3_r2_power.csv (resumable)"""
import csv, os, sys, time
import numpy as np, pandas as pd
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import verify_loggers_amend3_r2_lib as A  # noqa: E402
import verify_loggers_amend3_r2_gnull as N  # noqa: E402

V, C = A.V, A.C
DAY = pd.Timedelta(days=1)
ROWS = (("mk12", 0.0), ("mk12", 0.3), ("mk12", 0.5), ("wkmix", 0.5))
STARTS = pd.date_range("2023-03-05", "2025-11-20", freq="25D", tz="UTC")
PATH = os.path.join(HERE, "verify_loggers_amend3_r2_power.csv")
_REAL = V.real_px


def gamma_sign(kind, ts, rng):
    n = len(ts)
    if kind == "mk12":
        sw = rng.random(n) < 1 / 48
        s = np.where(np.cumsum(sw) % 2 == 0, 1.0, -1.0) * (1.0 if rng.random() < 0.5 else -1.0)
        return s
    tt = pd.DatetimeIndex(ts)
    how = tt.dayofweek * 24 + tt.hour
    s = np.where(how >= 4 * 24 + 8, -1.0, 1.0)
    blk = np.arange(n) // 24
    flip = rng.random(blk.max() + 1) < 0.35
    return np.where(flip[blk], -s, s)


def planted_prices(p, ts, s, b):
    idx = p.index
    nodes = idx[((idx - idx.normalize()) % pd.Timedelta(hours=4)) == pd.Timedelta(0)]
    nodes = nodes[(nodes >= ts[0]) & (nodes <= ts[-1] + pd.Timedelta(hours=4))]
    j = np.searchsorted(ts.asi8, nodes.asi8, side="right") - 1
    neg_nodes = nodes[(j >= 0) & (s[np.clip(j, 0, None)] < 0)]
    k = np.ones(len(idx))
    pos = idx.get_indexer(neg_nodes)
    for q in pos[pos >= 0]:
        k[q:q + 48] = np.exp(b / 2)
    o, h, lo, c = (p[x].to_numpy(float) for x in ("open", "high", "low", "close"))
    lc = np.log(c / o) * k
    lh = np.log(h / o) * k
    ll = np.log(lo / o) * k
    gap = np.r_[0.0, np.log(o[1:] / c[:-1])]
    lo_open = np.cumsum(np.nan_to_num(gap) + np.r_[0.0, np.nan_to_num(lc[:-1])]) + np.log(o[0])
    no = np.exp(lo_open)
    out = p.copy()
    out["open"], out["close"], out["high"], out["low"] = no, no * np.exp(lc), no * np.exp(lh), no * np.exp(ll)
    return out


def main():
    done = set()
    if os.path.exists(PATH):
        done = {(r["model"], r["b"], r["t0"]) for r in csv.DictReader(open(PATH))}
    for i, t0 in enumerate(STARTS):
        for j, (kind, b) in enumerate(ROWS):
            if (kind, str(b), t0.isoformat()) in done:
                continue
            src = "BTC" if (i + j) % 2 == 0 else "ETH"
            rng = V.rng_of("va3r2pow", kind, b, src, t0.isoformat())
            ts = pd.date_range(t0, periods=364 * 96, freq="15min") + pd.Timedelta(seconds=20)
            s = gamma_sign(kind, ts, rng)
            real = _REAL(src)
            mod = planted_prices(real[(real.index >= t0 - 230 * DAY) & (real.index <= t0 + 372 * DAY)], ts, s, b)
            V.real_px = A.real_px = (lambda coin, _m=mod, _s=src: _m if coin == _s else _REAL(coin))
            try:
                rows, err, secs, cnt = N.one("wkend", "round", src, t0, seed=21, fb=False, plant=lambda *a, _s=s: _s)
            finally:
                V.real_px = A.real_px = _REAL
            new = not os.path.exists(PATH)
            with open(PATH, "a", newline="") as f:
                w = csv.DictWriter(f, fieldnames=["model", "b"] + N.COLS[2:], extrasaction="ignore")
                if new:
                    w.writeheader()
                x = rows.get("G2", {})
                w.writerow({"model": kind, "b": b, "src": src, "t0": t0.isoformat(), "seed": 21, "test": "G2", **x,
                            "err": err, "secs": round(secs, 1), "calls": cnt.get("calls", 0)})
            print(kind, b, src, f"{t0:%Y-%m-%d}", f"{secs:.0f}s", x.get("look_v"), round(x.get("look_t") or 0, 2),
                  x.get("final_v"), err[:150], flush=True)


if __name__ == "__main__":
    main()
