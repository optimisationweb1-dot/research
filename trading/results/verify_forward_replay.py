"""verify_forward step 4: do the forward test (bt.engine rules, Binance data) and the bots' replay
(live bot code, BingX candles, launch 2026-10-01) tell the same story for 2026-10-01..?

Uses the verifier's own trade lists (verify_forward_recompute.py), its own cold-start runs and the
replay agent's journals (results/replay_*.csv) and BingX candle cache (trading/data/bingx/, data only).

    python3 results/verify_forward_replay.py
"""
import json
import os
import sys

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import verify_forward_lib as L          # noqa: E402
import verify_forward_recompute as RC   # noqa: E402

LAUNCH = pd.Timestamp("2026-10-01", tz="UTC")
LAUNCH_MS = LAUNCH.value // 10 ** 6
END_MS = pd.Timestamp("2026-12-06", tz="UTC").value // 10 ** 6       # bars up to the 2026-12-05 daily bar


def s2(tr):
    if len(tr) == 0:
        return {"n": 0}
    st = L.stats(tr)
    return {k: st.get(k) for k in ("n", "avg_R", "sum_R", "t_day", "t_week")}


def bingx_daily(sym):
    d = pd.read_csv(os.path.join(L.DATA, "bingx", "1d", f"{sym[:-4]}.csv"), header=None)
    d = d[d[0] < END_MS]
    return {"t": d[0].to_numpy(np.int64), "o": d[1].to_numpy(float), "h": d[2].to_numpy(float),
            "l": d[3].to_numpy(float), "c": d[4].to_numpy(float)}


def p1_cold(B, z, dist, sym):
    """Engine rules, but no position before launch: the first usable signal is the 2026-09-30 close."""
    c = B["c"]
    first = LAUNCH_MS - L.MS["1d"]
    sig = lambda i: 0 if (B["t"][i] < first or z[i] != z[i]) else (1 if z[i] > 0.5 else -1 if z[i] < -0.5 else 0)
    ex = lambda i, pos: (i - pos["k0"] + 1 >= 60) or (pos["d"] > 0 and z[i] < 0) or (pos["d"] < 0 and z[i] > 0)
    stop = lambda i, s: c[i] * (1 - (1 if s > 0 else -1) * dist[i])
    return L.sim_bars(B, sig, stop, None, ex, None, symbol=sym)


def pair(a, b, key=("symbol", "t_entry")):
    m = a.merge(b, on=list(key), how="outer", suffixes=("_a", "_b"), indicator=True)
    both = m[m["_merge"] == "both"]
    d = (both["R_a"] - both["R_b"]).abs()
    return {"same_entry": int(len(both)), "only_first": int((m["_merge"] == "left_only").sum()),
            "only_second": int((m["_merge"] == "right_only").sum()),
            "max_abs_dR": round(float(d.max()), 4) if len(d) else None,
            "n_abs_dR_gt_0.1": int((d > 0.1).sum()),
            "sum_R_first_on_common": round(float(both["R_a"].sum()), 2), "sum_R_second_on_common": round(float(both["R_b"].sum()), 2)}


def main():
    res = {"P1": {}, "P2": {}}
    # ------------------------------------------------ P1
    warm = pd.read_parquet(os.path.join(RC.OUT, "P1_base.parquet"))          # Binance, warm since 2023, to 12-05
    w_fwd = warm[warm["t_entry"] >= L.FWD_START]
    res["P1"]["engine_warm_entries_from_0901"] = s2(w_fwd)
    res["P1"]["engine_warm_entries_from_1001"] = s2(warm[warm["t_entry"] >= LAUNCH])
    # the replay report's line "engine, Binance, running since 2023: 77 trades, +94.10R" - which trades are these?
    by_exit = warm[warm["t_exit"] >= LAUNCH]
    res["P1"]["engine_warm_EXITS_from_1001"] = s2(by_exit)
    pre = by_exit[by_exit["t_entry"] < LAUNCH]
    res["P1"]["of_which_entered_before_1001"] = {"n": int(len(pre)), "sum_R": round(float(pre["R"].sum()), 2),
                                                 "entered_before_0901": int((pre["t_entry"] < L.FWD_START).sum()),
                                                 "sum_R_entered_before_0901": round(float(pre.loc[pre["t_entry"] < L.FWD_START, "R"].sum()), 2)}
    cold_b, cold_x = [], []
    for s in L.ALL20:
        B = RC.cut(L.bars(s, "1d"), END_MS)
        z, dist = RC.p1_signals(B)
        cold_b.append(p1_cold(B, z, dist, s))
        X = bingx_daily(s)
        zx, dx = RC.p1_signals(X)
        cold_x.append(p1_cold(X, zx, dx, s))
    cold_b, cold_x = pd.concat(cold_b, ignore_index=True), pd.concat(cold_x, ignore_index=True)
    res["P1"]["cold_start_1001_binance_no_cap"] = s2(cold_b)
    res["P1"]["cold_start_1001_bingx_no_cap"] = s2(cold_x)
    res["P1"]["replay_reported"] = {"engine_binance_warm": [77, 94.10], "engine_binance_cold": [80, 17.03],
                                    "engine_bingx_cold": [80, 17.79], "replay_paper_no_cap": [79, 19.53],
                                    "replay_paper_cap": [53, 18.78], "replay_live_cap": [56, 17.50]}
    res["P1"]["binance_vs_bingx_cold"] = pair(cold_b, cold_x)
    for u, syms in (("btc_eth", ["BTCUSDT", "ETHUSDT"]),):
        res["P1"][f"cold_{u}_binance"] = s2(cold_b[cold_b["symbol"].isin(syms)])
        res["P1"][f"cold_{u}_bingx"] = s2(cold_x[cold_x["symbol"].isin(syms)])
    # why cold < warm: trades of the cold run that the warm engine does not have (and vice versa), entries >= launch
    w_post = warm[warm["t_entry"] >= LAUNCH]
    m = cold_b.merge(w_post, on=["symbol", "t_entry"], how="outer", suffixes=("_cold", "_warm"), indicator=True)
    res["P1"]["cold_vs_warm_binance_entries_from_1001"] = {
        "common": int((m["_merge"] == "both").sum()), "common_sum_R": round(float(m.loc[m["_merge"] == "both", "R_warm"].sum()), 2),
        "cold_only": int((m["_merge"] == "left_only").sum()), "cold_only_sum_R": round(float(m.loc[m["_merge"] == "left_only", "R_cold"].sum()), 2),
        "cold_only_on_launch_day": int(((m["_merge"] == "left_only") & (m["t_entry"] == LAUNCH)).sum()),
        "warm_only": int((m["_merge"] == "right_only").sum()), "warm_only_sum_R": round(float(m.loc[m["_merge"] == "right_only", "R_warm"].sum()), 2)}
    # the replay journals (live bot code): BTC+ETH and 20 symbols with the 3% cap, marked 2026-12-07 00:07
    for name in ("replay_tsmom_btc_eth", "replay_tsmom_all20", "replay_tsmom_all20_paper"):
        j = pd.read_csv(os.path.join(L.HERE, name + ".csv"))
        j["symbol"] = j["symbol"] + "USDT"
        j["t_entry"] = pd.to_datetime(j["entry_time"], utc=True).dt.floor("D")
        res["P1"][name] = {"n": int(len(j)), "sum_R": round(float(j["R"].sum()), 2), "closed": int((j["status"] == "closed").sum()),
                           "closed_sum_R": round(float(j.loc[j["status"] == "closed", "R"].sum()), 2),
                           "long_n": int((j["side"] == "long").sum()), "long_sum_R": round(float(j.loc[j["side"] == "long", "R"].sum()), 2),
                           "short_n": int((j["side"] == "short").sum()), "short_sum_R": round(float(j.loc[j["side"] == "short", "R"].sum()), 2)}
        jc = j[j["status"] == "closed"]                      # open trades are marked on different days
        cx = cold_x[cold_x["reason"] != "end"]
        syms = set(j["symbol"])
        res["P1"][name]["closed_vs_my_cold_bingx_closed"] = pair(jc, cx[cx["symbol"].isin(syms)])
    eq = pd.read_csv(os.path.join(L.HERE, "replay_tsmom_all20_equity.csv")).set_index("date")["equity_mtm"]
    res["P1"]["replay_all20_equity_usd"] = {d: float(eq.get(d, np.nan)) for d in ("2026-11-05", "2026-12-03", "2026-12-04", "2026-12-05", "2026-12-06", "2026-12-07")}
    fa = json.load(open(os.path.join(L.HERE, "forward_analysis.json")))["P1"]["bot_replica"]
    res["P1"]["forward_test_bot_replica"] = {k: {q: v.get(q) for q in ("pnl_usd", "n_trades", "n_open_at_end", "max_dd_pct_mtm", "min_equity_usd", "long", "short",
                                                                         "entries_skipped_by_cap_symbol_days")} for k, v in fa.items()}
    # ------------------------------------------------ P2
    mine = pd.read_parquet(os.path.join(RC.OUT, "P2_harm_base.parquet"))
    mine = mine[mine["symbol"].isin(L.MAIN)]
    post = mine[mine["t_entry"] >= LAUNCH]
    res["P2"]["engine_rule_binance_harm_entries_from_1001"] = s2(post)
    res["P2"]["engine_rule_binance_harm_entries_from_0901"] = s2(mine[mine["t_entry"] >= L.FWD_START])
    res["P2"]["september_only"] = s2(mine[(mine["t_entry"] >= L.FWD_START) & (mine["t_entry"] < LAUNCH)])
    res["P2"]["by_side_from_1001"] = {"long": s2(post[post["dir"] > 0]), "short": s2(post[post["dir"] < 0])}
    raw = pd.read_parquet(os.path.join(RC.OUT, "P2_raw_base.parquet"))
    raw = raw[raw["symbol"].isin(L.MAIN) & (raw["t_entry"] >= LAUNCH)]
    res["P2"]["engine_rule_binance_raw_entries_from_1001"] = s2(raw)
    for name in ("replay_crowd_frozen", "replay_crowd"):
        j = pd.read_csv(os.path.join(L.HERE, name + ".csv"))
        j["symbol"] = j["symbol"] + "USDT"
        j["t_entry"] = pd.to_datetime(j["entry_time"], utc=True)
        res["P2"][name] = {"n": int(len(j)), "sum_R": round(float(j["R"].sum()), 2), "avg_R": round(float(j["R"].mean()), 4),
                           "vs_my_binance_harm": pair(j, post), "vs_my_binance_raw": pair(j, raw)}
    res["P2"]["replay_reported"] = {"engine_binance_frozen_convention": [154, 2.54], "frozen_rule_bingx": [156, 2.99],
                                    "as_coded_bingx": [155, -2.55], "engine_binance_archive_as_downloaded": [156, 5.99]}
    json.dump(res, open(os.path.join(L.HERE, "verify_forward_replay.json"), "w"), indent=1, default=str)
    print(json.dumps(res, indent=1, default=str))


if __name__ == "__main__":
    main()
