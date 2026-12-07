"""Binance Vision `metrics` archive: detect the timestamp convention per day and build a
harmonized copy that emulates the archive as it was downloaded in September 2026.

FINDING (2026-12-07, re-downloaded archive; see results/forward_test.md, section "Данные"):
the 5-minute metrics rows are stamped in two different ways depending on the date:
    'T' (start-stamped): the row stamped T describes the window [T, T+5min)
    'E' (end-stamped)  : the row stamped T describes the window [T-5min, T)
detected per symbol and day from the correlation of log(sum_taker_long_short_vol_ratio) with the
taker buy/sell ratio of the 5m kline opened at T (-> 'T') or at T-5min (-> 'E'); the correlation
is ~1.00 for the right alignment and ~0.1 for the wrong one.
    re-downloaded archive : E 2024-01-01..2025-09-16, T 2025-09-17..09-30, E 2025-10-01..2026-02-04,
                            T 2026-02-05..2026-11-15, E from 2026-11-16
    September 2026 cache  : E until 2024-03-03, T from 2024-03-04 to 2026-08-31.
Why: Binance writes the daily files end-stamped since 2026-11-16 and has been REGENERATING the
historical files (2024-03-04 onwards) in the new convention since 2026-11-16; on 2026-12-07 the
regeneration had reached 2025-09-18 and 2026-02-08 and was still running (HTTP Last-Modified of
the files, results/forward_metrics_headers.json). Files up to 2024-03-03 are the 2024 originals
(end-stamped then and now). With the September convention restored the September IS and OOS
numbers of the metrics-based strategies are reproduced exactly. With the strategies' fixed
6-minute lag neither convention looks ahead; under 'E' the snapshot used at a bar close is simply
5 minutes older. A later re-download will contain more 'E' days - the detection below is
data-driven, so the harmonized copy stays the same.

harmonize(): on every day flagged 'E' from 2024-03-04 on, shift the stamps by -5 minutes, so the
whole history follows the convention the frozen backtests were run with (September 2026 cache).
Writes trading/data/forward/harm_root/ (gitignored): metrics/*.parquet + symlinks to klines,
funding, dvol. Use it by setting bt.data.ROOT before running a strategy (forward_run --variant harm).

    python3 -m strategies.forward_metrics_harmonize          # build + print the convention map
"""
import json
import os
import sys

import numpy as np
import pandas as pd

import bt.data as D

SRC = D.ROOT
ALT = os.path.join(SRC, "forward", "harm_root")
OLD_CACHE_T_FROM = pd.Timestamp("2024-03-04", tz="UTC")   # first regenerated daily file (Last-Modified)
RESULTS = os.path.join(os.path.dirname(SRC), "results")


def day_flags(symbol):
    """Series indexed by UTC day: 'T', 'E' or '?' (undetermined)."""
    k = pd.read_parquet(os.path.join(SRC, "klines", "5m", f"{symbol}.parquet"), columns=["open_time", "volume", "buy_vol"])
    k.index = pd.to_datetime(k["open_time"], unit="ms", utc=True)
    k = k[k.index >= pd.Timestamp("2023-12-31", tz="UTC")]
    kr = np.log(k["buy_vol"] / (k["volume"] - k["buy_vol"])).replace([np.inf, -np.inf], np.nan)
    m = pd.read_parquet(os.path.join(SRC, "metrics", f"{symbol}.parquet")).set_index("ts")
    tr = np.log(m["sum_taker_long_short_vol_ratio"].where(m["sum_taker_long_short_vol_ratio"] > 0))
    km5 = kr.copy()
    km5.index = km5.index + pd.Timedelta(minutes=5)          # kline opened at T-5, aligned to stamp T
    j = pd.concat([tr.rename("t"), kr.rename("k0"), km5.rename("km5")], axis=1, join="inner").dropna()
    g = j.groupby(j.index.floor("D"))
    c0 = g.apply(lambda d: d["t"].corr(d["k0"]))
    c5 = g.apply(lambda d: d["t"].corr(d["km5"]))
    f = np.where((c0 > 0.8) & (c5 < 0.5), "T", np.where((c5 > 0.8) & (c0 < 0.5), "E", "?"))
    return pd.Series(f, index=c0.index), c0, c5


def runs(flags):
    r = (flags != flags.shift()).cumsum()
    return [(g.iloc[0], str(g.index[0].date()), str(g.index[-1].date()), int(len(g))) for _, g in flags.groupby(r)]


def harmonize(symbol, flags):
    m = pd.read_parquet(os.path.join(SRC, "metrics", f"{symbol}.parquet"))
    f = flags.replace("?", np.nan).ffill().bfill()
    day = m["ts"].dt.floor("D")
    e = (day.map(f).fillna("T").to_numpy() == "E") & (m["ts"] >= OLD_CACHE_T_FROM).to_numpy()
    m.loc[e, "ts"] = m.loc[e, "ts"] - pd.Timedelta(minutes=5)
    m = m.drop_duplicates("ts", keep="last").sort_values("ts")
    os.makedirs(os.path.join(ALT, "metrics"), exist_ok=True)
    m.to_parquet(os.path.join(ALT, "metrics", f"{symbol}.parquet"), index=False)
    return int(e.sum())


def main():
    os.makedirs(ALT, exist_ok=True)
    for sub in ("klines", "funding", "dvol"):
        p = os.path.join(ALT, sub)
        if not os.path.exists(p):
            os.symlink(os.path.join(SRC, sub), p)
    out = {"note": __doc__.split("harmonize():")[0].strip(), "symbols": {}}
    allf = {}
    for s in D.SYMBOLS + D.HOLDOUT:
        f, c0, c5 = day_flags(s)
        allf[s] = f
        n = harmonize(s, f)
        out["symbols"][s] = {"runs": runs(f.replace("?", np.nan).ffill().bfill()), "undetermined_days": int((f == "?").sum()),
                             "rows_shifted": n}
        print(s, out["symbols"][s]["runs"], "undetermined", out["symbols"][s]["undetermined_days"], "shifted rows", n, flush=True)
    F = pd.DataFrame(allf)
    out["share_of_days_all_symbols_agree"] = round(float((F.nunique(axis=1) == 1).mean()), 4)
    with open(os.path.join(RESULTS, "forward_metrics_convention.json"), "w") as fh:
        json.dump(out, fh, indent=1)
    return 0


if __name__ == "__main__":
    sys.exit(main())
