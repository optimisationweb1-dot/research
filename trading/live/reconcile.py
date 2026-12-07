#!/usr/bin/env python3
"""Compare what a bot actually did (its own journal + state on the server) with the deterministic replay.

    cd ~/research-trading/trading          # deploy kit clone (.venv/bin/python); old manual install: ~/research/trading
    python3 -m live.reconcile --trades live/state/trades_live.csv --state live/state/state_live.json
    python3 -m live.reconcile --trades live/state/trades_paper.csv --state live/state/state_paper.json
    python3 -m live.reconcile --trades live/state/trades_crowd_paper.csv --state live/state/state_crowd_paper.json

Read-only: it reads the two files (and live/state/bot.log next to them, if present), runs
live.replay with the same symbols and launch date, and prints a short block that can be pasted into a
chat. No keys are needed and none are read; the block contains no secrets (prices, sizes, dates).

What is inferred and how (override with the options):
    mode      from the file name: trades_live / trades_paper / trades_crowd_paper      (--mode)
    symbols   keys of state["last_bar"], in the order the bot first processed them     (--symbols)
    launch    first "[mode] equity" line of bot.log, else the earliest entry in the
              journal/state (a bot that found no signal on day one started earlier!)   (--start)
    equity    first "[mode] equity X" line of bot.log, else PAPER_EQUITY/1000          (--equity)
    risk      risk_usd of the first journal/state row divided by the start equity, else 0.25  (--risk)
    limits    --max-open-risk / --dd-halt, defaults 3 / 15 (the .env.example values)

Columns read from the TSMOM journal (written by tsmom_bot.record_trade): symbol side qty entry stop
entry_time entry_bar exit_time exit reason R_est pnl_est; missing optional columns are tolerated.
Crowd journal: symbol dir entry exit reason R pnl t_entry t_exit_bar.

Copies published by deploy/sync_reports.py (branch server-sync: journals/trades_*.csv, state/state_*.json,
logs/bot.log.tail.txt) work too, with two caveats that the tool handles and reports:
    * the state copy has its keys sorted alphabetically, so the order in which the bot walks the symbols
      (it decides who gets the 3% risk cap) is lost -> the bot's default order is used; pass --symbols
      when SYMBOLS was customised;
    * the log copy holds the last lines only -> the launch date is NOT taken from it; pass --start/--equity.

Slippage sign: + means the real price was WORSE for the bot than the replay price, in basis points.
"""
import argparse
import csv
import json
import os
import re
import sys

import numpy as np
import pandas as pd

from live import replay as R

TAKER = 0.0005


def _f(x, default=float("nan")):
    try:
        return float(x)
    except (TypeError, ValueError):
        return default


def _rows(path):
    if not path or not os.path.exists(path):
        return []
    with open(path, newline="") as f:
        return [{k: v for k, v in r.items() if k is not None} for r in csv.DictReader(f)]


def infer_mode(trades_path, state_path):
    name = os.path.basename(trades_path or state_path or "")
    if "crowd" in name:
        return "crowd"
    if "live" in name:
        return "live"
    return "paper"


def is_log_tail(log_path):
    """True for logs/NAME.log.tail.txt of deploy/sync_reports.py (last lines only: its first run line is not the launch)."""
    try:
        with open(log_path, errors="replace") as f:
            return f.readline().startswith("# tail of ")
    except OSError:
        return False


def bot_order(symbols, default):
    """Symbol order the bot walks. State keys keep it on the server; a server-sync copy sorts them
    alphabetically, then the bot's default order (restricted to these symbols) is the best guess.
    Returns (symbols, note or None)."""
    if len(symbols) > 1 and symbols == sorted(symbols) and set(symbols) <= set(default):
        canon = [b for b in default if b in symbols]
        if canon != symbols:
            return canon, ("symbol order: the state lists them alphabetically (a server-sync copy) -> the bot's default "
                           "order is used; pass --symbols if SYMBOLS was customised")
    return symbols, None


def read_log_start(log_path, mode):
    """(first run time ms, equity at the first run) from bot.log, or (None, None)."""
    if not log_path or not os.path.exists(log_path) or is_log_tail(log_path):
        return None, None
    tag = "[crowd paper]" if mode == "crowd" else f"[{mode}]"
    pat = re.compile(r"^(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d)Z \[(?:live|paper|crowd paper)\] equity ([0-9.]+)")
    with open(log_path, errors="replace") as f:
        for line in f:
            if tag in line:
                m = pat.match(line)
                if m:
                    return R.ms(m.group(1)), float(m.group(2))
    return None, None


# ----------------------------------------------------------------------------- TSMOM

def _actual_tsmom(trades, state):
    out = []
    for t in trades:
        if not t.get("symbol"):
            continue
        bar = _f(t.get("entry_bar"))
        out.append({"symbol": t["symbol"].split("/")[0], "side": t.get("side", ""), "qty": _f(t.get("qty")),
                    "entry": _f(t.get("entry")), "stop": _f(t.get("stop")), "entry_time": str(t.get("entry_time", ""))[:16].replace("T", " "),
                    "signal_bar": R.iso(int(bar), "%Y-%m-%d") if np.isfinite(bar) else "",
                    "exit_time": str(t.get("exit_time", ""))[:16].replace("T", " "), "exit": _f(t.get("exit")),
                    "reason": t.get("reason", ""), "R_bot": _f(t.get("R_est")), "pnl_bot": _f(t.get("pnl_est")), "status": "closed"})
    for k, p in (state.get("positions") or {}).items():
        bar = _f(p.get("entry_bar"))
        out.append({"symbol": k.split("/")[0], "side": p.get("side", ""), "qty": _f(p.get("qty")), "entry": _f(p.get("entry")),
                    "stop": _f(p.get("stop")), "entry_time": str(p.get("entry_time", ""))[:16].replace("T", " "),
                    "signal_bar": R.iso(int(bar), "%Y-%m-%d") if np.isfinite(bar) else "", "exit_time": "", "exit": float("nan"),
                    "reason": "OPEN", "R_bot": float("nan"), "pnl_bot": float("nan"), "status": "open"})
    return out


def _pair(actual, replay, key_bar=True):
    """Greedy pairing by symbol + side + signal bar (or entry time within 36 h)."""
    used, pairs = set(), []
    for i, a in enumerate(actual):
        best = None
        for j, r in enumerate(replay):
            if j in used or r["symbol"] != a["symbol"] or r["side"] != a["side"]:
                continue
            if key_bar and a.get("signal_bar") and r.get("signal_bar"):
                dt = abs(R.ms(a["signal_bar"]) - R.ms(r["signal_bar"]))
                if dt > 0:
                    continue
            else:
                if not a["entry_time"] or not r["entry_time"]:
                    continue
                dt = abs(R.ms(a["entry_time"]) - R.ms(r["entry_time"]))
                if dt > 36 * 3600 * 1000:
                    continue
            if best is None or dt < best[1]:
                best = (j, dt)
        if best is not None:
            used.add(best[0])
            pairs.append((i, best[0]))
    miss = [j for j in range(len(replay)) if j not in used]
    extra = [i for i in range(len(actual)) if i not in {a for a, _ in pairs}]
    return pairs, miss, extra


def _pair_exact(actual, replay):
    """Pairing by symbol + side + entry time (crowd paper fills are stamped with the 4h bar open, so the
    same trade has exactly the same entry time). Every row ends up matched, missing or extra."""
    idx = {}
    for j, r in enumerate(replay):
        idx.setdefault((r["symbol"], r["side"], r["entry_time"]), []).append(j)
    pairs, used = [], set()
    for i, a in enumerate(actual):
        j = next((j for j in idx.get((a["symbol"], a["side"], a["entry_time"]), []) if j not in used), None)
        if j is not None:
            used.add(j)
            pairs.append((i, j))
    hit = {i for i, _ in pairs}
    return pairs, [j for j in range(len(replay)) if j not in used], [i for i in range(len(actual)) if i not in hit]


def _bps(actual, ref, d, entry=True):
    """+ = worse for the bot. Entry: paying more (long) is worse. Exit: receiving less (long) is worse."""
    if not (np.isfinite(actual) and np.isfinite(ref)) or not ref:
        return float("nan")
    s = d if entry else -d
    return s * (actual - ref) / ref * 1e4


def _stats(v):
    v = np.asarray([x for x in v if np.isfinite(x)], dtype=float)
    if not len(v):
        return "n/a"
    return f"median {np.median(v):+.1f}, mean {v.mean():+.1f}, worst {v.max():+.1f} (n={len(v)})"


def _ensure_cache(symbols, s0, need_until, tf):
    """Make sure the BingX candle cache reaches the bot's last processed candle (re-downloads when it does not).
    Without network the stale cache is used and the replay simply ends earlier."""
    if need_until is None:
        return
    try:
        for b in symbols:
            if tf == "1d":
                R.bingx_candles(b, "1d", s0 - 170 * R.DAY, need_until=need_until)
                try:
                    R.bingx_candles(b, "1d", s0 - 5 * R.DAY, price="mark", need_until=need_until)
                except Exception:      # mark klines are optional
                    pass
            else:
                R.bingx_candles(b, "4h", s0 - 75 * R.DAY, need_until=need_until)
    except Exception as e:
        print(f"WARNING cannot refresh the BingX candle cache ({type(e).__name__}: {str(e)[:100]}); using what is cached", file=sys.stderr)


def _missing_files_note(trades_path, state_path):
    miss = [p for p in (state_path, trades_path) if p and not os.path.exists(p)]
    return ("NOTE file(s) not found: " + ", ".join(miss) + " (no state = the bot never finished a run in this mode; "
            "no trades file = no position was ever closed)") if miss else None


def reconcile_tsmom(trades_path, state_path, mode, start=None, equity=None, risk=None, max_open_risk=3.0, dd_halt=15.0,
                    symbols=None, log_path=None, bot_dir=None, sim=None, hedged=False, bots=None):
    state = json.load(open(state_path)) if state_path and os.path.exists(state_path) else {"positions": {}, "last_bar": {}}
    raw_trades = _rows(trades_path)
    actual = _actual_tsmom(raw_trades, state)
    notes = []
    if symbols is None:
        symbols = [k.split("/")[0] for k in (state.get("last_bar") or {})]
        if not symbols:
            symbols = sorted({a["symbol"] for a in actual}, key=lambda b: R.ALL20.index(b) if b in R.ALL20 else 99)
        if not symbols:
            raise SystemExit("cannot infer the symbol list (empty state and journal): pass --symbols")
        symbols, order_note = bot_order(symbols, R.ALL20)
        if order_note:
            notes.append(order_note)
    if log_path and os.path.exists(log_path) and is_log_tail(log_path):
        notes.append("bot.log is a server-sync tail (last lines only): launch date and start equity are NOT read from it")
    log_start, log_eq = read_log_start(log_path, mode)
    if start is not None:
        s0, src = R.ms(start), "--start"
    elif log_start is not None:
        s0, src = log_start, "bot.log"
    else:
        ts = [R.ms(a["entry_time"]) for a in actual if a["entry_time"]]
        if not ts:
            raise SystemExit("cannot infer the launch date (no bot.log, no trades): pass --start")
        s0, src = min(ts), "earliest entry in the journal (the bot may have started earlier: pass --start)"
    s0 = s0 // R.DAY * R.DAY
    if equity is None:
        equity = log_eq if log_eq is not None else float(os.environ.get("PAPER_EQUITY", "1000"))
        notes.append(f"start equity {equity:.2f} " + ("(bot.log)" if log_eq is not None else "(assumed: pass --equity)"))
    if risk is None:
        # RISK_PCT is not stored anywhere; the bot writes risk_usd = equity * RISK_PCT / 100 with every position
        first = sorted(raw_trades + list((state.get("positions") or {}).values()), key=lambda r: str(r.get("entry_time", "")))
        ru = _f(first[0].get("risk_usd")) if first else float("nan")
        risk = round(100 * ru / equity, 2) if np.isfinite(ru) and equity else 0.25
        notes.append(f"risk {risk}% " + ("(from risk_usd of the first trade)" if np.isfinite(ru) and equity else "(assumed: pass --risk)"))
    lb = [int(v) for v in (state.get("last_bar") or {}).values()]
    end = max(lb) + R.DAY if lb else None
    if sim is None:
        _ensure_cache(symbols, s0, end, "1d")
    res = R.replay_tsmom(R.iso(s0, "%Y-%m-%d"), end=R.iso(end, "%Y-%m-%d") if end else None, symbols=symbols, equity=equity,
                         risk=risk, max_open_risk=max_open_risk, dd_halt=dd_halt, mode=mode, hedged=hedged, bot_dir=bot_dir, sim=sim,
                         bots=bots)
    rj = res["journal"]
    replay = rj.to_dict("records")
    for r in replay:
        r["R_bot"] = _f(r.get("R_bot"))
    pairs, miss, extra = _pair(actual, replay)
    lines, table = [], []
    n_ac, n_ao = sum(a["status"] == "closed" for a in actual), sum(a["status"] == "open" for a in actual)
    n_rc, n_ro = int((rj["status"] == "closed").sum()), int((rj["status"] == "open").sum())
    lines.append(f"RECONCILE tsmom {mode} | launch {R.iso(s0, '%Y-%m-%d')} ({src}) | {len(symbols)} symbols: {' '.join(symbols)}")
    lines.append(f"replay {res['start']}..{res['end']} at risk {risk}% cap {max_open_risk}% | " + "; ".join(notes))
    lines.append(f"trades: journal {n_ac} closed + {n_ao} open | replay {n_rc} closed + {n_ro} open | matched {len(pairs)} | "
                 f"missing in journal {len(miss)} | extra in journal {len(extra)}")
    e_bps, x_bps, dR, diffs, price_pnl = [], [], [], [], 0.0
    for i, j in pairs:
        a, r = actual[i], replay[j]
        d = 1 if a["side"] == "long" else -1
        eb = _bps(a["entry"], r["entry"], d, True)
        closed_both = a["status"] == "closed" and r["status"] == "closed"
        # like for like: the journal's exit against what the bot would have written in the replay
        r_exit = r.get("exit_bot") if np.isfinite(_f(r.get("exit_bot"))) else r["exit"]
        xb = _bps(a["exit"], r_exit, d, False) if closed_both else float("nan")
        e_bps.append(eb)
        x_bps.append(xb)
        if closed_both and np.isfinite(a["R_bot"]) and np.isfinite(r["R_bot"]):
            dR.append(a["R_bot"] - r["R_bot"])
        q = min(a["qty"], r["qty"]) if np.isfinite(a["qty"]) else r["qty"]
        if np.isfinite(eb):
            price_pnl -= d * (a["entry"] - r["entry"]) * q
        if np.isfinite(xb):
            price_pnl += d * (a["exit"] - r_exit) * q
        flags = []
        if np.isfinite(a["qty"]) and abs(a["qty"] - r["qty"]) > 1e-9 * max(1.0, abs(r["qty"])):
            flags.append(f"qty {a['qty']:g} vs {r['qty']:g}")
        if np.isfinite(a["stop"]) and abs(a["stop"] - r["stop"]) > 2e-4 * abs(r["stop"]):
            flags.append(f"stop {a['stop']:g} vs {r['stop']:g}")
        if a["status"] != r["status"]:
            flags.append(f"journal {a['status']} / replay {r['status']}")
        elif closed_both:
            if a["reason"].split("(")[0] != str(r["reason"]).split("(")[0]:
                flags.append(f"reason {a['reason']} vs {r['reason']}")
            if a["exit_time"][:10] != str(r["exit_time"])[:10]:
                flags.append(f"exit day {a['exit_time'][:10]} vs {str(r['exit_time'])[:10]}")
        if np.isfinite(eb) and abs(eb) > 30:
            flags.append(f"entry {eb:+.0f} bps")
        if np.isfinite(xb) and abs(xb) > 30:
            flags.append(f"exit {xb:+.0f} bps")
        if a["entry_time"][:10] != str(r["entry_time"])[:10]:
            flags.append(f"entry day {a['entry_time'][:10]} vs {str(r['entry_time'])[:10]}")
        if flags:
            diffs.append(f"  {a['symbol']} {a['side']} signal {a['signal_bar'] or a['entry_time'][:10]}: " + "; ".join(flags))
        table.append({"symbol": a["symbol"], "side": a["side"], "signal_bar": a["signal_bar"], "entry_journal": a["entry"],
                      "entry_replay": r["entry"], "entry_slip_bps": round(eb, 1) if np.isfinite(eb) else "",
                      "exit_journal": a["exit"], "exit_replay": r_exit, "exit_slip_bps": round(xb, 1) if np.isfinite(xb) else "",
                      "qty_journal": a["qty"], "qty_replay": r["qty"], "reason_journal": a["reason"], "reason_replay": r["reason"],
                      "R_journal": a["R_bot"], "R_replay_bot": r["R_bot"], "R_replay_net": r["R"], "flags": "; ".join(flags)})
    lines.append(f"entry slippage vs replay, bps (+ = worse): {_stats(e_bps)}")
    lines.append(f"exit  slippage vs replay, bps (+ = worse): {_stats(x_bps)}")
    if dR:
        lines.append(f"R as the bot writes it (R_est, no fees): journal sum {sum(actual[i]['R_bot'] for i, j in pairs if np.isfinite(actual[i]['R_bot']) and replay[j]['status'] == 'closed'):+.2f}, "
                     f"replay sum {sum(replay[j]['R_bot'] for i, j in pairs if np.isfinite(replay[j]['R_bot']) and actual[i]['status'] == 'closed'):+.2f}, "
                     f"mean diff per trade {np.mean(dR):+.3f} R, worst {min(dR):+.2f} R")
    net = [((1 if actual[i]["side"] == "long" else -1) * (actual[i]["exit"] - actual[i]["entry"]) - (actual[i]["entry"] + actual[i]["exit"]) * TAKER)
           / abs(actual[i]["entry"] - actual[i]["stop"]) - replay[j]["R"]
           for i, j in pairs if actual[i]["status"] == "closed" and replay[j]["status"] == "closed"
           and np.isfinite(actual[i]["exit"]) and np.isfinite(actual[i]["stop"]) and actual[i]["entry"] != actual[i]["stop"]]
    if net:
        lines.append(f"R net of fees (journal prices, taker 0.05% both sides) minus replay R: sum {sum(net):+.2f} R over {len(net)} closed trades, "
                     f"mean {np.mean(net):+.3f} R, worst {min(net):+.2f} R")
    fees_a = sum((a["entry"] + (a["exit"] if np.isfinite(a["exit"]) else 0.0)) * a["qty"] * TAKER for a in actual if np.isfinite(a["entry"]) and np.isfinite(a["qty"]))
    fees_r = float(rj.loc[rj["status"] == "closed", "fees"].sum() + (rj.loc[rj["status"] == "open", "entry"] * rj.loc[rj["status"] == "open", "qty"]).sum() * TAKER)
    lines.append(f"fees at taker 0.05% [estimate from journal prices]: journal {fees_a:.2f} USDT, replay {fees_r:.2f} USDT")
    w_state = _f(state.get("equity") if mode == "live" else state.get("paper_cash"))
    w_rep = float(res["curve"]["wallet"].iloc[-1]) if len(res["curve"]) else float("nan")
    if np.isfinite(w_state):
        gap = w_state - w_rep
        miss_pnl = sum(replay[j]["pnl_usd"] for j in miss if replay[j]["status"] == "closed")
        lines.append(f"wallet: state {w_state:.2f} vs replay {w_rep:.2f} -> {gap:+.2f} USDT; of which price differences on matched "
                     f"trades {price_pnl:+.2f}, closed replay trades missing in the journal {-miss_pnl:+.2f}, "
                     f"rest (fees, funding, deposits, extra trades) {gap - price_pnl + miss_pnl:+.2f}")
    if diffs:
        lines.append(f"DIFFS on matched trades ({len(diffs)}):")
        lines += diffs[:25] + ([f"  ... {len(diffs) - 25} more"] if len(diffs) > 25 else [])
    if miss:
        lines.append(f"MISSING in the journal - the replay expected ({len(miss)}):")
        for j in miss[:25]:
            r = replay[j]
            lines.append(f"  {r['symbol']} {r['side']} signal {r['signal_bar']} entry {r['entry_time']} @ {r['entry']:.6g} "
                         f"qty {r['qty']:g} -> {r['reason']} {r['exit_time']} ({r['pnl_usd']:+.2f} USDT)")
    if extra:
        lines.append(f"EXTRA in the journal - not in the replay ({len(extra)}):")
        for i in extra[:25]:
            a = actual[i]
            lines.append(f"  {a['symbol']} {a['side']} signal {a['signal_bar']} entry {a['entry_time']} @ {a['entry']:.6g} qty {a['qty']:g} -> {a['reason']} {a['exit_time']}")
    note = _missing_files_note(trades_path, state_path)
    if note:
        lines.append(note)
    if lb:
        ref = res["sim"]._rows(R.usym(symbols[0]), "1d")
        last_closed = int(ref[-1, 0]) - R.DAY if ref is not None and len(ref) else max(lb)
        if last_closed - max(lb) >= 2 * R.DAY:
            lines.append(f"NOTE the bot last processed the candle of {R.iso(max(lb), '%Y-%m-%d')}; the last closed candle is "
                         f"{R.iso(last_closed, '%Y-%m-%d')}: it has not run for {(last_closed - max(lb)) // R.DAY} days (the replay stops with the bot)")
        if max(lb) - min(lb) >= R.DAY:
            behind = [k.split("/")[0] for k, v in state["last_bar"].items() if int(v) < max(lb)]
            lines.append(f"NOTE {len(behind)} symbol(s) were not processed in the last run ({' '.join(behind[:10])}): a run died midway or "
                         f"had data errors - look for a traceback in live/state/cron.log or live/state/logs/")
    ev = res["events"]
    crashes = ev[ev["event"] == "CRASH"] if len(ev) else ev
    if len(crashes):
        lines.append(f"NOTE the replayed bot CRASHED on {len(crashes)} runs (first: {crashes.iloc[0]['time']} {crashes.iloc[0]['symbol']} "
                     f"{crashes.iloc[0]['detail'][:90]}) - look for the same traceback in live/state/cron.log")
    if not pairs and not actual:
        lines.append("journal and state are empty: if the bot was running, check bot.log / cron.log for errors")
    return {"text": "\n".join(lines), "table": pd.DataFrame(table), "pairs": pairs, "missing": miss, "extra": extra,
            "replay": res, "actual": actual}


# ----------------------------------------------------------------------------- crowd

def reconcile_crowd(trades_path, state_path, start=None, equity=None, risk=0.25, symbols=None, log_path=None, bot_dir=None,
                    sim=None, ratio_series=None, bots=None):
    state = json.load(open(state_path)) if state_path and os.path.exists(state_path) else {"positions": {}, "last_bar": {}}
    rows = _rows(trades_path)
    actual = []
    for t in rows:
        d = int(_f(t.get("dir"), 0))
        actual.append({"symbol": t.get("symbol", ""), "side": "long" if d > 0 else "short", "entry": _f(t.get("entry")),
                       "entry_time": R.iso(int(_f(t.get("t_entry"), 0))), "exit": _f(t.get("exit")), "reason": t.get("reason", ""),
                       "R": _f(t.get("R")), "pnl": _f(t.get("pnl")), "qty": float("nan"), "stop": float("nan"),
                       "exit_time": R.iso(int(_f(t.get("t_exit_bar"), 0))), "signal_bar": "", "status": "closed"})
    for b, p in (state.get("positions") or {}).items():
        actual.append({"symbol": b, "side": "long" if p["dir"] > 0 else "short", "entry": _f(p.get("entry")),
                       "entry_time": R.iso(int(p["t0"])), "exit": float("nan"), "reason": "OPEN", "R": float("nan"), "pnl": float("nan"),
                       "qty": _f(p.get("qty")), "stop": _f(p.get("stop")), "exit_time": "", "signal_bar": "", "status": "open"})
    notes = []
    if symbols is None:
        symbols, order_note = bot_order(list((state.get("last_bar") or {}).keys()) or list(R.MAIN10), list(R.MAIN10))
        if order_note:
            notes.append(order_note)
    if log_path and os.path.exists(log_path) and is_log_tail(log_path):
        notes.append("bot.log is a server-sync tail (last lines only): launch date and start equity are NOT read from it")
    log_start, log_eq = read_log_start(log_path, "crowd")
    if start is not None:
        s0, src = R.ms(start), "--start"
    elif log_start is not None:
        s0, src = log_start, "bot.log"
    else:
        ts = [R.ms(a["entry_time"]) for a in actual]
        if not ts:
            raise SystemExit("cannot infer the launch date (no bot.log, no trades): pass --start")
        s0, src = min(ts) - R.H4, "earliest entry in the journal (the bot started earlier: pass --start)"
    equity = equity if equity is not None else (log_eq if log_eq is not None else 1000.0)
    lb = [int(v) for v in (state.get("last_bar") or {}).values()]
    end = R.iso(max(lb) + R.H4) if lb else None
    if sim is None:
        _ensure_cache(symbols, s0, max(lb) + R.H4 if lb else None, "4h")
    res = R.replay_crowd(R.iso(s0), end=end, symbols=tuple(symbols), equity=equity, risk=risk, bot_dir=bot_dir, sim=sim,
                         ratio_series=ratio_series, bots=bots)
    replay = res["journal"].to_dict("records")
    for r in replay:
        r["signal_bar"] = ""
    pairs, miss, extra = _pair_exact(actual, replay)
    lines = [f"RECONCILE crowd paper | launch {R.iso(s0)} ({src}) | {len(symbols)} symbols | replay {res['start']}..{res['end']}",
             f"trades: journal {sum(a['status'] == 'closed' for a in actual)} closed + {sum(a['status'] == 'open' for a in actual)} open | "
             f"replay {sum(r['status'] == 'closed' for r in replay)} closed + {sum(r['status'] == 'open' for r in replay)} open | "
             f"matched {len(pairs)} | missing in journal {len(miss)} | extra in journal {len(extra)}"]
    lines += [f"NOTE {n}" for n in notes]
    # the ratio archive lags the bot by 1-2 days: journal trades entered after the replay end are not differences
    late = [i for i in extra if actual[i]["entry_time"] > res["end"]]
    if lb and R.ms(res["end"]) < max(lb) + R.H4:
        lines.append(f"NOTE the replay ends at {res['end']} (the Binance ratio archive lags the bot by 1-2 days), the bot is at "
                     f"{R.iso(max(lb) + R.H4)}: {len(late)} of the EXTRA journal trades were entered after the replay end and are "
                     f"not real differences; exits and equity after that time differ for the same reason")
    e_bps, dR, table = [], [], []
    for i, j in pairs:
        a, r = actual[i], replay[j]
        d = 1 if a["side"] == "long" else -1
        eb = _bps(a["entry"], r["entry"], d, True)
        e_bps.append(eb)
        if a["status"] == "closed" and r["status"] == "closed":
            dR.append(a["R"] - r["R"])
        table.append({"symbol": a["symbol"], "side": a["side"], "entry_time": a["entry_time"], "entry_journal": a["entry"],
                      "entry_replay": r["entry"], "entry_diff_bps": round(eb, 2) if np.isfinite(eb) else "",
                      "reason_journal": a["reason"], "reason_replay": r["reason"], "R_journal": a["R"], "R_replay": r["R"]})
    lines.append(f"entry price difference vs replay, bps (+ = worse): {_stats(e_bps)}")
    if dR:
        lines.append(f"R: journal sum {sum(actual[i]['R'] for i, j in pairs if np.isfinite(actual[i]['R'])):+.2f}, replay sum "
                     f"{sum(replay[j]['R'] for i, j in pairs if replay[j]['status'] == 'closed' and actual[i]['status'] == 'closed'):+.2f}, "
                     f"mean diff {np.mean(dR):+.4f} R, max |diff| {np.max(np.abs(dR)):.4f} R")
    w_state, w_rep = _f(state.get("equity")), float(res["curve"]["wallet"].iloc[-1]) if len(res["curve"]) else float("nan")
    if np.isfinite(w_state):
        lines.append(f"paper equity: state {w_state:.2f} vs replay {w_rep:.2f} -> {w_state - w_rep:+.2f} USDT")
    if miss:
        lines.append(f"MISSING in the journal - the replay expected ({len(miss)}):")
        lines += [f"  {replay[j]['symbol']} {replay[j]['side']} {replay[j]['entry_time']} @ {replay[j]['entry']:.6g} -> "
                  f"{replay[j]['reason']} R={replay[j]['R']:+.2f}" for j in sorted(miss, key=lambda j: replay[j]["entry_time"])[:20]]
        if len(miss) > 20:
            lines.append(f"  ... {len(miss) - 20} more")
    if extra:
        lines.append(f"EXTRA in the journal - not in the replay ({len(extra)}, of which {len(late)} after the replay end):")
        lines += [f"  {actual[i]['symbol']} {actual[i]['side']} {actual[i]['entry_time']} @ {actual[i]['entry']:.6g} -> {actual[i]['reason']}"
                  + (" (after the replay end)" if i in late else "") for i in extra[:20]]
    note = _missing_files_note(trades_path, state_path)
    if note:
        lines.append(note)
    if not actual:
        lines.append("journal and state hold no trades: look for 'data error: HTTP Error 400' in live/state/bot.log "
                     "(the shipped fetch_ratio asks Binance for 31 days of history and is refused; see results/replay_2026Q4.md)")
    return {"text": "\n".join(lines), "table": pd.DataFrame(table), "pairs": pairs, "missing": miss, "extra": extra, "late": late,
            "replay": res, "actual": actual}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--trades", required=True, help="trades_<mode>.csv written by the bot (may not exist yet)")
    ap.add_argument("--state", required=True, help="state_<mode>.json written by the bot")
    ap.add_argument("--mode", choices=["live", "paper", "crowd"], help="default: from the file name")
    ap.add_argument("--start", help="launch date (UTC), e.g. 2026-10-01; default: bot.log, else the earliest entry")
    ap.add_argument("--equity", type=float, help="equity at launch; default: bot.log, else 1000")
    ap.add_argument("--risk", type=float, help="RISK_PCT / CROWD_RISK_PCT; default: from risk_usd in the journal, else 0.25")
    ap.add_argument("--max-open-risk", type=float, default=3.0)
    ap.add_argument("--dd-halt", type=float, default=15.0)
    ap.add_argument("--symbols", nargs="+")
    ap.add_argument("--hedged", action="store_true")
    ap.add_argument("--log", help="bot.log; default: next to the state file")
    ap.add_argument("--patched", action="store_true", help="replay the bots with results/replay_bot_patches.diff applied")
    ap.add_argument("--csv", help="write the trade-by-trade comparison to this CSV")
    ap.add_argument("--refresh", action="store_true", help="re-download BingX candles first (needs network)")
    a = ap.parse_args(argv)
    mode = a.mode or infer_mode(a.trades, a.state)
    log_path = a.log or os.path.join(os.path.dirname(os.path.abspath(a.state)), "bot.log")
    bot_dir = R.patched_copy() if a.patched else None
    if a.refresh:
        R.fetch_all(a.start or "2026-10-01", log=lambda *_: None)
    if mode == "crowd":
        out = reconcile_crowd(a.trades, a.state, a.start, a.equity, a.risk if a.risk is not None else 0.25, a.symbols, log_path, bot_dir)
    else:
        out = reconcile_tsmom(a.trades, a.state, mode, a.start, a.equity, a.risk, a.max_open_risk, a.dd_halt, a.symbols,
                              log_path, bot_dir, hedged=a.hedged)
    print(out["text"])
    if a.csv:
        out["table"].to_csv(a.csv, index=False)
        print(f"table -> {a.csv}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
