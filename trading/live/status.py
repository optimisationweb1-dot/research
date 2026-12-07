#!/usr/bin/env python3
"""One-screen status of the bots and loggers, safe to paste into a chat.

    cd ~/research/trading && python3 -m live.status            # add --no-net to skip the reachability checks

Prints at most 60 lines: bots (equity, open positions with entry/stop, closed trades, sum and average R,
last run, last errors), loggers (first/last timestamp, snapshots or rows, largest gap, size), reachability
of the data sources (HTTP status only).
NEVER prints secrets: for live/.env only the NAMES of the keys that are set are shown, and every output line
is passed through a redactor (values from .env, URL query strings, bot tokens, long key-like strings).
Read-only: no orders, no keys used, nothing written.
"""
import argparse
import csv
import gzip
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
MAX_LINES = 60
UA = "research-status/1 (python-urllib)"
CHECKS = [
    ("BingX", "https://open-api.bingx.com/openApi/swap/v2/server/time", None),
    ("Binance fapi", "https://fapi.binance.com/fapi/v1/ping", None),
    ("Bybit", "https://api.bybit.com/v5/market/time", None),
    ("OKX", "https://www.okx.com/api/v5/public/time", None),
    ("Deribit", "https://www.deribit.com/api/v2/public/get_time", None),
    ("Hyperliquid", "https://api.hyperliquid.xyz/info", {"type": "exchangeStatus"}),
    ("CBOE IBIT", "https://cdn.cboe.com/api/global/delayed_quotes/options/IBIT.json", None),
    ("Binance vision", "https://data.binance.vision/", None),
]


# ------------------------------------------------------------------ redaction

def read_env(path):
    """-> {name: value}. Values are used ONLY to decide set / empty and to redact them from the output."""
    out = {}
    try:
        with open(path) as f:
            for line in f:
                line = line.strip()
                if line and not line.startswith("#") and "=" in line:
                    k, v = line.split("=", 1)
                    out[k.strip()] = v.strip().strip('"').strip("'")
    except OSError:
        pass
    return out


def _bare(v):
    """Value without a trailing inline comment (KEY=value   # note)."""
    return re.split(r"\s+#", v, maxsplit=1)[0].strip()


class Redactor:
    PATTERNS = [
        (re.compile(r"\b\d{6,}:[A-Za-z0-9_-]{25,}\b"), "<redacted:bot-token>"),
        (re.compile(r"(https?://[^\s?\"']+)\?[^\s\"']*"), r"\1?<redacted:query>"),
        (re.compile(r"(?i)\b(api[-_]?key|secret|signature|token|passphrase|password)\b(\s*[=:]\s*|\"\s*:\s*\")[^\s,&\"']+"),
         r"\1\2<redacted>"),
        (re.compile(r"\b[A-Za-z0-9_\-]{32,}\b"), "<redacted:long-string>"),
    ]

    def __init__(self, env):
        # every non-trivial .env value is treated as secret, whatever its name
        self.names = {}
        for k, v in env.items():
            for cand in {v, _bare(v)}:
                if len(cand) >= 6 and not re.fullmatch(r"[\d.]+|YES|NO", cand):
                    self.names[cand] = k
        self.values = sorted(self.names, key=len, reverse=True)

    def __call__(self, text):
        text = str(text)
        for v in self.values:
            if v in text:
                text = text.replace(v, f"<redacted:{self.names.get(v, 'env')}>")
        for rx, rep in self.PATTERNS:
            text = rx.sub(rep, text)
        return text


# ------------------------------------------------------------------ helpers

def _ts(x):
    try:
        t = datetime.fromisoformat(str(x).replace("Z", "+00:00"))
        return t if t.tzinfo else t.replace(tzinfo=timezone.utc)
    except (ValueError, TypeError):
        return None


def _fmt(t):
    return t.strftime("%Y-%m-%d %H:%M") if t else "n/a"


def _ago(t, now):
    if not t:
        return "n/a"
    s = (now - t).total_seconds()
    if s < 0:
        return "в будущем?"
    return f"{s / 60:.0f} мин назад" if s < 7200 else f"{s / 3600:.1f} ч назад" if s < 172800 else f"{s / 86400:.1f} дн назад"


def _mtime(path):
    try:
        return datetime.fromtimestamp(os.path.getmtime(path), timezone.utc)
    except OSError:
        return None


def _open(path):
    return gzip.open(path, "rt", errors="replace") if path.endswith(".gz") else open(path, errors="replace")


def _size(folder):
    tot = 0
    for root, _d, files in os.walk(folder):
        for n in files:
            try:
                tot += os.path.getsize(os.path.join(root, n))
            except OSError:
                pass
    return tot


def _num(x, nd=2):
    try:
        return f"{float(x):.{nd}f}"
    except (TypeError, ValueError):
        return "n/a"


def _tail(path, n=400, max_bytes=200_000):
    try:
        with open(path, "rb") as f:
            f.seek(0, os.SEEK_END)
            size = f.tell()
            f.seek(max(0, size - max_bytes))
            return f.read().decode("utf-8", "replace").splitlines()[-n:]
    except OSError:
        return []


def _gap_stats(stamps, unit_s=None):
    """stamps: iterable of epoch seconds. -> (n, largest gap in hours between consecutive stamps).
    unit_s: bucket the stamps first (liquidation rows are bucketed to minutes)."""
    xs = sorted({int(s // unit_s) * unit_s for s in stamps} if unit_s else stamps)
    if len(xs) < 2:
        return len(xs), 0.0
    return len(xs), max(b - a for a, b in zip(xs, xs[1:])) / 3600


# ------------------------------------------------------------------ bots

def trades_summary(path, rcol):
    if not os.path.exists(path):
        return "сделок 0"
    n, tot = 0, 0.0
    try:
        with open(path, newline="", errors="replace") as f:
            for row in csv.DictReader(f):
                try:
                    r = float(row.get(rcol) or "nan")
                except ValueError:
                    continue
                if r == r:
                    n += 1
                    tot += r
    except OSError:
        return "файл сделок не читается"
    if not n:
        return "сделок 0"
    return f"закрытых сделок {n}, сумма R {tot:+.2f}, средний R {tot / n:+.3f}"


def bots_section(state, now):
    L = ["БОТЫ"]
    for mode in ("live", "paper"):
        p = os.path.join(state, f"state_{mode}.json")
        if not os.path.exists(p):
            L.append(f"  TSMOM {mode}: файла состояния нет (бот не запускался)")
            continue
        try:
            st = json.load(open(p))
        except Exception as e:  # noqa: BLE001
            L.append(f"  TSMOM {mode}: state не читается ({type(e).__name__})")
            continue
        pos = st.get("positions") or {}
        L.append(f"  TSMOM {mode}: equity {_num(st.get('equity'))}, пик {_num(st.get('peak'))}, открыто {len(pos)}; "
                 f"{trades_summary(os.path.join(state, f'trades_{mode}.csv'), 'R_est')}; "
                 f"последний запуск {_ago(_mtime(p), now)}")
        for sym, x in list(pos.items())[:8]:
            L.append(f"    {sym.split('/')[0]} {x.get('side')} qty {x.get('qty')} вход {x.get('entry')} "
                     f"стоп {x.get('stop')} с {str(x.get('entry_time'))[:10]}")
        if len(pos) > 8:
            L.append(f"    … ещё {len(pos) - 8} позиций")
    p = os.path.join(state, "state_crowd_paper.json")
    if os.path.exists(p):
        try:
            st = json.load(open(p))
            pos = st.get("positions") or {}
            L.append(f"  Crowd 4h paper: equity {_num(st.get('equity'))}, открыто {len(pos)}, ждут входа "
                     f"{len(st.get('pending') or {})}; "
                     f"{trades_summary(os.path.join(state, 'trades_crowd_paper.csv'), 'R')}; "
                     f"последний запуск {_ago(_mtime(p), now)}")
            for base, x in list(pos.items())[:6]:
                L.append(f"    {base} {'long' if x.get('dir', 0) > 0 else 'short'} вход {_num(x.get('entry'), 6)} "
                         f"стоп {_num(x.get('stop'), 6)} цель {_num(x.get('target'), 6)}")
        except Exception as e:  # noqa: BLE001
            L.append(f"  Crowd 4h paper: state не читается ({type(e).__name__})")
    else:
        L.append("  Crowd 4h paper: файла состояния нет (бот не запускался)")
    if os.path.exists(os.path.join(state, "STOP")):
        L.append("  файл STOP существует: новые входы TSMOM отключены")
    log = _tail(os.path.join(state, "bot.log"))
    if log:
        L.append(f"  bot.log: последняя строка {log[-1][:20]}")
        bad = [x for x in log if re.search(r"(?i)error|exception|traceback|warning|halted", x)]
        for x in bad[-3:]:
            L.append(f"    ! {x[:170]}")
        if not bad:
            L.append("    ошибок в последних 400 строках нет")
    else:
        L.append("  bot.log: нет файла")
    for name in ("cron.log", "crowd_cron.log", "gex_cron.log", "hl_cron.log"):
        tb = [i for i, x in enumerate(_tail(os.path.join(state, name), 200)) if "Traceback" in x]
        if tb:
            lines = _tail(os.path.join(state, name), 200)
            L.append(f"  {name}: есть Traceback, последняя строка: {lines[-1][:150]}")
    return L


# ------------------------------------------------------------------ loggers

def gex_section(folder, now):
    files = sorted(n for n in (os.listdir(folder) if os.path.isdir(folder) else [])
                   if re.fullmatch(r"\d{4}-\d{2}\.jsonl(\.gz)?", n))
    if not files:
        return ["  gex: папки или файлов нет"]
    stamps, n, bad, ibit_err, v2 = [], 0, 0, 0, 0
    first = last = None
    for name in files:
        try:
            with _open(os.path.join(folder, name)) as f:
                for line in f:
                    m = re.match(r'\{"ts": "([^"]+)"', line) if line.rstrip().endswith("}") else None
                    t = _ts(m.group(1)) if m else None      # a line cut mid-write does not end with "}"
                    if not t:
                        bad += 1
                        continue
                    n += 1
                    first = first or t
                    last = t
                    stamps.append(t.timestamp())
                    if '"ibit": {"error"' in line:
                        ibit_err += 1
                    if '"v": 2' in line[:60]:
                        v2 += 1
        except (OSError, EOFError):
            bad += 1
    _slots, gap = _gap_stats(stamps)
    return [f"  gex: снимков {n} (v2 {v2}), {_fmt(first)} → {_fmt(last)} ({_ago(last, now)}), макс. пропуск {gap:.1f} ч, "
            f"IBIT с ошибкой {ibit_err}, битых строк {bad}, {_size(folder) / 1e6:.1f} МБ"]


def hl_section(folder, now):
    if not os.path.isdir(folder):
        return ["  hl: папки нет"]
    stamps = []
    first = last = None
    for name in sorted(os.listdir(folder)):
        if not re.fullmatch(r"agg_\d{4}-\d{2}\.csv", name):
            continue
        prev = None
        try:
            with open(os.path.join(folder, name), errors="replace") as f:
                next(f, None)
                for line in f:
                    s = line.split(",", 1)[0]
                    if s != prev:
                        prev = s
                        t = _ts(s)
                        if t:
                            first = first or t
                            last = t
                            stamps.append(t.timestamp())
        except OSError:
            pass
    n_pos = len([x for x in os.listdir(folder) if re.fullmatch(r"positions_\d{4}-\d{2}\.jsonl(\.gz)?", x)])
    ext = os.path.join(folder, "ext")
    n_ext = len([x for x in os.listdir(ext) if x.startswith("positions_")]) if os.path.isdir(ext) else 0
    L = []
    if not stamps:
        L.append(f"  hl: агрегатов agg_*.csv нет; файлов позиций {n_pos}, {_size(folder) / 1e6:.1f} МБ")
    else:
        _slots, gap = _gap_stats(stamps)
        L.append(f"  hl: прогонов {len(stamps)}, {_fmt(first)} → {_fmt(last)} ({_ago(last, now)}), макс. пропуск {gap:.1f} ч, "
                 f"файлов позиций {n_pos} + ext {n_ext}, {_size(folder) / 1e6:.1f} МБ")
    runs = sorted(x for x in (os.listdir(os.path.join(folder, "meta")) if os.path.isdir(os.path.join(folder, "meta")) else [])
                  if x.startswith("runs_"))
    if runs:
        tail = _tail(os.path.join(folder, "meta", runs[-1]), 1)
        try:
            r = json.loads(tail[-1])
            L.append(f"    последний прогон v2: кошельков {r.get('n_av')}+{r.get('n_ext')}, ok {r.get('n_ok')}, "
                     f"ошибок {r.get('n_err')}, {r.get('elapsed_s')} с, список от {r.get('list_date')}"
                     + (" (УСТАРЕЛ)" if r.get("list_stale") else ""))
        except Exception:  # noqa: BLE001
            pass
    return L


def liq_section(folder, now):
    files = sorted(n for n in (os.listdir(folder) if os.path.isdir(folder) else [])
                   if re.fullmatch(r"liq_\d{4}-\d{2}-\d{2}(_v2)?\.csv(\.gz)?", n))
    if not files:
        return ["  liq: папки или файлов нет"]
    minutes, n = set(), 0
    by_ex = {}
    first = last = None
    for name in files:
        try:
            with _open(os.path.join(folder, name)) as f:
                next(f, None)
                for line in f:
                    parts = line.split(",", 3)
                    if len(parts) < 3 or len(parts[0]) < 16:
                        continue
                    n += 1
                    by_ex[parts[1]] = by_ex.get(parts[1], 0) + 1
                    minutes.add(parts[0][:16])
                    if first is None:
                        first = parts[0]
                    last = parts[0]
        except (OSError, EOFError):
            pass
    stamps = [t.timestamp() for t in (_ts(m + ":00+00:00") for m in minutes) if t]
    _slots, gap = _gap_stats(stamps, 60)
    tl = _ts(last)
    L = [f"  liq: строк {n} {dict(sorted(by_ex.items()))}, {_fmt(_ts(first))} → {_fmt(tl)} ({_ago(tl, now)}), "
         f"макс. пропуск {gap:.1f} ч, файлов {len(files)}, {_size(folder) / 1e6:.1f} МБ"]
    meta = os.path.join(folder, "meta")
    hb = sorted(x for x in (os.listdir(meta) if os.path.isdir(meta) else []) if x.startswith("heartbeat_"))
    if hb:
        rows = [x.split(",") for x in _tail(os.path.join(meta, hb[-1]), 6)]
        rows = [r for r in rows if len(r) >= 10 and r[0][:2] == "20"]
        if rows:
            t_last = rows[-1][0]
            cur = [r for r in rows if r[0] == t_last]
            L.append(f"    heartbeat {_ago(_ts(t_last), now)}: "
                     + "; ".join(f"{r[1]} conn={r[2]} rows+{r[7]} reconn={r[9]}" for r in cur))
    else:
        L.append("    heartbeat-файла нет (логгер v1): тишину от падения не отличить — обновить логгер")
    return L


# ------------------------------------------------------------------ network

def check(name, url, payload, timeout=8):
    t0 = time.time()
    try:
        data = json.dumps(payload).encode() if payload is not None else None
        hdr = {"User-Agent": UA}
        if data:
            hdr["Content-Type"] = "application/json"
        with urllib.request.urlopen(urllib.request.Request(url, data=data, headers=hdr), timeout=timeout) as r:
            code = str(r.status)
    except urllib.error.HTTPError as e:
        code = str(e.code)
    except Exception as e:  # noqa: BLE001
        code = type(e).__name__
    return f"{name} {code} ({time.time() - t0:.1f}с)"


def net_section():
    with ThreadPoolExecutor(8) as ex:
        res = list(ex.map(lambda c: check(*c), CHECKS))
    return ["ДОСТУПНОСТЬ ИСТОЧНИКОВ (только HTTP-статус; 200 = ок, 403/451 = блокировка по IP)",
            "  " + "; ".join(res[:4]), "  " + "; ".join(res[4:])]


# ------------------------------------------------------------------ main

def build(state, env_path, net=True, now=None):
    now = now or datetime.now(timezone.utc)
    env = read_env(env_path)
    red = Redactor(env)
    L = [f"СТАТУС {now:%Y-%m-%d %H:%M} UTC | state: {os.path.basename(os.path.dirname(state.rstrip('/')))}/"
         f"{os.path.basename(state.rstrip('/'))}"]
    if os.path.exists(env_path):
        setk = sorted(k for k, v in env.items() if _bare(v))
        empty = sorted(k for k, v in env.items() if not _bare(v))
        L.append(".env: заданы " + (", ".join(setk) or "—") + (" | пустые: " + ", ".join(empty) if empty else ""))
    else:
        L.append(".env: файла нет")
    try:
        L += bots_section(state, now)
    except Exception as e:  # noqa: BLE001
        L.append(f"БОТЫ: ошибка чтения ({type(e).__name__})")
    L.append("ЛОГГЕРЫ")
    for name, fn in (("gex", gex_section), ("hl", hl_section), ("liq", liq_section)):
        try:
            L += fn(os.path.join(state, name), now)
        except Exception as e:  # noqa: BLE001
            L.append(f"  {name}: ошибка чтения ({type(e).__name__})")
    rep = os.path.join(state, "analysis_report.md")
    L.append(f"  отчёт анализа: {'есть, ' + _ago(_mtime(rep), now) if os.path.exists(rep) else 'нет (python3 -m live.analysis.run_all)'}")
    try:
        st = os.statvfs(state if os.path.isdir(state) else HERE)
        L.append(f"  диск: свободно {st.f_bavail * st.f_frsize / 1e9:.1f} ГБ")
    except OSError:
        pass
    if net:
        try:
            L += net_section()
        except Exception as e:  # noqa: BLE001
            L.append(f"ДОСТУПНОСТЬ: ошибка ({type(e).__name__})")
    L = [red(x)[:400] for x in L]
    if len(L) > MAX_LINES:
        L = L[:MAX_LINES - 1] + [f"… обрезано до {MAX_LINES} строк"]
    return L


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--state", default=os.environ.get("LIVE_STATE_DIR") or os.path.join(HERE, "state"))
    ap.add_argument("--env", default=os.path.join(HERE, ".env"))
    ap.add_argument("--no-net", action="store_true")
    a = ap.parse_args()
    print("\n".join(build(a.state, a.env, not a.no_net)))


if __name__ == "__main__":
    sys.exit(main())
