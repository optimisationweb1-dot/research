"""Liquidations logger evaluation - section C of trading/research/loggers_prereg.md.

Reads live/state/liq/liq_*.csv[.gz] (v1: 7 columns, v2: 10 columns; any extra columns are ignored, ragged or
half-written lines are skipped), meta/heartbeat_*.csv and meta/okx_instruments.json.
Tests: L1/L2 - after a liquidation cascade, does price reverse or continue over 1h / 4h compared with
earlier bars that had the same 15-min move, the same bar move and volatility but no liquidation burst
(past-only controls, prereg amendment A4). Late OKX publications are excluded (A3).
"""
import csv
import json
import math
import os
import re

import numpy as np
import pandas as pd

from . import common as C

Z_CASCADE, USD_FLOOR, EVENT_GAP = 3.0, 50_000.0, 12
Z_WIN, Z_MIN = 2016, 576
HORIZONS = {"y15m": 3, "y1h": 12, "y4h": 48}
MATCH_MOVE = (0.75, 1.25)        # 15-min pre-move AND (amendment A4) the event bar's own move, ratio to the event's
MATCH_VOL = 1.5
MATCH_N = 5
MATCH_MIN = 3                    # A4: fewer than 3 past-only controls -> the event has no pair (no weaker control)
MATCH_GAP = 48 + 3               # A4: control j <= k - 51: its 4h outcome window ends before the event's 15-min pre-move
MIN_EV = {"exp": 60, "conf": 40, "conf_days": 15, "coverage": 0.70, "matched": 0.50}
ECON = 0.0020
ALIVE_BARS = 12                  # A3: an exchange is alive in bar k if it sent a row in bars k-11..k (trailing 60 min)
LAG_BUCKETS = (("<-5s", -np.inf, -5.0), ("<=10s", -5.0, 10.0), ("10-120s", 10.0, 120.0), ("2-60min", 120.0, 3600.0),
               (">1h", 3600.0, np.inf))
# Review amendment (2026-12-07, before any real data was evaluated): a row whose exchange time (event_ts, v2
# files only) is more than LATE_S older than its receive time is a late PUBLICATION of an old liquidation
# (OKX: ~40% of rows, median delay ~15 h in the 2026-12-07 samples). It is not a liquidation of the bar it
# was received in, so it is kept in the inventory but excluded from cascade bars and from the side check.
# 120 s is the value the whale monitor uses (WHALES_LIQ_MAX_LAG_SEC). v1 files have no event_ts: their OKX
# rows cannot be filtered and a warning is printed instead.
# Prereg amendment A3 (2026-12-07) fixes this rule: late rows are excluded, OKX rows WITHOUT an exchange time
# (all v1 files) are "untimed" and excluded from every test as well (up to 70% of OKX USD is late and they cannot
# be told apart); Bybit/Binance rows without event_ts are real-time pushes and stay. A sensitivity line with all
# rows by receive time (the pre-A3 behaviour) is printed without a verdict.
LATE_S = 120.0
OKX_INSTRUMENTS = "https://www.okx.com/api/v5/public/instruments?instType=SWAP"
# contract value in base coins for OKX linear USDT swaps, read from the public instruments endpoint on 2026-12-07;
# used only when neither meta/okx_instruments.json nor the network is available
OKX_CTVAL_FALLBACK = {"BTC": 0.01, "ETH": 0.1, "SOL": 1.0, "XRP": 100.0, "DOGE": 1000.0, "BNB": 0.01, "ADA": 100.0,
                      "AVAX": 1.0, "LINK": 1.0, "LTC": 1.0}
V1_COLS = ["recv_ts", "exchange", "symbol", "side_liquidated", "price", "qty", "usd"]


# ------------------------------------------------------------------ loading

def base_of(exchange, symbol):
    """Exchange symbol -> (base coin, kind) with kind in {'linear', 'inverse'}; None for unsupported symbols."""
    s = str(symbol).upper()
    if exchange == "okx":
        m = re.fullmatch(r"([A-Z0-9]+)-(USDT|USDC|USD)-SWAP", s)
        return (m.group(1), "inverse" if m.group(2) == "USD" else "linear") if m else None
    m = re.fullmatch(r"([A-Z0-9]+?)(USDT|USDC|USD)(_PERP)?", s)
    if not m:
        return None
    return m.group(1), "inverse" if (m.group(2) == "USD") else "linear"


def okx_ctval(folder, allow_network=True):
    """instId -> {'ctVal', 'ctType'}: logger cache file, else the public endpoint, else {} (fallback table)."""
    p = os.path.join(folder, "meta", "okx_instruments.json")
    try:
        with open(p) as f:
            m = json.load(f).get("instruments") or {}
        if m:
            return m, "meta file"
    except Exception:  # noqa: BLE001
        pass
    if allow_network:
        try:
            import urllib.request
            req = urllib.request.Request(OKX_INSTRUMENTS, headers={"User-Agent": C.UA, "Accept": "application/json"})
            with urllib.request.urlopen(req, timeout=30) as r:
                d = json.load(r)
            m = {x["instId"]: {"ctVal": float(x["ctVal"]) * float(x.get("ctMult") or 1), "ctType": x.get("ctType")}
                 for x in d.get("data", []) if x.get("ctVal")}
            if m:
                return m, "OKX public endpoint"
        except Exception:  # noqa: BLE001
            pass
    return {}, "built-in table (majors only)"


def _read_file_slow(path, stats):
    """Line-by-line reader that keeps everything readable from a damaged file (truncated gzip, ragged lines)."""
    rows = []
    try:
        with C.open_text(path) as f:
            rd = csv.reader(f)
            header = next(rd, None)
            if not header or header[:7] != V1_COLS:
                if header and len(header) >= 7 and header[1] in ("okx", "bybit", "binance"):
                    rows.append(header[:7] + [1])      # headerless file: the first line is data
                    header = V1_COLS
                else:
                    stats["bad_files"] = stats.get("bad_files", 0) + 1
                    return None
            file_v = 2 if "v" in header else 1
            ie = header.index("event_ts") if "event_ts" in header else None
            rows = [r + [""] for r in rows]
            for r in rd:
                if len(r) < 7:
                    stats["bad_lines"] = stats.get("bad_lines", 0) + 1
                    continue
                rows.append(r[:7] + [file_v, r[ie] if ie is not None and len(r) > ie else ""])
    except Exception as e:  # noqa: BLE001 - truncated gzip, encoding garbage: keep what was read
        stats["file_errors"] = stats.get("file_errors", 0) + 1
        stats["last_error"] = f"{os.path.basename(path)}: {type(e).__name__}"
    return pd.DataFrame(rows, columns=V1_COLS + ["file_v", "event_ts"]) if rows else None


def _read_file(path, stats):
    """Fast path (pandas C parser, a few million rows per minute); any trouble -> the tolerant slow reader."""
    try:
        with C.open_text(path) as f:
            header = f.readline().strip().split(",")
        if header[:7] != V1_COLS:
            return _read_file_slow(path, stats)
        cols = V1_COLS + (["event_ts"] if "event_ts" in header else [])
        df = pd.read_csv(path, usecols=cols, dtype=str, on_bad_lines="skip", encoding_errors="replace",
                         skip_blank_lines=True)
        df["file_v"] = 2 if "v" in header else 1
        if "event_ts" not in df:
            df["event_ts"] = ""
        return df
    except Exception:  # noqa: BLE001
        return _read_file_slow(path, stats)


def read_rows(folder, stats):
    """All liquidation rows as a DataFrame: t, exchange, symbol, side (categoricals), price, qty, usd, file_v.
    Every file is reduced to numeric arrays at once, so millions of rows need tens of bytes per row."""
    cols = {k: [] for k in ("t", "ex", "sym", "side", "price", "qty", "usd", "fv", "lag")}
    names = {"ex": {}, "sym": {}}

    def codes(series, table):
        cat = series.astype("category")
        local = np.array([table.setdefault(str(c), len(table)) for c in cat.cat.categories], dtype=np.int32)
        return local[cat.cat.codes.to_numpy()] if len(local) else np.zeros(len(series), np.int32)

    for path, _m in C.list_files(folder, r"liq_\d{4}-\d{2}-\d{2}(_v2)?\.csv(\.gz)?"):
        stats["files"] = stats.get("files", 0) + 1
        df = _read_file(path, stats)
        if df is None or len(df) == 0:
            continue
        t = pd.to_datetime(df["recv_ts"], utc=True, errors="coerce")
        price = pd.to_numeric(df["price"], errors="coerce")
        bad = (t.isna() | price.isna() | ~df["side_liquidated"].isin(["long", "short"]) | df["exchange"].isna()
               | df["symbol"].isna()).to_numpy()
        stats["bad_lines"] = stats.get("bad_lines", 0) + int(bad.sum())
        df, t, price = df[~bad], t[~bad], price[~bad]
        if len(df) == 0:
            continue
        cols["t"].append(C.ns(t))
        cols["ex"].append(codes(df["exchange"], names["ex"]))
        cols["sym"].append(codes(df["symbol"], names["sym"]))
        cols["side"].append((df["side_liquidated"] == "short").to_numpy().astype(np.int8))
        cols["price"].append(price.to_numpy(float))
        cols["qty"].append(pd.to_numeric(df["qty"], errors="coerce").to_numpy(float))
        cols["usd"].append(pd.to_numeric(df["usd"], errors="coerce").to_numpy(float))
        cols["fv"].append(np.full(len(df), int(df["file_v"].iloc[0]), np.int8))
        if "event_ts" in df and (df["event_ts"].fillna("") != "").any():
            ev = pd.to_datetime(df["event_ts"], utc=True, errors="coerce")
            cols["lag"].append((t - ev).dt.total_seconds().to_numpy(float))    # NaN when a row has no event time
        else:
            cols["lag"].append(np.full(len(df), np.nan))
    if not cols["t"]:
        return pd.DataFrame()
    a = {k: np.concatenate(v) for k, v in cols.items()}
    order = np.argsort(a["t"], kind="stable")
    out = pd.DataFrame({
        "t": pd.to_datetime(a["t"][order], utc=True),
        "exchange": pd.Categorical.from_codes(a["ex"][order], categories=list(names["ex"])),
        "symbol": pd.Categorical.from_codes(a["sym"][order], categories=list(names["sym"])),
        "side": pd.Categorical.from_codes(a["side"][order], categories=["long", "short"]),
        "price": a["price"][order], "qty": a["qty"][order], "usd": a["usd"][order], "file_v": a["fv"][order],
        "lag_s": a["lag"][order]})
    return out


def flip_sides(df, mask):
    """Swap long <-> short for the rows selected by the boolean mask."""
    c = df["side"].cat.codes.to_numpy().copy()
    c[mask] = 1 - c[mask]
    df["side"] = pd.Categorical.from_codes(c, categories=["long", "short"])


def normalize(df, folder, allow_network=True):
    """Fill usd for OKX rows without it, map symbols to base coins, flip Bybit v1 sides (doc-based).
    Returns (df, notes). Per-symbol work is done once per unique (exchange, symbol) pair."""
    notes = []
    if len(df) == 0:
        return df, notes
    for c, cats in (("exchange", None), ("symbol", None), ("side", ["long", "short"])):
        if not isinstance(df[c].dtype, pd.CategoricalDtype):
            df[c] = pd.Categorical(df[c], categories=cats)
    ex_names, sym_names = [str(x) for x in df["exchange"].cat.categories], [str(x) for x in df["symbol"].cat.categories]
    ex_c, sym_c = df["exchange"].cat.codes.to_numpy(), df["symbol"].cat.codes.to_numpy()
    uniq, codes = np.unique(ex_c.astype(np.int64) * max(len(sym_names), 1) + sym_c, return_inverse=True)
    is_ex = {e: ex_c == i for i, e in enumerate(ex_names)}
    usd = df["usd"].to_numpy(float).copy()
    need = np.isnan(usd) & is_ex.get("okx", np.zeros(len(df), bool))
    inst, src = okx_ctval(folder, allow_network) if need.any() else ({}, "")
    bases, kinds, cvs, invs = [], [], [], []
    for u in uniq:
        e, s_ = ex_names[int(u) // max(len(sym_names), 1)], sym_names[int(u) % max(len(sym_names), 1)]
        bk = base_of(e, s_)
        base, kind = bk if bk else (None, None)
        cv, inv = np.nan, kind == "inverse"
        if e == "okx":
            x = inst.get(s_)
            if x:
                cv, inv = float(x["ctVal"]), (x.get("ctType") or kind) == "inverse"
            elif kind == "linear" and base in OKX_CTVAL_FALLBACK:
                cv = OKX_CTVAL_FALLBACK[base]
        bases.append(base)
        kinds.append(kind)
        cvs.append(cv)
        invs.append(inv)
    df["base"] = pd.Categorical(np.array(bases, dtype=object)[codes])
    df["kind"] = pd.Categorical(np.array(kinds, dtype=object)[codes])
    if need.any():
        cv = np.array(cvs, float)[codes][need]
        inv = np.array(invs, bool)[codes][need]
        px, qty = df["price"].to_numpy(float)[need], df["qty"].to_numpy(float)[need]
        usd[need] = np.where(inv, qty * cv, qty * cv * px)
        df["usd"] = usd
        notes.append(f"OKX usd computed for {int(need.sum())} rows without usd (ctVal from {src}); "
                     f"{int(np.isnan(cv).sum())} rows of unknown instruments left without usd")
    by1 = is_ex.get("bybit", np.zeros(len(df), bool)) & (df["file_v"].to_numpy() == 1)
    if by1.any():
        flip_sides(df, by1)
        notes.append(f"Bybit: side flipped for {int(by1.sum())} rows of v1 files (official docs: S=Buy means a long was "
                     "liquidated; logger v1 wrote the opposite)")
    return df, notes


def late_mask(df):
    """True for rows published more than LATE_S after their exchange time (see LATE_S). Rows without an event
    time (v1 files) are never 'late' - nothing is known about them."""
    if "lag_s" not in df:
        return np.zeros(len(df), bool)
    lag = df["lag_s"].to_numpy(float)
    with np.errstate(invalid="ignore"):
        return np.isfinite(lag) & (lag > LATE_S)


def untimed_mask(df):
    """A3: OKX rows without an exchange time (v1 files, empty event_ts) - their delay is unknown."""
    if "lag_s" not in df:
        return np.zeros(len(df), bool)
    return (df["exchange"].astype(str).to_numpy() == "okx") & ~np.isfinite(df["lag_s"].to_numpy(float))


def usable_mask(df):
    """A3: rows that may enter bars, z-scores and cascades (on time and with a known time)."""
    return ~late_mask(df) & ~untimed_mask(df)


def lag_report(df):
    """A3 reporting: per exchange rows / USD, late share (rows, USD), untimed rows, delay distribution."""
    out = {}
    if len(df) == 0:
        return out
    late, unt = late_mask(df), untimed_mask(df)
    lag = df["lag_s"].to_numpy(float) if "lag_s" in df else np.full(len(df), np.nan)
    usd = np.nan_to_num(df["usd"].to_numpy(float))
    ex = df["exchange"].astype(str).to_numpy()
    for e in sorted(set(ex)):
        m = ex == e
        tot_usd = float(usd[m].sum())
        timed = m & np.isfinite(lag)
        r = {"rows": int(m.sum()), "usd": tot_usd, "rows_with_event_ts": int(timed.sum()),
             "late_rows": int((m & late).sum()),
             "late_row_share": round(float((m & late).sum() / timed.sum()), 3) if timed.any() else None,
             "late_usd_share": round(float(usd[m & late].sum() / usd[timed].sum()), 3) if usd[timed].sum() > 0 else None,
             "untimed_rows": int((m & unt).sum()), "untimed_usd": float(usd[m & unt].sum())}
        if timed.any():
            r["lag_dist"] = {name: round(float(((lag[timed] > lo) & (lag[timed] <= hi)).mean()), 3)
                             for name, lo, hi in LAG_BUCKETS}
        out[e] = r
    return out


def side_check(df, px):
    """Per (exchange, file version): USD share of liquidations consistent with the 15-min return before the end of
    the bar (longs are liquidated on the way down). Returns dict key -> (share, n_rows)."""
    out = {}
    if len(df) == 0:
        return out
    t = C.ns(df["t"])
    usd = df["usd"].to_numpy(float)
    is_long = df["side"].cat.codes.to_numpy() == 0
    ex_c, fv = df["exchange"].cat.codes.to_numpy(), df["file_v"].to_numpy()
    bc = df["base"].cat.codes.to_numpy()
    base_names = [str(x) for x in df["base"].cat.categories]
    acc = {}
    for base, p in px.items():
        if base not in base_names:
            continue
        m = np.flatnonzero((bc == base_names.index(base)) & np.isfinite(usd) & ~late_mask(df))
        if not len(m):
            continue
        idx, _o, _h, _l, c = C.price_arrays(p)
        k = np.searchsorted(C.ns(idx), t[m], side="right") - 1
        ok = (k >= 3) & (k < len(c))
        m, k = m[ok], k[ok]
        with np.errstate(invalid="ignore", divide="ignore"):
            r = np.log(c[k] / c[k - 3])
        good = np.isfinite(r) & (r != 0)
        agree = good & ((is_long[m] & (r < 0)) | (~is_long[m] & (r > 0)))
        key = ex_c[m].astype(np.int64) * 10 + fv[m]
        for u in np.unique(key[good]):
            sel = key == u
            a = acc.setdefault(int(u), [0.0, 0.0, 0])
            a[0] += float(usd[m][sel & agree].sum())
            a[1] += float(usd[m][sel & good].sum())
            a[2] += int((sel & good).sum())
    ex_names = [str(x) for x in df["exchange"].cat.categories]
    for u, (ag, tot, n) in acc.items():
        if tot > 0:
            out[f"{ex_names[u // 10]}/v{u % 10}"] = (ag / tot, n)
    return out


def heartbeat_alive(folder, grid):
    """Per exchange: bool array over the 5m grid from meta/heartbeat_*.csv (connected == 1 within 6 minutes)."""
    out = {}
    parts = []
    for path, _m in C.list_files(os.path.join(folder, "meta"), r"heartbeat_\d{4}-\d{2}\.csv(\.gz)?"):
        try:
            parts.append(pd.read_csv(path, on_bad_lines="skip", usecols=["ts", "exchange", "connected"]))
        except Exception:  # noqa: BLE001
            continue
    if not parts:
        return out
    hb = pd.concat(parts)
    hb["t"] = pd.to_datetime(hb["ts"], utc=True, errors="coerce")
    hb = hb[hb["t"].notna() & (pd.to_numeric(hb["connected"], errors="coerce") == 1)]
    g = C.ns(grid)
    for ex, sub in hb.groupby("exchange"):
        t = np.sort(C.ns(sub["t"]))
        i = np.searchsorted(t, g + C.td_ns(C.BAR), side="right") - 1          # last heartbeat before the bar end
        alive = (i >= 0) & ((g + C.td_ns(C.BAR) - t[np.clip(i, 0, None)]) <= 6.5 * 60 * 1e9)
        out[ex] = alive
    return out


def build_bars(df, grid, folder, only=None, coins=None, all_rows=False):
    """USD liquidated per (base, side) on the 5m grid + coverage mask + per-exchange alive masks.
    only: use the rows of one exchange; coins: build bars only for these base coins; all_rows: the pre-A3 sensitivity
    (late and untimed rows binned by receive time). Coverage (A3) is past-only: a row in bars k-11..k or a v2
    heartbeat. Works on arrays (no DataFrame copies), so it scales to millions of rows."""
    g = C.ns(grid)
    n = len(grid)
    k = np.searchsorted(g, C.ns(df["t"]), side="right") - 1
    ok = (k >= 0) & (k < n)
    ex_c = df["exchange"].cat.codes.to_numpy()
    ex_names = [str(x) for x in df["exchange"].cat.categories]
    hb = heartbeat_alive(folder, grid)
    alive_any = np.zeros(n, bool)
    cover = {}                                  # exchange -> alive mask over the grid
    proof = ok if all_rows else ok & ~untimed_mask(df)       # late rows prove the connection is alive; untimed do not
    for i, ex in enumerate(ex_names):
        if only is not None and ex != only:
            continue
        m = proof & (ex_c == i)
        if not m.any():
            continue
        has = np.zeros(n, bool)
        has[np.unique(k[m])] = True
        near = pd.Series(has.astype(float)).rolling(ALIVE_BARS, min_periods=1).max().to_numpy() > 0
        alive = near | hb.get(ex, np.zeros(n, bool))
        cover[ex] = alive
        alive_any |= alive
    if only is None:
        for ex, a in hb.items():
            if ex not in cover:
                cover[ex] = a
                alive_any |= a
    usd = df["usd"].to_numpy(float)
    bc, sc = df["base"].cat.codes.to_numpy(), df["side"].cat.codes.to_numpy()
    base_names = [str(x) for x in df["base"].cat.categories]
    use = ok & np.isfinite(usd) & (True if all_rows else usable_mask(df))
    if only is not None:
        use = use & (ex_c == (ex_names.index(only) if only in ex_names else -2))
    bars = {}
    for bi, base in enumerate(base_names):
        if coins is not None and base not in coins:
            continue
        mb = use & (bc == bi)
        if not mb.any():
            continue
        for si, side in enumerate(("long", "short")):
            m = mb & (sc == si)
            if m.any():
                bars[(base, side)] = np.bincount(k[m], weights=usd[m], minlength=n).astype(float)
    return bars, alive_any, cover


# ------------------------------------------------------------------ cascades

def zscore(usd, covered):
    """Trailing 7-day z-score of RAW USD per bar (prereg amendment A1: on the log scale the zero-inflated
    5m series cannot reach z = 3 even for a 500x spike)."""
    u = np.where(covered, usd, np.nan)
    s = pd.Series(u).shift(1)
    mu = s.rolling(Z_WIN, min_periods=Z_MIN).mean().to_numpy()
    sd = np.maximum(s.rolling(Z_WIN, min_periods=Z_MIN).std().to_numpy(), 1.0)
    return (u - mu) / sd


def cascade_events(bars, covered, base, z_thr=Z_CASCADE):
    """-> (events DataFrame [k, d, usd, z], cascade-bar mask of either side)."""
    n = len(covered)
    masks = {}
    zs = {}
    for side in ("long", "short"):
        usd = bars.get((base, side), np.zeros(n))
        z = zscore(usd, covered)
        zs[side] = z
        with np.errstate(invalid="ignore"):
            masks[side] = (z >= z_thr) & (usd >= USD_FLOOR)
    either = masks["long"] | masks["short"]
    rows = []
    for side, d in (("long", 1), ("short", -1)):
        m = masks[side]
        last = -10 ** 9
        for k in np.flatnonzero(m):
            first = k - last > EVENT_GAP
            last = k
            if first and not masks["short" if side == "long" else "long"][k]:
                rows.append({"k": int(k), "d": d, "usd": float(bars[(base, side)][k]), "z": float(zs[side][k])})
    return pd.DataFrame(rows), either, zs


def match_placebo_v0(ev, c, either, covered, sig24):
    """PRE-AMENDMENT design (prereg section C before A4), kept ONLY for the null comparison in
    synth.mechanical_null_study: no cascade within +-EVENT_GAP bars (conditions on the control's FUTURE), controls
    also taken after the event. Not used by the tests."""
    n = len(c)
    with np.errstate(invalid="ignore", divide="ignore"):
        pre = np.log(c / np.concatenate([[np.nan] * 3, c[:-3]]))
    near = pd.Series(either.astype(float)).rolling(2 * EVENT_GAP + 1, center=True, min_periods=1).max().to_numpy() > 0
    cand = np.flatnonzero(covered & ~near & np.isfinite(pre) & np.isfinite(sig24))
    cand = cand[cand < n - max(HORIZONS.values()) - 1]
    out = []
    for k, d in zip(ev["k"].to_numpy(), ev["d"].to_numpy()):
        m_ev = d * pre[k] if k < n else np.nan
        s_ev = sig24[k] if k < n else np.nan
        if not np.isfinite(m_ev) or abs(m_ev) < 1e-6 or not np.isfinite(s_ev) or s_ev <= 0 or len(cand) == 0:
            out.append(np.array([], int))
            continue
        ratio = d * pre[cand] / m_ev
        ok = (ratio >= MATCH_MOVE[0]) & (ratio <= MATCH_MOVE[1]) & \
            (sig24[cand] >= s_ev / MATCH_VOL) & (sig24[cand] <= s_ev * MATCH_VOL) & (np.abs(cand - k) > EVENT_GAP)
        cc = cand[ok]
        if len(cc) > MATCH_N:
            cc = cc[np.argsort(np.abs(d * pre[cc] - m_ev), kind="stable")[:MATCH_N]]
        out.append(cc)
    return out


def control_pool(c, either, covered, sig24):
    """A4: bars that may serve as controls, judged ONLY on information available at their own close:
    covered in bars j-12..j, no cascade bar (either side) in j-12..j, finite 15-min and 5-min moves and sigma."""
    w = EVENT_GAP + 1
    with np.errstate(invalid="ignore", divide="ignore"):
        pre3 = np.log(c / np.concatenate([[np.nan] * 3, c[:-3]]))
        pre1 = np.log(c / np.concatenate([[np.nan], c[:-1]]))
    past_casc = pd.Series(either.astype(float)).rolling(w, min_periods=1).max().to_numpy() > 0
    past_cov = pd.Series(covered.astype(float)).rolling(w, min_periods=w).min().to_numpy() > 0
    ok = past_cov & ~past_casc & np.isfinite(pre3) & np.isfinite(pre1) & np.isfinite(sig24) & (sig24 > 0)
    return np.flatnonzero(ok), pre3, pre1


def match_controls(ev, c, either, covered, sig24):
    """Prereg amendment A4: past-only matched controls. For event k (direction d) a control j satisfies
    j <= k - MATCH_GAP, the pool conditions of control_pool(), d*m3 and d*m1 within MATCH_MOVE of the event's,
    sigma24 within MATCH_VOL. The MATCH_N closest by |m3 - m3_event| (ties: later j) are kept; fewer than
    MATCH_MIN -> no pair. Nothing after bar k is read, so truncating the data after k cannot change the set."""
    pool, pre3, pre1 = control_pool(c, either, covered, sig24)
    out = []
    n = len(c)
    for k, d in zip(ev["k"].to_numpy(), ev["d"].to_numpy()):
        k = int(k)
        m3 = d * pre3[k] if k < n else np.nan
        m1 = d * pre1[k] if k < n else np.nan
        s_ev = sig24[k] if k < n else np.nan
        hi = np.searchsorted(pool, k - MATCH_GAP, side="right")
        if not (np.isfinite(m3) and np.isfinite(m1) and abs(m3) >= 1e-6 and abs(m1) >= 1e-6 and np.isfinite(s_ev)
                and s_ev > 0) or hi == 0:
            out.append(np.array([], int))
            continue
        cand = pool[:hi]
        r3 = d * pre3[cand] / m3
        r1 = d * pre1[cand] / m1
        ok = (r3 >= MATCH_MOVE[0]) & (r3 <= MATCH_MOVE[1]) & (r1 >= MATCH_MOVE[0]) & (r1 <= MATCH_MOVE[1]) & \
            (sig24[cand] >= s_ev / MATCH_VOL) & (sig24[cand] <= s_ev * MATCH_VOL)
        cc = cand[ok]
        if len(cc) > MATCH_N:
            cc = cc[np.lexsort((-cc, np.abs(d * pre3[cc] - m3)))[:MATCH_N]]
        out.append(np.sort(cc) if len(cc) >= MATCH_MIN else np.array([], int))
    return out


def _fwd(c, k, d, hz):
    k = np.asarray(k)
    ok = k + hz < len(c)
    out = np.full(len(k), np.nan)
    with np.errstate(invalid="ignore", divide="ignore"):
        out[ok] = d * np.log(c[k[ok] + hz] / c[k[ok]])
    return out


def cascade_table(bars, covered, px, coins, z_thr=Z_CASCADE, matcher=None):
    """One row per cascade event with its outcomes and the outcomes of its matched control bars (A4 by default)."""
    matcher = matcher or match_controls
    rows = []
    for base in coins:
        if base not in px or ((base, "long") not in bars and (base, "short") not in bars):
            continue
        idx, _o, _h, _l, c = C.price_arrays(px[base])
        ev, either, _zs = cascade_events(bars, covered, base, z_thr)
        if len(ev) == 0:
            continue
        r5 = np.diff(np.log(c), prepend=np.nan)
        sig24 = pd.Series(r5).rolling(288, min_periods=144).std().to_numpy()
        matches = matcher(ev, c, either, covered, sig24)
        for (k, d, usd, z), mm in zip(ev[["k", "d", "usd", "z"]].itertuples(index=False), matches):
            row = {"base": base, "k": int(k), "t": idx[int(k)] + C.BAR, "d": int(d), "usd": usd, "z": z, "n_match": len(mm),
                   "controls": [int(x) for x in mm]}
            for name, hz in HORIZONS.items():
                y = _fwd(c, np.array([int(k)]), d, hz)[0]
                row[name] = y
                yp = _fwd(c, mm, d, hz) if len(mm) else np.array([])
                row[name + "_plac"] = float(np.nanmean(yp)) if np.isfinite(yp).any() else np.nan
                row[name + "_set"] = [y] + [float(v) for v in yp]
            rows.append(row)
    return pd.DataFrame(rows)


def _perm_p_sets(sets, obs, seed=C.SEED, n=C.N_PLACEBO):
    """PRE-A9 placebo (within each matched set the 'event' label is assigned at random). Kept ONLY for comparison in
    the null studies: it treats the sets as independent although controls are shared and events cluster in time, so it
    is anticonservative (verifier 2026-12-07). Not a decision input since amendment A9."""
    sets = [np.array(s, float) for s in sets if len(s) >= 2 and np.isfinite(s).all()]
    if len(sets) < 5 or not np.isfinite(obs):
        return float("nan")
    rng = np.random.default_rng(seed)
    draws = np.empty(n)
    tot = np.array([s.sum() for s in sets])
    m = np.array([len(s) for s in sets])
    for i in range(n):
        pick = np.array([s[rng.integers(len(s))] for s in sets])
        draws[i] = np.mean(pick - (tot - pick) / (m - 1))
    return C.placebo_p(obs, draws)


# ------------------------------------------------------------------ amendment A9: liquidation-shuffle placebo (L1/L2)
# Null: the USD liquidated in a bar carries no information about later returns beyond the bar's own move and the week
# it happened in. Placebo world: within each coin, the (long USD, short USD) pair of every covered bar is swapped at
# random with another covered bar of the SAME ISO week and the SAME bin of its own move x = ln(C[k]/C[k-1]) / sigma
# (sigma = std of the 288 previous 5m log returns). Everything downstream - z-scores, cascade events, the cascade-free
# control pool, past-only controls (A4), outcomes, the CONF split - is recomputed exactly as for the real data. The
# placebo statistic is the day-clustered t of delta on CONF; p is equal-tailed, so a bias of the placebo world in
# either direction is part of the null (amendment A9 replaces the asymmetric reading of A8).
SHUFFLE_EDGES = np.array([-6.0, -4.0, -3.0, -2.0, -1.0, 1.0, 2.0, 3.0, 4.0, 6.0])
N_SHUFFLE = 1000


def move_strata(c, grid, covered):
    """A9: stratum id per bar = ISO week x bin of the bar's own move in trailing-sigma units; -1 = never moved
    (uncovered bar or no sigma yet)."""
    with np.errstate(invalid="ignore", divide="ignore"):
        r = np.diff(np.log(c), prepend=np.nan)
        s = pd.Series(r).shift(1).rolling(288, min_periods=144).std().to_numpy()
        x = r / s
    ok = np.asarray(covered, bool) & np.isfinite(x) & (s > 0)
    st = C._week_id(grid).astype(np.int64) * 16 + np.digitize(np.where(ok, x, 0.0), SHUFFLE_EDGES)
    return np.where(ok, st, -1)


class _ShuffleCoin:
    """Fixed (price-only) parts of the L pipeline for one coin, so that a placebo draw only redoes what depends on
    the liquidations: z-scores (only where USD >= the floor can make a cascade bar), cascade events, the cascade-free
    control pool and the choice among the price-matched candidates (cached per event bar and direction). With the
    identity permutation it reproduces cascade_table + cascade_test exactly (test_analysis.test_a9)."""

    def __init__(self, base, bars, covered, frame, z_thrs, conf_start):
        idx, _o, _h, _l, c = C.price_arrays(frame)
        n = len(c)
        self.base, self.n, self.z_thrs = base, n, tuple(z_thrs)
        self.cov = np.asarray(covered, bool)
        self.covf = self.cov.astype(float)
        self.long = np.asarray(bars.get((base, "long"), np.zeros(n)), float)
        self.short = np.asarray(bars.get((base, "short"), np.zeros(n)), float)
        r5 = np.diff(np.log(c), prepend=np.nan)
        self.sig24 = pd.Series(r5).rolling(288, min_periods=144).std().to_numpy()
        w = EVENT_GAP + 1
        with np.errstate(invalid="ignore", divide="ignore"):
            self.pre3 = np.log(c / np.concatenate([[np.nan] * 3, c[:-3]]))
            self.pre1 = np.log(c / np.concatenate([[np.nan], c[:-1]]))
            self.fwd = {h: np.log(np.concatenate([c[h:], [np.nan] * h]) / c) for h in sorted(set(HORIZONS.values()))}
        past_cov = pd.Series(self.covf).rolling(w, min_periods=w).min().to_numpy() > 0
        ok = past_cov & np.isfinite(self.pre3) & np.isfinite(self.pre1) & np.isfinite(self.sig24) & (self.sig24 > 0)
        self.base_pool = np.flatnonzero(ok)
        k = np.arange(n)
        self.lo = np.maximum(k - Z_WIN, 0)                    # z window: bars k-2016 .. k-1 (zscore() uses shift(1))
        pc = np.concatenate([[0.0], np.cumsum(self.covf)])
        self.cnt = pc[k] - pc[self.lo]
        self.zok = self.cov & (self.cnt >= Z_MIN)
        self.day = C.ns(pd.DatetimeIndex(idx + C.BAR).floor("1D"))
        self.conf = np.asarray(idx + C.BAR >= conf_start)
        self.strata = move_strata(c, idx, self.cov)
        valid = np.flatnonzero(self.strata >= 0)
        o = np.argsort(self.strata[valid], kind="stable")
        self.order0 = valid[o]
        _u, rank = np.unique(self.strata[self.order0], return_inverse=True)
        self.skey = rank.astype(float)                       # non-decreasing group number along order0
        self.cache = {}

    def candidates(self, k, d):
        """Price-matched past controls of event (k, d) in match_controls order, before the cascade-free filter."""
        key = (k, d)
        got = self.cache.get(key)
        if got is not None:
            return got
        m3, m1, s_ev = d * self.pre3[k], d * self.pre1[k], self.sig24[k]
        out = np.array([], np.int64)
        if np.isfinite(m3) and np.isfinite(m1) and abs(m3) >= 1e-6 and abs(m1) >= 1e-6 and np.isfinite(s_ev) and s_ev > 0:
            cand = self.base_pool[:np.searchsorted(self.base_pool, k - MATCH_GAP, side="right")]
            if len(cand):
                with np.errstate(invalid="ignore", divide="ignore"):
                    r3 = d * self.pre3[cand] / m3
                    r1 = d * self.pre1[cand] / m1
                ok = (r3 >= MATCH_MOVE[0]) & (r3 <= MATCH_MOVE[1]) & (r1 >= MATCH_MOVE[0]) & (r1 <= MATCH_MOVE[1]) & \
                    (self.sig24[cand] >= s_ev / MATCH_VOL) & (self.sig24[cand] <= s_ev * MATCH_VOL)
                cc = cand[ok]
                out = cc[np.lexsort((-cc, np.abs(d * self.pre3[cc] - m3)))].astype(np.int64)
        self.cache[key] = out
        return out

    def permutation(self, rng):
        """Bar index permutation: covered bars swapped at random within their stratum, the rest fixed."""
        perm = np.arange(self.n)
        perm[self.order0] = self.order0[np.argsort(self.skey + rng.random(len(self.skey)))]
        return perm

    def _cascade_bars(self, u):
        """{z_thr: sorted cascade-bar indices} for one side's USD series (zscore() + floor, computed only where
        USD >= USD_FLOOR)."""
        v = u * self.covf
        p1 = np.concatenate([[0.0], np.cumsum(v)])
        p2 = np.concatenate([[0.0], np.cumsum(v * v)])
        big = np.flatnonzero(self.zok & (u >= USD_FLOOR))
        if not len(big):
            return {thr: big for thr in self.z_thrs}
        lo, cnt = self.lo[big], self.cnt[big]
        s1, s2 = p1[big] - p1[lo], p2[big] - p2[lo]
        mu = s1 / cnt
        sd = np.maximum(np.sqrt(np.maximum((s2 - cnt * mu * mu) / (cnt - 1), 0.0)), 1.0)
        z = (u[big] - mu) / sd
        return {thr: big[z >= thr] for thr in self.z_thrs}

    def deltas(self, perm):
        """For one permutation: {(z_thr, h): (delta array, day ids)} of the CONF events with a pair."""
        L_, S_ = (self.long, self.short) if perm is None else (self.long[perm], self.short[perm])
        cl, cs_ = self._cascade_bars(L_), self._cascade_bars(S_)
        out = {}
        for thr in self.z_thrs:
            either = np.zeros(self.n + 1, np.int64)
            either[cl[thr] + 1] = 1
            either[cs_[thr] + 1] = 1
            cum = np.cumsum(either)                                  # cum[j + 1] = cascade bars in 0..j
            ks_all, ds_all = [], []
            for mine, other, d in ((cl[thr], cs_[thr], 1), (cs_[thr], cl[thr], -1)):
                if len(mine):
                    first = np.diff(np.concatenate([[-10 ** 9], mine])) > EVENT_GAP
                    ev = mine[first & ~np.isin(mine, other)]
                    ev = ev[self.conf[ev]]
                    ks_all.append(ev)
                    ds_all.append(np.full(len(ev), d))
            ks = np.concatenate(ks_all) if ks_all else np.array([], np.int64)
            ds = np.concatenate(ds_all) if ds_all else np.array([], np.int64)
            lists = [self.candidates(int(k), int(d)) for k, d in zip(ks, ds)]
            lens = np.array([len(x) for x in lists], np.int64)
            if not len(ks) or not lens.sum():
                for h in self.fwd:
                    out[(thr, h)] = (np.array([]), np.array([], np.int64))
                continue
            allc = np.concatenate(lists)
            seg = np.repeat(np.arange(len(ks)), lens)
            free = (cum[allc + 1] - cum[np.maximum(allc - EVENT_GAP, 0)]) == 0      # no cascade bar in j-12 .. j
            cf = np.cumsum(free)
            start = np.concatenate([[0], np.cumsum(lens)[:-1]])
            before = np.where(start > 0, cf[np.maximum(start - 1, 0)], 0)
            rank = cf - before[seg]
            keep = free & (rank <= MATCH_N)
            nsel = np.bincount(seg[keep], minlength=len(ks))
            pair = nsel >= MATCH_MIN
            for h, f in self.fwd.items():
                vals = f[allc[keep]]
                fin = np.isfinite(vals)
                sm = np.bincount(seg[keep], weights=np.where(fin, vals, 0.0), minlength=len(ks))
                nf = np.bincount(seg[keep], weights=fin.astype(float), minlength=len(ks))
                with np.errstate(invalid="ignore", divide="ignore"):
                    dl = ds * (f[ks] - sm / nf)
                dl = np.where(pair & (nf > 0), dl, np.nan)
                out[(thr, h)] = (dl[pair], self.day[ks[pair]])
        return out


def _t_day(x, day):
    """Day-clustered t of the mean (same formula as common.mean_stats); NaN when < 3 values or < 2 days."""
    ok = np.isfinite(x)
    x, day = x[ok], day[ok]
    n = len(x)
    if n < 3:
        return float("nan")
    m = x.mean()
    _u, inv = np.unique(day, return_inverse=True)
    g = int(inv.max()) + 1
    if g < 2:
        return float("nan")
    e = np.bincount(inv, weights=x - m, minlength=g)
    se = math.sqrt((e ** 2).sum() * g / (g - 1)) / n
    return float(m / se) if se > 0 else float("nan")


def shuffle_placebo(bars, covered, px, coins, conf_start, z_thrs=(Z_CASCADE,), n_draws=N_SHUFFLE, seed=C.SEED,
                    identity=False):
    """A9 placebo distribution: {(z_thr, horizon_bars): array of day-clustered t of delta on CONF, one per draw}.
    identity=True runs one draw without shuffling (tests: must reproduce cascade_table + cascade_test)."""
    coins = [b for b in coins if b in px and ((b, "long") in bars or (b, "short") in bars)]
    eng = [_ShuffleCoin(b, bars, covered, px[b], z_thrs, conf_start) for b in coins]
    keys = [(thr, h) for thr in z_thrs for h in sorted(set(HORIZONS.values()))]
    out = {k: [] for k in keys}
    if not eng:
        return {k: np.array([]) for k in keys}
    rng = np.random.default_rng(seed)
    for _i in range(1 if identity else n_draws):
        acc = {k: ([], []) for k in keys}
        for e in eng:
            for k, (dl, dy) in e.deltas(None if identity else e.permutation(rng)).items():
                acc[k][0].append(dl)
                acc[k][1].append(dy)
        for k in keys:
            out[k].append(_t_day(np.concatenate(acc[k][0]), np.concatenate(acc[k][1])))
    return {k: np.array(v, float) for k, v in out.items()}


def shuffle_p(obs, draws):
    """Equal-tailed placebo p: 2 x the smaller tail share, (1 + count) / (1 + draws), capped at 1."""
    draws = np.asarray(draws, float)
    draws = draws[np.isfinite(draws)]
    if not np.isfinite(obs) or len(draws) < 50:
        return float("nan")
    hi, lo = (draws >= obs).sum(), (draws <= obs).sum()
    return float(min(1.0, 2 * (1 + min(hi, lo)) / (1 + len(draws))))


def cascade_test(tid, label, tab, col, t0, t1, coverage_share, days, primary=True, placebo=None):
    """L1/L2 (and secondary variants): delta = event outcome - mean outcome of its past-only controls (A4).
    The minimum counts only events WITH a pair (>= MATCH_MIN controls) and a complete outcome.
    placebo: draws of the A9 liquidation-shuffle placebo (day-clustered t of delta on CONF, see shuffle_placebo) or
    None (exploratory pass: not computed, p = NaN, no verdict can pass)."""
    res = {"id": tid, "label": label, "primary": primary, "unit": "ret", "family": "liq"}
    if tab is None or len(tab) == 0:
        res.update(verdict="INSUFFICIENT", n=0, full={}, exp={}, conf={},
                   why="insufficient data: no cascade events (z-score needs >= 2 days of covered history)")
        return res
    hz = HORIZONS[col]
    part = C.part_of(tab["t"], t0, t1, pd.Timedelta(seconds=hz * C.BAR_S))
    y = tab[col].to_numpy(float)
    delta = y - tab[col + "_plac"].to_numpy(float)
    paired = np.isfinite(delta)
    stats = {}
    for name, m in (("full", np.ones(len(tab), bool)), ("exp", part == "EXP"), ("conf", part == "CONF")):
        st = C.mean_stats(delta[m], tab["t"][m])
        st["p"], st["p_floor"] = float("nan"), float("nan")
        if name == "conf" and placebo is not None:                   # A9: replaces the within-set permutation
            st["p"] = shuffle_p(st["t_day"], placebo)
            st["p_floor"] = 2.0 / (1 + int(np.isfinite(np.asarray(placebo, float)).sum()))
            st["placebo_t_mean"] = float(np.nanmean(placebo)) if len(placebo) else float("nan")
        st["n_events"] = int((m & paired).sum())
        st["n_events_all"] = int(m.sum())
        st["raw"] = C.mean_stats(y[m], tab["t"][m])
        stats[name] = st
    done = np.isfinite(y)
    matched = float(paired[done].mean()) if done.any() else 0.0
    conf_days = pd.DatetimeIndex(tab["t"][(part == "CONF") & paired]).floor("1D").nunique()
    n_exp, n_conf = stats["exp"]["n_events"], stats["conf"]["n_events"]
    rate = paired.sum() / max(days, 1e-9)
    lack = max((MIN_EV["exp"] - n_exp) / 0.6, (MIN_EV["conf"] - n_conf) / 0.4, 0)
    min_ok = lack <= 0 and conf_days >= MIN_EV["conf_days"] and coverage_share >= MIN_EV["coverage"] \
        and matched >= MIN_EV["matched"]
    need = None
    if not min_ok:
        if coverage_share < MIN_EV["coverage"]:
            need = f"insufficient data: logger covered {100 * coverage_share:.0f}% of the period, need 70% - fix the gaps"
        elif matched < MIN_EV["matched"]:
            need = (f"insufficient data: past-only controls found for {100 * matched:.0f}% of events, need 50% "
                    "- big moves without liquidations are too rare in this sample (amendment A4)")
        else:
            nd = lack / rate if (rate > 0 and lack > 0) else (MIN_EV["conf_days"] - conf_days) / 0.4
            need = C.need_days_msg(nd, f"cascade events with a pair {int(paired.sum())} of {len(tab)} (EXP {n_exp}, "
                                   f"CONF {n_conf}), need {MIN_EV['exp']} / {MIN_EV['conf']}; CONF days {conf_days}, "
                                   f"need {MIN_EV['conf_days']}")
    econ = np.isfinite(stats["conf"].get("est", np.nan)) and abs(stats["conf"]["est"]) >= ECON
    res["verdict"], res["why"] = C.verdict(stats["full"], stats["exp"], stats["conf"], min_ok, econ, need)
    if res["verdict"] in ("CONFIRMED_STAT", "CANDIDATE"):
        # amendment A9 (replaces the delta < 0 rule of A8, both signs alike): the effect passed the liquidation-shuffle
        # placebo, i.e. it is not explained by the bar's own move within its week; other features of the price path
        # (breaks of the 24h low/high, the 1h move, leverage build-up) are not controlled
        res["why"] += "; A9: beyond the bar's own move (shuffle placebo); other price-path features not controlled"
        res["attribution"] = "liquidations beyond the own-bar move, or other price-path features"
    res.update(full=stats["full"], exp=stats["exp"], conf=stats["conf"], n=int(paired.sum()), n_events_all=len(tab),
               matched_share=matched, mde=C.mde(stats["conf"].get("n_days", 0), stats["conf"].get("sd", float("nan"))))
    return res


# ------------------------------------------------------------------ entry point

def evaluate(folder, prices, coins=None, secondary=True, allow_network=True, cutoff=None, start=None, placebo=True,
             n_shuffle=N_SHUFFLE):
    """cutoff: use only rows received before it (confirmatory look, amendment A7); start: split / events from this
    time on (replication window), earlier rows still feed the trailing z-scores and the control pool.
    placebo: compute the A9 liquidation-shuffle placebo (n_shuffle draws, ~10-40 s per bar set) for every L test whose
    minimum is met; the daily exploratory pass sets False (its numbers are not verdicts and p is not printed)."""
    coins = list(coins or C.PRIMARY_COINS)
    prim = [("L1", "Liquidation cascade -> 1h signed return (>0 reversal) vs past-only same-move bars, BTC+ETH+SOL"),
            ("L2", "Liquidation cascade -> 4h signed return (>0 reversal) vs past-only same-move bars, BTC+ETH+SOL")]
    out = {"inventory": {}, "tests": [], "secondary": [], "desc": {}, "warnings": [], "tables": {}}

    def fail(msg):
        out["tests"] = [{"id": i, "label": lb, "primary": True, "family": "liq", "verdict": "INSUFFICIENT", "why": msg,
                         "n": 0, "full": {}, "exp": {}, "conf": {}} for i, lb in prim]
        return out
    stats = {}
    df = read_rows(folder, stats)
    inv = {"files": stats.get("files", 0), "bad_lines": stats.get("bad_lines", 0),
           "file_errors": stats.get("file_errors", 0) + stats.get("bad_files", 0),
           "bytes": C.folder_bytes(folder) if os.path.isdir(folder) else 0, "n": int(len(df))}
    out["inventory"] = inv
    if len(df) and cutoff is not None:
        df = df[df["t"] < pd.Timestamp(cutoff)].reset_index(drop=True)
        inv["n"] = int(len(df))
    if len(df) == 0:
        return fail("insufficient data: folder state/liq is missing or has no rows")
    if inv["bad_lines"]:
        out["warnings"].append(f"liq: {inv['bad_lines']} unreadable lines skipped")
    df, notes = normalize(df, folder, allow_network)
    out["desc"]["notes"] = notes
    inv["lag"] = lag_report(df)
    usable = usable_mask(df)
    late = late_mask(df)
    inv["late_rows"] = int(late.sum())
    inv["late_usd_share"] = {e: r["late_usd_share"] for e, r in inv["lag"].items() if r.get("late_usd_share") is not None}
    inv["untimed_rows"] = int(untimed_mask(df).sum())
    inv.update(rows_by_exchange={str(k): int(v) for k, v in df.groupby("exchange", observed=True).size().items()},
               rows_v1=int((df["file_v"] == 1).sum()), rows_v2=int((df["file_v"] == 2).sum()),
               usd_missing_rows=int(df["usd"].isna().sum()))
    if late.any():
        notes.append(f"late publications excluded (A3): {int(late.sum())} rows received > {LATE_S:.0f} s after their "
                     f"exchange time; share of USD by exchange {inv['late_usd_share']}")
    if inv["untimed_rows"]:
        out["warnings"].append(f"liq: {inv['untimed_rows']} OKX rows have no exchange time (v1 files) - not used by the "
                               "tests (A3: up to 70% of OKX USD is published hours late and cannot be told apart); "
                               "see the sensitivity line")
    if not usable.any():
        return fail("insufficient data: no liquidation rows with a reliable time (late publications and OKX rows "
                    "without exchange time are not used, amendment A3)")
    tu = df["t"][usable]
    t0_all, t1 = tu.iloc[0], tu.iloc[-1]
    t0 = max(t0_all, pd.Timestamp(start)) if start is not None else t0_all
    days = max((t1 - t0) / pd.Timedelta(days=1), 0.0)
    inv.update(t0=t0_all, first=t0_all, last=t1, days=round(days, 2),
               max_gap_h=round(float(tu.diff().max() / pd.Timedelta(hours=1)), 2) if len(tu) > 1 else 0.0)
    px = {c: prices.get(c, t0_all - pd.Timedelta(days=2), t1 + pd.Timedelta(hours=5)) for c in coins}
    px = {c: p for c, p in px.items() if len(p) >= 300}
    if not any(c in px for c in C.PRIMARY_COINS):
        out["warnings"].append("liq: prices unavailable - tests skipped")
        out["technical_fail"] = "no prices"
        return fail("insufficient data: no prices for BTC/ETH/SOL over the logger period")
    # side sanity check per exchange and file version; pre-registered auto-flip
    chk = side_check(df, px)
    out["desc"]["side_check"] = {k: (round(v[0], 3), v[1]) for k, v in chk.items()}
    for key, (share, n) in chk.items():
        ex, fv = key.split("/v")
        if n >= 200 and share <= 0.35:
            flip_sides(df, ((df["exchange"] == ex) & (df["file_v"] == int(fv))).to_numpy())
            out["warnings"].append(f"liq: sides of {key} agree with price moves in only {100 * share:.0f}% of USD "
                                   f"({n} rows) - FLIPPED (pre-registered rule); report this to the researchers")
        elif n >= 200 and share < 0.65:
            out["warnings"].append(f"liq: sides of {key} agree with price moves in {100 * share:.0f}% of USD ({n} rows) "
                                   "- ambiguous, not flipped")
    ref = px[next(c for c in C.PRIMARY_COINS if c in px)]
    grid = ref.index
    bars, covered, cover = build_bars(df, grid, folder, coins=set(px.keys()))
    in_span = np.asarray((grid >= t0_all.floor("5min")) & (grid <= t1))
    in_split = np.asarray((grid >= t0.floor("5min")) & (grid <= t1))
    cov_share = float(covered[in_split].mean()) if in_split.any() else 0.0
    inv["coverage"] = round(cov_share, 3)
    inv["coverage_by_exchange"] = {k: round(float(v[in_split].mean()), 3) if in_split.any() else 0.0
                                   for k, v in cover.items()}
    covered = covered & in_span
    inv["usd_by_exchange"] = {str(k): float(v) for k, v in df.groupby("exchange", observed=True)["usd"].sum().items()}
    for ex in ("okx", "bybit", "binance"):
        if ex not in inv["rows_by_exchange"]:
            out["warnings"].append(f"liq: no rows from {ex} at all - that stream never delivered data on the server")
    # every coin must share the reference grid
    px = {c: p.reindex(grid) for c, p in px.items()}
    prim_coins = [c for c in C.PRIMARY_COINS if c in px]

    def window(tab):
        if start is None or tab is None or len(tab) == 0:
            return tab
        return tab[(tab["t"] - C.BAR) >= pd.Timestamp(start)].reset_index(drop=True)
    tab = window(cascade_table(bars, covered, px, prim_coins))
    out["tables"]["cascades"] = tab
    conf_start = C.split_bounds(t0, t1)[1]
    tab4 = window(cascade_table(bars, covered, px, prim_coins, z_thr=4.0)) if secondary else None

    def with_placebo(specs, bars_, cov_, coins_):
        """specs: [(tid, label, table, col, z_thr, primary)] sharing one bar set. The shuffle placebo (A9) is computed
        once for all of them, and only if a minimum is met somewhere (otherwise every verdict is INSUFFICIENT)."""
        res = [cascade_test(tid, lb, tb, col, t0, t1, cov_share, days, primary=pr) for tid, lb, tb, col, _z, pr in specs]
        if not placebo or all(r["verdict"] == "INSUFFICIENT" for r in res):
            return res
        draws = shuffle_placebo(bars_, cov_, px, coins_, conf_start, z_thrs=sorted({sp[4] for sp in specs}),
                                n_draws=n_shuffle)
        return [cascade_test(tid, lb, tb, col, t0, t1, cov_share, days, primary=pr, placebo=draws[(z, HORIZONS[col])])
                for tid, lb, tb, col, z, pr in specs]
    specs = [("L1", prim[0][1], tab, "y1h", Z_CASCADE, True), ("L2", prim[1][1], tab, "y4h", Z_CASCADE, True)]
    if secondary:
        specs += [("l.cascade.majors.15m", "cascade -> 15m vs past-only same-move bars, BTC+ETH+SOL", tab, "y15m",
                   Z_CASCADE, False)]
        specs += [(f"l.cascade.majors.z4.{col[1:]}", f"cascade z>=4 -> {col[1:]} vs past-only bars", tab4, col, 4.0, False)
                  for col in ("y1h", "y4h")]
    done = with_placebo(specs, bars, covered, prim_coins)
    out["tests"] = done[:2]
    sec = done[2:]
    d = out["desc"]
    d["cascades"] = int(len(tab))
    # A3 sensitivity: everything by receive time (late and untimed rows included), no verdict
    if (late | untimed_mask(df)).any():
        ba, ca, _ = build_bars(df, grid, folder, coins=set(prim_coins), all_rows=True)
        tab_all = window(cascade_table(ba, ca & in_span, px, prim_coins))
    else:
        tab_all = tab
    sens = {}
    for tid, col in (("L1", "y1h"), ("L2", "y4h")):
        r = cascade_test(tid, "", tab_all, col, t0, t1, 1.0, days)
        sens[tid] = {"est": (r.get("full") or {}).get("est"), "t_day": (r.get("full") or {}).get("t_day"),
                     "n": r.get("n", 0), "cascades": int(len(tab_all)) if tab_all is not None else 0}
    d["sensitivity_all_rows"] = sens
    if len(tab):
        d["cascades_by"] = {f"{b}/{'long' if dd == 1 else 'short'}": int(n) for (b, dd), n in tab.groupby(["base", "d"]).size().items()}
        d["matched_share"] = float((tab["n_match"] >= MATCH_MIN).mean())
        for side, dd in (("long", 1), ("short", -1)):
            sub = tab[tab["d"] == dd]
            for col in HORIZONS:
                d[f"raw_{side}_{col}"] = C.mean_stats(sub[col], sub["t"])
    if secondary:
        others = [c for c in px if c not in C.PRIMARY_COINS]
        if others:
            tabo = window(cascade_table(bars, covered, px, others))
            sec += with_placebo([(f"l.cascade.alts.{col[1:]}", f"cascade -> {col[1:]} vs past-only bars, other coins",
                                  tabo, col, Z_CASCADE, False) for col in ("y1h", "y4h")], bars, covered, others)
        if len(inv["rows_by_exchange"]) > 1 and "okx" in inv["rows_by_exchange"]:
            bo, co, _ = build_bars(df, grid, folder, only="okx", coins=set(px.keys()))
            tabx = window(cascade_table(bo, co & in_span, px, prim_coins))
            sec += with_placebo([(f"l.cascade.okx.{col[1:]}", f"OKX-only cascade -> {col[1:]} vs past-only bars", tabx,
                                  col, Z_CASCADE, False) for col in ("y1h", "y4h")], bo, co & in_span, prim_coins)
        out["secondary"] = sec
    return out
