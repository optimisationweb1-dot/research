"""verify_crossasset step 3: trade-by-trade comparison of the independent implementation with
(a) the author's results/crossasset_trades.csv.gz (variant P1, all markets x 3 cost scenarios);
(b) bt.engine.simulate + strategies.trend_momentum.tsmom on Binance BTCUSDT/ETHUSDT daily OHLC (R definition check).
Writes results/verify_crossasset_compare.json
"""
import json
import os
import sys

import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import verify_crossasset_impl as V  # noqa: E402

OUT = os.path.join(ROOT, "results", "verify_crossasset_compare.json")


def compare_author():
    a = pd.read_csv(os.path.join(ROOT, "results", "crossasset_trades.csv.gz"))
    a = a[a["variant"] == "P1"]
    res = {}
    for m in V.PRIMARY + V.APPENDIX:
        for sc in ("zero", "realistic", "harsh"):
            mine = V.run_market(m, ROOT, sc)
            mine["key"] = pd.DatetimeIndex(mine["t_entry"]).strftime("%Y-%m-%d") + "|" + mine["dir"].astype(str)
            au = a[(a["market"] == m) & (a["scenario"] == sc)].copy()
            au["key"] = au["t_entry"] + "|" + au["dir"].astype(str)
            j = mine.merge(au[["key", "R", "t_exit", "reason", "typeA"]], on="key", how="outer", suffixes=("_v", "_a"), indicator=True)
            both = j[j["_merge"] == "both"]
            dR = (both["R_v"] - both["R_a"]).abs()
            exit_same = (pd.DatetimeIndex(both["t_exit_v"]).strftime("%Y-%m-%d") == both["t_exit_a"]).mean()
            res[f"{m}|{sc}"] = {"n_verifier": int(len(mine)), "n_author": int(len(au)), "matched": int(len(both)),
                                "only_verifier": int((j["_merge"] == "left_only").sum()),
                                "only_author": int((j["_merge"] == "right_only").sum()),
                                "max_abs_dR": float(dR.max()) if len(dR) else None,
                                "exit_date_same_share": float(exit_same) if len(both) else None,
                                "typeA_verifier": int(mine["typeA"].sum()),
                                "typeA_author": int(au["typeA"].astype(bool).sum()),
                                "meanR_verifier": float(mine["R"].mean()), "meanR_author": float(au["R"].mean())}
    return res


def compare_engine_btc():
    from bt.data import load
    from bt.engine import Costs, simulate
    from strategies.trend_momentum import tsmom
    out = {}
    for sym in ("BTCUSDT", "ETHUSDT"):
        df = load(sym, "1d")
        for label, cst in (("zero", Costs(0.0, 0.0, 0.0)), ("base", Costs()), ("harsh", Costs(0.0006, 0.0004, 0.0005))):
            eng = simulate(df, tsmom(df, K=72, z0=0.5), cst, None, None, sym)
            z, sig = V.zscore(df["close"].to_numpy(float), K=72)
            mine = V.simulate(df["open"].to_numpy(float), df["high"].to_numpy(float), df["low"].to_numpy(float),
                              df["close"].to_numpy(float), z, sig, z0=0.5, fee=cst.taker, slip=cst.slippage,
                              dates=df.index.to_numpy())
            ke = pd.DatetimeIndex(eng["t_entry"]).strftime("%Y-%m-%d") + "|" + eng["dir"].astype(str)
            km = pd.DatetimeIndex(mine["t_entry"]).strftime("%Y-%m-%d") + "|" + mine["dir"].astype(str)
            e2 = pd.DataFrame({"key": ke, "R_e": eng["R"].to_numpy()})
            m2 = pd.DataFrame({"key": km, "R_m": mine["R"].to_numpy()})
            j = e2.merge(m2, on="key", how="outer", indicator=True)
            b = j[j["_merge"] == "both"]
            out[f"{sym}|{label}"] = {"first_bar": str(df.index[0].date()), "last_bar": str(df.index[-1].date()),
                                     "n_engine": int(len(eng)), "n_verifier": int(len(mine)), "matched": int(len(b)),
                                     "max_abs_dR": float((b["R_e"] - b["R_m"]).abs().max()),
                                     "meanR_engine": float(eng["R"].mean()), "meanR_verifier": float(mine["R"].mean())}
    return out


def main():
    os.chdir(ROOT)
    sys.path.insert(0, ROOT)
    res = {"author_trades": compare_author()}
    try:
        res["engine_crypto"] = compare_engine_btc()
    except Exception as e:  # noqa: BLE001
        res["engine_crypto_error"] = repr(e)
    json.dump(res, open(OUT, "w"), indent=1)
    bad = {k: v for k, v in res["author_trades"].items() if v["only_verifier"] or v["only_author"] or (v["max_abs_dR"] or 0) > 1e-6}
    print("markets x scenarios:", len(res["author_trades"]), "mismatching:", len(bad))
    for k, v in list(bad.items())[:20]:
        print(k, v)
    print("total matched", sum(v["matched"] for v in res["author_trades"].values()),
          "of author", sum(v["n_author"] for v in res["author_trades"].values()))
    print(json.dumps(res.get("engine_crypto", res.get("engine_crypto_error")), indent=1))


if __name__ == "__main__":
    main()
