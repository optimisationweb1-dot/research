"""verify_loggers_amend3_r2: GEX null study under rules A9r4 with OWN generators (verify_loggers_amend3_r2_lib).
REAL gex_eval.evaluate + REAL run_all.confirmatory (scheduled look day 120, fallbacks 180 / 240, A9.9 replication, final
verdict, RV_FALLBACK_CAP as shipped), plus on every 3rd start FORCED looks at days 180 and 240 with their own replication
(as if the minimum had not been met earlier). New start grid (2023-02-23 + 6 d k), new noise stream (seed 11).
    cd trading && OPENBLAS_NUM_THREADS=1 nice -n 15 python3 results/verify_loggers_amend3_r2_gnull.py WORKER NWORKERS [TAG]
TAG 'null' (default). Resumable: worlds already in results/verify_loggers_amend3_r2_gnull.csv are skipped."""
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
import verify_loggers_amend3_r2_lib as A  # noqa: E402

V, C, R = A.V, A.C, A.R
LW = 364
DAY = pd.Timedelta(days=1)
FIRST = pd.Timestamp("2023-02-23", tz="UTC")
LAST = pd.Timestamp("2025-11-28", tz="UTC")
STEP = 6
SEED = 11


def plan(models=A.GM):
    """All (model, start) pairs; starts visited in a golden-ratio order so that any prefix covers 2023-2025 evenly
    (the study can stop early with balanced models and periods)."""
    starts = list(pd.date_range(FIRST, LAST, freq=f"{STEP}D"))
    order = sorted(range(len(starts)), key=lambda i: (i * 0.6180339887) % 1.0)
    runs = []
    for i in order:
        t0 = starts[i]
        for j, gm in enumerate(models):
            lm = A.LM[(i + j) % 3]
            src = "BTC" if (i + j) % 2 == 0 else "ETH"
            runs.append((gm, lm, src, t0, i % 3 == 0))
    return runs


def one(gm, lm, src, t0, seed=SEED, fb=True, plant=None, lw=LW):
    tw = time.time()
    sc = 1.0 if src == "BTC" else 20.0
    df = A.g_world(gm, lm, (src, sc), t0, lw, seed, plant)
    V.install("gex", df)
    T0 = pd.Timestamp(df.index[0])
    prices = V.AliasPrices({"BTC": (src, sc)}, t0 - 45 * DAY, t0 + (lw + 7) * DAY)
    state = tempfile.mkdtemp(prefix="va3r2_gex_")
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
                         "look_t": sm["crit"]["t"], "look_crit": sm["crit"]["t_confirm"],
                         "look_cand": sm["crit"]["t_candidate"], "look_G": sm["crit"]["clusters"],
                         "rep_v": rp.get("verdict"), "rep_est": (rp.get("conf") or {}).get("est"), "rep_day": rp.get("rep_day"),
                         "final_v": sm["final"]["verdict"], "pending": sm["final"]["pending"],
                         "final_look_v": sm["final"].get("look_verdict"), "rules": fz["looks"][str(sm["look_day"])]["rules"]}
        for d in ((180, 240) if fb else ()):
            cut = T0 + d * DAY
            r = ev("gex", cut, None)
            need = []
            for t in r["tests"]:
                s = V.summ(t)
                rows.setdefault(t["id"], {}).update({f"fb{d}_v": s["v"], f"fb{d}_t": s["t"], f"fb{d}_est": s["est"]})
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


COLS = ["model", "lmodel", "src", "t0", "seed", "test", "look_day", "look_v", "look_est", "look_t", "look_crit", "look_cand",
        "look_G", "rep_v", "rep_est", "rep_day", "final_v", "pending", "final_look_v", "rules"] + \
    [f"fb{d}_{k}" for d in (180, 240) for k in ("v", "t", "est", "rep_v", "final")] + ["err", "secs", "calls"]


def main():
    wk, nw = int(sys.argv[1]), int(sys.argv[2])
    path = os.path.join(HERE, "verify_loggers_amend3_r2_gnull.csv")
    done = set()
    if os.path.exists(path):
        with open(path) as f:
            done = {(r["model"], r["lmodel"], r["src"], r["t0"]) for r in csv.DictReader(f)}
    claims = os.environ.get("VA3R2_CLAIMS", "/tmp/claude-0/s/914018208470/scratchpad/v3r2/claims")
    os.makedirs(claims, exist_ok=True)
    for i, (gm, lm, src, t0, fb) in enumerate(plan()):
        if (gm, lm, src, t0.isoformat()) in done:
            continue
        # dynamic sharing between workers (WORKER / NWORKERS kept for the command line): a world is claimed by a file
        # holding the worker's pid; a claim of a dead pid is stale and taken over
        cf = os.path.join(claims, f"{gm}_{lm}_{src}_{t0:%Y%m%d}")
        try:
            fd = os.open(cf, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except FileExistsError:
            try:
                pid = int(open(cf).read().strip() or 0)
                os.kill(pid, 0)
                continue                                    # claimed by a live worker
            except (ValueError, ProcessLookupError, PermissionError, OSError):
                os.remove(cf)
                try:
                    fd = os.open(cf, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
                except FileExistsError:
                    continue
        os.write(fd, str(os.getpid()).encode())
        os.close(fd)
        if os.path.exists(path):
            with open(path) as f:
                if any((r["model"], r["lmodel"], r["src"], r["t0"]) == (gm, lm, src, t0.isoformat()) for r in csv.DictReader(f)):
                    continue
        rows, err, secs, cnt = one(gm, lm, src, t0, fb=fb)
        new = not os.path.exists(path)
        with open(path, "a", newline="") as f:
            w = csv.DictWriter(f, fieldnames=COLS, extrasaction="ignore")
            if new:
                w.writeheader()
            base = {"model": gm, "lmodel": lm, "src": src, "t0": t0.isoformat(), "seed": SEED, "err": err,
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
