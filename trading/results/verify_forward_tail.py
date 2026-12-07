"""verify_forward step 3c: what happened to the P1 forward result AFTER the report's last bar (2026-12-05).

Not part of the pre-registered window - a sensitivity check of the "+33R" headline, which is made of
20 open shorts marked at the 2026-12-05 close.
  1) Binance daily archive of 2026-12-06 (data.binance.vision, 5m klines) -> one more closed daily bar.
  2) BingX public REST (ccxt, read-only): the forming 2026-12-07 daily candle -> mark "as of now",
     stops checked against its high. Hybrid (Binance history + BingX last candle), so approximate.
The frozen rules are applied unchanged (live.tsmom_bot.signal_from_candles + verify_forward_lib.sim_bars).

    CA_BUNDLE=/root/.ccr/ca-bundle.crt python3 results/verify_forward_tail.py
"""
import io
import json
import os
import sys
import time
import urllib.request
import zipfile

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import verify_forward_lib as L          # noqa: E402
import verify_forward_recompute as RC   # noqa: E402

TAIL = os.path.join(RC.OUT, "tail")
os.makedirs(TAIL, exist_ok=True)
DAY = "2026-12-06"


def binance_day(sym, day=DAY):
    path = os.path.join(TAIL, f"{sym}-{day}.zip")
    if not os.path.exists(path) or os.path.getsize(path) < 2000:
        url = f"https://data.binance.vision/data/futures/um/daily/klines/{sym}/5m/{sym}-5m-{day}.zip"
        with urllib.request.urlopen(url, timeout=60) as r:
            open(path, "wb").write(r.read())
    with zipfile.ZipFile(path) as z:
        raw = z.read(z.namelist()[0])
    df = pd.read_csv(io.BytesIO(raw), header=None)
    if not str(df.iloc[0, 0]).isdigit():
        df = df.iloc[1:]
    df = df.iloc[:, :5].astype(float)
    return {"t": int(df.iloc[0, 0]) // L.MS["1d"] * L.MS["1d"], "o": float(df.iloc[0, 1]), "h": float(df.iloc[:, 2].max()),
            "l": float(df.iloc[:, 3].min()), "c": float(df.iloc[-1, 4]), "n5m": int(len(df))}


def extend(B, bar):
    return {k: np.r_[B[k], bar[k]] for k in ("t", "o", "h", "l", "c")}


def run_all(BB):
    parts = []
    for s in L.ALL20:
        z, dist = RC.p1_signals(BB[s])
        parts.append(RC.p1_run(BB[s], z, dist, sym=s))
    tr = pd.concat(parts, ignore_index=True)
    return tr[tr["t_entry"] >= L.FWD_START]


def summ(f):
    op = f[f["reason"] == "end"]
    return {"n": int(len(f)), "sum_R": round(float(f["R"].sum()), 2), "avg_R": round(float(f["R"].mean()), 4),
            "t_week": L.stats(f)["t_week"], "usd_at_2.5": round(float(f["R"].sum()) * 2.5, 1),
            "closed_n": int(len(f) - len(op)), "closed_sum_R": round(float(f.loc[f["reason"] != "end", "R"].sum()), 2),
            "open_n": int(len(op)), "open_sum_R": round(float(op["R"].sum()), 2),
            "main_sum_R": round(float(f.loc[f["symbol"].isin(L.MAIN), "R"].sum()), 2),
            "holdout_sum_R": round(float(f.loc[f["symbol"].isin(L.HOLD), "R"].sum()), 2)}


def main():
    res = {}
    B0 = {s: L.bars(s, "1d") for s in L.ALL20}
    res["as_of_1205_close"] = summ(run_all(B0))
    d6 = {s: binance_day(s) for s in L.ALL20}
    res["binance_1206"] = {"rows_5m": sorted({d6[s]["n5m"] for s in L.ALL20}),
                           "ret_1206_pct": {s: round(100 * (d6[s]["c"] / B0[s]["c"][-1] - 1), 2) for s in L.ALL20}}
    B1 = {s: extend(B0[s], d6[s]) for s in L.ALL20}
    f1 = run_all(B1)
    res["as_of_1206_close_binance"] = summ(f1)
    f0 = run_all(B0)
    was_open = f0[f0["reason"] == "end"][["symbol", "t_entry"]]
    m = was_open.merge(f1, on=["symbol", "t_entry"])
    res["fate_of_20_open_shorts_on_1206"] = m["reason"].value_counts().to_dict()
    res["new_entries_decided_at_1205_close"] = int((f1["t_entry"] >= pd.Timestamp(DAY, tz="UTC")).sum())
    # ---- BingX forming candle (approximate, hybrid)
    try:
        from live.tsmom_bot import make_exchange
        ex = make_exchange(keys=False)
        ex.load_markets()
        bx, basis = {}, {}
        for s in L.ALL20:
            rows = ex.fetch_ohlcv(f"{s[:-4]}/USDT:USDT", "1d", limit=5)
            by = {int(r[0]): r for r in rows}
            t7 = pd.Timestamp("2026-12-07", tz="UTC").value // 10 ** 6
            t6 = t7 - L.MS["1d"]
            if t7 not in by:
                raise RuntimeError(f"no 2026-12-07 candle for {s}")
            r = by[t7]
            bx[s] = {"t": t7, "o": r[1], "h": r[2], "l": r[3], "c": r[4]}
            if t6 in by:
                basis[s] = round(1e4 * (by[t6][4] / d6[s]["c"] - 1), 1)
            time.sleep(0.15)
        res["bingx_fetch_time_utc"] = pd.Timestamp.now(tz="UTC").strftime("%Y-%m-%d %H:%M")
        res["bingx_vs_binance_close_1206_bps"] = {"median_abs": float(np.median(np.abs(list(basis.values())))),
                                                  "max_abs": float(np.max(np.abs(list(basis.values()))))}
        res["bingx_btc_last"] = bx["BTCUSDT"]["c"]
        res["ret_since_1205_close_pct"] = {s: round(100 * (bx[s]["c"] / B0[s]["c"][-1] - 1), 1) for s in L.ALL20}
        B2 = {s: extend(B1[s], bx[s]) for s in L.ALL20}
        f2 = run_all(B2)
        res["as_of_now_hybrid_bingx_forming_candle"] = summ(f2)
        m2 = was_open.merge(f2, on=["symbol", "t_entry"])
        res["fate_of_20_open_shorts_now"] = m2["reason"].value_counts().to_dict()
    except Exception as e:      # network or exchange problem: report, do not fail the Binance part
        res["bingx_error"] = repr(e)[:300]
    json.dump(res, open(os.path.join(L.HERE, "verify_forward_tail.json"), "w"), indent=1)
    print(json.dumps(res, indent=1))


if __name__ == "__main__":
    main()
