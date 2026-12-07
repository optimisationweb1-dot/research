"""Liquidations logger evaluation - section C of trading/research/loggers_prereg.md.

Reads live/state/liq/liq_*.csv[.gz] (v1: 7 columns, v2: 10 columns; any extra columns are ignored, ragged or
half-written lines are skipped), meta/heartbeat_*.csv and meta/okx_instruments.json.
Tests: L1/L2 - after a liquidation cascade, does price reverse or continue over 1h / 4h compared with
matched-volatility bars without a cascade.
"""
import csv
import json
import os
import re

import numpy as np
import pandas as pd

from . import common as C

Z_CASCADE, USD_FLOOR, EVENT_GAP = 3.0, 50_000.0, 12
Z_WIN, Z_MIN = 2016, 576
HORIZONS = {"y15m": 3, "y1h": 12, "y4h": 48}
MATCH_MOVE = (0.75, 1.25)
MATCH_VOL = 1.5
MATCH_N = 5
MIN_EV = {"exp": 60, "conf": 40, "conf_days": 15, "coverage": 0.70, "matched": 0.50}
ECON = 0.0020
ALIVE_WINDOW_S = 1800
# Review amendment (2026-12-07, before any real data was evaluated): a row whose exchange time (event_ts, v2
# files only) is more than LATE_S older than its receive time is a late PUBLICATION of an old liquidation
# (OKX: ~40% of rows, median delay ~15 h in the 2026-12-07 samples). It is not a liquidation of the bar it
# was received in, so it is kept in the inventory but excluded from cascade bars and from the side check.
# 120 s is the value the whale monitor uses (WHALES_LIQ_MAX_LAG_SEC). v1 files have no event_ts: their OKX
# rows cannot be filtered and a warning is printed instead.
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


def build_bars(df, grid, folder, only=None, coins=None):
    """USD liquidated per (base, side) on the 5m grid + coverage mask + per-exchange alive masks.
    only: use the rows of one exchange; coins: build bars only for these base coins. Works on arrays
    (no DataFrame copies), so it scales to millions of rows."""
    g = C.ns(grid)
    n = len(grid)
    k = np.searchsorted(g, C.ns(df["t"]), side="right") - 1
    ok = (k >= 0) & (k < n)
    ex_c = df["exchange"].cat.codes.to_numpy()
    ex_names = [str(x) for x in df["exchange"].cat.categories]
    hb = heartbeat_alive(folder, grid)
    alive_any = np.zeros(n, bool)
    cover = {}                                  # exchange -> alive mask over the grid
    w = ALIVE_WINDOW_S // C.BAR_S
    for i, ex in enumerate(ex_names):
        if only is not None and ex != only:
            continue
        m = ok & (ex_c == i)
        if not m.any():
            continue
        has = np.zeros(n, bool)
        has[np.unique(k[m])] = True
        near = pd.Series(has.astype(float)).rolling(2 * w + 1, center=True, min_periods=1).max().to_numpy() > 0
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
    use = ok & np.isfinite(usd) & ~late_mask(df)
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


def match_placebo(ev, c, either, covered, sig24):
    """For each event: up to MATCH_N bars of the same coin with a similar pre-move and volatility, no cascade
    within +-EVENT_GAP bars, at least EVENT_GAP bars away from the event."""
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


def _fwd(c, k, d, hz):
    k = np.asarray(k)
    ok = k + hz < len(c)
    out = np.full(len(k), np.nan)
    with np.errstate(invalid="ignore", divide="ignore"):
        out[ok] = d * np.log(c[k[ok] + hz] / c[k[ok]])
    return out


def cascade_table(bars, covered, px, coins, z_thr=Z_CASCADE):
    """One row per cascade event with its outcomes and the outcomes of its matched placebo bars."""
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
        matches = match_placebo(ev, c, either, covered, sig24)
        for (k, d, usd, z), mm in zip(ev[["k", "d", "usd", "z"]].itertuples(index=False), matches):
            row = {"base": base, "k": int(k), "t": idx[int(k)] + C.BAR, "d": int(d), "usd": usd, "z": z, "n_match": len(mm)}
            for name, hz in HORIZONS.items():
                y = _fwd(c, np.array([int(k)]), d, hz)[0]
                row[name] = y
                yp = _fwd(c, mm, d, hz) if len(mm) else np.array([])
                row[name + "_plac"] = float(np.nanmean(yp)) if np.isfinite(yp).any() else np.nan
                row[name + "_set"] = [y] + [float(v) for v in yp]
            rows.append(row)
    return pd.DataFrame(rows)


def _perm_p_sets(sets, obs, seed=C.SEED, n=C.N_PLACEBO):
    """Within each matched set (event first, then its placebo bars) the 'event' label is assigned at random."""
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


def cascade_test(tid, label, tab, col, t0, t1, coverage_share, days, primary=True):
    res = {"id": tid, "label": label, "primary": primary, "unit": "ret", "family": "liq"}
    if tab is None or len(tab) == 0:
        res.update(verdict="INSUFFICIENT", n=0, full={}, exp={}, conf={},
                   why="insufficient data: no cascade events (z-score needs >= 2 days of covered history)")
        return res
    hz = HORIZONS[col]
    part = C.part_of(tab["t"], t0, t1, pd.Timedelta(seconds=hz * C.BAR_S))
    delta = (tab[col] - tab[col + "_plac"]).to_numpy(float)
    stats = {}
    for name, m in (("full", np.ones(len(tab), bool)), ("exp", part == "EXP"), ("conf", part == "CONF")):
        st = C.mean_stats(delta[m], tab["t"][m])
        st["p"] = _perm_p_sets(list(tab.loc[m & np.isfinite(delta), col + "_set"]), st["est"])
        st["n_events"] = int(m.sum())
        st["raw"] = C.mean_stats(tab[col].to_numpy(float)[m], tab["t"][m])
        stats[name] = st
    matched = float(np.isfinite(delta).mean())
    conf_days = pd.DatetimeIndex(tab["t"][part == "CONF"]).floor("1D").nunique()
    n_exp, n_conf = stats["exp"]["n_events"], stats["conf"]["n_events"]
    rate = len(tab) / max(days, 1e-9)
    lack = max((MIN_EV["exp"] - n_exp) / 0.6, (MIN_EV["conf"] - n_conf) / 0.4, 0)
    min_ok = lack <= 0 and conf_days >= MIN_EV["conf_days"] and coverage_share >= MIN_EV["coverage"] \
        and matched >= MIN_EV["matched"]
    need = None
    if not min_ok:
        if lack > 0 or conf_days < MIN_EV["conf_days"]:
            nd = lack / rate if (rate > 0 and lack > 0) else (MIN_EV["conf_days"] - conf_days) / 0.4
            need = C.need_days_msg(nd, f"cascade events {len(tab)} (EXP {n_exp}, CONF {n_conf}), need "
                                   f"{MIN_EV['exp']} / {MIN_EV['conf']}; CONF days {conf_days}, need {MIN_EV['conf_days']}")
        elif coverage_share < MIN_EV["coverage"]:
            need = f"insufficient data: logger covered {100 * coverage_share:.0f}% of the period, need 70% - fix the gaps"
        else:
            need = (f"insufficient data: matched-volatility placebo found for {100 * matched:.0f}% of events, need 50% "
                    "- big moves without liquidations are too rare in this sample")
    econ = np.isfinite(stats["conf"].get("est", np.nan)) and abs(stats["conf"]["est"]) >= ECON
    res["verdict"], res["why"] = C.verdict(stats["full"], stats["exp"], stats["conf"], min_ok, econ, need)
    res.update(full=stats["full"], exp=stats["exp"], conf=stats["conf"], n=len(tab), matched_share=matched,
               mde=C.mde(stats["conf"].get("n_days", 0), stats["conf"].get("sd", float("nan"))))
    return res


# ------------------------------------------------------------------ entry point

def evaluate(folder, prices, coins=None, secondary=True, allow_network=True):
    coins = list(coins or C.PRIMARY_COINS)
    prim = [("L1", "Liquidation cascade -> 1h signed return (>0 reversal) vs matched-volatility bars, BTC+ETH+SOL"),
            ("L2", "Liquidation cascade -> 4h signed return (>0 reversal) vs matched-volatility bars, BTC+ETH+SOL")]
    out = {"inventory": {}, "tests": [], "secondary": [], "desc": {}, "warnings": []}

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
    if len(df) == 0:
        return fail("insufficient data: folder state/liq is missing or has no rows")
    if inv["bad_lines"]:
        out["warnings"].append(f"liq: {inv['bad_lines']} unreadable lines skipped")
    df, notes = normalize(df, folder, allow_network)
    out["desc"]["notes"] = notes
    t0, t1 = df["t"].iloc[0], df["t"].iloc[-1]
    days = (t1 - t0) / pd.Timedelta(days=1)
    inv.update(first=t0, last=t1, days=round(days, 2),
               rows_by_exchange={str(k): int(v) for k, v in df.groupby("exchange", observed=True).size().items()},
               rows_v1=int((df["file_v"] == 1).sum()), rows_v2=int((df["file_v"] == 2).sum()),
               max_gap_h=round(float(df["t"].diff().max() / pd.Timedelta(hours=1)), 2) if len(df) > 1 else 0.0)
    late = late_mask(df)
    if late.any():
        tot = df.groupby("exchange", observed=True)["usd"].sum()
        lat = df[late].groupby("exchange", observed=True)["usd"].sum()
        inv["late_rows"] = int(late.sum())
        inv["late_usd_share"] = {str(k): round(float(lat.get(k, 0.0) / v), 3) for k, v in tot.items() if v > 0}
        notes.append(f"late publications excluded from cascade bars: {int(late.sum())} rows received > {LATE_S:.0f} s after "
                     f"their exchange time; share of USD by exchange {inv['late_usd_share']}")
    okx_v1 = int(((df["exchange"] == "okx") & (df["file_v"] == 1)).sum())
    if okx_v1:
        out["warnings"].append(f"liq: {okx_v1} OKX rows come from v1 files, which have no exchange time: late publications "
                               "(about 40% of OKX rows in the 2026-12-07 samples, hours late) cannot be removed there - "
                               "cascades built from OKX v1 rows are unreliable (Bybit rows of the same files are not affected)")
    px = {c: prices.get(c, t0 - pd.Timedelta(days=2), t1 + pd.Timedelta(hours=5)) for c in coins}
    px = {c: p for c, p in px.items() if len(p) >= 300}
    if not any(c in px for c in C.PRIMARY_COINS):
        out["warnings"].append("liq: prices unavailable - tests skipped")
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
    in_span = np.asarray((grid >= t0.floor("5min")) & (grid <= t1))
    cov_share = float(covered[in_span].mean()) if in_span.any() else 0.0
    inv["coverage"] = round(cov_share, 3)
    inv["coverage_by_exchange"] = {k: round(float(v[in_span].mean()), 3) if in_span.any() else 0.0
                                   for k, v in cover.items()}
    covered = covered & np.asarray(in_span)
    usd_tot = df.groupby("exchange", observed=True)["usd"].sum()
    inv["usd_by_exchange"] = {str(k): float(v) for k, v in usd_tot.items()}
    inv["usd_missing_rows"] = int(df["usd"].isna().sum())
    for ex in ("okx", "bybit", "binance"):
        if ex not in inv["rows_by_exchange"]:
            out["warnings"].append(f"liq: no rows from {ex} at all - that stream never delivered data on the server")
    # every coin must share the reference grid
    px = {c: p.reindex(grid) for c, p in px.items()}
    prim_coins = [c for c in C.PRIMARY_COINS if c in px]
    tab = cascade_table(bars, covered, px, prim_coins)
    out["tests"].append(cascade_test("L1", prim[0][1], tab, "y1h", t0, t1, cov_share, days))
    out["tests"].append(cascade_test("L2", prim[1][1], tab, "y4h", t0, t1, cov_share, days))
    d = out["desc"]
    d["cascades"] = int(len(tab))
    if len(tab):
        d["cascades_by"] = {f"{b}/{'long' if dd == 1 else 'short'}": int(n) for (b, dd), n in tab.groupby(["base", "d"]).size().items()}
        d["matched_share"] = float((tab["n_match"] > 0).mean())
        for side, dd in (("long", 1), ("short", -1)):
            sub = tab[tab["d"] == dd]
            for col in HORIZONS:
                d[f"raw_{side}_{col}"] = C.mean_stats(sub[col], sub["t"])
    if secondary:
        sec = [cascade_test("l.cascade.majors.15m", "cascade -> 15m vs matched bars, BTC+ETH+SOL", tab, "y15m", t0, t1,
                            cov_share, days, primary=False)]
        tab4 = cascade_table(bars, covered, px, prim_coins, z_thr=4.0)
        for col in ("y1h", "y4h"):
            sec.append(cascade_test(f"l.cascade.majors.z4.{col[1:]}", f"cascade z>=4 -> {col[1:]} vs matched bars", tab4,
                                    col, t0, t1, cov_share, days, primary=False))
        others = [c for c in px if c not in C.PRIMARY_COINS]
        if others:
            tabo = cascade_table(bars, covered, px, others)
            for col in ("y1h", "y4h"):
                sec.append(cascade_test(f"l.cascade.alts.{col[1:]}", f"cascade -> {col[1:]} vs matched bars, other coins",
                                        tabo, col, t0, t1, cov_share, days, primary=False))
        if len(inv["rows_by_exchange"]) > 1 and "okx" in inv["rows_by_exchange"]:
            bo, co, _ = build_bars(df, grid, folder, only="okx", coins=set(px.keys()))
            tabx = cascade_table(bo, co & np.asarray(in_span), px, prim_coins)
            for col in ("y1h", "y4h"):
                sec.append(cascade_test(f"l.cascade.okx.{col[1:]}", f"OKX-only cascade -> {col[1:]} vs matched bars", tabx,
                                        col, t0, t1, cov_share, days, primary=False))
        out["secondary"] = sec
    return out
