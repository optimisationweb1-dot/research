"""STEP 3 of crossasset (descriptive, not part of the verdict): Binance USD-M TradFi-style perps.

- daily klines + fundingRate archives from data.binance.vision (monthly zips + December daily zips), PAXG spot;
- the frozen rule in OHLC mode (entry next open, intrabar stop: what the live bot does on a 24/7 venue) and in
  close-only mode (S3), realistic costs of the asset class;
- position-state agreement with the long series of the same asset on the overlap;
- actual funding: annualised mean, share positive, funding paid by the rule's trades in R, and the carry line
  for the long-series P1 trades at the observed funding rate of the class.

    python3 -m strategies.crossasset_perps   -> data/ext/crossasset/run/perps.json, results/crossasset_perps.json
Zips are parsed in memory (never extracted); raw files under data/ext/crossasset/perps/ (gitignored).
"""
import io
import json
import os
import re
import subprocess
import time
import zipfile

import numpy as np
import pandas as pd

from bt.engine import simulate
from strategies import crossasset_run as X
from strategies.trend_momentum import tsmom

BASE = "https://data.binance.vision/"
LIST = "https://s3-ap-northeast-1.amazonaws.com/data.binance.vision?delimiter=/&prefix={}"
RAW = os.path.join(X.EXT, "perps")
ACCESS = "2026-12-07"
DEC = r"-2026-12-\d\d\.zip$"                   # daily files only for the month without a monthly zip
# symbol: (cost class, long series of the same asset or None, group)
SYMS = {
    "XAUUSDT": ("gold", "GOLD", "prereg"), "PAXGUSDT": ("gold", "GOLD", "prereg"), "XAUTUSDT": ("gold", "GOLD", "prereg"),
    "XAGUSDT": ("metal_other", "SILVER", "prereg"), "XPTUSDT": ("metal_other", "PLATINUM", "prereg"),
    "XPDUSDT": ("metal_other", None, "prereg"), "COPPERUSDT": ("metal_other", "COPPER", "prereg"),
    "CLUSDT": ("energy", "WTI", "prereg"), "BZUSDT": ("energy", "BRENT", "prereg"), "NATGASUSDT": ("energy", "NATGAS", "prereg"),
    "SPYUSDT": ("index", "SP500", "prereg"), "QQQUSDT": ("index", "NASDAQ100", "prereg"), "EWJUSDT": ("index", "NIKKEI225", "prereg"),
    "IWMUSDT": ("index", None, "added_index_etf"), "EWTUSDT": ("index", None, "added_index_etf"),
    "EWYUSDT": ("index", None, "added_index_etf"), "EWZUSDT": ("index", None, "added_index_etf"),
    "EWZSUSDT": ("index", None, "added_index_etf"), "USDBRLUSDT": ("fx", None, "added_fx"),
    "TBTUSDT": ("bond", None, "added_bond_etf_leveraged"), "TMFUSDT": ("bond", None, "added_bond_etf_leveraged"),
    "GDXUSDT": ("index", None, "added_sector_or_leveraged"), "SMHUSDT": ("index", None, "added_sector_or_leveraged"),
    "SOXXUSDT": ("index", None, "added_sector_or_leveraged"), "SOXLUSDT": ("index", None, "added_sector_or_leveraged"),
    "TQQQUSDT": ("index", None, "added_sector_or_leveraged"), "SQQQUSDT": ("index", None, "added_sector_or_leveraged"),
    "XLEUSDT": ("index", None, "added_sector_or_leveraged"), "UVXYUSDT": ("index", None, "added_sector_or_leveraged"),
}


def curl(url, path=None):
    args = ["curl", "-s", "-L", "-m", "120", "-w", "%{http_code}"]
    if path:
        args += ["-o", path + ".part"]
    r = subprocess.run(args + [url], capture_output=True)
    code = r.stdout[-3:].decode()
    if path:
        if code == "200":
            os.replace(path + ".part", path)
            return True
        if os.path.exists(path + ".part"):
            os.remove(path + ".part")
        return False
    return r.stdout[:-3].decode("utf-8", "replace") if code == "200" else None


def list_keys(prefix):
    keys, marker = [], ""
    while True:
        x = curl(LIST.format(prefix) + (f"&marker={marker}" if marker else ""))
        if x is None:
            time.sleep(2)
            x = curl(LIST.format(prefix) + (f"&marker={marker}" if marker else ""))
            if x is None:
                raise RuntimeError("listing failed " + prefix)
        ks = re.findall(r"<Key>([^<]*\.zip)</Key>", x)
        keys += ks
        if "<IsTruncated>true</IsTruncated>" not in x or not ks:
            return keys
        marker = ks[-1]


def fetch_prefix(prefix, sub, keep=None):
    d = os.path.join(RAW, sub)
    os.makedirs(d, exist_ok=True)
    got = []
    for k in list_keys(prefix):
        if keep and not re.search(keep, k):
            continue
        p = os.path.join(d, os.path.basename(k))
        if os.path.exists(p) or curl(BASE + k, p):
            got.append(p)
    return sorted(got)


def read_zip_csv(path):
    z = zipfile.ZipFile(path)
    raw = z.read(z.namelist()[0]).decode("utf-8", "replace")
    first = raw.split("\n", 1)[0]
    header = 0 if re.search(r"[a-z]", first.split(",")[0]) else None
    return pd.read_csv(io.StringIO(raw), header=header)


def klines(paths):
    rows = []
    for p in paths:
        df = read_zip_csv(p)
        df = df.iloc[:, :8]
        df.columns = ["open_time", "open", "high", "low", "close", "volume", "close_time", "quote_volume"]
        rows.append(df)
    df = pd.concat(rows, ignore_index=True)
    ot = pd.to_numeric(df["open_time"])
    unit = np.where(ot > 1e14, "us", "ms")
    idx = pd.DatetimeIndex([pd.Timestamp(int(v), unit=str(u), tz="UTC") for v, u in zip(ot, unit)])
    out = df[["open", "high", "low", "close", "volume", "quote_volume"]].astype(float)
    out.index = idx
    out = out[~out.index.duplicated(keep="last")].sort_index()
    return out


def funding(paths):
    if not paths:
        return pd.DataFrame(columns=["rate", "interval_h"])
    df = pd.concat([read_zip_csv(p) for p in paths], ignore_index=True)
    df.columns = [c.strip() for c in df.columns]
    t = pd.to_datetime(pd.to_numeric(df["calc_time"]), unit="ms", utc=True)
    ih = pd.to_numeric(df["funding_interval_hours"]).to_numpy() if "funding_interval_hours" in df else np.full(len(df), np.nan)
    out = pd.DataFrame({"rate": pd.to_numeric(df["last_funding_rate"]).to_numpy(), "interval_h": ih}, index=t)
    return out[~out.index.duplicated()].sort_index()


def funding_stats(f):
    if len(f) == 0:
        return {"n": 0}
    days = max((f.index[-1] - f.index[0]).total_seconds() / 86400, 1)
    return {"n": int(len(f)), "first": str(f.index[0]), "last": str(f.index[-1]),
            "interval_hours_mode": float(f["interval_h"].mode().iloc[0]),
            "mean_rate_per_settlement_pct": X._r(100 * f["rate"].mean(), 5),
            "annualised_sum_pct": X._r(100 * f["rate"].sum() * 365 / days, 2),
            "share_positive": X._r((f["rate"] > 0).mean(), 3), "share_negative": X._r((f["rate"] < 0).mean(), 3),
            "max_abs_rate_pct": X._r(100 * f["rate"].abs().max(), 4)}


def funding_R(tr, f):
    out = []
    for r in tr.itertuples(index=False):
        s = f["rate"][(f.index > r.t_entry) & (f.index <= r.t_exit)].sum()
        out.append(-r.dir * s * r.entry / abs(r.entry - r.stop))
    return np.array(out)


def position_state(tr, index):
    """+1/-1 while a trade is open (t_entry .. t_exit), on the given daily index (tz-naive dates)."""
    s = pd.Series(0.0, index=index)
    for r in tr.itertuples(index=False):
        a = pd.Timestamp(r.t_entry).tz_convert("UTC").tz_localize(None).floor("D")
        b = pd.Timestamp(r.t_exit).tz_convert("UTC").tz_localize(None).floor("D")
        s[(s.index >= a) & (s.index < b)] = r.dir
    return s


def weekend_profile(df):
    lr = np.log(df["close"]).diff()
    wd = df.index.dayofweek
    we = wd >= 5
    return {"bars": int(len(df)), "weekend_bars": int(we.sum()),
            "weekend_share_of_quote_volume": X._r(df.loc[we, "quote_volume"].sum() / df["quote_volume"].sum(), 3) if df["quote_volume"].sum() > 0 else None,
            "median_abs_logret_weekday_pct": X._r(100 * lr[~we].abs().median(), 3),
            "median_abs_logret_weekend_pct": X._r(100 * lr[we].abs().median(), 3),
            "median_abs_monday_open_gap_pct": X._r(100 * (np.log(df["open"]) - np.log(df["close"].shift(1)))[wd == 0].abs().median(), 3)}


def rule(df, cls, scen="realistic"):
    sig = tsmom(df, **X.RULE)
    return simulate(df, sig, X.costs_for(cls, scen), None, None, "")


def tstats(tr, col="R"):
    if len(tr) == 0:
        return {"n": 0}
    return {"n": int(len(tr)), "avg_R": X._r(tr[col].mean(), 3), "sum_R": X._r(tr[col].sum(), 2),
            "win_pct": X._r(100 * (tr[col] > 0).mean(), 1), "open_at_end": int((tr["reason"] == "end").sum())}


def compare_with_long(df_perp, tr_perp, long_name, long_trades, long_frame):
    """Agreement of daily position states on common weekdays after the perp's warm-up."""
    lf = long_frame["close"]
    li = lf.index.tz_convert("UTC").tz_localize(None).floor("D")
    pi = df_perp.index.tz_convert("UTC").tz_localize(None).floor("D")
    warm = pi[min(len(pi) - 1, 72 + 15)]
    common = li.intersection(pi)
    common = common[(common >= warm) & (common.dayofweek < 5)]
    if len(common) < 20:
        return {"long_series": long_name, "common_weekdays_after_warmup": int(len(common))}
    sp = position_state(tr_perp, common)
    sl = position_state(long_trades, common)
    zp = tsmom_z(df_perp)
    zl = tsmom_z(long_frame)
    zp.index, zl.index = pi, li
    zc = pd.concat([zp.reindex(common), zl.reindex(common)], axis=1).dropna()
    ent_p = sorted(set(pd.DatetimeIndex(tr_perp["t_entry"]).tz_convert("UTC").tz_localize(None).floor("D")) & set(common))
    ent_l = sorted(set(pd.DatetimeIndex(long_trades["t_entry"]).tz_convert("UTC").tz_localize(None).floor("D")) & set(common))
    return {"long_series": long_name, "common_weekdays_after_warmup": int(len(common)), "from": str(common[0].date()), "to": str(common[-1].date()),
            "share_days_same_state": X._r((sp == sl).mean(), 3),
            "share_days_opposite_side": X._r(((sp * sl) < 0).mean(), 3),
            "days_long_short_flat_perp": [int((sp > 0).sum()), int((sp < 0).sum()), int((sp == 0).sum())],
            "days_long_short_flat_longseries": [int((sl > 0).sum()), int((sl < 0).sum()), int((sl == 0).sum())],
            "corr_z": X._r(np.corrcoef(zc.iloc[:, 0], zc.iloc[:, 1])[0, 1], 3) if len(zc) > 10 else None,
            "entries_perp": [str(d.date()) for d in ent_p], "entries_longseries": [str(d.date()) for d in ent_l]}


def tsmom_z(df, K=72, vol_days=30):
    lc = np.log(df["close"])
    sig = lc.diff().rolling(vol_days, min_periods=vol_days // 2).std()
    return ((lc - lc.shift(K)) / (sig * np.sqrt(K))).reset_index(drop=True)


def main():
    X.log_run("perps (step 3)")
    man = X.manifest()
    long_tr = pd.read_pickle(os.path.join(X.RUN, "trades.pkl"))
    long_tr = long_tr[(long_tr["variant"] == "P1") & (long_tr["scenario"] == "realistic")]
    out = {"access_date": ACCESS, "source": BASE + "data/futures/um/{monthly,daily}/klines/<SYM>/1d/ and .../monthly/fundingRate/<SYM>/",
           "symbols": {}}
    frames = {}
    fund_all = {}
    for s, (cls, longname, grp) in SYMS.items():
        mk = fetch_prefix(f"data/futures/um/monthly/klines/{s}/1d/", f"{s}/kl_m")
        dk = fetch_prefix(f"data/futures/um/daily/klines/{s}/1d/", f"{s}/kl_d", DEC)
        fr = fetch_prefix(f"data/futures/um/monthly/fundingRate/{s}/", f"{s}/fund")
        if not mk and not dk:
            out["symbols"][s] = {"error": "no klines"}
            continue
        df = klines(mk + dk)
        f = funding(fr)
        frames[s], fund_all[s] = df, f
        o = {"class": cls, "group": grp, "long_series": longname, "first_bar": str(df.index[0].date()), "last_bar": str(df.index[-1].date()),
             "bars": int(len(df)), "kline_files": len(mk) + len(dk), "funding_files": len(fr),
             "weekend": weekend_profile(df), "funding": funding_stats(f)}
        res = {}
        if len(df) > 72 + 15 + 2:
            tr = rule(df, cls)
            trc = rule(X.close_frame(df["close"]), cls)
            trz = rule(df, cls, "zero")
            res = {"ohlc_realistic": tstats(tr), "close_only_realistic": tstats(trc), "ohlc_zero": tstats(trz),
                   "long_short_n": [int((tr["dir"] > 0).sum()), int((tr["dir"] < 0).sum())] if len(tr) else [0, 0]}
            if len(tr) and len(f):
                fr_R = funding_R(tr, f)
                res["funding_R_paid_by_trades"] = {"sum_R": X._r(fr_R.sum(), 3), "mean_R": X._r(fr_R.mean(), 4)}
            if longname and len(tr):
                res["vs_long_series"] = compare_with_long(df, tr, longname, long_tr[long_tr["market"] == longname],
                                                          X.load_clean(longname))
            res["trades"] = [{"dir": int(r.dir), "t_entry": str(r.t_entry.date()), "t_exit": str(r.t_exit.date()),
                              "R": X._r(r.R, 3), "reason": r.reason, "stop_pct": X._r(r.risk_pct, 2)} for r in tr.itertuples()] if len(tr) else []
        o["rule"] = res
        out["symbols"][s] = o
        print(f"{s:11s} {o['first_bar']}..{o['last_bar']} bars={o['bars']:4d} fund={o['funding'].get('annualised_sum_pct')} "
              f"rule={res.get('ohlc_realistic')}", flush=True)
    # PAXG spot (2020-08..): longest tokenised-gold daily series; OHLC vs close-only and vs the NBU gold series
    sk = fetch_prefix("data/spot/monthly/klines/PAXGUSDT/1d/", "PAXGUSDT_spot/kl_m")
    sd = fetch_prefix("data/spot/daily/klines/PAXGUSDT/1d/", "PAXGUSDT_spot/kl_d", DEC)
    ps = klines(sk + sd)
    tr = rule(ps, "gold")
    trc = rule(X.close_frame(ps["close"]), "gold")
    g = X.load_clean("GOLD")
    gl = long_tr[long_tr["market"] == "GOLD"]
    a = ps.index[0]
    out["PAXG_spot"] = {"first_bar": str(ps.index[0].date()), "last_bar": str(ps.index[-1].date()), "bars": int(len(ps)),
                        "weekend": weekend_profile(ps),
                        "ohlc_realistic": tstats(tr), "close_only_realistic": tstats(trc), "ohlc_zero": tstats(rule(ps, "gold", "zero")),
                        "gold_long_series_same_period_realistic": tstats(gl[gl["t_entry"] >= a]),
                        "vs_long_series": compare_with_long(ps, tr, "GOLD", gl, g)}
    out["PAXG_spot"]["vs_long_series"].pop("entries_perp", None)
    out["PAXG_spot"]["vs_long_series"].pop("entries_longseries", None)
    # S3: OHLC vs close-only on everything with trades
    rows = []
    for s, o in out["symbols"].items():
        r = o.get("rule") or {}
        if r.get("ohlc_realistic", {}).get("n"):
            rows.append((s, r["ohlc_realistic"]["n"], r["ohlc_realistic"]["avg_R"], r["close_only_realistic"].get("n", 0), r["close_only_realistic"].get("avg_R")))
    rows.append(("PAXG_spot", out["PAXG_spot"]["ohlc_realistic"]["n"], out["PAXG_spot"]["ohlc_realistic"]["avg_R"],
                 out["PAXG_spot"]["close_only_realistic"]["n"], out["PAXG_spot"]["close_only_realistic"]["avg_R"]))
    n1, n2 = sum(r[1] for r in rows), sum(r[3] for r in rows)
    out["S3_perps"] = {"rows": rows, "pooled_ohlc_avg_R": X._r(sum(r[1] * r[2] for r in rows) / n1, 4) if n1 else None,
                       "pooled_close_only_avg_R": X._r(sum(r[3] * (r[4] or 0) for r in rows) / n2, 4) if n2 else None,
                       "n_ohlc": n1, "n_close_only": n2}
    # carry line at observed funding: class mean of annualised funding over the class's perps (settlement-weighted)
    cls_rate = {}
    for cls in sorted(set(v[0] for v in SYMS.values())):
        fs = [fund_all[s] for s, v in SYMS.items() if v[0] == cls and s in fund_all and len(fund_all[s])]
        if fs:
            per_day = np.mean([x["rate"].sum() / max((x.index[-1] - x.index[0]).total_seconds() / 86400, 1) for x in fs])
            cls_rate[cls] = 365 * per_day
    lt = long_tr[long_tr["market"].isin(X.universes(man)["primary"])].copy()
    lev = lt["entry"] / (lt["entry"] - lt["stop"]).abs()
    rate = lt["class"].map(cls_rate)
    lt["carry_obs"] = -lt["dir"] * rate * lt["cal_days"] / 365 * lev
    out["carry_at_observed_funding"] = {"class_annual_rate_pct": {k: X._r(100 * v, 2) for k, v in cls_rate.items()},
                                        "note": "symmetric (long pays, short receives) at the class-mean observed rate; fx has only USDBRLUSDT",
                                        "by_class_mean_carry_R": {c: X._r(lt.loc[lt["class"] == c, "carry_obs"].mean(), 4) for c in cls_rate},
                                        "pooled_mean_carry_R": X._r(lt["carry_obs"].mean(), 4)}
    json.dump(out, open(os.path.join(X.RUN, "perps.json"), "w"), indent=1, default=str)
    json.dump(out, open(os.path.join(X.RESULTS, "crossasset_perps.json"), "w"), indent=1, default=str)
    print(json.dumps({k: out[k] for k in ("S3_perps", "carry_at_observed_funding")}, indent=1, default=str))
    print(json.dumps(out["PAXG_spot"], indent=1, default=str))


if __name__ == "__main__":
    main()
