"""verify_loggers_amend3_r2: resolve censored G cases of the null study.
(a) PENDING finals: the driver calls run_all.confirmatory once at T0 + 364 d; a replication that is INSUFFICIENT at 120 d
    moves to 180 d and would be computed on the NEXT daily run. Here the same world (same generator, seed 11) is rebuilt
    as long as prices allow (up to 480 d) and confirmatory is called again day by day (state kept) until nothing is pending.
(b) forced fallback looks whose 120-d replication was INSUFFICIENT: replication extended to 180 / 240 d where prices allow.
-> results/verify_loggers_amend3_r2_resolve.json"""
import json, os, shutil, sys, tempfile
import pandas as pd
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import verify_loggers_amend3_r2_lib as A  # noqa: E402
import verify_loggers_amend3_r2_gnull as N  # noqa: E402
V, C, R = A.V, A.C, A.R
DAY = pd.Timedelta(days=1)
PEND = pd.Timestamp("2026-12-05", tz="UTC")


def world(gm, lm, src, t0, lw):
    sc = 1.0 if src == "BTC" else 20.0
    df = A.g_world(gm, lm, (src, sc), t0, lw, N.SEED)
    V.install("gex", df)
    prices = V.AliasPrices({"BTC": (src, sc)}, t0 - 45 * DAY, t0 + (lw + 7) * DAY)
    return df, prices


def main():
    d = pd.read_csv(os.path.join(HERE, "verify_loggers_amend3_r2_gnull.csv"))
    out = {"pending": [], "fb_censored": []}
    for _, r in d[d["pending"].astype(str) == "True"].iterrows():
        t0 = pd.Timestamp(r["t0"])
        lw = int(min(480, (PEND - t0).days - 8))
        df, prices = world(r["model"], r["lmodel"], r["src"], t0, lw)
        T0 = pd.Timestamp(df.index[0])
        st = tempfile.mkdtemp(prefix="va3r2_res_")
        ev = V.make_evaluate("gex", prices, os.path.join(st, "gex"), {})
        res = None
        for day in range(364, lw + 1):
            o = R.confirmatory({"gex": {"inventory": {"t0": T0}}}, ev, st, prices, T0 + day * DAY, secondary=False)
            sm = o["frozen"]["families"]["gex"]["tests"][r["test"]]
            res = {"test": r["test"], "model": r["model"], "lmodel": r["lmodel"], "src": r["src"], "t0": r["t0"],
                   "world_days": lw, "look_day": sm["look_day"], "look_v": sm["verdict"],
                   "rep": {k: v for k, v in (sm.get("replication") or {}).items() if k in ("verdict", "rep_day", "tries")},
                   "final": sm["final"]["verdict"], "pending": sm["final"]["pending"], "resolved_at_day": day}
            if not sm["final"]["pending"]:
                break
        shutil.rmtree(st, ignore_errors=True)
        out["pending"].append(res)
        print(res, flush=True)
    for dd in (180, 240):
        x = d[d[f"fb{dd}_v"].isin(["CONFIRMED_STAT", "CANDIDATE"]) & (d[f"fb{dd}_rep_v"] == "INSUFFICIENT")]
        for _, r in x.iterrows():
            t0 = pd.Timestamp(r["t0"])
            lw = int(min(dd + 243, (PEND - t0).days - 8))
            df, prices = world(r["model"], r["lmodel"], r["src"], t0, lw)
            T0 = pd.Timestamp(df.index[0])
            st = tempfile.mkdtemp(prefix="va3r2_res_")
            ev = V.make_evaluate("gex", prices, os.path.join(st, "gex"), {})
            cut = T0 + dd * DAY
            look = {t["id"]: t for t in ev("gex", cut, None)["tests"]}[r["test"]]
            row = {"test": r["test"], "model": r["model"], "lmodel": r["lmodel"], "src": r["src"], "t0": r["t0"], "fb": dd,
                   "look_v": look["verdict"], "world_days": lw, "reps": {}}
            fin = "INSUFFICIENT (replication beyond price data)"
            for rd in (120, 180, 240):
                if dd + rd + 3 > lw:
                    break
                q = {t["id"]: t for t in ev("gex", cut + rd * DAY, cut)["tests"]}[r["test"]]
                row["reps"][rd] = q["verdict"]
                if q["verdict"] != "INSUFFICIENT" or rd == 240:
                    fin = C.final_verdict((look["verdict"], (look.get("conf") or {}).get("est")),
                                          (q["verdict"], (q.get("conf") or {}).get("est")))[0]
                    break
            row["final"] = fin
            shutil.rmtree(st, ignore_errors=True)
            out["fb_censored"].append(row)
            print(row, flush=True)
    json.dump(out, open(os.path.join(HERE, "verify_loggers_amend3_r2_resolve.json"), "w"), indent=1, default=str)


if __name__ == "__main__":
    main()
