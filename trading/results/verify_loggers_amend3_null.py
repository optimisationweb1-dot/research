"""verify_loggers_amend3 null study for the GEX family under rules A9r3 (own generators, verify_loggers_amend3_lib).
REAL gex_eval.evaluate + REAL run_all.confirmatory (scheduled look day 120 with fallbacks 180 / 240, A9.9 replication,
final verdict), plus (FB=1) direct fallback looks at days 180 and 240 with their own replication.
    cd trading && OPENBLAS_NUM_THREADS=1 nice -n 15 python3 results/verify_loggers_amend3_null.py WORKER NWORKERS [FB]
Resumable: runs already in results/verify_loggers_amend3_null_gex.csv are skipped."""
import csv
import os
import shutil
import sys
import tempfile
import time
import traceback

import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import verify_loggers_amend3_lib as A  # noqa: E402

V, C, R = A.V, A.C, A.R
LW = 364
DAY = pd.Timedelta(days=1)
FIRST = pd.Timestamp("2023-02-20", tz="UTC")
LAST = pd.Timestamp("2025-11-28", tz="UTC")
STEP = 6
PATH = os.path.join(HERE, "verify_loggers_amend3_null_gex.csv")


def plan():
    runs = []
    for i, t0 in enumerate(pd.date_range(FIRST, LAST, freq=f"{STEP}D")):
        for j, gm in enumerate(A.GM):
            lm = A.LM[(i + j) % 3]
            src = "BTC" if (i + j) % 2 == 0 else "ETH"
            runs.append((gm, lm, src, t0))
    return runs


def one(gm, lm, src, t0, seed=1, fb=True, plant=None, lw=LW):
    tw = time.time()
    sc = 1.0 if src == "BTC" else 20.0
    df = A.g_world(gm, lm, (src, sc), t0, lw, seed, plant)
    V.install("gex", df)
    T0 = pd.Timestamp(df.index[0])
    prices = V.AliasPrices({"BTC": (src, sc)}, t0 - 45 * DAY, t0 + (lw + 7) * DAY)
    state = tempfile.mkdtemp(prefix="va3_gex_")
    cnt = {}
    ev = V.make_evaluate("gex", prices, os.path.join(state, "gex"), cnt)
    rows, err = {}, ""
    try:
        out = R.confirmatory({"gex": {"inventory": {"t0": T0}}}, ev, state, prices, T0 + lw * DAY, secondary=False)
        fz = out["frozen"]["families"]["gex"]
        for tid in R.PRIMARY["gex"]:
            sm = fz["tests"].get(tid)
            if sm is None:
                rows[tid] = {"look_v": "MISSING"}
                continue
            rp = sm.get("replication") or {}
            rows[tid] = {"look_day": sm["look_day"], "look_v": sm["verdict"], "look_est": sm["conf"].get("est"),
                         "look_t": sm["crit"]["t"], "look_crit": sm["crit"]["t_confirm"], "look_G": sm["crit"]["clusters"],
                         "rep_v": rp.get("verdict"), "rep_est": (rp.get("conf") or {}).get("est"), "rep_day": rp.get("rep_day"),
                         "final_v": sm["final"]["verdict"], "pending": sm["final"]["pending"],
                         "final_look_v": sm["final"].get("look_verdict"), "rules": fz["looks"][str(sm["look_day"])]["rules"]}
        for d in ((180, 240) if fb else ()):
            cut = T0 + d * DAY
            r = ev("gex", cut, None)
            need = []
            for t in r["tests"]:
                s = V.summ(t)
                rows.setdefault(t["id"], {}).update({f"fb{d}_v": s["v"], f"fb{d}_t": s["t"]})
                if t["verdict"] in ("CONFIRMED_STAT", "CANDIDATE"):
                    need.append(t)
            if need:
                rr = {t["id"]: t for t in ev("gex", cut + 120 * DAY, cut)["tests"]}
                for t in need:
                    q = rr[t["id"]]
                    fv = C.final_verdict((t["verdict"], (t.get("conf") or {}).get("est")),
                                         (q["verdict"], (q.get("conf") or {}).get("est")))
                    rows[t["id"]].update({f"fb{d}_rep_v": q["verdict"], f"fb{d}_final": fv[0]})
            for tid in R.PRIMARY["gex"]:
                x = rows.setdefault(tid, {})
                x.setdefault(f"fb{d}_final", x.get(f"fb{d}_v"))
    except Exception as e:  # noqa: BLE001
        rows, err = {}, f"{type(e).__name__}: {e} | {traceback.format_exc()[-300:]}"
    finally:
        shutil.rmtree(state, ignore_errors=True)
    return rows, err, time.time() - tw, cnt


COLS = ["model", "lmodel", "src", "t0", "seed", "test", "look_day", "look_v", "look_est", "look_t", "look_crit", "look_G",
        "rep_v", "rep_est", "rep_day", "final_v", "pending", "final_look_v", "rules"] + \
    [f"fb{d}_{k}" for d in (180, 240) for k in ("v", "t", "rep_v", "final")] + ["err", "secs", "calls"]


def main():
    wk, nw = int(sys.argv[1]), int(sys.argv[2])
    fb = (sys.argv[3] == "1") if len(sys.argv) > 3 else True
    done = set()
    if os.path.exists(PATH):
        with open(PATH) as f:
            done = {(r["model"], r["lmodel"], r["src"], r["t0"]) for r in csv.DictReader(f)}
    for i, (gm, lm, src, t0) in enumerate(plan()):
        if i % nw != wk or (gm, lm, src, t0.isoformat()) in done:
            continue
        rows, err, secs, cnt = one(gm, lm, src, t0, fb=fb and (i // len(A.GM)) % 4 == 0)   # direct fallbacks: every 4th start
        new = not os.path.exists(PATH)
        with open(PATH, "a", newline="") as f:
            w = csv.DictWriter(f, fieldnames=COLS, extrasaction="ignore")
            if new:
                w.writeheader()
            base = {"model": gm, "lmodel": lm, "src": src, "t0": t0.isoformat(), "seed": 1, "err": err,
                    "secs": round(secs, 1), "calls": cnt.get("calls", 0)}
            if not rows:
                w.writerow({**base, "test": "ERR"})
            for tid, x in rows.items():
                w.writerow({**base, "test": tid, **x})
        print(gm, lm, src, f"{t0:%Y-%m-%d}", f"{secs:.0f}s",
              " ".join(f"{k}:{str(v.get('look_v'))[:4]}/{str(v.get('final_v'))[:4]}" for k, v in rows.items()),
              err[:200], flush=True)


if __name__ == "__main__":
    main()
