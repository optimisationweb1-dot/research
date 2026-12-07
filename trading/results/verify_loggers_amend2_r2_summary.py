"""Tables of the third verifier's null study (verify_loggers_amend2_r2): rates with Monte-Carlo error and 95% upper
bounds, per test / model / look day, final verdicts after A9.9, family-wise rates.
    cd trading && python3 results/verify_loggers_amend2_r2_summary.py > results/verify_loggers_amend2_r2_summary.txt
"""
import json
import math
import os

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
TESTS = ["G1", "G4", "G2", "G3", "W1", "W2", "L1", "L2"]
FAM = {"G1": "gex", "G4": "gex", "G2": "gex", "G3": "gex", "W1": "hl", "W2": "hl", "L1": "liq", "L2": "liq"}


def cp_ub(k, n, a=0.05):
    """One-sided exact (Clopper-Pearson) upper bound."""
    if n == 0:
        return float("nan")
    if k >= n:
        return 1.0
    lo, hi = k / n, 1.0
    for _ in range(80):
        mid = (lo + hi) / 2
        # P(X <= k | p = mid)
        s = sum(math.comb(n, i) * mid ** i * (1 - mid) ** (n - i) for i in range(k + 1))
        if s > a:
            lo = mid
        else:
            hi = mid
    return hi


def rate(x, cl):
    """share, clustered SE, UB95 = max(Clopper-Pearson, share + 1.645 SE)."""
    x = np.asarray(x, float)
    n, k = len(x), int(x.sum())
    if n == 0:
        return {"k": 0, "n": 0, "p": float("nan"), "se": float("nan"), "ub": float("nan")}
    p = k / n
    g = pd.Series(x - p).groupby(np.asarray(cl)).sum().to_numpy()
    G = len(g)
    se = math.sqrt((g ** 2).sum() * G / max(G - 1, 1)) / n if G > 1 else float("nan")
    ub = max(cp_ub(k, n), p + 1.645 * (se if np.isfinite(se) else 0))
    return {"k": k, "n": n, "p": p, "se": se, "ub": ub}


def fmt(r):
    if not r["n"]:
        return "—"
    return f"{100 * r['p']:.2f}% ± {100 * (r['se'] if np.isfinite(r['se']) else 0):.2f} ({r['k']}/{r['n']}; UB95 {100 * r['ub']:.2f}%)"


def load():
    out = []
    for fam in ("gex", "hl", "liq"):
        for sfx, seed in (("", 1), ("_s2", 2), ("_s3", 3)):
            p = os.path.join(HERE, f"verify_loggers_amend2_r2_null_{fam}{sfx}.csv")
            if os.path.exists(p):
                d = pd.read_csv(p)
                d["seed"] = seed
                out.append(d)
    d = pd.concat(out, ignore_index=True)
    d["errrow"] = d["test"].eq("ERR")
    print("ERR rows:", int(d["errrow"].sum()), d[d["errrow"]][["fam", "model", "t0", "err"]].head(5).to_string())
    d = d[~d["errrow"]]
    t0 = pd.to_datetime(d["t0"], utc=True)
    d["block"] = ((t0 - pd.Timestamp("2023-01-01", tz="UTC")).dt.days // 120).astype(str) + "|" + d["src"].astype(str)
    d["gm"] = d["model"].astype(str).str.split("/").str[0]
    d["lm"] = d["model"].astype(str).str.split("/").str[-1]
    return d


def main():
    d = load()
    res = {"runs": {}, "tests": {}, "models": {}, "fallback": {}, "family": {}}
    L = ["# verify_loggers_amend2_r2 null summary", ""]
    for fam in ("gex", "hl", "liq"):
        x = d[d["fam"] == fam].drop_duplicates(["model", "src", "t0", "seed"])
        res["runs"][fam] = int(len(x))
        L.append(f"runs {fam}: {len(x)}; errors: {int(d[(d['fam'] == fam)]['err'].notna().sum())}; "
                 f"mean secs {x['secs'].mean():.1f}")
    L += ["", "## Scheduled look (day 120, fallback 180/240 by minimum) via run_all.confirmatory, and final after A9.9", "",
          "| test | runs | look day 120/180/240/INS | look CONFIRMED_STAT | look CANDIDATE | final CONFIRMED_STAT | final CANDIDATE | look CONF with rep | replicated |",
          "|---|---|---|---|---|---|---|---|---|"]
    for t in TESTS:
        x = d[d["test"] == t]
        if not len(x):
            continue
        cl = x["block"]
        days = x["look_day"].value_counts().to_dict()
        lc = rate(x["look_v"] == "CONFIRMED_STAT", cl)
        la = rate(x["look_v"] == "CANDIDATE", cl)
        fc = rate(x["final_v"] == "CONFIRMED_STAT", cl)
        fa = rate(x["final_v"] == "CANDIDATE", cl)
        hits = x[x["look_v"].isin(["CONFIRMED_STAT", "CANDIDATE"])]
        rep = hits["rep_v"].notna().sum()
        repl = (hits["final_v"].isin(["CONFIRMED_STAT", "CANDIDATE"])).sum()
        res["tests"][t] = {"look_conf": lc, "look_cand": la, "final_conf": fc, "final_cand": fa,
                           "hits": int(len(hits)), "with_rep": int(rep), "replicated": int(repl),
                           "look_days": {str(k): int(v) for k, v in days.items()},
                           "pending": int(x["pending"].astype(str).eq("True").sum())}
        L.append(f"| {t} | {len(x)} | {days.get(120, 0)}/{days.get(180, 0)}/{days.get(240, 0)}/"
                 f"{int((x['look_v'] == 'INSUFFICIENT').sum())} | {fmt(lc)} | {fmt(la)} | {fmt(fc)} | {fmt(fa)} | "
                 f"{len(hits)} hits, {rep} with rep | {repl} |")
    L += ["", "## Per model (scheduled look)", "",
          "| test | model | runs | mean t | sd t | look CONFIRMED_STAT | look CANDIDATE | final CONFIRMED_STAT | INSUFF |",
          "|---|---|---|---|---|---|---|---|---|"]
    for t in TESTS:
        x = d[d["test"] == t]
        key = "lm" if t in ("G1", "G4") else ("gm" if t in ("G2", "G3") else "model")
        for m, y in x.groupby(key):
            tt = pd.to_numeric(y["look_t"], errors="coerce")
            lc = rate(y["look_v"] == "CONFIRMED_STAT", y["block"])
            la = rate(y["look_v"] == "CANDIDATE", y["block"])
            fc = rate(y["final_v"] == "CONFIRMED_STAT", y["block"])
            res["models"][f"{t}:{m}"] = {"look_conf": lc, "look_cand": la, "final_conf": fc,
                                          "mean_t": float(tt.mean()), "sd_t": float(tt.std())}
            L.append(f"| {t} | {m} | {len(y)} | {tt.mean():+.2f} | {tt.std():.2f} | {fmt(lc)} | {fmt(la)} | {fmt(fc)} | "
                     f"{int((y['look_v'] == 'INSUFFICIENT').sum())} |")
    L += ["", "## Direct fallback looks (as first look) at days 180 / 240, with their own replication (+120 d)", "",
          "| test | day | runs (non-INSUFF) | look CONFIRMED_STAT | look CANDIDATE | final CONFIRMED_STAT |", "|---|---|---|---|---|---|"]
    for t in TESTS:
        x = d[d["test"] == t]
        for day in (180, 240):
            v = x[f"fb{day}_v"].astype(str)
            y = x[(v != "INSUFFICIENT") & (x["seed"] == 1)]
            if not len(y):
                continue
            lc = rate(y[f"fb{day}_v"] == "CONFIRMED_STAT", y["block"])
            la = rate(y[f"fb{day}_v"] == "CANDIDATE", y["block"])
            fc = rate(y[f"fb{day}_final"] == "CONFIRMED_STAT", y["block"])
            res["fallback"][f"{t}:{day}"] = {"look_conf": lc, "look_cand": la, "final_conf": fc}
            L.append(f"| {t} | {day} | {len(y)} | {fmt(lc)} | {fmt(la)} | {fmt(fc)} |")
    # family-wise: within a family from the same runs; across families independent
    L += ["", "## Family-wise (8 primary tests, no effect anywhere)", ""]
    pf = {}
    for kind, col, vals in (("look >= CANDIDATE", "look_v", ("CANDIDATE", "CONFIRMED_STAT")),
                            ("look CONFIRMED_STAT", "look_v", ("CONFIRMED_STAT",)),
                            ("final CONFIRMED_STAT", "final_v", ("CONFIRMED_STAT",)),
                            ("final >= CANDIDATE", "final_v", ("CANDIDATE", "CONFIRMED_STAT"))):
        per = {}
        for fam in ("gex", "hl", "liq"):
            x = d[d["fam"] == fam]
            g = x.groupby(["model", "src", "t0", "seed"])[col].apply(lambda s: s.isin(vals).any())
            per[fam] = float(g.mean()) if len(g) else 0.0
        tot = 1 - np.prod([1 - v for v in per.values()])
        pf[kind] = {"per_family": per, "any_of_8": tot}
        L.append(f"- P(at least one {kind} among 8) = {100 * tot:.2f}% (per family: "
                 + ", ".join(f"{k} {100 * v:.2f}%" for k, v in per.items()) + ")")
    res["family"] = pf
    # signs of false L hits
    for t in ("L1", "L2", "G2", "G3", "W1", "W2", "G1", "G4"):
        x = d[(d["test"] == t) & d["look_v"].isin(["CONFIRMED_STAT", "CANDIDATE"])]
        if len(x):
            L.append(f"- signs of {t} look hits: +{int((x['look_est'] > 0).sum())}/-{int((x['look_est'] < 0).sum())} "
                     f"({', '.join(sorted(set(x['look_v'])))}); models {x['model'].value_counts().to_dict()}")
    hits = d[d["look_v"] == "CONFIRMED_STAT"]
    L += ["", "## All look CONFIRMED_STAT (scheduled look)", ""]
    for _, r in hits.iterrows():
        L.append(f"- {r['test']} {r['model']} {r['src']} {str(r['t0'])[:10]} day {r['look_day']}: t {r['look_t']:+.2f} "
                 f"(crit {r['look_crit']:.2f}, G {r['look_G']}), p {r['look_p']}, floor {r['look_floor']}; "
                 f"replication {r['rep_v']} (est {r['rep_est']}); final {r['final_v']}")
    print("\n".join(L))
    json.dump(res, open(os.path.join(HERE, "verify_loggers_amend2_r2_summary.json"), "w"), indent=1, default=float)


if __name__ == "__main__":
    main()
