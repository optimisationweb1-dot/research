"""verify_loggers_amend3_r2: is the L1 residual a price-path property of one period? Dense look at the third verifier's
breakout model brk on ADA+AVAX+LINK: world starts every 2 days 2023-06-15..2023-10-15, own noise seeds 6 and 7, plus the
control triple BTC+ETH+SOL on the same starts (seed 6). Scheduled look + A9.9 replication through the REAL code
(driver verify_loggers_amend3_r2_lnull.one).  -> results/verify_loggers_amend3_r2_l1win.csv (resumable)"""
import csv, os, sys
import pandas as pd
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import verify_loggers_amend3_r2_lnull as LN  # noqa: E402
import verify_loggers_amend2_r2_null as N2  # noqa: E402
PATH = os.path.join(HERE, "verify_loggers_amend3_r2_l1win.csv")
done = set()
if os.path.exists(PATH):
    done = {(r["src"], r["t0"], r["seed"]) for r in csv.DictReader(open(PATH))}
starts = pd.date_range("2023-06-15", "2023-10-15", freq="2D", tz="UTC")
runs = [(src, t0, s) for s, src in ((6, "ADA+AVAX+LINK"), (7, "ADA+AVAX+LINK"), (6, "BTC+ETH+SOL")) for t0 in starts]
for src, t0, seed in runs:
    if (src, t0.isoformat(), str(seed)) in done:
        continue
    LN.SEED = seed
    rows, err, secs, cnt = LN.one("brk", src, t0, False)
    new = not os.path.exists(PATH)
    with open(PATH, "a", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["seed"] + N2.COLS, extrasaction="ignore")
        if new:
            w.writeheader()
        for tid, x in rows.items():
            w.writerow({"seed": seed, "fam": "liq", "model": "brk", "src": src, "t0": t0.isoformat(), "test": tid, **x,
                        "err": err, "secs": round(secs, 1)})
    print(src, seed, f"{t0:%Y-%m-%d}", f"{secs:.0f}s", {k: (v.get("look_v"), round(v.get("look_t") or 0, 2), v.get("final_v"))
                                                       for k, v in rows.items()}, err[:100], flush=True)
