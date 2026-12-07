"""How much do the numbers that stay VISIBLE in the A9.12 hiding window tell about the hidden would-be verdict?
Third verifier (verify_loggers_amend2_r2). Own null worlds (lib), REAL evaluate + REAL run_all.hide_before_look.

For each world: the exploratory pass of simulated day 115 (all records < T0 + 115 d, as the daily job sees them), with
the real hiding applied, and the scheduled look of day 120 (cutoff T0 + 120 d). We record the CONF decision t of the
look (the would-be verdict statistic) and the visible proxies on day 115:
  hl : conf.follow.t_day / est  (nested 'follow' dict is not removed by hide_before_look)
  liq: conf.raw.t_day / est     (nested 'raw' dict), desc.sensitivity_all_rows[L].t_day (full sample, all rows)
and, as the reference the hiding is meant to remove, the day-115 CONF t_day before hiding.
    cd trading && OPENBLAS_NUM_THREADS=1 nice -n 15 python3 results/verify_loggers_amend2_r2_leak.py N_HL N_LIQ
"""
import copy
import json
import os
import sys

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import verify_loggers_amend2_r2_lib as V  # noqa: E402
import verify_loggers_amend2_r2_null as N  # noqa: E402

C, R = V.C, V.R
DAY = pd.Timedelta(days=1)


def g(d, *ks):
    for k in ks:
        d = (d or {}).get(k) if isinstance(d, dict) else None
    return d if isinstance(d, (int, float)) and np.isfinite(d) else None


def one(fam, model, src, t0, seed):
    world, alias = N.world_of(fam, model, src, t0, seed)
    V.install(fam, world)
    T0 = pd.Timestamp(V.first_record(fam, world))
    prices = V.AliasPrices({k: (v, 1.0) for k, v in alias.items()}, t0 - 45 * DAY, t0 + (N.LW + 7) * DAY)
    cnt = {}
    ev = V.make_evaluate(fam, prices, "x", cnt)
    look = ev(fam, T0 + 120 * DAY, None)
    exp115 = ev(fam, T0 + 115 * DAY, None, placebo=False)
    raw = copy.deepcopy(exp115)
    conf = {"frozen": {"families": {fam: {"t0": T0.isoformat(), "tests": {}, "looks": {}, "secondary_read": []}}}}
    hidden = R.hide_before_look({fam: exp115}, conf, T0 + 115 * DAY + pd.Timedelta(hours=1), secondary=False)
    out = []
    by_raw = {t["id"]: t for t in raw["tests"]}
    for t in look["tests"]:
        s = V.summ(t)
        h = next(x for x in exp115["tests"] if x["id"] == t["id"])
        row = {"fam": fam, "model": model, "src": src, "t0": t0.isoformat(), "test": t["id"], "look_v": s["v"],
               "look_t": s["t"], "look_est": s["est"], "hidden_flag": bool(h.get("hidden_conf")),
               "hidden_n": (hidden.get(fam) or {}).get("tests"),
               "ref_conf_t115": g(by_raw[t["id"]], "conf", "t_day"),
               "vis_conf_t115": g(h, "conf", "t_day")}
        if fam == "hl":
            row["proxy_t"] = g(h, "conf", "follow", "t_day")
            row["proxy_full_t"] = g(h, "full", "follow", "t_day")
        else:
            row["proxy_t"] = g(h, "conf", "raw", "t_day")
            row["proxy_full_t"] = g(exp115.get("desc"), "sensitivity_all_rows", t["id"], "t_day")
            row["ref_full_t115"] = g(by_raw[t["id"]], "full", "t_day")
        out.append(row)
    return out


def main():
    n_hl, n_liq = int(sys.argv[1]), int(sys.argv[2])
    path = os.path.join(HERE, "verify_loggers_amend2_r2_leak.csv")
    done = set()
    if os.path.exists(path):
        d = pd.read_csv(path)
        done = set(zip(d["fam"], d["model"], d["src"], d["t0"]))
    for fam, n in (("hl", n_hl), ("liq", n_liq)):
        runs = N.plan(fam)
        step = max(len(runs) // max(n, 1), 1)
        for model, src, t0 in runs[::step][:n]:
            if (fam, model, src, t0.isoformat()) in done:
                continue
            try:
                rows = one(fam, model, src, t0, 11)
            except Exception as e:  # noqa: BLE001
                print("ERR", fam, model, src, t0, type(e).__name__, e, flush=True)
                continue
            pd.DataFrame(rows).to_csv(path, mode="a", header=not os.path.exists(path), index=False)
            print(fam, model, src, f"{t0:%Y-%m-%d}", [(r["test"], r["look_t"], r["proxy_t"], r["vis_conf_t115"]) for r in rows],
                  flush=True)
    d = pd.read_csv(path)
    res = {}
    for tid, x in d.groupby("test"):
        x = x.dropna(subset=["look_t"])
        r = {"n": int(len(x)), "hidden_share": float(x["hidden_flag"].mean()),
             "visible_conf_t_nonnull": int(x["vis_conf_t115"].notna().sum())}
        for col in ("ref_conf_t115", "proxy_t", "proxy_full_t", "ref_full_t115"):
            if col in x and x[col].notna().sum() > 5:
                y = x.dropna(subset=[col])
                r[f"corr_look_t__{col}"] = float(np.corrcoef(y["look_t"], y[col])[0, 1])
        res[tid] = r
    json.dump(res, open(os.path.join(HERE, "verify_loggers_amend2_r2_leak.json"), "w"), indent=1)
    print(json.dumps(res, indent=1))


if __name__ == "__main__":
    main()
