"""verify_loggers_amend3_r2: truncation / look-ahead test of the REAL family evaluate under rules A9r4.
For each world and cutoff c (look days 120 / 180 / 240 after T0):
  A = evaluate(cutoff=c) with the full world and prices to T0 + 370 d
  B = evaluate(cutoff=c) with the world physically cut at c and prices cut at c + 3 d (LOOK_SETTLE)
  D = evaluate(cutoff=c) with the world after c REPLACED by another seed's world and prices after c + 1 d scrambled
      (5m returns randomly permuted)            -> must equal A for every primary and secondary test
  R = replication evaluate(cutoff=c+120, start=c) with data before c - 10 d replaced (other seed): may differ only via
      trailing windows (reported, not a failure)
Positive control: evaluate(cutoff=None) on the full world (uses data after c) must differ from A in some test.
Compared: verdict and the conf / exp / full est, t_day, t_week, p of every test; equality to 1e-12.
    cd trading && OPENBLAS_NUM_THREADS=1 nice -n 15 python3 results/verify_loggers_amend3_r2_trunc.py
-> results/verify_loggers_amend3_r2_trunc.json"""
import json, math, os, sys, tempfile
import numpy as np, pandas as pd
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import verify_loggers_amend3_r2_lib as A  # noqa: E402

V, C, R, G, W, L = A.V, A.C, A.R, A.G, A.W, A.L
DAY = pd.Timedelta(days=1)
KEYS = ("est", "t_day", "t_week", "p", "n")


def sig(r):
    out = {}
    for t in r["tests"] + r.get("secondary", []):
        row = [t.get("verdict")]
        for part in ("full", "exp", "conf"):
            st = t.get(part) or {}
            row += [st.get(k) for k in KEYS]
        out[t["id"]] = row
    return out


def same(a, b):
    bad = []
    for k in sorted(set(a) | set(b)):
        x, y = a.get(k), b.get(k)
        if x is None or y is None or len(x) != len(y):
            bad.append(k)
            continue
        for u, v in zip(x, y):
            if isinstance(u, float) or isinstance(v, float):
                u = float("nan") if u is None else float(u)
                v = float("nan") if v is None else float(v)
                if not ((math.isnan(u) and math.isnan(v)) or abs(u - v) <= 1e-12 * max(1, abs(u))):
                    bad.append(k)
                    break
            elif u != v:
                bad.append(k)
                break
    return bad


class CutPrices(V.AliasPrices):
    def __init__(self, alias, a, b, cut=None, scramble_after=None, seed=0):
        super().__init__(alias, a, b)
        for k, p in self.frames.items():
            if cut is not None:
                self.frames[k] = p[p.index < cut]
            if scramble_after is not None:
                q = p.copy()
                m = np.asarray(q.index >= scramble_after)
                rng = np.random.default_rng(seed)
                for col in ("open", "high", "low", "close"):
                    lr = np.log(q[col]).diff().to_numpy().copy()
                    seg = lr[m].copy()
                    rng.shuffle(seg)
                    lr[m] = seg
                    lv = np.log(q[col].to_numpy()).copy()
                    i0 = np.flatnonzero(m)[0]
                    lv[i0:] = lv[i0 - 1] + np.nancumsum(lr[i0:])
                    vals = q[col].to_numpy().copy()
                    vals[i0:] = np.exp(lv[i0:])          # bars before scramble_after stay bit-identical
                    q[col] = vals
                self.frames[k] = q


def world(fam, seed, t0):
    if fam == "gex":
        df = A.g_world("dd1", "hilo7", ("BTC", 1.0), t0, 370, seed)
        return df, {"BTC": ("BTC", 1.0)}
    if fam == "liq":
        return A.l_world("rnd", ("BTC", "ETH", "SOL"), t0, 370, seed)
    return V.w_world("wmom", ("BTC", "ETH", "SOL"), t0, 370, seed)


def splice(fam, w1, w2, c, after=True):
    """w1 before c (after=True) / from c on (after=False), the rest from w2."""
    if fam == "gex":
        return pd.concat([w1[w1.index < c], w2[w2.index >= c]]) if after else pd.concat([w2[w2.index < c], w1[w1.index >= c]])
    if fam == "liq":
        x = pd.concat([w1[w1["t"] < c], w2[w2["t"] >= c]]) if after else pd.concat([w2[w2["t"] < c], w1[w1["t"] >= c]])
        x = x.reset_index(drop=True)
        for col in ("exchange", "symbol", "side"):
            x[col] = pd.Categorical(x[col].astype(str), categories=sorted(x[col].astype(str).unique()))
        return x
    m = np.asarray(pd.DatetimeIndex(w1["ts"]) < c) if after else np.asarray(pd.DatetimeIndex(w1["ts"]) >= c)
    out = {}
    for k, v in w1.items():
        if k == "ts":
            out[k] = v
        elif isinstance(v, dict):
            out[k] = {kk: np.where(m[:, None] if np.ndim(vv) == 2 else m, vv, w2[k][kk]) for kk, vv in v.items()}
        elif isinstance(v, np.ndarray) and len(v) == len(m):
            out[k] = np.where(m[:, None] if v.ndim == 2 else m, v, w2[k])
        else:
            out[k] = v
    return out


def cut_world(fam, w, c):
    if fam == "gex":
        return w[w.index < c]
    if fam == "liq":
        return w[w["t"] < c].reset_index(drop=True)
    m = np.asarray(pd.DatetimeIndex(w["ts"]) < c)
    out = {}
    for k, v in w.items():
        if isinstance(v, dict):
            out[k] = {kk: vv[m] for kk, vv in v.items()}
        elif isinstance(v, (np.ndarray, pd.DatetimeIndex)) and len(v) == len(m):
            out[k] = v[m]
        else:
            out[k] = v
    return out


def ev(fam, w, prices, cutoff, start=None, sec=True):
    V.install(fam, w)
    d = tempfile.mkdtemp(prefix="va3r2_tr_")
    if fam == "gex":
        return G.evaluate(d, prices, sec, cutoff=cutoff, start=start)
    if fam == "hl":
        return W.evaluate(d, prices, None, sec, cutoff=cutoff, start=start)
    return L.evaluate(d, prices, None, sec, allow_network=False, cutoff=cutoff, start=start, placebo=True)


def main():
    res = []
    for fam, t0 in (("gex", pd.Timestamp("2024-01-15", tz="UTC")), ("liq", pd.Timestamp("2023-09-04", tz="UTC")),
                    ("hl", pd.Timestamp("2024-07-01", tz="UTC")), ("gex", pd.Timestamp("2025-02-10", tz="UTC"))):
        w1, alias = world(fam, 31, t0)
        w2, _ = world(fam, 32, t0)
        T0 = pd.Timestamp(V.first_record(fam, w1))
        al = {k: (v if isinstance(v, tuple) else (v, 1.0)) for k, v in alias.items()}
        a, b = t0 - 45 * DAY, t0 + 377 * DAY
        for d in (120, 180, 240):
            c = T0 + d * DAY
            full = CutPrices(al, a, b)
            rA = sig(ev(fam, w1, full, c))
            rB = sig(ev(fam, cut_world(fam, w1, c), CutPrices(al, a, b, cut=c + C.LOOK_SETTLE), c))
            rD = sig(ev(fam, splice(fam, w1, w2, c), CutPrices(al, a, b, scramble_after=c + DAY, seed=d), c))
            row = {"fam": fam, "t0": str(T0), "day": d, "n_tests": len(rA), "A_vs_B": same(rA, rB), "A_vs_D": same(rA, rD)}
            if d == 120:
                rP = sig(ev(fam, w1, full, None))
                row["positive_control_differs"] = len(same(rA, rP))
                rR1 = sig(ev(fam, w1, full, c + 120 * DAY, c, sec=False))
                rR2 = sig(ev(fam, splice(fam, w1, w2, c - 10 * DAY, after=False), full, c + 120 * DAY, c, sec=False))
                row["rep_changed_by_data_before_c_minus_10d"] = same(rR1, rR2)
            row["A_primary"] = {k: v[0] for k, v in rA.items() if k[0] in "GWL" and k[1].isdigit()}
            res.append(row)
            print(json.dumps(row, default=str)[:400], flush=True)
    json.dump(res, open(os.path.join(HERE, "verify_loggers_amend3_r2_trunc.json"), "w"), indent=1, default=str)


if __name__ == "__main__":
    main()
