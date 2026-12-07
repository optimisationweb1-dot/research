"""Hyperliquid whales logger evaluation - section B of trading/research/loggers_prereg.md.

Reads live/state/hl/positions_YYYY-MM.jsonl[.gz] (v1 list, v1 and v2 rows), ext/positions_YYYY-MM-DD.jsonl[.gz]
(extended list, logger v2) and meta/leaderboard_*.json (flags). Wallets are classified from their positions
only (vault / mm_like / basket / directional) - for each UTC day from the PAST snapshots only (prereg amendment A5;
the whole-sample classes are descriptive) - then: W1 flow -> next 24h return, W2 level -> next 24h return,
plus secondary horizons, populations and a position-change event study.
"""
import math
import os
from array import array

import numpy as np
import pandas as pd

from . import common as C

HLP_FAMILY = {"0xdfc24b077bc1425ad1dea75bcb6f8158e10df303"}
STEP_S = 900
MM_COINS, MM_TWO_SIDED, MM_NET = 10, 0.5, 0.5
BASKET_NET = 0.9
ACTIVE_SHARE = 0.10
MIN_DAYS = {24: 90, 4: 30, 72: 365}
MIN_WALLETS = 8
ECON = 0.0020
EVENT_USD, EVENT_FRAC, EVENT_GAP_S = 5e6, 0.25, 1800
EVENT_HZ = {"4h": 48, "24h": 288, "72h": 864}


# ------------------------------------------------------------------ loading

def _iter_rows(folder, stats):
    """Yield (ts, address, sel, account_value, [(coin, szi, value_usd)], row_flags) from both file families."""
    for path, _m in C.list_files(folder, r"positions_\d{4}-\d{2}\.jsonl(\.gz)?"):
        stats["files"] = stats.get("files", 0) + 1
        for o in C.iter_jsonl(path, stats):
            pos = o.get("positions")
            if not isinstance(pos, list) or "address" not in o:
                stats["bad_rows"] = stats.get("bad_rows", 0) + 1
                continue
            out = [(p.get("coin"), C.fnum(p.get("szi")), abs(C.fnum(p.get("value_usd"), 0.0)))
                   for p in pos if isinstance(p, dict)]
            stats["v2_rows" if o.get("v") else "v1_rows"] = stats.get("v2_rows" if o.get("v") else "v1_rows", 0) + 1
            yield o.get("ts"), o["address"], "av", C.fnum(o.get("account_value")), out, o.get("flags") or []
    for path, _m in C.list_files(os.path.join(folder, "ext"), r"positions_\d{4}-\d{2}-\d{2}\.jsonl(\.gz)?"):
        stats["ext_files"] = stats.get("ext_files", 0) + 1
        for o in C.iter_jsonl(path, stats):
            pos = o.get("pos")
            if not isinstance(pos, list) or "address" not in o:
                stats["bad_rows"] = stats.get("bad_rows", 0) + 1
                continue
            out = [(p[0], C.fnum(p[1]), abs(C.fnum(p[2], 0.0))) for p in pos if isinstance(p, list) and len(p) >= 3]
            stats["ext_rows"] = stats.get("ext_rows", 0) + 1
            yield o.get("ts"), o["address"], "ext", C.fnum(o.get("account_value")), out, o.get("flags") or []


def load(folder, coins, cutoff=None):
    """-> dict with ts (DatetimeIndex), addr list, per-wallet arrays (n_ts x n_w) and per-coin szi/val, or None.
    cutoff: drop snapshots (and flags first seen) at or after it - the confirmatory look of amendment A7.
    flag_first[addr] = earliest time a 'mm_turnover' flag was known (amendment A5: classes use only the past)."""
    stats = {}
    ts_map, w_map, sel = {}, {}, {}
    rows, cpos = array("d"), {c: array("d") for c in coins}        # flat arrays: 7 / 4 doubles per record
    meta_flags = {}
    row_flag_ts = {}                                                 # (addr, flag) -> set of raw ts strings
    for ts, addr, s, av, pos, flags in _iter_rows(folder, stats):
        if ts not in ts_map:
            ts_map[ts] = len(ts_map)
        wi = w_map.setdefault(addr, len(w_map))
        if s == "av" or addr not in sel:
            sel[addr] = s
        ti = ts_map[ts]
        gross = net = 0.0
        nl = ns = 0
        for coin, szi, val in pos:
            if not np.isfinite(szi) or szi == 0:
                continue
            gross += val
            if szi > 0:
                net += val
                nl += 1
            else:
                net -= val
                ns += 1
            if coin in cpos:
                cpos[coin].extend((ti, wi, szi, val))
        rows.extend((ti, wi, nl + ns, gross, net, 1 if (nl and ns) else 0, av))
        for f in flags:
            if f in ("vault", "mm_turnover"):
                row_flag_ts.setdefault((addr, f), set()).add(ts)
    inv = {"files": stats.get("files", 0), "ext_files": stats.get("ext_files", 0),
           "bad_lines": stats.get("bad_lines", 0) + stats.get("bad_rows", 0), "file_errors": stats.get("file_errors", 0),
           "v1_rows": stats.get("v1_rows", 0), "v2_rows": stats.get("v2_rows", 0), "ext_rows": stats.get("ext_rows", 0),
           "bytes": C.folder_bytes(folder) if os.path.isdir(folder) else 0}
    if not len(rows):
        return None, {**inv, "n": 0}
    cut = pd.Timestamp(cutoff) if cutoff is not None else None
    flag_first = {}

    def note_flag(addr, f, when):
        if cut is not None and when >= cut:
            return
        meta_flags.setdefault(addr, set()).add(f)
        if f == "mm_turnover" and (addr not in flag_first or when < flag_first[addr]):
            flag_first[addr] = when
    for (addr, f), tss in row_flag_ts.items():
        when = min((t for t in (C.parse_ts(x) for x in tss) if t is not pd.NaT), default=pd.NaT)
        if when is not pd.NaT:
            note_flag(addr, f, when)
    # daily lists written by logger v2: flags and HLP family. The file of day D is written during D, so a flag in it
    # is known from D 00:01 on and may classify wallets from day D+1 (amendment A5)
    family = set(HLP_FAMILY)
    n_meta = 0
    for path, m_ in C.list_files(os.path.join(folder, "meta"), r"leaderboard_(\d{4}-\d{2}-\d{2})\.json"):
        when = pd.Timestamp(m_.group(1), tz="UTC") + pd.Timedelta(minutes=1)
        if cut is not None and when >= cut:
            continue
        try:
            import json
            with open(path) as f:
                m = json.load(f)
        except Exception:  # noqa: BLE001 - a half-written meta file is not fatal
            continue
        n_meta += 1
        family |= {a.lower() for a in m.get("hlp_family") or []}
        for w in m.get("wallets") or []:
            if isinstance(w, dict) and w.get("address"):
                fl = set(w.get("flags") or []) & {"vault", "mm_turnover"}
                if w.get("role") == "vault":
                    fl.add("vault")
                for f in fl:
                    note_flag(w["address"], f, when)
    inv["meta_days"] = n_meta
    raw_ts = list(ts_map)
    parsed = C.to_utc_index(raw_ts)
    good = ~parsed.isna()
    if cut is not None:
        good = good & np.asarray(parsed < cut)
        if not good.any():
            return None, {**inv, "n": 0}
    order = np.argsort(np.where(good, C.ns(parsed), np.iinfo(np.int64).max), kind="stable")
    order = order[good[order]]
    remap = np.full(len(raw_ts), -1)
    remap[order] = np.arange(len(order))
    ts = pd.DatetimeIndex(parsed[order])
    addr = list(w_map)
    n_t, n_w = len(ts), len(addr)
    arr = np.frombuffer(rows, dtype=float).reshape(-1, 7)
    ti = remap[arr[:, 0].astype(int)]
    keep = ti >= 0
    arr, ti = arr[keep], ti[keep]
    wi = arr[:, 1].astype(int)
    data = {"ts": ts, "addr": addr, "sel": np.array([sel[a] for a in addr]),
            "tracked": np.zeros((n_t, n_w), bool), "npos": np.zeros((n_t, n_w), np.float32),
            "gross": np.zeros((n_t, n_w), np.float32), "net": np.zeros((n_t, n_w), np.float32),
            "two": np.zeros((n_t, n_w), bool), "av": np.full((n_t, n_w), np.nan, np.float32),
            "szi": {}, "val": {}, "meta_flags": meta_flags, "family": family, "flag_first": flag_first}
    data["tracked"][ti, wi] = True
    data["npos"][ti, wi] = arr[:, 2]
    data["gross"][ti, wi] = arr[:, 3]
    data["net"][ti, wi] = arr[:, 4]
    data["two"][ti, wi] = arr[:, 5] > 0
    data["av"][ti, wi] = arr[:, 6]
    for c in coins:
        s = np.zeros((n_t, n_w), np.float64)
        v = np.zeros((n_t, n_w), np.float32)
        if len(cpos[c]):
            a = np.frombuffer(cpos[c], dtype=float).reshape(-1, 4)
            t2 = remap[a[:, 0].astype(int)]
            k = t2 >= 0
            s[t2[k], a[k, 1].astype(int)] = a[k, 2]
            v[t2[k], a[k, 1].astype(int)] = a[k, 3]
        data["szi"][c], data["val"][c] = s, v
    inv.update(C.coverage(ts, f"{STEP_S}s"))
    inv["wallets"] = n_w
    inv["wallets_av"] = int((data["sel"] == "av").sum())
    inv["wallets_ext"] = int((data["sel"] == "ext").sum())
    inv["med_wallets_with_pos"] = float(np.median((data["npos"] > 0).sum(axis=1)))
    inv["med_tracked"] = float(np.median(data["tracked"].sum(axis=1)))
    return data, inv


def classify(data):
    """Pre-registered wallet classes from positions only. Returns array of class names per wallet."""
    n_w = len(data["addr"])
    cls = np.full(n_w, "inactive", dtype=object)
    stats = []
    for w in range(n_w):
        tr = data["tracked"][:, w]
        act = tr & (data["npos"][:, w] > 0)
        a = data["addr"][w]
        flags = data["meta_flags"].get(a, set())
        if a.lower() in data["family"] or "vault" in flags:
            cls[w] = "vault"
            continue
        if not act.any():
            if "mm_turnover" in flags:
                cls[w] = "mm_like"
            continue
        ncoins = float(np.median(data["npos"][act, w]))
        two = float(data["two"][act, w].mean())
        g = data["gross"][act, w]
        ratio = float(np.median(np.abs(data["net"][act, w]) / np.where(g > 0, g, np.nan)))
        share = act.sum() / max(tr.sum(), 1)
        stats.append((a, ncoins, two, ratio, share))
        if (ncoins >= MM_COINS and two >= MM_TWO_SIDED and ratio <= MM_NET) or "mm_turnover" in flags:
            cls[w] = "mm_like"
        elif ncoins >= MM_COINS and ratio > BASKET_NET:
            cls[w] = "basket"
        elif share >= ACTIVE_SHARE:
            cls[w] = "directional"
    return cls


CLASS_CODES = ("new", "inactive", "vault", "mm_like", "basket", "directional")


def classify_asof(data):
    """Amendment A5: wallet classes for each UTC day D from snapshots with ts < D 00:00 only (all history since T0).
    Same rules as classify(), medians written as shares (identical except ties at an even count).
    Returns (day starts DatetimeIndex, codes array n_days x n_w into CLASS_CODES, day index of every snapshot)."""
    ts = data["ts"]
    n_t, n_w = len(ts), len(data["addr"])
    d0 = ts[0].floor("1D")
    di = ((ts.floor("1D") - d0) // pd.Timedelta(days=1)).to_numpy().astype(int)
    n_days = int(di[-1]) + 1
    days = pd.date_range(d0, periods=n_days, freq="1D")
    tr = data["tracked"]
    act = tr & (data["npos"] > 0)
    g = data["gross"].astype(np.float32)
    with np.errstate(invalid="ignore", divide="ignore"):
        ratio = np.abs(data["net"]).astype(np.float32) / np.where(g > 0, g, np.float32(np.nan))
    ind = [tr, act, act & (data["npos"] >= MM_COINS), act & data["two"], act & (ratio <= MM_NET),
           act & (ratio > BASKET_NET)]
    starts = np.flatnonzero(np.r_[True, np.diff(di) > 0])
    before = []
    for x in ind:
        per = np.zeros((n_days, n_w), np.int64)
        per[di[starts]] = np.add.reduceat(x.astype(np.int32), starts, axis=0)      # int32: memory on a year of data
        cum = np.cumsum(per, axis=0)
        before.append(np.vstack([np.zeros((1, n_w), np.int64), cum[:-1]]))        # strictly before day D
    T, A, many, two, lo, hi = before
    ident_vault = np.array([a.lower() in data["family"] or "vault" in data["meta_flags"].get(a, set())
                            for a in data["addr"]])
    first = data.get("flag_first", {})
    turn_t = np.array([C.ns(pd.DatetimeIndex([first[a]]))[0] if a in first else np.iinfo(np.int64).max
                       for a in data["addr"]], dtype=np.int64)
    turn = turn_t[None, :] < C.ns(days)[:, None]
    mm = ((A > 0) & (2 * many >= A) & (2 * two >= A) & (2 * lo >= A)) | turn
    basket = (A > 0) & (2 * many >= A) & (2 * hi > A) & ~mm
    dirn = (A > 0) & (A >= ACTIVE_SHARE * T) & ~mm & ~basket
    codes = np.where(T > 0, 1, 0)
    codes = np.where(dirn, 5, codes)
    codes = np.where(basket, 4, codes)
    codes = np.where(mm, 3, codes)
    codes = np.where(ident_vault[None, :], 2, codes)
    return days, codes.astype(np.int8), di


def populations_asof(data, asof):
    """Per-snapshot membership (n_t x n_w bool) of P, S1, S0 and top10 with the classes of each snapshot's day."""
    _days, codes, di = asof
    c = codes[di]
    pops = {"P": (c == 4) | (c == 5), "S1": c == 5,
            "S0": np.broadcast_to(data["sel"] == "av", c.shape) & data["tracked"]}
    av = np.where(pops["P"] & data["tracked"], np.nan_to_num(data["av"].astype(float), nan=-1.0), -np.inf)
    top = np.zeros(c.shape, bool)
    if c.shape[1]:
        k = min(10, c.shape[1])
        part = np.argpartition(-av, k - 1, axis=1)[:, :k]
        rows = np.repeat(np.arange(c.shape[0]), k)
        sel = part.ravel()
        good = np.isfinite(av[rows, sel])
        top[rows[good], sel[good]] = True
    pops["top10"] = top
    return pops


def populations(data, cls):
    pops = {"P": np.isin(cls, ["directional", "basket"]), "S1": cls == "directional", "S0": data["sel"] == "av"}
    av = np.nanmedian(np.where(data["tracked"], data["av"], np.nan), axis=0) if len(data["ts"]) else np.array([])
    top = np.zeros(len(cls), bool)
    cand = np.flatnonzero(pops["P"])
    if len(cand):
        order = cand[np.argsort(-np.nan_to_num(av[cand], nan=-1.0))][:10]
        top[order] = True
    pops["top10"] = top
    return pops


# ------------------------------------------------------------------ signals and tests

def signal_panel(data, px, pop, coins, grid_h):
    """Per coin, on a grid of grid_h hours (aligned to UTC midnight): flow zF, level zN, forward and past returns."""
    out = []
    ts = data["ts"]
    hz = grid_h * 12
    per_day = 24 / grid_h
    zwin, zmin = max(int(round(14 * per_day)), 5), max(int(round(5 * per_day)), 5)
    for coin in coins:
        p = px.get(coin)
        if p is None or len(p) < hz * 3 or coin not in data["szi"]:
            continue
        idx, o, _h, _l, _c = C.price_arrays(p)
        sec = (C.ns(idx) // 10 ** 9) % (grid_h * 3600)
        g = np.flatnonzero(sec == 0)
        g = g[(idx[g] >= ts[0]) & (idx[g] <= ts[-1] + C.MAX_AGE)]
        if len(g) < 8:
            continue
        si = C.asof_index(ts, idx[g])
        sj = C.asof_index(ts, idx[g] - pd.Timedelta(hours=grid_h))
        szi, val = data["szi"][coin], data["val"][coin]
        popm = pop if np.ndim(pop) == 2 else np.broadcast_to(pop, val.shape)      # A5: membership per snapshot
        gross_s = pd.Series((val * popm).sum(axis=1), index=ts)
        gross7 = gross_s.rolling("7D", min_periods=4).mean().to_numpy()
        F = np.full(len(g), np.nan)
        N = np.full(len(g), np.nan)
        nw = np.full(len(g), np.nan)
        for n, (i, j) in enumerate(zip(si, sj)):
            if i < 0:
                continue
            m_now = data["tracked"][i] & popm[i]
            gr = float(val[i, m_now].sum())
            nw[n] = int((szi[i, m_now] != 0).sum())
            if gr > 0:
                N[n] = float((np.sign(szi[i, m_now]) * val[i, m_now]).sum()) / gr
            if j >= 0 and np.isfinite(o[g[n]]) and gross7[i] > 0:
                m = m_now & data["tracked"][j]
                F[n] = float((szi[i, m] - szi[j, m]).sum()) * o[g[n]] / gross7[i]
        fs, ns = pd.Series(F), pd.Series(N)
        zF = F / fs.shift(1).rolling(zwin, min_periods=zmin).std().to_numpy()
        zN = (N - ns.shift(1).rolling(zwin, min_periods=zmin).mean().to_numpy()) / \
            ns.shift(1).rolling(zwin, min_periods=zmin).std().to_numpy()
        with np.errstate(invalid="ignore", divide="ignore"):
            fwd = np.where(g + hz < len(o), np.log(o[np.clip(g + hz, 0, len(o) - 1)] / o[g]), np.nan)
            past = np.where(g - hz >= 0, np.log(o[g] / o[np.clip(g - hz, 0, len(o) - 1)]), np.nan)
        df = pd.DataFrame({"t": idx[g], "coin": coin, "zF": zF, "zN": zN, "y": fwd, "past": past, "n_w": nw})
        df.loc[~np.isfinite(df["zF"]), "zF"] = np.nan
        df.loc[~np.isfinite(df["zN"]), "zN"] = np.nan
        out.append(df)
    return pd.concat(out, ignore_index=True) if out else pd.DataFrame()


def _panel_prep(panel, sig):
    """panel must be sorted by (coin, t) with a fresh RangeIndex. Returns fit(shift, est_only)."""
    x0 = panel[sig].to_numpy(float)
    blocks = list(panel.groupby("coin").indices.values())
    coins = sorted(panel["coin"].unique())[1:]
    rest = np.column_stack([panel["past"].to_numpy(float)] +
                           [(panel["coin"].to_numpy() == c).astype(float) for c in coins])
    y, t = panel["y"].to_numpy(float), pd.DatetimeIndex(panel["t"])

    def fit(shift=0, est_only=False):
        x = x0
        if shift:
            x = x0.copy()
            for ix in blocks:
                x[ix] = np.roll(x0[ix], shift)
        return C.ols_cluster(np.column_stack([x, rest]), y, t, est_only=est_only)
    return fit


def _follow(panel, sig):
    z = panel[sig].to_numpy(float)
    m = np.isfinite(z) & (np.abs(z) >= 1) & np.isfinite(panel["y"].to_numpy(float))
    return C.mean_stats(np.sign(z[m]) * panel["y"].to_numpy(float)[m], panel["t"][m])


def flow_test(tid, label, panel, sig, t0, t1, grid_h, good_days, med_wallets, primary=True):
    res = {"id": tid, "label": label, "primary": primary, "unit": "ret per 1 sd", "family": "hl"}
    need_days = MIN_DAYS.get(grid_h, 90)
    if panel is None or len(panel) == 0 or panel[sig].notna().sum() < 10:
        lack = max(need_days - good_days, 1)
        res.update(verdict="INSUFFICIENT", n=0, full={}, exp={}, conf={},
                   why=C.need_days_msg(lack, f"{good_days} good days, need {need_days}; signal needs >= 5 days of history"))
        return res
    part = C.part_of(panel["t"], t0, t1, pd.Timedelta(hours=grid_h))
    per_day = 24 / grid_h
    stats = {}
    for name, sub in (("full", panel), ("exp", panel[part == "EXP"]), ("conf", panel[part == "CONF"])):
        sub = sub.sort_values(["coin", "t"]).reset_index(drop=True)
        f = _panel_prep(sub, sig)
        st = f()
        n_grid = int(sub.groupby("coin").size().min()) if len(sub) else 0
        offs = C.shift_offsets(n_grid, int(math.ceil(3 * per_day)))     # A9 (F2): all distinct shifts (43 at day 120)
        draws = [f(int(s), True)["est"] for s in offs] if len(offs) and np.isfinite(st["est"]) else []
        st["p"], st["p_floor"] = C.placebo_p(st["est"], draws), C.p_floor(draws)
        st["follow"] = _follow(sub, sig)
        stats[name] = st
    min_ok = good_days >= need_days and med_wallets >= MIN_WALLETS
    need = None
    if not min_ok:
        if good_days < need_days:
            need = C.need_days_msg(need_days - good_days, f"{good_days} days with >= 80% coverage, need {need_days}")
        else:
            need = (f"insufficient data: median {med_wallets:.0f} wallets of the primary population hold positions, "
                    f"need {MIN_WALLETS} - widen the tracked list (logger v2 ext list) and keep collecting")
    fol = stats["conf"]["follow"]
    econ = np.isfinite(fol.get("est", np.nan)) and abs(fol["est"]) >= ECON
    res["verdict"], res["why"] = C.verdict(stats["full"], stats["exp"], stats["conf"], min_ok, econ, need)
    res.update(full=stats["full"], exp=stats["exp"], conf=stats["conf"], n=stats["full"]["n"],
               mde=C.mde(stats["conf"].get("n_days", 0), float(np.nanstd(panel["y"]))), good_days=good_days,
               follow_full=stats["full"]["follow"])
    return res


def find_events(data, px, pop, coins):
    rows = []
    ts = data["ts"]
    dt = np.diff(C.ns(ts)) / 1e9
    for coin in coins:
        p = px.get(coin)
        if p is None or len(p) < 300 or coin not in data["szi"]:
            continue
        idx, o, _h, _l, c = C.price_arrays(p)
        szi = data["szi"][coin]
        popm = pop if np.ndim(pop) == 2 else np.broadcast_to(pop, szi.shape)
        both = data["tracked"][1:] & data["tracked"][:-1] & popm[1:] & (dt[:, None] <= EVENT_GAP_S)
        d = szi[1:] - szi[:-1]
        prev = szi[:-1]
        bar = np.searchsorted(C.ns(idx), C.ns(ts[1:] + C.LATENCY), side="left")
        price = np.where((bar >= 1) & (bar < len(c)), c[np.clip(bar - 1, 0, len(c) - 1)], np.nan)
        usd = np.abs(d) * price[:, None]
        with np.errstate(invalid="ignore", divide="ignore"):
            big = (prev == 0) | (np.abs(d) >= EVENT_FRAC * np.abs(prev)) | (np.sign(szi[1:]) != np.sign(prev))
        hit = both & (usd >= EVENT_USD) & big
        for s, w in zip(*np.nonzero(hit)):
            k = int(bar[s])
            if k >= len(o) or not np.isfinite(o[k]):
                continue
            rows.append({"coin": coin, "k": k, "t": idx[k], "d": int(np.sign(d[s, w])), "usd": float(usd[s, w]),
                         "wallet": data["addr"][w]})
    if not rows:
        return pd.DataFrame()
    ev = pd.DataFrame(rows).sort_values(["coin", "d", "k"], kind="mergesort").reset_index(drop=True)
    keep, last = [], {}
    for i, r in ev.iterrows():
        key = (r["coin"], r["d"])
        if r["k"] - last.get(key, -10 ** 9) >= 48:
            keep.append(i)
            last[key] = r["k"]
    return ev.loc[keep].reset_index(drop=True)


def event_study(ev, px, t0, t1):
    """Secondary: mean signed forward return after large position changes, with a common-shift placebo."""
    out = []
    for name, hz in EVENT_HZ.items():
        res = {"id": f"h.event.{name}", "label": f"wallet position change >= $5M -> follow, {name}", "primary": False,
               "unit": "ret", "family": "hl"}
        if ev is None or len(ev) == 0:
            res.update(verdict="INSUFFICIENT", why="insufficient data: no position-change events", n=0,
                       full={}, exp={}, conf={})
            out.append(res)
            continue
        y = np.full(len(ev), np.nan)
        opens = {c: C.price_arrays(px[c])[1] for c in ev["coin"].unique()}
        for i, r in enumerate(ev.itertuples()):
            o = opens[r.coin]
            if r.k + hz < len(o) and np.isfinite(o[r.k + hz]) and np.isfinite(o[r.k]):
                y[i] = r.d * math.log(o[r.k + hz] / o[r.k])
        part = C.part_of(ev["t"], t0, t1, pd.Timedelta(seconds=hz * C.BAR_S))
        stats = {}
        for nm, m in (("full", np.ones(len(ev), bool)), ("exp", part == "EXP"), ("conf", part == "CONF")):
            st = C.mean_stats(y[m], ev["t"][m])
            draws = []
            sub = ev[m]
            if st["n"] >= 5:
                n_bars = min(len(o) for o in opens.values())
                for s in C.shift_offsets(n_bars, 3 * 288, n_draws=300):
                    vals = []
                    for r in sub.itertuples():
                        o = opens[r.coin]
                        k = (r.k + int(s)) % (len(o) - hz - 1)
                        if np.isfinite(o[k]) and np.isfinite(o[k + hz]):
                            vals.append(r.d * math.log(o[k + hz] / o[k]))
                    draws.append(np.mean(vals) if vals else np.nan)
            st["p"], st["p_floor"] = C.placebo_p(st["est"], draws), C.p_floor(draws)
            stats[nm] = st
        min_ok = stats["exp"]["n"] >= 60 and stats["conf"]["n"] >= 40
        need = None if min_ok else (f"insufficient data: {stats['full']['n']} events (EXP {stats['exp']['n']}, "
                                    f"CONF {stats['conf']['n']}), need 60 / 40")
        econ = np.isfinite(stats["conf"].get("est", np.nan)) and abs(stats["conf"]["est"]) >= ECON
        res["verdict"], res["why"] = C.verdict(stats["full"], stats["exp"], stats["conf"], min_ok, econ, need)
        res.update(full=stats["full"], exp=stats["exp"], conf=stats["conf"], n=stats["full"]["n"],
                   mde=C.mde(stats["conf"].get("n_days", 0), stats["conf"].get("sd", float("nan"))))
        out.append(res)
    return out


# ------------------------------------------------------------------ entry point

def evaluate(folder, prices, coins=None, secondary=True, cutoff=None, start=None):
    """cutoff: only snapshots before it (confirmatory look, amendment A7); start: split / panel rows from this time on
    (replication window), earlier snapshots still feed z-scores and the past-only wallet classes (A5)."""
    coins = list(coins or C.PRIMARY_COINS)
    prim = [("W1", "Whale flow (24h change of net position, non-MM wallets, past-only classes) -> next 24h return, BTC+ETH+SOL"),
            ("W2", "Whale level (net / gross of non-MM wallets, past-only classes) -> next 24h return, BTC+ETH+SOL")]
    out = {"inventory": {}, "tests": [], "secondary": [], "desc": {}, "warnings": [], "tables": {}}
    data, inv = load(folder, coins, cutoff)
    out["inventory"] = inv
    if data is None:
        msg = "insufficient data: folder state/hl is missing or has no position rows"
        out["tests"] = [{"id": i, "label": lb, "primary": True, "family": "hl", "verdict": "INSUFFICIENT", "why": msg,
                         "n": 0, "full": {}, "exp": {}, "conf": {}} for i, lb in prim]
        return out
    if inv.get("bad_lines"):
        out["warnings"].append(f"hl: {inv['bad_lines']} unreadable lines/rows skipped")
    cls = classify(data)                        # whole sample: DESCRIPTIVE only (amendment A5)
    asof = classify_asof(data)
    pops = populations_asof(data, asof)
    ts = data["ts"]
    t0_all, t1 = ts[0], ts[-1]
    t0 = max(t0_all, pd.Timestamp(start)) if start is not None else t0_all
    inv["t0"] = t0_all
    if start is not None:
        inv["good_days"] = C.coverage(ts[ts >= t0], f"{STEP_S}s").get("good_days", 0)
    counts = {k: int((cls == k).sum()) for k in ("vault", "mm_like", "basket", "directional", "inactive")}
    last = asof[1][-1]
    counts_asof = {k: int((last == i).sum()) for i, k in enumerate(CLASS_CODES)}
    in_win = np.asarray(ts >= t0)
    act_p = ((data["npos"] > 0) & data["tracked"] & pops["P"]).sum(axis=1)[in_win]
    med_p = float(np.median(act_p)) if len(act_p) else 0.0
    out["desc"].update(classes=counts, classes_asof_last_day=counts_asof, med_active_P=med_p,
                       med_active_all=float(np.median(((data["npos"] > 0) & data["tracked"]).sum(axis=1))),
                       share_av_without_positions=float(((data["npos"][:, data["sel"] == "av"] > 0).sum(axis=0) == 0).mean())
                       if (data["sel"] == "av").any() else float("nan"))
    if out["desc"]["share_av_without_positions"] > 0.5:
        out["warnings"].append(f"hl: {100 * out['desc']['share_av_without_positions']:.0f}% of the v1 top-list wallets "
                               "never held a perp position (leaderboard accountValue includes spot) - the v1 list is "
                               "mostly not perp whales")
    px = {c: prices.get(c, t0_all - pd.Timedelta(days=4), t1 + pd.Timedelta(hours=73)) for c in coins}
    px = {c: p for c, p in px.items() if len(p) >= 300}
    good_days = inv.get("good_days", 0)
    prim_coins = [c for c in C.PRIMARY_COINS if c in px]
    if not prim_coins:
        msg = "insufficient data: no prices for BTC/ETH/SOL over the logger period"
        out["tests"] = [{"id": i, "label": lb, "primary": True, "family": "hl", "verdict": "INSUFFICIENT", "why": msg,
                         "n": 0, "full": {}, "exp": {}, "conf": {}} for i, lb in prim]
        out["warnings"].append("hl: prices unavailable - tests skipped")
        out["technical_fail"] = "no prices"
        return out

    def window(pan):
        if start is None or pan is None or len(pan) == 0:
            return pan
        return pan[pan["t"] >= t0].reset_index(drop=True)
    p24 = window(signal_panel(data, px, pops["P"], prim_coins, 24))
    out["tables"]["panel24"] = p24
    out["tests"].append(flow_test("W1", prim[0][1], p24, "zF", t0, t1, 24, good_days, med_p))
    out["tests"].append(flow_test("W2", prim[1][1], p24, "zN", t0, t1, 24, good_days, med_p))
    # net position of the primary population now (context, not a signal)
    for c in prim_coins:
        m = data["tracked"][-1] & pops["P"][-1]
        v = data["val"][c][-1, m]
        s = np.sign(data["szi"][c][-1, m])
        out["desc"][f"net_now_{c}"] = float((s * v).sum())
        out["desc"][f"gross_now_{c}"] = float(v.sum())
    if secondary:
        sec = []
        for gh in (4, 72):
            pan = window(signal_panel(data, px, pops["P"], prim_coins, gh))
            for sig, nm in (("zF", "flow"), ("zN", "level")):
                sec.append(flow_test(f"h.{nm}.P.{gh}h", f"whale {nm} (P) -> next {gh}h", pan, sig, t0, t1, gh, good_days,
                                     med_p, primary=False))
        for pn in ("S0", "S1", "top10"):
            pan = window(signal_panel(data, px, pops[pn], prim_coins, 24))
            mw = float(np.median(((data["npos"] > 0) & data["tracked"] & pops[pn]).sum(axis=1)[in_win])) \
                if in_win.any() else 0.0
            for sig, nm in (("zF", "flow"), ("zN", "level")):
                sec.append(flow_test(f"h.{nm}.{pn}.24h", f"whale {nm} ({pn}) -> next 24h", pan, sig, t0, t1, 24,
                                     good_days, mw, primary=False))
        others = [c for c in px if c not in C.PRIMARY_COINS]
        if others:
            pan = window(signal_panel(data, px, pops["P"], others, 24))
            for sig, nm in (("zF", "flow"), ("zN", "level")):
                sec.append(flow_test(f"h.{nm}.P.24h.alts", f"whale {nm} (P) -> next 24h, other coins", pan, sig, t0, t1,
                                     24, good_days, med_p, primary=False))
        ev = find_events(data, px, pops["P"], prim_coins)
        if start is not None and len(ev):
            ev = ev[ev["t"] >= t0].reset_index(drop=True)
        out["desc"]["events"] = int(len(ev))
        sec += event_study(ev, px, t0, t1)
        out["secondary"] = sec
    return out
