#!/usr/bin/env python3
"""loggers_amend3_r2: identity check under rules A9r4 for the hl / liq null CSVs of the second verifier (computed by
A9r2 code; the fresh verifier showed 238/238 identical under A9r3). Re-runs a sample of their worlds (seed 1, their
generator imported read-only, scheduled look + replication) with the CURRENT code and compares look verdict / t /
estimate / replication / final verdict. -> results/loggers_amend3_r2_ident.csv
    cd trading && OPENBLAS_NUM_THREADS=1 nice -n 15 python3 results/loggers_amend3_r2_ident.py"""
import os
import sys

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import verify_loggers_amend2_r2_null as N  # noqa: E402  (read-only reuse)

OUT = os.path.join(HERE, "loggers_amend3_r2_ident.csv")


def main():
    rows = []
    for fam, k, k_hot in (("hl", 12, 8), ("liq", 12, 8)):
        old = pd.read_csv(os.path.join(HERE, f"verify_loggers_amend2_r2_null_{fam}.csv"))
        keys = old[["model", "src", "t0"]].drop_duplicates()
        hot = old[old.look_v.isin(["CANDIDATE", "CONFIRMED_STAT"])][["model", "src", "t0"]].drop_duplicates()
        samp = pd.concat([keys.iloc[7:: max(len(keys) // k, 1)].head(k), hot.iloc[1::3].head(k_hot)]).drop_duplicates()
        for _, w in samp.iterrows():
            res, err, gs, secs, cnt = N.one(fam, w.model, w.src, pd.Timestamp(w.t0), 1, fallback=False)
            for tid, x in res.items():
                o = old[(old.model == w.model) & (old.src == w.src) & (old.t0 == w.t0) & (old.test == tid)].iloc[0]
                r = {"fam": fam, "model": w.model, "src": w.src, "t0": w.t0, "test": tid,
                     "old_look_v": o.look_v, "new_look_v": x.get("look_v"), "old_t": o.look_t, "new_t": x.get("look_t"),
                     "old_est": o.look_est, "new_est": x.get("look_est"), "old_rep_v": o.rep_v,
                     "new_rep_v": x.get("rep_v"), "old_final": o.final_v, "new_final": x.get("final_v"), "err": err}
                r["same"] = bool(r["old_look_v"] == r["new_look_v"]
                                 and np.isclose(r["old_t"], r["new_t"], rtol=1e-9, equal_nan=True)
                                 and np.isclose(r["old_est"], r["new_est"], rtol=1e-9, equal_nan=True)
                                 and str(r["old_rep_v"]) == str(r["new_rep_v"] if r["new_rep_v"] is not None else np.nan)
                                 and (r["old_final"] == r["new_final"]
                                      or (r["new_final"] == "PENDING" and x.get("final_look_v") == r["old_final"])))
                rows.append(r)
            print(fam, w.model, w.src, w.t0[:10], [(r["test"], r["same"]) for r in rows[-len(res):]], flush=True)
            pd.DataFrame(rows).to_csv(OUT, index=False)
    d = pd.DataFrame(rows)
    print(d.groupby("fam").same.agg(["sum", "count"]))


if __name__ == "__main__":
    main()
