#!/usr/bin/env python3
"""Tables of the G2 null study / power of key loggers_amend3 (rules A9r3 vs A9r2 on the same worlds).

    cd trading && python3 results/loggers_amend3_summary.py      -> results/loggers_amend3_summary.{txt,json}
Reads results/loggers_amend3_g2null_w*.csv and loggers_amend3_g2power_w*.csv (written by loggers_amend3_g2null.py).
Upper bounds: exact one-sided 95% Clopper-Pearson. 'final CONFIRMED_STAT' = look CONFIRMED_STAT / CANDIDATE confirmed by the
A9.9 replication of the same world; REP_INSUFF_120 (replication minimum not met within 120 days; A9.9 would try 180 days,
not in the world) is counted as not confirmed and reported separately.
"""
import glob
import json
import math
import os

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
CAL = ("wkend", "fri24")
TREND = ("mech7", "mech3", "ema14", "ddmed")
VOL = ("mechvol", "rv1d")
INDEP = ("markov", "mkvlong")


def ub95(k, n):
    """One-sided 95% Clopper-Pearson upper bound for k successes of n."""
    if n == 0:
        return float("nan")
    if k >= n:
        return 1.0
    lo, hi = k / n, 1.0
    for _ in range(80):                       # bisection on the binomial cdf
        mid = (lo + hi) / 2
        cdf = sum(math.comb(n, i) * mid ** i * (1 - mid) ** (n - i) for i in range(k + 1))
        lo, hi = (mid, hi) if cdf > 0.05 else (lo, mid)
    return hi


def load(kind):
    stem = "loggers_amend3_calx" if kind == "calx" else f"loggers_amend3_g2{kind}"
    fs = sorted(glob.glob(os.path.join(HERE, f"{stem}_w*.csv")))
    if not fs:
        return pd.DataFrame()
    return pd.concat([pd.read_csv(f, keep_default_na=False, na_values=[""]) for f in fs], ignore_index=True)


def rates(g, v):
    n = len(g)
    look = g[f"{v}_look"].astype(str)
    fin = g[f"{v}_final"].astype(str)
    k_c, k_a, k_f = int((look == "CONFIRMED_STAT").sum()), int((look == "CANDIDATE").sum()), int((fin == "CONFIRMED_STAT").sum())
    k_fa = int((fin == "CANDIDATE").sum())
    t = pd.to_numeric(g[f"{v}_t"], errors="coerce")
    return {"n": n, "look_conf": k_c, "look_conf_pct": 100 * k_c / n if n else float("nan"),
            "look_conf_ub95": 100 * ub95(k_c, n), "look_cand": k_a, "look_cand_pct": 100 * k_a / n if n else float("nan"),
            "final_conf": k_f, "final_conf_pct": 100 * k_f / n if n else float("nan"), "final_conf_ub95": 100 * ub95(k_f, n),
            "final_cand": k_fa, "rep_insuff": int((fin == "REP_INSUFF_120").sum()),
            "insufficient": int((look == "INSUFFICIENT").sum()),
            "t_mean": float(t.mean()), "t_sd": float(t.std()), "pairs_with_rep": int((g[f"{v}_rep"].astype(str) != "").sum()),
            "look_conf_se_blk": 100 * block_se(g, look == "CONFIRMED_STAT"), "final_conf_se_blk": 100 * block_se(g, fin == "CONFIRMED_STAT"),
            "look_cand_se_blk": 100 * block_se(g, look == "CANDIDATE")}


def block_se(g, mask):
    """SE of a share clustered by 120-day blocks of the window start x coin (windows overlap: step 10 d, length 120 d)."""
    t = pd.DatetimeIndex(pd.to_datetime(g["t0"], utc=True)).as_unit("ns").asi8 // (120 * 86400 * 10 ** 9)
    x = mask.astype(float).to_numpy()
    df = pd.DataFrame({"x": x, "b": t, "c": g["coin"].to_numpy()})
    s, n = df.groupby(["b", "c"])["x"].sum(), df.groupby(["b", "c"])["x"].size()
    G, p = len(s), x.mean() if len(x) else float("nan")
    return float(np.sqrt(((s - p * n) ** 2).sum() * G / (G - 1)) / len(x)) if G > 1 else float("nan")


def fmt_rate(r, key):
    return f"{r[key]} ({r[key + '_pct']:.2f}%; ≤{r[key + '_ub95']:.2f}%)"


def main():
    out, lines = {}, []
    d = load("null")
    if len(d):
        groups = [(m, d[d["model"] == m]) for m in sorted(d["model"].unique())]
        groups += [("calendar", d[d["model"].isin(CAL)]), ("trend", d[d["model"].isin(TREND)]),
                   ("vol", d[d["model"].isin(VOL)]), ("indep", d[d["model"].isin(INDEP)]), ("ALL", d)]
        lines.append(f"G2 null, look day 120 + A9.9 replication on the same world; runs {len(d)} "
                     f"(BTC {int((d.coin == 'BTC').sum())}, ETH {int((d.coin == 'ETH').sum())})")
        lines.append("model | n | rules | mean t CONF (sd) | CANDIDATE look | CONFIRMED_STAT look (UB95) | final CONFIRMED_STAT (UB95) | "
                     "final CANDIDATE | rep insuff")
        for name, g in groups:
            out[name] = {}
            for v in ("r2", "r3"):
                r = rates(g, v)
                out[name][v] = r
                lines.append(f"{name} | {r['n']} | {v} | {r['t_mean']:+.2f} ({r['t_sd']:.2f}) | {r['look_cand_pct']:.1f}% | "
                             f"{fmt_rate(r, 'look_conf')} | {fmt_rate(r, 'final_conf')} | {r['final_cand']} | {r['rep_insuff']}")
        for v in ("r2", "r3"):
            r = out["ALL"][v]
            lines.append(f"ALL {v}: block-clustered SE (120-day blocks x coin): look CONFIRMED_STAT {r['look_conf_pct']:.2f}% ± "
                         f"{r['look_conf_se_blk']:.2f}, final {r['final_conf_pct']:.2f}% ± {r['final_conf_se_blk']:.2f}, CANDIDATE "
                         f"{r['look_cand_pct']:.1f}% ± {r['look_cand_se_blk']:.1f}")
        for v in ("r2", "r3"):
            hits = d[d[f"{v}_final"].astype(str) == "CONFIRMED_STAT"]
            lines.append(f"final CONFIRMED_STAT {v}: " + "; ".join(
                f"{x['model']} {x['coin']} {str(x['t0'])[:10]} (look {x[f'{v}_look']} {float(x[f'{v}_est']):+.3f}, rep "
                f"{x[f'{v}_rep']} {float(x[f'{v}_rep_est']):+.3f})" for _i, x in hits.iterrows()) if len(hits) else
                f"final CONFIRMED_STAT {v}: none")
            hl = d[d[f"{v}_look"].astype(str) == "CONFIRMED_STAT"]
            lines.append(f"look CONFIRMED_STAT {v}: " + "; ".join(
                f"{x['model']} {x['coin']} {str(x['t0'])[:10]} ({float(x[f'{v}_est']):+.3f}, t {float(x[f'{v}_t']):+.2f}, "
                f"rep {x[f'{v}_rep'] if isinstance(x[f'{v}_rep'], str) else '-'})" for _i, x in hl.iterrows()))
        w = d[d["model"].isin(CAL)]
        out["phi_wkend"] = {m: float(pd.to_numeric(d.loc[d.model == m, "phi_wkend"], errors="coerce").mean())
                            for m in sorted(d["model"].unique())}
        lines.append("mean phi(gamma sign, weekend): " + ", ".join(f"{k} {v:+.2f}" for k, v in out["phi_wkend"].items()))
        if len(w):
            lines.append(f"calendar models: r3 look t>0 share {100 * (pd.to_numeric(w['r3_t'], errors='coerce') > 0).mean():.0f}%")
    p = load("power")
    if len(p):
        lines.append("")
        lines.append(f"G2 power (effect planted in prices: ln RV + b after negative gamma); runs {len(p)}")
        lines.append("gamma | b | n | rules | mean t | CANDIDATE+ look | CONFIRMED_STAT look | final CONFIRMED_STAT | paired: r3 conf & r2 not / r2 conf & r3 not")
        out["power"] = {}
        for (m, b), g in p.groupby(["model", "plant"]):
            key = f"{m} b={b}"
            out["power"][key] = {}
            for v in ("r2", "r3"):
                n = len(g)
                look = g[f"{v}_look"].astype(str)
                fin = g[f"{v}_final"].astype(str)
                rr = {"n": n, "t_mean": float(pd.to_numeric(g[f"{v}_t"], errors="coerce").mean()),
                      "look_cand_plus": float(look.isin(["CONFIRMED_STAT", "CANDIDATE"]).mean() * 100),
                      "look_conf": float((look == "CONFIRMED_STAT").mean() * 100),
                      "final_conf": float((fin == "CONFIRMED_STAT").mean() * 100)}
                out["power"][key][v] = rr
            c2 = g["r2_final"].astype(str) == "CONFIRMED_STAT"
            c3 = g["r3_final"].astype(str) == "CONFIRMED_STAT"
            out["power"][key]["paired"] = {"r3_only": int((c3 & ~c2).sum()), "r2_only": int((c2 & ~c3).sum())}
            for v in ("r2", "r3"):
                rr = out["power"][key][v]
                lines.append(f"{m} | {b} | {rr['n']} | {v} | {rr['t_mean']:+.2f} | {rr['look_cand_plus']:.1f}% | "
                             f"{rr['look_conf']:.1f}% | {rr['final_conf']:.1f}% | "
                             + (f"{out['power'][key]['paired']['r3_only']} / {out['power'][key]['paired']['r2_only']}"
                                if v == "r3" else ""))
    x = load("calx") if glob.glob(os.path.join(HERE, "loggers_amend3_calx_w*.csv")) else pd.DataFrame()
    if len(x) and len(d):
        x = x.drop_duplicates(["model", "coin", "t0"])
        m = x.merge(d[["model", "coin", "t0", "r3_look", "r3_final", "r3_t"]], on=["model", "coin", "t0"], how="left")
        lines.append("")
        lines.append(f"EXPLORATORY (not adopted) finer calendar controls on the same worlds; runs {len(m)} (partial if < 687)")
        lines.append("model | n | rules | mean t | CANDIDATE look | CONFIRMED_STAT look | final CONFIRMED_STAT")
        out["calx"] = {}
        for mod, g in m.groupby("model"):
            out["calx"][mod] = {}
            for v, tcol in (("r3", "r3_t"), ("cell", "cell_t"), ("slotwk", "slotwk_t")):
                look, fin = g[f"{v}_look"].astype(str), g[f"{v}_final"].astype(str)
                rr = {"n": len(g), "t_mean": float(pd.to_numeric(g[tcol], errors="coerce").mean()),
                      "cand": int((look == "CANDIDATE").sum()), "conf": int((look == "CONFIRMED_STAT").sum()),
                      "final": int((fin == "CONFIRMED_STAT").sum())}
                out["calx"][mod][v] = rr
                lines.append(f"{mod} | {rr['n']} | {v} | {rr['t_mean']:+.2f} | {rr['cand']} | {rr['conf']} | {rr['final']}")
        for v in ("cell", "slotwk"):
            hit = m[m[f"{v}_final"].astype(str) == "CONFIRMED_STAT"]
            lines.append(f"calx final CONFIRMED_STAT {v}: " + ("; ".join(f"{r['model']} {r['coin']} {str(r['t0'])[:10]}"
                                                                   for _i, r in hit.iterrows()) or "none"))
    txt = "\n".join(lines) + "\n"
    open(os.path.join(HERE, "loggers_amend3_summary.txt"), "w").write(txt)
    json.dump(out, open(os.path.join(HERE, "loggers_amend3_summary.json"), "w"), indent=1, default=float)
    print(txt)


if __name__ == "__main__":
    main()
