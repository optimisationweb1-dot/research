"""Engine strategies for the evidence_h1_h3 study (Stage 2). Pre-registration: research/evidence_h1_h3_prereg.md.

Both follow the bt.engine contract: the decision at the close of bar t uses only rows <= t, the entry
is the open of bar t+1. The exit is by time (pass max_hold to bt.engine.simulate, see hold_bars());
the stop is deliberately wide (3 sigma of the holding-period move) so that the time exit decides.

    h1_fade   5m bars. On expiry days of the chosen class, at the close of the 07:55 UTC bar (08:00:00),
              fade the 07:00-08:00 move if it is at least k sigma. Hold `hold_min` minutes.
    h3_qflow  1m bars. At the close of the first minute of every quarter hour: rolling sum of the signed
              taker imbalance of the last M quarter-hour opening minutes, scaled by its trailing 30-day
              standard deviation; trade in its direction when |scaled sum| >= k. Hold `hold_h` hours.
"""
import numpy as np
import pandas as pd

from .evidence_h1_h3_common import ns

_CAL = {}


def _expiry_class(idx, calendar):
    """Deribit expiry class (D/W/M/Q, NaN if none) of each bar's UTC date. Known in advance: built
    from the listed instruments, not from prices."""
    if calendar not in _CAL:
        from .options_expiry_calendar import load_calendar
        cal = load_calendar(calendar)
        _CAL[calendar] = dict(zip(ns(cal["date"]), cal["cls"]))
    return pd.Series(ns(idx.floor("1D")), index=idx).map(_CAL[calendar])


def h1_fade(df, hold_min=60, k=1.0, cls="FRI", pre_min=60, stop_mult=3.0, calendar="BTC"):
    idx = df.index
    c, o = df["close"], df["open"]
    nb = pre_min // 5
    sig5 = np.log(c / c.shift(1)).rolling(288, min_periods=288).std().shift(12)   # ends at the 06:55 bar
    start_ok = pd.Series(idx, index=idx).shift(nb - 1) == (idx - pd.Timedelta(minutes=pre_min - 5))
    z = np.log(c / o.shift(nb - 1)) / (sig5 * np.sqrt(nb))                         # C[07:55] vs O[08:00 - pre]
    ec = _expiry_class(idx, calendar)
    in_cls = {"ALL": ec.notna(), "FRI": ec.isin(["W", "M", "Q"]), "MQ": ec.isin(["M", "Q"])}[cls]
    dec = (idx.hour == 7) & (idx.minute == 55) & in_cls.to_numpy() & start_ok.to_numpy()
    sig = pd.DataFrame(index=idx)
    s = np.where(dec & (z.abs() >= k).to_numpy(), -np.sign(z), 0.0)
    sig["signal"] = np.nan_to_num(s)
    width = stop_mult * sig5 * np.sqrt(hold_min / 5)
    sig["stop"] = c * (1 - sig["signal"] * width)
    sig["target"] = np.nan
    return sig


def h3_qflow(df, M=12, hold_h=8, k=1.0, stop_mult=3.0):
    idx = df.index
    c, vol = df["close"], df["volume"]
    q = ((2.0 * df["buy_vol"] - vol) / vol).where(vol > 0, 0.0)
    isq = (idx.minute % 15) == 0
    qq = q[isq]
    s = qq.rolling(M, min_periods=M).sum()
    z = (s / s.rolling(2880, min_periods=960).std().shift(1)).reindex(idx)
    sig1 = np.log(c / c.shift(1)).rolling(1440, min_periods=1440).std()
    sig = pd.DataFrame(index=idx)
    sig["signal"] = np.nan_to_num(np.where((z.abs() >= k).to_numpy(), np.sign(z), 0.0))
    width = stop_mult * sig1 * np.sqrt(hold_h * 60.0)
    sig["stop"] = c * (1 - sig["signal"] * width)
    sig["target"] = np.nan
    return sig


def hold_bars(fn, params):
    """max_hold for bt.engine.simulate: exit at the open of the bar `hold` after the entry bar."""
    if fn is h1_fade:
        return int(params.get("hold_min", 60)) // 5
    return int(params.get("hold_h", 8)) * 60
