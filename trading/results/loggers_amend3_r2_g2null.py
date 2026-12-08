#!/usr/bin/env python3
"""G2 null rates and power under rules A9r4 (A9.21 / F18: day-of-week x 4-hour-block calendar cells) against A9r3
(additive day-of-week + 4h-slot dummies of A9.16), key loggers_amend3_r2. Real 5m Binance prices 2023-2026 (BTC, ETH),
gamma signs WITHOUT information about future prices (null) or with an effect planted in prices (power).

Design pre-registered in trading/research/loggers_prereg.md, A9.21 ("Нулевая проверка (план записан сейчас)").
Every run is one world of LW = 364 days of 15-min snapshots. On the same world both rule sets are evaluated:
  r4 = gex_eval._rv_prep as it is now (A9.21 cells);  r3 = verbatim copy of the A9r3 _rv_prep (below).
Looks at days 120, 180 and 240 (FORCED: each computed whatever the earlier ones said), each mirroring the G2 path of
gex_eval.evaluate (snapshots before the cutoff, t0 = first snapshot, t1 = last one, prices from t0 - 2 d, 7-day controls
from t0 - 9 d, 60/40 split, A9 critical values, every distinct circular shift and the placebo floor); a CONFIRMED_STAT or
CANDIDATE gets the A9.9 replication on (cutoff, cutoff + 120 d] of the same world (180 / 240 d if INSUFFICIENT and the
world is long enough; otherwise 'REP_OUT' = pending beyond the world, not a final CONFIRMED_STAT) and the final verdict
by common.final_verdict (no fallback cap: the A9.21 switch is decided on these uncapped numbers).
The scheduled path = the first of the looks 120 / 180 / 240 whose verdict is not INSUFFICIENT.

Null gamma models (sign only; magnitude |N(25e6, 8e6)|), seed 7:
  fresh verifier (results/verify_loggers_amend3_lib.g_world, read-only): wkend, usday, thuexp, mechzg, trend30, volreg
  third verifier (results/verify_loggers_amend2_r2_lib.g_world, read-only): mkvlong
  second verifier (results/verify_loggers_amend2_lib.gamma_sign, read-only): markov, mech7, mechvol
  author A9r3: fri24 (negative 24 h after the Friday 08:00 UTC expiry, 15% of 6h blocks flipped)
  new here: usdst (negative on New York weekdays 09:30-16:00 America/New_York, DST-aware - NOT aligned with the 4-hour
            blocks; 15% of 6h blocks flipped)
Power (kind 'power'): effect planted in PRICES (second verifier's plant_gamma: 5m returns of the 4 h after a
negative-gamma grid node scaled by exp(b / 2), ln RV + b) with markov (b 0.25, 0.5), wkend and usday (b 0.5) gamma, and
the fresh verifier's planted G2 (gamma = sign of -(b * future 4h ln RV z-score + noise), b 0.3; prices unchanged).

    cd trading && OPENBLAS_NUM_THREADS=1 nice -n 15 python3 results/loggers_amend3_r2_g2null.py WORKER NWORKERS [null|power]
Resumable: rows go to results/loggers_amend3_r2_g2{null,power}_w<k>.csv; done keys are skipped.
"""
import os
import sys
import time
import traceback

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.dirname(HERE))
import verify_loggers_amend2_lib as X2  # noqa: E402  (second verifier: gamma_sign, plant_gamma, seed_of; read-only)
import verify_loggers_amend2_r2_lib as X3  # noqa: E402  (third verifier: g_world; read-only)
import verify_loggers_amend3_lib as X4  # noqa: E402  (fresh verifier: g_world; read-only)

from live.analysis import common as C  # noqa: E402
from live.analysis import gex_eval as G  # noqa: E402

LW = 364
DAY = pd.Timedelta(days=1)
SEED = 7
COL = "deribit_BTC.all.net"
FIRST = pd.Timestamp("2023-02-20", tz="UTC")
LAST = pd.Timestamp("2025-11-28", tz="UTC")
X4_MODELS = ("wkend", "usday", "thuexp", "mechzg", "trend30", "volreg")
NULL_MODELS = ("wkend", "usday", "thuexp", "fri24", "usdst", "mechzg", "mkvlong", "markov", "trend30", "mech7",
               "volreg", "mechvol")
POWER = (("markov", 0.25), ("markov", 0.5), ("wkend", 0.5), ("usday", 0.5), ("vplant", 0.3))
LOOKS = (120, 180, 240)


def rv_prep_a9r3(fr, col="neg"):
    """Verbatim copy of gex_eval._rv_prep under rules A9r3 (A9.16: additive 4h-slot and day-of-week dummies)."""
    with np.errstate(divide="ignore", invalid="ignore"):
        y = np.log(fr["rv_f"].to_numpy(float))
        rest = [np.log(fr["rv_b"].to_numpy(float)), np.log(fr["rv_b24"].to_numpy(float))]
        if "rv_b7d" in fr:
            rest += [np.log(fr["rv_b7d"].to_numpy(float)), fr["below7"].to_numpy(float)]
    slots = sorted(fr["slot"].unique())[1:]
    rest += [(fr["slot"].to_numpy() == s).astype(float) for s in slots]
    if "dow" in fr:
        rest += [(fr["dow"].to_numpy() == d).astype(float) for d in sorted(fr["dow"].unique())[1:]]
    rest = np.column_stack(rest)
    rest[~np.isfinite(rest)] = np.nan
    y[~np.isfinite(y)] = np.nan
    neg, t = fr[col].to_numpy(float), pd.DatetimeIndex(fr["t"])

    def fit(shift=0, est_only=False):
        x = np.roll(neg, shift) if shift else neg
        return C.ols_cluster(np.column_stack([x, rest]), y, t, est_only=est_only)
    return fit


FITS = {"r3": rv_prep_a9r3, "r4": G._rv_prep}


def _flip6(rng, s):
    blk = np.arange(len(s)) // 24
    flip = rng.random(blk.max() + 1) < 0.15
    return np.where(flip[blk], -s, s)


def world(model, coin, t0, seed=SEED):
    """(15-min snapshot frame with column COL, unscaled 5m price frame from t0 - 45 d)."""
    p = X2.px_slice(coin, t0 - 45 * DAY, t0 + (LW + 1) * DAY)
    if model in X4_MODELS:
        df = X4.g_world(model, "round", (coin, 1.0 if coin == "BTC" else 20.0), t0, LW, seed)
        return df[[COL]].copy(), p
    if model == "mkvlong":
        df, _alias = X3.g_world(model, "big5k", (coin, 1.0), t0, LW, seed)
        return df[[COL]].copy(), p
    rng = np.random.default_rng(X2.seed_of("amend3r2", model, coin, t0.isoformat(), seed))
    ts = pd.date_range(t0, t0 + LW * DAY - pd.Timedelta(minutes=15), freq="15min") + pd.Timedelta(seconds=20)
    if model == "fri24":
        how = ts.dayofweek * 24 + ts.hour
        s = _flip6(rng, np.where((how >= 4 * 24 + 8) & (how < 5 * 24 + 8), -1.0, 1.0))
    elif model == "usdst":
        ny = ts.tz_convert("America/New_York")
        mins = ny.hour * 60 + ny.minute
        s = _flip6(rng, np.where((ny.dayofweek < 5) & (mins >= 570) & (mins < 960), -1.0, 1.0))
    else:
        s = X2.gamma_sign(model, ts, p, rng)
    return pd.DataFrame({COL: s * np.abs(rng.normal(25e6, 8e6, len(ts)))}, index=ts), p


def frame(df, p, cutoff, start=None):
    """The G2 regime frame exactly as gex_eval.evaluate builds it for a look (start None) or a replication."""
    d = df[df.index < cutoff]
    t0_all, t1 = d.index[0], d.index[-1]
    t0 = max(t0_all, start) if start is not None else t0_all
    a, b = (t0_all - 2 * DAY).floor("5min"), (t1 + pd.Timedelta(hours=5)).floor("5min")
    px = p[(p.index >= a) & (p.index <= b)]
    hist = p[(p.index >= (t0_all - G.HIST_PAD).floor("5min")) & (p.index <= b)]
    fr = G.regime_frame(d, px, COL, 48, hist=hist)
    if len(fr):
        t = pd.DatetimeIndex(fr["t"])
        keep = np.asarray(t < cutoff) & (np.asarray(t >= t0) if start is not None else True)
        fr = fr[keep].reset_index(drop=True)
    return fr, t0, t1


def g2(fr, t0, t1, v):
    return G.regime_test("G2", "", fr, t0, t1, FITS[v], G.ECON_RV, 48)


def summ(r):
    cf = r.get("conf") or {}
    tc, which = C.decision_t(cf)
    return r["verdict"], cf.get("est"), tc


def one(model, coin, t0, plant=0.0, kind="null"):
    tw = time.time()
    if model == "vplant":
        i = int((t0 - FIRST) / DAY) // 24
        import verify_loggers_amend3_power as PW            # noqa: E402  (fresh verifier: planted G2; read-only)
        df, al = PW.gex_world("G2", plant, t0, i)
        coin = al["BTC"][0]
        df = df[[COL]].copy()
        p = X2.px_slice(coin, t0 - 45 * DAY, t0 + (LW + 1) * DAY)
    else:
        df, p = world(model, coin, t0)
        if plant:
            p = X2.plant_gamma(p, df, plant, 0.0)
    T0 = df.index[0]
    end = df.index[-1]
    row = {"model": model, "coin": coin, "t0": t0.isoformat(), "plant": plant, "seed": SEED}
    for v in FITS:
        for d in LOOKS:
            row.update({f"{v}_d{d}_{k}": None for k in ("v", "est", "t", "rep", "rep_day", "rep_est", "final")})
        row.update({f"{v}_sched_day": None, f"{v}_sched_final": None})
    row.update(cal_r2=None, cal_phi_max=None, wkend_phi=None, share_neg=None)
    looks = LOOKS if kind == "null" else LOOKS          # power: the scheduled path needs the same looks
    for d in looks:
        cut = T0 + d * DAY
        fr, a, b = frame(df, p, cut)
        for v in FITS:
            if kind == "power" and row[f"{v}_sched_day"] is not None:
                continue                                       # power: only the scheduled path
            r = g2(fr, a, b, v)
            lv, est, tc = summ(r)
            row.update({f"{v}_d{d}_v": lv, f"{v}_d{d}_est": est, f"{v}_d{d}_t": tc})
            if d == 120 and v == "r4":
                row.update(cal_r2=r.get("cal_r2"), cal_phi_max=r.get("cal_phi_max"), wkend_phi=r.get("wkend_phi"),
                           share_neg=(r.get("conf") or {}).get("share_neg"))
            fin = lv
            if lv in ("CONFIRMED_STAT", "CANDIDATE"):
                rv, rest, rday = "REP_OUT", None, None
                for rd in C.REP_DAYS:
                    if cut + rd * DAY > end:
                        rv = "REP_OUT"
                        break
                    rfr, ra, rb = frame(df, p, cut + rd * DAY, cut)
                    rr = g2(rfr, ra, rb, v)
                    rv, rest, _ = summ(rr)
                    rday = rd
                    if rv != "INSUFFICIENT" or rd == C.REP_DAYS[-1]:
                        break
                    rv = "REP_OUT"                             # try the longer replication
                if rv == "REP_OUT":
                    fin = "REP_OUT"
                else:
                    fin = C.final_verdict((lv, est), (rv, rest))[0]
                row.update({f"{v}_d{d}_rep": rv, f"{v}_d{d}_rep_day": rday, f"{v}_d{d}_rep_est": rest})
            row[f"{v}_d{d}_final"] = fin
            if row[f"{v}_sched_day"] is None and (lv != "INSUFFICIENT" or d == LOOKS[-1]):
                row[f"{v}_sched_day"], row[f"{v}_sched_final"] = d, fin
        if kind == "power" and all(row[f"{v}_sched_day"] is not None for v in FITS):
            break
    row["sec"] = round(time.time() - tw, 1)
    return row


def columns():
    cols = ["model", "coin", "t0", "plant", "seed"]
    for v in FITS:
        for d in LOOKS:
            cols += [f"{v}_d{d}_{k}" for k in ("v", "est", "t", "rep", "rep_day", "rep_est", "final")]
        cols += [f"{v}_sched_day", f"{v}_sched_final"]
    return cols + ["cal_r2", "cal_phi_max", "wkend_phi", "share_neg", "sec", "err"]


def jobs(kind):
    out = []
    if kind == "null":
        for i, t0 in enumerate(pd.date_range(FIRST, LAST, freq="12D")):
            for j, m in enumerate(NULL_MODELS):
                out.append((m, "BTC" if (i + j) % 2 == 0 else "ETH", t0, 0.0))
    else:
        for i, t0 in enumerate(pd.date_range(FIRST, LAST, freq="24D")):
            for j, (m, b) in enumerate(POWER):
                out.append((m, "BTC" if (i + j) % 2 == 0 else "ETH", t0, b))
    out.sort(key=lambda j: (j[2].value // 10 ** 9 % 7919, j[0], j[1]))      # interleaved: a stopped run has every model
    return out


def main():
    k, n = int(sys.argv[1]), int(sys.argv[2])
    kind = sys.argv[3] if len(sys.argv) > 3 else "null"
    path = os.path.join(HERE, f"loggers_amend3_r2_g2{kind}_w{k}.csv")
    done = set()
    if os.path.exists(path):
        d = pd.read_csv(path, keep_default_na=False)
        done = set(zip(d["model"], d["t0"], d["plant"].astype(float)))
    t_s, m = time.time(), 0
    for model, coin, t0, b in jobs(kind)[k::n]:
        if (model, t0.isoformat(), float(b)) in done:
            continue
        try:
            row = one(model, coin, t0, b, kind)
        except Exception as e:  # noqa: BLE001
            row = {"model": model, "coin": coin, "t0": t0.isoformat(), "plant": b, "seed": SEED,
                   "err": f"{type(e).__name__}: {e} | {traceback.format_exc()[-300:]}"}
            print(row["err"], flush=True)
        pd.DataFrame([row]).reindex(columns=columns()).to_csv(path, mode="a", header=not os.path.exists(path),
                                                              index=False)
        m += 1
        if m % 25 == 0:
            print(f"{kind} w{k}: {m} runs, {time.time() - t_s:.0f}s", flush=True)
    print(f"done {kind} w{k}: {m} runs, {time.time() - t_s:.0f}s", flush=True)


if __name__ == "__main__":
    main()
