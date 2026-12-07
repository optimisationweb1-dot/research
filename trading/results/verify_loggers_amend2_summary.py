#!/usr/bin/env python3
"""Tables of the second verifier of A9 (verify_loggers_amend2.md). Reads the resumable CSVs; prints markdown.
    cd trading && python3 results/verify_loggers_amend2_summary.py > results/verify_loggers_amend2_summary.txt
Monte-Carlo errors: (a) exact binomial (Clopper-Pearson) 95% upper bound; (b) cluster-robust SE with clusters =
non-overlapping 120-day blocks of the window start (overlapping windows share prices) - upper = rate + 1.645 SE
(one-sided 95%). The reported 'UB95' is the larger of the two."""
import json
import math
import os
import sys

import numpy as np
import pandas as pd
from scipy import stats

HERE = os.path.dirname(os.path.abspath(__file__))
FIRST = pd.Timestamp("2023-01-01", tz="UTC")


def cp_upper(k, n, a=0.05):
    return 1.0 if n == 0 else (1.0 if k == n else float(stats.beta.ppf(1 - a, k + 1, n - k)))


def cl_se(x, cl):
    x = np.asarray(x, float)
    n = len(x)
    if n < 2:
        return float("nan")
    e = pd.Series(x - x.mean()).groupby(np.asarray(cl)).sum().to_numpy()
    g = len(e)
    return math.sqrt((e ** 2).sum() * g / max(g - 1, 1)) / n if g > 1 else float("nan")


def rate_cell(hit, cl):
    hit = np.asarray(hit, float)
    n, k = len(hit), int(hit.sum())
    if n == 0:
        return "-", float("nan"), float("nan")
    r = k / n
    se = cl_se(hit, cl) if k else 0.0
    ub = max(cp_upper(k, n), r + 1.645 * (se if np.isfinite(se) else 0.0))
    return f"{100 * r:.2f}% ({k}/{n}; UB95 {100 * ub:.2f}%)", r, ub


def load(fam):
    p = os.path.join(HERE, f"verify_loggers_amend2_null_{fam}.csv")
    if not os.path.exists(p):
        return pd.DataFrame()
    d = pd.read_csv(p)
    d["block"] = ((pd.to_datetime(d["t0"], utc=True) - FIRST) / pd.Timedelta(days=120)).astype(int)
    if "triple" in d:
        d["block"] = d["block"].astype(str) + d["triple"]
    return d


def per_model(d, title):
    print(f"\n#### {title}\n")
    print("| тест | модель | дни взгляда | прогонов | CONFIRMED_STAT | CANDIDATE | INSUFF | mean t | sd t | P(|t|≥крит) | p≤0,05* |")
    print("|---|---|---|---|---|---|---|---|---|---|---|")
    out = []
    for (test, model, days), g in d.groupby(["test", "model", "days"]):
        cf, r1, u1 = rate_cell(g["verdict"] == "CONFIRMED_STAT", g["block"])
        ca, r2, u2 = rate_cell(g["verdict"] == "CANDIDATE", g["block"])
        ok = g["verdict"] != "INSUFFICIENT"
        t = g.loc[ok, "t_conf"]
        over = (g.loc[ok, "t_conf"].abs() >= g.loc[ok, "t_crit"]).mean() if ok.any() else float("nan")
        if "calib" in g:
            pc = g[(g["calib"] == True) & ok]["p_conf"]  # noqa: E712
            pp = f"{100 * (pc <= 0.05).mean():.1f}% (n={len(pc)})" if len(pc) else "-"
        else:
            pc = g.loc[ok, "p_conf"]
            pp = f"{100 * (pc <= 0.05).mean():.1f}%" if len(pc) else "-"
        print(f"| {test} | {model} | {days} | {len(g)} | {cf} | {ca} | {100 * (~ok).mean():.0f}% | {t.mean():+.2f} | "
              f"{t.std():.2f} | {100 * over:.2f}% | {pp} |")
        out.append({"test": test, "model": model, "days": days, "n": len(g), "conf": r1, "conf_ub": u1, "cand": r2,
                    "cand_ub": u2})
    return pd.DataFrame(out)


def pooled(d):
    out = []
    for (test, days), g in d.groupby(["test", "days"]):
        _c, r1, u1 = rate_cell(g["verdict"] == "CONFIRMED_STAT", g["block"].astype(str) + g["model"])
        _c, r2, u2 = rate_cell(g["verdict"] == "CANDIDATE", g["block"].astype(str) + g["model"])
        out.append({"test": test, "days": days, "n": len(g), "conf": r1, "conf_ub": u1, "cand": r2, "cand_ub": u2})
    return pd.DataFrame(out)


def g2_controls():
    p = os.path.join(HERE, "verify_loggers_amend2_g2fix.csv")
    if not os.path.exists(p):
        return
    d = pd.read_csv(p)
    d["block"] = ((pd.to_datetime(d["t0"], utc=True) - FIRST) / pd.Timedelta(days=120)).astype(int)
    print("\n#### G2/G3: варианты исправления (F8 — ценовые контроли, BLK — кластеры по 3 дня) и мощность (plant*)\n")
    print("| тест | модель | спецификация | прогонов | CONFIRMED_STAT | CANDIDATE | mean t | sd t |")
    print("|---|---|---|---|---|---|---|---|")
    for (test, model, spec), g in d.groupby(["test", "model", "spec"]):
        cf, *_ = rate_cell(g["verdict"] == "CONFIRMED_STAT", g["block"])
        ca, *_ = rate_cell(g["verdict"] == "CANDIDATE", g["block"])
        ok = g["verdict"] != "INSUFFICIENT"
        print(f"| {test} | {model} | {spec} | {len(g)} | {cf} | {ca} | {g.loc[ok, 't_conf'].mean():+.2f} | {g.loc[ok, 't_conf'].std():.2f} |")


def power():
    p = os.path.join(HERE, "verify_loggers_amend2_power.csv")
    if not os.path.exists(p):
        return
    d = pd.read_csv(p)
    print("\n#### Мощность на взгляде дня 120 (эффект подложен в цены)\n")
    print("| тест | эффект | окон | CONFIRMED_STAT | ≥ CANDIDATE | INSUFF | mean t |")
    print("|---|---|---|---|---|---|---|")
    for (test, pl), g in d.groupby(["test", "plant"]):
        ok = g["verdict"] != "INSUFFICIENT"
        print(f"| {test} | {pl:g} | {len(g)} | {100 * (g['verdict'] == 'CONFIRMED_STAT').mean():.1f}% | "
              f"{100 * g['verdict'].isin(['CONFIRMED_STAT', 'CANDIDATE']).mean():.1f}% | {100 * (~ok).mean():.0f}% | "
              f"{g.loc[ok, 't_conf'].mean():+.2f} |")


def e2e():
    p = os.path.join(HERE, "verify_loggers_amend2_e2e.csv")
    if not os.path.exists(p):
        return
    d = pd.read_csv(p)
    d = d[d["primary"] == True]  # noqa: E712
    print("\n#### Сквозной run_all (замороженные вердикты первичных тестов)\n")
    print("| вариант | наборов | тест | CONFIRMED | CANDIDATE | NO_EFFECT | INSUFFICIENT (окончат.) | взгляд: день → тестов |")
    print("|---|---|---|---|---|---|---|---|")
    for sp, g0 in d.groupby("sparse"):
        nds = g0["seed"].nunique()
        for tid, g in g0.groupby("id"):
            vc = g["verdict"].value_counts()
            lk = ", ".join(f"{int(k)}→{v}" for k, v in g["look_day"].value_counts().sort_index().items())
            print(f"| {'пропуски' if sp else 'полный'} | {nds} | {tid} | {vc.get('CONFIRMED_STAT', 0)} | "
                  f"{vc.get('CANDIDATE', 0)} | {vc.get('NO_EFFECT', 0)} | {vc.get('INSUFFICIENT', 0)} | {lk} |")
    fam = d.groupby("seed")["verdict"].agg(lambda v: (v == "CANDIDATE").any())
    famc = d.groupby("seed")["verdict"].agg(lambda v: (v == "CONFIRMED_STAT").any())
    print(f"\nНаборов с ≥ 1 CANDIDATE среди первичных: {int(fam.sum())} из {len(fam)}; с ≥ 1 CONFIRMED_STAT: "
          f"{int(famc.sum())} из {len(famc)}. Хешей в каждом взгляде: {sorted(d['hashes'].dropna().unique().tolist())}")


def daily(suffix=""):
    p = os.path.join(HERE, f"verify_loggers_amend2_daily{suffix}.jsonl")
    if not os.path.exists(p):
        return
    recs = [json.loads(x) for x in open(p)]
    recs.sort(key=lambda r: r["day"])
    print(f"\n#### Ежедневный прогон (replay{suffix})\n")
    print(f"дней: {len(recs)} (с {recs[0]['day']} по {recs[-1]['day']}); средняя длительность "
          f"{np.mean([r['sec'] for r in recs]):.0f} с, максимум {max(r['sec'] for r in recs):.0f} с")
    first_look = {}
    for r in recs:
        for f, lk in r["looks"].items():
            if lk and f not in first_look:
                first_look[f] = r["day"]
    print("первый день с записанным взглядом по папкам:", first_look)
    before = [r for r in recs if r["day"] < min(first_look.values() or [999])]
    print("строк таблиц с CONFIRMED_STAT/CANDIDATE в отчёте до первого взгляда:",
          sum(r["verdict_rows_in_report"] for r in before), "; после:",
          [(r["day"], r["verdict_rows_in_report"]) for r in recs if r["day"] >= min(first_look.values() or [999])][:6])
    print("слова вердикта вне раздела 2 (все дни):", sum(len(r["verdict_like_outside_sec2"]) for r in recs),
          [(r["day"], r["verdict_like_outside_sec2"]) for r in recs if r["verdict_like_outside_sec2"]][:3])
    print("плохие поля разведки в JSON (verdict ≠ EXPLORATORY/INSUFFICIENT, attribution, why):",
          sum(len(r["json_bad_fields"]) for r in recs), [(r["day"], r["json_bad_fields"]) for r in recs if r["json_bad_fields"]][:3])
    print("строки-вердикты в разведочном JSON:", sum(len(r["json_verdict_strings"]) for r in recs),
          [(r["day"], r["json_verdict_strings"]) for r in recs if r["json_verdict_strings"]][:3])
    ch = [r["day"] for r in recs if r["frozen_changed"]]
    cr = [r["day"] for r in recs if r["frozen_created"]]
    print("файл заморозки создан в день:", cr, "; изменялся в дни:", ch)
    last = recs[-1]
    print("замороженные вердикты на последний день:", last["frozen"])


def main():
    allp = []
    for fam, title in (("w", "W1/W2 (киты)"), ("g23", "G2/G3 (режим гаммы)"), ("g14", "G1/G4 (уровни)"),
                       ("l", "L1/L2 (ликвидации)")):
        d = load(fam)
        if not len(d):
            continue
        per_model(d, title)
        allp.append(pooled(d))
        if fam == "l":
            k = d[d["verdict"].isin(["CONFIRMED_STAT", "CANDIDATE"])]
            print("\nЗнак ложных вердиктов L:", k.groupby(["test", "verdict"])["est_conf"].agg(
                lambda s: f"+{int((s > 0).sum())}/-{int((s < 0).sum())}").to_dict())
            print("L: доля прогонов с расчётом плацебо:", f"{100 * d['placebo'].mean():.1f}%")
    if allp:
        P = pd.concat(allp)
        print("\n#### Сводка по тестам (все нулевые модели вместе) и худшая модель\n")
        print("| тест | дни | прогонов | CONFIRMED (все модели) | UB95 | CANDIDATE | худшая модель: CONFIRMED / UB95 |")
        print("|---|---|---|---|---|---|---|")
        worst = {}
        for fam in ("w", "g23", "g14", "l"):
            d = load(fam)
            if not len(d):
                continue
            for (test, days), g in d.groupby(["test", "days"]):
                best = None
                for model, gm in g.groupby("model"):
                    _c, r, u = rate_cell(gm["verdict"] == "CONFIRMED_STAT", gm["block"])
                    if best is None or (r, u) > (best[1], best[2]):
                        best = (model, r, u, len(gm))
                worst[(test, days)] = best
        for _, r in P.sort_values(["days", "test"]).iterrows():
            w = worst[(r["test"], r["days"])]
            print(f"| {r['test']} | {r['days']} | {r['n']} | {100 * r['conf']:.2f}% | {100 * r['conf_ub']:.2f}% | "
                  f"{100 * r['cand']:.2f}% | {w[0]}: {100 * w[1]:.2f}% / {100 * w[2]:.2f}% (n={w[3]}) |")
        for days, g in P.groupby("days"):
            if g["test"].nunique() < 8:
                continue
            pc = 1 - np.prod(1 - g["cand"].to_numpy())
            pf = 1 - np.prod(1 - g["conf"].to_numpy())
            wc = 1 - np.prod([1 - worst[(t, days)][1] for t in g["test"]])
            print(f"\nСемейство из 8, взгляд дня {days} (независимость тестов): P(≥1 CANDIDATE) = {100 * pc:.1f}%, "
                  f"P(≥1 CONFIRMED_STAT) = {100 * pf:.2f}% (все модели), {100 * wc:.2f}% (худшая модель каждого теста)")
    g2_controls()
    power()
    e2e()
    daily()
    daily("_plant")


if __name__ == "__main__":
    main()
