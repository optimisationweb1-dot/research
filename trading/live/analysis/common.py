"""Shared pieces of the logger evaluation toolkit: tolerant IO, statistics, time split, prices.

Everything follows trading/research/loggers_prereg.md. numpy + pandas only (ccxt is optional and used
only for BingX klines). No keys are read or needed.
"""
import gzip
import io
import json
import math
import os
import re
import time
import urllib.request
import zipfile
from datetime import datetime, timedelta, timezone

import numpy as np
import pandas as pd

LIVE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STATE = os.environ.get("LIVE_STATE_DIR") or os.path.join(LIVE, "state")
BAR_S = 300
BAR = pd.Timedelta(seconds=BAR_S)
LATENCY = pd.Timedelta(seconds=60)          # a snapshot is usable from the first bar opening >= ts + 60 s
MAX_AGE = pd.Timedelta(minutes=45)          # older snapshots are stale
T_STAR, P_STAR = 3.0, 0.003                 # Bonferroni over <= 17 confirmatory tests
T_CAND, P_CAND = 2.0, 0.05
POWER_Z = 0.8416                            # 80% power
N_PLACEBO, SEED = 1000, 7
COST_ROUND_TRIP = 0.0014
PRIMARY_COINS = ["BTC", "ETH", "SOL"]
ALL_COINS = ("BTC ETH SOL HYPE XRP DOGE BNB ADA AVAX LINK LTC APT ARB ATOM BCH DOT ETC FIL NEAR OP UNI").split()
UA = "research-analysis/1 (python-urllib)"
# Prereg amendment A7 (2026-12-07): ONE confirmatory look per test. A test gets its verdict at the first of these days
# after its folder's T0 at which its pre-registered minimum is met; the daily run before that is exploratory only.
LOOK_DAYS = (120, 180, 240)
LOOK_SETTLE = pd.Timedelta(days=3)          # a look is computed once now >= cutoff + 3 days and prices reach that far
REPLICATION_DAYS = 120                      # CANDIDATE -> one replication look on (cutoff, cutoff + 120 days]
EXPLORATORY = "EXPLORATORY"


# ------------------------------------------------------------------ tolerant IO

def open_text(path):
    """Text handle for plain or .gz files; undecodable bytes are replaced, not fatal."""
    if path.endswith(".gz"):
        return io.TextIOWrapper(gzip.open(path, "rb"), encoding="utf-8", errors="replace")
    return open(path, encoding="utf-8", errors="replace")


def iter_jsonl(path, stats=None):
    """Yield dicts; count and skip truncated / corrupt lines (a file being appended, a killed process,
    a truncated gzip member)."""
    stats = stats if stats is not None else {}
    try:
        with open_text(path) as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    obj = json.loads(line)
                except ValueError:
                    stats["bad_lines"] = stats.get("bad_lines", 0) + 1
                    continue
                if isinstance(obj, dict):
                    stats["lines"] = stats.get("lines", 0) + 1
                    yield obj
                else:
                    stats["bad_lines"] = stats.get("bad_lines", 0) + 1
    except (OSError, EOFError, gzip.BadGzipFile) as e:
        stats["file_errors"] = stats.get("file_errors", 0) + 1
        stats["last_error"] = f"{os.path.basename(path)}: {type(e).__name__}"


def list_files(folder, pattern):
    """Sorted [(path, match)] of files in folder whose name fully matches the regex."""
    if not os.path.isdir(folder):
        return []
    rx = re.compile(pattern)
    out = [(os.path.join(folder, n), rx.fullmatch(n)) for n in sorted(os.listdir(folder))]
    return [(p, m) for p, m in out if m and os.path.isfile(p)]


def folder_bytes(folder):
    total = 0
    for root, _dirs, files in os.walk(folder):
        for n in files:
            try:
                total += os.path.getsize(os.path.join(root, n))
            except OSError:
                pass
    return total


def parse_ts(x):
    """ISO string / epoch -> pandas UTC Timestamp, NaT on garbage."""
    try:
        t = pd.Timestamp(x)
    except (ValueError, TypeError):
        return pd.NaT
    if t is pd.NaT:
        return t
    return t.tz_localize("UTC") if t.tzinfo is None else t.tz_convert("UTC")


def to_utc_index(values):
    return pd.DatetimeIndex(pd.to_datetime(pd.Series(list(values), dtype="object"), utc=True, errors="coerce"))


def fnum(x, default=np.nan):
    try:
        v = float(x)
        return v if math.isfinite(v) else default
    except (TypeError, ValueError):
        return default


def ns(x):
    """Epoch nanoseconds (int64 array) of anything datetime-like; pandas 2 and 3 store different units."""
    if isinstance(x, pd.Series):
        x = pd.DatetimeIndex(x)
    return pd.DatetimeIndex(x).as_unit("ns").asi8


def td_ns(x):
    return int(round(pd.Timedelta(x).total_seconds() * 1e9))


# ------------------------------------------------------------------ coverage

def coverage(ts, expected_step, t0=None, t1=None):
    """ts: sorted DatetimeIndex of snapshots. Returns dict with span, days, largest gap, share of expected."""
    if len(ts) == 0:
        return {"n": 0, "days": 0.0, "coverage": 0.0}
    ts = pd.DatetimeIndex(ts).sort_values()
    t0, t1 = t0 or ts[0], t1 or ts[-1]
    span = max((t1 - t0) / pd.Timedelta(days=1), 0.0)
    gaps = np.diff(ns(ts)) / 1e9 if len(ts) > 1 else np.array([])
    step = pd.Timedelta(expected_step).total_seconds()
    exp_n = span * 86400 / step + 1
    slots = len(np.unique(ns(ts) // int(step * 1e9)))
    by_day = pd.Series(1, index=ts).groupby(ts.floor("1D")).count()
    return {"n": int(len(ts)), "first": ts[0], "last": ts[-1], "days": round(span, 2),
            "coverage": round(min(1.0, slots / max(exp_n, 1)), 3),
            "max_gap_h": round(float(gaps.max()) / 3600, 2) if len(gaps) else 0.0,
            "n_gaps": int((gaps > 2.5 * step).sum()) if len(gaps) else 0,
            "good_days": int((by_day >= 0.8 * 86400 / step).sum()), "n_days": int(len(by_day))}


def split_bounds(t0, t1, embargo=pd.Timedelta(0)):
    """EXP = [t0, t0 + 0.6 * span - embargo), CONF = [t0 + 0.6 * span, t1]."""
    cut = t0 + (t1 - t0) * 0.6
    return cut - embargo, cut


def part_of(times, t0, t1, embargo=pd.Timedelta(0)):
    """Array of 'EXP' / 'CONF' / '' (embargo zone) for event times."""
    exp_end, conf_start = split_bounds(t0, t1, embargo)
    t = pd.DatetimeIndex(times)
    out = np.full(len(t), "", dtype=object)
    out[np.asarray(t < exp_end)] = "EXP"
    out[np.asarray(t >= conf_start)] = "CONF"
    return out


# ------------------------------------------------------------------ statistics

def _cluster_se_mean(x, groups):
    """SE of the mean with cluster-robust variance (same formula as bt.engine.summarize)."""
    x = np.asarray(x, float)
    n = len(x)
    if n < 2:
        return float("nan"), 0
    e = pd.Series(x - x.mean()).groupby(np.asarray(groups)).sum().to_numpy()
    g = len(e)
    if g < 2:
        return float("nan"), g
    return math.sqrt((e ** 2).sum() * g / (g - 1)) / n, g


def mean_stats(x, times):
    """n, mean, sd, naive t, day- and week-clustered t for observations x stamped with `times`."""
    x = np.asarray(x, float)
    t = pd.DatetimeIndex(times)
    ok = np.isfinite(x)
    x, t = x[ok], t[ok]
    n = len(x)
    out = {"n": int(n), "est": float("nan"), "sd": float("nan"), "t": float("nan"), "t_day": float("nan"),
           "t_week": float("nan"), "n_days": 0, "n_weeks": 0}
    if n == 0:
        return out
    m = float(x.mean())
    out["est"] = m
    if n < 3:
        return out
    sd = float(x.std(ddof=1))
    out["sd"] = sd
    out["t"] = m / sd * math.sqrt(n) if sd > 0 else float("nan")
    day = ns(t.floor("1D"))
    week = _week_id(t)
    se_d, gd = _cluster_se_mean(x, day)
    se_w, gw = _cluster_se_mean(x, week)
    out.update(n_days=int(gd), n_weeks=int(gw),
               t_day=m / se_d if se_d and se_d > 0 else float("nan"),
               t_week=m / se_w if se_w and se_w > 0 else float("nan"))
    return out


def _week_id(t):
    iso = pd.DatetimeIndex(t).isocalendar()
    return (iso["year"].to_numpy().astype(np.int64) * 100 + iso["week"].to_numpy().astype(np.int64))


def ols_cluster(X, y, times, col=0, est_only=False):
    """OLS with CR1 cluster-robust SE by UTC day and by ISO week. X: (n, k) WITHOUT constant (added here).
    Returns stats for coefficient `col` of X. est_only=True skips every SE (placebo loops need the estimate only)."""
    X = np.asarray(X, float)
    y = np.asarray(y, float)
    if X.ndim == 1:
        X = X[:, None]
    t = pd.DatetimeIndex(times)
    ok = np.isfinite(y) & np.isfinite(X).all(axis=1)
    X, y, t = X[ok], y[ok], t[ok]
    n = len(y)
    out = {"n": int(n), "est": float("nan"), "t": float("nan"), "t_day": float("nan"), "t_week": float("nan"),
           "n_days": 0, "n_weeks": 0, "sd": float("nan")}
    if n < X.shape[1] + 5:
        return out
    A = np.column_stack([X, np.ones(n)])
    keep = [j for j in range(A.shape[1] - 1) if j == col or np.ptp(A[:, j]) > 0] + [A.shape[1] - 1]
    if col not in keep or np.ptp(A[:, col]) == 0:
        return out
    A = A[:, keep]
    jc = keep.index(col)
    try:
        bread = np.linalg.pinv(A.T @ A)
        beta = bread @ (A.T @ y)
    except np.linalg.LinAlgError:
        return out
    out["est"] = float(beta[jc])
    if est_only:
        return out
    res = y - A @ beta
    k = A.shape[1]
    s2 = float(res @ res) / max(n - k, 1)
    se0 = math.sqrt(max(s2 * bread[jc, jc], 0.0))
    out["t"] = float(beta[jc] / se0) if se0 > 0 else float("nan")
    # sd of the "per-observation contribution" - used for MDE in units of the coefficient
    out["sd"] = se0 * math.sqrt(n)
    for name, grp in (("day", ns(t.floor("1D"))), ("week", _week_id(t))):
        ug, inv = np.unique(grp, return_inverse=True)
        g = len(ug)
        out[f"n_{name}s"] = int(g)
        if g < 3:
            continue
        S = np.zeros((g, k))
        np.add.at(S, inv, A * res[:, None])
        meat = S.T @ S
        V = bread @ meat @ bread * (g / (g - 1)) * ((n - 1) / max(n - k, 1))
        se = math.sqrt(max(V[jc, jc], 0.0))
        out[f"t_{name}"] = float(beta[jc] / se) if se > 0 else float("nan")
    return out


def _betacf(a, b, x, itmax=500, eps=1e-15):
    """Continued fraction of the regularized incomplete beta function (modified Lentz)."""
    tiny = 1e-300
    qab, qap, qam = a + b, a + 1.0, a - 1.0
    c, d = 1.0, 1.0 - qab * x / qap
    d = 1.0 / (d if abs(d) > tiny else tiny)
    h = d
    for m in range(1, itmax + 1):
        m2 = 2 * m
        for aa in (m * (b - m) * x / ((qam + m2) * (a + m2)), -(a + m) * (qab + m) * x / ((a + m2) * (qap + m2))):
            d = 1.0 + aa * d
            d = 1.0 / (d if abs(d) > tiny else tiny)
            c = 1.0 + aa / c
            c = c if abs(c) > tiny else tiny
            h *= d * c
        if abs(d * c - 1.0) < eps:
            break
    return h


def _ibeta(a, b, x):
    """Regularized incomplete beta I_x(a, b)."""
    if x <= 0.0:
        return 0.0
    if x >= 1.0:
        return 1.0
    lbt = math.lgamma(a + b) - math.lgamma(a) - math.lgamma(b) + a * math.log(x) + b * math.log1p(-x)
    if x < (a + 1.0) / (a + b + 2.0):
        return math.exp(lbt) * _betacf(a, b, x) / a
    return 1.0 - math.exp(lbt) * _betacf(b, a, 1.0 - x) / b


def t_sf(t, df):
    """P(T_df > t) for t >= 0 (Student t, numpy-free)."""
    return 0.5 * _ibeta(df / 2.0, 0.5, df / (df + t * t))


_TQ = {}


def t_ppf(q, df):
    """Student-t quantile for q in (0.5, 1) by bisection on t_sf (exact to ~1e-10; cached)."""
    key = (q, int(df))
    if key not in _TQ:
        lo, hi = 0.0, 1.0
        while t_sf(hi, df) > 1.0 - q and hi < 1e8:
            lo, hi = hi, hi * 2.0
        for _ in range(200):
            mid = 0.5 * (lo + hi)
            if t_sf(mid, df) > 1.0 - q:
                lo = mid
            else:
                hi = mid
            if hi - lo < 1e-12 * max(1.0, hi):
                break
        _TQ[key] = 0.5 * (lo + hi)
    return _TQ[key]


# Amendment A9 (F1, 2026-12-07): a cluster-robust t with G clusters is compared with Student-t(G-1) critical values,
# never below the Bonferroni normal values 3.0 / 2.0; the week-clustered t decides only when the part has >= 20 weeks
# (at the looks of days 120/180/240 the CONF part has 7-14 weeks, so the day-clustered t decides).
WEEK_MIN = 20
Q_STAR, Q_CAND = 1 - P_STAR / 2, 1 - P_CAND / 2          # 0.9985 / 0.975, two-sided


def decision_t(st):
    """A9: week-clustered t when the part has >= WEEK_MIN weeks, otherwise day-clustered (before A9: >= 8 weeks)."""
    if st.get("n_weeks", 0) >= WEEK_MIN and np.isfinite(st.get("t_week", np.nan)):
        return st["t_week"], "week"
    if np.isfinite(st.get("t_day", np.nan)):
        return st["t_day"], "day"
    return st.get("t", float("nan")), "naive"


def t_crit(st, which=None):
    """A9 critical values for the deciding t of part `st`: (t_confirm, t_candidate, G). G = clusters actually used
    (weeks / days / observations for the naive t); G < 3 -> infinite (no verdict can pass)."""
    if which is None:
        which = decision_t(st)[1]
    g = int(st.get({"week": "n_weeks", "day": "n_days"}.get(which, "n"), 0) or 0)
    if g < 3:
        return float("inf"), float("inf"), g
    return max(T_STAR, t_ppf(Q_STAR, g - 1)), max(T_CAND, t_ppf(Q_CAND, g - 1)), g


def norm_p(t):
    if t is None or not np.isfinite(t):
        return float("nan")
    return float(math.erfc(abs(t) / math.sqrt(2)))


def bh_q(p):
    """Benjamini-Hochberg q-values (NaN stays NaN)."""
    p = np.asarray(p, float)
    q = np.full(len(p), np.nan)
    ok = np.flatnonzero(np.isfinite(p))
    if len(ok) == 0:
        return q
    order = ok[np.argsort(p[ok])]
    m = len(order)
    adj = p[order] * m / np.arange(1, m + 1)
    adj = np.minimum.accumulate(adj[::-1])[::-1]
    q[order] = np.minimum(adj, 1.0)
    return q


def mde(n_eff, sd):
    """Minimal detectable effect at |t| >= T_STAR with 80% power, given n_eff independent observations."""
    if not n_eff or n_eff < 2 or not np.isfinite(sd):
        return float("nan")
    return (T_STAR + POWER_Z) * sd / math.sqrt(n_eff)


def shift_offsets(n, min_shift, n_draws=N_PLACEBO, seed=SEED):
    """Circular-shift offsets in [min_shift, n - min_shift] (amendment A9, F2): ALL distinct admissible offsets when
    there are at most n_draws of them (exact enumeration), otherwise n_draws distinct offsets drawn without
    replacement (seed 7). Empty if the series is too short. The smallest attainable placebo p is 1 / (1 + len)."""
    D = n - 2 * min_shift + 1
    if D < 2:
        return np.array([], dtype=int)
    if D <= n_draws:
        return np.arange(min_shift, n - min_shift + 1)
    rng = np.random.default_rng(seed)
    return np.sort(rng.choice(D, size=n_draws, replace=False)) + min_shift


def placebo_p(obs, draws, min_draws=20):
    """(1 + #{|draw| >= |obs|}) / (1 + #draws). Needs >= min_draws finite draws (A9: 20, so that an exact enumeration
    of few circular shifts still gives p; its floor is reported as p_floor)."""
    draws = np.asarray(draws, float)
    draws = draws[np.isfinite(draws)]
    if not np.isfinite(obs) or len(draws) < min_draws:
        return float("nan")
    return float((1 + (np.abs(draws) >= abs(obs)).sum()) / (1 + len(draws)))


def p_floor(draws):
    """Smallest p a placebo with these draws can give: 1 / (1 + #finite draws)."""
    k = int(np.isfinite(np.asarray(draws, float)).sum())
    return 1.0 / (1 + k) if k else float("nan")


def verdict(full, exp, conf, min_ok, econ_ok, need=None):
    """Pre-registered decision table, evaluated top-down. Each of full/exp/conf: dict with est, t_day, t_week,
    n_days, n_weeks, p (placebo p, only conf needs it) and p_floor (smallest attainable p of that placebo).
    Amendment A9: critical values from Student-t(G-1) (t_crit, F1); when the placebo cannot reach 0.003
    (p_floor > 0.003: e.g. W1/W2 with 43 distinct shifts at day 120) CONFIRMED_STAT needs the smallest attainable p
    (the observed statistic beats every placebo draw) and the size rests on the t condition (F2)."""
    if not min_ok:
        return "INSUFFICIENT", need or "sample below the pre-registered minimum"
    tf, _ = decision_t(full)
    tc, which = decision_t(conf)
    t_conf, t_cand, g = t_crit(conf, which)
    same = np.isfinite(exp.get("est", np.nan)) and np.isfinite(conf.get("est", np.nan)) and \
        np.sign(exp["est"]) == np.sign(conf["est"]) and exp["est"] != 0
    pc = conf.get("p", float("nan"))
    fl = conf.get("p_floor", float("nan"))
    p_need = max(P_STAR, fl) if np.isfinite(fl) else P_STAR
    if same and np.isfinite(tc) and abs(tc) >= t_conf and np.isfinite(pc) and pc <= p_need + 1e-12 and econ_ok:
        return "CONFIRMED_STAT", (f"CONF |t_{which}| >= {t_conf:.2f} (t crit, {g} clusters), placebo p <= {p_need:.4f}"
                                  + (" (placebo floor above 0.003: decided by t)" if p_need > P_STAR else ""))
    if same and np.isfinite(tc) and abs(tc) >= t_cand and np.isfinite(pc) and pc <= P_CAND:
        return "CANDIDATE", (f"CONF |t_{which}| >= {t_cand:.2f} (t crit, {g} clusters), placebo p <= {P_CAND}; "
                             "Bonferroni not passed")
    if not same:
        return "NO_EFFECT", "sign differs between EXP and CONF"
    if not np.isfinite(tf) or abs(tf) < T_CAND:
        return "NO_EFFECT", "|t| < 2 on the full sample"
    return "NO_EFFECT", "not confirmed on CONF"


PREREG = os.path.join(os.path.dirname(LIVE), "research", "loggers_prereg.md")
HASHED = ("common.py", "gex_eval.py", "whales_eval.py", "liq_eval.py", "run_all.py")


def code_hashes():
    """A9 (F6): sha256 of the pre-registration and of the analysis code that decides the verdicts. Frozen with every
    look and printed in the report, so a later code change is visible next to the verdicts it did not produce."""
    import hashlib
    out = {}
    here = os.path.dirname(os.path.abspath(__file__))
    for name, path in [("loggers_prereg.md", PREREG)] + [(f"live/analysis/{n}", os.path.join(here, n)) for n in HASHED]:
        try:
            with open(path, "rb") as f:
                out[name] = hashlib.sha256(f.read()).hexdigest()
        except OSError:
            out[name] = "missing"
    return out


# Amendment A9, second round (A9.9-A9.12) and its continuation (A9.15-A9.20, rules A9r3, 2026-12-07; A9.21-A9.26, rules
# A9r4, 2026-12-08). RULES is stored with every look and replication. A frozen look WITHOUT a marker (or with one of
# PRE_A9R2_RULES) was computed by code before A9r2 and is recomputed once on the same cutoff (A9.10 / A9.17); a look with
# any other marker (e.g. A9r2 or A9r3 under A9r4) stays frozen and is recorded as a deviation (A9.17, F15).
RULES = "A9r4"
PRE_A9R2_RULES = ("A7", "A8", "A9", "A9r1")   # labels of rule sets before the marker existed (code never wrote them)
BASELINE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "A9_BASELINE.sha256")
REP_DAYS = (120, 180, 240)                  # A9.9: replication window (cutoff, cutoff + d]; 180 / 240 only if the minimum
HIDE_DAYS = 10                              # A9.12: CONF numbers of the exploratory pass are hidden from look day - 10


def baseline_hashes(path=None):
    """A9.10: the frozen sha256 of the prereg and the five analysis files (sha256sum format, paths relative to trading/),
    keyed like code_hashes(). {} when the file is missing or unreadable."""
    out = {}
    try:
        with open(path or BASELINE) as f:
            for line in f:
                parts = line.strip().split()
                if len(parts) != 2 or len(parts[0]) != 64:
                    continue
                name = parts[1].lstrip("*")
                out["loggers_prereg.md" if name.endswith("loggers_prereg.md") else name] = parts[0]
    except OSError:
        return {}
    return out


def hash_diff(hashes, ref):
    """Names whose sha256 differs between two code_hashes()-like dicts (missing keys count as different)."""
    keys = sorted(set(hashes) | set(ref))
    return [k for k in keys if hashes.get(k) != ref.get(k)]


def final_verdict(look, rep=None):
    """A9.9 (F9): final verdict of one test. look: (verdict, CONF estimate) of the scheduled look; rep: (verdict, CONF
    estimate) of its replication look, or None while the replication is pending. Returns (verdict, why, pending);
    A9.18 (F16): verdict 'PENDING' while a CONFIRMED_STAT / CANDIDATE of the look waits for its replication."""
    v, est = look
    if v not in ("CONFIRMED_STAT", "CANDIDATE"):
        return v, "final at the look", False
    if rep is None:                                       # A9.18 (F16): no final verdict while the replication is due
        return "PENDING", f"look verdict {v} - waits for the replication look (A9.9)", True
    rv, rest = rep
    same = est is not None and rest is not None and np.isfinite(est) and np.isfinite(rest) and est != 0 and \
        np.sign(rest) == np.sign(est)
    if rv == "INSUFFICIENT":
        return "INSUFFICIENT", "replication minimum not met by day 240 after the cutoff (A9.9)", False
    if v == "CONFIRMED_STAT":
        if rv in ("CONFIRMED_STAT", "CANDIDATE") and same:
            return "CONFIRMED_STAT", f"replicated: {rv} with the same sign on new data (A9.9)", False
        return "NO_EFFECT", f"not replicated: replication {rv}{'' if same else ', other sign'} (A9.9)", False
    if rv == "CONFIRMED_STAT" and same:
        return "CONFIRMED_STAT", "CANDIDATE confirmed on new data with the same sign (A9.9)", False
    if rv == "CANDIDATE" and same:
        return "CANDIDATE", "CANDIDATE again on new data - not a result (A9.9)", False
    return "NO_EFFECT", f"not replicated: replication {rv}{'' if same else ', other sign'} (A9.9)", False


def explore_label(verdict):
    """A7: before the scheduled look a run can say INSUFFICIENT or EXPLORATORY - never CANDIDATE / CONFIRMED_STAT."""
    return verdict if verdict == "INSUFFICIENT" else EXPLORATORY


def look_schedule(t0):
    """[(day, cutoff, compute_after)] for a folder whose first usable record is t0."""
    t0 = pd.Timestamp(t0)
    return [(d, t0 + pd.Timedelta(days=d), t0 + pd.Timedelta(days=d) + LOOK_SETTLE) for d in LOOK_DAYS]


# ------------------------------------------------------------------ misc helpers

def us_market_open_delayed(ts):
    """CBOE 15-min delayed quotes are moving: Mon-Fri 09:45-16:15 New York (US DST rule; holidays unknown)."""
    def nth_sunday(year, month, n):
        d = datetime(year, month, 1)
        d += timedelta(days=(6 - d.weekday()) % 7)
        return d + timedelta(days=7 * (n - 1))
    naive = pd.Timestamp(ts).tz_convert("UTC").tz_localize(None).to_pydatetime()
    dst = nth_sunday(naive.year, 3, 2) + timedelta(hours=7) <= naive < nth_sunday(naive.year, 11, 1) + timedelta(hours=6)
    ny = naive - timedelta(hours=4 if dst else 5)
    return ny.weekday() < 5 and (9, 45) <= (ny.hour, ny.minute) <= (16, 15)


def asof_index(snap_ts, bar_ts, latency=LATENCY, max_age=MAX_AGE):
    """For each bar open time: index of the latest snapshot with ts + latency <= bar open and age <= max_age,
    else -1. Both inputs must be sorted DatetimeIndex."""
    s = ns(snap_ts) + td_ns(latency)
    b = ns(bar_ts)
    idx = np.searchsorted(s, b, side="right") - 1
    ok = idx >= 0
    age = np.where(ok, b - s[np.clip(idx, 0, None)], np.iinfo(np.int64).max)
    idx[~ok | (age > td_ns(max_age) - td_ns(latency))] = -1
    return idx


def fmt(x, nd=2, pct=False):
    if x is None or (isinstance(x, float) and not np.isfinite(x)):
        return "n/a"
    if pct:
        return f"{100 * x:+.{nd}f}%"
    return f"{x:.{nd}f}"


def need_days_msg(need_days, why):
    return f"insufficient data: need {max(1, int(math.ceil(need_days)))} more days ({why})"


# ------------------------------------------------------------------ prices

class Prices:
    """5m USDT-perp candles per base coin, indexed by bar OPEN time (UTC).
    source: 'auto' (cache -> BingX -> data.binance.vision -> bt cache), 'bingx', 'vision', 'local', 'dir:<path>',
    'none'. 'dir:<path>' reads <path>/<BASE>.csv[.gz] with columns ts,open,high,low,close[,volume] (synthetic tests)."""

    def __init__(self, source="auto", cache_dir=None, log=None):
        self.source = source
        self.cache_dir = cache_dir or os.path.join(STATE, "analysis_cache")
        self.mem = {}
        self.tried = {}
        self.used = {}
        self.notes = []
        self.log = log or (lambda *_a: None)
        self._ex = None

    # -- public
    def get(self, base, start, end):
        key = base
        start, end = pd.Timestamp(start).floor("5min"), pd.Timestamp(end).floor("5min")
        if not (self.source.startswith("dir:") or self.source == "none"):
            end = min(end, pd.Timestamp.now(tz="UTC").floor("5min") - BAR)      # never ask for bars that do not exist yet
        df = self.mem.get(key)
        tried = self.tried.get(key)
        have = df is not None and len(df) and df.index[0] <= start + BAR and df.index[-1] >= end - 2 * BAR
        if not have and not (tried and tried[0] <= start and tried[1] >= end):
            lo = min(start, tried[0]) if tried else start
            hi = max(end, tried[1]) if tried else end
            df = self._load(base, lo, hi)
            self.mem[key] = df
            self.tried[key] = (lo, hi)
        if df is None or len(df) == 0:
            return pd.DataFrame(columns=["open", "high", "low", "close", "volume"],
                                index=pd.DatetimeIndex([], tz="UTC"))
        out = df[(df.index >= start) & (df.index <= end)]
        grid = pd.date_range(out.index[0], out.index[-1], freq="5min") if len(out) else out.index
        return out.reindex(grid)

    # -- sources
    def _load(self, base, start, end):
        src = self.source
        if src == "none":
            return None
        if src.startswith("dir:"):
            df = self._from_dir(src[4:], base)
            self._mark(base, "dir")
            return df
        df = self._cache_read(base)
        # BingX serves only ~45-60 days of 5m history (measured 2026-12-07), so in auto mode the history comes
        # from data.binance.vision (published with a 1-2 day lag) and BingX fills the most recent days.
        order = {"auto": ["vision", "bingx", "local"], "bingx": ["bingx"], "vision": ["vision"],
                 "local": ["local"]}.get(src, ["vision", "bingx", "local"])
        for name in order:
            for lo, hi in self._missing(df, start, end):
                try:
                    new = getattr(self, "_from_" + name)(base, lo, hi)
                except Exception as e:  # noqa: BLE001 - any source may be unreachable; try the next one
                    self.notes.append(f"prices {base}: {name} failed ({type(e).__name__}: {str(e)[:80]})")
                    new = None
                if new is not None and len(new):
                    new = new[(new.index >= lo) & (new.index <= hi)]
                if new is not None and len(new):
                    self._mark(base, name)
                    df = new if df is None or not len(df) else \
                        pd.concat([df[~df.index.isin(new.index)], new]).sort_index()
        if df is not None and len(df):
            self._cache_write(base, df)
            left = self._missing(df, start, end)
            if left:
                self.notes.append(f"prices {base}: not covered " +
                                  ", ".join(f"{lo:%m-%d %H:%M}..{hi:%m-%d %H:%M}" for lo, hi in left))
        else:
            self.notes.append(f"prices {base}: no source returned data")
        return df

    def _mark(self, base, name):
        have = self.used.get(base, "").split("+") if self.used.get(base) else []
        if name not in have:
            self.used[base] = "+".join(have + [name])

    @staticmethod
    def _missing(df, start, end):
        if df is None or not len(df):
            return [(start, end)]
        out = []
        if df.index[0] > start + BAR:
            out.append((start, df.index[0] - BAR))
        if df.index[-1] < end - 2 * BAR:
            out.append((df.index[-1] + BAR, end))
        return out

    def _cache_path(self, base):
        return os.path.join(self.cache_dir, f"px_{base}_5m.csv.gz")

    def _cache_read(self, base):
        p = self._cache_path(base)
        if not os.path.exists(p):
            return None
        try:
            df = pd.read_csv(p, index_col=0)
            df.index = pd.to_datetime(df.index, utc=True)
            self._mark(base, "cache")
            return df[~df.index.duplicated(keep="last")].sort_index()
        except Exception:  # noqa: BLE001 - corrupt cache: rebuild
            return None

    def _cache_write(self, base, df):
        try:
            os.makedirs(self.cache_dir, exist_ok=True)
            # never cache the still-forming bar
            done = df[df.index + BAR <= pd.Timestamp.now(tz="UTC")]
            done.to_csv(self._cache_path(base), compression="gzip")
        except Exception as e:  # noqa: BLE001
            self.notes.append(f"prices {base}: cache write failed ({type(e).__name__})")

    @staticmethod
    def _from_dir(folder, base):
        for name in (f"{base}.csv.gz", f"{base}.csv"):
            p = os.path.join(folder, name)
            if os.path.exists(p):
                df = pd.read_csv(p)
                df.index = pd.to_datetime(df.pop("ts"), utc=True)
                return df.sort_index()
        return None

    def _from_bingx(self, base, start, end):
        import ccxt
        if self._ex is None:
            ex = ccxt.bingx({"options": {"defaultType": "swap"}, "enableRateLimit": True})
            if os.environ.get("CA_BUNDLE"):          # proxied sandboxes only; TLS is still verified
                ex.validateServerSsl = os.environ["CA_BUNDLE"]
            self._ex = ex
        sym = f"{base}/USDT:USDT"
        step = BAR_S * 1000
        lo_ms, hi = int(start.timestamp() * 1000), int(end.timestamp() * 1000) + step
        rows = []
        for _ in range(400):                         # walk backwards: BingX returns the LAST <= 1000 bars of a window
            if hi <= lo_ms:
                break
            lo = max(lo_ms, hi - 1000 * step)
            for attempt in (1, 2, 3):                # BingX answers "try again later" under bursts
                try:
                    part = self._ex.fetch_ohlcv(sym, "5m", since=lo, limit=1000, params={"until": hi - 1})
                    break
                except Exception:  # noqa: BLE001
                    if attempt == 3:
                        raise
                    time.sleep(2.0 * attempt)
            part = [r for r in part if lo <= r[0] < hi]
            if not part:
                break                                # older than the exchange keeps
            rows += part
            hi = lo
        if not rows:
            return None
        df = pd.DataFrame(rows, columns=["ts", "open", "high", "low", "close", "volume"]).drop_duplicates("ts")
        df.index = pd.to_datetime(df.pop("ts"), unit="ms", utc=True)
        df.index.name = None
        return df.sort_index()

    @staticmethod
    def _vision_zip(url):
        req = urllib.request.Request(url, headers={"User-Agent": UA})
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                raw = r.read()
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return None
            raise
        z = zipfile.ZipFile(io.BytesIO(raw))
        df = pd.read_csv(z.open(z.namelist()[0]), header=None)
        if not str(df.iloc[0, 0]).isdigit():
            df = df.iloc[1:]
        df = df.iloc[:, :6].astype(float)
        df.columns = ["ts", "open", "high", "low", "close", "volume"]
        df.index = pd.to_datetime(df.pop("ts").astype("int64"), unit="ms", utc=True)
        df.index.name = None
        return df

    def _from_vision(self, base, start, end):
        sym = f"{base}USDT"
        root = "https://data.binance.vision/data/futures/um"
        parts = []
        now_m = pd.Timestamp.now(tz="UTC").strftime("%Y-%m")
        for m in pd.period_range(start.tz_localize(None), end.tz_localize(None), freq="M"):
            ms = str(m)
            got = self._vision_zip(f"{root}/monthly/klines/{sym}/5m/{sym}-5m-{ms}.zip") if ms < now_m else None
            if got is not None:
                parts.append(got)
                continue
            d0 = max(m.start_time.tz_localize("UTC"), start.floor("1D"))
            d1 = min(m.end_time.tz_localize("UTC"), end)
            for d in pd.date_range(d0, d1, freq="1D"):
                got = self._vision_zip(f"{root}/daily/klines/{sym}/5m/{sym}-5m-{d:%Y-%m-%d}.zip")
                if got is not None:
                    parts.append(got)
        if not parts:
            return None
        df = pd.concat(parts)
        df.index.name = None
        return df[~df.index.duplicated(keep="last")].sort_index()

    @staticmethod
    def _from_local(base, start, end):
        p = os.path.join(os.path.dirname(LIVE), "data", "klines", "5m", f"{base}USDT.parquet")
        if not os.path.exists(p):
            return None
        df = pd.read_parquet(p, columns=["open_time", "open", "high", "low", "close", "volume"])
        df.index = pd.to_datetime(df.pop("open_time"), unit="ms", utc=True)
        df.index.name = None
        return df[(df.index >= start) & (df.index <= end)]


def price_arrays(df):
    """(index, open, high, low, close) numpy views with NaN for missing bars."""
    return (df.index, df["open"].to_numpy(float), df["high"].to_numpy(float), df["low"].to_numpy(float),
            df["close"].to_numpy(float))


def utcnow():
    return datetime.now(timezone.utc)
