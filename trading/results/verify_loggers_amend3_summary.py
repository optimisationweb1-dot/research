"""verify_loggers_amend3: tables of the null study, power and identity check.
  G1-G4: own A9r3 runs (results/verify_loggers_amend3_null_gex.csv)
  W1/W2, L1/L2: second verifier's CSVs (results/verify_loggers_amend2_r2_null_{hl,liq}[_s2,_s3].csv), valid because the
  hl / liq statistics code is unchanged (results/verify_loggers_amend3_hash.json, _ident.csv)
Rates: k / n; MC error = binomial SE; UB95 = exact one-sided Clopper-Pearson; 'clu' = SE with clusters by 120-day start
block x source (windows overlap).  -> results/verify_loggers_amend3_summary.{txt,json}"""
import glob, json, os, sys
import numpy as np, pandas as pd
from scipy.stats import beta
HERE = os.path.dirname(os.path.abspath(__file__))
OUT = []


def ub(k, n):
    return float(beta.ppf(0.95, k + 1, n - k)) if n else float("nan")


def rate(mask, clus=None):
    m = np.asarray(mask, bool)
    n, k = len(m), int(m.sum())
    p = k / n if n else float("nan")
    se = np.sqrt(p * (1 - p) / n) if n else float("nan")
    sec = float("nan")
    if clus is not None and n:
        g = pd.Series(m.astype(float)).groupby(np.asarray(clus))
        s, c = g.sum(), g.count()
        G = len(s)
        sec = float(np.sqrt(G / (G - 1) * ((s - p * c) ** 2).sum()) / n) if G > 1 else float("nan")
    return {"k": k, "n": n, "p": p, "se": se, "se_clu": sec, "ub95": ub(k, n)}


def fmt(r):
    return (f"{r['k']}/{r['n']} = {100 * r['p']:.2f}% ±{100 * r['se']:.2f} (clu ±{100 * r['se_clu']:.2f}), "
            f"UB95 {100 * r['ub95']:.2f}%")


def P(*a):
    s = " ".join(str(x) for x in a)
    OUT.append(s)
    print(s)


def block(d, label):
    d = d[~d.test.isin(["ERR", "MISSING"])].copy()
    d["clu"] = pd.to_datetime(d.t0).dt.year.astype(str) + "-" + (pd.to_datetime(d.t0).dt.day_of_year // 120).astype(str) + \
        "-" + d.src.astype(str)
    res = {}
    for tid, x in d.groupby("test"):
        fin = (x.final_v == "CONFIRMED_STAT") & ~x.pending.astype(str).isin(["True", "true", "1"])
        r = {"look_CS": rate(x.look_v == "CONFIRMED_STAT", x.clu), "look_CAND": rate(x.look_v == "CANDIDATE", x.clu),
             "final_CS": rate(fin, x.clu), "final_CAND": rate(x.final_v == "CANDIDATE", x.clu),
             "pending": int(x.pending.astype(str).isin(["True", "true", "1"]).sum()),
             "insufficient": int((x.look_v == "INSUFFICIENT").sum()), "look_days": x.look_day.value_counts().to_dict(),
             "mean_t": float(pd.to_numeric(x.look_t, errors="coerce").mean()),
             "sd_t": float(pd.to_numeric(x.look_t, errors="coerce").std())}
        for dd in (180, 240):
            c = f"fb{dd}_final"
            if c in x and x[c].notna().any():
                y = x[x[c].notna()]
                r[f"fb{dd}"] = {"n": int(len(y)), "look_CS": int((y[f"fb{dd}_v"] == "CONFIRMED_STAT").sum()),
                                "look_CAND": int((y[f"fb{dd}_v"] == "CANDIDATE").sum()),
                                "final_CS": int((y[c] == "CONFIRMED_STAT").sum())}
        res[tid] = r
        P(f"[{label}] {tid}: look CS {fmt(r['look_CS'])} | look CAND {fmt(r['look_CAND'])} | FINAL CS {fmt(r['final_CS'])}"
          f" | pending {r['pending']} | INSUFF {r['insufficient']} | look days {r['look_days']} | mean t {r['mean_t']:+.2f}"
          f" sd {r['sd_t']:.2f}" + "".join(f" | {k} {v}" for k, v in r.items() if k.startswith("fb")))
    return res


def per_model(d, label, tests):
    d = d[d.test.isin(tests)]
    rows = []
    for (m, tid), x in d.groupby(["model", "test"]):
        rows.append({"model": m, "test": tid, "n": len(x), "mean_t": round(pd.to_numeric(x.look_t, errors="coerce").mean(), 2),
                     "sd_t": round(pd.to_numeric(x.look_t, errors="coerce").std(), 2),
                     "look_CAND": int((x.look_v == "CANDIDATE").sum()), "look_CS": int((x.look_v == "CONFIRMED_STAT").sum()),
                     "final_CS": int((x.final_v == "CONFIRMED_STAT").sum()), "final_CAND": int((x.final_v == "CANDIDATE").sum())})
    t = pd.DataFrame(rows)
    P(f"[{label}] per model:\n" + t.to_string(index=False))
    return rows


def hits(d, label):
    h = d[(d.look_v == "CONFIRMED_STAT") | (d.final_v == "CONFIRMED_STAT")]
    cols = [c for c in ("model", "lmodel", "src", "t0", "test", "look_day", "look_v", "look_t", "look_est", "rep_v", "rep_est",
                        "final_v", "f") if c in h]
    P(f"[{label}] look or final CONFIRMED_STAT rows:\n" + (h[cols].to_string(index=False) if len(h) else "none"))
    return h[cols].astype(str).to_dict("records")


def fw(d, tests, label):
    d = d[d.test.isin(tests)]
    key = [c for c in ("f", "model", "lmodel", "src", "t0") if c in d]
    g = d.groupby(key)
    anyfin = g.apply(lambda x: bool((x.final_v == "CONFIRMED_STAT").any()))
    anycs = g.apply(lambda x: bool((x.look_v == "CONFIRMED_STAT").any()))
    anycand = g.apply(lambda x: bool(x.look_v.isin(["CANDIDATE", "CONFIRMED_STAT"]).any()))
    r = {"any_final_CS": rate(anyfin), "any_look_CS": rate(anycs), "any_look_CAND_or_CS": rate(anycand)}
    P(f"[{label}] family-wise per world: any FINAL CS {fmt(r['any_final_CS'])} | any look CS {fmt(r['any_look_CS'])} | "
      f"any look CAND/CS {fmt(r['any_look_CAND_or_CS'])}")
    return r


def main():
    js = {}
    g = pd.read_csv(os.path.join(HERE, "verify_loggers_amend3_null_gex.csv"))
    g["f"] = "a3"
    P(f"GEX worlds (own, A9r3): {g.groupby(['model','lmodel','src','t0']).ngroups}, errors {(g.test == 'ERR').sum()}, "
      f"rules {g.rules.dropna().unique().tolist()}")
    js["gex"] = block(g, "GEX A9r3")
    js["gex_models"] = per_model(g, "GEX A9r3", ["G2", "G3"])
    js["gex_models_g1g4"] = per_model(g.assign(model=g.lmodel), "GEX A9r3 by level model", ["G1", "G4"])
    js["gex_hits"] = hits(g, "GEX A9r3")
    js["gex_fw"] = fw(g, ["G1", "G2", "G3", "G4"], "GEX")
    for fam, tests in (("hl", ["W1", "W2"]), ("liq", ["L1", "L2"])):
        fs = sorted(glob.glob(os.path.join(HERE, f"verify_loggers_amend2_r2_null_{fam}*.csv")) +
                    glob.glob(os.path.join(HERE, f"verify_loggers_amend3_null_{fam}_s4.csv")))
        d = pd.concat([pd.read_csv(f).assign(f=os.path.basename(f).replace(".csv", "")[-6:]) for f in fs])
        P(f"{fam}: worlds {d.groupby(['f','model','src','t0']).ngroups} from {len(fs)} files, errors {(d.test == 'ERR').sum()}")
        js[fam] = block(d, fam)
        js[fam + "_models"] = per_model(d, fam, tests)
        js[fam + "_hits"] = hits(d, fam)
        js[fam + "_fw"] = fw(d, tests, fam)
        # conservative count: distinct price windows (model, coins, start); a window counts once if any seed hit
        win = d[d.test.isin(tests)].groupby(["model", "src", "t0", "test"]).final_v.apply(lambda v: bool((v == "CONFIRMED_STAT").any()))
        for tid in tests:
            r = rate(win.xs(tid, level="test"))
            js[f"{fam}_{tid}_by_window"] = r
            P(f"[{fam}] {tid} FINAL CS by distinct price window: {fmt(r)}")
    # combined family-wise (independent worlds per family; real tests share prices, so this is an approximation)
    q = 1.0
    for fam in ("gex_fw", "hl_fw", "liq_fw"):
        q *= 1 - js[fam]["any_final_CS"]["p"]
    js["all8_any_final_CS_approx"] = 1 - q
    P(f"all 8 tests: P(any FINAL CS) ~ {100 * (1 - q):.2f}% (1 - product over the three families)")
    pw = os.path.join(HERE, "verify_loggers_amend3_power.csv")
    if os.path.exists(pw):
        p = pd.read_csv(pw)
        p = p[p.test != "ERR"]
        tgt = {"G2": ["G2"], "G1": ["G1"], "W": ["W1", "W2"], "L": ["L1", "L2"]}
        rows = []
        for (kind, lev), x in p.groupby(["kind", "lev"]):
            for tid in tgt[kind]:
                y = x[x.test == tid]
                rows.append({"kind": kind, "lev": lev, "test": tid, "n": len(y),
                             "med_est": round(float(pd.to_numeric(y.look_est, errors='coerce').median()), 5),
                             "mean_t": round(float(pd.to_numeric(y.look_t, errors='coerce').mean()), 2),
                             "look_CS%": round(100 * (y.look_v == "CONFIRMED_STAT").mean(), 1),
                             "look_CAND%": round(100 * (y.look_v == "CANDIDATE").mean(), 1),
                             "final_CS%": round(100 * (y.final_v == "CONFIRMED_STAT").mean(), 1),
                             "final_CS_or_CAND%": round(100 * y.final_v.isin(["CONFIRMED_STAT", "CANDIDATE"]).mean(), 1)})
        js["power"] = rows
        P("POWER (planted, own design):\n" + pd.DataFrame(rows).to_string(index=False))
    idp = os.path.join(HERE, "verify_loggers_amend3_ident.csv")
    if os.path.exists(idp):
        i = pd.read_csv(idp)
        js["ident"] = i.groupby("fam").same.agg(["sum", "count"]).to_dict()
        P("IDENTITY (A9r2 CSV vs rerun under A9r3):", js["ident"])
    json.dump(js, open(os.path.join(HERE, "verify_loggers_amend3_summary.json"), "w"), indent=1, default=str)
    open(os.path.join(HERE, "verify_loggers_amend3_summary.txt"), "w").write("\n".join(OUT) + "\n")


if __name__ == "__main__":
    main()
