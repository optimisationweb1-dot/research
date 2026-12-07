"""verify_crossasset: independent re-download check of the crossasset series + look-ahead hunt.

Does NOT import any strategies.crossasset_* code. Reads:
  - fresh downloads in data/ext/verify_crossasset/raw/ (FRED, NBU, Westmetall), fetched 2026-12-07
  - the author's cleaned CSVs in data/ext/crossasset/clean/
Writes results/verify_crossasset_data.json

Run: cd trading && python3 -m results.verify_crossasset_data   (or python3 results/verify_crossasset_data.py)
"""
import json
import math
import os
import re
from datetime import datetime

import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RAW = os.path.join(ROOT, "data", "ext", "verify_crossasset", "raw")
CLEAN = os.path.join(ROOT, "data", "ext", "crossasset", "clean")
OUT = os.path.join(ROOT, "results", "verify_crossasset_data.json")


def author(name):
    d = pd.read_csv(os.path.join(CLEAN, f"{name}.csv"), parse_dates=["date"])
    return d.set_index("date")["close"].astype(float)


def fred(sid):
    d = pd.read_csv(os.path.join(RAW, f"{sid}.csv"))
    d.columns = ["date", "v"]
    d["v"] = pd.to_numeric(d["v"], errors="coerce")
    blanks = int(d["v"].isna().sum())
    d = d.dropna()
    d["date"] = pd.to_datetime(d["date"])
    return d.set_index("date")["v"].astype(float), blanks


def nbu(v):
    d = json.load(open(os.path.join(RAW, f"nbu_{v}.json")))
    s = pd.Series({datetime.strptime(r["exchangedate"], "%d.%m.%Y"): float(r["rate_per_unit"]) for r in d})
    calc = {datetime.strptime(r["exchangedate"], "%d.%m.%Y"): r["calcdate"].strip() for r in d}
    return s.sort_index(), calc


def westmetall_cu(year):
    s = open(os.path.join(RAW, f"cu_{year}.html"), encoding="utf-8", errors="replace").read()
    rows = re.findall(r"<td\s*>(\d{2}\. \w+ \d{4})</td>\s*<td\s*>([\d,\.\-]+)</td>", s)
    out = {}
    for dt, v in rows:
        try:
            out[datetime.strptime(dt, "%d. %B %Y")] = float(v.replace(",", ""))
        except ValueError:
            pass
    return pd.Series(out).sort_index()


def compare(mine, auth, label, transform=None):
    """Compare overlapping dates; report missing dates both ways and max |log diff|."""
    a = auth
    m = mine[(mine.index >= a.index[0]) & (mine.index <= a.index[-1])]
    common = m.index.intersection(a.index)
    only_mine = m.index.difference(a.index)
    only_auth = a.index.difference(m.index)
    ld = np.log(m.loc[common]) - np.log(a.loc[common])
    rm = np.log(m.loc[common]).diff().dropna()
    ra = np.log(a.loc[common]).diff().dropna()
    return {"label": label, "author_first": str(a.index[0].date()), "author_last": str(a.index[-1].date()),
            "author_n": int(len(a)), "fresh_n_in_range": int(len(m)), "common": int(len(common)),
            "only_fresh": int(len(only_mine)), "only_author": int(len(only_auth)),
            "only_fresh_examples": [str(x.date()) for x in only_mine[:5]],
            "only_author_examples": [str(x.date()) for x in only_auth[:5]],
            "max_abs_logdiff": float(np.abs(ld).max()), "median_abs_logdiff": float(np.abs(ld).median()),
            "n_logdiff_gt_1e-6": int((np.abs(ld) > 1e-6).sum()),
            "corr_1bar_returns": float(np.corrcoef(rm, ra)[0, 1]) if len(rm) > 2 else None,
            "fresh_last": str(mine.index[-1].date())}


def runs_of_equal(s, k=3):
    """Number of runs with >= k equal consecutive closes (sign of forward-fill)."""
    v = s.to_numpy()
    eq = np.r_[False, v[1:] == v[:-1]]
    runs, cur = 0, 0
    for e in eq:
        cur = cur + 1 if e else 0
        if cur == k - 1:
            runs += 1
    return runs, float(eq.mean())


def us10y_swinkels(dgs10, dtb3):
    y = dgs10 / 100.0
    rf = (dtb3 / 100.0).reindex(y.index.union(dtb3.index)).sort_index().ffill().reindex(y.index)
    T = 10.0
    idx = [100.0]
    dates = y.index
    for i in range(1, len(y)):
        y0, y1 = y.iloc[i - 1], y.iloc[i]
        dd = (dates[i] - dates[i - 1]).days
        v = (1 + y1 / 2) ** (-2 * T)
        D = (1 / y1) * (1 - v)
        C = (2 / y1 ** 2) * (1 - v) - (2 * T / y1) * (1 + y1 / 2) ** (-2 * T - 1)
        R = y0 * dd / 365 - D * (y1 - y0) + 0.5 * C * (y1 - y0) ** 2
        r0 = rf.iloc[i - 1]
        X = R - (r0 if r0 == r0 else 0.0) * dd / 365
        idx.append(idx[-1] * (1 + X))
    return pd.Series(idx, index=dates)


def main():
    out = {"fresh_download_utc": "2026-12-07T10:24Z", "sources": {}, "compare": {}, "lookahead": {}}
    # ---------------- FRED-based markets
    fx = {"EURUSD": "DEXUSEU", "USDJPY": "DEXJPUS", "GBPUSD": "DEXUSUK", "USDCHF": "DEXSZUS", "AUDUSD": "DEXUSAL",
          "NIKKEI225": "NIKKEI225", "NASDAQ100": "NASDAQ100", "SP500": "SP500"}
    for name, sid in fx.items():
        s, blanks = fred(sid)
        out["sources"][name] = f"https://fred.stlouisfed.org/graph/fredgraph.csv?id={sid} (accessed 2026-12-07)"
        c = compare(s, author(name), f"{name} FRED {sid} fresh vs author clean")
        c["fred_blank_rows"] = blanks
        out["compare"][name] = c
    # US10Y rebuild
    d10, b10 = fred("DGS10")
    tb3, _ = fred("DTB3")
    d10 = d10[d10.index >= "1962-01-02"]
    mine = us10y_swinkels(d10, tb3)
    out["sources"]["US10Y"] = "FRED DGS10 + DTB3 (accessed 2026-12-07), Swinkels (2019) formulas re-implemented"
    out["compare"]["US10Y"] = compare(mine, author("US10Y"), "US10Y synthetic excess-return index rebuilt independently")
    # ---------------- NBU metals
    usd, calc_usd = nbu("usd")
    for name, v in (("GOLD", "xau"), ("SILVER", "xag")):
        m, calc = nbu(v)
        r = (m / usd.reindex(m.index)).dropna()
        lr = np.log(r).diff()
        r = r[~(lr.abs() < 2e-5)]  # same NBU repeat rule as the prereg Q3
        out["sources"][name] = (f"https://bank.gov.ua/NBU_Exchange/exchange_site?start=19960101&end=20261207&valcode={v}"
                                "&sort=exchangedate&order=asc&json and valcode=usd (accessed 2026-12-07)")
        out["compare"][name] = compare(r, author(name), f"{name} NBU {v}/usd fresh vs author clean (after NBU repeat rule)")
        lag = [(k, calc[k]) for k in list(calc)[-400:] if calc[k]]
        lags = pd.Series([(k - datetime.strptime(c, "%d.%m.%Y")).days for k, c in lag])
        out["lookahead"][f"{name}_nbu_calcdate_lag_days_last400"] = {str(k): int(v) for k, v in lags.value_counts().items()}
    # ---------------- Westmetall copper sample years
    cu = pd.concat([westmetall_cu(y) for y in (2008, 2015, 2020, 2026)]).sort_index()
    a = author("COPPER")
    common = cu.index.intersection(a.index)
    out["sources"]["COPPER"] = "https://www.westmetall.com/en/markdaten.php?action=table&field=LME_Cu_cash&year={2008,2015,2020,2026} (accessed 2026-12-07)"
    out["compare"]["COPPER_sample_years"] = {
        "fresh_rows": int(len(cu)), "common": int(len(common)),
        "author_rows_in_those_years": int(a[a.index.year.isin([2008, 2015, 2020, 2026])].shape[0]),
        "max_abs_logdiff": float(np.abs(np.log(cu.loc[common]) - np.log(a.loc[common])).max())}
    # ---------------- look-ahead / construction checks on the author's clean files
    la = out["lookahead"]
    for f in sorted(os.listdir(CLEAN)):
        name = f[:-4]
        s = author(name)
        runs3, eqshare = runs_of_equal(s, 3)
        wd = s.index.dayofweek
        gaps = pd.Series(s.index[1:] - s.index[:-1]).dt.days
        la[f"{name}_construction"] = {"runs_ge3_equal": runs3, "share_zero_change": round(eqshare, 5),
                                       "weekend_bars": int((wd >= 5).sum()),
                                       "median_gap_days": float(gaps.median()), "monotone_dates": bool(s.index.is_monotonic_increasing)}
    # FRED holiday handling: are FRED blank dates present in the author's file (forward-filled)?
    for name, sid in fx.items():
        raw = pd.read_csv(os.path.join(RAW, f"{sid}.csv"))
        raw.columns = ["date", "v"]
        bl = pd.to_datetime(raw.loc[pd.to_numeric(raw["v"], errors="coerce").isna(), "date"])
        a = author(name)
        la[f"{name}_fred_blank_dates_present_in_author_file"] = int(a.index.isin(bl).sum())
    json.dump(out, open(OUT, "w"), indent=1, default=str)
    for k, v in out["compare"].items():
        print(k, {kk: v[kk] for kk in v if kk in ("common", "only_fresh", "only_author", "max_abs_logdiff", "n_logdiff_gt_1e-6", "fresh_last", "author_last")})
    for k, v in la.items():
        print(k, v)


if __name__ == "__main__":
    main()
