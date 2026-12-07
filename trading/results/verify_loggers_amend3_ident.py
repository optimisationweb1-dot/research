"""verify_loggers_amend3: empirical identity check for reusing the second verifier's hl / liq null CSVs.
Re-runs a sample of their worlds (seed 1, same generator imported read-only, scheduled look + replication, no direct
fallbacks) under the CURRENT (A9r3) code and compares look verdict / t / estimate / replication / final verdict with the
CSV rows produced by the A9r2 code.  -> results/verify_loggers_amend3_ident.csv"""
import os, sys
import numpy as np, pandas as pd
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import verify_loggers_amend2_r2_null as N  # noqa: E402  (read-only reuse)

out = os.path.join(HERE, "verify_loggers_amend3_ident.csv")
rows = []
for fam, k in (("hl", 40), ("liq", 40)):
    old = pd.read_csv(os.path.join(HERE, f"verify_loggers_amend2_r2_null_{fam}.csv"))
    keys = old[["model", "src", "t0"]].drop_duplicates()
    # sample: every n-th world, plus every world that had a look CANDIDATE/CONFIRMED_STAT (the ones that matter)
    hot = old[old.look_v.isin(["CANDIDATE", "CONFIRMED_STAT"])][["model", "src", "t0"]].drop_duplicates()
    samp = pd.concat([keys.iloc[:: max(len(keys) // k, 1)], hot]).drop_duplicates()
    for _, w in samp.iterrows():
        res, err, gs, secs, cnt = N.one(fam, w.model, w.src, pd.Timestamp(w.t0), 1, fallback=False)
        for tid, x in res.items():
            o = old[(old.model == w.model) & (old.src == w.src) & (old.t0 == w.t0) & (old.test == tid)].iloc[0]
            r = {"fam": fam, "model": w.model, "src": w.src, "t0": w.t0, "test": tid,
                 "old_look_v": o.look_v, "new_look_v": x.get("look_v"), "old_t": o.look_t, "new_t": x.get("look_t"),
                 "old_est": o.look_est, "new_est": x.get("look_est"), "old_rep_v": o.rep_v, "new_rep_v": x.get("rep_v"),
                 "old_final": o.final_v, "new_final": x.get("final_v"), "err": err}
            r["same"] = (r["old_look_v"] == r["new_look_v"] and np.isclose(r["old_t"], r["new_t"], rtol=1e-9, equal_nan=True)
                         and np.isclose(r["old_est"], r["new_est"], rtol=1e-9, equal_nan=True)
                         and str(r["old_rep_v"]) == str(r["new_rep_v"] if r["new_rep_v"] is not None else np.nan)
                         and r["old_final"] == r["new_final"])
            rows.append(r)
        print(fam, w.model, w.src, w.t0[:10], [(r["test"], r["same"]) for r in rows[-len(res):]], flush=True)
        pd.DataFrame(rows).to_csv(out, index=False)
d = pd.DataFrame(rows)
print(d.groupby("fam").same.agg(["sum", "count"]))
