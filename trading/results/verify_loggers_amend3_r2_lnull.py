"""verify_loggers_amend3_r2: OWN L1/L2 null runs under rules A9r4 (liq statistics code byte-identical since A9r2, see
verify_loggers_amend3_r2_hash.json). Mechanical liquidation models brk / pdl (third verifier's l_usd, read-only) and the
new round-level model rnd (verify_loggers_amend3_r2_lib), own noise stream (seed 5), NEW price windows: starts
2023-02-18 + 3 d k (the earlier verifiers used 2023-02-16 + 8 d k), coin triple rotating over the four triples.
REAL liq_eval.evaluate + REAL run_all.confirmatory (look 120 / 180 / 240, A9.9 replication, final verdict); forced
looks at days 180 / 240 with their own replication on every 4th start.
    cd trading && OPENBLAS_NUM_THREADS=1 nice -n 15 python3 results/verify_loggers_amend3_r2_lnull.py WORKER NWORKERS
-> results/verify_loggers_amend3_r2_lnull.csv (resumable)"""
import csv, os, shutil, sys, tempfile, time, traceback
import pandas as pd
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import verify_loggers_amend3_r2_lib as A  # noqa: E402
import verify_loggers_amend2_r2_null as N2  # noqa: E402  (COLS only, read-only)

V, C, R = A.V, A.C, A.R
LW, DAY, SEED = 364, pd.Timedelta(days=1), 5
FIRST, LAST, STEP = pd.Timestamp("2023-02-18", tz="UTC"), pd.Timestamp("2025-11-28", tz="UTC"), 3
MODELS = ("brk", "pdl", "rnd")
PATH = os.path.join(HERE, "verify_loggers_amend3_r2_lnull.csv")


def plan():
    out = []
    starts = list(pd.date_range(FIRST, LAST, freq=f"{STEP}D"))
    order = sorted(range(len(starts)), key=lambda i: (i * 0.6180339887) % 1.0)   # any prefix spans 2023-2025
    for i in order:
        t0 = starts[i]
        for j, m in enumerate(MODELS):
            out.append((m, "+".join(V.L_TRIPLES[(i + j) % 4]), t0, i % 4 == 0))
    return out


def one(model, src, t0, fb):
    tw = time.time()
    world, alias = A.l_world(model, tuple(src.split("+")), t0, LW, SEED)
    V.install("liq", world)
    T0 = pd.Timestamp(world["t"].iloc[0])
    prices = V.AliasPrices({k: (v, 1.0) for k, v in alias.items()}, t0 - 45 * DAY, t0 + (LW + 7) * DAY)
    state = tempfile.mkdtemp(prefix="va3r2_liq_")
    cnt = {}
    ev = V.make_evaluate("liq", prices, os.path.join(state, "liq"), cnt)
    rows, err = {}, ""
    try:
        out = R.confirmatory({"liq": {"inventory": {"t0": T0}}}, ev, state, prices, T0 + LW * DAY, secondary=False)
        fz = out["frozen"]["families"]["liq"]
        for tid in R.PRIMARY["liq"]:
            sm = fz["tests"].get(tid)
            if sm is None:
                rows[tid] = {"look_v": "MISSING"}
                continue
            rp = sm.get("replication") or {}
            rows[tid] = {"look_day": sm["look_day"], "look_v": sm["verdict"], "look_est": sm["conf"].get("est"),
                         "look_t": sm["crit"]["t"], "look_crit": sm["crit"]["t_confirm"], "look_cand": sm["crit"]["t_candidate"],
                         "look_G": sm["crit"]["clusters"], "look_p": sm["conf"].get("p"), "look_floor": sm["conf"].get("p_floor"),
                         "look_est_exp": (sm.get("exp") or {}).get("est"), "look_n": sm.get("n"),
                         "rep_v": rp.get("verdict"), "rep_est": (rp.get("conf") or {}).get("est"), "rep_day": rp.get("rep_day"),
                         "final_v": sm["final"]["verdict"], "pending": sm["final"]["pending"]}
        for d in ((180, 240) if fb else ()):
            cut = T0 + d * DAY
            r = ev("liq", cut, None)
            for t in r["tests"]:
                s = V.summ(t)
                rows.setdefault(t["id"], {}).update({f"fb{d}_v": s["v"], f"fb{d}_est": s["est"], f"fb{d}_t": s["t"],
                                                     f"fb{d}_crit": s["crit"], f"fb{d}_p": s["p"], f"fb{d}_floor": s["floor"]})
            need = [t for t in r["tests"] if t["verdict"] in ("CONFIRMED_STAT", "CANDIDATE")]
            if need:
                by = {t["id"]: t for t in ev("liq", cut + 120 * DAY, cut)["tests"]}
                for t in need:
                    q = by[t["id"]]
                    s = V.summ(q)
                    fv = C.final_verdict((t["verdict"], (t.get("conf") or {}).get("est")), (q["verdict"], s["est"]))
                    rows[t["id"]].update({f"fb{d}_rep_v": q["verdict"], f"fb{d}_rep_est": s["est"], f"fb{d}_final": fv[0]})
            for tid in R.PRIMARY["liq"]:
                x = rows.setdefault(tid, {})
                x.setdefault(f"fb{d}_final", x.get(f"fb{d}_v"))
    except Exception as e:  # noqa: BLE001
        rows, err = {}, f"{type(e).__name__}: {e} | {traceback.format_exc()[-400:]}"
    finally:
        shutil.rmtree(state, ignore_errors=True)
    return rows, err, time.time() - tw, cnt


def main():
    wk, nw = int(sys.argv[1]), int(sys.argv[2])
    done = set()
    if os.path.exists(PATH):
        done = {(r["model"], r["src"], r["t0"]) for r in csv.DictReader(open(PATH))}
    for i, (m, src, t0, fb) in enumerate(plan()):
        if i % nw != wk or (m, src, t0.isoformat()) in done:
            continue
        rows, err, secs, cnt = one(m, src, t0, fb)
        new = not os.path.exists(PATH)
        with open(PATH, "a", newline="") as f:
            w = csv.DictWriter(f, fieldnames=N2.COLS, extrasaction="ignore")
            if new:
                w.writeheader()
            base = {"fam": "liq", "model": m, "src": src, "t0": t0.isoformat(), "err": err, "secs": round(secs, 1),
                    "calls": cnt.get("calls", 0), "placebo": cnt.get("placebo", 0)}
            if not rows:
                w.writerow({**base, "test": "ERR"})
            for tid, x in rows.items():
                w.writerow({**base, "test": tid, **x})
        print(m, src, f"{t0:%Y-%m-%d}", f"{secs:.0f}s", {k: (v.get("look_v"), v.get("final_v")) for k, v in rows.items()},
              err[:200], flush=True)


if __name__ == "__main__":
    main()
