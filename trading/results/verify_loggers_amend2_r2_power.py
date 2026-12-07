"""Power at the day-120 look and after the A9.9 replication, effects planted in PRICES (own design), REAL code
(family evaluate + run_all.confirmatory), third verifier (verify_loggers_amend2_r2).

Cells (effect planted over the whole 244-day world, i.e. also in the replication window):
  G1 d   : after every real wall touch (found by the real touch_events on the original prices) the next 12 bars drift
           by d in the bounce direction (the 1h outcome of real touches gains +d)
  G2 b   : 5m returns in the 4h after a negative-gamma 4h grid point are scaled by exp(b/2) (ln RV + b); gamma = mkvlong
  L1 d   : after every L1 cascade event (found by the real cascade_table on the original prices) the next 12 bars drift
           by d in the reversal direction
  W1 beta: after every daily grid point the next 288 bars of that coin drift by beta x clip(zF, -3, 3) (zF from the
           real signal_panel on the original prices)
    cd trading && OPENBLAS_NUM_THREADS=1 nice -n 15 python3 results/verify_loggers_amend2_r2_power.py WORKER NWORKERS
"""
import csv
import math
import os
import shutil
import sys
import tempfile
import time

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import verify_loggers_amend2_r2_lib as V  # noqa: E402
import verify_loggers_amend2_r2_null as N  # noqa: E402

C, R, G, W, L = V.C, V.R, V.G, V.W, V.L
DAY = pd.Timedelta(days=1)
CELLS = [("G1", 0.003, 30), ("G1", 0.002, 20), ("G2", 0.25, 25), ("G2", 0.5, 20), ("L1", 0.003, 16), ("L1", 0.002, 12),
         ("W1", 0.002, 25)]


def rebuild(p, r):
    c0 = p["close"].to_numpy(float)
    lc = np.log(c0)
    ok = np.isfinite(lc)
    first = np.flatnonzero(ok)[0]
    rr = np.nan_to_num(r)
    rr[: first + 1] = 0.0
    new = np.exp(lc[first] + np.cumsum(rr))
    ratio = np.where(ok, new / c0, np.nan)
    ratio[:first] = 1.0
    out = p.copy()
    for k in ("open", "high", "low", "close"):
        out[k] = p[k].to_numpy(float) * ratio
    return out


def plant_drift(prices, al, times, signs, size, nbars):
    """Add size*sign/nbars to the log returns of the nbars bars opening at/after each time."""
    p = prices.frames[al]
    r = np.r_[np.nan, np.diff(np.log(p["close"].to_numpy(float)))]
    pos = p.index.get_indexer(pd.DatetimeIndex(times))
    for k, s in zip(pos, signs):
        if k < 0:
            continue
        r[k:k + nbars] += s * size / nbars
    prices.frames[al] = rebuild(p, r)


def make(cell, size, i):
    starts = list(pd.date_range("2023-03-01", "2025-11-20", periods=40, tz="UTC"))
    t0 = starts[i % len(starts)]
    if cell in ("G1", "G2"):
        lm = ("pivot", "volband", "big5k")[i % 3] if cell == "G1" else "pivot"
        world, _ = V.g_world("mkvlong", lm, ("BTC", 1.0), t0, N.LW, 100 + i)
        al = {"BTC": ("BTC", 1.0)}
        fam = "gex"
    elif cell == "L1":
        tri = V.L_TRIPLES[i % 4]
        world, alias = V.l_world("hourmv", tri, t0, N.LW, 100 + i)
        al = {k: (v, 1.0) for k, v in alias.items()}
        fam = "liq"
    else:
        tri = V.W_TRIPLES[i % 4]
        world, alias = V.w_world("wrw", tri, t0, N.LW, 100 + i)
        al = {k: (v, 1.0) for k, v in alias.items()}
        fam = "hl"
    prices = V.AliasPrices(al, t0 - 45 * DAY, t0 + (N.LW + 7) * DAY)
    V.install(fam, world)
    T0 = pd.Timestamp(V.first_record(fam, world))
    end = T0 + (N.LW - 1) * DAY
    if cell == "G1":
        px = prices.get("BTC", T0 - 2 * DAY, end)
        ev = G.touch_events(world[world.index < end], px, "deribit_BTC", G.TYPES)
        ev = ev[(ev["kind"] == "real") & ev["typ"].isin(("call_wall", "put_wall"))]
        plant_drift(prices, "BTC", pd.DatetimeIndex(ev["t"]), -ev["d"].to_numpy(), size, 12)
    elif cell == "G2":
        p = prices.frames["BTC"]
        idx = p.index
        snap = C.asof_index(world.index, idx)
        net = np.where(snap >= 0, world["deribit_BTC.all.net"].to_numpy(float)[np.clip(snap, 0, None)], np.nan)
        sec = (C.ns(idx) // 10 ** 9) % 86400
        r = np.r_[np.nan, np.diff(np.log(p["close"].to_numpy(float)))]
        sc = np.ones(len(r))
        for k in np.flatnonzero((sec % (48 * 300) == 0) & (net < 0)):
            sc[k:k + 48] = math.exp(size / 2)
        prices.frames["BTC"] = rebuild(p, r * sc)
    elif cell == "L1":
        r0 = L.evaluate("x", prices, None, False, allow_network=False, cutoff=end, placebo=False)
        tab = r0["tables"]["cascades"]
        for b in C.PRIMARY_COINS:
            sub = tab[tab["base"] == b]
            plant_drift(prices, b, pd.DatetimeIndex(sub["t"]), sub["d"].to_numpy(), size, 12)
    else:
        r0 = W.evaluate("x", prices, None, False, cutoff=end)
        pan = r0["tables"]["panel24"]
        for b in C.PRIMARY_COINS:
            sub = pan[(pan["coin"] == b) & pan["zF"].notna()]
            plant_drift(prices, b, pd.DatetimeIndex(sub["t"]), np.clip(sub["zF"].to_numpy(), -3, 3), size, 288)
    return fam, world, prices, T0


def one(cell, size, i):
    t = time.time()
    fam, world, prices, T0 = make(cell, size, i)
    V.install(fam, world)
    state = tempfile.mkdtemp(prefix="vr2p_")
    cnt = {}
    ev = V.make_evaluate(fam, prices, os.path.join(state, fam), cnt)
    try:
        out = R.confirmatory({fam: {"inventory": {"t0": T0}}}, ev, state, prices, T0 + N.LW * DAY, secondary=False)
        sm = out["frozen"]["families"][fam]["tests"].get(cell, {})
    finally:
        shutil.rmtree(state, ignore_errors=True)
    rp = sm.get("replication") or {}
    return {"cell": cell, "size": size, "i": i, "t0": T0.isoformat(), "look_day": sm.get("look_day"),
            "look_v": sm.get("verdict"), "look_est": (sm.get("conf") or {}).get("est"), "look_t": (sm.get("crit") or {}).get("t"),
            "rep_v": rp.get("verdict"), "final_v": (sm.get("final") or {}).get("verdict"),
            "pending": (sm.get("final") or {}).get("pending"), "secs": round(time.time() - t, 1)}


def main():
    wk, nw = int(sys.argv[1]), int(sys.argv[2])
    path = os.path.join(HERE, "verify_loggers_amend2_r2_power.csv")
    done = set()
    if os.path.exists(path):
        for r in csv.DictReader(open(path)):
            done.add((r["cell"], float(r["size"]), int(r["i"])))
    jobs = [(c, s, i) for c, s, n in CELLS for i in range(n)]
    jobs = [j for k, j in enumerate(jobs) if k % nw == wk and (j[0], j[1], j[2]) not in done]
    if len(sys.argv) > 3 and sys.argv[3] == "rev":
        jobs = jobs[::-1]
    for c, s, i in jobs:
        if os.path.exists(path) and any((r["cell"], float(r["size"]), int(r["i"])) == (c, s, i)
                                        for r in csv.DictReader(open(path))):
            continue                     # done meanwhile by the other worker
        try:
            row = one(c, s, i)
        except Exception as e:  # noqa: BLE001
            row = {"cell": c, "size": s, "i": i, "look_v": f"ERR {type(e).__name__}: {str(e)[:120]}"}
        new = not os.path.exists(path)
        with open(path, "a", newline="") as f:
            w = csv.DictWriter(f, fieldnames=["cell", "size", "i", "t0", "look_day", "look_v", "look_est", "look_t",
                                              "rep_v", "final_v", "pending", "secs"])
            if new:
                w.writeheader()
            w.writerow(row)
        print(row, flush=True)


if __name__ == "__main__":
    main()
