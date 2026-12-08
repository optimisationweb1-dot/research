"""verify_loggers_amend3: power of the A9r3 protocol at the scheduled look (day 120) and after the A9.9 replication,
on effects PLANTED by the verifier (own design), real Binance prices, REAL evaluate + run_all.confirmatory.
  G2 b   : gamma sign = sign(-(b * u + e)), u = standardized ln(next-4h RV / trailing 7-day median of 4h RV), e ~ N(0,1)
  G1 q   : with prob. q per snapshot the call / put walls of all three buckets sits at the next-1h high / low when it is a turn
  W1 a   : 8 of 30 wallets add a position worth a x 1e7 USD x (next 24h log return / 2%) + N(0, 1e7) noise (W1 flow, W2 level)
  L1/L2 q: after bars with a 1h adverse move > 1 sigma, with prob. q a 3e6 USD liquidation is added in the side whose
           NEXT 1h (L1) move reverses by > 0.8 sigma_1h (so reversals follow cascades more often)
    cd trading && OPENBLAS_NUM_THREADS=1 nice -n 15 python3 results/verify_loggers_amend3_power.py  -> _power.csv"""
import csv, math, os, shutil, sys, tempfile, time
import numpy as np, pandas as pd
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import verify_loggers_amend3_lib as A  # noqa: E402
import verify_loggers_amend2_r2_null as N2  # noqa: E402

V, C, R = A.V, A.C, A.R
DAY = pd.Timedelta(days=1)
LW = 364
PATH = os.path.join(HERE, "verify_loggers_amend3_power.csv")
STARTS = list(pd.date_range("2023-03-01", "2025-11-20", freq="25D", tz="UTC"))


def fut_rv_u(coin, scale=1.0):
    p = V.real_px(coin)
    r5 = np.log(p["close"]).diff()
    rv4 = (r5 ** 2).rolling(48).sum()
    u = np.log(rv4.shift(-48) / rv4.rolling(2016, min_periods=1000).median())
    return (u - u.mean()) / u.std()


def gex_world(kind, lev, t0, i):
    src = "BTC" if i % 2 == 0 else "ETH"
    sc = 1.0 if src == "BTC" else 20.0
    p = V.real_px(src)
    if kind == "G2":
        u = fut_rv_u(src)

        def gam(s, ts, b, px, rng):
            bb = (pd.DatetimeIndex(ts) + pd.Timedelta(minutes=5)).floor("5min")
            x = np.nan_to_num(u.reindex(bb).to_numpy())
            return np.where(lev * x + rng.normal(0, 1, len(x)) > 0, -1.0, 1.0)
        df = A.g_world("trend30", A.LM[i % 3], (src, sc), t0, LW, 21, plant={"gamma": gam})
    else:
        df = A.g_world("volreg", "round", (src, sc), t0, LW, 21)
        rng = V.rng_of("pw", kind, lev, t0.isoformat())
        bb = (pd.DatetimeIndex(df.index) + pd.Timedelta(minutes=5)).floor("5min")
        hi1 = (p["high"].rolling(12).max().shift(-12) * sc).reindex(bb).to_numpy()
        lo1 = (p["low"].rolling(12).min().shift(-12) * sc).reindex(bb).to_numpy()
        c0 = (p["close"] * sc).reindex(bb).to_numpy()
        c2 = (p["close"].shift(-24) * sc).reindex(bb).to_numpy()
        on = rng.random(len(df)) < lev
        for col, cond, val in (("call_wall", hi1 > np.maximum(c0, c2) * 1.002, hi1), ("put_wall", lo1 < np.minimum(c0, c2) * 0.998, lo1)):
            for bk in ("all", "0dte", "1dte"):
                k = f"deribit_BTC.{bk}.{col}"
                df[k] = np.where(on & cond, val, df[k].to_numpy())
    return df, {"BTC": (src, sc)}


def hl_world(lev, t0, i):
    tri = V.W_TRIPLES[i % 4]
    wd, alias = V.w_world("wrw", tri, t0, LW, 21)
    rng = V.rng_of("pwh", lev, t0.isoformat())
    for al, coin in alias.items():
        o = V.real_px(coin)["open"]
        b2 = (pd.DatetimeIndex(wd["ts"]) + pd.Timedelta(minutes=5)).floor("5min")
        fw = np.log(o.reindex(b2 + DAY).to_numpy() / o.reindex(b2).to_numpy())
        px = o.reindex(b2).to_numpy()
        usd = lev * 1e7 * np.nan_to_num(fw) / 0.02 + rng.normal(0, 1e7, len(fw))
        # positions change every 4 h only (a wallet re-sizes 6 times a day)
        blk = np.arange(len(fw)) // 16
        usd = pd.Series(usd).groupby(blk).transform("first").to_numpy()
        S = wd["szi"][al].copy()
        S[:, :8] += np.nan_to_num(usd / px)[:, None]
        wd["szi"][al] = S
        wd["val"][al] = (np.abs(S) * np.nan_to_num(px)[:, None]).astype(np.float32)
    szs = np.stack([wd["szi"][a] for a in C.PRIMARY_COINS])
    vals = np.stack([wd["val"][a] for a in C.PRIMARY_COINS]).astype(float)
    wd["npos"] = (szs != 0).sum(axis=0).astype(np.float32)
    wd["gross"] = vals.sum(axis=0).astype(np.float32)
    wd["net"] = (np.sign(szs) * vals).sum(axis=0).astype(np.float32)
    wd["two"] = ((szs > 0).any(axis=0) & (szs < 0).any(axis=0))
    return wd, {k: (v, 1.0) for k, v in alias.items()}


def liq_world(lev, t0, i):
    tri = V.L_TRIPLES[i % 4]
    ld, alias = V.l_world("hourmv", tri, t0, LW, 21)
    rng = V.rng_of("pwl", lev, t0.isoformat())
    extra = []
    for al, coin in alias.items():
        q = V.real_px(coin)
        q = q[(q.index >= t0 - 3 * DAY) & (q.index < t0 + LW * DAY)]
        cl = q["close"].to_numpy(float)
        r = np.r_[np.nan, np.diff(np.log(cl))]
        sig = pd.Series(r).shift(1).rolling(288, min_periods=144).std().to_numpy() * math.sqrt(12)
        past = np.r_[[np.nan] * 12, np.log(cl[12:] / cl[:-12])]
        fut = np.r_[np.log(cl[12:] / cl[:-12]), [np.nan] * 12]
        on = rng.random(len(cl)) < lev
        for side, m in (("long", (past < -sig) & (fut > 0.8 * sig)), ("short", (past > sig) & (fut < -0.8 * sig))):
            m = np.asarray(m & on & (q.index >= t0), bool)
            extra.append(pd.DataFrame({"t": q.index[m] + C.BAR - pd.Timedelta(seconds=10), "exchange": "binance",
                                       "symbol": f"{al}USDT", "side": side, "price": cl[m], "usd": 3e6}))
    e = pd.concat(extra, ignore_index=True)
    e["qty"], e["file_v"], e["lag_s"] = e["usd"] / e["price"], np.int8(2), 0.5
    ld = pd.concat([ld.astype({"exchange": str, "symbol": str, "side": str}), e[ld.columns]], ignore_index=True)
    ld = ld.sort_values("t", kind="stable").reset_index(drop=True)
    for col in ("exchange", "symbol", "side"):
        ld[col] = pd.Categorical(ld[col].astype(str), categories=sorted(ld[col].astype(str).unique()))
    return ld, {k: (v, 1.0) for k, v in alias.items()}


PLAN = [("G2", 0.15), ("G2", 0.3), ("G1", 0.3), ("G1", 0.6), ("W", 0.5), ("W", 1.0), ("L", 0.3), ("L", 0.1)]


def main():
    done = set()
    if os.path.exists(PATH):
        done = {(r["kind"], r["lev"], r["t0"]) for r in csv.DictReader(open(PATH))}
    for kind, lev in PLAN:
        for i, t0 in enumerate(STARTS):
            if kind == "L" and i % 4 and not (lev == 0.3 and i < 18 and i % 2 == 0):   # slow worlds: every 4th start (0.3: also the even starts done earlier)
                continue
            if (kind, str(lev), t0.isoformat()) in done:
                continue
            tw = time.time()
            fam = {"G2": "gex", "G1": "gex", "W": "hl", "L": "liq"}[kind]
            if fam == "gex":
                world, al = gex_world(kind, lev, t0, i)
            elif fam == "hl":
                world, al = hl_world(lev, t0, i)
            else:
                world, al = liq_world(lev, t0, i)
            V.install(fam, world)
            T0 = pd.Timestamp(V.first_record(fam, world))
            prices = V.AliasPrices(al, t0 - 70 * DAY, t0 + (LW + 7) * DAY)
            st = tempfile.mkdtemp(prefix="va3_pw_")
            ev = V.make_evaluate(fam, prices, os.path.join(st, fam), {})
            rows = []
            try:
                out = R.confirmatory({fam: {"inventory": {"t0": T0}}}, ev, st, prices, T0 + LW * DAY, secondary=False)
                for tid, sm in out["frozen"]["families"][fam]["tests"].items():
                    rp = sm.get("replication") or {}
                    rows.append({"kind": kind, "lev": lev, "t0": t0.isoformat(), "test": tid, "look_day": sm["look_day"],
                                 "look_v": sm["verdict"], "look_est": sm["conf"].get("est"), "look_t": sm["crit"]["t"],
                                 "rep_v": rp.get("verdict"), "final_v": sm["final"]["verdict"], "err": ""})
            except Exception as e:  # noqa: BLE001
                rows.append({"kind": kind, "lev": lev, "t0": t0.isoformat(), "test": "ERR", "err": f"{type(e).__name__}: {e}"})
            finally:
                shutil.rmtree(st, ignore_errors=True)
            new = not os.path.exists(PATH)
            with open(PATH, "a", newline="") as f:
                w = csv.DictWriter(f, fieldnames=["kind", "lev", "t0", "test", "look_day", "look_v", "look_est", "look_t",
                                                  "rep_v", "final_v", "err", "secs"])
                if new:
                    w.writeheader()
                for r in rows:
                    w.writerow({**r, "secs": round(time.time() - tw, 1)})
            print(kind, lev, f"{t0:%Y-%m-%d}", f"{time.time() - tw:.0f}s",
                  [(r["test"], str(r.get("look_v"))[:4], str(r.get("final_v"))[:4]) for r in rows], flush=True)


if __name__ == "__main__":
    main()
