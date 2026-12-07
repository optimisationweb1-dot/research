"""Daily replay of the REAL daily job (run_all.run) over 136 simulated days, third verifier (verify_loggers_amend2_r2).

Worlds with a strong PLANTED effect (signals built from FUTURE prices, so a would-be verdict exists for G2, W1/W2,
L1/L2), collected day by day: on simulated day d the loaders see only records before `now` and prices only up to
`now` (physical collection). run_all.run is called once per day with now = T0 + d days + 1 h, secondary=True
(production default), the frozen file persists between days. Checks per day are written to
results/verify_loggers_amend2_r2_replay.jsonl; report/JSON of chosen days are kept in the scratch folder.

    cd trading && OPENBLAS_NUM_THREADS=1 nice -n 15 python3 results/verify_loggers_amend2_r2_replay.py WORKDIR [DAYS]
"""
import json
import math
import os
import re
import shutil
import sys
import time

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import verify_loggers_amend2_r2_lib as V  # noqa: E402

C, R, G, W, L = V.C, V.R, V.G, V.W, V.L
DAY = pd.Timedelta(days=1)
T0 = pd.Timestamp("2025-05-01", tz="UTC")
LEN = 140
STATE = {"now": None}


class NowPrices(V.AliasPrices):
    def get(self, base, start, end):
        end = min(pd.Timestamp(end), STATE["now"].floor("5min") - C.BAR)
        return super().get(base, start, end)


def cheat_worlds():
    # G2: gamma negative when the NEXT 4h realized variance is above its trailing 7-day median (look-ahead signal)
    df, _ = V.g_world("mkvlong", "pivot", ("BTC", 1.0), T0, LEN, 3)
    p = V.real_px("BTC")
    r5 = np.log(p["close"]).diff()
    rvf = (r5 ** 2).rolling(48).sum().shift(-48)
    med = (r5 ** 2).rolling(48).sum().rolling(2016, min_periods=1000).median()
    b = (pd.DatetimeIndex(df.index) + pd.Timedelta(minutes=5)).floor("5min")
    neg = rvf.reindex(b).to_numpy() > med.reindex(b).to_numpy()
    df["deribit_BTC.all.net"] = np.where(neg, -1.0, 1.0) * np.abs(df["deribit_BTC.all.net"].to_numpy())
    # W1/W2: ten wallets add a position proportional to the NEXT 24h return (look-ahead)
    wd, _ = V.w_world("wrw", ("BTC", "ETH", "SOL"), T0, LEN, 3)
    ts = wd["ts"]
    for c in C.PRIMARY_COINS:
        q = V.real_px(c)
        o = q["open"]
        bb = (pd.DatetimeIndex(ts) + pd.Timedelta(minutes=5)).floor("5min")
        fw = np.log(o.reindex(bb + DAY).to_numpy() / o.reindex(bb).to_numpy())
        px = o.reindex(bb).to_numpy()
        add = np.nan_to_num(4e7 * fw / px)
        S = wd["szi"][c].copy()
        S[:, :10] += add[:, None]
        wd["szi"][c] = S
        wd["val"][c] = (np.abs(S) * np.nan_to_num(px)[:, None]).astype(np.float32)
    szs = np.stack([wd["szi"][a] for a in C.PRIMARY_COINS])
    vals = np.stack([wd["val"][a] for a in C.PRIMARY_COINS]).astype(float)
    wd["npos"] = (szs != 0).sum(axis=0).astype(np.float32)
    wd["gross"] = vals.sum(axis=0).astype(np.float32)
    wd["net"] = (np.sign(szs) * vals).sum(axis=0).astype(np.float32)
    wd["two"] = ((szs > 0).any(axis=0) & (szs < 0).any(axis=0))
    # L1/L2: a large long (short) liquidation in bars after which the price RISES (falls) by > 1.5 sigma_1h in 1h
    ld, _ = V.l_world("hourmv", ("BTC", "ETH", "SOL"), T0, LEN, 3)
    extra = []
    for c in C.PRIMARY_COINS:
        q = V.real_px(c)
        q = q[(q.index >= T0 - 3 * DAY) & (q.index < T0 + LEN * DAY)]
        cl = q["close"].to_numpy(float)
        r = np.r_[np.nan, np.diff(np.log(cl))]
        sig = pd.Series(r).shift(1).rolling(288, min_periods=144).std().to_numpy() * math.sqrt(12)
        f1 = np.r_[np.log(cl[12:] / cl[:-12]), [np.nan] * 12]
        for side, m in (("long", f1 > 1.5 * sig), ("short", f1 < -1.5 * sig)):
            m = np.asarray(m & (q.index >= T0), bool)
            extra.append(pd.DataFrame({"t": q.index[m] + C.BAR - pd.Timedelta(seconds=10), "exchange": "binance",
                                       "symbol": f"{c}USDT", "side": side, "price": cl[m], "usd": 3e6}))
    e = pd.concat(extra, ignore_index=True)
    e["qty"], e["file_v"], e["lag_s"] = e["usd"] / e["price"], np.int8(2), 0.5
    for col in ("exchange", "symbol", "side"):
        e[col] = pd.Categorical(e[col], categories=ld[col].cat.categories)
    ld = pd.concat([ld, e[ld.columns]], ignore_index=True).sort_values("t", kind="stable").reset_index(drop=True)
    for col in ("exchange", "symbol", "side"):
        ld[col] = pd.Categorical(ld[col].astype(str), categories=list(e[col].cat.categories))
    return df, wd, ld


def install_now(df, wd, ld):
    wl = V.w_load_factory(wd)
    G.load = lambda folder: (df[df.index < STATE["now"]].copy(), {},
                             {"files": 1, "bad_lines": 0, "file_errors": 0, "bytes": 0,
                              **C.coverage(df.index[df.index < STATE["now"]], "900s")})
    W.load = lambda folder, coins, cutoff=None: wl(folder, coins, min(pd.Timestamp(cutoff), STATE["now"])
                                                   if cutoff is not None else STATE["now"])
    L.read_rows = lambda folder, stats: ld[ld["t"] < STATE["now"]].reset_index(drop=True).copy()
    prices = NowPrices({c: (c, 1.0) for c in C.PRIMARY_COINS}, T0 - 45 * DAY, T0 + (LEN + 5) * DAY)
    C.Prices = lambda *a, **k: prices
    R.C.Prices = C.Prices


NUM_KEYS = ("est", "t", "t_day", "t_week", "p", "p_floor", "placebo_t_mean", "sd")


def check_day(d, js, text):
    out = {"day": d}
    ex = js["exploratory_results"]
    bad_v, bad_why, attr, shown, hidden, n_tests = [], [], [], [], 0, 0
    for fam, r in ex.items():
        for t in (r.get("tests") or []) + (r.get("secondary") or []):
            n_tests += 1
            if t.get("verdict") not in (C.EXPLORATORY, "INSUFFICIENT"):
                bad_v.append(f"{t['id']}={t.get('verdict')}")
            w = str(t.get("why", ""))
            if t.get("verdict") == C.EXPLORATORY and w != R.EXPLORE_WHY:
                bad_why.append(t["id"])
            if re.search(r"CONFIRMED|CANDIDATE|crit|placebo p <=", w):
                bad_why.append(t["id"] + ":" + w[:40])
            if "attribution" in t:
                attr.append(t["id"])
            if t.get("hidden_conf"):
                hidden += 1
            nums = [k for part in ("full", "exp", "conf") for k in NUM_KEYS if (t.get(part) or {}).get(k) is not None]
            if nums:
                shown.append(t["id"])
    out.update(n_tests=n_tests, bad_verdicts=bad_v, bad_why=bad_why, attribution=attr, hidden=hidden,
               shown_numbers=len(shown))
    dl = (ex.get("liq") or {}).get("desc") or {}
    out["liq_sens"] = {k: [v.get("est"), v.get("t_day")] for k, v in (dl.get("sensitivity_all_rows") or {}).items()}
    out["liq_raw_long_y1h"] = (dl.get("raw_long_y1h") or {}).get("t_day")
    fz = js["confirmatory"].get("families", {})
    out["frozen"] = {tid: [s.get("verdict"), (s.get("final") or {}).get("verdict"), (s.get("conf") or {}).get("est"),
                           s.get("look_day")]
                     for fam in fz.values() for tid, s in (fam.get("tests") or {}).items()}
    # report text: verdict words outside section 2, threshold/p columns in sections 3 and 5
    secs = re.split(r"\n## ", text)
    outside = [s for s in secs if not s.startswith("2.")]
    out["verdict_words_outside_s2"] = sum(len(re.findall(r"CONFIRMED_STAT|CANDIDATE", s)) for s in outside[1:])
    s2 = next((s for s in secs if s.startswith("2.")), "")
    out["verdict_words_s2_table"] = len(re.findall(r"\| (CONFIRMED_STAT|CANDIDATE)", s2))
    out["p_col_s3"] = bool(re.search(r"p плацебо|p CONF|t CONF", "".join(s for s in secs if s.startswith("3."))))
    out["lines"] = len(text.splitlines())
    out["hidden_meta"] = js.get("hidden_before_look")
    return out


def main():
    work = sys.argv[1]
    days = int(sys.argv[2]) if len(sys.argv) > 2 else 136
    os.makedirs(work, exist_ok=True)
    state = os.path.join(work, "state")
    outp = os.path.join(HERE, "verify_loggers_amend2_r2_replay.jsonl")
    done = set()
    if os.path.exists(outp):
        for line in open(outp):
            done.add(json.loads(line)["day"])
    if not done:
        shutil.rmtree(state, ignore_errors=True)
    os.makedirs(state, exist_ok=True)
    df, wd, ld = cheat_worlds()
    install_now(df, wd, ld)
    for d in range(1, days + 1):
        if d in done:
            continue
        STATE["now"] = T0 + d * DAY + pd.Timedelta(hours=1)
        t = time.time()
        res, text = R.run(state=state, prices_src="verifier", secondary=True, quiet=True, now=STATE["now"])
        js = json.load(open(os.path.join(state, "analysis_report.json")))
        row = check_day(d, js, text)
        row["secs"] = round(time.time() - t, 1)
        with open(outp, "a") as f:
            f.write(json.dumps(row, ensure_ascii=False, default=str) + "\n")
        if d in (60, 105, 109, 110, 115, 122, 123, 124, 130, days):
            shutil.copy(os.path.join(state, "analysis_report.md"), os.path.join(work, f"report_d{d}.md"))
            shutil.copy(os.path.join(state, "analysis_report.json"), os.path.join(work, f"report_d{d}.json"))
        print(d, row["secs"], "bad", row["bad_verdicts"][:3], row["bad_why"][:2], "attr", row["attribution"][:2],
              "hid", row["hidden"], "shown", row["shown_numbers"], "sens", row["liq_sens"], "frozen",
              {k: v[:2] for k, v in row["frozen"].items() if k in ("G2", "W1", "W2", "L1", "L2", "G1")},
              "out_s2", row["verdict_words_outside_s2"], flush=True)


if __name__ == "__main__":
    main()
