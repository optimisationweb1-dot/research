"""Key loggers_amend3, F14 pilot (design choice for F14, before the prereg text): t of G2 at look day 120 (CONF t_day and full t_day), no placebo,
for calendar variants none / weekend dummy / day-of-week dummies. Null gamma signs only (no information about future)."""
import os, sys, time
import numpy as np, pandas as pd
TR = "/home/user/research/trading"
sys.path.insert(0, TR); sys.path.insert(0, TR + "/results")
import verify_loggers_amend2_lib as X
from live.analysis import common as C, gex_eval as G

def sign(model, ts, p, rng):
    if model in ("wkend", "fri24"):
        how = ts.dayofweek * 24 + ts.hour
        if model == "wkend":
            s = np.where(how >= 4 * 24 + 8, -1.0, 1.0)
        else:
            s = np.where((how >= 4 * 24 + 8) & (how < 5 * 24 + 8), -1.0, 1.0)
        blk = np.arange(len(ts)) // 24
        flip = rng.random(blk.max() + 1) < 0.15
        return np.where(flip[blk], -s, s)
    return X.gamma_sign(model, ts, p, rng)

def prep(variant):
    def f(fr, col="neg"):
        fr = fr.copy()
        dow = pd.DatetimeIndex(fr["t"]).dayofweek.to_numpy()
        base = G._rv_prep(fr, col)
        # rebuild with extra columns
        with np.errstate(divide="ignore", invalid="ignore"):
            y = np.log(fr["rv_f"].to_numpy(float))
            rest = [np.log(fr["rv_b"].to_numpy(float)), np.log(fr["rv_b24"].to_numpy(float)),
                    np.log(fr["rv_b7d"].to_numpy(float)), fr["below7"].to_numpy(float)]
        slots = sorted(fr["slot"].unique())[1:]
        rest += [(fr["slot"].to_numpy() == s).astype(float) for s in slots]
        if variant == "wkd":
            rest.append((dow >= 5).astype(float))
        elif variant == "dow":
            rest += [(dow == d).astype(float) for d in sorted(set(dow))[1:]]
        rest = np.column_stack(rest); rest[~np.isfinite(rest)] = np.nan; y[~np.isfinite(y)] = np.nan
        neg, t = fr[col].to_numpy(float), pd.DatetimeIndex(fr["t"])
        def fit(shift=0, est_only=False):
            x = np.roll(neg, shift) if shift else neg
            return C.ols_cluster(np.column_stack([x, rest]), y, t, est_only=est_only)
        return fit
    return f

def run(model, t0, coin, seed=3):
    rng = np.random.default_rng(X.seed_of("pilot", model, t0.isoformat(), coin, seed))
    cut = t0 + pd.Timedelta(days=120)
    ts = pd.date_range(t0, cut - pd.Timedelta(minutes=15), freq="15min") + pd.Timedelta(seconds=120)
    p = X.px_slice(coin, t0 - pd.Timedelta(days=40), cut + pd.Timedelta(hours=6))
    s = sign(model, ts, p, rng)
    df = pd.DataFrame({"deribit_BTC.all.net": s * np.abs(rng.normal(25e6, 8e6, len(ts)))}, index=ts)
    px = X._gpx(p, df)
    hist = p[(p.index >= (t0 - G.HIST_PAD).floor("5min")) & (p.index <= px.index[-1])]
    fr = X._window(G.regime_frame(df, px, "deribit_BTC.all.net", 48, hist=hist), cut, False)
    t1 = df.index[-1]
    part = C.part_of(fr["t"], t0, t1, pd.Timedelta(hours=4))
    out = {"model": model, "t0": t0, "coin": coin}
    wk = (pd.DatetimeIndex(fr["t"]).dayofweek >= 5).astype(float)
    ok = fr["neg"].notna()
    out["phi_wkd"] = G._phi(fr["neg"], wk)
    for v in ("none", "wkd", "dow"):
        for name, sub in (("full", fr), ("conf", fr[part == "CONF"]), ("exp", fr[part == "EXP"])):
            st = prep(v)(sub.reset_index(drop=True))()
            out[f"{v}_{name}_t"] = st["t_day"]; out[f"{v}_{name}_est"] = st["est"]
    return out

if __name__ == "__main__":
    k, n = int(sys.argv[1]), int(sys.argv[2])
    rows = []
    jobs = []
    for coin, off in (("BTC", 0), ("ETH", 5)):
        for t0 in X.starts(125, 10, coins=(coin,)):
            for m in ("markov", "wkend", "fri24", "mech7", "mechvol"):
                jobs.append((m, t0 + pd.Timedelta(days=off), coin))
    jobs = jobs[k::n]
    t_s = time.time()
    for i, (m, t0, coin) in enumerate(jobs):
        rows.append(run(m, t0, coin))
        if i % 50 == 0:
            print(i, len(jobs), f"{time.time()-t_s:.0f}s", flush=True)
            pd.DataFrame(rows).to_csv(f"/home/user/research/trading/results/loggers_amend3_pilot_tonly_w{k}.csv", index=False)
    pd.DataFrame(rows).to_csv(f"/home/user/research/trading/results/loggers_amend3_pilot_tonly_w{k}.csv", index=False)
    print("done", time.time() - t_s)
