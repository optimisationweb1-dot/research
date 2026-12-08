#!/usr/bin/env python3
"""Unit and end-to-end tests of the logger evaluation toolkit: python3 -m live.analysis.test_analysis

Fixtures in live/analysis/fixtures/ are REAL logger output collected on 2026-12-07 (logger v1 as deployed on
2026-10-01 and logger v2), wallet addresses replaced by hashes. SKIP_SLOW=1 skips the truncation and synthetic
end-to-end parts. Amendment 2026-12-07 of the prereg: A3 late rows, A4 past-only L controls, A5 past-only wallet
classes, A6/A4/A5 truncation (no look-ahead), A7 one confirmatory look (no verdict before it); amendment A9: F1
critical values, F2 exact shifts and the placebo floor, F3 liquidation-shuffle placebo, F4/F5 nothing verdict-like
before the look, F6 frozen hashes, F7 family-wise line (test_a9_stats, test_a9_shuffle, test_synthetic); amendment A9
second round (rules A9r2): F8 weekly price controls in G2 (test_a9r2_f8), F9 replication before a final CONFIRMED_STAT,
F10 superseded looks / stored thresholds, F12 CONF numbers hidden before the look (test_a9r2_replication), F10 baseline
of the frozen code (test_a9r2_baseline); continuation A9.15-A9.20 (rules A9r3): F13 hiding at any depth and in the
descriptive block (test_a9r3_hiding_supersede, test_synthetic), F14 day-of-week control in G2 (test_a9r3_f14), F15 only
looks without marker are recomputed, other markers stay frozen as a deviation, F16 final verdict PENDING until the
replication (test_a9r3_hiding_supersede).
"""
import gzip
import json
import math
import os
import shutil
import tempfile
import time
from datetime import datetime, timezone

import numpy as np
import pandas as pd

from live import status
from live.analysis import common as C
from live.analysis import gex_eval, liq_eval, run_all, synth, whales_eval
from live.loggers import gex_logger
from live.loggers.test_loggers import _cboe_payload

FIX = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures")


def _read(name):
    with open(os.path.join(FIX, name)) as f:
        return f.read()


def _n_status(text, status):
    """Rows of the exploratory table (section 3) whose status column equals `status`."""
    return sum(1 for ln in text.splitlines() if ln.startswith("| ") and ln.rstrip().endswith(f"| {status} |"))


def make_state(root):
    """A state folder mixing v1 and v2 files exactly as an upgraded server would have them, plus defects."""
    st = os.path.join(root, "state")
    for sub in ("gex", "hl/ext", "hl/meta", "liq/meta"):
        os.makedirs(os.path.join(st, sub))
    with open(os.path.join(st, "gex", "2026-12.jsonl"), "w") as f:
        f.write(_read("gex_v1.jsonl") + _read("gex_v2.jsonl") + '{"ts": "2026-12-07T06:00:00+00:00", "deribit_BTC": {"sp')
    with open(os.path.join(st, "hl", "positions_2026-12.jsonl"), "w") as f:
        f.write(_read("hl_v1.jsonl") + _read("hl_v2.jsonl") + '{"ts": "2026-12-07T06:00:00+00:00", "addr')
    shutil.copy(os.path.join(FIX, "hl_agg_v1.csv"), os.path.join(st, "hl", "agg_2026-12.csv"))
    shutil.copy(os.path.join(FIX, "hl_ext_v2.jsonl"), os.path.join(st, "hl", "ext", "positions_2026-12-07.jsonl"))
    shutil.copy(os.path.join(FIX, "hl_meta_v2.json"), os.path.join(st, "hl", "meta", "leaderboard_2026-12-07.json"))
    shutil.copy(os.path.join(FIX, "hl_runs_v2.jsonl"), os.path.join(st, "hl", "meta", "runs_2026-12.jsonl"))
    shutil.copy(os.path.join(FIX, "liq_v1.csv"), os.path.join(st, "liq", "liq_2026-12-07.csv"))
    shutil.copy(os.path.join(FIX, "liq_v2.csv"), os.path.join(st, "liq", "liq_2026-12-07_v2.csv"))
    shutil.copy(os.path.join(FIX, "liq_heartbeat_v2.csv"), os.path.join(st, "liq", "meta", "heartbeat_2026-12.csv"))
    shutil.copy(os.path.join(FIX, "okx_instruments.json"), os.path.join(st, "liq", "meta", "okx_instruments.json"))
    return st


# ------------------------------------------------------------------ statistics

def test_stats():
    rng = np.random.default_rng(0)
    n = 400
    t = pd.date_range("2026-10-01", periods=n, freq="6h", tz="UTC")
    x = rng.normal(0.1, 1, n) + np.repeat(rng.normal(0, 0.5, n // 4), 4)        # day-level common shocks
    st = C.mean_stats(x, t)
    try:                                                                       # same formula as the backtest engine
        from bt.engine import summarize
        tr = pd.DataFrame({"R": x, "t_entry": t, "t_exit": t + pd.Timedelta(hours=1), "risk_pct": 1.0})
        ref = summarize(tr)
        assert abs(st["t_day"] - ref["t_stat_day_cluster"]) < 0.006, (st["t_day"], ref["t_stat_day_cluster"])
        assert abs(st["t"] - ref["t_stat"]) < 0.006
    except ImportError:
        pass
    assert st["n_days"] == 100 and 14 <= st["n_weeks"] <= 16 and abs(st["t_day"]) < abs(st["t"])
    # OLS: slope and CR1 day-clustered SE against a direct computation
    z = rng.normal(0, 1, n)
    y = 0.5 * z + x
    o = C.ols_cluster(z, y, t)
    A = np.column_stack([z, np.ones(n)])
    beta = np.linalg.solve(A.T @ A, A.T @ y)
    res = y - A @ beta
    day = t.floor("1D")
    S = pd.DataFrame(A * res[:, None]).groupby(np.asarray(day)).sum().to_numpy()
    bread = np.linalg.inv(A.T @ A)
    V = bread @ (S.T @ S) @ bread * (100 / 99) * ((n - 1) / (n - 2))
    assert abs(o["est"] - beta[0]) < 1e-9 and abs(o["t_day"] - beta[0] / math.sqrt(V[0, 0])) < 1e-6
    assert C.ols_cluster(z, y, t, est_only=True)["est"] == o["est"]
    q = C.bh_q([0.01, 0.04, 0.03, 0.2, float("nan")])
    assert np.allclose(q[:4], [0.04, 0.04 * 4 / 3, 0.04 * 4 / 3, 0.2]) and np.isnan(q[4])
    assert abs(C.mde(100, 1.0) - (3.0 + 0.8416) / 10) < 1e-9
    assert abs(C.norm_p(1.96) - 0.05) < 1e-3
    # decision table
    good = {"est": 1.0, "t_day": 3.5, "t_week": 3.4, "n_days": 48, "n_weeks": 3, "p": 0.001}
    weak = {"est": 1.0, "t_day": 2.2, "t_week": 2.1, "n_days": 48, "n_weeks": 3, "p": 0.03}
    assert C.verdict(good, good, good, False, True, "need")[0] == "INSUFFICIENT"
    assert C.verdict(good, good, good, True, True)[0] == "CONFIRMED_STAT"
    assert C.verdict(good, good, good, True, False)[0] == "CANDIDATE"            # not economically significant
    assert C.verdict(good, good, weak, True, True)[0] == "CANDIDATE"
    assert C.verdict(good, {**good, "est": -1.0}, good, True, True)[0] == "NO_EFFECT"
    assert C.verdict(good, good, {**weak, "p": 0.2}, True, True)[0] == "NO_EFFECT"
    assert C.verdict({**good, "t_day": 1.0}, good, {**weak, "t_day": 1.0}, True, True) == ("NO_EFFECT", "|t| < 2 on the full sample")
    assert C.decision_t({"t_day": 2.0, "t_week": 1.0, "n_weeks": 20}) == (1.0, "week")    # A9: weeks only from 20
    assert C.decision_t({"t_day": 2.0, "t_week": 1.0, "n_weeks": 8}) == (2.0, "day")
    # causality helper: latency 60 s, stale after 45 min
    snaps = pd.DatetimeIndex(["2026-12-01 00:02:00", "2026-12-01 00:17:00"], tz="UTC")
    bars = pd.DatetimeIndex(["2026-12-01 00:00", "2026-12-01 00:05", "2026-12-01 00:15", "2026-12-01 00:20",
                             "2026-12-01 01:00", "2026-12-01 01:05"], tz="UTC")
    assert list(C.asof_index(snaps, bars)) == [-1, 0, 0, 1, 1, -1]
    cov = C.coverage(pd.date_range("2026-12-01", periods=96, freq="15min", tz="UTC").delete(range(40, 48)), "900s")
    assert cov["n"] == 88 and cov["max_gap_h"] == 2.25 and cov["n_gaps"] == 1 and 0.9 < cov["coverage"] < 0.95
    part = C.part_of(pd.date_range("2026-12-01", periods=10, freq="1D", tz="UTC"), pd.Timestamp("2026-12-01", tz="UTC"),
                     pd.Timestamp("2026-12-10", tz="UTC"), pd.Timedelta(days=1))
    assert list(part) == ["EXP"] * 5 + [""] + ["CONF"] * 4
    # amendment A7: before the scheduled look only INSUFFICIENT / EXPLORATORY can be printed
    assert [C.explore_label(v) for v in ("CONFIRMED_STAT", "CANDIDATE", "NO_EFFECT", "INSUFFICIENT")] == \
        [C.EXPLORATORY] * 3 + ["INSUFFICIENT"]
    sch = C.look_schedule(pd.Timestamp("2026-10-01", tz="UTC"))
    assert [d for d, _c, _a in sch] == [120, 180, 240] and sch[0][1] == pd.Timestamp("2027-01-29", tz="UTC") \
        and sch[0][2] == pd.Timestamp("2027-02-01", tz="UTC")
    assert C.us_market_open_delayed(pd.Timestamp("2026-12-07 15:30", tz="UTC"))
    assert not C.us_market_open_delayed(pd.Timestamp("2026-12-05 15:30", tz="UTC"))
    print("ok stats: clustered t = bt.engine, CR1 regression, BH, MDE, verdict table, causal as-of, coverage, split")


# ------------------------------------------------------------------ parsers on real formats

def test_gex_parser(st):
    df, strikes, inv = gex_eval.load(os.path.join(st, "gex"))
    assert inv["n"] == 5 and inv["v1"] == 3 and inv["v2"] == 2 and inv["bad_lines"] == 1, inv
    first = json.loads(_read("gex_v1.jsonl").splitlines()[0])
    row = df.iloc[0]
    assert row["deribit_BTC.spot"] == first["deribit_BTC"]["spot"]
    assert row["deribit_BTC.all.call_wall"] == first["deribit_BTC"]["all"]["call_wall"]["level"]
    assert row["deribit_BTC.0dte.zero_gamma"] == first["deribit_BTC"]["0dte"]["zero_gamma"]["level"]
    assert row["deribit_ETH.1dte.net"] == first["deribit_ETH"]["1dte"]["net_gex_usd_per_1pct"]
    assert inv["deribit_BTC_ok"] == 1.0 and inv["ibit_ok"] == 0.0       # the sandbox sample has only IBIT errors
    v2 = df[df["v"] == 2].iloc[0]
    raw = json.loads(_read("gex_v2.jsonl").splitlines()[0])["deribit_BTC"]
    assert v2["deribit_BTC.all.gamma_call"] == raw["raw"]["all"]["gamma_call"]
    # the v2 raw inputs reproduce the v1 net number under the naive convention (calls +, puts -)
    assert abs((raw["raw"]["all"]["gamma_call"] - raw["raw"]["all"]["gamma_put"]) - raw["all"]["net_gex_usd_per_1pct"]) <= 2
    # IBIT rows exactly as the logger writes them (CBOE is not reachable from the sandbox: synthetic payload)
    tmp = tempfile.mkdtemp()
    try:
        lines = []
        for i, (now, price, btc) in enumerate([
                (datetime(2026, 12, 7, 15, 30, tzinfo=timezone.utc), 28.0, 49000.0),
                (datetime(2026, 12, 7, 15, 45, tzinfo=timezone.utc), 28.2, 49350.0),
                (datetime(2026, 12, 7, 16, 0, tzinfo=timezone.utc), 28.2, 54285.0)]):       # price frozen, BTC +10%
            ib = gex_logger.ibit_snapshot(btc, now=now, payload=_cboe_payload(price), state_path=os.path.join(tmp, "s.json"))
            for k in [k for k in ib if k not in ("cboe_timestamp", "ibit_price", "btc_per_ibit_ratio", "expiry_0dte",
                                                 "expiry_1dte", "all", "0dte", "1dte")]:
                ib.pop(k)                                                                  # strip to the v1 keys
            for b in ("all", "0dte", "1dte"):
                ib[b] = {k: v for k, v in ib[b].items() if k in ("net_gex_usd_per_1pct", "call_wall_btc",
                                                                 "put_wall_btc", "strikes_top20")}
            lines.append(json.dumps({"ts": now.isoformat(timespec="seconds"),
                                     "deribit_BTC": {"spot": btc, "all": {"net_gex_usd_per_1pct": -1}}, "ibit": ib}))
        os.makedirs(os.path.join(tmp, "gex"))
        with open(os.path.join(tmp, "gex", "2026-12.jsonl"), "w") as f:
            f.write("\n".join(lines) + "\n")
        d2, s2, inv2 = gex_eval.load(os.path.join(tmp, "gex"))
        d2 = gex_eval.add_ibit_levels(d2, s2)
        assert inv2["ibit_ok"] == 1.0 and list(d2["ibit.fresh"]) == [False, True, False]
        assert abs(d2["ibit.ref"].iloc[1] - 1750.0) < 1e-6
        assert d2["ibit.all.call_wall_logged"].iloc[2] == 61600.0        # v1 conversion drifted with BTC
        assert abs(d2["ibit.all.call_wall"].iloc[2] - 56000.0) < 1e-6    # re-converted with the reference ratio
        assert abs(d2["ibit.all.put_wall"].iloc[1] - 26.0 * 1750) < 1e-6
    finally:
        shutil.rmtree(tmp)
    print("ok gex parser: real v1 + v2 lines, truncated line skipped, IBIT strikes re-converted (v1 drift removed)")


def test_whales_parser(st):
    data, inv = whales_eval.load(os.path.join(st, "hl"), ["BTC", "ETH", "SOL"])
    assert inv["v1_rows"] == 24 and inv["v2_rows"] == 24 and inv["ext_rows"] == 18 and inv["bad_lines"] == 1, inv
    assert len(data["ts"]) == 4 and inv["wallets_av"] == 12 and inv["wallets_ext"] == 9
    rows = [json.loads(x) for x in _read("hl_v1.jsonl").splitlines()]
    r = next(x for x in rows if any(p["coin"] == "BTC" for p in x["positions"]))
    w, t = data["addr"].index(r["address"]), list(data["ts"]).index(C.parse_ts(r["ts"]))
    p = next(p for p in r["positions"] if p["coin"] == "BTC")
    assert data["szi"]["BTC"][t, w] == p["szi"] and abs(data["val"]["BTC"][t, w] - p["value_usd"]) < 1
    assert data["npos"][t, w] == len(r["positions"]) and data["tracked"][t, w]
    ext = [json.loads(x) for x in _read("hl_ext_v2.jsonl").splitlines()]
    e = next(x for x in ext if x["pos"])
    w, t = data["addr"].index(e["address"]), list(data["ts"]).index(C.parse_ts(e["ts"]))
    assert data["npos"][t, w] == len(e["pos"]) and data["sel"][w] == "ext"
    assert not data["tracked"][0, w]                                   # ext wallets did not exist in the v1 runs
    cls = whales_eval.classify(data)
    big = int(np.argmax(np.nanmax(data["npos"], axis=0)))
    assert cls[big] == "basket" and (cls == "inactive").sum() >= 6      # 22 coins, 98% net short; spot-only wallets
    assert (cls == "vault").sum() == 1 and (cls == "mm_like").sum() >= 1          # from the v2 daily meta file
    pops = whales_eval.populations(data, cls)
    assert pops["P"][big] and not pops["S1"][big] and pops["S0"].sum() == 12
    assert not pops["P"][cls == "vault"].any() and not pops["P"][cls == "mm_like"].any()
    # behavioural rule on a crafted wallet: 12 coins, both sides, net / gross = 0 -> mm_like without any meta flag
    d2 = {"addr": ["0xa"], "tracked": np.ones((4, 1), bool), "npos": np.full((4, 1), 12.0), "two": np.ones((4, 1), bool),
          "gross": np.full((4, 1), 100.0), "net": np.zeros((4, 1)), "meta_flags": {}, "family": set()}
    assert list(whales_eval.classify(d2)) == ["mm_like"]
    print("ok whales parser: real v1 + v2 + ext rows, truncated line skipped, wallet classes (rule + meta flags)")


def test_liq_parser(st):
    stats = {}
    df = liq_eval.read_rows(os.path.join(st, "liq"), stats)
    assert len(df) == 80 and stats["files"] == 2 and set(df["file_v"]) == {1, 2}
    # v1 rows never have usd; the first v2 rows were written before the instruments table was available
    assert df[df["file_v"] == 1]["usd"].isna().all() and 0 < df[df["file_v"] == 2]["usd"].isna().sum() < 40
    raw = _read("liq_v1.csv").splitlines()[1].split(",")
    df, notes = liq_eval.normalize(df, os.path.join(st, "liq"), allow_network=False)
    inst = json.loads(_read("okx_instruments.json"))["instruments"]
    row = df[(df["file_v"] == 1) & (df["symbol"] == raw[2]) & (df["price"] == float(raw[4])) & (df["qty"] == float(raw[5]))].iloc[0]
    assert abs(row["usd"] - float(raw[5]) * inst[raw[2]]["ctVal"] * float(raw[4])) < 1e-6
    assert df["usd"].notna().all() and "meta file" in notes[0]
    assert liq_eval.base_of("okx", "BTC-USDT-SWAP") == ("BTC", "linear")
    assert liq_eval.base_of("okx", "ETH-USD-SWAP") == ("ETH", "inverse")
    assert liq_eval.base_of("bybit", "SOLUSDT") == ("SOL", "linear")
    assert liq_eval.base_of("binance", "BTCUSD_PERP") == ("BTC", "inverse")
    assert liq_eval.base_of("okx", "garbage") is None
    by = pd.DataFrame({"recv_ts": ["2026-12-07T05:00:00+00:00"] * 2, "exchange": ["bybit"] * 2, "symbol": ["BTCUSDT"] * 2,
                       "side": ["long", "short"], "price": [1.0, 1.0], "qty": [1.0, 1.0], "usd": [1.0, 1.0],
                       "file_v": [1, 2], "t": pd.to_datetime(["2026-12-07T05:00:00+00:00"] * 2, utc=True)})
    by, notes = liq_eval.normalize(by, os.path.join(st, "liq"), allow_network=False)
    assert list(by["side"]) == ["short", "short"] and "flipped for 1 rows" in notes[0]      # only v1 files are flipped
    grid = pd.date_range("2026-12-07 05:00", periods=12, freq="5min", tz="UTC")
    alive = liq_eval.heartbeat_alive(os.path.join(st, "liq"), grid)
    assert "okx" in alive and alive["okx"].any()
    # cascade detection on a crafted series: flat $1k bars, one $2M bar
    usd = np.full(3000, 1000.0)
    usd[2500] = 2e6
    usd[2501] = 1.5e6
    z = liq_eval.zscore(usd, np.ones(3000, bool))
    assert z[2500] > 100 and np.isnan(z[100])
    ev, either, _ = liq_eval.cascade_events({("BTC", "long"): usd}, np.ones(3000, bool), "BTC")
    assert list(ev["k"]) == [2500] and list(ev["d"]) == [1] and either.sum() >= 1          # second bar is the same event
    # late publications (review amendment): a v2 row whose exchange time is hours older than its receive time
    # stays in the inventory but adds nothing to the cascade bars; v1 rows (no event_ts) are never 'late'
    tmp = tempfile.mkdtemp()
    try:
        hdr2 = "recv_ts,exchange,symbol,side_liquidated,price,qty,usd,event_ts,qty_coin,v\n"
        with open(os.path.join(tmp, "liq_2026-12-07.csv"), "w") as f:
            f.write(hdr2 +
                    "2026-12-07T05:01:00.000+00:00,okx,BTC-USDT-SWAP,long,48000,1,100.0,2026-12-07T05:00:58.000+00:00,0.01,2\n"
                    "2026-12-07T05:01:05.000+00:00,okx,BTC-USDT-SWAP,long,47000,2000,1000000.0,2026-12-06T14:10:00.000+00:00,20,2\n"
                    "2026-12-07T05:01:06.000+00:00,bybit,BTCUSDT,long,48000,0.01,480.0,2026-12-07T05:01:05.500+00:00,0.01,2\n")
        with open(os.path.join(tmp, "liq_2026-12-06.csv"), "w") as f:         # v1 day file: 7 columns
            f.write("recv_ts,exchange,symbol,side_liquidated,price,qty,usd\n"
                    "2026-12-06T23:59:00.000+00:00,bybit,BTCUSDT,short,48000,0.5,24000.0\n"
                    "2026-12-06T23:59:30.000+00:00,okx,BTC-USDT-SWAP,long,48000,1,480.0\n")       # OKX v1: untimed
        with open(os.path.join(tmp, "liq_2026-12-07_v2.csv"), "w") as f:      # ragged line -> the slow reader
            f.write(hdr2 + "2026-12-07T05:02:00.000+00:00,okx,ETH-USDT-SWAP,short,1500,1,150.0,2026-12-07T01:00:00.000+00:00,0.1,2\n"
                    "2026-12-07T05:02:01.000+00:00,okx,ETH-USDT-SWAP,short,1500,1,150.0,2026-12-07T05:02:00.500+00:00,0.1,2,extra,cols\n"
                    "2026-12-07T05:02:0")
        d2 = liq_eval.read_rows(tmp, {})
        d2, _n = liq_eval.normalize(d2, tmp, allow_network=False)
        late = liq_eval.late_mask(d2)
        unt = liq_eval.untimed_mask(d2)
        assert len(d2) == 7 and late.sum() == 2 and np.isnan(d2["lag_s"][d2["file_v"] == 1]).all(), d2
        assert set(d2["usd"][late]) == {1000000.0, 150.0}
        assert unt.sum() == 1 and d2["exchange"][unt].iloc[0] == "okx" and not (unt & late).any()      # A3: OKX v1
        g2 = pd.date_range("2026-12-06 23:00", periods=100, freq="5min", tz="UTC")
        b2, _cov, cover = liq_eval.build_bars(d2, g2, tmp)
        # BTC long = 100 + 480 in the 05:00 bar and the flipped Bybit v1 row (24 000) the day before; no $1M late row,
        # no untimed OKX v1 row (480 at 23:55)
        assert sorted(b2[("BTC", "long")][b2[("BTC", "long")] > 0]) == [580.0, 24000.0], b2
        assert b2[("ETH", "short")].sum() == 150.0 and ("BTC", "short") not in b2, b2
        # A3 coverage is past-only: OKX alive from its first row (05:00 bar) for 12 bars, never before
        i05 = int(np.flatnonzero(g2 == pd.Timestamp("2026-12-07 05:00", tz="UTC"))[0])
        assert not cover["okx"][i05 - 1] and cover["okx"][i05] and cover["okx"][i05 + 11] and not cover["okx"][i05 + 12]
        assert not cover["okx"][:i05].any()                     # the untimed v1 row at 23:59 proves nothing
        ba, _c2, _cv2 = liq_eval.build_bars(d2, g2, tmp, all_rows=True)    # the sensitivity keeps everything
        assert ba[("BTC", "long")].sum() == 580.0 + 24000.0 + 480.0 + 1e6
        rep = liq_eval.lag_report(d2)
        assert rep["okx"]["late_rows"] == 2 and rep["okx"]["untimed_rows"] == 1 and rep["okx"]["rows_with_event_ts"] == 4
        assert abs(rep["okx"]["late_usd_share"] - (1e6 + 150) / (1e6 + 150 + 100 + 150)) < 1e-3, rep
        assert rep["bybit"]["late_rows"] == 0 and rep["okx"]["lag_dist"][">1h"] == 0.5
    finally:
        shutil.rmtree(tmp)
    print("ok liq parser: real v1 + v2 files, OKX usd from ctVal, Bybit v1 flip, heartbeat coverage, cascade rule, "
          "late publications and untimed OKX v1 rows excluded (A3), past-only coverage, lag report")


def test_touches():
    n = 200
    c = np.full(n, 99.0)
    c[100:112] = np.linspace(99.0, 99.90, 12)       # approach from 1% below, stays > 5 bp away
    c[112:] = 99.6
    h, lo = c + 0.02, c - 0.02
    h[112] = 100.02                                 # the bar that touches the level
    level = np.full(n, 100.0)
    ks, ds = gex_eval.find_touches(c, h, lo, level)
    assert list(ks) == [112] and list(ds) == [1], (ks, ds)
    hover = np.full(n, 99.98)                       # hovering right under the level: never "approaches"
    ks, _ = gex_eval.find_touches(hover, hover + 0.03, hover - 0.03, level)
    assert len(ks) == 0
    c2 = np.full(n, 101.0)
    c2[50:] = 100.4
    lo2 = c2 - 0.02
    lo2[60] = 99.99
    lo2[70] = 99.99                                 # second touch inside the 4h cool-down
    ks, ds = gex_eval.find_touches(c2, c2 + 0.02, lo2, level)
    assert list(ks) == [60] and list(ds) == [-1]
    sig = np.full(n, 0.004)
    o = gex_eval.outcomes(c, h, lo, sig, 112, 1)
    assert abs(o["y1h"] - (-math.log(99.6 / 99.6))) < 1e-12 and np.isnan(o["rev"])     # neither barrier hit
    pl = gex_eval.placebo_levels(np.array([50000.0]), np.array([48000.0]), 1000.0, False)
    assert pl["P1"][0] == 48000.0 ** 2 / 50000.0 and sorted(v[0] for k, v in pl.items() if k.startswith("P3")) == \
        [48000.0, 49000.0, 51000.0, 52000.0]
    print("ok touches: approach rule, tolerance, cool-down, direction, placebo levels")


# ------------------------------------------------------------------ pipeline robustness

def test_pipeline_real_formats(st, root):
    res, text = run_all.run(state=st, prices_src="none", quiet=True)
    lines = text.splitlines()
    assert len(lines) < 150 and _n_status(text, "INSUFFICIENT") == 8 and "insufficient data" in text
    assert "формат v1 3 / v2 2" in text and "'okx': 80" in text
    lag = res["liq"]["inventory"]["lag"]["okx"]                     # A3 on the real 2026-12-07 sample
    assert lag["rows_with_event_ts"] == 40 and lag["late_rows"] == 11 and lag["untimed_rows"] == 40, lag
    assert "без времени биржи 40 строк" in text and "поздних 28% строк" in text
    assert os.path.exists(os.path.join(st, "analysis_report.json"))
    json.load(open(os.path.join(st, "analysis_report.json")))
    # flat prices from a local folder: the whole chain runs on the real formats
    px = os.path.join(root, "px")
    os.makedirs(px)
    idx = pd.date_range("2026-12-03", "2026-12-07 08:00", freq="5min", tz="UTC")
    for coin, p in (("BTC", 47500.0), ("ETH", 1480.0), ("SOL", 80.0)):
        wig = p * (1 + 0.001 * np.sin(np.arange(len(idx)) / 7))
        pd.DataFrame({"ts": idx, "open": wig, "high": wig * 1.001, "low": wig * 0.999, "close": wig, "volume": 1.0}
                     ).to_csv(os.path.join(px, f"{coin}.csv"), index=False)
    res, text = run_all.run(state=st, prices_src="dir:" + px, quiet=True)
    assert _n_status(text, "INSUFFICIENT") == 8 and "need" in text and "analysis error" not in text, text
    assert res["liq"]["inventory"]["rows_by_exchange"] == {"okx": 80} and res["liq"]["inventory"]["usd_missing_rows"] == 0
    assert res["hl"]["desc"]["classes"]["mm_like"] >= 1
    print("ok pipeline on real formats: report < 150 lines, 8 x INSUFFICIENT with 'need N more days', JSON written, "
          "late OKX share reported (11 of 40 rows)")


def test_pipeline_defects(root):
    empty = os.path.join(root, "empty_state")
    os.makedirs(empty)
    res, text = run_all.run(state=empty, prices_src="none", quiet=True)          # no folders at all
    assert _n_status(text, "INSUFFICIENT") == 8 and "missing or empty" in text and len(text.splitlines()) < 150
    bad = os.path.join(root, "bad_state")
    for sub in ("gex", "hl", "liq"):
        os.makedirs(os.path.join(bad, sub))
    with gzip.open(os.path.join(bad, "gex", "2026-10.jsonl.gz"), "wt") as f:
        f.write(_read("gex_v1.jsonl"))
    raw = open(os.path.join(bad, "gex", "2026-10.jsonl.gz"), "rb").read()
    open(os.path.join(bad, "gex", "2026-10.jsonl.gz"), "wb").write(raw[:len(raw) // 2])       # truncated gzip
    with open(os.path.join(bad, "gex", "2026-11.jsonl"), "w") as f:              # schema drift and garbage
        f.write('[1, 2, 3]\nnot json\n{"ts": "not a date"}\n{"ts": "2026-11-01T00:00:00+00:00", "deribit_BTC": '
                '{"spot": "47000.5", "all": {"net_gex_usd_per_1pct": "12", "call_wall": 50000, "put_wall": null, '
                '"new_field": {"x": 1}}, "0dte": null}, "ibit": "down", "future_key": [1]}\n')
    open(os.path.join(bad, "hl", "positions_2026-11.jsonl"), "w").write('{"ts": "2026-11-01T00:00:00+00:00"}\n{}\n\n')
    open(os.path.join(bad, "liq", "liq_2026-11-01.csv"), "w").write("")           # empty file
    open(os.path.join(bad, "liq", "liq_2026-11-02.csv"), "w").write("some,other,header\n1,2,3\n")
    with open(os.path.join(bad, "liq", "liq_2026-11-03.csv"), "w") as f:          # extra future column, bad numbers
        f.write("recv_ts,exchange,symbol,side_liquidated,price,qty,usd,event_ts,qty_coin,v,new_col\n"
                "2026-11-03T00:00:01.000+00:00,okx,BTC-USDT-SWAP,long,47000,1,470,,,2,x\n"
                "garbage,okx,BTC-USDT-SWAP,long,47000,1,470,,,2,x\n"
                "2026-11-03T00:00:02.000+00:00,okx,BTC-USDT-SWAP,sideways,47000,1,470,,,2,x\n"
                "2026-11-03T00:00:03.000+00:00,okx,BTC-USDT-SWAP,short,abc,1,470,,,2,x\n"
                "2026-11-03T00:00:04.000+00:00,okx\n")
    df, _s, inv = gex_eval.load(os.path.join(bad, "gex"))
    assert inv["n"] >= 1 and inv["bad_lines"] + inv["file_errors"] >= 3
    r = df.loc[pd.Timestamp("2026-11-01", tz="UTC")]
    assert r["deribit_BTC.spot"] == 47000.5 and r["deribit_BTC.all.call_wall"] == 50000 and r["ibit.err"] == 1
    res, text = run_all.run(state=bad, prices_src="none", quiet=True)
    assert "analysis error" not in text and _n_status(text, "INSUFFICIENT") == 8
    assert res["liq"]["inventory"]["n"] == 1 and res["liq"]["inventory"]["bad_lines"] >= 3
    print("ok defects: missing folders, truncated gzip, garbage lines, schema drift, empty and foreign csv files")


def test_status(st, root):
    env = os.path.join(root, ".env")
    key, sec, tok = "bxKEY1234567890abcdef", "bxSECRETzzzzzzzzzzzzzzzzzzzzzzzz", "123456789:AAFakeTokenFakeTokenFakeTokenFake1"
    with open(env, "w") as f:
        f.write(f"BINGX_API_KEY={key}\nBINGX_SECRET={sec}\nTELEGRAM_BOT_TOKEN={tok}\nTELEGRAM_CHAT_ID=\n"
                "RISK_PCT=0.25   # % of equity\nLIVE_CONFIRM=YES\n")
    json.dump({"positions": {"BTC/USDT:USDT": {"symbol": "BTC/USDT:USDT", "side": "short", "qty": 0.001, "entry": 61000.5,
                                               "stop": 66000.0, "entry_time": "2026-10-20T00:07:11+00:00"}},
               "last_bar": {}, "equity": 987.65, "peak": 1003.2, "paper_cash": None},
              open(os.path.join(st, "state_live.json"), "w"))
    with open(os.path.join(st, "trades_live.csv"), "w") as f:
        f.write("symbol,side,R_est,reason\nETH/USDT:USDT,short,1.5,z_flip\nSOL/USDT:USDT,long,-1.0,stop(exchange)\n"
                "XRP/USDT:USDT,long,,stop\n")
    json.dump({"equity": 1001.0, "positions": {"ETH": {"dir": -1, "entry": 1500.0, "stop": 1560.0, "target": 1380.0,
                                                       "qty": 0.04, "t0": 1}}, "pending": {}, "last_bar": {},
               "ratio_cache": {}}, open(os.path.join(st, "state_crowd_paper.json"), "w"))
    with open(os.path.join(st, "trades_crowd_paper.csv"), "w") as f:
        f.write("symbol,dir,entry,exit,reason,R,pnl,t_entry,t_exit_bar\nBTC,1,1,1,target,2.0,5,1,2\n")
    with open(os.path.join(st, "bot.log"), "w") as f:
        f.write("2026-12-06 00:07:01Z [live] equity 987.65 USDT, peak 1003.20\n"
                f"2026-12-06 00:07:02Z BTC/USDT:USDT data error: bingx GET https://open-api.bingx.com/x?apiKey={key}&signature=deadbeef\n"
                f"2026-12-06 00:07:03Z telegram error: https://api.telegram.org/bot{tok}/sendMessage failed secret={sec}\n")
    lines = status.build(st, env, net=False)
    text = "\n".join(lines)
    assert len(lines) <= 60, len(lines)
    for s in (key, sec, tok, "deadbeef", "AAFakeToken"):
        assert s not in text, s
    assert "BINGX_API_KEY" in text and "TELEGRAM_CHAT_ID" in text.split("пустые:")[1].splitlines()[0]
    assert "equity 987.65" in text and "закрытых сделок 2, сумма R +0.50, средний R +0.250" in text
    assert "вход 61000.5 стоп 66000.0" in text and "закрытых сделок 1, сумма R +2.00" in text
    assert "gex: снимков 5 (v2 2)" in text and "битых строк 1" in text and "liq: строк 80" in text
    assert "heartbeat" in text and "redacted" in text
    assert len(status.build(os.path.join(root, "nope"), os.path.join(root, "nope.env"), net=False)) <= 60
    print("ok status: <= 60 lines, numbers correct, no secret from .env or bot.log leaks, missing state tolerated")


# ------------------------------------------------------------------ synthetic end-to-end

def _verdicts(res):
    return {t["id"]: t["verdict"] for fam in res.values() for t in fam["tests"]}


def _final(res):
    """Confirmatory verdicts frozen by the scheduled look (amendment A7): id -> verdict."""
    return {tid: r["verdict"] for fz in res.confirmatory["frozen"]["families"].values() for tid, r in fz["tests"].items()}


def test_synthetic(root):
    t0 = time.time()
    out = os.path.join(root, "strong")
    synth.generate(out, days=124, seed=11, effect="strong")
    st, px = os.path.join(out, "state"), "dir:" + os.path.join(out, "prices")
    T0 = pd.Timestamp(synth.START)
    # (1) A7: before the scheduled look the daily job cannot print a verdict, even with planted strong effects
    res, text = run_all.run(state=st, prices_src=px, secondary=False, quiet=True,
                            now=T0 + pd.Timedelta(days=110, hours=1))            # day 110 of the folder (T0 = 1st record)
    assert set(_verdicts(res).values()) <= {C.EXPLORATORY, "INSUFFICIENT"}, _verdicts(res)
    assert "CONFIRMED_STAT" not in text and "CANDIDATE" not in text and not _final(res), text
    assert "разведка" in text and "взгляд дня 120" in text and len(text.splitlines()) < 150
    assert not os.path.exists(os.path.join(st, run_all.FROZEN_NAME))
    # A9 (F4): no would-be verdict in the JSON either - 'why' is generic, 'attribution' is gone
    js = json.load(open(os.path.join(st, "analysis_report.json")))["exploratory_results"]
    ex = [t for f in js.values() for t in f["tests"] + f.get("secondary", []) if t["verdict"] == C.EXPLORATORY]
    assert len(ex) >= 6 and all(t["why"] == run_all.EXPLORE_WHY and "attribution" not in t for t in ex), ex
    # A9.12 (F12): day 110 = look day - 10: no CONF estimate / t / p of any test in the JSON or in sections 3 and 5
    full = json.load(open(os.path.join(st, "analysis_report.json")))
    assert set(full["hidden_before_look"]) == {"gex", "hl", "liq"}, full["hidden_before_look"]
    assert all(t.get("hidden_conf") and not {"est", "t_day", "t_week", "p", "p_floor"} & set(t["conf"])
               for t in ex if t.get("conf")), [t["conf"] for t in ex]
    # A9 (F5): section 3 shows no p and calls the CONF t exploratory; (F7) the family-wise warning is printed
    sec3 = text.split("## 3.")[1].split("## 4.")[0]
    assert "t посл. 40% (разведка)" in sec3 and "p CONF" not in text and "p плацебо" not in sec3, sec3
    assert sec3.count(f"| {run_all.HIDDEN_CELL} ") >= 8 * 6 and run_all.HIDDEN in sec3, sec3
    assert all(not {"est", "t_day"} & set(t.get(part) or {}) for t in ex for part in ("full", "exp")), ex
    # A9.15 (F13): no estimate / t / p anywhere in the hidden families - nested blocks (whales 'follow', liquidations
    # 'raw') and the descriptive block (liquidations 'sensitivity_all_rows', 'raw_*') included; none in section 4
    leak = _est_paths(full["exploratory_results"])
    assert not leak, leak[:10]
    assert full["hidden_before_look"]["liq"]["desc_keys_removed"] > 0
    sec4 = text.split("## 4.")[1].split("## 5.")[0]
    assert "t_day" not in sec4 and "(t " not in sec4 and "Чувствительность A3" in sec4 and run_all.HIDDEN in sec4, sec4
    assert "10–25%" in text.split("## 3.")[0]
    assert "7-дневной средней» (корреляция" in text and abs(res["gex"]["desc"]["g2_trend_phi"]) < 0.5   # A9.7
    # (2) the look is due (now >= T0 + 120 d + 3 d): verdicts on data before T0 + 120 d, frozen to the state folder
    res, text = run_all.run(state=st, prices_src=px, secondary=False, quiet=True, explore=False,
                            now=T0 + pd.Timedelta(days=124))
    v = _final(res)
    assert all(v[k] == "CONFIRMED_STAT" for k in ("G1", "G4", "G2", "G3", "L1", "L2")), v
    assert v["W1"] in ("NO_EFFECT", "CANDIDATE", "CONFIRMED_STAT"), v    # daily horizon: low power, see the power table
    w1 = v["W1"]
    fz = res.confirmatory["frozen"]["families"]
    assert all(r["look_day"] == 120 and r["cutoff"].startswith("2026-09-29") for f in fz.values() for r in f["tests"].values())
    assert fz["hl"]["tests"]["W1"]["full"]["est"] > 0 and fz["liq"]["tests"]["L1"]["full"]["est"] > 0.004
    assert "Окончательные вердикты" in text and "| CONFIRMED_STAT | расчёт после 2027-01-30 | ждёт повтора |" in text, text
    # A9.9 (F9): a CONFIRMED_STAT of the look is not final - it waits for the replication on (cutoff, cutoff + 120 d]
    assert all(r["final"]["pending"] and r["replication"]["due"][:10] == "2027-01-30" and r["final"]["verdict"] == "PENDING"
               for f in fz.values() for r in f["tests"].values() if r["verdict"] in ("CONFIRMED_STAT", "CANDIDATE"))
    assert "ждут повтора (A9.9, пока не результат)" in text and "**CONFIRMED_STAT**" not in text
    # A9: L1/L2 decided with the liquidation-shuffle placebo (1000 draws, floor 2/1001); critical values stored
    l1 = fz["liq"]["tests"]["L1"]
    assert abs(l1["conf"]["p_floor"] - 2 / 1001) < 1e-12 and l1["conf"]["p"] <= C.P_STAR and l1["attribution"], l1
    assert l1["crit"]["which"] == "day" and l1["crit"]["t_confirm"] >= 3.0 and "A9" in l1["why"]
    assert fz["hl"]["tests"]["W1"]["conf"]["p_floor"] > C.P_STAR                    # 43 shifts: decided by t (F2)
    assert fz["gex"]["tests"]["G2"]["attribution"] and "A9.8" in text                   # G2 beyond the price controls
    assert "attribution" not in fz["gex"]["tests"]["G3"]
    # A9.5 (F6): the look stores sha256 of the prereg and the five analysis files; the report prints them
    hs = fz["gex"]["looks"]["120"]["hashes"]
    assert set(hs) == {"loggers_prereg.md"} | {f"live/analysis/{n}" for n in C.HASHED} and \
        all(len(v) == 64 for v in hs.values()) and hs == C.code_hashes(), hs
    assert "Версия при взгляде" in text and hs["loggers_prereg.md"][:12] in text
    assert fz["gex"]["looks"]["120"]["rules"] == C.RULES and f"**{C.RULES}**" in text
    if C.baseline_hashes() and not C.hash_diff(C.code_hashes(), C.baseline_hashes()):
        assert "отличается от базы" not in text and f"текущий код = база {C.RULES}: да" in text, text
    stamp = {k: r["computed_at"] for f in fz.values() for k, r in f["tests"].items()}
    time.sleep(1.1)
    res2, _t = run_all.run(state=st, prices_src=px, secondary=False, quiet=True, explore=False,
                           now=T0 + pd.Timedelta(days=130))
    assert {k: r["computed_at"] for f in res2.confirmatory["frozen"]["families"].values() for k, r in f["tests"].items()} \
        == stamp                                                                  # frozen: never recomputed
    # A9.5: a code / protocol change after the look is flagged next to the frozen verdicts
    fzp = os.path.join(st, run_all.FROZEN_NAME)
    d = json.load(open(fzp))
    d["families"]["gex"]["looks"]["120"]["hashes"]["live/analysis/common.py"] = "0" * 64
    json.dump(d, open(fzp, "w"))
    _r, text2 = run_all.run(state=st, prices_src=px, secondary=False, quiet=True, explore=False,
                            now=T0 + pd.Timedelta(days=131))
    assert f"код взгляда отличается от базы {C.RULES}" in text2 and json.load(open(fzp))["families"]["gex"]["tests"]["G1"][
        "computed_at"] == stamp["G1"], text2
    # A9.10: a look frozen without the rules marker (older code) is superseded and recomputed on the same cutoff - the
    # recomputation is deterministic: the same numbers as the first computation
    d = json.load(open(fzp))
    before = {f: {k: (r["verdict"], r["conf"].get("est"), r["conf"].get("t_day"), r["conf"].get("p"))
                  for k, r in d["families"][f]["tests"].items()} for f in ("gex", "liq")}
    for f in ("gex", "liq"):
        d["families"][f]["looks"]["120"].pop("rules")
    del d["families"]["hl"]
    json.dump(d, open(fzp, "w"))
    res4, text4 = run_all.run(state=st, prices_src=px, secondary=False, quiet=True, explore=False,
                              now=T0 + pd.Timedelta(days=132))
    d = json.load(open(fzp))
    after = {f: {k: (r["verdict"], r["conf"].get("est"), r["conf"].get("t_day"), r["conf"].get("p"))
                 for k, r in d["families"][f]["tests"].items()} for f in ("gex", "liq")}
    assert after == before and all(d["families"][f]["superseded"] for f in ("gex", "liq")), (before, after)
    assert "не действуют" in text4 and "hl" in d["families"] and "superseded" not in d["families"]["hl"]
    # A9.22 (F22): the frozen file removed while its .bak is there -> no look is recomputed from scratch
    os.remove(os.path.join(st, run_all.FROZEN_NAME))
    assert os.path.exists(os.path.join(st, run_all.FROZEN_NAME + ".bak"))
    res5, text5 = run_all.run(state=st, prices_src=px, secondary=False, quiet=True, explore=False,
                              now=T0 + pd.Timedelta(days=133))
    assert not _final(res5) and "не читается" in text5 and not os.path.exists(os.path.join(st, run_all.FROZEN_NAME))
    # (3) a technical failure (no prices) is not a verdict and freezes nothing (a true first run: no file, no .bak)
    os.remove(os.path.join(st, run_all.FROZEN_NAME + ".bak"))
    res3, text3 = run_all.run(state=st, prices_src="none", secondary=False, quiet=True, explore=False,
                              now=T0 + pd.Timedelta(days=124))
    assert not _final(res3) and "ждёт цен" in text3
    shutil.rmtree(out)
    # (4) noise: nothing confirmed at the look, exploratory statuses only before it
    out = os.path.join(root, "noise")
    synth.generate(out, days=124, seed=12, effect="noise", fmt="v2")
    st, px = os.path.join(out, "state"), "dir:" + os.path.join(out, "prices")
    res, text = run_all.run(state=st, prices_src=px, secondary=True, quiet=True, now=T0 + pd.Timedelta(days=124))
    assert set(_verdicts(res).values()) <= {C.EXPLORATORY, "INSUFFICIENT"}
    v = _final(res)
    assert len([k for k in v if k in run_all.PRIMARY["gex"] + run_all.PRIMARY["hl"] + run_all.PRIMARY["liq"]]) == 8, v
    assert "CONFIRMED_STAT" not in v.values(), v
    assert len(text.splitlines()) < 150
    lag = res["liq"]["inventory"]["lag"]["okx"]                    # v2: ~40% of OKX rows published hours late
    assert 0.3 < lag["late_row_share"] < 0.5 and lag["lag_dist"][">1h"] > 0.3, lag
    assert res["liq"]["desc"]["sensitivity_all_rows"]["L1"]["cascades"] > res["liq"]["desc"]["cascades"]
    # the pre-registered auto-flip: invert the sides of one exchange and check that the toolkit notices
    liq = os.path.join(out, "state", "liq")
    for name in os.listdir(liq):
        p = os.path.join(liq, name)
        if not os.path.isfile(p):
            continue
        rows = open(p).read().splitlines()
        rows = [r.replace(",long,", ",#,").replace(",short,", ",long,").replace(",#,", ",short,")
                if ",binance," in r else r for r in rows]
        open(p, "w").write("\n".join(rows) + "\n")
    r2 = liq_eval.evaluate(liq, C.Prices("dir:" + os.path.join(out, "prices")), None, False, False)
    assert any("binance/v2" in w and "FLIPPED" in w for w in r2["warnings"]), r2["warnings"]
    shutil.rmtree(out)
    for fmt in ("v1", "v2"):                         # a 12-day sample: every test must say how many days are missing
        out = os.path.join(root, "short_" + fmt)
        synth.generate(out, days=12, seed=13, effect="strong", fmt=fmt)
        res, text = run_all.run(state=os.path.join(out, "state"), prices_src="dir:" + os.path.join(out, "prices"),
                                secondary=True, quiet=True)
        v = _verdicts(res)
        assert all(x == "INSUFFICIENT" for x in v.values()), (fmt, v)
        assert text.count("insufficient data: need") >= 6 and "analysis error" not in text, text
        if fmt == "v2":
            assert "Bybit: side flipped" not in text and "v1 0 / v2" in text
        else:
            assert "Bybit: side flipped" in text and "без времени биржи" in text
        shutil.rmtree(out)
    print(f"ok synthetic: no verdict before the look; at day 120 six planted effects CONFIRMED_STAT, W1 {w1}"
          f"; frozen and not recomputed; no prices -> nothing frozen; noise: 0 of 8 confirmed; late OKX rows excluded; "
          f"inverted sides caught; 12-day samples insufficient ({time.time() - t0:.0f}s)")


# ------------------------------------------------------------------ amendment A4/A5/A6: nothing reads the future

def _same(a, b, cols):
    """Row-by-row equality of two tables on `cols` (floats with tolerance, lists exactly)."""
    assert len(a) == len(b), (len(a), len(b))
    for c in cols:
        x, y = list(a[c]), list(b[c])
        for i, (p, q) in enumerate(zip(x, y)):
            if isinstance(p, (list, np.ndarray)):
                assert list(p) == list(q), (c, i, p, q)
            elif isinstance(p, (float, np.floating)) and (np.isnan(p) or np.isnan(q)):
                assert np.isnan(p) and np.isnan(q), (c, i, p, q)
            elif isinstance(p, (float, np.floating)):
                assert abs(p - q) <= 1e-9 * max(1.0, abs(p)), (c, i, p, q)
            else:
                assert p == q, (c, i, p, q)


def _truncation_liq(matcher, c, bars, cuts):
    """check_lookahead-style: recompute on data[: X + 1] and compare every event at k <= X with the full run.
    Returns the list of mismatching cut points."""
    idx = pd.date_range(synth.START, periods=len(c), freq="5min")
    frame = pd.DataFrame({"open": c, "high": c, "low": c, "close": c}, index=idx)
    full = liq_eval.cascade_table(bars, np.ones(len(c), bool), {"BTC": frame}, ["BTC"], matcher=matcher)
    bad = []
    for X in cuts:
        cut = liq_eval.cascade_table({k: v[:X + 1] for k, v in bars.items()}, np.ones(X + 1, bool), {"BTC": frame.iloc[:X + 1]},
                                     ["BTC"], matcher=matcher)
        a = full[full["k"] <= X].reset_index(drop=True)
        try:
            _same(a, cut, ["k", "d", "usd", "z", "n_match", "controls"])
            done = a["k"] + 48 <= X                                  # outcomes complete inside the truncated data
            _same(a[done], cut[done], ["y1h", "y4h", "y1h_plac", "y4h_plac"])
        except AssertionError:
            bad.append(X)
    return bad


def test_truncation(root):
    t0 = time.time()
    # (1) L1/L2 controls on arrays: the amended past-only matcher passes, the pre-amendment one is caught
    c, bars = synth.mechanical_arrays(days=40, seed=21)
    rng = np.random.default_rng(7)
    cuts = sorted(int(x) for x in rng.choice(np.arange(3 * 288, len(c) - 60), 12, replace=False))
    assert _truncation_liq(liq_eval.match_controls, c, bars, cuts) == []
    bad_v0 = _truncation_liq(liq_eval.match_placebo_v0, c, bars, cuts)
    assert len(bad_v0) >= 6, bad_v0                     # +-12 bars and controls after the event: look-ahead
    # (2) whale classes: whole-sample rule reads the future, the per-day past-only rule does not (A5)
    n_t = 10 * 96
    ts = pd.date_range("2026-10-01", periods=n_t, freq="15min", tz="UTC")
    act = np.zeros((n_t, 2), bool)
    act[:48, 0] = True                                  # wallet 0: a position for 12 h, then liquidated and gone
    act[:, 1] = True                                    # wallet 1: always in a position
    dd = {"ts": ts, "addr": ["0xa", "0xb"], "tracked": np.ones((n_t, 2), bool), "npos": act.astype(np.float32),
          "two": np.zeros((n_t, 2), bool), "gross": act * 100.0, "net": act * 100.0, "meta_flags": {"0xb": {"mm_turnover"}},
          "family": set(), "flag_first": {"0xb": pd.Timestamp("2026-10-04 12:00", tz="UTC")}}
    cut = {k: (v[:2 * 96] if isinstance(v, np.ndarray) else v) for k, v in dd.items()}
    cut["ts"] = ts[:2 * 96]
    assert whales_eval.classify(dd)[0] == "inactive" and whales_eval.classify(cut)[0] == "directional"   # look-ahead
    days, codes, _di = whales_eval.classify_asof(dd)
    _d2, codes2, _ = whales_eval.classify_asof({**cut, "meta_flags": {}, "flag_first": {}})
    names = np.array(whales_eval.CLASS_CODES)
    assert list(names[codes[:, 0]]) == ["new"] + ["directional"] * 5 + ["inactive"] * 4, names[codes[:, 0]]
    assert (codes[:2] == codes2).all()                                         # the same on truncated data
    assert list(names[codes[:, 1]]) == ["new"] + ["directional"] * 3 + ["mm_like"] * 6   # flag known from day 5 only
    # (3) whole pipeline, every family: cut the logger files at X, results before X must not move
    out = os.path.join(root, "trunc")
    synth.generate(out, days=24, seed=5, effect="strong", fmt="v2")
    st, pdir = os.path.join(out, "state"), "dir:" + os.path.join(out, "prices")
    X = synth.START + pd.Timedelta(days=17, hours=7, minutes=30)
    full_l = liq_eval.evaluate(os.path.join(st, "liq"), C.Prices(pdir), None, False, False)["tables"]["cascades"]
    cut_l = liq_eval.evaluate(os.path.join(st, "liq"), C.Prices(pdir), None, False, False, cutoff=X)["tables"]["cascades"]
    a = full_l[full_l["t"] <= X].reset_index(drop=True)
    b = cut_l[cut_l["t"] <= X].reset_index(drop=True)
    assert len(a) >= 20, len(a)
    _same(a, b, ["k", "d", "usd", "z", "n_match", "controls", "y1h", "y4h", "y1h_plac", "y4h_plac"])
    full_w = whales_eval.evaluate(os.path.join(st, "hl"), C.Prices(pdir), None, False)["tables"]["panel24"]
    cut_w = whales_eval.evaluate(os.path.join(st, "hl"), C.Prices(pdir), None, False, cutoff=X)["tables"]["panel24"]
    a, b = full_w[full_w["t"] < X].reset_index(drop=True), cut_w[cut_w["t"] < X].reset_index(drop=True)
    assert len(a) >= 40 and a["zF"].notna().sum() >= 20, (len(a), a["zF"].notna().sum())
    _same(a, b, ["t", "coin", "zF", "zN", "n_w", "y", "past"])
    gf = gex_eval.evaluate(os.path.join(st, "gex"), C.Prices(pdir), False)["tables"]
    gc = gex_eval.evaluate(os.path.join(st, "gex"), C.Prices(pdir), False, cutoff=X)["tables"]
    a, b = gf["touches"], gc["touches"]
    a = a[(a["t"] - C.BAR) < X].sort_values(["k", "kind", "bucket", "typ", "level"]).reset_index(drop=True)
    b = b.sort_values(["k", "kind", "bucket", "typ", "level"]).reset_index(drop=True)
    assert (a["kind"] == "real").sum() >= 20, len(a)
    _same(a, b, ["k", "kind", "bucket", "typ", "d", "level", "y1h", "y4h", "rev"])
    for fr in ("fr4", "fr1"):
        a, b = gf[fr][gf[fr]["t"] < X].reset_index(drop=True), gc[fr]
        _same(a, b, ["t", "net", "neg", "rv_b", "rv_b24", "rv_f", "zneg", "rv_b7d", "below7"])     # + A9.8 controls
    shutil.rmtree(out)
    print(f"ok truncation (A4-A6): L controls unchanged when later data is removed (12 cuts; the pre-amendment "
          f"controls fail at {len(bad_v0)} of 12), whale classes past-only (whole-sample rule caught), cascades / whale "
          f"panel / GEX touches and regime rows before the cut identical on cut logger files ({time.time() - t0:.0f}s)")


def test_null_rates():
    """A7 and A4 under the null: false positives of the schedule and the bias of the L controls (fast versions; the
    full studies are in results/loggers_amend.md)."""
    t0 = time.time()
    df = synth.schedule_null_study(sims=20_000, rates=(2.0,), chunk=5_000)
    r = {(x.schedule, x.rule): x for x in df.itertuples()}
    assert r[("sched", "t+p")].fpr <= C.P_STAR + 3 * r[("sched", "t+p")].mc_se, df
    assert r[("daily", "t+p")].fpr > 0.02 and r[("daily", "t")].fpr > 10 * r[("sched", "t")].fpr, df
    mn = synth.mechanical_null_study(source="synth")
    sm = synth.summarize_null(mn).set_index(["test", "design"])
    old, new = sm.loc[("L1", "v0")], sm.loc[("L1", "amended")]
    assert old["mean_t"] < -1.5 and new["mean_t"] > old["mean_t"] + 0.8, sm
    # A9.3: the shuffle placebo world carries the same continuation bias, so its p is not pulled down by it (the old
    # within-set permutation p is); the full study on real prices: results/loggers_amend2.md
    sh = synth.shuffle_null_study(worlds=8, draws=100)
    assert sh["p_shuffle"].notna().all() and sh["placebo_mean"].mean() < -0.2, sh
    assert sh["p_shuffle"].mean() > sh["p_sets"].mean() and (sh["verdict"] == "CONFIRMED_STAT").sum() == 0, sh
    print(f"ok null rates: one look FPR {100 * r[('sched', 't+p')].fpr:.2f}% +- {100 * r[('sched', 't+p')].mc_se:.2f}% vs "
          f"daily looks {100 * r[('daily', 't+p')].fpr:.1f}% (2 events/day, 20k sims); mechanical null L1 mean t "
          f"{old['mean_t']:+.2f} (old controls) -> {new['mean_t']:+.2f} (past-only); A9 shuffle placebo mean t "
          f"{sh['placebo_mean'].mean():+.2f}, mean p {sh['p_shuffle'].mean():.2f} vs within-set p "
          f"{sh['p_sets'].mean():.2f} ({time.time() - t0:.0f}s)")


# ------------------------------------------------------------------ amendment A9 (F1-F7 of the verification)

def test_a9_stats():
    """F1 small-sample critical values, F2 exact circular shifts and the placebo floor."""
    # F1: Student-t quantiles (reference values: scipy.stats.t.ppf, 2026-12-07)
    for (q, df), ref in {(0.9985, 47): 3.130279, (0.9985, 7): 4.442113, (0.975, 7): 2.364624, (0.975, 47): 2.011741,
                         (0.9985, 1): 212.2049, (0.975, 1000): 1.962339, (0.9985, 35): 3.189741}.items():
        assert abs(C.t_ppf(q, df) - ref) < 1e-4 * max(1.0, ref), (q, df, C.t_ppf(q, df), ref)
    assert C.t_crit({"t_day": 3.1, "n_days": 48}) == (C.t_ppf(0.9985, 47), C.t_ppf(0.975, 47), 48)
    assert C.t_crit({"t_day": 3.1, "n_days": 2})[0] == float("inf")
    assert C.t_crit({"t_week": 9.0, "t_day": 1.0, "n_weeks": 25, "n_days": 170})[2] == 25        # weeks from 20 on
    base = {"est": 1.0, "n_days": 48, "n_weeks": 8, "p": 0.001, "p_floor": 1 / 1001}
    assert C.verdict(base, base, {**base, "t_day": 3.10, "t_week": 9.0}, True, True)[0] == "CANDIDATE"   # 3.10 < 3.13
    v, why = C.verdict(base, base, {**base, "t_day": 3.20, "t_week": 0.5}, True, True)
    assert v == "CONFIRMED_STAT" and "3.13" in why and "48 clusters" in why, why
    assert C.verdict(base, base, {**base, "t_day": 2.005, "t_week": 2.5}, True, True)[0] == "NO_EFFECT"   # < 2.012
    assert C.verdict(base, base, {**base, "t_day": 9.0, "n_days": 2}, True, True)[0] == "NO_EFFECT"       # G < 3
    # F1 Monte Carlo: a CR1 t with 8 clusters vs 3.0 (the defect) and vs t_7(0.9985) (the fix)
    rng = np.random.default_rng(3)
    x = rng.normal(0, 1, (40_000, 8, 6)) + rng.normal(0, 0.5, (40_000, 8, 1))
    e = (x - x.mean(axis=(1, 2), keepdims=True)).sum(axis=2)
    t = x.mean(axis=(1, 2)) / (np.sqrt((e ** 2).sum(axis=1) * 8 / 7) / 48)
    old, new = float((np.abs(t) >= 3.0).mean()), float((np.abs(t) >= C.t_crit({"t_day": 1, "n_days": 8})[0]).mean())
    assert old > 0.012 and new < 0.0045, (old, new)
    # F2: every distinct shift when there are few of them; the floor of the placebo is reported and used
    assert list(C.shift_offsets(48, 3)) == list(range(3, 46))
    o = C.shift_offsets(2880, 72)
    assert len(o) == 1000 and len(set(o)) == 1000 and o.min() >= 72 and o.max() <= 2808
    assert len(C.shift_offsets(6, 3)) == 0
    draws = np.r_[np.linspace(-1, 1, 43)]
    assert C.placebo_p(1.5, draws) == 1 / 44 and C.p_floor(draws) == 1 / 44 and C.placebo_p(0.99, draws) == 3 / 44
    w = {**base, "t_day": 3.5, "p_floor": 1 / 44}
    v, why = C.verdict(base, base, {**w, "p": 1 / 44}, True, True)
    assert v == "CONFIRMED_STAT" and "decided by t" in why, why
    assert C.verdict(base, base, {**w, "p": 2 / 44}, True, True)[0] == "CANDIDATE"
    # W1 on a 120-day panel: CONF has 48 daily rows -> exactly 43 shifts, floor 1/44 (verifier: 43 distinct values)
    days = pd.date_range("2026-10-01", periods=120, freq="1D", tz="UTC")
    pan = pd.concat([pd.DataFrame({"t": days, "coin": c, "zF": rng.normal(0, 1, 120), "zN": rng.normal(0, 1, 120),
                                   "y": rng.normal(0, 0.03, 120), "past": rng.normal(0, 0.03, 120), "n_w": 10.0})
                     for c in ("BTC", "ETH", "SOL")], ignore_index=True)
    r = whales_eval.flow_test("W1", "", pan, "zF", days[0], days[-1], 24, 120, 10.0)
    assert abs(r["conf"]["p_floor"] - 1 / 44) < 1e-12 and r["conf"]["n_days"] == 48, r["conf"]
    print(f"ok A9 stats: t quantiles exact, CR1 t with 8 clusters |t|>=3 {100 * old:.1f}% -> {100 * new:.2f}% with "
          "t_7 critical value; all 43 shifts at day 120, floor 1/44 used only together with the t condition")


def test_a9_shuffle():
    """F3: the liquidation-shuffle placebo reproduces the real pipeline, keeps strata, is past-only and symmetric."""
    t0 = time.time()
    c, bars = synth.mechanical_arrays(days=60, seed=31)
    n = len(c)
    idx = pd.date_range(synth.START, periods=n, freq="5min")
    frame = pd.DataFrame({"open": c, "high": c, "low": c, "close": c}, index=idx)
    cov = np.ones(n, bool)
    cov[5000:5400] = False                                    # an outage: never shuffled, never a control
    px = {"BTC": frame}
    tab = liq_eval.cascade_table(bars, cov, px, ["BTC"])
    tab4 = liq_eval.cascade_table(bars, cov, px, ["BTC"], z_thr=4.0)
    t_a, t_b = idx[0], idx[-1]
    conf_start = C.split_bounds(t_a, t_b)[1]
    ident = liq_eval.shuffle_placebo(bars, cov, px, ["BTC"], conf_start, z_thrs=(3.0, 4.0), identity=True)
    for thr, tb in ((3.0, tab), (4.0, tab4)):
        for col, h in liq_eval.HORIZONS.items():
            ref = liq_eval.cascade_test("x", "", tb, col, t_a, t_b, 1.0, 60)["conf"]["t_day"]
            assert abs(ident[(thr, h)][0] - ref) < 1e-9, (thr, col, ident[(thr, h)][0], ref)
    # permutations stay inside (week x own-move bin) strata, move long and short together, leave the outage alone
    eng = liq_eval._ShuffleCoin("BTC", bars, cov, frame, (3.0,), conf_start)
    perm = eng.permutation(np.random.default_rng(1))
    assert (eng.strata[perm] == eng.strata).all() and (perm[~cov] == np.flatnonzero(~cov)).all()
    assert (perm != np.arange(n)).mean() > 0.5 and sorted(perm) == list(range(n))
    st = liq_eval.move_strata(c, idx, cov)
    assert (st[~cov] == -1).all() and len(np.unique(st[st >= 0] % 16)) >= 8
    # truncation: rows after X are not seen (outage-like), prices continue -> identical draws as on cut arrays
    X = 12_000
    cut_bars = {k: np.where(np.arange(n) <= X, v, 0.0) for k, v in bars.items()}
    cut_cov = cov & (np.arange(n) <= X)
    cs = idx[0] + (idx[X] - idx[0]) * 0.6
    a = liq_eval.shuffle_placebo(cut_bars, cut_cov, px, ["BTC"], cs, n_draws=40)
    short = {"BTC": frame.iloc[:X + 60]}
    b = liq_eval.shuffle_placebo({k: v[:X + 60] for k, v in cut_bars.items()}, cut_cov[:X + 60], short, ["BTC"], cs,
                                 n_draws=40)
    for k in a:
        assert np.allclose(a[k], b[k], equal_nan=True), k
    # equal-tailed p: a biased placebo world is part of the null
    d = np.random.default_rng(2).normal(-1.0, 0.7, 1000)
    assert liq_eval.shuffle_p(-1.0, d) > 0.8 and liq_eval.shuffle_p(5.0, d) == 2 / 1001
    assert liq_eval.shuffle_p(-1.0 - 2.5 * 0.7, d) < 0.05 and liq_eval.shuffle_p(+0.4, d) < 0.1
    # verdict uses the placebo p and prints the A9 note for BOTH signs (A8 flagged only delta < 0)
    rng = np.random.default_rng(4)
    t_ev = pd.date_range("2026-10-01", periods=400, freq="6h", tz="UTC")
    for sign in (1, -1):
        y = sign * 0.004 + rng.normal(0, 0.004, 400)
        tb = pd.DataFrame({"t": t_ev, "y1h": y, "y1h_plac": np.zeros(400)})
        r0 = liq_eval.cascade_test("L1", "", tb, "y1h", t_ev[0], t_ev[-1], 1.0, 100)
        assert r0["verdict"] == "NO_EFFECT" and not np.isfinite(r0["conf"]["p"])        # no placebo -> no verdict
        r = liq_eval.cascade_test("L1", "", tb, "y1h", t_ev[0], t_ev[-1], 1.0, 100, placebo=rng.normal(0, 1, 1000))
        assert r["verdict"] == "CONFIRMED_STAT" and "A9" in r["why"] and r["attribution"], r
        assert abs(r["conf"]["p_floor"] - 2 / 1001) < 1e-12
    print(f"ok A9 shuffle placebo: identity draw = cascade_table + cascade_test (6 variants), strata kept, outage "
          f"untouched, past-only (cut arrays give identical draws), equal-tailed p, symmetric A9 note "
          f"({time.time() - t0:.0f}s)")


# ------------------------------------------------------------------ amendment A9, second round (F8-F12, A9.8-A9.12)

def test_a9r2_f8():
    """F8 (A9.8): the weekly price controls are past-only and remove a 'gamma tracks the volatility regime' bias."""
    rng = np.random.default_rng(8)
    n = 40 * 288
    idx = pd.date_range("2026-10-01", periods=n, freq="5min", tz="UTC")
    vol = 0.001 * np.exp(0.5 * np.sin(np.arange(n) / (9 * 288)))                  # multi-week volatility regime
    c = 100 * np.exp(np.cumsum(rng.normal(0, 1, n) * vol))
    px = pd.DataFrame({"open": c, "high": c, "low": c, "close": c}, index=idx)
    ts = idx[::3] + pd.Timedelta(seconds=30)
    df = pd.DataFrame({"x.net": np.where(np.sin(np.arange(len(ts)) / (9 * 96)) > 0, -1.0, 1.0)}, index=ts)
    fr = gex_eval.regime_frame(df, px, "x.net", 48)
    assert {"rv_b7d", "below7"} <= set(fr) and fr["rv_b7d"].notna().mean() > 0.85, fr.isna().mean()
    # past-only: prices after bar X changed -> the controls of every grid bar <= X are identical
    X = 25 * 288
    px2 = px.copy()
    px2.iloc[X + 1:, :] = px2.iloc[X + 1:, :].to_numpy() * np.exp(rng.normal(0, 0.05, (n - X - 1, 1)))
    fr2 = gex_eval.regime_frame(df, px2, "x.net", 48)
    k = fr["t"] <= idx[X]
    _same(fr[k].reset_index(drop=True), fr2[k].reset_index(drop=True), ["rv_b7d", "below7", "rv_b", "rv_b24"])
    assert not np.allclose(fr.loc[~k, "rv_b7d"], fr2.loc[~k, "rv_b7d"], equal_nan=True)
    # hist (prices from T0 - 9 days) fills the controls from the first grid row on
    late = px[px.index >= idx[0] + pd.Timedelta(days=10)]
    fr3 = gex_eval.regime_frame(df, late, "x.net", 48, hist=px)
    fr4 = gex_eval.regime_frame(df, late, "x.net", 48)
    assert fr3["rv_b7d"].iloc[:30].notna().all() and fr4["rv_b7d"].iloc[:20].isna().all()   # 1000 bars = 20 rows
    # mechanism: ln RV forward = weekly regime + noise, gamma sign = the regime -> biased without, unbiased with F8
    m = 600
    t = pd.date_range("2026-10-01", periods=m, freq="4h", tz="UTC")
    reg = np.sin(np.arange(m) / 40.0)
    lw = -9 + 0.8 * reg + 0.05 * rng.normal(0, 1, m)
    fake = pd.DataFrame({"t": t, "rv_f": np.exp(lw + 0.4 * rng.normal(0, 1, m)), "rv_b": np.exp(lw + 0.4 * rng.normal(0, 1, m)),
                         "rv_b24": np.exp(lw + 0.25 * rng.normal(0, 1, m)), "rv_b7d": np.exp(lw), "below7": (reg < 0) * 1.0,
                         "slot": np.arange(m) % 6, "neg": (reg > 0.3) * 1.0})
    with_f8 = gex_eval._rv_prep(fake)()
    without = gex_eval._rv_prep(fake.drop(columns=["rv_b7d"]))()
    assert without["t_day"] > 4 and abs(with_f8["t_day"]) < 2.5, (without["t_day"], with_f8["t_day"])
    print(f"ok A9.8 (F8): 7-day controls past-only (cut at bar {X}: identical), hist fills them from T0; "
          f"regime-tracking gamma t {without['t_day']:+.1f} without -> {with_f8['t_day']:+.1f} with the controls")


class _FakePrices:
    """Stand-in for C.Prices: every coin has candles up to whatever is asked."""
    used, notes = {}, []

    def get(self, base, start, end):
        return pd.DataFrame({"close": [1.0, 1.0]}, index=pd.DatetimeIndex([end - pd.Timedelta(minutes=5), end]))


def _fake_test(tid, verdict, est, t_day=3.5, n_days=48):
    st = {"n": 300, "est": est, "t_day": t_day, "n_days": n_days, "n_weeks": 7, "p": 0.001, "p_floor": 1 / 1001}
    return {"id": tid, "label": tid, "primary": True, "unit": "coef", "family": "gex", "verdict": verdict,
            "why": "fake", "n": 300, "full": dict(st), "exp": dict(st), "conf": dict(st)}


def test_a9r2_replication(root):
    """F9 (A9.9) final verdicts after replication, F10 (A9.10) superseded looks / stored crit / baseline line,
    F12 (A9.12) CONF numbers hidden before the look."""
    # (1) the decision table
    fv = C.final_verdict
    assert fv(("NO_EFFECT", 0.1)) == ("NO_EFFECT", "final at the look", False)
    assert fv(("CONFIRMED_STAT", 0.1))[2] and fv(("CANDIDATE", -0.1))[2]                      # pending
    assert fv(("CONFIRMED_STAT", 0.1))[0] == "PENDING" == fv(("CANDIDATE", -0.1))[0]             # A9.18 (F16)
    assert fv(("CONFIRMED_STAT", 0.1), ("CANDIDATE", 0.02))[0] == "CONFIRMED_STAT"
    assert fv(("CONFIRMED_STAT", 0.1), ("CONFIRMED_STAT", -0.2))[0] == "NO_EFFECT"              # other sign
    assert fv(("CONFIRMED_STAT", 0.1), ("NO_EFFECT", 0.2))[0] == "NO_EFFECT"
    assert fv(("CANDIDATE", 0.1), ("CONFIRMED_STAT", 0.2))[0] == "CONFIRMED_STAT"
    assert fv(("CANDIDATE", 0.1), ("CANDIDATE", 0.2))[0] == "CANDIDATE"
    assert fv(("CANDIDATE", 0.1), ("CONFIRMED_STAT", -0.2))[0] == "NO_EFFECT"
    assert fv(("CONFIRMED_STAT", 0.1), ("INSUFFICIENT", np.nan))[0] == "INSUFFICIENT"
    # (2) confirmatory(): look day 120, replication on (cutoff, cutoff + 120], fallback to 180 when insufficient
    T0 = pd.Timestamp("2026-10-01 00:07", tz="UTC")
    st = os.path.join(root, "a9r2")
    os.makedirs(st)
    calls = []
    plan = {("look", 120): {"G1": ("CONFIRMED_STAT", 0.3), "G4": ("CANDIDATE", 0.01), "G2": ("CONFIRMED_STAT", 0.2),
                            "G3": ("NO_EFFECT", 0.05)},
            ("rep", 120): {"G1": ("CANDIDATE", 0.1), "G4": ("INSUFFICIENT", np.nan), "G2": ("CANDIDATE", -0.1)},
            ("rep", 180): {"G4": ("CONFIRMED_STAT", 0.02)}}

    def evaluate(fam, cutoff, start):
        kind = "look" if start is None else "rep"
        day = int(round((pd.Timestamp(cutoff) - (T0 if start is None else pd.Timestamp(start))) / pd.Timedelta(days=1)))
        calls.append((kind, day))
        return {"tests": [_fake_test(i, v, e) for i, (v, e) in plan[(kind, day)].items()], "secondary": []}
    res = {"gex": {"inventory": {"t0": T0}}}
    fp = _FakePrices()
    conf = run_all.confirmatory(res, evaluate, st, fp, T0 + pd.Timedelta(days=110), secondary=False)
    assert calls == [] and "взгляд дня 120" in conf["status"]["gex"]
    conf = run_all.confirmatory(res, evaluate, st, fp, T0 + pd.Timedelta(days=124), secondary=False)
    fz = conf["frozen"]["families"]["gex"]
    assert calls == [("look", 120)] and fz["looks"]["120"]["rules"] == C.RULES
    assert fz["tests"]["G3"]["final"]["verdict"] == "NO_EFFECT" and fz["tests"]["G1"]["final"]["pending"]
    assert fz["tests"]["G1"]["final"]["verdict"] == "PENDING" and fz["tests"]["G1"]["final"]["look_verdict"] == \
        "CONFIRMED_STAT"
    assert fz["tests"]["G1"]["replication"]["due"][:10] == "2027-06-01", fz["tests"]["G1"]["replication"]
    s = conf["status"]["gex"]
    assert "окончательно: G3 NO_EFFECT" in s and "ждут повтора" in s and "G1 CONFIRMED_STAT (расчёт после 2027-06-01)" in s, s
    conf = run_all.confirmatory(res, evaluate, st, fp, T0 + pd.Timedelta(days=244), secondary=False)
    fz = conf["frozen"]["families"]["gex"]
    assert calls == [("look", 120), ("rep", 120)], calls
    assert fz["tests"]["G1"]["final"]["verdict"] == "CONFIRMED_STAT" and not fz["tests"]["G1"]["final"]["pending"]
    assert fz["tests"]["G2"]["final"]["verdict"] == "NO_EFFECT" and "other sign" in fz["tests"]["G2"]["final"]["why"]
    g4 = fz["tests"]["G4"]
    assert g4["final"]["pending"] and g4["replication"]["rep_day"] == 180 and "120" in g4["replication"]["tries"]
    conf = run_all.confirmatory(res, evaluate, st, fp, T0 + pd.Timedelta(days=304), secondary=False)
    fz = conf["frozen"]["families"]["gex"]
    assert calls[-1] == ("rep", 180) and fz["tests"]["G4"]["final"]["verdict"] == "CONFIRMED_STAT"
    n_calls = len(calls)
    conf = run_all.confirmatory(res, evaluate, st, fp, T0 + pd.Timedelta(days=400), secondary=False)
    assert len(calls) == n_calls                                                       # everything frozen
    # (3) F10: a look frozen without the rules marker is superseded and recomputed on the same cutoff
    path = os.path.join(st, run_all.FROZEN_NAME)
    d = json.load(open(path))
    d["families"]["gex"]["looks"]["120"].pop("rules")
    d["families"]["gex"]["looks"]["120"].pop("hashes")
    json.dump(d, open(path, "w"))
    plan[("look", 120)] = {k: ("NO_EFFECT", 0.01) for k in ("G1", "G4", "G2", "G3")}
    conf = run_all.confirmatory(res, evaluate, st, fp, T0 + pd.Timedelta(days=401), secondary=False)
    fz = conf["frozen"]["families"]["gex"]
    assert calls[-1] == ("look", 120) and all(r["final"]["verdict"] == "NO_EFFECT" for r in fz["tests"].values())
    assert fz["superseded"][0]["tests"]["G1"]["verdict"] == "CONFIRMED_STAT" and fz["looks"]["120"]["rules"] == C.RULES
    assert any("superseded" in w for w in conf["warnings"])
    empty = {f: {"inventory": {}, "tests": [], "secondary": [], "desc": {}, "warnings": []} for f in ("gex", "hl", "liq")}

    class A:
        state = st
    text = run_all.build_report(empty, conf, fp, A, 1.0, T0 + pd.Timedelta(days=401))
    sec2 = text.split("## 2.")[1].split("## 3.")[0]
    assert "не действуют" in sec2 and "G1 CONFIRMED_STAT" in sec2 and f"**{C.RULES}**" in sec2, sec2
    assert "(day, ≥ 3.13)" in sec2 and "окончательно" in sec2, sec2              # stored crit (48 clusters)
    # the stored threshold is printed, not one recomputed by today's code
    fz["tests"]["G3"]["crit"]["t_confirm"] = 9.99
    text = run_all.build_report(empty, conf, fp, A, 1.0, T0 + pd.Timedelta(days=401))
    assert "≥ 9.99" in text
    base_ok = not C.hash_diff(C.code_hashes(), C.baseline_hashes()) if C.baseline_hashes() else False
    assert (f"текущий код = база {C.RULES}: да" in text) == base_ok, text.split("## 2.")[1][:300]
    # (4) F12: hidden from look day - 10 until the look is frozen, per family, only tests not yet frozen
    def ex(ids):
        return {"tests": [{"id": i, "verdict": C.EXPLORATORY, "conf": {"n": 9, "est": 0.1, "t_day": 2.5, "p": 0.01,
                                                                          "p_floor": 0.004}} for i in ids],
                "secondary": [{"id": "g.x", "verdict": C.EXPLORATORY, "conf": {"n": 9, "est": 0.1, "t_day": 2.0}}]}
    fr = {"frozen": {"families": {"gex": {"t0": T0.isoformat(), "tests": {}, "looks": {}, "secondary_read": []}}}}
    r = {"gex": ex(run_all.PRIMARY["gex"])}
    assert run_all.hide_before_look(r, fr, T0 + pd.Timedelta(days=109, hours=23)) == {}
    assert r["gex"]["tests"][0]["conf"]["t_day"] == 2.5
    h = run_all.hide_before_look(r, fr, T0 + pd.Timedelta(days=110))
    assert h == {"gex": {"look_day": 120, "tests": 5, "desc_keys_removed": 0}}, h
    assert all(set(t["conf"]) == {"n"} and t["hidden_conf"] for t in r["gex"]["tests"] + r["gex"]["secondary"])
    r2 = {"gex": {"tests": [{"id": "G1", "verdict": C.EXPLORATORY, "real_vs0": {"est": 1.0}, "full": {"n": 5, "est": 0.2,
                                                                                             "t_day": 3.0},
                             "exp": {"n": 3, "est": 0.1, "t_day": 1.0}, "conf": {"n": 2, "est": 0.3, "t_day": 2.0}}],
                  "secondary": []}}
    run_all.hide_before_look(r2, fr, T0 + pd.Timedelta(days=115))
    g = r2["gex"]["tests"][0]                                # EXP and full hidden too: CONF = full - EXP otherwise
    assert g["full"] == {"n": 5} and g["exp"] == {"n": 3} and "real_vs0" not in g, g
    fr["frozen"]["families"]["gex"]["tests"] = {"G1": {}, "G2": {}, "G3": {}}
    fr["frozen"]["families"]["gex"]["looks"] = {"120": {}}
    r = {"gex": ex(run_all.PRIMARY["gex"])}
    assert run_all.hide_before_look(r, fr, T0 + pd.Timedelta(days=150), secondary=False) == {}
    h = run_all.hide_before_look(r, fr, T0 + pd.Timedelta(days=171), secondary=False)
    assert h["gex"]["look_day"] == 180 and [t["id"] for t in r["gex"]["tests"] if t.get("hidden_conf")] == ["G4"], r
    shutil.rmtree(st)
    print("ok A9.9-A9.12: final verdict table; replication on (cutoff, +120 d] with fallback to +180 d; CONFIRMED_STAT "
          "final only after a same-sign replication; looks without rules marker superseded and recomputed; stored "
          "thresholds printed; CONF numbers hidden from day D-10 until the look")


# ------------------------------------------------------------------ amendment A9 continuation (rules A9r3, A9.15-A9.18)

def _est_paths(o, path=""):
    """Paths of every estimate key (run_all.HIDE_KEYS) holding a finite number, at any depth (A9.15 check)."""
    out = []
    if isinstance(o, dict):
        for k, v in o.items():
            p = f"{path}.{k}" if path else str(k)
            if k in run_all.HIDE_KEYS and isinstance(v, (int, float)) and not isinstance(v, bool) and np.isfinite(v):
                out.append(p)
            out += _est_paths(v, p)
    elif isinstance(o, (list, tuple)):
        for i, v in enumerate(o):
            out += _est_paths(v, f"{path}[{i}]")
    return out


def test_a9r3_f14():
    """F14 (A9.16): day-of-week fixed effects in G2 and the gamma -> RV variants remove a weekly-calendar confound."""
    rng = np.random.default_rng(14)
    n = 30 * 288
    idx = pd.date_range("2026-10-01", periods=n, freq="5min", tz="UTC")          # 2026-10-01 is a Thursday
    c = 100 * np.exp(np.cumsum(rng.normal(0, 0.001, n)))
    px = pd.DataFrame({"open": c, "high": c, "low": c, "close": c}, index=idx)
    ts = idx[::3] + pd.Timedelta(seconds=30)
    df = pd.DataFrame({"x.net": rng.choice([-1.0, 1.0], len(ts))}, index=ts)
    fr = gex_eval.regime_frame(df, px, "x.net", 48)
    t = pd.DatetimeIndex(fr["t"])
    assert "dow" in fr and (fr["dow"].to_numpy() == np.asarray([d.weekday() for d in t])).all(), fr[["t", "dow"]].head()
    assert fr.loc[0, "dow"] == 3                                                  # Thursday, Monday = 0
    # mechanism: ln RV forward lower on Sat/Sun; gamma negative from Friday 08:00 to Monday 00:00 UTC (15% flipped);
    # over 40 seeds: t -11.2 on average without the control, -0.24 (sd 0.88) with it
    rng = np.random.default_rng(1)
    m = 6 * 7 * 20
    t = pd.date_range("2026-10-05", periods=m, freq="4h", tz="UTC")              # a Monday
    dow = np.asarray([d.weekday() for d in t])
    how = dow * 24 + np.asarray([d.hour for d in t])
    neg = (how >= 4 * 24 + 8).astype(float)
    neg = np.where(rng.random(m) < 0.15, 1 - neg, neg)
    lw = -9 - 0.6 * (dow >= 5) - 0.2 * (dow == 4) + 0.3 * rng.normal(0, 1, m)
    fake = pd.DataFrame({"t": t, "rv_f": np.exp(lw), "rv_b": np.exp(-9 + 0.3 * rng.normal(0, 1, m)),
                         "rv_b24": np.exp(-9 + 0.1 * rng.normal(0, 1, m)), "rv_b7d": np.exp(-9 + 0.01 * rng.normal(0, 1, m)),
                         "below7": (rng.random(m) < 0.5) * 1.0, "slot": np.arange(m) % 6, "neg": neg, "dow": dow})
    with_f14 = gex_eval._rv_prep(fake)()
    without = gex_eval._rv_prep(fake.drop(columns=["dow"]))()
    assert without["t_day"] < -4 and abs(with_f14["t_day"]) < 2.5, (without["t_day"], with_f14["t_day"])
    phi = gex_eval._phi(fake["neg"], (fake["dow"] >= 5).astype(float))
    assert 0.4 < phi < 0.9, phi
    res = gex_eval.regime_test("G2", "x", fake.assign(rv_f=np.exp(lw)), t[0], t[-1], gex_eval._rv_prep, gex_eval.ECON_RV, 48)
    assert abs(res["wkend_phi"] - phi) < 1e-9, res.get("wkend_phi")
    print(f"ok A9.16 (F14): day of week on the grid (Monday = 0); calendar gamma t {without['t_day']:+.1f} without -> "
          f"{with_f14['t_day']:+.1f} with day-of-week effects; phi(gamma, weekend) {phi:+.2f} reported")


def test_a9r3_hiding_supersede(root):
    """F13 (A9.15) hiding at any depth incl. desc; F15 (A9.17) only looks without marker / pre-A9r2 are recomputed,
    other markers stay frozen with a deviation; F16 (A9.18) final.verdict = PENDING until the replication."""
    T0 = pd.Timestamp("2026-10-01 00:07", tz="UTC")
    # (1) F13: nested blocks (whales 'follow', liquidations 'raw') and the family's desc are stripped too
    nested = {"n": 40, "est": 0.01, "t_day": 2.2, "t_week": 2.0, "sd": 0.02, "t": 2.5}
    part = {"n": 40, "est": 0.1, "t_day": 3.1, "p": 0.01, "p_floor": 0.02, "follow": dict(nested), "raw": dict(nested),
            "deeper": {"x": [{"est": 0.3, "n": 2}]}}
    def fam_res(ids):
        return {"tests": [{"id": i, "verdict": C.EXPLORATORY, "mde": 0.01, "n": 40, "follow_full": dict(nested),
                           "full": json.loads(json.dumps(part)), "exp": json.loads(json.dumps(part)),
                           "conf": json.loads(json.dumps(part))} for i in ids],
                "secondary": [{"id": "x.sec", "verdict": C.EXPLORATORY, "conf": json.loads(json.dumps(part))}],
                "desc": {"cascades": 12, "sensitivity_all_rows": {"L1": {"est": 0.002, "t_day": 1.9, "n": 30, "cascades": 31}},
                         "raw_long_y1h": dict(nested), "matched_share": 0.8}}
    fr = {"frozen": {"families": {f: {"t0": T0.isoformat(), "tests": {}, "looks": {}, "secondary_read": []}
                                  for f in ("hl", "liq")}}}
    r = {"hl": fam_res(run_all.PRIMARY["hl"]), "liq": fam_res(run_all.PRIMARY["liq"])}
    assert run_all.hide_before_look(r, fr, T0 + pd.Timedelta(days=109)) == {} and _est_paths(r)
    h = run_all.hide_before_look(r, fr, T0 + pd.Timedelta(days=112))
    assert set(h) == {"hl", "liq"} and not _est_paths(r), _est_paths(r)
    assert r["liq"]["desc"]["sensitivity_all_rows"]["L1"] == {"n": 30, "cascades": 31} and r["liq"]["desc"]["cascades"] == 12
    assert r["hl"]["tests"][0]["conf"]["follow"] == {"n": 40} and "follow_full" not in r["hl"]["tests"][0]
    assert all("mde" not in t for f in ("hl", "liq") for t in r[f]["tests"]), "A9.23: MDE must be hidden in the window"
    # frozen tests keep their exploratory numbers (A9.12: only tests not yet frozen are hidden)
    fr["frozen"]["families"]["liq"]["tests"] = {"L1": {}}
    r = {"liq": fam_res(run_all.PRIMARY["liq"])}
    run_all.hide_before_look(r, fr, T0 + pd.Timedelta(days=112))
    left = _est_paths(r)
    assert left and all(p.startswith("liq.tests[0].") for p in left), left
    # report section 4 while hidden: the liquidation sensitivity / cascade-return lines carry no numbers
    rp = {f: {"inventory": {}, "tests": [], "secondary": [], "desc": {}, "warnings": []} for f in ("gex", "hl")}
    rp["liq"] = fam_res(run_all.PRIMARY["liq"])
    rp["liq"]["desc"].update({f"raw_{sd}_{c}": dict(nested) for sd in ("long", "short") for c in ("y15m", "y1h", "y4h")})
    for t in rp["liq"]["tests"]:
        t["label"] = t["id"]
    frz = {"frozen": {"families": {"liq": {"t0": T0.isoformat(), "tests": {}, "looks": {}, "secondary_read": []}}},
           "status": {}, "warnings": []}
    A = type("A", (), {"state": root})
    txt = run_all.build_report(rp, dict(frz, hidden={}), _FakePrices(), A, 1.0, T0 + pd.Timedelta(days=100))
    s4 = txt.split("## 4.")[1].split("## 5.")[0]
    assert "(t_day +1.90" in s4 and "(t +2.20)" in s4, s4                          # before the window: visible
    frz["hidden"] = run_all.hide_before_look(rp, frz, T0 + pd.Timedelta(days=112))
    txt = run_all.build_report(rp, frz, _FakePrices(), A, 1.0, T0 + pd.Timedelta(days=112))
    s4 = txt.split("## 4.")[1].split("## 5.")[0]
    assert "t_day" not in s4 and "(t " not in s4 and "%" not in s4 and run_all.HIDDEN in s4, s4
    assert not _est_paths(rp["liq"]) and "## 3." in txt and txt.split("## 3.")[1].count(run_all.HIDDEN_CELL) >= 12
    s3rows = [ln for ln in txt.split("## 3.")[1].split("## 4.")[0].splitlines() if ln.startswith("| L")]
    assert s3rows and all(ln.split("|")[9].strip() == run_all.HIDDEN_CELL for ln in s3rows), s3rows   # A9.23: MDE column
    # (2) F15: looks frozen under other rules stay frozen (deviation recorded once); pre-A9r2 ones are recomputed
    st = os.path.join(root, "a9r3")
    os.makedirs(st)
    calls = []

    def evaluate(fam, cutoff, start):
        calls.append((fam, start is None))
        return {"tests": [_fake_test(i, "NO_EFFECT", 0.01) for i in run_all.PRIMARY["gex"]], "secondary": []}
    res = {"gex": {"inventory": {"t0": T0}}}
    fp = _FakePrices()
    path = os.path.join(st, run_all.FROZEN_NAME)
    look = {"cutoff": (T0 + pd.Timedelta(days=120)).isoformat(), "computed_at": "2027-02-01T01:30:00+00:00",
            "finalized": ["G1", "G4", "G2", "G3"], "hashes": {}}
    tests = {i: dict(_fake_test(i, "CONFIRMED_STAT" if i == "G2" else "NO_EFFECT", 0.2), look_day=120,
                     cutoff=look["cutoff"]) for i in run_all.PRIMARY["gex"]}
    for i in tests:
        run_all._set_final(tests[i])
    assert tests["G2"]["final"]["verdict"] == "PENDING" and tests["G2"]["final"]["look_verdict"] == "CONFIRMED_STAT"
    for rules, kept in (("A9r2", True), ("A9r3", True), ("A9r1", False), (None, False), ("", False), ("A8", False)):
        lk = dict(look, **({"rules": rules} if rules is not None else {}))
        json.dump({"families": {"gex": {"t0": T0.isoformat(), "tests": json.loads(json.dumps(tests)),
                                        "secondary_read": [], "looks": {"120": lk}}}}, open(path, "w"))
        n0 = len(calls)
        conf = run_all.confirmatory(res, evaluate, st, fp, T0 + pd.Timedelta(days=130), secondary=False)
        fz = conf["frozen"]["families"]["gex"]
        if kept:
            assert len(calls) == n0 and fz["tests"]["G2"]["verdict"] == "CONFIRMED_STAT" and "superseded" not in fz, fz
            assert fz["deviations"] == [dict(fz["deviations"][0], look="120", rules=rules, current=C.RULES)]
            assert any("kept frozen" in w for w in conf["warnings"]), conf["warnings"]
            conf2 = run_all.confirmatory(res, evaluate, st, fp, T0 + pd.Timedelta(days=131), secondary=False)
            assert len(conf2["frozen"]["families"]["gex"]["deviations"]) == 1 and len(calls) == n0   # recorded once
            text = run_all.build_report({f: {"inventory": {}, "tests": [], "secondary": [], "desc": {}, "warnings": []}
                                         for f in ("gex", "hl", "liq")}, conf2, fp, type("A", (), {"state": st}), 1.0,
                                        T0 + pd.Timedelta(days=131))
            sec7 = text.split("## 7.")[1].split("## 8.")[0]
            assert rules in sec7 and "A9.17" in sec7 and "не пересчитан" in sec7, sec7
            assert "ждёт повтора" in text and "**CONFIRMED_STAT**" not in text
        else:
            assert len(calls) == n0 + 1 and fz["superseded"] and fz["looks"]["120"]["rules"] == C.RULES, (rules, fz)
            assert all(r["verdict"] == "NO_EFFECT" for r in fz["tests"].values()) and not fz.get("deviations")
    # the next bump (current -> a later marker) keeps looks of the current marker frozen as well
    old_rules = C.RULES
    try:
        json.dump({"families": {"gex": {"t0": T0.isoformat(), "tests": json.loads(json.dumps(tests)), "secondary_read": [],
                                        "looks": {"120": dict(look, rules=old_rules)}}}}, open(path, "w"))
        C.RULES = old_rules + "x"                                  # e.g. A9r4 -> A9r4x (stands for a later bump)
        n0 = len(calls)
        conf = run_all.confirmatory(res, evaluate, st, fp, T0 + pd.Timedelta(days=130), secondary=False)
        fz = conf["frozen"]["families"]["gex"]
        assert len(calls) == n0 and fz["deviations"][0]["rules"] == old_rules and fz["deviations"][0]["current"] == C.RULES
    finally:
        C.RULES = old_rules
    shutil.rmtree(st)
    print("ok A9.15-A9.18: estimates hidden at any depth and in desc (frozen tests keep theirs); looks frozen under another "
          "marker stay frozen with one deviation record (also at the next bump), unmarked / pre-A9r2 looks recomputed; "
          "final.verdict PENDING until the replication")


# ------------------------------------------------------------------ amendment A9 continuation (rules A9r4, A9.21-A9.25)

def _additive_a9r3(fr):
    """The A9r3 regression (A9.16: separate 4h-slot and day-of-week dummies), for comparison only."""
    y = np.log(fr["rv_f"].to_numpy(float))
    rest = [np.log(fr[c].to_numpy(float)) for c in ("rv_b", "rv_b24", "rv_b7d")] + [fr["below7"].to_numpy(float)]
    rest += [(fr["slot"].to_numpy() == v).astype(float) for v in sorted(fr["slot"].unique())[1:]]
    rest += [(fr["dow"].to_numpy() == v).astype(float) for v in sorted(fr["dow"].unique())[1:]]
    return C.ols_cluster(np.column_stack([fr["neg"].to_numpy(float)] + rest), y, pd.DatetimeIndex(fr["t"]))


def test_a9r4_cells():
    """F18 (A9.21): day-of-week x 4-hour-block cells remove a weekday x session calendar confound that the additive
    day-of-week + slot dummies of A9r3 leave; cell coding per grid; calendar R^2 / max |phi| in the report."""
    rng = np.random.default_rng(21)
    m = 6 * 7 * 24
    t = pd.date_range("2026-10-05", periods=m, freq="4h", tz="UTC")               # a Monday
    dow = np.asarray([d.weekday() for d in t])
    hr = np.asarray([d.hour for d in t])
    us = ((dow < 5) & (hr >= 12) & (hr < 20)).astype(float)                       # weekday x US session
    neg = np.where(rng.random(m) < 0.15, 1 - us, us)
    # ln RV: weekday US session much higher than weekend afternoons (an interaction, not dow + slot)
    lw = -9 + 0.5 * us - 0.3 * (dow >= 5) + 0.2 * ((hr >= 12) & (hr < 20)) + 0.3 * rng.normal(0, 1, m)
    fake = pd.DataFrame({"t": t, "rv_f": np.exp(lw), "rv_b": np.exp(-9 + 0.3 * rng.normal(0, 1, m)),
                         "rv_b24": np.exp(-9 + 0.1 * rng.normal(0, 1, m)), "rv_b7d": np.exp(-9 + 0.01 * rng.normal(0, 1, m)),
                         "below7": (rng.random(m) < 0.5) * 1.0, "slot": hr // 4, "neg": neg, "dow": dow})
    add = _additive_a9r3(fake)
    cells = gex_eval._rv_prep(fake)()
    assert add["t_day"] > 4 and abs(cells["t_day"]) < 2.5, (add["t_day"], cells["t_day"])
    cl = gex_eval.calendar_cell(fake)
    assert set(np.unique(cl)) == {d * 10 + b for d in range(7) for b in range(6)}
    r2, phmax = gex_eval.calendar_link(fake)
    phiw = gex_eval._phi(fake["neg"], (fake["dow"] >= 5).astype(float))
    assert 0.3 < r2 < 0.8 and 0.1 < phmax < 0.5 and abs(phiw) < 0.4, (r2, phmax, phiw)
    r2_0, _ = gex_eval.calendar_link(fake.assign(neg=(rng.random(m) < 0.5) * 1.0))
    assert r2_0 < 0.1, r2_0
    res = gex_eval.regime_test("G2", "x", fake, t[0], t[-1], gex_eval._rv_prep, gex_eval.ECON_RV, 48)
    assert abs(res["cal_r2"] - r2) < 1e-9 and abs(res["cal_phi_max"] - phmax) < 1e-9
    # cell coding on the real grids: 4h grid -> cells only; 1h grid -> cells + hour slots; 24h grid -> day of week
    rng = np.random.default_rng(3)
    n = 21 * 288
    idx = pd.date_range("2026-10-05", periods=n, freq="5min", tz="UTC")
    c = 100 * np.exp(np.cumsum(rng.normal(0, 0.001, n)))
    px = pd.DataFrame({"open": c, "high": c, "low": c, "close": c}, index=idx)
    ts = idx[::3] + pd.Timedelta(seconds=30)
    df = pd.DataFrame({"x.net": rng.choice([-1.0, 1.0], len(ts))}, index=ts)
    for hz, n_slot, n_blk in ((48, 6, 6), (12, 24, 6), (288, 1, 1)):
        fr = gex_eval.regime_frame(df, px, "x.net", hz).dropna(subset=["neg"]).reset_index(drop=True)
        cl = gex_eval.calendar_cell(fr)
        assert len(np.unique(cl)) == 7 * n_blk and fr["slot"].nunique() == n_slot, (hz, len(np.unique(cl)))
        assert (cl // 10 == fr["dow"].to_numpy()).all() and (cl % 10 == pd.DatetimeIndex(fr["t"]).hour // 4).all()
    # 1h grid: a within-block hour pattern shared by gamma and RV is absorbed by the hour slots kept on top of the cells
    m1 = 24 * 7 * 6
    t1 = pd.date_range("2026-10-05", periods=m1, freq="1h", tz="UTC")
    h1 = np.asarray([d.hour for d in t1])
    d1 = np.asarray([d.weekday() for d in t1])
    g1 = ((h1 % 4) == 1).astype(float)
    g1 = np.where(rng.random(m1) < 0.15, 1 - g1, g1)
    fr1 = pd.DataFrame({"t": t1, "rv_f": np.exp(-9 + 0.5 * ((h1 % 4) == 1) + 0.3 * rng.normal(0, 1, m1)),
                        "rv_b": np.exp(-9 + 0.3 * rng.normal(0, 1, m1)), "rv_b24": np.exp(-9 + 0.1 * rng.normal(0, 1, m1)),
                        "rv_b7d": np.exp(-9 + 0.01 * rng.normal(0, 1, m1)), "below7": (rng.random(m1) < 0.5) * 1.0,
                        "slot": h1, "neg": g1, "dow": d1})
    assert abs(gex_eval._rv_prep(fr1)()["t_day"]) < 2.5
    print(f"ok A9.21 (F18): weekday x session gamma t {add['t_day']:+.1f} with additive day + slot dummies (A9r3) -> "
          f"{cells['t_day']:+.1f} with day x 4h-block cells; calendar R^2 {r2:.2f} (random gamma {r2_0:.2f}), "
          f"max |phi| {phmax:.2f}, phi(weekend) {phiw:+.2f}; cells 42 / 42 + 24 hour slots / 7 on the 4h / 1h / 24h grids")


def test_a9r4_frozen_and_cap(root):
    """F22 (A9.22): an unreadable or vanished (with .bak left) frozen file computes no look and is not overwritten; a
    .bak copy is kept on every save; a true first run still starts. A9.21 switch: fallback-look cap for gamma -> RV."""
    T0 = pd.Timestamp("2026-10-01 00:07", tz="UTC")
    st = os.path.join(root, "a9r4")
    os.makedirs(st)
    path = os.path.join(st, run_all.FROZEN_NAME)
    calls = []

    def evaluate(fam, cutoff, start):
        calls.append((fam, cutoff, start))
        return {"tests": [_fake_test(i, "NO_EFFECT", 0.01) for i in run_all.PRIMARY["gex"]], "secondary": []}
    res = {"gex": {"inventory": {"t0": T0}}}
    fp = _FakePrices()
    blank = {f: {"inventory": {}, "tests": [], "secondary": [], "desc": {}, "warnings": []} for f in ("gex", "hl", "liq")}
    A = type("A", (), {"state": st})
    # first run: no file, no .bak -> the look is computed and frozen; the second save keeps a .bak of the first
    conf = run_all.confirmatory(res, evaluate, st, fp, T0 + pd.Timedelta(days=130), secondary=False)
    assert len(calls) == 1 and not conf.get("frozen_error") and os.path.exists(path) and not os.path.exists(path + ".bak")
    good = open(path).read()
    fz = json.loads(good)
    fz["families"]["gex"]["note"] = "second write"
    run_all._save_frozen(path, fz)
    assert open(path + ".bak").read() == good and "second write" in open(path).read()
    # unreadable file: nothing computed, nothing written, the report says so and gives no verdicts
    for bad in ("{not json", json.dumps({"families": []}), ""):
        with open(path, "w") as f:
            f.write(bad)
        n0 = len(calls)
        conf = run_all.confirmatory(res, evaluate, st, fp, T0 + pd.Timedelta(days=260), secondary=False)
        assert len(calls) == n0 and conf.get("frozen_error") and open(path).read() == bad, (bad, conf)
        assert "A9.22" in conf["status"]["gex"] and any("A9.22" in w for w in conf["warnings"])
        text = run_all.build_report(blank, conf, fp, A, 1.0, T0 + pd.Timedelta(days=260))
        s2 = text.split("## 2.")[1].split("## 3.")[0]
        assert "не читается" in s2 and "Окончательных вердиктов пока нет" not in s2 and "NO_EFFECT" not in s2, s2
    # the hiding window still applies (T0 from the data, no frozen test): day 112 hides the open tests
    rr = {"gex": {"inventory": {"t0": T0}, "tests": [{"id": "G1", "verdict": C.EXPLORATORY, "mde": 0.1,
                                                      "conf": {"est": 0.1, "t_day": 2.0, "n": 5}}], "desc": {}}}
    conf = run_all.confirmatory(rr, evaluate, st, fp, T0 + pd.Timedelta(days=112), secondary=False)
    hid = run_all.hide_before_look(rr, conf, T0 + pd.Timedelta(days=112), secondary=False)
    assert "gex" in hid and not _est_paths(rr) and "mde" not in rr["gex"]["tests"][0]
    # vanished file with a .bak left: same as unreadable; restoring the .bak lets the code go on without a new look
    os.remove(path)
    n0 = len(calls)
    conf = run_all.confirmatory(res, evaluate, st, fp, T0 + pd.Timedelta(days=260), secondary=False)
    assert len(calls) == n0 and conf.get("frozen_error") and not os.path.exists(path)
    shutil.copy2(path + ".bak", path)
    conf = run_all.confirmatory(res, evaluate, st, fp, T0 + pd.Timedelta(days=131), secondary=False)
    assert len(calls) == n0 and not conf.get("frozen_error") and conf["frozen"]["families"]["gex"]["looks"]["120"]
    # A9.21 switch (decided by the A9.26 null check): fallback looks of gamma -> RV capped at CANDIDATE when it is on
    def sm(tid, day, rv="CONFIRMED_STAT"):
        x = dict(_fake_test(tid, "CONFIRMED_STAT", 0.2), look_day=day)
        x["replication"] = {"verdict": rv, "conf": {"est": 0.2}}
        return run_all._set_final(x)["final"]["verdict"]
    old = run_all.RV_FALLBACK_CAP
    try:
        run_all.RV_FALLBACK_CAP = True
        assert [sm("G2", 120), sm("G2", 180), sm("g.rv.deribit_BTC.all.1h", 240), sm("W1", 240), sm("G1", 180)] == \
            ["CONFIRMED_STAT", "CANDIDATE", "CANDIDATE", "CONFIRMED_STAT", "CONFIRMED_STAT"]
        run_all.RV_FALLBACK_CAP = False
        assert sm("G2", 240) == "CONFIRMED_STAT"
    finally:
        run_all.RV_FALLBACK_CAP = old
    shutil.rmtree(st)
    print(f"ok A9.22 (F22): unreadable / vanished frozen file -> no look, file untouched, report says so; .bak kept on "
          f"save; first run unchanged; A9.21 fallback cap switch works (now {'on' if old else 'off'})")


def test_a9r2_baseline():
    """F10: live/analysis/A9_BASELINE.sha256 pins the prereg and the five analysis files of the current rules (A9r4). A
    failure means
    the code that decides verdicts (or the protocol) changed after the freeze: record the change under 'Отклонения от
    предрегистрации' (A9.5) and only then write a new baseline (sha256sum, paths relative to trading/)."""
    base = C.baseline_hashes()
    assert base, f"missing {C.BASELINE}"
    diff = C.hash_diff(C.code_hashes(), base)
    assert not diff, f"analysis code / prereg differ from the {C.RULES} baseline: {diff}"
    print(f"ok A9.10 baseline: prereg + {len(base) - 1} analysis files equal live/analysis/A9_BASELINE.sha256")


def main():
    root = tempfile.mkdtemp(prefix="logger_toolkit_test_")
    try:
        st = make_state(root)
        test_stats()
        test_touches()
        test_gex_parser(st)
        test_whales_parser(st)
        test_liq_parser(st)
        test_pipeline_real_formats(st, root)
        test_pipeline_defects(root)
        test_status(st, root)
        test_a9_stats()
        test_a9_shuffle()
        test_a9r2_f8()
        test_a9r2_replication(root)
        test_a9r3_f14()
        test_a9r3_hiding_supersede(root)
        test_a9r4_cells()
        test_a9r4_frozen_and_cap(root)
        test_null_rates()
        if os.environ.get("SKIP_SLOW") != "1":
            test_truncation(root)
            test_synthetic(root)
        else:
            print("skipped truncation and synthetic end-to-end (SKIP_SLOW=1)")
        test_a9r2_baseline()
    finally:
        shutil.rmtree(root, ignore_errors=True)
    print("ALL ANALYSIS TESTS PASSED")


if __name__ == "__main__":
    main()
