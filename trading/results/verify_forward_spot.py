"""verify_forward: spot check of registry-level forward numbers with the independent backtester
strategies/audit_bt.py (not bt.engine, not strategies.forward_*).

    python3 results/verify_forward_spot.py <registry_id> [<registry_id> ...]   # one process per id

Signals come from the frozen strategy function on bt.data.load bars (metrics configs: the 'harm'
copy of the archive, which the verifier checked row by row against its own harmonization for the
forward window); fills, fees and the IS/OOS/FWD split are audit_bt's and the verifier's own.
"""
import importlib
import json
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
TRADING = os.path.dirname(HERE)
sys.path.insert(0, TRADING)


def one(cid):
    import pandas as pd
    import bt.data as D
    reg = {c["id"]: c for c in json.load(open(os.path.join(HERE, "forward_registry.json")))["configs"]}
    c = reg[cid]
    if c["load"].get("metrics"):
        D.ROOT = os.path.join(D.ROOT, "forward", "harm_root")
    mod = importlib.import_module(c["module"])
    fn = getattr(mod, c["fn"])
    from strategies import audit_bt
    parts = []
    for s in D.SYMBOLS:
        df = D.load(s, c["tf"], **c["load"])
        sg = fn(df, **c["params"])
        t = audit_bt.simulate(df, sg, audit_bt.BASE, getattr(fn, "MAX_HOLD", None), getattr(fn, "LIMIT_TTL", None), s)
        if len(t):
            parts.append(t)
    tr = pd.concat(parts, ignore_index=True)
    f = tr[tr["t_entry"] >= pd.Timestamp("2026-09-01", tz="UTC")]
    if c["funding_signal"]:
        f = f[f["t_entry"] < pd.Timestamp("2026-12-01", tz="UTC")]
    theirs = pd.read_csv(os.path.join(HERE, "forward_registry_fwd.csv")).set_index("id").loc[cid]
    out = {"id": cid, "tf": c["tf"], "audit_bt_FWD_n": int(len(f)), "audit_bt_FWD_avg_R": round(float(f["R"].mean()), 4) if len(f) else None,
           "audit_bt_FWD_sum_R": round(float(f["R"].sum()), 2), "audit_bt_FWD_n_end": int((f["reason"] == "end").sum()),
           "audit_bt_FWD_end_sum_R": round(float(f.loc[f["reason"] == "end", "R"].sum()), 2),
           "forward_test_FWD_n": int(theirs["FWD_n"]), "forward_test_FWD_avg_R": float(theirs["FWD_avg_R"]),
           "forward_test_FWD_sum_R": float(theirs["FWD_sum_R"])}
    out["match"] = bool(out["audit_bt_FWD_n"] == out["forward_test_FWD_n"]
                        and abs((out["audit_bt_FWD_avg_R"] or 0) - out["forward_test_FWD_avg_R"]) < 6e-4)
    print("SPOT " + json.dumps(out), flush=True)


if __name__ == "__main__":
    ids = sys.argv[1:]
    if len(ids) == 1:
        one(ids[0])
    else:
        rows = []
        for cid in ids:
            p = subprocess.run([sys.executable, os.path.abspath(__file__), cid], capture_output=True, text=True, cwd=TRADING)
            line = [x for x in p.stdout.splitlines() if x.startswith("SPOT ")]
            rows.append(json.loads(line[0][5:]) if line else {"id": cid, "error": p.stderr[-400:]})
            print(rows[-1], flush=True)
        json.dump(rows, open(os.path.join(HERE, "verify_forward_spot.json"), "w"), indent=1)
