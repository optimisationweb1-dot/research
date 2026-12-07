#!/usr/bin/env python3
"""Verifier: aggregate the null / power / pipeline CSVs into the tables of verify_loggers_amend.md.
Monte-Carlo errors: runs that share a window start (same prices, different noise seeds) are one cluster.
Also evaluates the proposed fix F1 (small-sample critical values): CONFIRMED needs |t| >= t_{G-1}(0.9985),
CANDIDATE |t| >= t_{G-1}(0.975), G = number of clusters of the decision t (weeks if t_week was used, else days).
    cd trading && python3 results/verify_loggers_amend_summary.py > results/verify_loggers_amend_summary.txt
"""
import math
import os

import numpy as np
import pandas as pd
from scipy import stats

H = os.path.dirname(os.path.abspath(__file__))


def rate(ind, groups):
    ind = np.asarray(ind, float)
    p = ind.mean() if len(ind) else float("nan")
    g = pd.Series(ind - p).groupby(np.asarray(groups)).sum().to_numpy()
    G = len(g)
    se = math.sqrt((g ** 2).sum() * G / max(G - 1, 1)) / len(ind) if G > 1 else float("nan")
    k = int(ind.sum())
    # exact one-sided 95% upper bound (Clopper-Pearson) for zero / few hits, treating runs as independent
    ub = stats.beta.ppf(0.95, k + 1, len(ind) - k) if len(ind) else float("nan")
    return p, se, k, ub


def fmt(p, se, k, n, ub=None):
    s = f"{100 * p:.2f}% ± {100 * se:.2f} ({k}/{n})"
    if ub is not None and k <= 3:
        s += f" [95% верх. {100 * ub:.2f}%]"
    return s


def crit(G, q):
    G = np.asarray(G, float)
    out = np.full(len(G), np.nan)
    ok = np.isfinite(G) & (G >= 3)
    out[ok] = stats.t.ppf(q, G[ok] - 1)
    return out


def table(d, keys, label):
    print(f"\n### {label}")
    print("| " + " | ".join(keys) + " | runs | окон | CONFIRMED_STAT | ≥ CANDIDATE | |t|≥3 | p≤0,003 | sd t | ср. t | CONF с F1 | ≥CAND с F1 |")
    print("|" + "---|" * (len(keys) + 10))
    for k, g in d.groupby(keys):
        k = k if isinstance(k, tuple) else (k,)
        n = len(g)
        grp = g["t0"]
        conf = g["verdict"] == "CONFIRMED_STAT"
        cand = g["verdict"].isin(["CONFIRMED_STAT", "CANDIDATE"])
        t = g["t_conf"].astype(float)
        G = np.where(g["which"] == "week", g["n_weeks"].astype(float), g.get("n_days", pd.Series(48.0, index=g.index)).fillna(48).astype(float))
        f_conf = conf & (t.abs().to_numpy() >= crit(G, 1 - 0.0015))
        f_cand = cand & (t.abs().to_numpy() >= crit(G, 0.975))
        a = rate(conf, grp)
        b = rate(cand, grp)
        c = rate(t.abs() >= 3, grp)
        e = rate(g["p_conf"].astype(float) <= 0.003, grp)
        f1 = rate(f_conf, grp)
        f2 = rate(f_cand, grp)
        print("| " + " | ".join(str(x) for x in k) + f" | {n} | {grp.nunique()} | {fmt(*a[:3], n, a[3])} | {fmt(*b[:3], n)} | "
              f"{100 * c[0]:.1f}% | {100 * e[0]:.1f}% | {t.std():.2f} | {t.mean():+.2f} | {fmt(*f1[:3], n, f1[3])} | {fmt(*f2[:3], n)} |")


def main():
    pd.set_option("display.width", 200)
    p = os.path.join(H, "verify_loggers_amend_liqnull.csv")
    if os.path.exists(p):
        d = pd.read_csv(p)
        d["n_days"] = 48.0
        d["t0"] = d["triple"] + d["t0"]
        table(d, ["matcher", "model", "test"], "L1/L2: механические ликвидации на реальных ценах (взгляд дня 120)")
        a = d[(d["matcher"] == "A4") & (d["verdict"] != "NO_EFFECT")]
        print("\nL hits by sign of delta (CONF):", a.groupby(["model", "test", "verdict"]).apply(
            lambda x: f"neg {int((x.est_conf < 0).sum())} / pos {int((x.est_conf > 0).sum())}", include_groups=False).to_dict())
        print("L matched share mean:", d.groupby(["matcher", "model"])["matched"].mean().round(3).to_dict())
        print("L share decided with t_week:", d.groupby(["matcher"])["which"].apply(lambda x: (x == "week").mean()).round(3).to_dict())
    p = os.path.join(H, "verify_loggers_amend_gwnull.csv")
    if os.path.exists(p):
        d = pd.read_csv(p)
        table(d, ["kind", "model", "test"], "G1–G4, W1–W2: нулевые сигналы на реальных ценах (взгляд дня 120)")
        print("\nshare decided with t_week:", d.groupby(["kind", "test"])["which"].apply(lambda x: (x == "week").mean()).round(3).to_dict())
        ins = d.groupby(["kind", "model", "test"])["verdict"].apply(lambda x: (x == "INSUFFICIENT").mean()).round(3).to_dict()
        print("share INSUFFICIENT:", ins)
    p = os.path.join(H, "verify_loggers_amend_power.csv")
    if os.path.exists(p):
        d = pd.read_csv(p)
        print("\n### Мощность (свой подложенный эффект, реальные цены, взгляд дня 120)")
        print("| тест | эффект | наборов | CONFIRMED_STAT | ≥ CANDIDATE | средняя оценка CONF | средний t |")
        print("|---|---|---|---|---|---|---|")
        for (t, e), g in d.groupby(["test", "effect"]):
            n = len(g)
            c = (g["verdict"] == "CONFIRMED_STAT").sum()
            cc = g["verdict"].isin(["CONFIRMED_STAT", "CANDIDATE"]).sum()
            print(f"| {t} | {e} | {n} | {c}/{n} ({100 * c / n:.0f}%) | {cc}/{n} ({100 * cc / n:.0f}%) | "
                  f"{g['est_conf'].mean():+.5f} | {g['t_conf'].mean():+.2f} |")
    p = os.path.join(H, "verify_loggers_amend_pipeline.csv")
    if os.path.exists(p):
        d = pd.read_csv(p)
        d = d[d["id"].notna() & (d["id"] != "")]
        prim = d[d["primary"].astype(str) == "True"]
        n_ds = d["seed"].nunique()
        print(f"\n### Сквозной прогон run_all (наборов: {n_ds})")
        print("| тест | вердикты | взгляд |")
        print("|---|---|---|")
        for tid, g in prim.groupby("id"):
            print(f"| {tid} | {g['verdict'].value_counts().to_dict()} | {g['look_day'].value_counts().to_dict()} |")
        per = prim.groupby("seed")["verdict"]
        anyc = per.apply(lambda x: (x == "CONFIRMED_STAT").any())
        anyk = per.apply(lambda x: x.isin(["CONFIRMED_STAT", "CANDIDATE"]).any())
        alls = d.groupby("seed")["verdict"]
        print(f"family-wise (8 primary): any CONFIRMED {anyc.sum()}/{n_ds}; any >=CANDIDATE {anyk.sum()}/{n_ds} "
              f"({100 * anyk.mean():.0f}% ± {100 * math.sqrt(anyk.mean() * (1 - anyk.mean()) / n_ds):.0f})")
        print(f"with secondaries read at the looks: any CONFIRMED {alls.apply(lambda x: (x == 'CONFIRMED_STAT').any()).sum()}/{n_ds}; "
              f"any >=CANDIDATE {alls.apply(lambda x: x.isin(['CONFIRMED_STAT', 'CANDIDATE']).any()).sum()}/{n_ds}")
        rv = d["rep_verdict"].astype(str)
        rep = d[~rv.isin(["", "nan"])]
        print("replications computed:", len(rep), rep["rep_verdict"].value_counts().to_dict())
        print("secondary reads per family per dataset:", d[d["primary"].astype(str) == "False"].groupby(["seed", "family"]).size().describe().round(2).to_dict())


if __name__ == "__main__":
    main()
