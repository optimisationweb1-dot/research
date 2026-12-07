"""Reviewer check (run from trading/: python3 results/review_live_tools_dup_journal.py): patched tsmom bot, two positions closed by exchange stops, fetch_ticker fails on the 2nd
-> is the 1st one journalled twice (journal written, state not saved)?"""
import sys
sys.path.insert(0, "/home/user/research/trading")
import ccxt
from live import replay as R
from live import test_replay as T

def scenario(tb, label):
    w = T.World(tb, ["BTC", "ETH", "SOL"])
    try:
        assert w.run(0)[0] is None
        st = w.state()
        syms = sorted(st["positions"])
        print(label, "open after day 0:", syms)
        gone = syms[:2]
        for s in gone:                          # the exchange stop fired: position flat, stop order filled
            p = st["positions"][s]
            w.sim.pos.pop(s, None)
            if p.get("stop_order") in w.sim.orders:
                w.sim.orders[p["stop_order"]].update(status="closed", average=p["stop"])
        real = w.sim.fetch_ticker
        fired = []
        def flaky(symbol, params=None):
            if symbol == gone[1] and not fired:
                fired.append(1)
                raise ccxt.ExchangeNotAvailable('bingx {"code":100410,"msg":"try again later"}')
            return real(symbol, params)
        w.sim.fetch_ticker = flaky
        err, _ = w.run(1)
        print(label, "run 1 error:", type(err).__name__ if err else None)
        err, _ = w.run(1, offset=T.MIN * 60)  # retry an hour later (scheduler)
        print(label, "run 2 error:", type(err).__name__ if err else None)
        tr = [(t["symbol"], t["reason"]) for t in w.trades()]
        print(label, "journal:", tr)
        dup = len(tr) != len(set(tr))
        print(label, "DUPLICATE JOURNAL ROWS" if dup else "no duplicates")
    finally:
        w.close()

tb0, cb0 = R.load_bots()
scenario(tb0, "current")
pd_ = R.patched_copy()
tb1, cb1 = R.load_bots(pd_)
scenario(tb1, "patched")
