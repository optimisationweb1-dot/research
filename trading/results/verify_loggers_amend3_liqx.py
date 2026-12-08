"""verify_loggers_amend3: extra L1/L2 null runs (liq statistics code unchanged since A9r2, see _hash.json / _ident.csv)
for the two mechanical 'level' models brk and pdl, new noise seed 4 on every price window of the second verifier's plan,
scheduled look + A9.9 replication through the REAL code (second verifier's driver, imported read-only).
    -> results/verify_loggers_amend3_null_liq_s4.csv (resumable)"""
import csv, os, sys
import pandas as pd
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import verify_loggers_amend2_r2_null as N2  # noqa: E402
PATH = os.path.join(HERE, "verify_loggers_amend3_null_liq_s4.csv")
done = set()
if os.path.exists(PATH):
    done = {(r["model"], r["src"], r["t0"]) for r in csv.DictReader(open(PATH))}
runs = [r for r in N2.plan("liq") if r[0] in ("brk", "pdl")]
runs.sort(key=lambda r: (r[0] != "brk", r[2]))
for model, src, t0 in runs:
    if (model, src, t0.isoformat()) in done:
        continue
    rows, err, gs, secs, cnt = N2.one("liq", model, src, t0, 4, fallback=False)
    new = not os.path.exists(PATH)
    with open(PATH, "a", newline="") as f:
        w = csv.DictWriter(f, fieldnames=N2.COLS, extrasaction="ignore")
        if new:
            w.writeheader()
        if not rows:
            w.writerow({"fam": "liq", "model": model, "src": src, "t0": t0.isoformat(), "test": "ERR", "err": err})
        for tid, x in rows.items():
            w.writerow({"fam": "liq", "model": model, "src": src, "t0": t0.isoformat(), "test": tid, **x, "err": err,
                        "secs": round(secs, 1), "calls": cnt.get("calls", 0), "placebo": cnt.get("placebo", 0)})
    print(model, src, f"{t0:%Y-%m-%d}", f"{secs:.0f}s", {k: (v.get("look_v"), v.get("final_v")) for k, v in rows.items()}, flush=True)
