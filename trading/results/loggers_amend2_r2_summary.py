#!/usr/bin/env python3
"""Tables of results/loggers_amend2_r2.md from the null / power CSVs of results/loggers_amend2_r2_null.py.

Look-level rates (as the scheduled look decides, before the A9.9 replication) and FINAL rates after A9.9: the look of
a window starting at s is paired with the day-120 window starting at s + look day (same model, same coin triple), which
is its replication window (cutoff, cutoff + 120 d]. Monte-Carlo errors: SE clustered by non-overlapping 120-day blocks
of the window start (x triple for L) - windows overlap, ~12 independent periods in 2023-2026 - and the exact one-sided
95% Clopper-Pearson upper bound; 'UB95' is the larger of the two.

    cd trading && python3 results/loggers_amend2_r2_summary.py   # -> results/loggers_amend2_r2_summary.txt / .json
"""
import json
import math
import os

import numpy as np
import pandas as pd
from scipy import stats

HERE = os.path.dirname(os.path.abspath(__file__))
FAMS = {"w": ("W1", "W2"), "g23": ("G2", "G3"), "g14": ("G1", "G4"), "l": ("L1", "L2")}
ORDER = ["G1", "G4", "G2", "G3", "W1", "W2", "L1", "L2"]
POS = ("CONFIRMED_STAT", "CANDIDATE")


def load(name):
    p = os.path.join(HERE, f"loggers_amend2_r2_{name}.csv")
    if not os.path.exists(p):
        return pd.DataFrame()
    d = pd.read_csv(p, keep_default_na=False, na_values=[""])
    if "triple" not in d:
        d["triple"] = ""
    d["triple"] = d["triple"].fillna("")
    d["t0"] = pd.to_datetime(d["t0"], utc=True)
    return d.drop_duplicates(["model", "t0", "days", "triple", "test"] + (["plant"] if "plant" in d else []), keep="last")


def cp_ub(k, n, a=0.05):
    return 1.0 if k >= n else float(stats.beta.ppf(1 - a, k + 1, n - k)) if n else float("nan")


def rate(flags, blocks):
    """(share, SE clustered by blocks, UB95, k, n)."""
    f = np.asarray(flags, float)
    n, k = len(f), int(f.sum())
    if n == 0:
        return float("nan"), float("nan"), float("nan"), 0, 0
    m = f.mean()
    e = pd.Series(f - m).groupby(np.asarray(blocks)).sum().to_numpy()
    g = len(e)
    se = math.sqrt((e ** 2).sum() * g / max(g - 1, 1)) / n if g > 1 else float("nan")
    ub = max(cp_ub(k, n), m + 1.645 * se if np.isfinite(se) else 0.0)
    return m, se, ub, k, n


def blocks(d):
    b = ((d["t0"] - pd.Timestamp("2023-01-01", tz="UTC")) / pd.Timedelta(days=120)).astype(int).astype(str)
    return (b + "|" + d["triple"]).to_numpy()


def fmt_rate(r, pct=2):
    m, se, ub, k, n = r
    if n == 0:
        return "n/a"
    return f"{100 * m:.{pct}f}% ± {100 * (se if np.isfinite(se) else 0):.{pct}f} ({k}/{n}; UB95 {100 * ub:.{pct}f}%)"


def pair_final(look, rep120):
    """Final verdict of every look window that has its replication window in rep120 (A9.9). Returns look rows with
    columns final (verdict) and has_rep."""
    key = ["model", "triple", "test"]
    r = rep120[key + ["t0", "verdict", "est_conf"]].rename(columns={"verdict": "rv", "est_conf": "rest", "t0": "rt0"})
    lk = look.copy()
    lk["rt0"] = lk["t0"] + pd.to_timedelta(lk["days"].astype(int), unit="D")
    m = lk.merge(r, on=key + ["rt0"], how="left")
    same = np.sign(m["est_conf"].astype(float)) == np.sign(m["rest"].astype(float))
    fin = np.where(~m["verdict"].isin(POS), m["verdict"], "PENDING")
    has = m["rv"].notna().to_numpy()
    conf_ok = (m["verdict"] == "CONFIRMED_STAT") & m["rv"].isin(POS) & same
    cand_ok = (m["verdict"] == "CANDIDATE") & (m["rv"] == "CONFIRMED_STAT") & same
    cand_again = (m["verdict"] == "CANDIDATE") & (m["rv"] == "CANDIDATE") & same
    fin = np.where(m["verdict"].isin(POS) & has, "NO_EFFECT", fin)
    fin = np.where(m["verdict"].isin(POS) & has & (m["rv"] == "INSUFFICIENT"), "INSUFFICIENT", fin)
    fin = np.where(conf_ok | cand_ok, "CONFIRMED_STAT", fin)
    fin = np.where(cand_again, "CANDIDATE", fin)
    m["final"] = fin
    m["has_rep"] = has | ~m["verdict"].isin(POS)
    return m


def null_tables(out, js):
    allrows = []
    for fam, tests in FAMS.items():
        d = load("null_" + fam)
        if len(d):
            allrows.append(d)
    if not allrows:
        out.append("no null data yet")
        return
    d = pd.concat(allrows, ignore_index=True)
    d["t_conf"] = d["t_conf"].astype(float)
    d120 = d[d["days"] == 120]
    out.append("### Нулевые доли по тестам (все модели вместе)\n")
    out.append("| тест | день взгляда | прогонов | CONFIRMED_STAT взгляда | CANDIDATE взгляда | ≥ CANDIDATE в окнах дня 120 "
               "(любой знак: P повтора сверху) | окончательный CONFIRMED_STAT (пары взгляд → повтор) | оценка сверху: "
               "P(CONF взгляда) × P(≥ CAND) |")
    out.append("|---|---|---|---|---|---|---|---|")
    js["null"] = {}
    for test in ORDER:
        for days in (120, 180, 240):
            x = d[(d["test"] == test) & (d["days"] == days)]
            if not len(x):
                continue
            b = blocks(x)
            rc = rate(x["verdict"] == "CONFIRMED_STAT", b)
            rk = rate(x["verdict"] == "CANDIDATE", b)
            rep = d120[d120["test"] == test]
            rp = rate(rep["verdict"].isin(POS), blocks(rep))
            m = pair_final(x, rep)
            mm = m[m["has_rep"]]
            rf = rate(mm["final"] == "CONFIRMED_STAT", blocks(mm))
            prod = rc[0] * rp[0]
            prod_ub = rc[2] * rp[2]
            out.append(f"| {test} | {days} | {len(x)} | {fmt_rate(rc)} | {fmt_rate(rk)} | {fmt_rate(rp, 1)} | "
                       f"{fmt_rate(rf)} | {100 * prod:.3f}% (UB {100 * prod_ub:.3f}%) |")
            js["null"][f"{test}_{days}"] = {"n": len(x), "conf": rc[:4], "cand": rk[:4], "rep_pass": rp[:4],
                                            "final_conf": rf[:5], "prod": prod, "prod_ub": prod_ub}
    out.append("")
    out.append("### По моделям (день 120)\n")
    out.append("| тест | модель | прогонов | CONFIRMED_STAT взгляда | CANDIDATE | mean t | sd t | окончательный CONFIRMED_STAT "
               "(пары) | P(≥ CAND) в окнах этой модели |")
    out.append("|---|---|---|---|---|---|---|---|---|")
    worst = {}
    for test in ORDER:
        for model in sorted(d120[d120["test"] == test]["model"].unique()):
            x = d120[(d120["test"] == test) & (d120["model"] == model)]
            b = blocks(x)
            rc, rk = rate(x["verdict"] == "CONFIRMED_STAT", b), rate(x["verdict"] == "CANDIDATE", b)
            m = pair_final(x, x)
            mm = m[m["has_rep"]]
            rf = rate(mm["final"] == "CONFIRMED_STAT", blocks(mm))
            rp = rate(x["verdict"].isin(POS), b)
            t = x["t_conf"].replace([np.inf, -np.inf], np.nan).dropna()
            out.append(f"| {test} | {model} | {len(x)} | {fmt_rate(rc)} | {fmt_rate(rk)} | {t.mean():+.2f} | {t.std():.2f} | "
                       f"{fmt_rate(rf)} | {100 * rp[0]:.1f}% |")
            w = worst.get(test)
            if w is None or rc[0] > w["conf"]:
                worst[test] = {"model": model, "conf": rc[0], "ub": rc[2], "n": len(x), "final": rf[0],
                               "final_ub": rf[2], "prod": rc[0] * rp[0], "prod_ub": rc[2] * rp[2]}
    js["worst"] = worst
    out.append("")
    # family of 8 at day 120 (independence across tests)
    pc = {t: js["null"][f"{t}_120"]["cand"][0] for t in ORDER if f"{t}_120" in js["null"]}
    pf = {t: js["null"][f"{t}_120"]["conf"][0] for t in ORDER if f"{t}_120" in js["null"]}
    pfin = {t: max(js["null"][f"{t}_120"]["final_conf"][0], js["null"][f"{t}_120"]["prod"]) for t in ORDER
            if f"{t}_120" in js["null"]}
    pfin_ub = {t: js["null"][f"{t}_120"]["final_conf"][2] for t in ORDER if f"{t}_120" in js["null"]}
    fw = {"cand": 1 - np.prod([1 - v for v in pc.values()]), "look_conf": 1 - np.prod([1 - v for v in pf.values()]),
          "look_conf_worst": 1 - np.prod([1 - worst[t]["conf"] for t in worst]),
          "final_conf": 1 - np.prod([1 - v for v in pfin.values()]),
          "final_conf_worst_prod": 1 - np.prod([1 - worst[t]["prod_ub"] for t in worst]),
          "final_conf_ub_sum": float(sum(pfin_ub.values()))}
    js["family"] = fw
    out.append(f"Семейство из 8, взгляд дня 120 (тесты считаются независимыми): P(≥ 1 CANDIDATE взгляда) = "
               f"{100 * fw['cand']:.1f}%; P(≥ 1 CONFIRMED_STAT взгляда) = {100 * fw['look_conf']:.2f}% (все модели), "
               f"{100 * fw['look_conf_worst']:.2f}% (худшая модель каждого теста); P(≥ 1 окончательного CONFIRMED_STAT) "
               f"= {100 * fw['final_conf']:.3f}% (большее из «пар» и произведения), худшие модели (произведение верхних "
               f"границ) {100 * fw['final_conf_worst_prod']:.2f}%; сумма верхних границ окончательных долей по 8 тестам "
               f"{100 * fw['final_conf_ub_sum']:.2f}%.")
    out.append("")
    # signs of L false positives (A9.3 symmetric reading)
    lx = d120[d120["test"].isin(["L1", "L2"]) & d120["verdict"].isin(POS)]
    if len(lx):
        sg = lx.groupby(["test", "verdict"])["est_conf"].apply(lambda s: f"+{int((s > 0).sum())}/-{int((s < 0).sum())}")
        out.append(f"Знаки ложных вердиктов L на дне 120: {sg.to_dict()}")
        out.append("")


def verifier_f9(out, js):
    """A9.9 applied to the second verifier's own null runs (A9 round-1 code: G2 WITHOUT the A9.8 controls), read-only:
    every look window paired with the verifier's day-120 window starting at s + look day."""
    rows = []
    for fam in ("w", "g23", "g14", "l"):
        p = os.path.join(HERE, f"verify_loggers_amend2_null_{fam}.csv")
        if not os.path.exists(p):
            continue
        d = pd.read_csv(p, keep_default_na=False, na_values=[""])
        if "triple" not in d:
            d["triple"] = ""
        d["triple"] = d["triple"].fillna("")
        d["t0"] = pd.to_datetime(d["t0"], utc=True)
        rows.append(d.drop_duplicates(["model", "t0", "days", "triple", "test"], keep="last"))
    if not rows:
        return
    d = pd.concat(rows, ignore_index=True)
    d120 = d[d["days"] == 120]
    out.append("### A9.9 на нулевых прогонах проверяющего (код A9 первого раунда, G2 без контролей A9.8; только чтение)\n")
    out.append("| тест | день взгляда | прогонов | CONFIRMED_STAT взгляда | из них с окном повтора | повторились (≥ CANDIDATE "
               "того же знака) | окончательный CONFIRMED_STAT (все пары) |")
    out.append("|---|---|---|---|---|---|---|")
    js["verifier_f9"] = {}
    for test in ORDER:
        for days in (120, 180, 240):
            x = d[(d["test"] == test) & (d["days"] == days)]
            if not len(x):
                continue
            m = pair_final(x, d120[d120["test"] == test])
            mm = m[m["has_rep"]]
            lc = m[m["verdict"] == "CONFIRMED_STAT"]
            lch = lc[lc["rv"].notna()]
            rep_ok = int((lch["final"] == "CONFIRMED_STAT").sum())
            rf = rate(mm["final"] == "CONFIRMED_STAT", blocks(mm))
            out.append(f"| {test} | {days} | {len(x)} | {len(lc)} | {len(lch)} | {rep_ok} | {fmt_rate(rf)} |")
            js["verifier_f9"][f"{test}_{days}"] = {"n": len(x), "look_conf": len(lc), "with_rep": len(lch),
                                                  "replicated": rep_ok, "final": rf[:5]}
    out.append("")


def power_tables(out, js):
    p = load("power")
    if not len(p):
        out.append("no power data yet")
        return
    p["test"] = p["test"].astype(str)
    out.append("### Мощность: эффект подложен в ЦЕНЫ (дизайн проверяющего), взгляд дня 120 и окончательный вердикт A9.9\n")
    out.append("| тест | эффект | окон | CONFIRMED_STAT взгляда | ≥ CANDIDATE взгляда | окончательный CONFIRMED_STAT "
               "(пары взгляд → повтор с тем же эффектом) | окон с парой | mean t |")
    out.append("|---|---|---|---|---|---|---|---|")
    js["power"] = {}
    for (test, plant), x in p.groupby(["test", "plant"]):
        b = blocks(x)
        rc = rate(x["verdict"] == "CONFIRMED_STAT", b)
        rk = rate(x["verdict"].isin(POS), b)
        m = pair_final(x.assign(days=120), x)
        mm = m[m["verdict"].isin(POS) | True]
        has = mm[mm["rv"].notna()]
        rf = rate(has["final"] == "CONFIRMED_STAT", blocks(has))
        t = x["t_conf"].astype(float).replace([np.inf, -np.inf], np.nan)
        out.append(f"| {test} | {plant:g} | {len(x)} | {100 * rc[0]:.1f}% ± {100 * rc[1]:.1f} | {100 * rk[0]:.1f}% | "
                   f"{100 * rf[0]:.1f}% ± {100 * (rf[1] if np.isfinite(rf[1]) else 0):.1f} | {rf[4]} | {t.mean():+.2f} |")
        js["power"][f"{test}_{plant:g}"] = {"n": len(x), "conf": rc[0], "cand_or_conf": rk[0], "final": rf[0],
                                           "final_n": rf[4]}
    out.append("")


def main():
    out, js = [], {}
    out.append("# loggers_amend2_r2: нулевые доли и мощность (сгенерировано results/loggers_amend2_r2_summary.py)\n")
    null_tables(out, js)
    verifier_f9(out, js)
    power_tables(out, js)
    txt = "\n".join(out) + "\n"
    with open(os.path.join(HERE, "loggers_amend2_r2_summary.txt"), "w") as f:
        f.write(txt)
    with open(os.path.join(HERE, "loggers_amend2_r2_summary.json"), "w") as f:
        json.dump(js, f, indent=1, default=float)
    print(txt)


if __name__ == "__main__":
    main()
