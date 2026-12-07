"""Forward test, steps 1-2: re-run every frozen registry config on the re-downloaded history
(2023-01 .. 2026-12-05), check that the September IS/OOS numbers are reproduced, and record the
forward (entries >= 2026-09-01) result at base and harsh costs.

    python3 -m strategies.forward_run --workers 2            # everything (resumable)
    python3 -m strategies.forward_run --only P               # primaries/secondaries first
    python3 -m strategies.forward_run --collect              # only rebuild results/forward_results.json

Each job = (config, universe, metrics variant) runs in a FRESH python process that imports only
the config's own strategy module (see strategies/forward_common.py for why). Trades go to
trading/data/forward/trades/ (gitignored), per-job summaries to trading/data/forward/summaries/.
Requires results/forward_registry.json and research/forward_prereg.md (pre-registration) to exist.
"""
import argparse
import json
import os
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor

import numpy as np
import pandas as pd

from strategies.forward_common import (FWD_START, HERE, IS_END, RESULTS, ROOT, UNIVERSES, funding_R, run_config,
                                       save_trades, stats, truncated_oos_R, use_variant)

SUM_DIR = os.path.join(ROOT, "forward", "summaries")
FUND_CUT = pd.Timestamp("2026-12-01", tz="UTC")       # funding archive ends 2026-11-30
REG = os.path.join(RESULTS, "forward_registry.json")
PREREG = os.path.join(HERE, "research", "forward_prereg.md")


def job_name(j):
    return f"{j['id']}__{j['universe']}__{j['variant']}"


def jobs_from_registry():
    reg = json.load(open(REG))
    jobs = []
    for c in reg["configs"]:
        for v in c["variants"]:
            jobs.append({"id": c["id"], "module": c["module"], "fn": c["fn"], "tf": c["tf"], "params": c["params"],
                         "load": c["load"], "universe": "main", "variant": v, "funding_signal": c["funding_signal"],
                         "prio": 0 if c["role"] else 1})
        if c["id"] in reg["holdout_runs"]:
            for v in c["variants"]:
                jobs.append({"id": c["id"], "module": c["module"], "fn": c["fn"], "tf": c["tf"], "params": c["params"],
                             "load": c["load"], "universe": "holdout", "variant": v,
                             "funding_signal": c["funding_signal"], "prio": 0})
    for x in reg["extra_configs"]:
        for u in x["universes"]:
            jobs.append({"id": x["id"], "module": x["module"], "fn": x["fn"], "tf": x["tf"], "params": x["params"],
                         "load": x["load"], "universe": u, "variant": "raw", "funding_signal": False, "prio": 0})
    order = {"1d": 0, "4h": 1, "1h": 2, "15m": 3, "5m": 4}
    jobs.sort(key=lambda j: (j["prio"], order[j["tf"]]))
    return jobs, reg


def engine_style(R):
    """n / avg_R / naive t rounded like bt.engine.summarize (for the reproduction check)."""
    R = np.asarray(R, float)
    if len(R) == 0:
        return {"n": 0}
    sd = R.std(ddof=1) if len(R) > 1 else float("nan")
    return {"n": int(len(R)), "avg_R": round(float(R.mean()), 3),
            "t_stat": round(float(R.mean() / sd * np.sqrt(len(R))), 2) if sd and sd > 0 else None,
            "sum_R": round(float(R.sum()), 1)}


def summarize_job(j, trs):
    out = {"job": job_name(j), **{k: j[k] for k in ("id", "universe", "variant", "funding_signal")}}
    for cost, tr in trs.items():
        if len(tr) == 0:
            out[cost] = {"IS": {"n": 0}, "OOS": {"n": 0}, "FWD": {"n": 0}}
            continue
        te = tr["t_entry"]
        fwd = tr[te >= FWD_START]
        if j["funding_signal"]:
            fwd = fwd[fwd["t_entry"] < FUND_CUT]
        oos = tr[(te >= IS_END) & (te < FWD_START)]
        R_tr, n_str = truncated_oos_R(tr, cost)
        d = {"IS": stats(tr[te < IS_END]), "OOS": stats(oos), "FWD": stats(fwd),
             "FWD_no_end": stats(fwd[fwd["reason"] != "end"]), "FWD_n_end": int((fwd["reason"] == "end").sum()),
             "FWD_to_1130": stats(fwd[fwd["t_entry"] < FUND_CUT]),
             "POOLED_OOS_FWD": stats(pd.concat([oos, fwd])),
             "IS_engine": engine_style(tr[te < IS_END]["R"]),
             "OOS_as_of_sept": {**engine_style(R_tr), "n_straddling": n_str},
             "FWD_long": stats(fwd[fwd["dir"] > 0]), "FWD_short": stats(fwd[fwd["dir"] < 0]),
             "last_exit": str(tr["t_exit"].max())}
        out[cost] = d
    return out


def run_job(j):
    use_variant(j["variant"])
    t0 = time.time()
    trs = run_config(j["module"], j["fn"], j["tf"], j["params"], j["load"], UNIVERSES[j["universe"]])
    for cost, tr in trs.items():
        save_trades(tr, f"{job_name(j)}__{cost}")
    s = summarize_job(j, trs)
    s["seconds"] = round(time.time() - t0, 1)
    os.makedirs(SUM_DIR, exist_ok=True)
    with open(os.path.join(SUM_DIR, job_name(j) + ".json"), "w") as f:
        json.dump(s, f)
    return s


def _spawn(j):
    path = os.path.join(SUM_DIR, job_name(j) + ".json")
    if os.path.exists(path):
        return job_name(j), "cached", 0
    t0 = time.time()
    p = subprocess.run([sys.executable, "-m", "strategies.forward_run", "--job", json.dumps(j)],
                       cwd=HERE, capture_output=True, text=True)
    ok = p.returncode == 0 and os.path.exists(path)
    if not ok:
        with open(os.path.join(SUM_DIR, job_name(j) + ".err"), "w") as f:
            f.write(p.stdout[-3000:] + "\n" + p.stderr[-6000:])
    return job_name(j), "ok" if ok else "FAILED", round(time.time() - t0, 1)


def collect(jobs, reg):
    """results/forward_results.json: prior numbers + new IS/OOS/FWD per config, reproduction flags."""
    by = {c["id"]: c for c in reg["configs"]}
    xby = {x["id"]: x for x in reg["extra_configs"]}
    rows, missing = [], []
    for j in jobs:
        path = os.path.join(SUM_DIR, job_name(j) + ".json")
        if not os.path.exists(path):
            missing.append(job_name(j))
            continue
        s = json.load(open(path))
        c = by.get(j["id"])
        row = {"job": s["job"], "id": j["id"], "universe": j["universe"], "variant": j["variant"],
               "module": j["module"], "fn": j["fn"], "tf": j["tf"], "params": j["params"], "load": j["load"],
               "funding_signal": j["funding_signal"], "seconds": s.get("seconds")}
        if c:
            row.update({"family": c["family"], "formal_class": c["formal_class"], "family_verdict": c["family_verdict"],
                        "role": c["role"]})
            if j["universe"] == "main":
                row["prior_IS"], row["prior_OOS"] = c["prior_IS"], c["prior_OOS"]
                row["prior_OOS_harsh_avg_R"] = c["prior_OOS_harsh_avg_R"]
        else:
            row.update({"family": "trend_momentum", "formal_class": None, "family_verdict": "WEAK", "role": ["extra"],
                        "prior_OOS_grid": xby[j["id"]]["prior_OOS"] if j["universe"] == "main" else None})
        for cost in ("base", "harsh"):
            row[cost] = s[cost]
        if c and j["universe"] == "main" and s["base"].get("IS", {}).get("n") is not None:
            b = s["base"]
            pi, po = c["prior_IS"], c["prior_OOS"]
            ni, no = b.get("IS_engine", {"n": 0}), b.get("OOS_as_of_sept", {"n": 0})
            d_is = None if ni.get("avg_R") is None or pi.get("avg_R") is None else round(ni["avg_R"] - pi["avg_R"], 3)
            d_oos = None if no.get("avg_R") is None or po.get("avg_R") is None else round(no["avg_R"] - po["avg_R"], 3)
            row["repro"] = {"IS_n_new": ni.get("n"), "IS_n_old": pi.get("n"), "IS_avgR_new": ni.get("avg_R"),
                            "IS_avgR_old": pi.get("avg_R"), "OOS_n_new": no.get("n"), "OOS_n_old": po.get("n"),
                            "OOS_avgR_new": no.get("avg_R"), "OOS_avgR_old": po.get("avg_R"),
                            "d_IS_avgR": d_is, "d_OOS_avgR": d_oos,
                            "exact": bool(ni.get("n") == pi.get("n") and no.get("n") == po.get("n")
                                          and (d_is is None or abs(d_is) <= 0.001)
                                          and (d_oos is None or abs(d_oos) <= 0.001))}
        rows.append(row)
    out = {"created": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
           "note": "IS < 2025-01-01 <= OOS < 2026-09-01 <= FWD (entries). Stats: strategies.forward_common.stats "
                   "(t_day / t_week = clustered by entry day / week). OOS_as_of_sept = OOS with trades open at "
                   "2026-08-31 marked at the last August close, i.e. what the September run saw. FWD of "
                   "funding_signal configs = entries to 2026-11-30. Variant harm = metrics stamps harmonized to the "
                   "September cache convention; raw = archive as re-downloaded.",
           "n_jobs": len(rows), "missing_jobs": missing, "rows": rows}
    path = os.path.join(RESULTS, "forward_results.json")
    with open(path, "w") as f:
        json.dump(out, f, separators=(",", ":"))
    print("wrote", path, "rows", len(rows), "missing", len(missing), "size", os.path.getsize(path))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--job", default=None)
    ap.add_argument("--workers", type=int, default=2)
    ap.add_argument("--only", default=None, help="P = only prio-0 jobs (primaries, secondaries, controls, holdout)")
    ap.add_argument("--collect", action="store_true")
    a = ap.parse_args()
    if a.job:
        s = run_job(json.loads(a.job))
        print(json.dumps({"job": s["job"], "seconds": s["seconds"]}))
        return 0
    if not (os.path.exists(REG) and os.path.exists(PREREG)):
        sys.exit("pre-registration files are missing - write them before any forward run")
    jobs, reg = jobs_from_registry()
    if a.only == "P":
        jobs = [j for j in jobs if j["prio"] == 0]
    if not a.collect:
        os.makedirs(SUM_DIR, exist_ok=True)
        with ThreadPoolExecutor(a.workers) as ex:
            for name, status, sec in ex.map(_spawn, jobs):
                print(name, status, sec, flush=True)
    collect(jobs, reg)
    return 0


if __name__ == "__main__":
    sys.exit(main())
