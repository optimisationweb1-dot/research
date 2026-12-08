"""verify_loggers_amend3_r2: daily replay of the REAL daily job run_all.run (rules A9r4) over DAYS simulated days.

Own planted worlds (signals built from FUTURE prices, so hidden numbers would be far from zero if leaked), T0 2024-04-08:
  G2/G3: Deribit all-gamma negative when |next-1h return| of BTC is in the top 40% of its trailing 7-day distribution
         (look-ahead), noise world 'dd1' of verify_loggers_amend3_r2_lib otherwise
  G1/G4: 'all' walls moved onto the next-2h high / low; zero gamma onto the next-2h close
  W1/W2: 10 wallets add positions proportional to the NEXT 12h return (third verifier's w_world 'wmom' as the base)
  L1/L2: own 'rnd' liquidation world + 3e6 USD rows in 5m bars after which the 1h return exceeds 1 sigma (look-ahead)
On simulated day d the loaders see only records before `now` and prices only up to `now`; run_all.run(now = T0 + d days
+ 1 h, secondary=True); the frozen file persists between days. Scan per day (helpers of the fresh A9r3 verifier,
verify_loggers_amend3_replay.walk, imported read-only; checks below are own): every numeric leaf (and every number in a
string) under exploratory_results[fam] of each family the job marks hidden; est-like leaf names; MDE; section 3 rows of
hidden families incl. the MDE column; section 4 lines of hidden families with numbers.
    cd trading && OPENBLAS_NUM_THREADS=1 nice -n 15 python3 results/verify_loggers_amend3_r2_replay.py WORKDIR [DAYS]
-> results/verify_loggers_amend3_r2_replay.jsonl (resumable by day; reports of chosen days in WORKDIR)"""
import json, math, os, re, shutil, sys, time
import numpy as np, pandas as pd
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import verify_loggers_amend3_r2_lib as A  # noqa: E402
import verify_loggers_amend3_replay as P3  # noqa: E402  (walk / NowPrices pattern, read-only)

V, C, R, G, W, L = A.V, A.C, A.R, A.G, A.W, A.L
DAY = pd.Timedelta(days=1)
T0 = pd.Timestamp("2024-04-08", tz="UTC")
LEN = 145
STATE = P3.STATE
NUMRE = P3.NUMRE
EST_KEYS = set(R.HIDE_KEYS) | set(R.HIDE_EXTRA) | {"mean", "coef", "beta", "diff", "corr", "ret", "y15m", "y1h", "y4h",
                                                   "bounce", "hit", "share_pos", "q", "z", "effect"}


def planted():
    p = V.real_px("BTC")
    lc = np.log(p["close"])
    f1 = (lc.shift(-12) - lc).abs()
    thr = f1.shift(12).rolling(2016, min_periods=500).quantile(0.6)

    def gam(s, ts, b, px, rng):
        bb = (pd.DatetimeIndex(ts) + pd.Timedelta(minutes=5)).floor("5min")
        return np.where(f1.reindex(bb).to_numpy() > thr.reindex(bb).to_numpy(), -1.0, 1.0)
    df = A.g_world("dd1", "round", ("BTC", 1.0), T0, LEN, 3, plant=gam)
    bb = (pd.DatetimeIndex(df.index) + pd.Timedelta(minutes=5)).floor("5min")
    df["deribit_BTC.all.call_wall"] = p["high"].rolling(24).max().shift(-24).reindex(bb).to_numpy()
    df["deribit_BTC.all.put_wall"] = p["low"].rolling(24).min().shift(-24).reindex(bb).to_numpy()
    df["deribit_BTC.all.zero_gamma"] = p["close"].shift(-24).reindex(bb).to_numpy()
    wd, _ = V.w_world("wmom", ("BTC", "ETH", "SOL"), T0, LEN, 3)
    ts = wd["ts"]
    for c in C.PRIMARY_COINS:
        o = V.real_px(c)["open"]
        b2 = (pd.DatetimeIndex(ts) + pd.Timedelta(minutes=5)).floor("5min")
        fw = np.log(o.reindex(b2 + pd.Timedelta(hours=12)).to_numpy() / o.reindex(b2).to_numpy())
        px = o.reindex(b2).to_numpy()
        S = wd["szi"][c].copy()
        S[:, :10] += np.nan_to_num(4e7 * fw / px)[:, None]
        wd["szi"][c] = S
        wd["val"][c] = (np.abs(S) * np.nan_to_num(px)[:, None]).astype(np.float32)
    szs = np.stack([wd["szi"][a] for a in C.PRIMARY_COINS])
    vals = np.stack([wd["val"][a] for a in C.PRIMARY_COINS]).astype(float)
    wd["npos"] = (szs != 0).sum(axis=0).astype(np.float32)
    wd["gross"] = vals.sum(axis=0).astype(np.float32)
    wd["net"] = (np.sign(szs) * vals).sum(axis=0).astype(np.float32)
    wd["two"] = ((szs > 0).any(axis=0) & (szs < 0).any(axis=0))
    ld, _ = A.l_world("rnd", ("BTC", "ETH", "SOL"), T0, LEN, 3)
    extra = []
    for c in C.PRIMARY_COINS:
        q = V.real_px(c)
        q = q[(q.index >= T0 - 3 * DAY) & (q.index < T0 + LEN * DAY)]
        cl = q["close"].to_numpy(float)
        r = np.r_[np.nan, np.diff(np.log(cl))]
        sig = pd.Series(r).shift(1).rolling(288, min_periods=144).std().to_numpy() * math.sqrt(12)
        f = np.r_[np.log(cl[12:] / cl[:-12]), [np.nan] * 12]
        for side, m in (("long", f > 1.0 * sig), ("short", f < -1.0 * sig)):
            m = np.asarray(m & (q.index >= T0), bool)
            extra.append(pd.DataFrame({"t": q.index[m] + C.BAR - pd.Timedelta(seconds=10), "exchange": "binance",
                                       "symbol": f"{c}USDT", "side": side, "price": cl[m], "usd": 3e6}))
    e = pd.concat(extra, ignore_index=True)
    e["qty"], e["file_v"], e["lag_s"] = e["usd"] / e["price"], np.int8(2), 0.5
    ld = pd.concat([ld.astype({"exchange": str, "symbol": str, "side": str}), e[ld.columns]], ignore_index=True)
    ld = ld.sort_values("t", kind="stable").reset_index(drop=True)
    for col in ("exchange", "symbol", "side"):
        ld[col] = pd.Categorical(ld[col].astype(str), categories=sorted(ld[col].astype(str).unique()))
    return df, wd, ld


def install(df, wd, ld):
    wl = V.w_load_factory(wd)
    G.load = lambda folder: (df[df.index < STATE["now"]].copy(), {},
                             {"files": 1, "bad_lines": 0, "file_errors": 0, "bytes": 0,
                              **C.coverage(df.index[df.index < STATE["now"]], "900s")})
    W.load = lambda folder, coins, cutoff=None: wl(folder, coins, min(pd.Timestamp(cutoff), STATE["now"])
                                                   if cutoff is not None else STATE["now"])
    L.read_rows = lambda folder, stats: ld[ld["t"] < STATE["now"]].reset_index(drop=True).copy()
    prices = P3.NowPrices({c: (c, 1.0) for c in C.PRIMARY_COINS}, T0 - 70 * DAY, T0 + (LEN + 5) * DAY)
    C.Prices = lambda *a, **k: prices
    R.C.Prices = C.Prices


def check(d, js, text):
    hidden = js.get("hidden_before_look") or {}
    out = {"day": d, "hidden": hidden}
    leaves = {}
    for fam in ("gex", "hl", "liq"):
        lv = []
        P3.walk(js["exploratory_results"].get(fam), fam, lv)
        leaves[fam] = lv
    last = lambda p: re.sub(r"\[[^\]]*\]", "", p).split(".")[-1].replace("<str>", "")   # noqa: E731
    out["est_leaves"] = {f: sorted({p for p, _ in leaves[f] if last(p) in EST_KEYS}) for f in hidden}
    out["n_est_leaves_all"] = {f: sum(1 for p, _ in leaves[f] if last(p) in EST_KEYS) for f in leaves}
    out["leaf_keys"] = {f: sorted({last(p) for p, _ in leaves[f]}) for f in hidden}
    out["hidden_flags"] = {f: sum(1 for t in js["exploratory_results"][f].get("tests", []) +
                                  js["exploratory_results"][f].get("secondary", []) if t.get("hidden_conf")) for f in leaves}
    secs = re.split(r"\n## ", text)
    s3 = next((s for s in secs if s.startswith("3.")), "")
    s4 = next((s for s in secs if s.startswith("4.")), "")
    ids = {"gex": ("G1", "G2", "G3", "G4", "g."), "hl": ("W1", "W2", "w."), "liq": ("L1", "L2", "l.")}
    rows = [ln for ln in s3.splitlines() if ln.startswith("| ") and any(ln.startswith(f"| {i}") for f in hidden for i in ids[f])]
    bad = []
    for ln in rows:
        cells = [c.strip() for c in ln.strip("|").split("|")]
        if any(c not in (R.HIDDEN_CELL, "n/a", "—", "") for c in cells[2:9]):
            bad.append(ln[:200])
    out["s3_rows_hidden"], out["s3_bad"] = len(rows), bad
    fam_words = {"gex": ("GEX",), "hl": ("Киты",), "liq": ("Ликвидации", "Чувствительность", "лонг-каскады", "шорт-каскады")}
    s4l = [ln for ln in s4.splitlines() if any(w in ln for f in hidden for w in fam_words[f])]
    out["s4_lines"] = [(ln[:110], NUMRE.findall(ln)) for ln in s4l]
    fz = js["confirmatory"].get("families", {})
    out["frozen"] = {tid: [s.get("verdict"), (s.get("final") or {}).get("verdict"), (s.get("final") or {}).get("look_verdict"),
                           s.get("rules")]
                     for f in fz.values() for tid, s in (f.get("tests") or {}).items() if tid[0] in "GWL" and tid[1].isdigit()}
    out["s2"] = next((s for s in secs if s.startswith("2.")), "")[:2500]
    out["verdict_words_outside_s2"] = sum(len(re.findall(r"CONFIRMED_STAT|CANDIDATE", s))
                                          for s in secs[1:] if not s.startswith(("1.", "2.")))
    return out


def main():
    work = sys.argv[1]
    days = int(sys.argv[2]) if len(sys.argv) > 2 else 136
    os.makedirs(work, exist_ok=True)
    state = os.path.join(work, "state")
    outp = os.path.join(HERE, "verify_loggers_amend3_r2_replay.jsonl")
    done = set()
    if os.path.exists(outp):
        done = {json.loads(x)["day"] for x in open(outp)}
    if not done:
        shutil.rmtree(state, ignore_errors=True)
    os.makedirs(state, exist_ok=True)
    install(*planted())
    for d in range(1, days + 1):
        if d in done:
            continue
        STATE["now"] = T0 + d * DAY + pd.Timedelta(hours=1)
        t = time.time()
        res, text = R.run(state=state, prices_src="verifier", secondary=True, quiet=True, now=STATE["now"])
        js = json.load(open(os.path.join(state, "analysis_report.json")))
        row = check(d, js, text)
        row["secs"] = round(time.time() - t, 1)
        with open(outp, "a") as f:
            f.write(json.dumps(row, ensure_ascii=False, default=str) + "\n")
        if d in (100, 109, 110, 116, 122, 123, 124, 130, days):
            shutil.copy(os.path.join(state, "analysis_report.md"), os.path.join(work, f"report_d{d}.md"))
            shutil.copy(os.path.join(state, "analysis_report.json"), os.path.join(work, f"report_d{d}.json"))
        print(d, row["secs"], "hid", list(row["hidden"]), "est", {f: len(v) for f, v in row["est_leaves"].items()},
              "s3bad", len(row["s3_bad"]), "frozen", row["frozen"], flush=True)


if __name__ == "__main__":
    main()
