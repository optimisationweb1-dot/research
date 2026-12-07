"""STEP 4 helper: provider data for the owner's venues (BingX, Bitunix public REST; Bybit public trade CDN).

Snapshot on the access date: price, minimum order, top-of-book spread, funding (BingX history; Bitunix current),
daily candles around weekends, and whether a $2.50 risk per trade is reachable at the minimum order.
    python3 -m strategies.crossasset_venues   -> results/crossasset_venues.json (raw replies in data/ext/crossasset/venues/)
No account, no keys, public market-data endpoints only.
"""
import json
import os
import subprocess
import time
from datetime import datetime, timezone

import numpy as np
import pandas as pd

from strategies import crossasset_run as X

D = os.path.join(X.EXT, "venues")
BX = "https://open-api.bingx.com/openApi/swap"
BU = "https://fapi.bitunix.com/api/v1/futures/market"
# market -> (BingX symbol, Bitunix symbol, long-series market for the typical stop distance)
MAP = {
    "GOLD": ("NCCOGOLD2USD-USDT", "XAUUSDT", "GOLD"), "SILVER": ("NCCOXAG2USD-USDT", "XAGUSDT", "SILVER"),
    "PLATINUM": ("NCCOXPT2USD-USDT", "XPTUSDT", "PLATINUM"), "COPPER": ("NCCO724COPPER2USD-USDT", "COPPERUSDT", "COPPER"),
    "WTI": ("NCCO1OILWTI2USD-USDT", "CLUSDT", "WTI"), "BRENT": ("NCCO1OILBRENT2USD-USDT", "BZUSDT", "BRENT"),
    "NATGAS": ("NCCO7241NATGAS2USD-USDT", "NATGASUSDT", "NATGAS"),
    "EURUSD": ("NCFXEUR2USD-USDT", None, "EURUSD"), "GBPUSD": ("NCFXGBP2USD-USDT", None, "GBPUSD"),
    "USDJPY": ("NCFXUSD2JPY-USDT", None, "USDJPY"), "USDCHF": ("NCFXUSD2CHF-USDT", None, "USDCHF"),
    "USDCAD": ("NCFXUSD2CAD-USDT", None, "USDCAD"), "AUDUSD": ("NCFXAUD2USD-USDT", None, "AUDUSD"),
    "NZDUSD": ("NCFXNZD2USD-USDT", None, "NZDUSD"),
    "SP500": ("NCSISP5002USD-USDT", "SPYUSDT", "SP500"), "NASDAQ100": ("NCSINASDAQ1002USD-USDT", "QQQUSDT", "NASDAQ100"),
    "NIKKEI225": ("NCSINIKKEI2252USD-USDT", "EWJUSDT", "NIKKEI225"), "DAX": ("NCSIGER2USD-USDT", None, "EUROSTOXX50"),
    "PAXG": ("PAXG-USDT", "PAXGUSDT", "GOLD"), "XAUT": ("XAUT-USDT", "XAUTUSDT", "GOLD"),
}
RISK_USD = 2.50


def get(url, name):
    p = os.path.join(D, name)
    r = subprocess.run(["curl", "-s", "-m", "40", "-o", p, "-w", "%{http_code}", url], capture_output=True, text=True)
    time.sleep(0.25)
    if r.stdout.strip() != "200":
        return None
    try:
        return json.load(open(p))
    except Exception:
        return None


def weekend(rows):
    """rows: list of (open_time_ms, open, close, high, low, quote_volume)."""
    if not rows:
        return None
    df = pd.DataFrame(rows, columns=["t", "o", "c", "h", "l", "v"]).astype(float).sort_values("t")
    df.index = pd.to_datetime(df["t"], unit="ms", utc=True)
    we = df.index.day_of_week >= 5
    rng = (df["h"] / df["l"] - 1) * 100
    return {"days": int(len(df)), "first": str(df.index[0].date()), "last": str(df.index[-1].date()),
            "weekend_days": int(we.sum()),
            "median_volume_weekend_over_weekday": X._r(df.loc[we, "v"].median() / df.loc[~we, "v"].median(), 3) if (~we).any() and we.any() else None,
            "median_range_pct_weekday": X._r(rng[~we].median(), 3), "median_range_pct_weekend": X._r(rng[we].median(), 3) if we.any() else None,
            "weekend_days_zero_range": int((rng[we] == 0).sum())}


def feasibility(price, min_notional, stop_fracs):
    out = {}
    for name, f in stop_fracs.items():
        if f is None or not np.isfinite(f):
            continue
        need = RISK_USD / f
        out[name] = {"stop_pct": X._r(100 * f, 2), "notional_for_2.50_risk": X._r(need, 1),
                     "min_risk_usd_at_min_order": X._r(min_notional * f, 3), "ok": bool(min_notional <= need),
                     "leverage_on_1000": X._r(need / 1000, 3)}
    return out


def main():
    os.makedirs(D, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    bx = {x["symbol"]: x for x in json.load(open(os.path.join(D, "bingx_swap_contracts_20261207.json")))["data"]}
    bu = {x["symbol"]: x for x in json.load(open(os.path.join(D, "bitunix_trading_pairs_20261207.json")))["data"]}
    tr = pd.read_pickle(os.path.join(X.RUN, "trades.pkl"))
    tr = tr[(tr["variant"] == "P1") & (tr["scenario"] == "realistic")]
    out = {"snapshot_utc": stamp, "endpoints": {"bingx": BX + "/v2/quote/contracts, /v2/quote/depth, /v2/quote/fundingRate, /v3/quote/klines",
                                               "bitunix": BU + "/trading_pairs, /depth, /funding_rate, /kline"},
           "risk_usd": RISK_USD, "markets": {}}
    for m, (sbx, sbu, lm) in MAP.items():
        typ = float(tr.loc[tr["market"] == lm, "risk_pct"].median()) / 100 if (tr["market"] == lm).any() else None
        fr = {"typical_P1_stop_long_series": typ, "stop_6pct": 0.06, "stop_10pct": 0.10}
        row = {"long_series_for_stop": lm}
        if sbx and sbx in bx:
            c = bx[sbx]
            dp = get(f"{BX}/v2/quote/depth?symbol={sbx}&limit=5", f"bingx_depth_{sbx}.json")
            fu = get(f"{BX}/v2/quote/fundingRate?symbol={sbx}&limit=1000", f"bingx_funding_{sbx}.json")
            kl = get(f"{BX}/v3/quote/klines?symbol={sbx}&interval=1d&limit=120", f"bingx_kl1d_{sbx}.json")
            b = {"symbol": sbx, "display": c["displayName"], "status": c["status"], "min_usdt": c["tradeMinUSDT"],
                 "min_qty": c["tradeMinQuantity"], "qty_step": c["size"], "api_taker": c["takerFeeRate"], "api_maker": c["makerFeeRate"]}
            if dp and dp.get("data") and dp["data"]["bids"] and dp["data"]["asks"]:
                bid, ask = float(dp["data"]["bids"][0][0]), float(dp["data"]["asks"][0][0])
                mid = (bid + ask) / 2
                b.update({"bid": bid, "ask": ask, "spread_bps": X._r(1e4 * (ask - bid) / mid, 2), "price": mid})
                base_usd = sbx.startswith("NCFXUSD2")          # quantity is in USD for USD-base pairs (USDJPY, USDCAD...)
                mn = max(float(c["tradeMinUSDT"]), float(c["tradeMinQuantity"]) * (1.0 if base_usd else mid))
                b["min_notional_usd"] = X._r(mn, 2)
                b["feasibility"] = feasibility(mid, mn, fr)
            if fu and fu.get("data"):
                f = pd.DataFrame(fu["data"])
                f["t"] = pd.to_datetime(f["fundingTime"].astype("int64"), unit="ms", utc=True)
                f["r"] = f["fundingRate"].astype(float)
                f = f.sort_values("t")
                days = max((f["t"].iloc[-1] - f["t"].iloc[0]).total_seconds() / 86400, 1)
                iv = f["t"].diff().dt.total_seconds().div(3600).median()
                b["funding"] = {"n": int(len(f)), "from": str(f["t"].iloc[0]), "to": str(f["t"].iloc[-1]), "interval_h_median": X._r(iv, 1),
                                "annualised_pct": X._r(100 * f["r"].sum() * 365 / days, 2), "share_positive": X._r((f["r"] > 0).mean(), 3),
                                "share_on_weekend": X._r((f["t"].dt.day_of_week >= 5).mean(), 3)}
            if kl and kl.get("data"):
                b["daily_candles"] = weekend([(int(x["time"]), x["open"], x["close"], x["high"], x["low"], x["volume"]) for x in kl["data"]])
            row["bingx"] = b
        if sbu and sbu in bu:
            c = bu[sbu]
            dp = get(f"{BU}/depth?symbol={sbu}&limit=5", f"bitunix_depth_{sbu}.json")
            fu = get(f"{BU}/funding_rate?symbol={sbu}", f"bitunix_funding_{sbu}.json")
            kl = get(f"{BU}/kline?symbol={sbu}&interval=1d&limit=120", f"bitunix_kl1d_{sbu}.json")
            u = {"symbol": sbu, "status": c["symbolStatus"], "api_supported": c["isApiSupported"], "min_qty": c["minTradeVolume"],
                 "max_leverage": c["maxLeverage"], "funding_cap": [c["minFundingRate"], c["maxFundingRate"]]}
            if dp and dp.get("data") and dp["data"]["bids"] and dp["data"]["asks"]:
                bid, ask = float(dp["data"]["bids"][0][0]), float(dp["data"]["asks"][0][0])
                mid = (bid + ask) / 2
                mn = float(c["minTradeVolume"]) * mid
                u.update({"bid": bid, "ask": ask, "spread_bps": X._r(1e4 * (ask - bid) / mid, 2), "price": mid,
                          "min_notional_usd": X._r(mn, 2), "feasibility": feasibility(mid, mn, fr)})
            if fu and fu.get("data"):
                u["funding_now"] = {k: fu["data"].get(k) for k in ("fundingRate", "fundingInterval", "nextFundingTime")}
            if kl and kl.get("data"):
                u["daily_candles"] = weekend([(int(x["time"]), x["open"], x["close"], x["high"], x["low"], x["quoteVol"]) for x in kl["data"]])
            row["bitunix"] = u
        out["markets"][m] = row
        print(m, {k: (v.get("spread_bps"), v.get("min_notional_usd"), (v.get("funding") or {}).get("annualised_pct"),
                      (v.get("daily_candles") or {}).get("median_volume_weekend_over_weekday"))
                  for k, v in row.items() if isinstance(v, dict)}, flush=True)
    json.dump(out, open(os.path.join(X.RESULTS, "crossasset_venues.json"), "w"), indent=1, default=str)


if __name__ == "__main__":
    main()
