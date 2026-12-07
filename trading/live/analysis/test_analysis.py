#!/usr/bin/env python3
"""Unit and end-to-end tests of the logger evaluation toolkit: python3 -m live.analysis.test_analysis

Fixtures in live/analysis/fixtures/ are REAL logger output collected on 2026-12-07 (logger v1 as deployed on
2026-10-01 and logger v2), wallet addresses replaced by hashes. SKIP_SLOW=1 skips the synthetic end-to-end part.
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
    good = {"est": 1.0, "t_day": 3.5, "t_week": 3.4, "n_weeks": 3, "p": 0.001}
    weak = {"est": 1.0, "t_day": 2.2, "t_week": 2.1, "n_weeks": 3, "p": 0.03}
    assert C.verdict(good, good, good, False, True, "need")[0] == "INSUFFICIENT"
    assert C.verdict(good, good, good, True, True)[0] == "CONFIRMED_STAT"
    assert C.verdict(good, good, good, True, False)[0] == "CANDIDATE"            # not economically significant
    assert C.verdict(good, good, weak, True, True)[0] == "CANDIDATE"
    assert C.verdict(good, {**good, "est": -1.0}, good, True, True)[0] == "NO_EFFECT"
    assert C.verdict(good, good, {**weak, "p": 0.2}, True, True)[0] == "NO_EFFECT"
    assert C.verdict({**good, "t_day": 1.0}, good, {**weak, "t_day": 1.0}, True, True) == ("NO_EFFECT", "|t| < 2 on the full sample")
    assert C.decision_t({"t_day": 2.0, "t_week": 1.0, "n_weeks": 8}) == (1.0, "week")
    assert C.decision_t({"t_day": 2.0, "t_week": 1.0, "n_weeks": 7}) == (2.0, "day")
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
                    "2026-12-06T23:59:00.000+00:00,bybit,BTCUSDT,short,48000,0.5,24000.0\n")
        with open(os.path.join(tmp, "liq_2026-12-07_v2.csv"), "w") as f:      # ragged line -> the slow reader
            f.write(hdr2 + "2026-12-07T05:02:00.000+00:00,okx,ETH-USDT-SWAP,short,1500,1,150.0,2026-12-07T01:00:00.000+00:00,0.1,2\n"
                    "2026-12-07T05:02:01.000+00:00,okx,ETH-USDT-SWAP,short,1500,1,150.0,2026-12-07T05:02:00.500+00:00,0.1,2,extra,cols\n"
                    "2026-12-07T05:02:0")
        d2 = liq_eval.read_rows(tmp, {})
        d2, _n = liq_eval.normalize(d2, tmp, allow_network=False)
        late = liq_eval.late_mask(d2)
        assert len(d2) == 6 and late.sum() == 2 and np.isnan(d2["lag_s"][d2["file_v"] == 1]).all(), d2
        assert set(d2["usd"][late]) == {1000000.0, 150.0}
        g2 = pd.date_range("2026-12-06 23:00", periods=100, freq="5min", tz="UTC")
        b2, _cov, _c = liq_eval.build_bars(d2, g2, tmp)
        # BTC long = 100 + 480 in the 05:00 bar and the flipped Bybit v1 row (24 000) the day before; no $1M late row
        assert sorted(b2[("BTC", "long")][b2[("BTC", "long")] > 0]) == [580.0, 24000.0], b2
        assert b2[("ETH", "short")].sum() == 150.0 and ("BTC", "short") not in b2, b2
    finally:
        shutil.rmtree(tmp)
    print("ok liq parser: real v1 + v2 files, OKX usd from ctVal, Bybit v1 flip, heartbeat coverage, cascade rule, "
          "late publications excluded from the bars")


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
    assert len(lines) < 150 and text.count("**INSUFFICIENT**") == 8 and "insufficient data" in text
    assert "формат v1 3 / v2 2" in text and "'okx': 80" in text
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
    assert text.count("**INSUFFICIENT**") == 8 and "need" in text and "analysis error" not in text, text
    assert res["liq"]["inventory"]["rows_by_exchange"] == {"okx": 80} and res["liq"]["inventory"]["usd_missing_rows"] == 0
    assert res["hl"]["desc"]["classes"]["mm_like"] >= 1
    print("ok pipeline on real formats: report < 150 lines, 8 x INSUFFICIENT with 'need N more days', JSON written")


def test_pipeline_defects(root):
    empty = os.path.join(root, "empty_state")
    os.makedirs(empty)
    res, text = run_all.run(state=empty, prices_src="none", quiet=True)          # no folders at all
    assert text.count("**INSUFFICIENT**") == 8 and "missing or empty" in text and len(text.splitlines()) < 150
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
    assert "analysis error" not in text and text.count("**INSUFFICIENT**") == 8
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


def test_synthetic(root):
    t0 = time.time()
    out = os.path.join(root, "strong")
    synth.generate(out, days=100, seed=11, effect="strong")
    res, text = run_all.run(state=os.path.join(out, "state"), prices_src="dir:" + os.path.join(out, "prices"),
                            secondary=False, quiet=True)
    v = _verdicts(res)
    assert all(v[k] == "CONFIRMED_STAT" for k in ("G1", "G4", "G2", "G3", "L1", "L2")), v
    assert v["W1"] in ("CANDIDATE", "CONFIRMED_STAT"), v     # daily horizon: ~46% power to confirm even a 0.5-sigma effect
    est = {t["id"]: t["full"]["est"] for fam in res.values() for t in fam["tests"]}
    assert est["G1"] > 0.003 and est["G2"] > 0.2 and est["G3"] > 0.1 and est["W1"] > 0.003 and est["L1"] > 0.004, est
    assert "Bybit: side flipped" in text and len(text.splitlines()) < 150
    chk = res["liq"]["desc"]["side_check"]
    assert all(s[0] > 0.8 for s in chk.values()), chk                    # after the doc-based Bybit flip all agree
    shutil.rmtree(out)
    out = os.path.join(root, "noise")
    synth.generate(out, days=100, seed=12, effect="noise")
    res, text = run_all.run(state=os.path.join(out, "state"), prices_src="dir:" + os.path.join(out, "prices"),
                            secondary=True, quiet=True)
    v = _verdicts(res)
    assert all(x == "NO_EFFECT" for x in v.values()), v
    assert len(text.splitlines()) < 150
    # the pre-registered auto-flip: invert the sides of one exchange and check that the toolkit notices
    liq = os.path.join(out, "state", "liq")
    for name in os.listdir(liq):
        p = os.path.join(liq, name)
        rows = open(p).read().splitlines()
        rows = [r.replace(",long,", ",#,").replace(",short,", ",long,").replace(",#,", ",short,")
                if ",binance," in r else r for r in rows]
        open(p, "w").write("\n".join(rows) + "\n")
    r2 = liq_eval.evaluate(liq, C.Prices("dir:" + os.path.join(out, "prices")), None, False, False)
    assert any("binance/v1" in w and "FLIPPED" in w for w in r2["warnings"]), r2["warnings"]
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
        shutil.rmtree(out)
    print(f"ok synthetic: planted effects found (6 confirmed + whales flow at least candidate), noise quiet (8/8), "
          f"inverted sides caught, "
          f"12-day samples insufficient ({time.time() - t0:.0f}s)")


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
        if os.environ.get("SKIP_SLOW") != "1":
            test_synthetic(root)
        else:
            print("skipped synthetic end-to-end (SKIP_SLOW=1)")
    finally:
        shutil.rmtree(root, ignore_errors=True)
    print("ALL ANALYSIS TESTS PASSED")


if __name__ == "__main__":
    main()
