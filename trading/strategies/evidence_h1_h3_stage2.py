"""Stage 2 (bt.engine, with costs) of the evidence_h1_h3 study. Pre-registration: research/evidence_h1_h3_prereg.md.

Only variants that passed Stage 1 on IS (results/evidence_h1_h3_stage1_<hyp>_IS.json -> stage1_pass) are
run. For each passed variant the candidate config is k = 1.0 with the variant's own hold; the neighbour
grid (k x hold) of the same class / same M is run for the robustness criterion.

    cd trading
    python3 -m strategies.evidence_h1_h3_stage2 --hyp H1 --is-only     # plumbing check, bars < 2025-01-01 only
    python3 -m strategies.evidence_h1_h3_stage2 --hyp H1               # the one full read (IS / OOS / FWD)
    python3 -m strategies.evidence_h1_h3_stage2 --hyp H3

Output: results/evidence_h1_h3_stage2_<hyp>.json ; trades: data/evidence_h1_h3/trades_<hyp>.parquet (gitignored)
"""
import argparse
import json
import os
import time
from concurrent.futures import ProcessPoolExecutor

import numpy as np
import pandas as pd

from bt.data import ROOT, load
from bt.engine import FWD_START, IS_END, check_lookahead, simulate
from bt.runner import COST_SCENARIOS

from . import evidence_h1_h3_strats as S
from .evidence_h1_h3_common import MAIN10, RESULTS, rnd, trade_stats

TRADES_DIR = os.path.join(ROOT, "evidence_h1_h3")
K_GRID = (0.5, 1.0, 1.5)
K_MAIN = 1.0
SPEC = {
    "H1": {"fn": "h1_fade", "tf": "5m", "holds": (30, 60, 120), "hold_key": "hold_min", "core": ["BTCUSDT", "ETHUSDT"]},
    "H3": {"fn": "h3_qflow", "tf": "1m", "holds": (4, 8, 12), "hold_key": "hold_h",
           "core": ["BTCUSDT", "ETHUSDT", "XRPUSDT", "SOLUSDT", "DOGEUSDT", "ADAUSDT"]},
}


def passed_variants(hyp):
    p = json.load(open(os.path.join(RESULTS, f"evidence_h1_h3_stage1_{hyp}_IS.json")))["stage1_pass"]
    return [v for v, r in p.items() if r["pass"]]


def variant_params(hyp, vid):
    """Stage 1 variant id -> (fixed params, hold of the candidate)."""
    parts = vid.split("-")
    if hyp == "H1":                      # H1-A-FRI-60 / H1-B-ALL-30 ...
        fam, cls, hold = parts[1], parts[2], int(parts[3])
        if fam not in ("A", "B"):
            raise NotImplementedError(f"{vid}: only fade variants are implemented (no other family passed)")
        return {"cls": cls, "pre_min": 60 if fam == "A" else 30}, hold
    if parts[1] == "VW":
        raise NotImplementedError(f"{vid}: VW signal did not pass Stage 1")
    return {"M": int(parts[1][1:])}, int(parts[2][1:])


def cfg_name(hyp, fixed, hold, k):
    f = "_".join(f"{a}{b}" for a, b in sorted(fixed.items()))
    return f"{hyp}_{f}_hold{hold}_k{k}"


def _job(args):
    hyp, sym, groups, end = args
    spec = SPEC[hyp]
    fn = getattr(S, spec["fn"])
    df = load(sym, spec["tf"], end=end)
    out = []
    for fixed in groups:
        for hold in spec["holds"]:
            for k in K_GRID:
                params = dict(fixed, k=k, **{spec["hold_key"]: hold})
                if hyp == "H1":
                    params["calendar"] = "ETH" if sym.startswith("ETH") else "BTC"
                sig = fn(df, **params)
                for cname, costs in COST_SCENARIOS.items():
                    tr = simulate(df, sig, costs, S.hold_bars(fn, params), None, sym)
                    if len(tr):
                        tr["cfg"], tr["cost"], tr["hold"], tr["k"] = cfg_name(hyp, fixed, hold, k), cname, hold, k
                        out.append(tr)
    return pd.concat(out, ignore_index=True) if out else pd.DataFrame()


def funding_bps(tr):
    """Funding paid(-)/received(+) over each trade in bps of notional: -dir * sum(rate) for stamps in
    (t_entry, t_exit]. NaN when the funding cache does not cover the trade (stale after 2026-11-30)."""
    out = np.full(len(tr), np.nan)
    for sym, g in tr.groupby("symbol"):
        fr = pd.read_parquet(os.path.join(ROOT, "funding", f"{sym}.parquet")).sort_values("ts")
        t = pd.DatetimeIndex(fr["ts"]).tz_convert("UTC").as_unit("ns").asi8
        cs = np.concatenate([[0.0], np.cumsum(fr["funding"].to_numpy(float))])
        a = np.searchsorted(t, pd.DatetimeIndex(g["t_entry"]).as_unit("ns").asi8, side="right")
        b = np.searchsorted(t, pd.DatetimeIndex(g["t_exit"]).as_unit("ns").asi8, side="right")
        f = -g["dir"].to_numpy(float) * (cs[b] - cs[a]) * 1e4
        covered = pd.DatetimeIndex(g["t_exit"]).as_unit("ns").asi8 <= t[-1] + 8 * 3600 * 10 ** 9
        out[tr.index.get_indexer(g.index)] = np.where(covered, f, np.nan)
    return out


def split_stats(tr):
    te = tr["t_entry"]
    parts = {"IS": tr[te < IS_END], "OOS": tr[(te >= IS_END) & (te < FWD_START)], "FWD": tr[te >= FWD_START]}
    out = {}
    for name, x in parts.items():
        s = trade_stats(x)
        if len(x):
            by = x.groupby("symbol")["R"].mean()
            s["symbols_pos"] = int((by > 0).sum())
            s["symbols_n"] = int(len(by))
            s["by_symbol_avg_R"] = {k[:-4]: rnd(v, 3) for k, v in by.items()}
            if "fund_bps" in x:
                s["avg_funding_bps"] = rnd(x["fund_bps"].mean(), 2)
                s["funding_covered_pct"] = rnd(100 * x["fund_bps"].notna().mean(), 1)
        out[name] = s
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--hyp", choices=["H1", "H3"], required=True)
    ap.add_argument("--is-only", action="store_true", help="plumbing check on bars before 2025-01-01")
    ap.add_argument("--workers", type=int, default=2)
    a = ap.parse_args()
    hyp, spec = a.hyp, SPEC[a.hyp]
    tag = f"{hyp}_ISONLY" if a.is_only else hyp
    path = os.path.join(RESULTS, f"evidence_h1_h3_stage2_{tag}.json")
    if os.path.exists(path) and not a.is_only:
        raise SystemExit(f"{path} exists: OOS/FWD are read once")
    passed = passed_variants(hyp)
    if not passed:
        raise SystemExit("no variant passed Stage 1: Stage 2 is not run")
    cand, groups = {}, []
    for vid in passed:
        fixed, hold = variant_params(hyp, vid)
        cand[vid] = cfg_name(hyp, fixed, hold, K_MAIN)
        if fixed not in groups:
            groups.append(fixed)
    end = "2025-01-01" if a.is_only else None
    t0 = time.time()
    # look-ahead check of the candidate configs on BTC
    fn = getattr(S, spec["fn"])
    df0 = load("BTCUSDT", spec["tf"], end=end)
    la = {}
    for vid in passed:
        fixed, hold = variant_params(hyp, vid)
        la[vid] = bool(check_lookahead(fn, df0, dict(fixed, k=K_MAIN, **{spec["hold_key"]: hold})))
    del df0
    with ProcessPoolExecutor(a.workers) as ex:
        parts = list(ex.map(_job, [(hyp, s, groups, end) for s in MAIN10]))
    tr = pd.concat([p for p in parts if len(p)], ignore_index=True)
    if hyp == "H3":
        tr["fund_bps"] = funding_bps(tr)
    os.makedirs(TRADES_DIR, exist_ok=True)
    tr.to_parquet(os.path.join(TRADES_DIR, f"trades_{tag}.parquet"), index=False)
    universes = {"core": spec["core"], "main10": MAIN10, "non_core": [s for s in MAIN10 if s not in spec["core"]]}
    res = {"hyp": hyp, "is_only": a.is_only, "passed_stage1": passed, "candidates": cand, "check_lookahead": la,
           "costs": {k: vars(v) for k, v in COST_SCENARIOS.items()}, "universes": universes, "configs": {}}
    for cfg, g in tr.groupby("cfg"):
        res["configs"][cfg] = {"hold": int(g["hold"].iloc[0]), "k": float(g["k"].iloc[0]),
                               "exit_reasons_base": g[g["cost"] == "base"]["reason"].value_counts().to_dict()}
        for uname, syms in universes.items():
            for cname in COST_SCENARIOS:
                x = g[(g["cost"] == cname) & g["symbol"].isin(syms)]
                res["configs"][cfg][f"{uname}_{cname}"] = split_stats(x)
    res["seconds"] = round(time.time() - t0, 1)
    res["run_utc"] = pd.Timestamp.now(tz="UTC").strftime("%Y-%m-%dT%H:%M:%SZ")
    with open(path, "w") as f:
        json.dump(res, f, indent=1, default=str)
    print("saved", path, res["seconds"], "s", "lookahead ok:", la)
    for vid, cfg in cand.items():
        for u in ("core", "main10"):
            for cname in COST_SCENARIOS:
                st = res["configs"][cfg][f"{u}_{cname}"]
                print(vid, cfg, u, cname, {k: (v.get("n"), v.get("avg_R"), v.get("t_day")) for k, v in st.items()})


if __name__ == "__main__":
    main()
