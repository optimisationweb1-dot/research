#!/usr/bin/env python3
"""loggers_amend2: tables of results/loggers_amend2.md from the null / power CSVs (no computation of tests here).

    cd trading && python3 results/loggers_amend2_summary.py > results/loggers_amend2_summary.txt
Verdict 'after A9' = the production verdict stored in the CSV. Verdict 'before A9' is re-derived from the stored
numbers with the pre-A9 rules: deciding t = t_week if >= 8 weeks else t_day, fixed 3.0 / 2.0; placebo: the same
circular-shift p for G/W (with 1000 draws WITH repeats a statistic that beats all D shifts got p = 1/1001, i.e.
passes iff p equals the floor), the within-set permutation p (p_sets) for L1/L2.
Monte-Carlo errors: +- one standard error, clustered by non-overlapping 120-day blocks of window starts (windows that
share prices are not independent); in brackets the plain binomial error.
"""
import math
import os

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))


def old_verdict(r, p_col="p"):
    same = np.isfinite(r["est_conf"]) and np.isfinite(r["est_exp"]) and np.sign(r["est_conf"]) == np.sign(r["est_exp"])
    t = r["t_week"] if (r["n_weeks"] or 0) >= 8 and np.isfinite(r["t_week"]) else r["t_day"]
    p, fl = r[p_col], r.get("p_floor", np.nan)
    if not same or not np.isfinite(t) or not np.isfinite(p):
        return "NO_EFFECT"
    p_ok = p <= 0.003 + 1e-12 or (p_col == "p" and np.isfinite(fl) and fl > 0.003 and p <= fl + 1e-12)
    if abs(t) >= 3.0 and p_ok and bool(r["econ"]):
        return "CONFIRMED_STAT"
    if abs(t) >= 2.0 and p <= 0.05:
        return "CANDIDATE"
    return "NO_EFFECT"


def rate(x, block):
    x = np.asarray(x, float)
    n = len(x)
    p = float(x.mean()) if n else float("nan")
    if n < 2:
        return p, float("nan"), float("nan")
    e = pd.Series(x - p).groupby(np.asarray(block)).sum().to_numpy()
    g = len(e)
    se_c = math.sqrt((e ** 2).sum() * g / max(g - 1, 1)) / n
    se_b = math.sqrt(max(p * (1 - p), 1.0 / n) / n)
    return p, se_c, se_b


def pct(p, se, sb=None):
    s = f"{100 * p:.2f}% ± {100 * se:.2f}"
    return s + (f" ({100 * sb:.2f})" if sb is not None and np.isfinite(sb) else "")


def null_table(d, extra=()):
    d = d.copy()
    d["t0"] = pd.to_datetime(d["t0"], utc=True)
    first = d["t0"].min()
    d["block"] = ((d["t0"] - first) / pd.Timedelta(days=120)).astype(int)
    p_col = "p_sets" if "p_sets" in d else "p"
    d["old"] = [old_verdict(r, p_col) for r in d.to_dict("records")]
    rows = []
    for (test, model), g in d.groupby(["test", "model"]):
        r = {"test": test, "model": model, "runs": len(g)}
        for nm, col in (("after A9", "verdict"), ("before A9", "old")):
            for v, short in (("CONFIRMED_STAT", "CONF"), ("CANDIDATE", "CAND")):
                p, sc, sb = rate(g[col] == v, g["block"])
                r[f"{short} {nm}"] = pct(p, sc, sb)
        r["INSUFF"] = f"{100 * (g['verdict'] == 'INSUFFICIENT').mean():.0f}%"
        t = g["t_dec"].to_numpy(float)
        r["mean t"], r["sd t"] = f"{np.nanmean(t):+.2f}", f"{np.nanstd(t):.2f}"
        r["|t|>=crit"] = f"{100 * (np.abs(t) >= g['t_crit']).mean():.2f}%"
        for c in extra:
            if c == "p200<=.05":
                r[c] = f"{100 * (g['p200'] <= 0.05).mean():.1f}%"
            elif c == "p_sets<=.05":
                r[c] = f"{100 * (g['p_sets'] <= 0.05).mean():.1f}%"
            elif c == "z_sd":
                z = (g["t_day"] - g["plac_mean"]) / g["plac_sd"]
                r[c] = f"{np.nanstd(z):.2f}"
            elif c == "p<=.05":
                r[c] = f"{100 * (g['p'] <= 0.05).mean():.1f}%"
            elif c == "floor":
                r[c] = f"{g['p_floor'].median():.4f}"
        rows.append(r)
    return pd.DataFrame(rows)


def md(df):
    """Markdown table without the optional 'tabulate' dependency."""
    cols = list(df.columns)
    out = ["| " + " | ".join(str(c) for c in cols) + " |", "|" + "---|" * len(cols)]
    out += ["| " + " | ".join(str(v) for v in row) + " |" for row in df.itertuples(index=False)]
    return "\n".join(out)


def load(name):
    parts = [os.path.join(HERE, f) for f in sorted(os.listdir(HERE)) if f.startswith(f"loggers_amend2_null_{name}")
             and f.endswith(".csv")]
    return pd.concat([pd.read_csv(p) for p in parts], ignore_index=True) if parts else None


def main():
    per_test = {}
    for name, extra in (("w", ("p<=.05", "floor")), ("g23", ("p<=.05", "floor")), ("g14", ("p<=.05", "floor")),
                        ("l", ("p200<=.05", "p_sets<=.05", "z_sd", "floor"))):
        d = load(name)
        if d is None:
            continue
        tab = null_table(d, extra)
        print(f"\n### null {name}\n")
        print(md(tab))
        for test, g in d.groupby("test"):
            per_test[test] = (float((g["verdict"] == "CANDIDATE").mean()), float((g["verdict"] == "CONFIRMED_STAT").mean()),
                              len(g))
        if name == "l":
            print("\nL: CANDIDATE / CONFIRMED after A9 by sign of the CONF estimate:")
            for v in ("CANDIDATE", "CONFIRMED_STAT"):
                g = d[d["verdict"] == v]
                print(f"  {v}: {len(g)} (est > 0: {(g['est_conf'] > 0).sum()}, < 0: {(g['est_conf'] < 0).sum()})")
            d["old"] = [old_verdict(r, "p_sets") for r in d.to_dict("records")]
            for v in ("CANDIDATE", "CONFIRMED_STAT"):
                g = d[d["old"] == v]
                print(f"  before A9 {v}: {len(g)} (est > 0: {(g['est_conf'] > 0).sum()}, < 0: {(g['est_conf'] < 0).sum()})")
    if per_test:
        print("\n### family-wise (8 primary tests, independence assumed; per-test rates pooled over null models)\n")
        cand = [v[0] for k, v in per_test.items()]
        conf = [v[1] for k, v in per_test.items()]
        print({k: (f"{100 * v[0]:.2f}%", f"{100 * v[1]:.2f}%", v[2]) for k, v in per_test.items()})
        print(f"P(>=1 CANDIDATE of {len(cand)}) = {100 * (1 - np.prod([1 - c for c in cand])):.1f}%; "
              f"P(>=1 CONFIRMED_STAT) = {100 * (1 - np.prod([1 - c for c in conf])):.2f}%")
        for pc in (0.013, 0.025, 0.035):
            print(f"  if every test had CANDIDATE rate {100 * pc:.1f}%: {100 * (1 - (1 - pc) ** 8):.1f}%")
    pw = os.path.join(HERE, "loggers_amend2_power_real.csv")
    if os.path.exists(pw):
        d = pd.read_csv(pw)
        d["old"] = [old_verdict(r, "p_old") for r in d.to_dict("records")]
        rows = []
        for (ft, test, eff), g in d.groupby(["family_test", "test", "effect"]):
            rows.append({"test": test, "effect": eff, "windows": len(g),
                         "CONF after": f"{100 * (g['verdict'] == 'CONFIRMED_STAT').mean():.0f}%",
                         ">=CAND after": f"{100 * g['verdict'].isin(['CONFIRMED_STAT', 'CANDIDATE']).mean():.0f}%",
                         "CONF before": f"{100 * (g['old'] == 'CONFIRMED_STAT').mean():.0f}%",
                         ">=CAND before": f"{100 * g['old'].isin(['CONFIRMED_STAT', 'CANDIDATE']).mean():.0f}%",
                         "mean t": f"{g['t_dec'].mean():+.2f}", "mean est": f"{g['est_conf'].mean():+.5f}"})
        print("\n### power on real prices, day-120 look\n")
        print(md(pd.DataFrame(rows)))
    ps = os.path.join(HERE, "loggers_amend2_power.csv")
    if os.path.exists(ps):
        print("\n### power on synthetic data (synth.power_study), day-120 look\n")
        print(md(pd.read_csv(ps)))


if __name__ == "__main__":
    main()
