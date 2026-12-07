"""Key loggers_amend3, F14 pilot 2 (run before the A9.16 text; csv merged into loggers_amend3_pilot_verdict.csv): look verdict (day 120) of G2 with variants none / wkd / dow through gex_eval.regime_test (real placebo,
real verdict) with the fit function swapped. Null gamma only."""
import os, sys, time, numpy as np, pandas as pd
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import loggers_amend3_pilot_tonly as pilot
X, G, C = pilot.X, pilot.G, pilot.C

def run(model, t0, coin, seed=3):
    rng = np.random.default_rng(X.seed_of("pilot", model, t0.isoformat(), coin, seed))
    cut = t0 + pd.Timedelta(days=120)
    ts = pd.date_range(t0, cut - pd.Timedelta(minutes=15), freq="15min") + pd.Timedelta(seconds=120)
    p = X.px_slice(coin, t0 - pd.Timedelta(days=40), cut + pd.Timedelta(hours=6))
    s = pilot.sign(model, ts, p, rng)
    df = pd.DataFrame({"deribit_BTC.all.net": s * np.abs(rng.normal(25e6, 8e6, len(ts)))}, index=ts)
    px = X._gpx(p, df)
    hist = p[(p.index >= (t0 - G.HIST_PAD).floor("5min")) & (p.index <= px.index[-1])]
    fr = X._window(G.regime_frame(df, px, "deribit_BTC.all.net", 48, hist=hist), cut, False)
    out = {"model": model, "t0": t0, "coin": coin}
    for v in ("none", "wkd", "dow"):
        f = pilot.prep(v)
        G._PILOT = f
        r = G.regime_test("G2", "", fr, df.index[0], df.index[-1], f, G.ECON_RV, 48)
        cf = r.get("conf") or {}
        out[f"{v}_v"] = r["verdict"]; out[f"{v}_t"] = cf.get("t_day"); out[f"{v}_p"] = cf.get("p")
    return out

if __name__ == "__main__":
    k, n = int(sys.argv[1]), int(sys.argv[2])
    jobs = []
    for coin, off in (("BTC", 0), ("ETH", 5)):
        for t0 in X.starts(125, 10, coins=(coin,)):
            for m in ("markov", "wkend", "fri24", "mech7", "mechvol"):
                jobs.append((m, t0 + pd.Timedelta(days=off), coin))
    jobs = jobs[k::n]
    rows, t_s = [], time.time()
    for i, j in enumerate(jobs):
        rows.append(run(*j))
        if i % 100 == 0:
            print(i, len(jobs), f"{time.time()-t_s:.0f}s", flush=True)
    pd.DataFrame(rows).to_csv(f"/home/user/research/trading/results/loggers_amend3_pilot_verdict_w{k}.csv", index=False)
    print("done", time.time() - t_s)
