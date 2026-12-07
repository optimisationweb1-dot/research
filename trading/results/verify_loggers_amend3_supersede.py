"""verify_loggers_amend3: A9.10 / A9.17 supersede rule and A9.18 PENDING, on the REAL run_all.confirmatory.
A deterministic fake family evaluate (counts calls, returns a CONFIRMED_STAT G2 at every look) drives confirmatory on a
state whose frozen look of day 120 carries a given rules marker.  -> results/verify_loggers_amend3_supersede.json"""
import copy, json, os, sys, tempfile
import numpy as np, pandas as pd
HERE = os.path.dirname(os.path.abspath(__file__)); TR = os.path.dirname(HERE)
sys.path.insert(0, TR)
from live.analysis import common as C, run_all as R  # noqa: E402

DAY = pd.Timedelta(days=1)
T0 = pd.Timestamp("2027-01-01", tz="UTC")


class P:
    def get(self, base, start, end):
        idx = pd.date_range(pd.Timestamp(start).floor("5min"), pd.Timestamp(end).floor("5min"), freq="5min")
        return pd.DataFrame({"open": 1.0, "high": 1.0, "low": 1.0, "close": 1.0, "volume": 1.0}, index=idx)


def mk(verdict, est, t):
    st = {"n": 500, "est": est, "t": t, "t_day": t, "t_week": t, "n_days": 48, "n_weeks": 7, "p": 0.001, "p_floor": 0.001}
    return {"id": None, "verdict": verdict, "why": "x", "full": dict(st), "exp": dict(st), "conf": dict(st), "n": 500}


def make_ev(calls, verdict_look="CONFIRMED_STAT"):
    def ev(fam, cutoff=None, start=None, sec=False, placebo=True):
        calls.append((str(cutoff)[:10], None if start is None else str(start)[:10]))
        tests = []
        for tid in R.PRIMARY["gex"]:
            t = mk(verdict_look if (tid == "G2" and start is None) else ("CANDIDATE" if tid == "G2" else "NO_EFFECT"),
                   0.3 if tid == "G2" else 0.0, 5.0 if tid == "G2" else 0.1)
            t["id"] = tid
            tests.append(t)
        return {"tests": tests, "secondary": []}
    return ev


def run(marker, now_day, rules_now=None, preset=True, twice=False):
    old_rules = C.RULES
    if rules_now:
        C.RULES = rules_now
    try:
        st = tempfile.mkdtemp(prefix="va3_sup_")
        calls = []
        ev = make_ev(calls)
        res = {"gex": {"inventory": {"t0": T0}}}
        if preset:                      # a frozen look of day 120 computed earlier by code with marker `marker`
            saved = C.RULES
            C.RULES = marker if marker is not None else "TMP"
            R.confirmatory(res, make_ev([], "CANDIDATE"), st, P(), T0 + 124 * DAY, secondary=False)
            C.RULES = saved
            path = os.path.join(st, R.FROZEN_NAME)
            d = json.load(open(path))
            lk = d["families"]["gex"]["looks"]["120"]
            if marker is None:
                lk.pop("rules", None)
            json.dump(d, open(path, "w"))
        out = R.confirmatory(res, ev, st, P(), T0 + now_day * DAY, secondary=False)
        if twice:
            out = R.confirmatory(res, ev, st, P(), T0 + now_day * DAY + DAY, secondary=False)
        fz = out["frozen"]["families"]["gex"]
        g2 = fz["tests"]["G2"]
        return {"marker": marker, "rules_now": C.RULES, "now_day": now_day,
                "look_calls": [c for c in calls if c[1] is None], "rep_calls": [c for c in calls if c[1] is not None],
                "superseded": len(fz.get("superseded") or []), "deviations": fz.get("deviations"),
                "look_rules": fz["looks"]["120"].get("rules"), "G2_look_verdict": g2["verdict"],
                "G2_final": g2["final"], "warn": [w for w in out["warnings"] if "A9" in w],
                "status": out["status"]["gex"]}
    finally:
        C.RULES = old_rules


res = {
    "no_marker": run(None, 130),
    "A9r1_label": run("A9r1", 130),
    "A9r2_under_A9r3": run("A9r2", 130, twice=True),
    "A9r3_under_A9r3": run("A9r3", 130),
    "A9r3_under_bump_A9r4": run("A9r3", 130, rules_now="A9r4", twice=True),
    "odd_marker_a9r2_lower": run("a9r2", 130),
    "fresh_pending_day130": run(None, 130, preset=False),
    "fresh_after_rep_day250": run(None, 250, preset=False),
}
json.dump(res, open(os.path.join(HERE, "verify_loggers_amend3_supersede.json"), "w"), indent=1, default=str)
for k, v in res.items():
    print(k, "| look calls", v["look_calls"], "| rep", v["rep_calls"], "| sup", v["superseded"], "| dev", v["deviations"],
          "| look_rules", v["look_rules"], "| G2", v["G2_look_verdict"], v["G2_final"].get("verdict"),
          v["G2_final"].get("look_verdict"), v["G2_final"].get("pending"))
