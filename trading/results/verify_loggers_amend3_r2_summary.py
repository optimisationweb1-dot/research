"""verify_loggers_amend3_r2: tables for the report (rules A9r4).
  G1-G4: own runs (results/verify_loggers_amend3_r2_gnull.csv, own generators, real code)
  W1/W2: third verifier's CSVs (verify_loggers_amend2_r2_null_hl[_s2,_s3].csv) - whales statistics code byte-identical
         A9r2..A9r4 (verify_loggers_amend3_r2_hash.json); confirmatory changed only by the A9.22 error branch
  L1/L2: the same third-verifier CSVs + fresh-A9r3-verifier seed-4 CSV + own runs (verify_loggers_amend3_r2_lnull.csv)
Final verdicts recomputed with the current common.final_verdict from (look verdict, look est, rep verdict, rep est).
Rates k/n; 'clu' SE with clusters = world start date (G: all models of one start; W/L: price window start);
UB95 = exact one-sided Clopper-Pearson.  -> results/verify_loggers_amend3_r2_summary.{txt,json}"""
import glob, json, os, sys
import numpy as np, pandas as pd
from scipy.stats import beta
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
from live.analysis import common as C  # noqa: E402
OUT, JS = [], {}


def ub(k, n):
    return float(beta.ppf(0.95, k + 1, n - k)) if n else float("nan")


def rate(mask, clus=None):
    m = np.asarray(mask, bool)
    n, k = len(m), int(m.sum())
    p = k / n if n else float("nan")
    se = float(np.sqrt(p * (1 - p) / n)) if n else float("nan")
    sec = float("nan")
    if clus is not None and n:
        g = pd.Series(m.astype(float)).groupby(np.asarray(clus))
        s, c = g.sum(), g.count()
        G = len(s)
        sec = float(np.sqrt(G / (G - 1) * ((s - p * c) ** 2).sum()) / n) if G > 1 else float("nan")
    return {"k": k, "n": n, "p": p, "se": se, "se_clu": sec, "ub95": ub(k, n)}


def fmt(r):
    return (f"{r['k']}/{r['n']} = {100 * r['p']:.2f}% ±{100 * r['se']:.2f} (clu ±{100 * r['se_clu']:.2f}); "
            f"UB95 {100 * r['ub95']:.2f}%")


def P(*a):
    s = " ".join(str(x) for x in a)
    OUT.append(s)
    print(s)


def refinal(d, lv="look_v", le="look_est", rv="rep_v", re_="rep_est"):
    out = []
    for _, r in d.iterrows():
        rep = None if pd.isna(r.get(rv)) or r.get(rv) in ("", None) else (r[rv], float(r[re_]) if pd.notna(r.get(re_)) else float("nan"))
        est = float(r[le]) if pd.notna(r.get(le)) else float("nan")
        out.append(C.final_verdict((r[lv], est), rep)[0])
    return np.array(out)


def block(name, d, clus, fb=True):
    res = {}
    res["look_CS"] = rate(d["look_v"] == "CONFIRMED_STAT", clus)
    res["look_CAND"] = rate(d["look_v"] == "CANDIDATE", clus)
    res["final_CS"] = rate(d["final_re"] == "CONFIRMED_STAT", clus)
    res["final_CAND"] = rate(d["final_re"] == "CANDIDATE", clus)
    res["pending"] = int((d["final_re"] == "PENDING").sum())
    res["look_day"] = {str(k): int(v) for k, v in d["look_day"].value_counts().items()}
    P(f"  {name}: look CS {fmt(res['look_CS'])} | look CAND {fmt(res['look_CAND'])} | FINAL CS {fmt(res['final_CS'])} | "
      f"final CAND {res['final_CAND']['k']} | pending {res['pending']} | look days {res['look_day']}")
    if fb:
        for dd in (180, 240):
            f = d[d[f"fb{dd}_v"].notna()]
            if len(f):
                cl = clus[d[f"fb{dd}_v"].notna().to_numpy()] if clus is not None else None
                a = rate(f[f"fb{dd}_v"] == "CONFIRMED_STAT", cl)
                b = rate(f[f"fb{dd}_v"] == "CANDIDATE", cl)
                c = rate(f[f"fb{dd}_final"] == "CONFIRMED_STAT", cl)
                c2 = rate(f[f"fb{dd}_final"].isin(["CONFIRMED_STAT", "CENSORED"]), cl)
                res[f"fb{dd}"] = {"look_CS": a, "look_CAND": b, "final_CS": c, "final_CS_censored_as_CS": c2}
                P(f"     forced day {dd}: look CS {fmt(a)} | look CAND {fmt(b)} | FINAL CS {fmt(c)}"
                  + (f" | censored counted as CS: {fmt(c2)}" if c2["k"] != c["k"] else ""))
    return res


def gex():
    path = os.path.join(HERE, "verify_loggers_amend3_r2_gnull.csv")
    d = pd.read_csv(path)
    err = d[d["test"] == "ERR"]
    d = d[d["test"] != "ERR"].copy()
    d["final_re"] = refinal(d)
    rpath = os.path.join(HERE, "verify_loggers_amend3_r2_resolve.json")
    if os.path.exists(rpath):                 # censored cases re-run day by day with longer worlds (_resolve.py)
        rs = json.load(open(rpath))
        for x in rs["pending"]:
            m = (d["test"] == x["test"]) & (d["model"] == x["model"]) & (d["lmodel"] == x["lmodel"]) & \
                (d["src"] == x["src"]) & (d["t0"] == x["t0"])
            d.loc[m, "final_re"] = x["final"]
        for x in rs["fb_censored"]:
            m = (d["test"] == x["test"]) & (d["model"] == x["model"]) & (d["lmodel"] == x["lmodel"]) & \
                (d["src"] == x["src"]) & (d["t0"] == x["t0"])
            d.loc[m, f"fb{x['fb']}_final"] = "CENSORED" if str(x["final"]).startswith("INSUFFICIENT (") else x["final"]
        P(f"resolved censored cases: {len(rs['pending'])} pending finals -> {[x['final'] for x in rs['pending']]}; "
          f"{len(rs['fb_censored'])} forced-look replications -> {[x['final'] for x in rs['fb_censored']]}")
    nworld = d.drop_duplicates(["model", "lmodel", "src", "t0"]).shape[0]
    P(f"GEX (own, A9r4): {nworld} worlds, {len(err)} error worlds, rules markers {d['rules'].value_counts().to_dict()}, "
      f"final_v in CSV == recomputed: {(d['final_v'] == d['final_re']).mean():.4f}")
    JS["gex"] = {"worlds": nworld, "errors": len(err), "tests": {}, "by_model": {}}
    for tid in ("G1", "G2", "G3", "G4"):
        x = d[d["test"] == tid].reset_index(drop=True)
        JS["gex"]["tests"][tid] = block(tid, x, x["t0"].to_numpy())
    g2 = d[d["test"] == "G2"].reset_index(drop=True)
    P("  G2 by model: n | mean t d120 (sd) | mean t forced d180 / d240 | look CS | look CAND | final CS | fb180/240 final CS")
    for m, x in g2.groupby("model"):
        t120 = x.loc[x["look_day"] == 120, "look_t"].astype(float)
        f1 = x["fb180_t"].astype(float).dropna()
        f2 = x["fb240_t"].astype(float).dropna()
        row = {"n": len(x), "mean_t120": float(t120.mean()), "sd_t120": float(t120.std()), "mean_t180": float(f1.mean()),
               "mean_t240": float(f2.mean()), "n_fb": int(len(f1)),
               "look_CS": int((x["look_v"] == "CONFIRMED_STAT").sum()), "look_CAND": int((x["look_v"] == "CANDIDATE").sum()),
               "final_CS": int((x["final_re"] == "CONFIRMED_STAT").sum()),
               "fb180_final_CS": int((x["fb180_final"] == "CONFIRMED_STAT").sum()),
               "fb240_final_CS": int((x["fb240_final"] == "CONFIRMED_STAT").sum()),
               "fb_look_CS": int((x["fb180_v"] == "CONFIRMED_STAT").sum() + (x["fb240_v"] == "CONFIRMED_STAT").sum())}
        JS["gex"]["by_model"][m] = row
        P(f"    {m:9s} {row['n']:4d} | {row['mean_t120']:+.2f} ({row['sd_t120']:.2f}) | {row['mean_t180']:+.2f} / "
          f"{row['mean_t240']:+.2f} (n {row['n_fb']}) | {row['look_CS']} | {row['look_CAND']} | {row['final_CS']} | "
          f"{row['fb180_final_CS']}/{row['fb240_final_CS']} (fb look CS {row['fb_look_CS']})")
    P("  look CONFIRMED_STAT cases G1-G4:")
    for _, r in d[d["look_v"] == "CONFIRMED_STAT"].iterrows():
        P(f"    {r['test']} {r['model']}/{r['lmodel']} {r['src']} {r['t0'][:10]} t {float(r['look_t']):+.2f} rep {r['rep_v']} final {r['final_re']}")
    for dd in (180, 240):
        for _, r in d[d[f"fb{dd}_v"] == "CONFIRMED_STAT"].iterrows():
            P(f"    forced d{dd}: {r['test']} {r['model']}/{r['lmodel']} {r['src']} {r['t0'][:10]} t {float(r[f'fb{dd}_t']):+.2f} "
              f"rep {r[f'fb{dd}_rep_v']} final {r[f'fb{dd}_final']}")
    w = d.groupby(["model", "lmodel", "src", "t0"])
    anyf = w["final_re"].apply(lambda s: (s == "CONFIRMED_STAT").any())
    anyl = w["look_v"].apply(lambda s: s.isin(["CONFIRMED_STAT", "CANDIDATE"]).any())
    anyc = w["look_v"].apply(lambda s: (s == "CONFIRMED_STAT").any())
    JS["gex"]["family"] = {"any_final_CS": rate(anyf.to_numpy()), "any_look_CS_or_CAND": rate(anyl.to_numpy()),
                           "any_look_CS": rate(anyc.to_numpy())}
    P(f"  family GEX per world: any FINAL CS {fmt(JS['gex']['family']['any_final_CS'])}; any look CS "
      f"{fmt(JS['gex']['family']['any_look_CS'])}; any look CS/CAND {fmt(JS['gex']['family']['any_look_CS_or_CAND'])}")
    return d


def wl(fam):
    files = sorted(glob.glob(os.path.join(HERE, f"verify_loggers_amend2_r2_null_{fam}*.csv")))
    if fam == "liq":
        files += [os.path.join(HERE, "verify_loggers_amend3_null_liq_s4.csv")]
    parts = []
    for f in files:
        x = pd.read_csv(f)
        x["source"] = os.path.basename(f)
        parts.append(x)
    own = os.path.join(HERE, "verify_loggers_amend3_r2_lnull.csv")
    if fam == "liq" and os.path.exists(own):  # own L null runs
        x = pd.read_csv(own)
        x["source"] = "own_lnull"
        parts.append(x)
    d = pd.concat(parts, ignore_index=True)
    d = d[d["test"] != "ERR"].copy()
    d["final_re"] = refinal(d)
    d["window"] = d["src"] + "|" + d["t0"]
    P(f"{fam}: rows {len(d)}; files {[os.path.basename(f) for f in files] + (['own'] if fam == 'liq' else [])}; "
      f"CSV final == recomputed {(d['final_v'] == d['final_re']).mean():.4f}")
    JS[fam] = {"tests": {}}
    for tid, x in d.groupby("test"):
        x = x.reset_index(drop=True)
        JS[fam]["tests"][tid] = block(tid, x, x["t0"].to_numpy())
        nwin = x["window"].nunique()
        kw = x.loc[x["final_re"] == "CONFIRMED_STAT", "window"].nunique()
        JS[fam]["tests"][tid]["by_window"] = {"k": int(kw), "n": int(nwin), "ub95": ub(kw, nwin)}
        P(f"     by distinct price window (src|t0): final CS {kw}/{nwin}, UB95 {100 * ub(kw, nwin):.2f}%")
        for src, y in x.groupby("source"):
            P(f"       {src}: n {len(y)} look CS {(y.look_v == 'CONFIRMED_STAT').sum()} CAND {(y.look_v == 'CANDIDATE').sum()} "
              f"final CS {(y.final_re == 'CONFIRMED_STAT').sum()}")
        for m, y in x.groupby("model"):
            P(f"       model {m}: n {len(y)} look CS {(y.look_v == 'CONFIRMED_STAT').sum()} CAND {(y.look_v == 'CANDIDATE').sum()} "
              f"final CS {(y.final_re == 'CONFIRMED_STAT').sum()}")
        for _, r in x[x["final_re"] == "CONFIRMED_STAT"].iterrows():
            P(f"       FINAL CS: {r['source']} {r['model']} {r['src']} {r['t0'][:10]} look {r['look_v']} t {r['look_t']} rep {r['rep_v']}")
    key = ["source", "model", "src", "t0"]
    w = d.groupby(key)
    JS[fam]["family"] = {"any_final_CS": rate(w["final_re"].apply(lambda s: (s == "CONFIRMED_STAT").any()).to_numpy()),
                         "any_look_CS_or_CAND": rate(w["look_v"].apply(lambda s: s.isin(["CONFIRMED_STAT", "CANDIDATE"]).any()).to_numpy())}
    P(f"  family {fam} per world: any FINAL CS {fmt(JS[fam]['family']['any_final_CS'])}; any look CS/CAND "
      f"{fmt(JS[fam]['family']['any_look_CS_or_CAND'])}")
    return d


def power():
    path = os.path.join(HERE, "verify_loggers_amend3_r2_power.csv")
    if not os.path.exists(path):
        P("power: not run")
        return
    d = pd.read_csv(path)
    d = d[d["test"] == "G2"].copy()
    d["final_re"] = refinal(d)
    JS["power"] = {}
    P("G2 power (own plant in prices, A9r4): model b | n | mean t d120 | look CS | look CAND | FINAL CS (UB/LB) | look day 120 share")
    for (m, b), x in d.groupby(["model", "b"]):
        t = x.loc[x["look_day"] == 120, "look_t"].astype(float)
        fc = rate(x["final_re"] == "CONFIRMED_STAT")
        lb = float(beta.ppf(0.025, fc["k"], fc["n"] - fc["k"] + 1)) if fc["k"] else 0.0
        hb = float(beta.ppf(0.975, fc["k"] + 1, fc["n"] - fc["k"])) if fc["k"] < fc["n"] else 1.0
        row = {"n": len(x), "mean_t120": float(t.mean()), "look_CS": int((x.look_v == "CONFIRMED_STAT").sum()),
               "look_CAND": int((x.look_v == "CANDIDATE").sum()), "final_CS": fc, "ci95": [lb, hb],
               "share_look120": float((x["look_day"] == 120).mean())}
        JS["power"][f"{m}_b{b}"] = row
        P(f"  {m} {b}: {row['n']} | {row['mean_t120']:+.2f} | {row['look_CS']} | {row['look_CAND']} | "
          f"{fc['k']}/{fc['n']} = {100 * fc['p']:.1f}% [{100 * lb:.1f}; {100 * hb:.1f}] | {row['share_look120']:.2f}")


def main():
    gex()
    wl("hl")
    wl("liq")
    fams = [JS[f]["family"]["any_final_CS"]["p"] for f in ("gex", "hl", "liq")]
    ubs = [JS[f]["family"]["any_final_CS"]["ub95"] for f in ("gex", "hl", "liq")]
    allp = 1 - np.prod([1 - p for p in fams])
    allub = 1 - np.prod([1 - u for u in ubs])
    cand = [JS[f]["family"]["any_look_CS_or_CAND"]["p"] for f in ("gex", "hl", "liq")]
    JS["all8"] = {"any_final_CS": allp, "any_final_CS_ub_naive": allub, "any_look_CS_or_CAND": 1 - np.prod([1 - p for p in cand])}
    P(f"ALL 8 tests (families independent): any FINAL CS {100 * allp:.3f}% (UB from family UBs {100 * allub:.2f}%); "
      f"any look CS/CAND {100 * JS['all8']['any_look_CS_or_CAND']:.1f}%")
    power()
    open(os.path.join(HERE, "verify_loggers_amend3_r2_summary.txt"), "w").write("\n".join(OUT) + "\n")
    json.dump(JS, open(os.path.join(HERE, "verify_loggers_amend3_r2_summary.json"), "w"), indent=1, default=float)


if __name__ == "__main__":
    main()
