"""Null study of the third verifier (verify_loggers_amend2_r2): own null worlds on real Binance 5m prices, verdicts by
the REAL code (family evaluate + run_all.confirmatory: look of day 120 with the 180/240 fallbacks, A9.9 replication,
final verdict), plus direct fallback looks at days 180 and 240 with their own replication.

    cd trading && OPENBLAS_NUM_THREADS=1 nice -n 15 python3 results/verify_loggers_amend2_r2_null.py FAM WORKER NWORKERS [LIMIT]
FAM in hl / gex / liq. Resumable: runs already in results/verify_loggers_amend2_r2_null_<fam>.csv are skipped.
"""
import csv
import json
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

C, R = V.C, V.R
LW = 364                          # world length in days: look 240 + replication 120 + settle
DAY = pd.Timedelta(days=1)
FIRST = pd.Timestamp("2023-02-16", tz="UTC")
LAST = pd.Timestamp("2025-11-28", tz="UTC")
STEP = 8                          # days between world starts


def plan(fam):
    starts = list(pd.date_range(FIRST, LAST, freq=f"{STEP}D"))
    runs = []
    for i, t0 in enumerate(starts):
        if fam == "hl":
            for j, m in enumerate(V.W_MODELS):
                runs.append((m, "+".join(V.W_TRIPLES[(i + j) % 4]), t0))
        elif fam == "liq":
            for j, m in enumerate(V.L_MODELS):
                runs.append((m, "+".join(V.L_TRIPLES[(i + j) % 4]), t0))
        else:
            for j, m in enumerate(V.G_MODELS):
                lm = V.LEVEL_MODELS[(i + j) % 3]
                src = "BTC" if (lm == "big5k" or (i + j) % 2 == 0) else "ETH"
                runs.append((f"{m}/{lm}", src, t0))
    return runs


def world_of(fam, model, src, t0, seed=1):
    if fam == "hl":
        return V.w_world(model, tuple(src.split("+")), t0, LW, seed)
    if fam == "liq":
        return V.l_world(model, tuple(src.split("+")), t0, LW, seed)
    gm, lm = model.split("/")
    return V.g_world(gm, lm, (src, 1.0 if src == "BTC" else 20.0), t0, LW, seed)


def one(fam, model, src, t0, seed=1, fallback=True):
    tw = time.time()
    world, alias = world_of(fam, model, src, t0, seed)
    V.install(fam, world)
    T0 = pd.Timestamp(V.first_record(fam, world))
    if fam == "gex":
        alias = {"BTC": (src, 1.0 if src == "BTC" else 20.0)}
    else:
        alias = {k: (v, 1.0) for k, v in alias.items()}
    prices = V.AliasPrices(alias, t0 - 45 * DAY, t0 + (LW + 7) * DAY)
    gen_s = time.time() - tw
    state = tempfile.mkdtemp(prefix=f"vr2_{fam}_")
    cnt = {}
    ev = V.make_evaluate(fam, prices, os.path.join(state, fam), cnt)
    try:
        out = R.confirmatory({fam: {"inventory": {"t0": T0}}}, ev, state, prices, T0 + LW * DAY, secondary=False)
        fz = out["frozen"]["families"][fam]
        rows = {}
        for tid in R.PRIMARY[fam]:
            sm = fz["tests"].get(tid)
            if sm is None:
                rows[tid] = {"look_day": None, "look_v": "MISSING"}
                continue
            rp = sm.get("replication") or {}
            rows[tid] = {"look_day": sm["look_day"], "look_v": sm["verdict"], "look_est": sm["conf"].get("est"),
                         "look_t": sm["crit"]["t"], "look_crit": sm["crit"]["t_confirm"], "look_cand": sm["crit"]["t_candidate"],
                         "look_G": sm["crit"]["clusters"], "look_p": sm["conf"].get("p"), "look_floor": sm["conf"].get("p_floor"),
                         "look_est_exp": (sm.get("exp") or {}).get("est"), "look_n": sm.get("n"),
                         "rep_v": rp.get("verdict"), "rep_est": (rp.get("conf") or {}).get("est"),
                         "rep_day": rp.get("rep_day"), "final_v": sm["final"]["verdict"], "pending": sm["final"]["pending"]}
        # direct fallback looks at days 180 / 240 (as if the minimum had failed earlier), own replication
        for d in ((180, 240) if fallback else ()):
            cut = T0 + d * DAY
            r = ev(fam, cut, None)
            for t in r["tests"]:
                s = V.summ(t)
                x = rows.setdefault(t["id"], {})
                x.update({f"fb{d}_v": s["v"], f"fb{d}_est": s["est"], f"fb{d}_t": s["t"], f"fb{d}_crit": s["crit"],
                          f"fb{d}_p": s["p"], f"fb{d}_floor": s["floor"]})
            need = [t for t in r["tests"] if t["verdict"] in ("CONFIRMED_STAT", "CANDIDATE")]
            if need:
                rr = ev(fam, cut + 120 * DAY, cut)
                by = {t["id"]: t for t in rr["tests"]}
                for t in need:
                    q = by[t["id"]]
                    s = V.summ(q)
                    fv = C.final_verdict((t["verdict"], (t.get("conf") or {}).get("est")), (q["verdict"], s["est"]))
                    rows[t["id"]].update({f"fb{d}_rep_v": q["verdict"], f"fb{d}_rep_est": s["est"], f"fb{d}_final": fv[0]})
            for tid in R.PRIMARY[fam]:
                x = rows.setdefault(tid, {})
                if f"fb{d}_final" not in x:
                    x[f"fb{d}_final"] = x.get(f"fb{d}_v")
        err = ""
    except Exception as e:  # noqa: BLE001 - record and continue
        import traceback
        rows, err = {}, f"{type(e).__name__}: {e} | {traceback.format_exc()[-400:]}"
    finally:
        shutil.rmtree(state, ignore_errors=True)
    return rows, err, gen_s, time.time() - tw, cnt


COLS = ["fam", "model", "src", "t0", "test", "look_day", "look_v", "look_n", "look_est", "look_est_exp", "look_t", "look_crit",
        "look_cand", "look_G", "look_p", "look_floor", "rep_v", "rep_est", "rep_day", "final_v", "pending"] + \
    [f"fb{d}_{k}" for d in (180, 240) for k in ("v", "est", "t", "crit", "p", "floor", "rep_v", "rep_est", "final")] + \
    ["err", "secs", "calls", "placebo"]


def main():
    fam, wk, nw = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
    seed = int(sys.argv[4]) if len(sys.argv) > 4 else 1
    limit = 10 ** 9
    # seed 1: scheduled look + direct fallback looks; seeds > 1: new noise on the same price windows, scheduled look only
    path = os.path.join(HERE, f"verify_loggers_amend2_r2_null_{fam}{'' if seed == 1 else f'_s{seed}'}.csv")
    done = set()
    if os.path.exists(path):
        with open(path) as f:
            for r in csv.DictReader(f):
                done.add((r["model"], r["src"], r["t0"]))
    runs = [r for i, r in enumerate(plan(fam)) if i % nw == wk]
    n = 0
    for model, src, t0 in runs:
        key = (model, src, t0.isoformat())
        if key in done:
            continue
        if n >= limit:
            break
        rows, err, gs, secs, cnt = one(fam, model, src, t0, seed, fallback=seed == 1)
        new = not os.path.exists(path)
        with open(path, "a", newline="") as f:
            w = csv.DictWriter(f, fieldnames=COLS, extrasaction="ignore")
            if new:
                w.writeheader()
            if not rows:
                w.writerow({"fam": fam, "model": model, "src": src, "t0": t0.isoformat(), "test": "ERR", "err": err,
                            "secs": round(secs, 1)})
            for tid, x in rows.items():
                w.writerow({"fam": fam, "model": model, "src": src, "t0": t0.isoformat(), "test": tid, **x, "err": err,
                            "secs": round(secs, 1), "calls": cnt.get("calls", 0), "placebo": cnt.get("placebo", 0)})
        n += 1
        print(f"{fam} {model} {src} {t0:%Y-%m-%d} {secs:.0f}s (gen {gs:.0f}s) calls={cnt} "
              + " ".join(f"{k}:{v.get('look_v', '?')[:4]}/{str(v.get('final_v'))[:4]}" for k, v in rows.items())
              + (f" ERR {err[:200]}" if err else ""), flush=True)


if __name__ == "__main__":
    main()
