"""Evidence for the metrics re-stamping: HTTP Last-Modified of the daily metrics files on
data.binance.vision (one symbol, a grid of dates). A file whose Last-Modified is long after its
date was regenerated; the stamp convention ('T' start-stamped / 'E' end-stamped) comes from
results/forward_metrics_convention.json (strategies.forward_metrics_harmonize).

    python3 -m strategies.forward_metrics_headers      # writes results/forward_metrics_headers.json
"""
import json
import os
import sys
import time
import urllib.request

import pandas as pd

from bt.data import VISION

RESULTS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "results")
DATES = (["2024-01-15", "2024-02-01", "2024-02-16", "2024-02-17", "2024-03-01", "2024-03-02", "2024-03-03", "2024-03-04",
          "2024-03-05", "2024-03-06", "2025-09-15", "2025-09-16", "2025-09-17", "2025-09-18", "2025-09-30", "2025-10-01",
          "2026-02-03", "2026-02-04", "2026-02-05", "2026-02-06", "2026-02-07", "2026-02-08", "2026-02-10",
          "2026-11-14", "2026-11-15", "2026-11-16", "2026-11-17", "2026-12-05"]
         + [d.strftime("%Y-%m-%d") for d in pd.date_range("2024-04-01", "2026-11-01", freq="MS")])


def head(symbol, d):
    url = f"{VISION}/daily/metrics/{symbol}/{symbol}-metrics-{d}.zip"
    for _ in range(3):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, method="HEAD"), timeout=30) as r:
                return r.headers.get("Last-Modified")
        except Exception:
            time.sleep(1)
    return None


def main():
    conv = json.load(open(os.path.join(RESULTS, "forward_metrics_convention.json")))
    runs = conv["symbols"]["BTCUSDT"]["runs"]

    def flag(d):
        for f, a, b, _ in runs:
            if a <= d <= b:
                return f
        return None
    rows = []
    for d in sorted(set(DATES)):
        lm = head("BTCUSDT", d)
        ts = pd.to_datetime(lm, utc=True) if lm else None
        lag = (ts - pd.Timestamp(d, tz="UTC")).days if ts is not None else None
        rows.append({"date": d, "last_modified": lm, "days_after_date": lag, "regenerated": bool(lag is not None and lag > 7),
                     "convention_in_our_download": flag(d)})
        print(rows[-1], flush=True)
    out = {"checked_at_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "symbol": "BTCUSDT",
           "source": VISION + "/daily/metrics/BTCUSDT/ (HTTP HEAD, Last-Modified)", "rows": rows}
    with open(os.path.join(RESULTS, "forward_metrics_headers.json"), "w") as f:
        json.dump(out, f, indent=1)
    return 0


if __name__ == "__main__":
    sys.exit(main())
