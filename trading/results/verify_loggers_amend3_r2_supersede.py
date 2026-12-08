"""verify_loggers_amend3_r2: A9.10 / A9.17 supersede rule and A9.18 PENDING with the REAL run_all.confirmatory and a fake
family evaluate (fixed verdicts; records every call). Scenarios on the gex family (T0 = 2026-10-01):
 S1 look 120 frozen under A9r3 (G2 CANDIDATE, replication pending), now = day 130, code A9r4 -> kept, one deviation,
    G2 final PENDING, no evaluate call
 S2 same file again (idempotent: deviation not duplicated)
 S3 RULES bumped to 'A9r5' -> kept, deviation (A9r3 under A9r5) added, no evaluate call
 S4 look frozen without marker / with 'A9r1' / with 'A9' -> superseded, recomputed on the same cutoff (evaluate called
    with cutoff = T0 + 120 d), new look carries the current marker
 S5 now = day 246 -> replication computed (cutoff + 120 d, start = cutoff); final from the A9r3 look + replication;
    records whether a deviation is recorded for a replication computed under another marker than its look
 S6 frozen file corrupted -> no evaluate call, file untouched, frozen_error set; missing file with .bak -> same
-> results/verify_loggers_amend3_r2_supersede.json"""
import copy, json, os, shutil, sys, tempfile
import pandas as pd
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE); sys.path.insert(0, os.path.dirname(HERE))
from live.analysis import common as C, run_all as R  # noqa: E402

T0 = pd.Timestamp("2026-10-01", tz="UTC")
DAY = pd.Timedelta(days=1)
CALLS = []


def fake_eval(verdicts):
    def ev(fam, cutoff=None, start=None, sec=False, placebo=True):
        CALLS.append((fam, str(cutoff)[:10], str(start)[:10] if start is not None else None))
        tests = []
        for tid in R.PRIMARY[fam]:
            v = verdicts.get(tid, "NO_EFFECT")
            st = {"n": 200, "est": 0.2, "t": 3.5, "t_day": 3.5, "t_week": 3.5, "n_days": 48, "n_weeks": 7, "p": 0.001, "p_floor": 0.001}
            tests.append({"id": tid, "label": tid, "primary": True, "family": fam, "verdict": v, "why": "fake",
                          "n": 500, "full": dict(st), "exp": dict(st), "conf": dict(st)})
        return {"tests": tests, "secondary": []}
    return ev


class P:
    def get(self, base, a, b):
        idx = pd.date_range(T0 - 10 * DAY, T0 + 400 * DAY, freq="1D")
        return pd.DataFrame({"open": 1.0, "high": 1.0, "low": 1.0, "close": 1.0, "volume": 1.0}, index=idx)


def frozen_with(rules, now_day=124):
    st = tempfile.mkdtemp(prefix="va3r2_sup_")
    ev = fake_eval({"G2": "CANDIDATE", "G1": "NO_EFFECT", "G3": "NO_EFFECT", "G4": "NO_EFFECT"})
    old = C.RULES
    C.RULES = rules if rules else "TMP"
    try:
        R.confirmatory({"gex": {"inventory": {"t0": T0}}}, ev, st, P(), T0 + now_day * DAY, secondary=False)
    finally:
        C.RULES = old
    path = os.path.join(st, R.FROZEN_NAME)
    d = json.load(open(path))
    lk = d["families"]["gex"]["looks"]["120"]
    if rules is None:
        lk.pop("rules", None)
    for t in d["families"]["gex"]["tests"].values():
        if rules is None:
            t.pop("rules", None)
    json.dump(d, open(path, "w"))
    if os.path.exists(path + ".bak"):
        os.remove(path + ".bak")
    return st


def run(st, now_day, verdicts=None):
    CALLS.clear()
    out = R.confirmatory({"gex": {"inventory": {"t0": T0}}}, fake_eval(verdicts or {"G2": "NO_EFFECT"}), st, P(),
                         T0 + now_day * DAY, secondary=False)
    fz = out["frozen"]["families"].get("gex", {})
    g2 = (fz.get("tests") or {}).get("G2", {})
    return {"calls": list(CALLS), "warnings": out["warnings"], "frozen_error": out.get("frozen_error"),
            "look_rules": {k: v.get("rules") for k, v in (fz.get("looks") or {}).items()},
            "deviations": fz.get("deviations"), "superseded": len(fz.get("superseded") or []),
            "G2_look": g2.get("verdict"), "G2_final": (g2.get("final") or {}).get("verdict"),
            "G2_pending": (g2.get("final") or {}).get("pending"), "G2_look_verdict_field": (g2.get("final") or {}).get("look_verdict"),
            "G2_rep_rules": (g2.get("replication") or {}).get("rules"), "G2_rep_verdict": (g2.get("replication") or {}).get("verdict")}


def main():
    res = {"RULES": C.RULES}
    st = frozen_with("A9r3")
    res["S1"] = run(st, 130)
    res["S2"] = run(st, 131)
    old = C.RULES
    C.RULES = "A9r5"
    try:
        res["S3"] = run(st, 132)
    finally:
        C.RULES = old
    for lab in (None, "A9r1", "A9"):
        s = frozen_with(lab)
        res[f"S4_{lab}"] = run(s, 130, {"G2": "NO_EFFECT"})
    res["S5"] = run(st, 246, {"G2": "CONFIRMED_STAT"})
    st2 = frozen_with("A9r4")
    res["S5b_same_marker"] = run(st2, 246, {"G2": "CONFIRMED_STAT"})
    # S6 corrupted / vanished
    s = frozen_with("A9r4")
    path = os.path.join(s, R.FROZEN_NAME)
    open(path, "w").write("{broken")
    before = open(path).read()
    res["S6_corrupt"] = run(s, 130)
    res["S6_corrupt"]["file_untouched"] = open(path).read() == before
    s = frozen_with("A9r4")
    path = os.path.join(s, R.FROZEN_NAME)
    shutil.copy(path, path + ".bak")
    os.remove(path)
    res["S6_missing_with_bak"] = run(s, 130)
    res["S6_missing_with_bak"]["file_recreated"] = os.path.exists(path)
    s = tempfile.mkdtemp(prefix="va3r2_sup_")
    res["S6_true_first_run"] = run(s, 130)
    checks = {
        "S1_kept_no_eval": res["S1"]["calls"] == [] and res["S1"]["look_rules"].get("120") == "A9r3",
        "S1_one_deviation": len(res["S1"]["deviations"] or []) == 1,
        "S1_G2_PENDING": res["S1"]["G2_final"] == "PENDING" and res["S1"]["G2_look_verdict_field"] == "CANDIDATE",
        "S2_idempotent": len(res["S2"]["deviations"] or []) == 1 and res["S2"]["calls"] == [],
        "S3_kept_after_bump": res["S3"]["calls"] == [] and res["S3"]["look_rules"].get("120") == "A9r3" and len(res["S3"]["deviations"] or []) == 2,
        "S4_recomputed": all(res[f"S4_{x}"]["superseded"] == 1 and res[f"S4_{x}"]["look_rules"].get("120") == C.RULES
                             and any(c[1] == str(T0 + 120 * DAY)[:10] for c in res[f"S4_{x}"]["calls"]) for x in (None, "A9r1", "A9")),
        "S5_final_from_frozen_look": res["S5"]["G2_look"] == "CANDIDATE" and res["S5"]["G2_final"] == "CONFIRMED_STAT"
                                     and res["S5"]["G2_pending"] is False,
        "S6_no_eval_on_error": res["S6_corrupt"]["calls"] == [] and res["S6_corrupt"]["frozen_error"] and res["S6_corrupt"]["file_untouched"]
                               and res["S6_missing_with_bak"]["calls"] == [] and not res["S6_missing_with_bak"]["file_recreated"],
        "S6_first_run_computes": len(res["S6_true_first_run"]["calls"]) > 0,
    }
    res["checks"] = checks
    res["replication_marker_mismatch_recorded_as_deviation"] = len(res["S5"]["deviations"] or []) > 2
    json.dump(res, open(os.path.join(HERE, "verify_loggers_amend3_r2_supersede.json"), "w"), indent=1, default=str)
    print(json.dumps(checks, indent=1)); print("S5", res["S5"])


if __name__ == "__main__":
    main()
