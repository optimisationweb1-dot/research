#!/usr/bin/env python3
"""loggers_amend3_r2: tables of the G2 null study and power (results/loggers_amend3_r2_g2{null,power}_w*.csv) for
results/loggers_amend3_r2.md and A9.26, and the pre-registered A9.21 fallback-cap decision.
    cd trading && python3 results/loggers_amend3_r2_summary.py   -> results/loggers_amend3_r2_summary.{txt,json}"""
import glob
import json
import math
import os

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
CAL = ("wkend", "usday", "thuexp", "fri24", "usdst")
SLOW = ("mechzg", "mkvlong", "markov")
TREND = ("trend30", "mech7")
VOLR = ("volreg", "mechvol")
GROUPS = (("календарь", CAL), ("медленные / не связаны с ценой", SLOW), ("тренд цены", TREND), ("режим волатильности", VOLR))
POS = ("CONFIRMED_STAT", "CANDIDATE")


def ub95(k, n):
    """Exact one-sided 95% Clopper-Pearson upper bound."""
    if n == 0:
        return float("nan")
    if k >= n:
        return 1.0
    lo, hi = k / n, 1.0
    for _ in range(80):
        mid = (lo + hi) / 2
        # P(X <= k | p = mid)
        cdf = sum(math.comb(n, i) * mid ** i * (1 - mid) ** (n - i) for i in range(k + 1))
        if cdf > 0.05:
            lo = mid
        else:
            hi = mid
    return hi


def load(kind):
    fs = sorted(glob.glob(os.path.join(HERE, f"loggers_amend3_r2_g2{kind}_w*.csv")))
    if not fs:
        return pd.DataFrame()
    d = pd.concat([pd.read_csv(f) for f in fs], ignore_index=True)
    d = d.drop_duplicates(["model", "t0", "plant"], keep="last")
    return d


def cl_se(flag, d):
    """Cluster-robust SE of a share: clusters = 120-day block of the start x coin."""
    blk = ((pd.to_datetime(d["t0"]) - pd.Timestamp("2023-01-01", tz="UTC")).dt.days // 120).astype(str) + d["coin"]
    x = flag.astype(float).to_numpy()
    if len(x) < 2:
        return float("nan")
    m = x.mean()
    g = pd.Series(x - m).groupby(blk.to_numpy()).sum().to_numpy()
    G = len(g)
    return float(math.sqrt(G / max(G - 1, 1) * (g ** 2).sum()) / len(x)) if G > 1 else float("nan")


def share(k, n):
    return f"{k} из {n} ({100 * k / n:.2f}%; ≤ {100 * ub95(k, n):.2f}%)" if n else "—"


def null_tables(d, L):
    out = {}
    L.append(f"NULL: {len(d)} worlds; models {d['model'].value_counts().to_dict()}; errors {int(d['err'].notna().sum())}")
    d = d[d["err"].isna()]
    rows = []
    for name, sub in [(m, d[d.model == m]) for m in d["model"].unique()] + \
            [(f"[{g}]", d[d.model.isin(ms)]) for g, ms in GROUPS] + [("[все]", d)]:
        n = len(sub)
        r = {"model": name, "n": n}
        for v in ("r3", "r4"):
            for day in (120, 180, 240):
                t = sub[f"{v}_d{day}_t"].astype(float)
                lv = sub[f"{v}_d{day}_v"]
                fin = sub[f"{v}_d{day}_final"]
                r[f"{v}_t{day}"] = round(float(t.mean()), 2)
                r[f"{v}_sd{day}"] = round(float(t.std()), 2)
                r[f"{v}_cand{day}"] = int((lv == "CANDIDATE").sum())
                r[f"{v}_cs{day}"] = int((lv == "CONFIRMED_STAT").sum())
                r[f"{v}_fin{day}"] = int((fin == "CONFIRMED_STAT").sum())
                r[f"{v}_fincand{day}"] = int((fin == "CANDIDATE").sum())
                r[f"{v}_out{day}"] = int((fin == "REP_OUT").sum())
                r[f"{v}_ins{day}"] = int((lv == "INSUFFICIENT").sum())
            sd_ = sub[f"{v}_sched_day"]
            r[f"{v}_sched_fin"] = int((sub[f"{v}_sched_final"] == "CONFIRMED_STAT").sum())
            r[f"{v}_sched_out"] = int((sub[f"{v}_sched_final"] == "REP_OUT").sum())
            lk = pd.Series([sub.iloc[i][f"{v}_d{int(dd)}_v"] if pd.notna(dd) else None for i, dd in enumerate(sd_)],
                           index=sub.index)
            r[f"{v}_sched_cs"] = int((lk == "CONFIRMED_STAT").sum())
            r[f"{v}_sched_cand"] = int((lk == "CANDIDATE").sum())
            r[f"{v}_sched_d"] = {int(k): int(c) for k, c in sd_.value_counts().items() if pd.notna(k)}
            r[f"{v}_sched_cs_se"] = cl_se(lk == "CONFIRMED_STAT", sub)
            r[f"{v}_sched_cand_se"] = cl_se(lk == "CANDIDATE", sub)
        r["cal_r2"] = round(float(sub["cal_r2"].astype(float).mean()), 2)
        r["wkend_phi"] = round(float(sub["wkend_phi"].astype(float).mean()), 2)
        r["cal_phi_max"] = round(float(sub["cal_phi_max"].astype(float).mean()), 2)
        rows.append(r)
    t = pd.DataFrame(rows)
    out["by_model"] = rows
    L.append("\n== mean t CONF (sd) at forced looks, r3 -> r4 ==")
    for r in rows:
        L.append(f"{r['model']:<34} n={r['n']:4d} " + " | ".join(
            f"d{day}: {r[f'r3_t{day}']:+.2f} ({r[f'r3_sd{day}']:.2f}) -> {r[f'r4_t{day}']:+.2f} ({r[f'r4_sd{day}']:.2f})"
            for day in (120, 180, 240)) + f" | R2 {r['cal_r2']:.2f} phi_wk {r['wkend_phi']:+.2f} phimax {r['cal_phi_max']:.2f}")
    L.append("\n== forced looks: look CAND / look CS / final CS / final CAND / REP_OUT, r3 -> r4 ==")
    for r in rows:
        L.append(f"{r['model']:<34} " + " | ".join(
            f"d{day}: {r[f'r3_cand{day}']}/{r[f'r3_cs{day}']}/{r[f'r3_fin{day}']}/{r[f'r3_fincand{day}']}/{r[f'r3_out{day}']}"
            f" -> {r[f'r4_cand{day}']}/{r[f'r4_cs{day}']}/{r[f'r4_fin{day}']}/{r[f'r4_fincand{day}']}/{r[f'r4_out{day}']}"
            for day in (120, 180, 240)))
    L.append("\n== scheduled path (first non-INSUFFICIENT of 120/180/240): look CS / CAND / final CS / REP_OUT, r3 -> r4 ==")
    for r in rows:
        L.append(f"{r['model']:<34} look CS {r['r3_sched_cs']} -> {r['r4_sched_cs']}; CAND {r['r3_sched_cand']} -> "
                 f"{r['r4_sched_cand']}; final CS {r['r3_sched_fin']} -> {r['r4_sched_fin']}; out {r['r3_sched_out']} -> "
                 f"{r['r4_sched_out']}; look day r4 {r['r4_sched_d']}")
    allr = rows[-1]
    n = allr["n"]
    L.append("\n== pooled (all models) ==")
    for v in ("r3", "r4"):
        L.append(f"{v}: scheduled look CS {share(allr[f'{v}_sched_cs'], n)} ±{100 * allr[f'{v}_sched_cs_se']:.2f} (cluster); "
                 f"CAND {100 * allr[f'{v}_sched_cand'] / n:.2f}% ±{100 * allr[f'{v}_sched_cand_se']:.2f}; "
                 f"final CS {share(allr[f'{v}_sched_fin'], n)}")
        for day in (120, 180, 240):
            L.append(f"   forced d{day}: look CS {share(allr[f'{v}_cs{day}'], n)}; CAND {100 * allr[f'{v}_cand{day}'] / n:.2f}%; "
                     f"final CS {share(allr[f'{v}_fin{day}'], n)}; REP_OUT {allr[f'{v}_out{day}']}")
    # A9.21 pre-registered switch: r4, forced 180 and 240, pooled
    trig = {}
    for day in (180, 240):
        k = allr[f"r4_fin{day}"]
        rate, ub = k / n, ub95(k, n)
        trig[day] = {"k": k, "n": n, "rate": rate, "ub95": ub, "fires": bool(rate > 0.003 or ub > 0.005)}
    out["trigger"] = trig
    out["cap_on"] = any(x["fires"] for x in trig.values())
    L.append(f"\nA9.21 SWITCH: {trig} -> RV_FALLBACK_CAP = {out['cap_on']}")
    return out


def power_tables(d, L):
    out = []
    if not len(d):
        return out
    d = d[d["err"].isna()]
    L.append(f"\nPOWER: {len(d)} worlds")
    for (m, b), sub in d.groupby(["model", "plant"]):
        r = {"model": m, "b": b, "n": len(sub)}
        for v in ("r3", "r4"):
            lk = pd.Series([sub.iloc[i][f"{v}_d{int(dd)}_v"] if pd.notna(dd) else None
                            for i, dd in enumerate(sub[f"{v}_sched_day"])])
            tt = pd.Series([sub.iloc[i][f"{v}_d{int(dd)}_t"] if pd.notna(dd) else np.nan
                            for i, dd in enumerate(sub[f"{v}_sched_day"])]).astype(float)
            fin = sub[f"{v}_sched_final"]
            r[f"{v}_t"] = round(float(tt.mean()), 2)
            r[f"{v}_cs"] = round(100 * float((lk == "CONFIRMED_STAT").mean()), 1)
            r[f"{v}_pos"] = round(100 * float(lk.isin(POS).mean()), 1)
            r[f"{v}_fin"] = round(100 * float((fin == "CONFIRMED_STAT").mean()), 1)
        f3 = sub["r3_sched_final"] == "CONFIRMED_STAT"
        f4 = sub["r4_sched_final"] == "CONFIRMED_STAT"
        r["only_r4"], r["only_r3"] = int((f4 & ~f3).sum()), int((f3 & ~f4).sum())
        out.append(r)
        L.append(f"{m:<8} b={b:.2f} n={r['n']:3d}: mean t {r['r3_t']:+.2f} -> {r['r4_t']:+.2f}; look >=CAND "
                 f"{r['r3_pos']}% -> {r['r4_pos']}%; look CS {r['r3_cs']}% -> {r['r4_cs']}%; final CS {r['r3_fin']}% -> "
                 f"{r['r4_fin']}%; paired only r4 / only r3: {r['only_r4']} / {r['only_r3']}")
    return out


def main():
    L = []
    res = {}
    d = load("null")
    if len(d):
        res["null"] = null_tables(d, L)
        pos = d[(d.err.isna()) & (d[[f"r4_d{x}_final" for x in (120, 180, 240)]].isin(["CONFIRMED_STAT"]).any(axis=1)
                                  | d[[f"r4_d{x}_v" for x in (120, 180, 240)]].isin(["CONFIRMED_STAT"]).any(axis=1))]
        L.append("\n== r4 worlds with a look CS or a final CS (any forced day) ==")
        for _, w in pos.iterrows():
            L.append(f"{w.model} {w.coin} {w.t0[:10]}: " + "; ".join(
                f"d{x} {w[f'r4_d{x}_v']} t {float(w[f'r4_d{x}_t']):+.2f} rep {w[f'r4_d{x}_rep']} final {w[f'r4_d{x}_final']}"
                for x in (120, 180, 240)))
    p = load("power")
    res["power"] = power_tables(p, L)
    txt = "\n".join(L)
    print(txt)
    with open(os.path.join(HERE, "loggers_amend3_r2_summary.txt"), "w") as f:
        f.write(txt + "\n")
    with open(os.path.join(HERE, "loggers_amend3_r2_summary.json"), "w") as f:
        json.dump(res, f, indent=1, default=lambda o: o.item() if hasattr(o, "item") else str(o))


if __name__ == "__main__":
    main()
