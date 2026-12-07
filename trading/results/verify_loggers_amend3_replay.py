"""verify_loggers_amend3: daily replay of the REAL daily job run_all.run over 136 simulated days (A9r3 code).

Worlds with strong PLANTED effects of the verifier's own design (signals built from FUTURE prices, so the hidden
numbers are far from zero and a leak would be visible), collected day by day: on simulated day d the loaders see only
records before `now` and prices only up to `now`. run_all.run(now = T0 + d days + 1 h, secondary=True) once per day;
the frozen file persists between days.
  G2: Deribit all-gamma negative when the NEXT 4h realized variance of BTC exceeds its trailing 7-day median (look-ahead)
  G1: the 'all' call / put walls are moved onto the high / low of the NEXT 1h when that extreme is a local turn
  W1/W2: 8 wallets add a coin position proportional to the NEXT 24h return
  L1/L2: extra 2.5e6 USD long (short) liquidation rows in 5m bars after which price RISES (FALLS) > 1.2 sigma_1h in 1 h
Recursive scan per day of analysis_report.json: every numeric leaf (and every number inside a string) under
exploratory_results[fam] for each family the job itself marks hidden; markdown: numbers on the section 3 / 4 lines of
hidden families. -> results/verify_loggers_amend3_replay.jsonl (+ chosen reports in WORKDIR)
    cd trading && OPENBLAS_NUM_THREADS=1 nice -n 15 python3 results/verify_loggers_amend3_replay.py WORKDIR [DAYS]"""
import json, math, os, re, shutil, sys, time
import numpy as np, pandas as pd
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import verify_loggers_amend3_lib as A  # noqa: E402

V, C, R, G, W, L = A.V, A.C, A.R, A.G, A.W, A.L
DAY = pd.Timedelta(days=1)
T0 = pd.Timestamp("2025-03-03", tz="UTC")
LEN = 140
STATE = {"now": None}
NUMRE = re.compile(r"(?<![\w.:-])[-+−]?\d+(?:[.,]\d+)?%?")


class NowPrices(V.AliasPrices):
    def get(self, base, start, end):
        end = min(pd.Timestamp(end), STATE["now"].floor("5min") - C.BAR)
        return super().get(base, start, end)


def planted():
    p = V.real_px("BTC")
    r5 = np.log(p["close"]).diff()
    rvf = (r5 ** 2).rolling(48).sum().shift(-48)
    med = (r5 ** 2).rolling(48).sum().rolling(2016, min_periods=1000).median()

    def gam(s, ts, b, px, rng):
        bb = (pd.DatetimeIndex(ts) + pd.Timedelta(minutes=5)).floor("5min")
        return np.where(rvf.reindex(bb).to_numpy() > med.reindex(bb).to_numpy(), -1.0, 1.0)
    df = A.g_world("trend30", "round", ("BTC", 1.0), T0, LEN, 7, plant={"gamma": gam})
    # G1: walls onto the next-1h extreme when it is a turning point (high above both the current and the +2h close)
    bb = (pd.DatetimeIndex(df.index) + pd.Timedelta(minutes=5)).floor("5min")
    hi1 = p["high"].rolling(12).max().shift(-12).reindex(bb).to_numpy()
    lo1 = p["low"].rolling(12).min().shift(-12).reindex(bb).to_numpy()
    c2 = p["close"].shift(-24).reindex(bb).to_numpy()
    c0 = p["close"].reindex(bb).to_numpy()
    cw, pw = df["deribit_BTC.all.call_wall"].to_numpy(), df["deribit_BTC.all.put_wall"].to_numpy()
    df["deribit_BTC.all.call_wall"] = np.where(hi1 > np.maximum(c0, c2) * 1.003, hi1, cw)
    df["deribit_BTC.all.put_wall"] = np.where(lo1 < np.minimum(c0, c2) * 0.997, lo1, pw)
    wd, _ = V.w_world("wrw", ("BTC", "ETH", "SOL"), T0, LEN, 7)
    ts = wd["ts"]
    for c in C.PRIMARY_COINS:
        o = V.real_px(c)["open"]
        b2 = (pd.DatetimeIndex(ts) + pd.Timedelta(minutes=5)).floor("5min")
        fw = np.log(o.reindex(b2 + DAY).to_numpy() / o.reindex(b2).to_numpy())
        px = o.reindex(b2).to_numpy()
        S = wd["szi"][c].copy()
        S[:, :8] += np.nan_to_num(3e7 * fw / px)[:, None]
        wd["szi"][c] = S
        wd["val"][c] = (np.abs(S) * np.nan_to_num(px)[:, None]).astype(np.float32)
    szs = np.stack([wd["szi"][a] for a in C.PRIMARY_COINS])
    vals = np.stack([wd["val"][a] for a in C.PRIMARY_COINS]).astype(float)
    wd["npos"] = (szs != 0).sum(axis=0).astype(np.float32)
    wd["gross"] = vals.sum(axis=0).astype(np.float32)
    wd["net"] = (np.sign(szs) * vals).sum(axis=0).astype(np.float32)
    wd["two"] = ((szs > 0).any(axis=0) & (szs < 0).any(axis=0))
    ld, _ = V.l_world("pdl", ("BTC", "ETH", "SOL"), T0, LEN, 7)
    extra = []
    for c in C.PRIMARY_COINS:
        q = V.real_px(c)
        q = q[(q.index >= T0 - 3 * DAY) & (q.index < T0 + LEN * DAY)]
        cl = q["close"].to_numpy(float)
        r = np.r_[np.nan, np.diff(np.log(cl))]
        sig = pd.Series(r).shift(1).rolling(288, min_periods=144).std().to_numpy() * math.sqrt(12)
        f1 = np.r_[np.log(cl[12:] / cl[:-12]), [np.nan] * 12]
        for side, m in (("long", f1 > 1.2 * sig), ("short", f1 < -1.2 * sig)):
            m = np.asarray(m & (q.index >= T0), bool)
            extra.append(pd.DataFrame({"t": q.index[m] + C.BAR - pd.Timedelta(seconds=10), "exchange": "binance",
                                       "symbol": f"{c}USDT", "side": side, "price": cl[m], "usd": 2.5e6}))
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
    prices = NowPrices({c: (c, 1.0) for c in C.PRIMARY_COINS}, T0 - 70 * DAY, T0 + (LEN + 5) * DAY)
    C.Prices = lambda *a, **k: prices
    R.C.Prices = C.Prices


def walk(o, path, out):
    if isinstance(o, dict):
        for k, v in o.items():
            walk(v, f"{path}.{k}", out)
    elif isinstance(o, list):
        for i, v in enumerate(o):
            key = v.get("id") if isinstance(v, dict) and "id" in v else "[]"
            walk(v, f"{path}[{key}]", out)
    elif isinstance(o, bool) or o is None:
        return
    elif isinstance(o, (int, float)):
        if isinstance(o, float) and not math.isfinite(o):
            return
        out.append((path, o))
    elif isinstance(o, str):
        for m in NUMRE.findall(o):
            out.append((path + "<str>", m))


def check(d, js, text):
    hidden = js.get("hidden_before_look") or {}
    out = {"day": d, "hidden": hidden}
    leaves = {}
    for fam in hidden:
        lv = []
        walk(js["exploratory_results"].get(fam), fam, lv)
        leaves[fam] = lv
    est_re = re.compile(r"\.(est|t|t_day|t_week|p|p_floor|sd|placebo_t_mean|mean|ret|y15m|y1h|y4h|rev_real|rev_plac|coef|"
                        r"beta|diff|real_vs0|follow_full|corr)(\.|$|<)")
    out["n_numeric_leaves"] = {f: len(v) for f, v in leaves.items()}
    out["est_like_leaves"] = {f: sorted({p for p, _ in v if est_re.search(p)}) for f, v in leaves.items()}
    # distinct leaf keys (last component) per hidden family, for the report
    out["leaf_keys"] = {f: sorted({re.sub(r"\[[^\]]*\]", "[]", p).split(".")[-1] for p, _ in v}) for f, v in leaves.items()}
    out["string_numbers"] = {f: sorted({p for p, _ in v if p.endswith("<str>")})[:40] for f, v in leaves.items()}
    secs = re.split(r"\n## ", text)
    s3 = next((s for s in secs if s.startswith("3.")), "")
    s4 = next((s for s in secs if s.startswith("4.")), "")
    ids = {"gex": ("G1", "G2", "G3", "G4", "g."), "hl": ("W1", "W2", "w."), "liq": ("L1", "L2", "l.")}
    md = []
    for line in s3.splitlines():
        if line.startswith("| ") and any(line.startswith(f"| {i}") for f in hidden for i in ids[f]):
            cells = [c.strip() for c in line.strip("|").split("|")]
            # columns: id | n | est(all) | t_day | t_week | EXP | last40 | t last40 | MDE | status
            md.append({"line": line[:160], "est_cells": cells[2:8]})
    out["s3_rows_hidden_fams"] = len(md)
    out["s3_est_cells_not_hidden"] = [m["line"] for m in md if any(c not in (R.HIDDEN_CELL, "n/a", "—", "") for c in m["est_cells"])]
    fam_words = {"gex": ("GEX",), "hl": ("Киты",), "liq": ("Ликвидации", "Чувствительность", "лонг-каскады", "шорт-каскады")}
    s4l = [ln for ln in s4.splitlines() if any(w in ln for f in hidden for w in fam_words[f])]
    out["s4_lines_hidden_fams"] = s4l
    out["s4_numbers"] = [(ln[:90], NUMRE.findall(ln)) for ln in s4l]
    fz = js["confirmatory"].get("families", {})
    out["frozen"] = {tid: [s.get("verdict"), (s.get("final") or {}).get("verdict"), (s.get("final") or {}).get("look_verdict")]
                     for f in fz.values() for tid, s in (f.get("tests") or {}).items() if tid[0] in "GWL" and tid[1].isdigit()}
    out["verdict_words_outside_s2"] = sum(len(re.findall(r"CONFIRMED_STAT|CANDIDATE", s))
                                          for s in secs[1:] if not s.startswith(("1.", "2.")))
    out["s1"] = next((s for s in secs if s.startswith("1.")), "")[:1500]
    return out


def main():
    work = sys.argv[1]
    days = int(sys.argv[2]) if len(sys.argv) > 2 else 136
    os.makedirs(work, exist_ok=True)
    state = os.path.join(work, "state")
    outp = os.path.join(HERE, "verify_loggers_amend3_replay.jsonl")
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
        print(d, row["secs"], "hid", list(row["hidden"]), "estlike", {f: len(v) for f, v in row["est_like_leaves"].items()},
              "s3bad", len(row["s3_est_cells_not_hidden"]), "frozen", row["frozen"], flush=True)


if __name__ == "__main__":
    main()
