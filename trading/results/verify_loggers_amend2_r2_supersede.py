"""A9.10 check (third verifier): which frozen looks does the REAL run_all.confirmatory supersede and recompute?
Case 1: a look frozen without any marker (code before A9r2) -> superseded (as A9.10 says).
Case 2: a look frozen under rules A9r2, then the code's RULES constant changes (any later version, e.g. 'A9r3')
        -> A9.10 text covers only looks 'without the marker A9r2'; A9.5: a frozen verdict is never overwritten.
Case 3: a look frozen under A9r2, code file hashes differ (same marker) -> must only warn.
    cd trading && OPENBLAS_NUM_THREADS=1 nice -n 15 python3 results/verify_loggers_amend2_r2_supersede.py
"""
import json, os, shutil, sys, tempfile
import pandas as pd
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import verify_loggers_amend2_r2_lib as V
import verify_loggers_amend2_r2_null as N
C, R = V.C, V.R
DAY = pd.Timedelta(days=1)
t0 = pd.Timestamp("2024-05-01", tz="UTC")
world, alias = N.world_of("hl", "wrw", "BTC+ETH+SOL", t0)
V.install("hl", world)
prices = V.AliasPrices({k: (v, 1.0) for k, v in alias.items()}, t0 - 45 * DAY, t0 + 371 * DAY)
T0 = pd.Timestamp(world["ts"][0])
out = {}
for case in ("no_marker", "later_marker", "hash_only"):
    st = tempfile.mkdtemp(prefix="vr2s_")
    cnt = {}
    ev = V.make_evaluate("hl", prices, os.path.join(st, "hl"), cnt)
    res = {"hl": {"inventory": {"t0": T0}}}
    a = R.confirmatory(res, ev, st, prices, T0 + 124 * DAY, secondary=False)
    path = os.path.join(st, R.FROZEN_NAME)
    fz = json.load(open(path))
    lk = fz["families"]["hl"]["looks"]["120"]
    # tamper the frozen verdict so a recomputation is visible
    for tid in ("W1", "W2"):
        fz["families"]["hl"]["tests"][tid]["verdict"] = "CANDIDATE_FROZEN_MARK"
    if case == "no_marker":
        lk.pop("rules", None)
        for tid in ("W1", "W2"):
            fz["families"]["hl"]["tests"][tid].pop("rules", None)
    if case == "hash_only":
        lk["hashes"] = {k: "0" * 64 for k in lk["hashes"]}
    json.dump(fz, open(path, "w"))
    old = C.RULES
    if case == "later_marker":
        C.RULES = "A9r3"
    try:
        b = R.confirmatory(res, ev, st, prices, T0 + 130 * DAY, secondary=False)
    finally:
        C.RULES = old
    fz2 = b["frozen"]["families"]["hl"]
    out[case] = {"superseded_entries": len(fz2.get("superseded", [])),
                 "verdicts_after": {k: v["verdict"] for k, v in fz2["tests"].items()},
                 "warnings": b["warnings"], "evaluate_calls_second_run": cnt.get("calls", 0)}
    shutil.rmtree(st, ignore_errors=True)
    print(case, json.dumps(out[case], ensure_ascii=False))
json.dump(out, open(os.path.join(HERE, "verify_loggers_amend2_r2_supersede.json"), "w"), indent=1, ensure_ascii=False)
