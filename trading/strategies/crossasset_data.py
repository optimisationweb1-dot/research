"""STEP 1 of the cross-asset holdout (research/crossasset_prereg.md): download, clean, QC, freeze.

Standalone (stdlib + pandas/numpy/xlrd only; imports nothing from bt/ or strategies/), so it can be
run isolated:   python3 -I strategies/crossasset_data.py [--download-only | --no-download]

Raw files  -> trading/data/ext/crossasset/raw/<source>/      (gitignored)
Clean CSVs -> trading/data/ext/crossasset/clean/<MARKET>.csv (date,close)
Manifest   -> trading/results/crossasset_manifest.json

It computes NO strategy result: only parsing, the pre-registered QC rules Q1-Q9, the natural-gas
futures splice (prereg 2.1) and the synthetic US 10y excess-return index (prereg 2.2).
"""
import argparse
import hashlib
import io
import json
import math
import os
import re
import subprocess
import sys
import time
import zipfile
from datetime import date, datetime, timezone

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EXT = os.path.join(HERE, "data", "ext", "crossasset")
RAW, CLEAN = os.path.join(EXT, "raw"), os.path.join(EXT, "clean")
RESULTS = os.path.join(HERE, "results")
ACCESS_DATE = "2026-12-07"

FRED = "https://fred.stlouisfed.org/graph/fredgraph.csv?id={}"
FRED_IDS = ["DEXUSEU", "DEXUSUK", "DEXJPUS", "DEXSZUS", "DEXCAUS", "DEXUSAL", "DEXUSNZ", "DCOILWTICO",
            "DCOILBRENTEU", "SP500", "NASDAQ100", "NIKKEI225", "DGS10", "DTB3"]
EIA = {"RNGC1": "ng", "RNGC2": "ng", "RNGC3": "ng", "RNGC4": "ng", "RCLC1": "pet"}
NBU = "https://bank.gov.ua/NBU_Exchange/exchange_site?start=19960101&end=20261207&valcode={}&sort=exchangedate&order=asc&json"
WM = "https://www.westmetall.com/en/markdaten.php?action=table&field={}&year={}"
WM_FIELDS = ["Au", "Ag", "LME_Cu_cash"]
OZ_PER_KG = 32.1507466


# ------------------------------------------------------------------ download

def fetch(url, path, tries=4, pause=1.0):
    """curl with the session's proxy/CA settings and the default curl User-Agent (no spoofing)."""
    if os.path.exists(path) and os.path.getsize(path) > 0:
        return True
    os.makedirs(os.path.dirname(path), exist_ok=True)
    for k in range(tries):
        r = subprocess.run(["curl", "-s", "-L", "-m", "120", "-o", path + ".part", "-w", "%{http_code}", url],
                           capture_output=True, text=True)
        if r.stdout.strip() == "200" and os.path.getsize(path + ".part") > 0:
            os.replace(path + ".part", path)
            time.sleep(pause)
            return True
        time.sleep(2 + 3 * k)
    if os.path.exists(path + ".part"):
        os.remove(path + ".part")
    print("FAILED", url, file=sys.stderr)
    return False


def download_all():
    ok = {}
    for i in FRED_IDS:
        ok[f"fred/{i}"] = fetch(FRED.format(i), os.path.join(RAW, "fred", f"{i}.csv"))
    for s, grp in EIA.items():
        ok[f"eia/{s}"] = fetch(f"https://www.eia.gov/dnav/{grp}/hist_xls/{s}d.xls", os.path.join(RAW, "eia", f"{s}d.xls"))
    for v in ("xau", "xag", "xpt", "usd"):
        ok[f"nbu/{v}"] = fetch(NBU.format(v), os.path.join(RAW, "nbu", f"{v}.json"))
    ok["ecb"] = fetch("https://www.ecb.europa.eu/stats/eurofxref/eurofxref-hist.zip", os.path.join(RAW, "ecb", "eurofxref-hist.zip"))
    ok["boe"] = fetch("https://www.bankofengland.co.uk/boeapps/database/_iadb-fromshowcolumns.asp?csv.x=yes&Datefrom=01/Jan/1975"
                      "&Dateto=07/Dec/2026&SeriesCodes=XUDLUSS&CSVF=TN&UsingCodes=Y&VPD=Y&VFD=N", os.path.join(RAW, "boe", "XUDLUSS.csv"))
    ok["stoxx"] = fetch("https://www.stoxx.com/document/Indices/Current/HistoricalData/hbrbcpe.txt", os.path.join(RAW, "stoxx", "hbrbcpe.txt"))
    ok["nikkei"] = fetch("https://indexes.nikkei.co.jp/nkave/historical/nikkei_stock_average_daily_en.csv",
                         os.path.join(RAW, "nikkei", "nikkei_stock_average_daily_en.csv"))
    for f in WM_FIELDS:
        for y in range(2008, 2027):
            ok[f"westmetall/{f}/{y}"] = fetch(WM.format(f, y), os.path.join(RAW, "westmetall", f"{f}_{y}.html"), pause=1.5)
    for y in range(2013, 2027):                       # NBP API: at most 367 days per request
        a, b = f"{y}-01-01", (f"{y}-12-31" if y < 2026 else "2026-12-07")
        ok[f"nbp/gold/{y}"] = fetch(f"https://api.nbp.pl/api/cenyzlota/{a}/{b}/?format=json", os.path.join(RAW, "nbp", f"gold_{y}.json"))
        ok[f"nbp/usd/{y}"] = fetch(f"https://api.nbp.pl/api/exchangerates/rates/a/usd/{a}/{b}/?format=json", os.path.join(RAW, "nbp", f"usd_{y}.json"))
    bad = [k for k, v in ok.items() if not v]
    print(f"downloads: {len(ok) - len(bad)} ok, {len(bad)} failed {bad}")
    return bad


def sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


# ------------------------------------------------------------------ parsers (Q1: non-numeric dropped)

def _ser(dates, vals, name):
    s = pd.Series(pd.to_numeric(pd.Series(vals), errors="coerce").to_numpy(), index=pd.to_datetime(dates), name=name)
    s = s[s.notna()]
    s = s[~s.index.duplicated(keep="first")].sort_index()
    return s


def read_fred(i):
    df = pd.read_csv(os.path.join(RAW, "fred", f"{i}.csv"))
    return _ser(df.iloc[:, 0], df.iloc[:, 1], i)


def read_eia(s):
    import xlrd
    wb = xlrd.open_workbook(os.path.join(RAW, "eia", f"{s}d.xls"))
    sh = wb.sheet_by_index(1)
    d, v = [], []
    for r in range(3, sh.nrows):
        x, y = sh.cell_value(r, 0), sh.cell_value(r, 1)
        if x == "" or y == "":
            continue
        d.append(xlrd.xldate_as_datetime(x, wb.datemode))
        v.append(y)
    return _ser(d, v, s)


def read_nbu(v):
    js = json.load(open(os.path.join(RAW, "nbu", f"{v}.json"), encoding="utf-8"))
    d = [datetime.strptime(x["exchangedate"], "%d.%m.%Y") for x in js]
    val = [(x.get("rate_per_unit") if x.get("rate_per_unit") else (x["rate"] / x["units"] if x.get("units") else np.nan)) for x in js]
    return _ser(d, val, v)


def read_ecb():
    z = zipfile.ZipFile(os.path.join(RAW, "ecb", "eurofxref-hist.zip"))
    df = pd.read_csv(z.open(z.namelist()[0]), na_values=["N/A"])
    df["Date"] = pd.to_datetime(df["Date"])
    df = df.set_index("Date").sort_index()
    return df.apply(pd.to_numeric, errors="coerce")


def read_boe():
    df = pd.read_csv(os.path.join(RAW, "boe", "XUDLUSS.csv"))
    return _ser(pd.to_datetime(df.iloc[:, 0], format="%d %b %Y"), df.iloc[:, 1], "XUDLUSS")


def read_stoxx():
    d, v = [], []
    for line in open(os.path.join(RAW, "stoxx", "hbrbcpe.txt"), encoding="latin-1"):
        p = [x.strip() for x in line.split(";")]
        if len(p) > 3 and re.fullmatch(r"\d{2}\.\d{2}\.\d{4}", p[0]):
            d.append(datetime.strptime(p[0], "%d.%m.%Y"))
            v.append(p[2])                       # column 3 = SX5E (Blue-Chip Euro-Zone)
    return _ser(d, v, "SX5E")


def read_nikkei():
    df = pd.read_csv(os.path.join(RAW, "nikkei", "nikkei_stock_average_daily_en.csv"), encoding="latin-1")
    df = df[df.iloc[:, 0].astype(str).str.fullmatch(r"\d{4}/\d{2}/\d{2}")]
    return _ser(pd.to_datetime(df.iloc[:, 0], format="%Y/%m/%d"), df.iloc[:, 1], "NIKKEI_OFFICIAL")


def read_westmetall(field):
    d, v = [], []
    for y in range(2008, 2027):
        p = os.path.join(RAW, "westmetall", f"{field}_{y}.html")
        if not os.path.exists(p):
            continue
        s = open(p, encoding="utf-8", errors="replace").read()
        for m in re.finditer(r"<tr[^>]*>\s*<td[^>]*>\s*(\d{2}\. \w+ \d{4})\s*</td>\s*<td[^>]*>\s*([^<]*?)\s*</td>", s, flags=re.S):
            try:
                dt = datetime.strptime(m.group(1), "%d. %B %Y")
            except ValueError:
                continue
            d.append(dt)
            v.append(m.group(2).replace(",", ""))
    return _ser(d, v, field)


def read_nbp():
    g, u = {}, {}
    for y in range(2013, 2027):
        pg, pu = os.path.join(RAW, "nbp", f"gold_{y}.json"), os.path.join(RAW, "nbp", f"usd_{y}.json")
        if os.path.exists(pg):
            for x in json.load(open(pg, encoding="utf-8")):
                g[x["data"]] = x["cena"]
        if os.path.exists(pu):
            for x in json.load(open(pu, encoding="utf-8"))["rates"]:
                u[x["effectiveDate"]] = x["mid"]
    g = _ser(list(g.keys()), list(g.values()), "nbp_gold_pln_g")
    u = _ser(list(u.keys()), list(u.values()), "nbp_usdpln")
    j = pd.concat([g, u], axis=1).dropna()
    return (j.iloc[:, 0] * 31.1034768 / j.iloc[:, 1]).rename("NBP_GOLD_USD_OZ")


# ------------------------------------------------------------------ derived series

def natgas_index():
    """prereg 2.1: roll-adjusted NYMEX natural gas index from EIA contracts 1-4."""
    c = pd.concat([read_eia(f"RNGC{i}") for i in (1, 2, 3, 4)], axis=1)
    c.columns = ["c1", "c2", "c3", "c4"]
    c = c[c["c1"].notna() & c["c2"].notna()]
    c = c[(c["c1"] > 0) & (c["c2"] > 0)]
    idx = c.index
    n = len(c)
    lc = np.log(c.to_numpy(float))
    pos = np.arange(n)
    ym = idx.year * 100 + idx.month
    hold2 = np.zeros(n, bool)          # True: the position is in contract 2 at the close of bar t
    relabel = np.zeros(n, bool)        # True: bar t is the first bar where c1 is the former c2
    months, found, near = 0, 0, 0
    info = []
    for m in np.unique(ym):
        p = pos[ym == m]
        if len(p) < 8 or p[0] == 0:
            continue
        s_cal = p[-2]                  # calendar relabel day: second-to-last trading day of the month
        r = s_cal - 5                  # roll day
        best, best_d = 0.0, None
        for d in range(r + 1, min(r + 10, n)):
            x0 = lc[d, :3] - lc[d - 1, :3]
            x1 = lc[d, :3] - lc[d - 1, 1:4]
            if np.isnan(x0).any() or np.isnan(x1).any():
                continue
            diff = ((x0 - x0.mean()) ** 2).sum() - ((x1 - x1.mean()) ** 2).sum()
            if diff > best:
                best, best_d = diff, d
        months += 1
        if best_d is not None:
            found += 1
            near += abs(best_d - s_cal) <= 2
            s_hat = best_d
        else:
            s_hat = s_cal
        info.append((str(idx[s_cal].date()), str(idx[s_hat].date()), int(s_hat - s_cal), best_d is not None))
        hold2[r:s_hat] = True          # after the close of r until the relabel bar
        relabel[s_hat] = True
    c1, c2 = c["c1"].to_numpy(float), c["c2"].to_numpy(float)
    g = np.zeros(n)
    for t in range(1, n):
        if relabel[t]:
            g[t] = c1[t] / c2[t - 1] - 1          # same contract, relabelled
        elif hold2[t - 1]:
            g[t] = c2[t] / c2[t - 1] - 1          # position already rolled into contract 2
        else:
            g[t] = c1[t] / c1[t - 1] - 1
    level = c1[0] * np.cumprod(1 + g)
    s = pd.Series(level, index=idx, name="NATGAS")
    offs = pd.Series([x[2] for x in info]).value_counts().sort_index()
    chk = {"months": months, "relabel_found_by_data": found, "found_and_within_2_bars_of_calendar_rule": int(near),
           "share_ok": round(near / months, 4) if months else None, "pass": bool(months and near / months >= 0.90),
           "offset_bars_hist(found_or_calendar)": {str(int(k)): int(v) for k, v in offs.items()},
           "unadjusted_front_last": float(c1[-1]), "index_last": float(level[-1])}
    return s, chk


def us10y_index():
    """prereg 2.2: synthetic 10y par-bond excess-return index (Swinkels 2019 formulas)."""
    y = read_fred("DGS10") / 100.0
    rf = (read_fred("DTB3") / 100.0).reindex(y.index, method="ffill")
    y = y[y > 0]
    rf = rf.reindex(y.index).ffill().fillna(0.0)
    T = 10.0
    yv, rv = y.to_numpy(float), rf.to_numpy(float)
    dd = np.diff(y.index.values).astype("timedelta64[D]").astype(float)
    D = (1 / yv) * (1 - (1 + yv / 2) ** (-2 * T))
    C = (2 / yv ** 2) * (1 - (1 + yv / 2) ** (-2 * T)) - (2 * T / yv) * (1 + yv / 2) ** (-2 * T - 1)
    dy = np.diff(yv)
    R = yv[:-1] * dd / 365 - D[1:] * dy + 0.5 * C[1:] * dy ** 2
    X = R - rv[:-1] * dd / 365
    lvl = np.concatenate([[100.0], 100.0 * np.cumprod(1 + X)])
    return pd.Series(lvl, index=y.index, name="US10Y")


# ------------------------------------------------------------------ QC (prereg section 3)

def qc(s, nbu_dedupe=False, floor=None):
    """Returns (clean series, report dict). Order: Q2, floor, Q3, Q6, Q4, Q5, Q7."""
    rep = {"raw_points": int(len(s)), "raw_first": str(s.index[0].date()), "raw_last": str(s.index[-1].date())}
    bad = s[s <= 0]
    rep["Q2_nonpositive_dropped"] = [[str(d.date()), float(v)] for d, v in bad.items()]
    s = s[s > 0]
    if floor:
        s = s[s.index >= pd.Timestamp(floor)]
        rep["floor"] = floor
    # Q3
    n0 = len(s)
    if nbu_dedupe:
        while True:
            r = np.abs(np.log(s).diff())
            m = r < 2e-5
            if not m.any():
                break
            s = s[~m]
    rep["Q3_nbu_repeats_dropped"] = int(n0 - len(s))
    v = s.to_numpy()
    run = np.ones(len(v), int)
    for i in range(1, len(v)):
        run[i] = run[i - 1] + 1 if v[i] == v[i - 1] else 1
    grp = np.cumsum(run == 1)
    glen = pd.Series(run).groupby(grp).transform("max").to_numpy()
    drop = (glen >= 5) & (run > 1)
    rep["Q3_long_run_repeats_dropped"] = int(drop.sum())
    s = s[~drop]
    # Q6
    r = np.log(s).diff().to_numpy()
    flagged, spikes = [], []
    n = len(r)
    for t in range(61, n):
        w = r[t - 60:t]
        med = np.median(w)
        sig = 1.4826 * np.median(np.abs(w - med))
        if abs(r[t]) > 10 * sig and abs(r[t]) > 0.03:
            is_spike = bool(t + 1 < n and r[t + 1] * r[t] < 0 and abs(r[t] + r[t + 1]) < 0.25 * abs(r[t]))
            flagged.append({"date": str(s.index[t].date()), "logret": round(float(r[t]), 4),
                            "next_logret": round(float(r[t + 1]), 4) if t + 1 < n else None,
                            "robust_sigma": round(float(sig), 5), "spike_removed": is_spike})
            if is_spike:
                spikes.append(t)
    rep["Q6_flagged"] = flagged
    rep["Q6_spikes_removed"] = len(spikes)
    if spikes:
        keep = np.ones(len(s), bool)
        keep[spikes] = False
        s = s[keep]
    # Q4
    ch = s.diff()
    by = pd.DataFrame({"y": s.index.year, "zero": (ch == 0).to_numpy()})
    zs = by.groupby("y")["zero"].mean()
    flagged_years = [int(y) for y in zs.index[zs > 0.20]]
    trim = []
    for y in sorted(zs.index):
        if y in flagged_years:
            trim.append(int(y))
        else:
            break
    if trim:
        s = s[s.index.year > max(trim)]
    later = [y for y in flagged_years if y not in trim]
    rep["Q4_zero_share_flagged_years"] = flagged_years
    rep["Q4_leading_years_trimmed"] = trim
    rep["Q4_later_flagged_years"] = later
    # Q5
    gaps = pd.Series(s.index[1:] - s.index[:-1], index=s.index[1:])
    big = gaps[gaps > pd.Timedelta(days=10)]
    rep["Q5_gaps_gt_10d"] = [[str((d - g).date()), str(d.date()), int(g.days)] for d, g in big.items()]
    cnt = pd.Series(1, index=s.index).groupby(s.index.year).sum()
    full = cnt.iloc[1:-1] if len(cnt) > 2 else cnt.iloc[0:0]
    trim5 = []
    for y, c in full.items():
        if c < 200:
            trim5.append(int(y))
        else:
            break
    if trim5:
        s = s[s.index.year > max(trim5)]
        cnt = pd.Series(1, index=s.index).groupby(s.index.year).sum()
        full = cnt.iloc[1:-1] if len(cnt) > 2 else cnt.iloc[0:0]
    okshare = float(((full >= 200) & (full <= 320)).mean()) if len(full) else float("nan")
    rep["Q5_leading_years_trimmed"] = trim5
    rep["Q5_bars_per_full_year_min_med_max"] = [int(full.min()), float(full.median()), int(full.max())] if len(full) else None
    rep["Q5_years_outside_200_320"] = {int(y): int(c) for y, c in full.items() if c < 200 or c > 320}
    rep["Q5_share_years_ok"] = round(okshare, 4)
    # Q7 + acceptance
    years = (s.index[-1] - s.index[0]).days / 365.25
    rep.update({"first": str(s.index[0].date()), "last": str(s.index[-1].date()), "points": int(len(s)), "years": round(years, 2)})
    fails = []
    if len(later) > 2:
        fails.append("Q4: fixed-regime years after the start")
    if not (okshare >= 0.90):
        fails.append("Q5: bars per year")
    if len(spikes) > years / 5:
        fails.append("Q6: too many removed spikes")
    if years < 8.0 or len(s) < 2000:
        fails.append("Q7: shorter than 8 years / 2000 bars")
    rep["fails"] = fails
    return s, rep


def q9(a, b, label):
    """Cross-source check: per-calendar-year bar shift of `a` in [-2, 2]; pooled thresholds."""
    la, lb = np.log(a), np.log(b)
    rows, shifts = [], {}
    for y in sorted(set(la.index.year) & set(lb.index.year)):
        best = None
        for k in range(-2, 3):
            j = pd.concat([la.shift(k).rename("a"), lb.rename("b")], axis=1, join="inner").dropna()
            j = j[j.index.year == y]
            if len(j) < 20:
                continue
            d = j["a"] - j["b"]
            mad = float((d - d.median()).abs().median())
            if best is None or mad < best[0] - 1e-12:
                best = (mad, k, j)
        if best:
            shifts[int(y)] = int(best[1])
            rows.append(best[2])
    if not rows:
        return {"pair": label, "pass": False, "pass_letter": False, "reason": "no overlap"}
    j = pd.concat(rows).sort_index()
    d = j["a"] - j["b"]
    b0 = float(d.median())
    lvl = float((d - b0).abs().median())
    w = j.iloc[::5]
    ra, rb = w["a"].diff().dropna(), w["b"].diff().dropna()
    corr5 = float(np.corrcoef(ra, rb)[0, 1])
    corr1 = float(np.corrcoef(j["a"].diff().dropna(), j["b"].diff().dropna())[0, 1])
    w20 = j.iloc[::20]
    corr20 = float(np.corrcoef(w20["a"].diff().dropna(), w20["b"].diff().dropna())[0, 1]) if len(w20) > 12 else float("nan")
    vc = pd.Series(shifts).value_counts().sort_index()
    return {"pair": label, "overlap_first": str(j.index[0].date()), "overlap_last": str(j.index[-1].date()),
            "n_aligned": int(len(j)), "basis_median_logdiff": round(b0, 5), "median_abs_dev_after_basis": round(lvl, 5),
            "corr_5bar_logret": round(corr5, 4), "corr_20bar_logret": round(corr20, 4), "corr_1bar_logret_info": round(corr1, 4),
            "shift_bars_by_year_counts": {str(int(k)): int(v) for k, v in vc.items()},
            "pass_letter": bool(corr5 >= 0.95 and lvl <= 0.01),          # prereg Q9 as written (5-bar)
            "pass": bool(corr20 >= 0.95 and lvl <= 0.01)}               # addendum A1 (20-bar), primary


# ------------------------------------------------------------------ universe

FX_FLOOR = {"GBPUSD": "1973-03-19", "USDJPY": "1973-03-19", "USDCHF": "1973-03-19", "USDCAD": "1973-03-19",
            "AUDUSD": "1983-12-12", "NZDUSD": "1985-03-04", "EURUSD": None}
FX_FRED = {"EURUSD": "DEXUSEU", "GBPUSD": "DEXUSUK", "USDJPY": "DEXJPUS", "USDCHF": "DEXSZUS", "USDCAD": "DEXCAUS",
           "AUDUSD": "DEXUSAL", "NZDUSD": "DEXUSNZ"}


def ecb_cross(ecb, pair):
    u = ecb["USD"]
    f = {"EURUSD": u, "GBPUSD": u / ecb["GBP"], "USDJPY": ecb["JPY"] / u, "USDCHF": ecb["CHF"] / u,
         "USDCAD": ecb["CAD"] / u, "AUDUSD": u / ecb["AUD"], "NZDUSD": u / ecb["NZD"]}[pair]
    return f.dropna()


def build():
    os.makedirs(CLEAN, exist_ok=True)
    man = {"access_date": ACCESS_DATE, "generated_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
           "prereg": "research/crossasset_prereg.md", "markets": {}, "excluded_candidates": {}, "cross_checks_info": {}}
    ecb = read_ecb()
    usd_uah = read_nbu("usd")
    M = {}          # market -> (series, meta)

    def add(name, cls, s, src, what, issues, nbu=False, floor=None, raw_files=()):
        clean, rep = qc(s, nbu_dedupe=nbu, floor=floor)
        M[name] = clean
        man["markets"][name] = {"class": cls, "source": src, "what": what, "known_issues": issues, "qc": rep,
                                "raw_files": {os.path.relpath(p, EXT): sha(p) for p in raw_files}, "q9": []}

    # --- metals from NBU
    for name, v, what in (("GOLD", "xau", "LBMA gold fixing in USD/oz, derived"), ("SILVER", "xag", "LBMA silver price in USD/oz, derived"),
                          ("PLATINUM", "xpt", "LPPM/LBMA platinum price in USD/oz, derived")):
        m = read_nbu(v)
        j = pd.concat([m, usd_uah], axis=1, join="inner").dropna()
        j = j[j.index >= pd.Timestamp("1996-09-03")]
        s = (j.iloc[:, 0] / j.iloc[:, 1]).rename(name)
        add(name, "gold" if name == "GOLD" else "metal_other", s,
            [NBU.format(v), NBU.format("usd")], what + " = NBU official bank-metal price (UAH/oz) / NBU official USD/UAH rate of the same date",
            ["publication lag vs London fixing (about 1 business day, see q9 shifts)", "NBU holidays missing, London holidays repeated (removed by Q3)",
             "UAH/USD was fixed 24.02.2022-10.2023; the ratio is unaffected"], nbu=True,
            raw_files=[os.path.join(RAW, "nbu", f"{v}.json"), os.path.join(RAW, "nbu", "usd.json")])
    # --- copper
    cu = read_westmetall("LME_Cu_cash")
    add("COPPER", "metal_other", cu, [WM.format("LME_Cu_cash", "<2008..2026>")], "LME copper cash settlement, USD/t (official LME price as republished by Westmetall)",
        ["cash price, not a futures/CFD price; basis and roll not included", "single source (no cross-check)"],
        raw_files=[os.path.join(RAW, "westmetall", f"LME_Cu_cash_{y}.html") for y in range(2008, 2027)])
    # --- energy
    add("WTI", "energy", read_fred("DCOILWTICO"), [FRED.format("DCOILWTICO")], "WTI Cushing spot, USD/bbl (EIA via FRED)",
        ["spot; roll yield of the tradeable futures/CFD not included", "negative price 2020-04-20 dropped (Q2)"],
        raw_files=[os.path.join(RAW, "fred", "DCOILWTICO.csv")])
    add("BRENT", "energy", read_fred("DCOILBRENTEU"), [FRED.format("DCOILBRENTEU")], "Brent spot FOB, USD/bbl (EIA via FRED)",
        ["spot; roll yield not included", "single source"], raw_files=[os.path.join(RAW, "fred", "DCOILBRENTEU.csv")])
    ng, ngchk = natgas_index()
    add("NATGAS", "energy", ng, [f"https://www.eia.gov/dnav/ng/hist_xls/RNGC{i}d.xls" for i in (1, 2, 3, 4)],
        "roll-adjusted NYMEX Henry Hub natural gas futures index built from EIA contracts 1-4 (prereg 2.1)",
        ["EIA stopped publishing NYMEX futures prices on 2024-04-05", "roll 5 bars before the relabel day; relabel day detected from data"],
        raw_files=[os.path.join(RAW, "eia", f"RNGC{i}d.xls") for i in (1, 2, 3, 4)])
    man["markets"]["NATGAS"]["splice_check"] = ngchk
    if not ngchk["pass"]:
        man["markets"]["NATGAS"]["qc"]["fails"].append("2.1: relabel-day detection below 90%")
    # --- FX
    for pair, fid in FX_FRED.items():
        add(pair, "fx", read_fred(fid), [FRED.format(fid)], f"Federal Reserve H.10 noon buying rate in New York ({fid})",
            ["one print per day at 12:00 New York", "H.10 publication lag about two weeks"], floor=FX_FLOOR[pair],
            raw_files=[os.path.join(RAW, "fred", f"{fid}.csv")])
    # --- equity indices
    add("SP500", "index", read_fred("SP500"), [FRED.format("SP500")], "S&P 500 price index, close (FRED serves 10 years only)",
        ["index level, not tradeable directly", "only 10 years", "single source"], raw_files=[os.path.join(RAW, "fred", "SP500.csv")])
    add("NASDAQ100", "index", read_fred("NASDAQ100"), [FRED.format("NASDAQ100")], "Nasdaq-100 price index, close",
        ["index level, not tradeable directly", "single source"], raw_files=[os.path.join(RAW, "fred", "NASDAQ100.csv")])
    add("EUROSTOXX50", "index", read_stoxx(), ["https://www.stoxx.com/document/Indices/Current/HistoricalData/hbrbcpe.txt"],
        "EURO STOXX 50 price index (SX5E), EUR, close", ["file is not updated after 2016-10-04", "holidays carried forward as repeated values",
                                                        "single source"], raw_files=[os.path.join(RAW, "stoxx", "hbrbcpe.txt")])
    add("NIKKEI225", "index", read_fred("NIKKEI225"), [FRED.format("NIKKEI225")], "Nikkei 225 stock average, close (Nikkei Inc. via FRED)",
        ["index level, not tradeable directly", "JPY-denominated"], raw_files=[os.path.join(RAW, "fred", "NIKKEI225.csv")])
    # --- bonds
    add("US10Y", "bond", us10y_index(), [FRED.format("DGS10"), FRED.format("DTB3")],
        "synthetic 10y par Treasury excess-return index from constant-maturity yields (prereg 2.2)",
        ["computed, not a quote; ignores futures CTD/optionality", "single source"],
        raw_files=[os.path.join(RAW, "fred", "DGS10.csv"), os.path.join(RAW, "fred", "DTB3.csv")])

    # --- Q9 cross-source checks
    eurusd_ecb = ecb["USD"].dropna()
    wm = {}
    for name, f in (("GOLD", "Au"), ("SILVER", "Ag")):
        w = read_westmetall(f)
        j = pd.concat([w, eurusd_ecb], axis=1, join="inner").dropna()
        wm[name] = (j.iloc[:, 0] / OZ_PER_KG * j.iloc[:, 1]).rename(f"WESTMETALL_{name}_USD_OZ")
        man["markets"][name]["q9"].append(q9(M[name], wm[name], f"NBU-derived {name} vs Westmetall {f} (EUR/kg -> USD/oz via ECB EUR/USD)"))
    try:
        man["cross_checks_info"]["GOLD_vs_NBP"] = q9(M["GOLD"], read_nbp(), "NBU-derived GOLD vs NBP gold (PLN/g / NBP USD/PLN), informational")
    except Exception as e:                                 # informational only
        man["cross_checks_info"]["GOLD_vs_NBP"] = {"error": repr(e)}
    for pair in FX_FRED:
        man["markets"][pair]["q9"].append(q9(M[pair], ecb_cross(ecb, pair), f"FRED {FX_FRED[pair]} vs ECB reference cross rate"))
    man["markets"]["GBPUSD"]["q9"].append(q9(M["GBPUSD"], read_boe(), "FRED DEXUSUK vs Bank of England XUDLUSS"))
    rcl = read_eia("RCLC1")
    man["markets"]["WTI"]["q9"].append(q9(M["WTI"], rcl[rcl > 0], "FRED DCOILWTICO (spot) vs EIA RCLC1 (NYMEX front futures, to 2024-04)"))
    man["markets"]["NIKKEI225"]["q9"].append(q9(M["NIKKEI225"], read_nikkei(), "FRED NIKKEI225 vs Nikkei Inc. official CSV (2023+)"))

    # --- acceptance and fallbacks
    for name in ("GOLD", "SILVER"):
        if not all(x["pass"] for x in man["markets"][name]["q9"]) or not all(x["pass_letter"] for x in man["markets"][name]["q9"]):
            clean, rep = qc(wm[name])
            M[name] = clean
            mk = man["markets"][name]
            mk["fallback_used"] = "Westmetall (EUR/kg -> USD/oz via ECB reference rate), 2008+"
            mk["qc_primary_failed_q9"] = mk["qc"]
            mk["qc"] = rep
            mk["source"] = [WM.format("Au" if name == "GOLD" else "Ag", "<2008..2026>"), "https://www.ecb.europa.eu/stats/eurofxref/eurofxref-hist.zip"]
    for name, mk in man["markets"].items():
        fails = list(mk["qc"]["fails"])
        fails_letter = list(fails)
        if name not in ("GOLD", "SILVER") and not all(x["pass"] for x in mk["q9"]):
            fails.append("Q9 (addendum A1, 20-bar): cross-source check failed")
        if name not in ("GOLD", "SILVER") and not all(x["pass_letter"] for x in mk["q9"]):
            fails_letter.append("Q9 (as pre-registered, 5-bar): cross-source check failed")
        if name == "PLATINUM" and (man["markets"]["GOLD"].get("fallback_used") or man["markets"]["SILVER"].get("fallback_used")):
            fails.append("Q9: NBU pipeline failed for gold or silver")
            fails_letter.append("Q9: NBU pipeline failed for gold or silver")
        mk["accepted"] = not fails
        mk["accepted_letter"] = not fails_letter
        mk["reject_reasons"] = fails
        mk["reject_reasons_letter"] = fails_letter
        mk["years"] = mk["qc"]["years"]
        mk["first"], mk["last"], mk["points"] = mk["qc"]["first"], mk["qc"]["last"], mk["qc"]["points"]
        mk["q9_available"] = bool(mk["q9"])
        if True:
            out = M[name].rename("close").to_frame()
            out.index.name = "date"
            out.to_csv(os.path.join(CLEAN, f"{name}.csv"), float_format="%.10g")
            mk["clean_csv"] = f"data/ext/crossasset/clean/{name}.csv"
            mk["clean_sha256"] = sha(os.path.join(CLEAN, f"{name}.csv"))
    man["excluded_candidates"] = {
        "FTSE100": "no free daily series reachable through open endpoints (FRED has none; stooq/Yahoo not usable from here)",
        "DAX": "no free daily series found (Bundesbank keys return 404); slot filled by EURO STOXX 50"}
    acc = {k: v for k, v in man["markets"].items() if v["accepted"]}
    accl = {k: v for k, v in man["markets"].items() if v["accepted_letter"]}
    man["summary"] = {"n_candidates": 20, "n_accepted": len(acc), "accepted": sorted(acc),
                      "rejected": {k: v["reject_reasons"] for k, v in man["markets"].items() if not v["accepted"]},
                      "market_years": round(sum(v["years"] for v in acc.values()), 1),
                      "bars": int(sum(v["points"] for v in acc.values())),
                      "shortest_series_bars": int(min(v["points"] for v in acc.values())) if acc else None,
                      "letter_universe": {"n_accepted": len(accl), "accepted": sorted(accl),
                                          "market_years": round(sum(v["years"] for v in accl.values()), 1),
                                          "rejected": {k: v["reject_reasons_letter"] for k, v in man["markets"].items() if not v["accepted_letter"]}},
                      "note": "primary universe = addendum A1 (Q9 on 20-bar returns); letter universe = prereg as written"}
    json.dump(man, open(os.path.join(RESULTS, "crossasset_manifest.json"), "w"), indent=1)
    return man


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--download-only", action="store_true")
    ap.add_argument("--no-download", action="store_true")
    a = ap.parse_args()
    if not a.no_download:
        bad = download_all()
        if a.download_only:
            return
        crit = [b for b in bad if not b.startswith("nbp/")]
        if crit:
            raise SystemExit(f"critical downloads failed: {crit}")
    man = build()
    print(json.dumps(man["summary"], indent=1))
    for k, v in man["markets"].items():
        q = v["qc"]
        print(f"{k:12s} acc={v['accepted']!s:5s} letter={v['accepted_letter']!s:5s} {q['first']}..{q['last']} n={q['points']:6d} yrs={q['years']:5.1f} "
              f"spikes={q['Q6_spikes_removed']} flagged={len(q['Q6_flagged'])} gaps={len(q['Q5_gaps_gt_10d'])} "
              f"okyears={q['Q5_share_years_ok']} q9={[(x.get('corr_5bar_logret'), x.get('corr_20bar_logret'), x.get('median_abs_dev_after_basis'), x['pass_letter'], x['pass']) for x in v['q9']]} "
              f"{v['reject_reasons']}")


if __name__ == "__main__":
    main()
