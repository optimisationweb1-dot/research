#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""journal_audit.py - turn a trading journal into an honest diagnosis.

Reads ONE journal file: closed round trips (trades.csv) OR single executions (fills.csv), or a raw
history file of BingX / Bitunix futures. Writes a short Russian report (markdown, at most 150 lines)
and a JSON file with every number. The question it answers: was the result BEFORE costs positive,
zero or negative, and how much of the loss is costs?

    python3 deploy/journal_audit.py live/state/outbox/zhao/fills.csv --out-dir live/state/outbox/zhao
    python3 deploy/journal_audit.py trades.csv --equity-usd 500 --tz Europe/Chisinau
    python3 deploy/journal_audit.py export.csv --show-mapping
    python3 deploy/journal_audit.py --help

Safety: it reads only the files named on the command line and writes only the files you ask for.
No network, no environment variables, no exchange keys, nothing is executed. Python 3.8+, standard
library only. A number that is not in the journal is reported as "нет данных", never as zero.
Research tool, not financial advice.
"""
import argparse
import csv
import gzip
import hashlib
import io
import json
import math
import os
import random
import re
import sys
import tempfile
import zipfile
from collections import OrderedDict
from datetime import datetime, timedelta, timezone
from statistics import NormalDist

VERSION = "1.0 (2026-12-07)"

# ---------------------------------------------------------------------------------- thresholds
MIN_TRADES = 30           # fewer closed round trips -> INSUFFICIENT-DATA; a subset below it is "too few"
T_SIG = 2.0               # |t| of the gross result per trade needed to call the edge positive / negative
GROSS_COVER = 0.90        # share of round trips that must have a gross result for a classification
RECON_TOL = 0.02          # reported PnL vs price-derived PnL: sum|difference| / sum|PnL| that still "matches"
DEFAULT_MAKER_BPS = 2.0   # per side [estimate: BingX / Bitunix VIP0 futures maker - check the fee page]
DEFAULT_TAKER_BPS = 5.0   # per side [estimate: BingX VIP0 taker; Bitunix VIP0 taker is about 6]
HALF_DRAWS = 200          # random halves in the "half the trades" what-if
MAX_MD_LINES = 150
MAX_FILE_MB = 300

ND = "нет данных"
TABLE_RU = {"symbol": "монета", "side": "сторона", "hour_block_utc": "часы входа UTC", "weekday": "день недели",
            "holding": "время в сделке", "month": "месяц", "strategy_tag": "метка стратегии"}
USD_LIKE = ("USDT", "USDC", "USD", "BUSD", "FDUSD", "TUSD", "USDE", "DAI", "VST")
QUOTE_SUFFIXES = ("USDT", "USDC", "BUSD", "FDUSD", "USD")
WEEKDAYS = ("Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Вс")
HOLD_BUCKETS = ((60, "< 1 мин"), (300, "1–5 мин"), (900, "5–15 мин"), (3600, "15–60 мин"),
                (4 * 3600, "1–4 ч"), (24 * 3600, "4–24 ч"), (7 * 86400, "1–7 дн"), (float("inf"), "> 7 дн"))

LABEL_RU = {
    "COSTS-KILLED": "сигнал до издержек в плюсе, но издержки больше этого плюса",
    "NO-EDGE": "сигнал не отличается от случайного входа, убыток — это издержки",
    "NEGATIVE-EDGE": "сигнал хуже случайного: убыток есть ещё до комиссий",
    "INSUFFICIENT-DATA": "данных недостаточно для вывода",
    "NET-POSITIVE": "по этому журналу убытка нет",
}
MEANING_RU = {
    "COSTS-KILLED": "Бот что-то находит, но комиссии, фандинг и проскальзывание съедают больше, чем он "
                    "зарабатывает. Лечится только исполнением (лимитные ордера, реже торговать, дальше цели), "
                    "и это надо доказать на новых данных.",
    "NO-EDGE": "В среднем бот угадывает не лучше монетки и платит за каждую попытку. Настройкой исполнения "
               "это не лечится: нужен другой сигнал, а не другие параметры.",
    "NEGATIVE-EDGE": "Убыток есть уже в ценах входа и выхода, до комиссий. В эти цены входят спред и "
                     "проскальзывание рыночных ордеров. Разворачивать сигнал вслепую нельзя: сначала проверить "
                     "исполнение и логику входа.",
    "INSUFFICIENT-DATA": "По этому файлу честный вывод сделать нельзя. Нужна более полная история, лучше всего "
                         "с биржи (исполнения, комиссии, фандинг).",
    "NET-POSITIVE": "Это не сходится со словами «почти всегда в минус». Проверить полноту выгрузки: все ли "
                    "монеты и периоды, учтены ли фандинг и комиссии, нет ли открытых позиций с убытком.",
}


class InputError(Exception):
    """A problem with the input that the operator can fix (message in plain English)."""


# ---------------------------------------------------------------------------------- column aliases
# Keys are header names after norm_header(): lower case, text in brackets removed, only a-z0-9 kept,
# a trailing "utc" removed. The first alias found wins; a column is used for one field only.
FILL_ALIASES = OrderedDict([
    ("ts", ["ts", "filledtm", "filledtime", "tradetime", "filltime", "exectime", "executiontime", "dealtime",
            "transacttime", "time", "timestamp", "datetime", "date", "ctime", "createtime", "createdtime",
            "createdat", "created", "updatetime", "mtime", "t"]),
    ("symbol", ["symbol", "pair", "tradingpair", "market", "instrument", "contract", "contracts", "futures",
                "ticker", "instid", "s"]),
    ("position_side", ["positionside", "posside", "positiondirection", "ps"]),
    ("side", ["side", "direction", "tradeside", "orderside", "action", "bs"]),
    ("qty", ["qty", "quantity", "volume", "executedqty", "filledqty", "tradeqty", "dealqty", "dealvolume",
             "filledquantity", "filledamount", "filled", "size", "vol", "baseqty", "amount"]),
    ("notional", ["notional", "quoteqty", "cumquote", "cost", "tradevalue", "turnover", "value", "amount",
                  "total"]),
    ("price", ["price", "tradeprice", "fillprice", "filledprice", "dealprice", "execprice", "executionprice",
               "avgprice", "averageprice", "avgfillprice", "avgfilledprice", "p"]),
    ("fee", ["fee", "feeusd", "fees", "commission", "tradingfee", "tradefee", "transactionfee", "feecost",
             "feeamount"]),
    ("fee_asset", ["feeasset", "feecurrency", "feecoin", "feeccy", "commissionasset", "currency"]),
    ("realized_pnl", ["realizedpnl", "realisedpnl", "rpnl", "closedpnl", "realizedprofit", "realisedprofit",
                      "profit", "pnl", "realizedpl"]),
    ("order_type", ["ordertype", "orderkind"]),
    ("maker_taker", ["makertaker", "takerormaker", "role", "roletype", "liquidity", "ismaker", "maker"]),
    ("trade_id", ["tradeid", "fillid", "execid", "executionid"]),
    ("order_id", ["orderidhash", "orderid", "orderno", "ordernumber", "order"]),
    ("reduce_only", ["reduceonly", "closeposition", "isclose"]),
    ("position_mode", ["positionmode", "posmode"]),
    ("leverage", ["leverage", "lever"]),
    ("status", ["status", "orderstatus", "state"]),
])
TRADE_ALIASES = OrderedDict([
    ("ts_open", ["tsopen", "opentime", "entrytime", "timeopen", "openedat", "opened", "opendate", "tentry",
                 "entrydate", "ctime", "createtime", "starttime"]),
    ("ts_close", ["tsclose", "closetime", "exittime", "timeclose", "closedat", "closed", "closedate", "texit",
                  "exitdate", "updatetime", "mtime", "endtime", "time", "timestamp", "date", "ts"]),
    ("symbol", FILL_ALIASES["symbol"]),
    ("side", ["side", "positionside", "direction", "dir", "posside"]),
    ("qty", ["qty", "quantity", "closepositionamt", "closedqty", "closedamount", "positionamt", "maxqty",
             "size", "volume", "amount"]),
    ("entry_price", ["entryprice", "entry", "avgentryprice", "averageentryprice", "openprice", "openavgprice",
                     "entryavgprice", "avgopenprice", "avgprice"]),
    ("exit_price", ["exitprice", "exit", "avgcloseprice", "closeprice", "avgexitprice", "closeavgprice",
                    "exitavgprice", "averagecloseprice"]),
    ("fee", ["feeusd", "fee", "fees", "commission", "positioncommission", "tradingfee", "totalfee"]),
    ("funding", ["fundingusd", "funding", "totalfunding", "fundingfee", "fundingfees"]),
    ("pnl_net", ["pnlusdnet", "netpnl", "pnlnet", "netprofit", "netpnlusd"]),
    ("pnl_gross", ["pnlusdgross", "grosspnl", "pnlgross", "realisedprofit", "grossprofit"]),
    ("pnl", ["pnl", "pnlusd", "realizedpnl", "realisedpnl", "closedpnl", "profit", "realizedprofit",
             "profitloss", "pl"]),
    ("exit_reason", ["exitreason", "closereason", "reason", "exittype", "closetype"]),
    ("order_type_entry", ["ordertypeentry", "entryordertype", "entrytype"]),
    ("order_type_exit", ["ordertypeexit", "exitordertype"]),
    ("leverage", ["leverage", "lever"]),
    ("strategy_tag", ["strategytag", "strategy", "tag", "setup", "signal", "bot"]),
    ("stop_price", ["stopprice", "stop", "sl", "stoploss", "stoplossprice"]),
])
# "created / modified" columns exist in order histories too: only these names mean "position opened at"
SPECIFIC_OPEN = ("tsopen", "opentime", "entrytime", "timeopen", "openedat", "opened", "opendate", "tentry",
                 "entrydate")
# headers whose meaning depends on the content of the column ("Type" = side or order type)
AMBIGUOUS_HEADERS = ("type", "tradetype", "operation", "ordertype", "direction", "action")
SCHEMA_HELP = """\
ACCEPTED INPUT (one file, or several files of the same kind; .csv, .csv.gz, or .xlsx first sheet;
delimiter , ; or tab is detected; lines before the header row are skipped)

A. trades.csv - one row per CLOSED round trip
   ts_open_utc, ts_close_utc, symbol, side(long|short), qty, entry_price, exit_price,
   fee_usd (cost, a positive number), funding_usd (signed: minus = paid, plus = received),
   pnl_usd_net (after fees and funding), exit_reason, order_type_entry, order_type_exit, leverage,
   strategy_tag; optional: pnl_usd_gross, stop_price.
   Needed at least: a PnL column, or side + qty + entry_price + exit_price.

B. fills.csv - one row per execution
   ts_utc, symbol, side(buy|sell), position_side(LONG|SHORT, hedge mode only), qty, price, fee,
   fee_asset, realized_pnl, order_type, maker_taker(maker|taker), order_id_hash.
   Needed at least: ts, side, qty, price. Round trips are rebuilt per symbol (and position side) with
   average-cost accounting: flat -> position -> flat is one round trip; a flip closes one and opens the next.

C. Raw history with exchange field names is recognised too (field names of the public API docs):
   BingX swap: positionHistory, fillHistory / allFillOrders, allOrders;
   Bitunix futures: get_history_positions, get_history_trades;
   ccxt fetch_my_trades dumps. Web-interface export files were NOT available for testing:
   run --show-mapping first and fix a wrong column with --map field=Header.

Timestamps: epoch seconds / milliseconds / microseconds, ISO 8601 with or without offset, 'YYYY-MM-DD HH:MM:SS',
'DD.MM.YYYY HH:MM:SS', Excel serial numbers. A time without an offset is taken as UTC unless the header says
otherwise ("Time(UTC+8)") or you pass --tz.

Fee sign: if most fee values are negative the file uses "minus = paid" and the tool flips it.
"""


# ---------------------------------------------------------------------------------- small parsers
def norm_header(h):
    """'Time(UTC+8)' -> ('time', 28800). Returns (key, tz_offset_seconds_or_None)."""
    s = (h or "").replace("﻿", "").strip().lower()
    tz = None
    m = re.search(r"(?:utc|gmt)\s*([+-])\s*(\d{1,2})(?::?(\d{2}))?", s)
    if m:
        tz = (1 if m.group(1) == "+" else -1) * (int(m.group(2)) * 3600 + int(m.group(3) or 0) * 60)
    elif re.search(r"\(\s*(?:utc|gmt)\s*\)", s):
        tz = 0
    s = re.sub(r"\(.*?\)|\[.*?\]", "", s)
    key = re.sub(r"[^a-z0-9]", "", s)
    if key.endswith("utc") and len(key) > 3:
        key = key[:-3]
        if tz is None:
            tz = 0
    return key, tz


DECIMAL_COMMA = [False]   # set per run: a file with ";" as the delimiter writes numbers as 0,5
_NUM_RE = re.compile(r"^[+-]?(\d+(\.\d*)?|\.\d+)([eE][+-]?\d+)?$")
_EMPTY = ("", "-", "--", "—", "n/a", "na", "nan", "none", "null", "nil")


def to_number(cell):
    """Tolerant number parser. Returns (value_or_None, trailing_asset_or_None).
    '1,234.56' '0,0012' '(1.5)' '-0.0123 USDT' '10x' '5%' are understood."""
    if cell is None:
        return None, None
    if isinstance(cell, (int, float)):
        return (None if isinstance(cell, float) and math.isnan(cell) else float(cell)), None
    s = str(cell).strip().replace("−", "-").replace(" ", "").replace(" ", "")
    if s.lower() in _EMPTY:
        return None, None
    asset = None
    m = re.match(r"^(.*?[\d.)])\s*([A-Za-z]{2,10})$", s)
    if m and not re.search(r"[eE][+-]?\d+$", s):
        s, asset = m.group(1).strip(), m.group(2).upper()
        if asset == "X":
            asset = None
    s = s.replace("$", "").replace("%", "").replace(" ", "").replace("'", "")
    if s.lower().endswith("x"):
        s = s[:-1]
    neg = False
    if s.startswith("(") and s.endswith(")"):
        neg, s = True, s[1:-1]
    if "," in s and "." in s:
        s = s.replace(",", "") if s.rfind(",") < s.rfind(".") else s.replace(".", "").replace(",", ".")
    elif "," in s:                 # "1,234" is one thousand ..., unless the file uses decimal commas ("0,402")
        thousands = re.match(r"^[+-]?[1-9]\d{0,2}(,\d{3})+$", s) and not DECIMAL_COMMA[0]
        s = s.replace(",", "") if thousands else s.replace(",", ".")
    if not _NUM_RE.match(s):
        return None, None
    v = float(s)
    if math.isnan(v) or math.isinf(v):
        return None, None
    return (-v if neg else v), asset


def num(cell):
    return to_number(cell)[0]


def fee_number(cell):
    """Like to_number, and also reads a ccxt fee cell: {'cost': 0.04, 'currency': 'USDT'}."""
    value, asset = to_number(cell)
    if value is None and cell and "cost" in str(cell):
        m = re.search(r"cost[\"']?\s*[:=]\s*[\"']?(-?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?)", str(cell))
        c = re.search(r"currency[\"']?\s*[:=]\s*[\"']?([A-Za-z0-9]+)", str(cell))
        if m:
            return float(m.group(1)), (c.group(1).upper() if c else None)
    return value, asset


def parse_bool(cell):
    s = str(cell or "").strip().lower()
    if s in ("1", "true", "yes", "y", "t", "да"):
        return True
    if s in ("0", "false", "no", "n", "f", "нет"):
        return False
    return None


def make_tz(spec):
    """'UTC', '+03:00', 'UTC+3', 'Europe/Chisinau' -> tzinfo. Named zones need Python 3.9+ (zoneinfo),
    or the backports.zoneinfo / dateutil package on Python 3.8."""
    if spec is None:
        return timezone.utc
    s = str(spec).strip()
    if s.upper() in ("UTC", "Z", "GMT", "UTC0", "UTC+0", "+00:00"):
        return timezone.utc
    m = re.match(r"^(?:UTC|GMT)?\s*([+-])\s*(\d{1,2})(?::?(\d{2}))?$", s, re.I)
    if m:
        sec = int(m.group(2)) * 3600 + int(m.group(3) or 0) * 60
        if sec > 14 * 3600:
            raise InputError("--tz %r: the offset is larger than 14 hours" % spec)
        return timezone((1 if m.group(1) == "+" else -1) * timedelta(seconds=sec))
    for mod in ("zoneinfo", "backports.zoneinfo"):
        try:
            zi = __import__(mod, fromlist=["ZoneInfo"])
            return zi.ZoneInfo(s)
        except ImportError:
            continue
        except Exception:
            raise InputError("--tz %r: unknown time zone name, or this system has no time zone database (tzdata). "
                             "Use a name such as Europe/Chisinau, or an offset such as +02:00" % spec)
    try:
        from dateutil import tz as _dtz
        z = _dtz.gettz(s)
        if z is not None:
            return z
    except ImportError:
        pass
    raise InputError("--tz %r: this Python (%d.%d) has no time zone database (zoneinfo). Give the offset "
                     "instead, for example --tz +02:00 (daylight saving time is then not handled: check the "
                     "summer and the winter months separately)" % (spec, sys.version_info[0], sys.version_info[1]))


_ISO_RE = re.compile(
    r"^(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})"
    r"(?:[T\s_]+(\d{1,2}):(\d{2})(?::(\d{2})(?:[.,](\d{1,9}))?)?)?"
    r"\s*(Z|UTC|GMT|[+-]\d{2}(?::?\d{2})?)?$", re.I)
_DMY_RE = re.compile(
    r"^(\d{1,2})([./-])(\d{1,2})\2(\d{4})"
    r"(?:[T\s_,]+(\d{1,2}):(\d{2})(?::(\d{2})(?:[.,](\d{1,9}))?)?)?"
    r"\s*(Z|UTC|GMT|[+-]\d{2}(?::?\d{2})?)?$", re.I)
_EPOCH0 = datetime(1970, 1, 1, tzinfo=timezone.utc)
_EXCEL0 = datetime(1899, 12, 30)


def _to_epoch(dt_naive, off, tz):
    if off is not None:
        return (dt_naive.replace(tzinfo=timezone.utc) - _EPOCH0).total_seconds() - off
    return (dt_naive.replace(tzinfo=tz) - _EPOCH0).total_seconds()


def _offset_seconds(tok):
    if not tok:
        return None
    if tok.upper() in ("Z", "UTC", "GMT"):
        return 0
    sign = 1 if tok[0] == "+" else -1
    digits = tok[1:].replace(":", "")
    return sign * (int(digits[:2]) * 3600 + int(digits[2:4] or 0) * 60)


TS_MIN, TS_MAX = 1230768000.0, 4102444800.0      # 2009-01-01 .. 2100-01-01: anything else is not a trade time


def parse_ts(cell, tz=timezone.utc, datefmt=None, dayfirst=None):
    """-> epoch seconds (float, UTC). Raises ValueError with a plain message."""
    t = _parse_ts(cell, tz, datefmt, dayfirst)
    if not TS_MIN <= t <= TS_MAX:
        raise ValueError("time %r is outside the years 2009-2100" % str(cell)[:32])
    return t


def _parse_ts(cell, tz, datefmt, dayfirst):
    s = str(cell if cell is not None else "").strip().strip('"').strip("'")
    if s.lower() in _EMPTY:
        raise ValueError("empty time")
    if _NUM_RE.match(s):
        v = float(s)
        for limit, unit in ((1e17, 10 ** 9), (1e14, 10 ** 6), (1e11, 10 ** 3)):
            if v >= limit:
                if s.lstrip("+").isdigit():                      # exact for whole seconds
                    whole, part = divmod(int(s), unit)
                    return whole + part / float(unit)
                return v / unit
        if v >= 1e8:
            return v
        if 20000 <= v < 80000:                                   # Excel serial date (local wall time)
            return _to_epoch(_EXCEL0 + timedelta(days=v), None, tz)
        raise ValueError("number %s is not an epoch time" % s[:24])
    if datefmt:
        try:
            dt = datetime.strptime(s, datefmt)
        except ValueError:
            raise ValueError("time %r does not match --datefmt %r" % (s[:32], datefmt))
        if dt.tzinfo is not None:
            return (dt - _EPOCH0).total_seconds()
        return _to_epoch(dt, None, tz)
    m = _ISO_RE.match(s)
    if m:
        y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
        g = m.groups()[3:]
    else:
        m = _DMY_RE.match(s)
        if not m:
            raise ValueError("cannot read the time %r (use --datefmt, e.g. '%%d/%%m/%%Y %%H:%%M:%%S')" % s[:32])
        a, sep, b, y = int(m.group(1)), m.group(2), int(m.group(3)), int(m.group(4))
        if sep == "." or dayfirst is True or (dayfirst is None and a > 12):
            d, mo = a, b
        elif dayfirst is False or b > 12:
            mo, d = a, b
        else:
            raise ValueError("ambiguous date %r: pass --dayfirst or --monthfirst" % s[:32])
        g = m.groups()[4:]
    hh, mi, ss = int(g[0] or 0), int(g[1] or 0), int(g[2] or 0)
    frac = float("0." + g[3]) if g[3] else 0.0
    try:
        dt = datetime(y, mo, d, hh, mi, ss)
    except ValueError:
        raise ValueError("impossible date or time %r" % s[:32])
    return _to_epoch(dt, _offset_seconds(g[4]), tz) + frac


def has_explicit_zone(cell):
    s = str(cell or "").strip()
    return bool(_NUM_RE.match(s)) or bool(re.search(r"(Z|UTC|GMT|[+-]\d{2}:?\d{2})$", s, re.I))


def norm_symbol(s):
    s = str(s or "").strip().upper().split(":")[0]
    s = re.sub(r"[-_ .]?(PERPETUAL|PERP|SWAP)$", "", s)
    return re.sub(r"[^A-Z0-9]", "", s)


def split_symbol(sym):
    for q in QUOTE_SUFFIXES:
        if sym.endswith(q) and len(sym) > len(q):
            return sym[:-len(q)], q
    return sym, None


def parse_fill_side(cell):
    """-> (side 'buy'|'sell'|None, position_side 'LONG'|'SHORT'|None, is_close True|None)."""
    s = str(cell or "").strip().lower()
    if not s:
        return None, None, None
    is_open = ("open" in s) or ("откр" in s)
    is_close = ("close" in s) or ("закр" in s) or ("reduce" in s)
    lng = ("long" in s) or ("лонг" in s)
    sht = ("short" in s) or ("шорт" in s)
    if (is_open or is_close) and (lng != sht):
        ps = "LONG" if lng else "SHORT"
        side = ("buy" if lng else "sell") if is_open and not is_close else ("sell" if lng else "buy")
        return side, ps, (True if is_close else None)
    if re.search(r"\b(buy|bid|bought)\b|покуп", s) or s in ("b", "1", "+1"):
        return "buy", None, (True if is_close else None)
    if re.search(r"\b(sell|ask|sold)\b|прода", s) or s in ("s", "-1"):
        return "sell", None, (True if is_close else None)
    if lng != sht:
        return ("buy" if lng else "sell"), None, None
    return None, None, None


def parse_trade_side(cell):
    s = str(cell or "").strip().lower()
    if ("long" in s) or ("лонг" in s) or re.search(r"\b(buy|bid)\b", s) or s in ("b", "l", "1", "+1", "1.0"):
        return "long"
    if ("short" in s) or ("шорт" in s) or re.search(r"\b(sell|ask)\b", s) or s in ("s", "-1", "-1.0"):
        return "short"
    return None


def parse_role(cell):
    s = str(cell or "").strip().lower()
    if s in ("maker", "m", "true", "1", "add", "passive") or "maker" in s:
        return "maker"
    if s in ("taker", "t", "false", "0", "remove", "aggressive") or "taker" in s:
        return "taker"
    return None


def role_from_order_type(cell):
    s = str(cell or "").strip().lower()
    if not s:
        return None
    if "market" in s or "liquidat" in s or s in ("stop", "sl", "tp") or "trigger" in s:
        return "taker"
    if "limit" in s or "post" in s or "maker" in s:
        return "maker"
    return None


def clean_text(cell, n=40):
    return re.sub(r"[^\w .:+/%-]", "", str(cell or "").strip(), flags=re.U)[:n]


# ---------------------------------------------------------------------------------- file reading
def _decode(raw, encoding=None):
    if encoding:
        return raw.decode(encoding, "replace")
    if raw[:3] == b"\xef\xbb\xbf":
        return raw[3:].decode("utf-8", "replace")
    if raw[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return raw.decode("utf-16", "replace")
    for enc in ("utf-8", "cp1251"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("latin-1", "replace")


def _read_xlsx(raw, sheet):
    """Minimal .xlsx reader (first worksheet by default): strings and numbers, no styles."""
    import xml.etree.ElementTree as ET
    ns = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
    try:
        z = zipfile.ZipFile(io.BytesIO(raw))
    except zipfile.BadZipFile:
        raise InputError("The file looks like .xlsx but cannot be opened as one. Save it as CSV and try again.")
    names = z.namelist()
    sheets = sorted((n for n in names if re.match(r"xl/worksheets/sheet\d+\.xml$", n)),
                    key=lambda n: int(re.findall(r"\d+", n)[-1]))
    if not sheets or sheet < 1 or sheet > len(sheets):
        raise InputError("The .xlsx file has %d worksheet(s); --sheet %d does not exist." % (len(sheets), sheet))

    def xml(name):
        data = z.read(name)
        if b"<!DOCTYPE" in data or b"<!ENTITY" in data:
            raise InputError("The .xlsx file contains XML entities; refusing to parse it. Save it as CSV.")
        return ET.fromstring(data)

    shared = []
    if "xl/sharedStrings.xml" in names:
        for si in xml("xl/sharedStrings.xml").iter(ns + "si"):
            shared.append("".join(t.text or "" for t in si.iter(ns + "t")))
    rows = []
    for row in xml(sheets[sheet - 1]).iter(ns + "row"):
        cells, pos = {}, 0
        for c in row.iter(ns + "c"):
            ref = c.get("r") or ""
            letters = re.match(r"[A-Z]+", ref)
            if letters:
                col = 0
                for ch in letters.group(0):
                    col = col * 26 + (ord(ch) - 64)
                pos = col - 1
            typ, v = c.get("t"), c.find(ns + "v")
            if typ == "s" and v is not None and v.text is not None:
                idx = int(v.text)
                val = shared[idx] if 0 <= idx < len(shared) else ""
            elif typ == "inlineStr":
                val = "".join(t.text or "" for t in c.iter(ns + "t"))
            else:
                val = v.text if v is not None and v.text is not None else ""
            cells[pos] = val
            pos += 1
        rows.append([cells.get(i, "") for i in range(max(cells) + 1)] if cells else [])
    return rows


def read_table(path, delimiter=None, encoding=None, sheet=1):
    """-> list of rows (lists of strings)."""
    if not os.path.isfile(path):
        raise InputError("File not found: %s" % path)
    size = os.path.getsize(path)
    if size > MAX_FILE_MB * 1024 * 1024:
        raise InputError("%s is %.0f MB; the limit is %d MB. Split it by month." % (path, size / 1048576.0,
                                                                                  MAX_FILE_MB))
    with open(path, "rb") as f:
        raw = f.read()
    if raw[:2] == b"\x1f\x8b":
        try:
            raw = gzip.decompress(raw)
        except (OSError, EOFError):
            raise InputError("%s looks like a .gz file but cannot be unpacked." % path)
    if raw[:4] == b"PK\x03\x04":
        return _read_xlsx(raw, sheet)
    text = _decode(raw, encoding)
    if not text.strip():
        return []
    if delimiter is None:
        head = [l for l in text.splitlines()[:30] if l.strip()]
        best, delimiter = 0, ","
        for d in (",", ";", "\t", "|"):
            counts = sorted(l.count(d) for l in head)
            score = counts[len(counts) // 2]
            if score > best:
                best, delimiter = score, d
    elif delimiter in ("\\t", "tab", "TAB"):
        delimiter = "\t"
    DECIMAL_COMMA[0] = (delimiter == ";")
    try:
        return [r for r in csv.reader(io.StringIO(text, newline=""), delimiter=delimiter)]
    except csv.Error as e:
        raise InputError("%s is not a readable CSV file: %s" % (path, e))


def find_header(rows):
    """Index of the header row: the first of the first 30 rows with at least 3 known column names."""
    known = set()
    for table in (FILL_ALIASES, TRADE_ALIASES):
        for al in table.values():
            known.update(al)
    known.update(AMBIGUOUS_HEADERS)
    first_nonempty = None
    for i, row in enumerate(rows[:30]):
        cells = [c for c in row if str(c).strip()]
        if not cells:
            continue
        if first_nonempty is None:
            first_nonempty = i
        hits = sum(1 for c in cells if norm_header(c)[0] in known)
        if hits >= 3 or (hits >= 2 and len(cells) <= 3):
            return i
    return first_nonempty


# ---------------------------------------------------------------------------------- column mapping
def map_columns(headers, aliases, user_map, prefer=None):
    """-> (OrderedDict field -> column index, tz hints {field: seconds}). user_map: field -> header text."""
    keys = [norm_header(h) for h in headers]
    claimed, out, tz_hint = set(), OrderedDict(), {}
    for field, src in user_map.items():
        if field not in aliases:
            continue
        want = norm_header(src)[0]
        idx = [i for i, h in enumerate(headers) if str(h).strip().lower() == src.strip().lower()]
        if not idx and want:
            idx = [i for i, (k, _) in enumerate(keys) if k == want]
        if not idx:
            raise InputError("--map %s=%s: the file has no column %r. Columns in the file: %s"
                             % (field, src, src, ", ".join(repr(h) for h in headers if str(h).strip())))
        out[field] = idx[0]
        claimed.add(idx[0])
    for field, al in aliases.items():
        if field in out:
            continue
        order = list(al)
        if prefer and field in prefer:
            order = prefer[field] + [a for a in order if a not in prefer[field]]
        for a in order:
            idx = [i for i, (k, _) in enumerate(keys) if k == a and i not in claimed]
            if idx:
                out[field] = idx[0]
                claimed.add(idx[0])
                break
    for field, i in out.items():
        if keys[i][1] is not None:
            tz_hint[field] = keys[i][1]
    return out, tz_hint


def _column_values(rows, idx, limit=60):
    vals = []
    for r in rows:
        if idx < len(r) and str(r[idx]).strip():
            vals.append(str(r[idx]).strip())
            if len(vals) >= limit:
                break
    return vals


def resolve_ambiguous(headers, rows, cmap, kind):
    """A column called Type / Direction / Action is the side or the order type, depending on its content."""
    used = set(cmap.values())
    for i, h in enumerate(headers):
        if i in used or norm_header(h)[0] not in AMBIGUOUS_HEADERS:
            continue
        vals = _column_values(rows, i)
        if not vals:
            continue
        if "side" not in cmap:
            parser = parse_fill_side if kind == "fills" else parse_trade_side
            ok = sum(1 for v in vals if (parser(v)[0] if kind == "fills" else parser(v)))
            if ok >= 0.8 * len(vals):
                cmap["side"] = i
                used.add(i)
                continue
        tfield = "order_type" if kind == "fills" else "order_type_entry"
        if tfield not in cmap and sum(1 for v in vals if role_from_order_type(v)) >= 0.5 * len(vals):
            cmap[tfield] = i
            used.add(i)
    return cmap


def detect_kind(headers, user_map, forced):
    keys = set(norm_header(h)[0] for h in headers)
    prefer = {}
    if "executedqty" in keys:                      # an ORDER history: the fill time is updateTime, qty is executedQty
        prefer = {"ts": ["updatetime", "mtime"], "qty": ["executedqty", "tradeqty"], "price": ["avgprice"]}
    if "tradeqty" in keys:                         # Bitunix order history: qty = ordered, tradeQty = filled
        prefer.setdefault("qty", []).insert(0, "tradeqty")
    tmap, ttz = map_columns(headers, TRADE_ALIASES, user_map)
    fmap, ftz = map_columns(headers, FILL_ALIASES, user_map, prefer)
    open_key = norm_header(headers[tmap["ts_open"]])[0] if "ts_open" in tmap else ""
    two_times = "ts_close" in tmap and (open_key in SPECIFIC_OPEN or "ts_open" in user_map)
    is_trades = two_times or ("entry_price" in tmap and "exit_price" in tmap)
    is_fills = all(k in fmap for k in ("ts", "qty", "price"))
    has_pnl = any(k in tmap for k in ("pnl_net", "pnl_gross", "pnl"))
    auto = forced in (None, "auto")
    if forced == "trades" or (auto and is_trades):
        return "trades", tmap, ttz
    if forced == "fills" or (auto and is_fills):
        return "fills", fmap, ftz
    if auto and has_pnl:                           # close time + PnL only: still a journal of round trips
        return "trades", tmap, ttz
    return None, tmap, ttz


def detect_format(headers):
    keys = set(norm_header(h)[0] for h in headers)
    if "tsopen" in keys and "tsclose" in keys:
        return "canonical trades.csv"
    if {"positioncommission", "avgcloseprice"} <= keys or {"netprofit", "closepositionamt"} <= keys:
        return "BingX swap positionHistory (API field names)"
    if "filledtm" in keys or ({"commission", "volume", "filledtime"} <= keys):
        return "BingX swap fillHistory / allFillOrders (API field names)"
    if {"executedqty", "cumquote"} <= keys or {"executedqty", "avgprice", "profit"} <= keys:
        return "BingX swap allOrders (API field names)"
    if {"entryprice", "closeprice", "maxqty"} <= keys:
        return "Bitunix futures get_history_positions (API field names)"
    if "roletype" in keys or {"realizedpnl", "ctime", "reduceonly"} <= keys:
        return "Bitunix futures get_history_trades / get_history_orders (API field names)"
    if "takerormaker" in keys:
        return "ccxt fetch_my_trades dump"
    if {"positionside", "makertaker"} <= keys or "orderidhash" in keys:
        return "canonical fills.csv"
    return "generic (columns matched by name)"


# ---------------------------------------------------------------------------------- rows -> records
class Ctx(object):
    """Parsing context: options, notes for the report, counters."""

    def __init__(self, args):
        self.args = args
        self.notes = []            # Russian lines for "Качество данных"
        self.warnings = []         # stronger problems (Russian), shown first
        self.skipped = OrderedDict()
        self.examples = []         # English, for stderr
        self.tz = make_tz(args.tz)
        self.tz_label = args.tz or "UTC"
        self.naive_seen = False
        self.exchange = "generic"
        self.seen_ids = set()      # (symbol, trade id) over all files
        self.dup_ids = 0

    def skip(self, reason, rowno=None, detail=None):
        self.skipped[reason] = self.skipped.get(reason, 0) + 1
        if rowno is not None and len(self.examples) < 8:
            self.examples.append("row %d: %s%s" % (rowno, reason, (" (%s)" % detail) if detail else ""))

    def note(self, text):
        if text not in self.notes:
            self.notes.append(text)

    def warn(self, text):
        if text not in self.warnings:
            self.warnings.append(text)


def _tz_for(field, tz_hint, ctx):
    """Zone for naive times of one column: --tz wins, then the header hint ('Time(UTC+8)'), then UTC."""
    if ctx.args.tz:
        if field in tz_hint and timezone(timedelta(seconds=tz_hint[field])).utcoffset(None) != \
                ctx.tz.utcoffset(datetime(2026, 1, 15)):
            ctx.note("Заголовок колонки времени указывает другой пояс, чем --tz; использован --tz (%s)."
                     % ctx.tz_label)
        return ctx.tz
    if field in tz_hint:
        sec = tz_hint[field]
        if sec:
            ctx.note("Пояс времени взят из заголовка колонки: UTC%+g ч." % (sec / 3600.0))
        return timezone(timedelta(seconds=sec))
    return timezone.utc


def _fee_sign(values):
    neg = sum(1 for v in values if v is not None and v < 0)
    pos = sum(1 for v in values if v is not None and v > 0)
    return -1.0 if neg > pos else 1.0


def _cell(row, cmap, field):
    i = cmap.get(field)
    return str(row[i]).strip() if i is not None and i < len(row) and row[i] is not None else ""


def parse_fills(rows, cmap, tz_hint, ctx, first_rowno):
    a = ctx.args
    tz = _tz_for("ts", tz_hint, ctx)
    fee_prices = dict(a.fee_asset_price or {})
    raw_fee = [fee_number(_cell(r, cmap, "fee"))[0] for r in rows] if "fee" in cmap else []
    fsign = _fee_sign(raw_fee)
    if "fee" in cmap and fsign < 0:
        ctx.note("Комиссии в файле записаны со знаком минус; это прочитано как расход.")
    fills = []
    for k, row in enumerate(rows):
        rowno = first_rowno + k
        if not any(str(c).strip() for c in row):
            continue
        qty, price = num(_cell(row, cmap, "qty")), num(_cell(row, cmap, "price"))
        status = _cell(row, cmap, "status").lower()
        if qty is None or qty == 0:
            ctx.skip("zero or empty quantity (order not filled%s)" % (": " + clean_text(status, 16) if status else ""))
            continue
        if price is None or price <= 0:
            ctx.skip("price missing or not positive", rowno)
            continue
        try:
            ts = parse_ts(_cell(row, cmap, "ts"), tz, a.datefmt, a.dayfirst)
        except ValueError as e:
            ctx.skip("unreadable time", rowno, str(e))
            continue
        if not has_explicit_zone(_cell(row, cmap, "ts")):
            ctx.naive_seen = True
        side, ps, is_close = parse_fill_side(_cell(row, cmap, "side")) if "side" in cmap else (None, None, None)
        if side is None:
            if "side" not in cmap:
                side = "sell" if qty < 0 else "buy"
            else:
                ctx.skip("side is not buy/sell", rowno, clean_text(_cell(row, cmap, "side"), 20))
                continue
        qty = abs(qty) * a.qty_mult
        if "position_side" in cmap:
            v = _cell(row, cmap, "position_side").upper()
            ps = "LONG" if "LONG" in v else ("SHORT" if "SHORT" in v else ps)
        ro = parse_bool(_cell(row, cmap, "reduce_only")) if "reduce_only" in cmap else None
        if ps is None and "HEDGE" in _cell(row, cmap, "position_mode").upper() and ro is not None:
            ps = ("SHORT" if side == "buy" else "LONG") if ro else ("LONG" if side == "buy" else "SHORT")
        if ro or is_close:
            is_close = True
        sym = norm_symbol(_cell(row, cmap, "symbol")) if "symbol" in cmap else (a.symbol or "UNKNOWN")
        if not sym:
            ctx.skip("empty symbol", rowno)
            continue
        fee_usd, fee_other, fee_asset = None, None, ""
        if "fee" in cmap:
            fv, inline_asset = fee_number(_cell(row, cmap, "fee"))
            asset = (_cell(row, cmap, "fee_asset").upper() if "fee_asset" in cmap else "") or inline_asset or ""
            if fv is not None:
                cost = fsign * fv
                fee_asset = asset or "USDT"
                base = split_symbol(sym)[0]
                if not asset or asset in USD_LIKE:
                    fee_usd = cost
                    if asset == "VST":
                        ctx.warn("Комиссии в VST: это демо-счёт BingX (виртуальные деньги), а не реальные средства.")
                    elif asset and asset not in ("USDT", "USD"):
                        ctx.note("Комиссии в %s приняты 1:1 к доллару." % asset)
                elif asset in fee_prices:
                    fee_usd = cost * fee_prices[asset]
                    ctx.note("Комиссии в %s пересчитаны по цене из --fee-asset-price (%g $) [оценка]."
                             % (asset, fee_prices[asset]))
                elif asset == base:
                    fee_usd = cost * price
                    ctx.note("Комиссии в %s пересчитаны в доллары по цене этой же сделки." % asset)
                else:
                    fee_other = (asset, cost)
        rp = num(_cell(row, cmap, "realized_pnl")) if "realized_pnl" in cmap else None
        tid = _cell(row, cmap, "trade_id")
        if tid:
            if (sym, tid) in ctx.seen_ids:
                ctx.dup_ids += 1
                continue
            ctx.seen_ids.add((sym, tid))
        role = parse_role(_cell(row, cmap, "maker_taker")) if "maker_taker" in cmap else None
        otype = clean_text(_cell(row, cmap, "order_type"), 24).lower() if "order_type" in cmap else ""
        fills.append({"ts": ts, "symbol": sym, "side": side, "ps": ps, "qty": qty, "price": price,
                      "fee": fee_usd, "fee_other": fee_other, "fee_asset": fee_asset, "has_fee_col": "fee" in cmap,
                      "rpnl": rp,
                      "role": role, "role_src": "role" if role else None, "otype": otype,
                      "is_close": is_close, "lev": num(_cell(row, cmap, "leverage")),
                      "oid": _cell(row, cmap, "order_id"), "seq": k,
                      "notional_col": num(_cell(row, cmap, "notional")) if "notional" in cmap else None})
        if role is None and otype:
            r2 = role_from_order_type(otype)
            if r2:
                fills[-1]["role"], fills[-1]["role_src"] = r2, "order_type"
    if fills and fills[0]["ts"] > fills[-1]["ts"]:
        fills.reverse()                                   # newest-first export: keep the order inside one second
    fills.sort(key=lambda f: f["ts"])
    _check_qty_unit(fills, ctx)
    return fills


def _check_qty_unit(fills, ctx):
    """If the file has a quote-value column, qty * price must equal it; a stable ratio = contract size."""
    by_sym = {}
    for f in fills:
        if f["notional_col"]:
            by_sym.setdefault(f["symbol"], []).append(abs(f["notional_col"]) / (f["qty"] * f["price"]))
    for sym, ratios in sorted(by_sym.items()):
        ratios.sort()
        med = ratios[len(ratios) // 2]
        if abs(med - 1) <= 0.02:
            continue
        lo, hi = ratios[int(0.1 * (len(ratios) - 1))], ratios[int(0.9 * (len(ratios) - 1))]
        if med > 0 and lo >= 0.99 * med and hi <= 1.01 * med:
            for f in fills:
                if f["symbol"] == sym:
                    f["qty"] *= med
            ctx.note("%s: количество в файле — не в монетах (контракты?); умножено на %.6g, чтобы сойтись с "
                     "колонкой стоимости сделки." % (sym, med))
        else:
            ctx.warn("%s: количество × цена не сходится с колонкой стоимости (медиана отношения %.4g). "
                     "Оборот и bps по этой монете ненадёжны; проверить --show-mapping и --qty-mult." % (sym, med))


# ---------------------------------------------------------------------------------- fills -> round trips
def _new_cycle(f, direction, hedge):
    return {"symbol": f["symbol"], "dir": direction, "ps": f["ps"] if hedge else None, "t_open": f["ts"],
            "pos": 0.0, "in_qty": 0.0, "in_notional": 0.0, "out_qty": 0.0, "out_notional": 0.0,
            "fee": 0.0, "fee_seen": False, "fee_missing": 0, "fee_other": {}, "rpnl": 0.0, "rpnl_seen": False,
            "n_fills": 0, "taker": 0.0, "maker": 0.0, "role_src": set(), "otype_in": f["otype"], "otype_out": "",
            "lev": f["lev"], "t_last": f["ts"]}


def _apply(cyc, f, q, opening, rpnl_share=1.0):
    """Book q units of fill f into cycle cyc: q / f.qty of its fee, rpnl_share of its reported realized PnL."""
    share = q / f["qty"] if f["qty"] else 0.0
    notional = q * f["price"]
    if opening:
        cyc["in_qty"] += q
        cyc["in_notional"] += notional
        cyc["pos"] += q
    else:
        cyc["out_qty"] += q
        cyc["out_notional"] += notional
        cyc["pos"] -= q
        cyc["otype_out"] = f["otype"]
    if f["rpnl"] is not None and rpnl_share:
        cyc["rpnl"] += f["rpnl"] * rpnl_share
        cyc["rpnl_seen"] = True
    if f["fee"] is not None:
        cyc["fee"] += f["fee"] * share
        cyc["fee_seen"] = True
    elif f["fee_other"] is not None:
        asset, amount = f["fee_other"]
        cyc["fee_other"][asset] = cyc["fee_other"].get(asset, 0.0) + amount * share
    elif f["has_fee_col"]:
        cyc["fee_missing"] += 1
    if f["role"] == "taker":
        cyc["taker"] += notional
    elif f["role"] == "maker":
        cyc["maker"] += notional
    if f["role_src"]:
        cyc["role_src"].add(f["role_src"])
    cyc["n_fills"] += 1
    cyc["t_last"] = f["ts"]


def _close_cycle(cyc):
    gross = cyc["dir"] * (cyc["out_notional"] - cyc["in_notional"])
    has_other = bool(cyc["fee_other"])
    fee = cyc["fee"] if (cyc["fee_seen"] or has_other) else None
    return {"t_open": cyc["t_open"], "t_close": cyc["t_last"], "symbol": cyc["symbol"],
            "side": "long" if cyc["dir"] > 0 else "short", "qty": cyc["in_qty"],
            "entry": cyc["in_notional"] / cyc["in_qty"], "exit": cyc["out_notional"] / cyc["out_qty"],
            "notional": cyc["in_notional"], "turnover": cyc["in_notional"] + cyc["out_notional"],
            "gross": gross, "fee": fee, "funding": None,
            "net": (gross - fee) if fee is not None else None,
            "fee_other": dict(cyc["fee_other"]), "fee_incomplete": has_other or cyc["fee_missing"] > 0,
            "rpnl": cyc["rpnl"] if cyc["rpnl_seen"] else None, "n_fills": cyc["n_fills"],
            "taker": cyc["taker"], "maker": cyc["maker"], "role_src": sorted(cyc["role_src"]),
            "exit_reason": "", "otype_in": cyc["otype_in"], "otype_out": cyc["otype_out"],
            "leverage": cyc["lev"], "tag": "", "stop": None, "hedge": cyc["ps"] is not None}


def _closes_unseen_position(f):
    """A fill that meets a flat book but carries a realized PnL was closing a position opened before the journal
    starts. A "PnL" that only equals the fill's own fee (some exports book the fee there) does not count."""
    rp, fee = f["rpnl"], f["fee"]
    if rp is None or abs(rp) <= 1e-12:
        return False
    return not (fee is not None and abs(abs(rp) - abs(fee)) <= 1e-6 * max(1.0, abs(fee)))


def build_round_trips(fills):
    """Average-cost accounting per (symbol, position side). Returns (trips, open_positions, orphans).
    One-way mode: a fill larger than the position flips it (closes one round trip, opens the next).
    Hedge mode: LONG and SHORT of one symbol are separate books; a close larger than the book is an orphan.
    A closing fill with no position in the book (history starts mid-position) is an orphan, never a trade."""
    books, trips, orphans = {}, [], []
    for f in fills:
        hedge = f["ps"] in ("LONG", "SHORT")
        key = (f["symbol"], f["ps"] if hedge else "BOTH")
        cyc = books.get(key)
        signed = 1 if f["side"] == "buy" else -1
        q = f["qty"]
        if hedge:
            direction = 1 if f["ps"] == "LONG" else -1
            opening = (signed == direction)
        else:
            direction = cyc["dir"] if cyc else signed
            opening = (signed == direction)
            if cyc is None and (f["is_close"] or _closes_unseen_position(f)):
                opening = False                                     # a close of a position we never saw opened
        if opening:
            if cyc is None:
                cyc = books[key] = _new_cycle(f, direction, hedge)
            _apply(cyc, f, q, True)
            continue
        have = cyc["pos"] if cyc else 0.0
        close_q = min(q, have)
        rest = q - close_q
        if rest <= 1e-9 * q:
            rest = 0.0
        flip = bool(rest) and not hedge and close_q > 0 and not f["is_close"]
        if close_q > 0:                       # the exchange's realized PnL of a flipping fill is all from the close
            _apply(cyc, f, close_q, False, 1.0 if (flip or not rest) else close_q / q)
            if cyc["pos"] <= 1e-9 * cyc["in_qty"]:
                trips.append(_close_cycle(cyc))
                books.pop(key)
                cyc = None
        if rest:
            if flip:                                                 # the remainder opens the other side
                cyc = books[key] = _new_cycle(f, signed, False)
                _apply(cyc, f, rest, True, 0.0)
            else:
                share = rest / q
                orphans.append({"symbol": f["symbol"], "ts": f["ts"], "qty": rest,
                                "fee": f["fee"] * share if f["fee"] is not None else None,
                                "rpnl": f["rpnl"] * share if f["rpnl"] is not None else None})
    open_positions = []
    for key in sorted(books):
        cyc = books[key]
        avg = cyc["in_notional"] / cyc["in_qty"]
        open_positions.append({
            "symbol": cyc["symbol"], "side": "long" if cyc["dir"] > 0 else "short", "qty": cyc["pos"],
            "avg_entry": avg, "opened_utc": iso(cyc["t_open"]),
            "realized_gross_so_far": cyc["dir"] * (cyc["out_notional"] - cyc["out_qty"] * avg),
            "fees_so_far": cyc["fee"] if cyc["fee_seen"] else None, "unrealized": None})
    return trips, open_positions, orphans


# ---------------------------------------------------------------------------------- trades (round trips)
def parse_trades(rows, cmap, tz_hint, ctx, first_rowno):
    a = ctx.args
    tz_o, tz_c = _tz_for("ts_open", tz_hint, ctx), _tz_for("ts_close", tz_hint, ctx)
    fsign = _fee_sign([num(_cell(r, cmap, "fee")) for r in rows]) if "fee" in cmap else 1.0
    if "fee" in cmap and fsign < 0:
        ctx.note("Комиссии в файле записаны со знаком минус; это прочитано как расход.")
    funding_sign = -1.0 if a.funding_sign == "positive-paid" else 1.0
    raw = []
    for k, row in enumerate(rows):
        rowno = first_rowno + k
        if not any(str(c).strip() for c in row):
            continue
        t_open = t_close = None
        try:
            if _cell(row, cmap, "ts_open"):
                t_open = parse_ts(_cell(row, cmap, "ts_open"), tz_o, a.datefmt, a.dayfirst)
                ctx.naive_seen = ctx.naive_seen or not has_explicit_zone(_cell(row, cmap, "ts_open"))
            if _cell(row, cmap, "ts_close"):
                t_close = parse_ts(_cell(row, cmap, "ts_close"), tz_c, a.datefmt, a.dayfirst)
                ctx.naive_seen = ctx.naive_seen or not has_explicit_zone(_cell(row, cmap, "ts_close"))
        except ValueError as e:
            ctx.skip("unreadable time", rowno, str(e))
            continue
        side = parse_trade_side(_cell(row, cmap, "side")) if "side" in cmap else None
        qty = num(_cell(row, cmap, "qty"))
        entry, exit_ = num(_cell(row, cmap, "entry_price")), num(_cell(row, cmap, "exit_price"))
        if qty is not None:
            if qty < 0 and side is None:
                side = "short"
            qty = abs(qty) * a.qty_mult
        if entry is not None and entry <= 0:
            entry = None
        if exit_ is not None and exit_ <= 0:
            exit_ = None
        fee = num(_cell(row, cmap, "fee"))
        funding = num(_cell(row, cmap, "funding"))
        r = {"t_open": t_open, "t_close": t_close,
             "symbol": norm_symbol(_cell(row, cmap, "symbol")) if "symbol" in cmap else (a.symbol or "UNKNOWN"),
             "side": side, "qty": qty, "entry": entry, "exit": exit_,
             "fee": fsign * fee if fee is not None else None,
             "funding": funding_sign * funding if funding is not None else None,
             "rep_net": num(_cell(row, cmap, "pnl_net")), "rep_gross": num(_cell(row, cmap, "pnl_gross")),
             "rep_amb": num(_cell(row, cmap, "pnl")),
             "exit_reason": clean_text(_cell(row, cmap, "exit_reason")).lower(),
             "otype_in": clean_text(_cell(row, cmap, "order_type_entry"), 24).lower(),
             "otype_out": clean_text(_cell(row, cmap, "order_type_exit"), 24).lower(),
             "leverage": num(_cell(row, cmap, "leverage")), "tag": clean_text(_cell(row, cmap, "strategy_tag")),
             "stop": num(_cell(row, cmap, "stop_price")), "seq": k}
        px = None
        if side and qty and entry and exit_:
            px = (1 if side == "long" else -1) * qty * (exit_ - entry)
        r["px_gross"] = px
        if px is None and r["rep_net"] is None and r["rep_gross"] is None and r["rep_amb"] is None:
            ctx.skip("no PnL and no side/qty/entry/exit to compute it", rowno)
            continue
        if t_open is not None and t_close is not None and t_close < t_open:
            ctx.skip("close time before open time", rowno)
            continue
        raw.append(r)
    return _resolve_pnl(raw, ctx)


def _fit(raw, key):
    """How well does column `key` match the price result as NET and as GROSS: (err_net, err_gross, n)."""
    e_net = e_gross = scale = 0.0
    n = 0
    for r in raw:
        if r[key] is None or r["px_gross"] is None:
            continue
        n += 1
        scale += abs(r["px_gross"])
        e_gross += abs(r[key] - r["px_gross"])
        e_net += abs(r[key] - (r["px_gross"] - (r["fee"] or 0.0) + (r["funding"] or 0.0)))
    if n == 0 or scale <= 0:
        return None, None, n
    return e_net / scale, e_gross / scale, n


def _resolve_pnl(raw, ctx):
    a = ctx.args
    has_cost = any((r["fee"] or 0.0) != 0 or (r["funding"] or 0.0) != 0 for r in raw)
    amb_is = None
    if any(r["rep_amb"] is not None for r in raw):
        e_net, e_gross, n = _fit(raw, "rep_amb")
        if a.pnl_is in ("net", "gross"):
            amb_is = a.pnl_is
        elif ctx.exchange == "bitunix":
            amb_is = "gross"
            ctx.note("Колонка PnL прочитана как результат ДО комиссий и фандинга (так описано в документации "
                     "Bitunix для истории позиций).")
        elif n and min(e_net, e_gross) <= RECON_TOL:
            amb_is = "gross" if (e_gross < e_net and has_cost) else "net"
            if amb_is == "gross":
                ctx.note("Колонка PnL совпадает с результатом по ценам ДО комиссий: прочитана как валовой результат.")
        else:
            amb_is = "net"
            ctx.note("Колонка PnL без уточнения принята за чистый результат (после комиссий) — допущение; "
                     "если это результат до комиссий, запустить с --pnl-is gross.")
    net_is_gross = False
    if any(r["rep_net"] is not None for r in raw) and a.pnl_is != "net":
        e_net, e_gross, n = _fit(raw, "rep_net")
        if n and has_cost and e_gross <= RECON_TOL and e_net > RECON_TOL:
            net_is_gross = True
            ctx.warn("Колонка «чистый PnL» в журнале совпадает с результатом по ценам ДО комиссий: журнал бота "
                     "комиссии не учитывает. Она прочитана как валовой результат.")
    no_fee_col = all(r["fee"] is None for r in raw)
    if no_fee_col and raw:
        e_net, e_gross, n = _fit(raw, "rep_net") if any(r["rep_net"] is not None for r in raw) else \
            _fit(raw, "rep_amb")
        if n and e_gross is not None and e_gross <= RECON_TOL and a.pnl_is != "net":
            net_is_gross = True
            if amb_is == "net":
                amb_is = "gross"
            ctx.warn("В журнале нет комиссий, а PnL совпадает с результатом по ценам: это результат ДО комиссий. "
                     "Чистый результат по этому файлу неизвестен.")
    trips, mism_abs, mism_scale, mism_n = [], 0.0, 0.0, 0
    for r in raw:
        net_rep = r["rep_net"] if not net_is_gross else None
        gross_rep = r["rep_gross"]
        if gross_rep is None and net_is_gross:
            gross_rep = r["rep_net"]
        if r["rep_amb"] is not None:
            if amb_is == "net" and net_rep is None:
                net_rep = r["rep_amb"]
            elif amb_is == "gross" and gross_rep is None:
                gross_rep = r["rep_amb"]
        fee, funding, px = r["fee"], r["funding"], r["px_gross"]
        if net_rep is not None:
            net = net_rep
            gross = gross_rep if gross_rep is not None else \
                (net + fee - (funding or 0.0) if fee is not None else px)
        elif gross_rep is not None:
            gross = gross_rep
            net = gross - fee + (funding or 0.0) if fee is not None else None
        else:
            gross = px
            net = gross - fee + (funding or 0.0) if (fee is not None and gross is not None) else None
        if px is not None and gross is not None:
            mism_abs += abs(gross - px)
            mism_scale += abs(px)
            mism_n += 1
        notional = r["qty"] * r["entry"] if (r["qty"] and r["entry"]) else None
        turnover = r["qty"] * (r["entry"] + r["exit"]) if (r["qty"] and r["entry"] and r["exit"]) else None
        taker = maker = 0.0
        src = []
        for otype, leg in ((r["otype_in"], r["entry"]), (r["otype_out"], r["exit"])):
            role = role_from_order_type(otype)
            if role and r["qty"] and leg:
                src = ["order_type"]
                if role == "taker":
                    taker += r["qty"] * leg
                else:
                    maker += r["qty"] * leg
        trips.append({"t_open": r["t_open"], "t_close": r["t_close"], "symbol": r["symbol"], "side": r["side"],
                      "qty": r["qty"], "entry": r["entry"], "exit": r["exit"], "notional": notional,
                      "turnover": turnover, "gross": gross, "fee": fee, "funding": funding, "net": net,
                      "fee_other": {}, "fee_incomplete": False, "rpnl": None, "n_fills": None,
                      "taker": taker, "maker": maker, "role_src": src, "exit_reason": r["exit_reason"],
                      "otype_in": r["otype_in"], "otype_out": r["otype_out"], "leverage": r["leverage"],
                      "tag": r["tag"], "stop": r["stop"], "hedge": False, "seq": r["seq"]})
    recon = None
    if mism_n and mism_scale > 0:
        rel = mism_abs / mism_scale
        recon = {"against": "qty x (exit - entry)", "trades_compared": mism_n, "relative_difference": rel,
                 "status": "OK" if rel <= RECON_TOL else "MISMATCH"}
        if rel > RECON_TOL:
            ctx.warn("PnL из журнала не сходится с расчётом «количество × разница цен» (расхождение %.0f%% от "
                     "суммы). Возможны: количество в контрактах (--qty-mult), усреднённые цены, частичные "
                     "закрытия. Оборот и bps ненадёжны." % (100 * rel))
    return trips, recon


# ---------------------------------------------------------------------------------- side files
def _simple_table(path, ctx, value_aliases, what):
    rows = read_table(path, ctx.args.delimiter, ctx.args.encoding)       # sets DECIMAL_COMMA for this file
    h = find_header(rows)
    if h is None:
        return [], {}
    headers = rows[h]
    keys = [norm_header(x) for x in headers]

    def col(aliases):
        for al in aliases:
            for i, (k, _) in enumerate(keys):
                if k == al:
                    return i
        return None
    ti = col(["ts", "time", "timestamp", "datetime", "date", "ctime", "createtime"])
    vi = col(value_aliases)
    if ti is None or vi is None:
        raise InputError("%s (%s): need a time column and a value column (%s). Columns found: %s"
                         % (path, what, ", ".join(value_aliases[:4]), ", ".join(repr(x) for x in headers)))
    tz = timezone(timedelta(seconds=keys[ti][1])) if (keys[ti][1] is not None and not ctx.args.tz) else ctx.tz
    out = []
    extra = {"symbol": col(["symbol", "pair", "market", "contract"]),
             "type": col(["type", "incometype", "kind", "direction", "info", "category"])}
    for r in rows[h + 1:]:
        if ti >= len(r) or vi >= len(r):
            continue
        v = num(r[vi])
        if v is None:
            continue
        try:
            t = parse_ts(r[ti], tz, ctx.args.datefmt, ctx.args.dayfirst)
        except ValueError:
            continue
        rec = {"ts": t, "value": v}
        for name, i in extra.items():
            rec[name] = str(r[i]).strip() if i is not None and i < len(r) else ""
        out.append(rec)
    out.sort(key=lambda x: x["ts"])
    return out, extra


def load_equity(path, ctx):
    rows, _ = _simple_table(path, ctx, ["equityusd", "equity", "balance", "walletbalance", "accountvalue",
                                        "totalequity", "nav", "total"], "equity")
    return [(r["ts"], r["value"]) for r in rows]


def load_cashflows(path, ctx):
    rows, _ = _simple_table(path, ctx, ["amountusd", "amount", "value", "income", "change", "usd"], "cashflows")
    out = []
    for r in rows:
        v, typ = r["value"], r["type"].lower()
        if v > 0 and ("withdraw" in typ or "вывод" in typ or typ == "out"):
            v = -v
        out.append((r["ts"], v))
    return out


def load_funding(path, ctx):
    rows, extra = _simple_table(path, ctx, ["fundingusd", "funding", "fundingfee", "income", "amountusd",
                                            "amount", "value"], "funding")
    sign = -1.0 if ctx.args.funding_sign == "positive-paid" else 1.0
    out = []
    for r in rows:
        if extra.get("type") is not None and r["type"] and "fund" not in r["type"].lower():
            continue
        out.append({"ts": r["ts"], "symbol": norm_symbol(r["symbol"]), "value": sign * r["value"]})
    return out


def allocate_funding(trips, funding):
    """Each funding payment goes to the round trip(s) of its symbol that were open at that moment.
    Used only for round trips rebuilt from fills (their net result is gross - fees until now)."""
    by_sym = {}
    for t in trips:
        by_sym.setdefault(t["symbol"], []).append(t)
        t["funding"] = 0.0
    unallocated, n_alloc = 0.0, 0
    for f in funding:
        cands = by_sym.get(f["symbol"]) if f["symbol"] else None
        if cands is None and not f["symbol"] and len(by_sym) == 1:
            cands = list(by_sym.values())[0]
        hit = [t for t in (cands or []) if t["t_open"] <= f["ts"] <= t["t_close"]]
        if not hit:                     # a per-position total is stamped a moment after the last fill: 2 min of slack
            hit = [t for t in (cands or []) if t["t_open"] - 120 <= f["ts"] <= t["t_close"] + 120]
        if not hit:
            unallocated += f["value"]
            continue
        n_alloc += 1
        for t in hit:
            t["funding"] += f["value"] / len(hit)
    for t in trips:
        if t["net"] is not None:
            t["net"] += t["funding"]
    return unallocated, n_alloc


# ---------------------------------------------------------------------------------- statistics
def mean(xs):
    return sum(xs) / len(xs) if xs else None


def stdev(xs):
    n = len(xs)
    if n < 2:
        return None
    m = sum(xs) / n
    return math.sqrt(sum((x - m) ** 2 for x in xs) / (n - 1))


def tstat(xs):
    sd = stdev(xs)
    if not xs or sd is None or sd <= 0:
        return None
    return mean(xs) / (sd / math.sqrt(len(xs)))


def tstat_cluster(xs, keys):
    """t with the standard error clustered by key (trades of one day are not independent)."""
    n = len(xs)
    if n < 2:
        return None
    m = sum(xs) / n
    sums = {}
    for x, k in zip(xs, keys):
        sums[k] = sums.get(k, 0.0) + (x - m)
    g = len(sums)
    if g < 2:
        return None
    se = math.sqrt(sum(e * e for e in sums.values()) * g / (g - 1)) / n
    return m / se if se > 0 else None


def conservative_t(xs, keys):
    """The t-statistic closer to zero of: plain, clustered by UTC day. -> (t, plain, clustered)."""
    tp = tstat(xs)
    tc = tstat_cluster(xs, keys) if keys and all(k is not None for k in keys) else None
    if tp is None:
        return None, None, tc
    if tc is None:
        return tp, tp, None
    return (tp if abs(tp) <= abs(tc) else tc), tp, tc


def welch_t(a, b):
    if len(a) < 2 or len(b) < 2:
        return None
    va, vb = stdev(a) ** 2 / len(a), stdev(b) ** 2 / len(b)
    return (mean(b) - mean(a)) / math.sqrt(va + vb) if va + vb > 0 else None


def quantile(sorted_xs, q):
    if not sorted_xs:
        return None
    pos = q * (len(sorted_xs) - 1)
    lo = int(math.floor(pos))
    hi = min(lo + 1, len(sorted_xs) - 1)
    return sorted_xs[lo] + (sorted_xs[hi] - sorted_xs[lo]) * (pos - lo)


def prob_run_at_least(n, q, length):
    """P(a run of at least `length` losses somewhere in n independent trades with loss probability q)."""
    if length <= 0:
        return 1.0
    if length > n or q <= 0:
        return 0.0
    if q >= 1:
        return 1.0
    p, ql = 1.0 - q, q ** length
    if n * length > 4000000:                                   # very long journals: extreme-value approximation
        return 1.0 - math.exp(-n * p * ql)
    a = [1.0] * (n + 1)                                        # a[m] = P(no such run in the first m trades)
    a[length] = 1.0 - ql
    for m in range(length + 1, n + 1):
        a[m] = a[m - 1] - p * ql * a[m - length - 1]
    return min(1.0, max(0.0, 1.0 - a[n]))


def expected_longest_run(n, q):
    if n <= 0 or q <= 0:
        return 0.0
    if q >= 1:
        return float(n)
    total, length = 0.0, 1
    while length <= n:
        pr = prob_run_at_least(n, q, length)
        total += pr
        if pr < 1e-7:
            break
        length += 1
    return total


def longest_loss_streak(flags):
    best = cur = 0
    for is_loss in flags:
        cur = cur + 1 if is_loss else 0
        best = max(best, cur)
    return best


def sparkline(values, width=48, ascii_only=False):
    if not values:
        return ""
    chars = "_.-=+*#@" if ascii_only else "▁▂▃▄▅▆▇█"
    if len(values) > width:
        step = len(values) / float(width)
        values = [values[min(len(values) - 1, int((i + 1) * step) - 1)] for i in range(width)]
    lo, hi = min(values), max(values)
    if hi - lo <= 0:
        return chars[0] * len(values)
    return "".join(chars[min(7, int((v - lo) / (hi - lo) * 8))] for v in values)


def iso(t, minutes=True):
    if t is None:
        return None
    d = datetime.fromtimestamp(t, timezone.utc)
    return d.strftime("%Y-%m-%d %H:%M" if minutes else "%Y-%m-%d")


def _group_row(key, ts, few_limit=MIN_TRADES):
    nets = [t["net"] for t in ts if t["net"] is not None]
    gross = [t["gross"] for t in ts if t["gross"] is not None]
    basis = nets if nets else gross
    row = OrderedDict([
        ("key", key), ("n", len(ts)),
        ("net_usd", sum(nets) if nets else None),
        ("gross_usd", sum(gross) if gross else None),
        ("avg_net_usd", mean(nets) if nets else None),
        ("win_rate_pct", 100.0 * sum(1 for x in nets if x > 0) / len(nets) if nets else None),
        ("t_net", tstat(nets) if nets else None),
        ("t_gross", tstat(gross) if gross else None),
        ("too_few", len(basis) < few_limit),
    ])
    return row


def group_table(trips, keyfn, order=None):
    groups = OrderedDict()
    for t in trips:
        k = keyfn(t)
        if k is None:
            continue
        groups.setdefault(k, []).append(t)
    keys = list(groups)
    if order == "n":
        keys.sort(key=lambda k: (-len(groups[k]), str(k)))
    elif order == "key":
        keys.sort()
    elif order:
        keys = [k for k in order if k in groups]
    return [_group_row(k, groups[k]) for k in keys]


def hold_bucket(t):
    if t["t_open"] is None or t["t_close"] is None:
        return None
    d = t["t_close"] - t["t_open"]
    for limit, name in HOLD_BUCKETS:
        if d < limit:
            return name
    return HOLD_BUCKETS[-1][1]


# ---------------------------------------------------------------------------------- the analysis
def analyze(trips, ctx, extras):
    """trips: list of round-trip dicts. Returns the result dictionary (JSON-ready)."""
    a = ctx.args
    for i, t in enumerate(trips):
        t.setdefault("seq", i)
    trips.sort(key=lambda t: (t["t_close"] if t["t_close"] is not None else
                              (t["t_open"] if t["t_open"] is not None else 0.0), t["seq"]))
    n = len(trips)
    S = OrderedDict()                                  # summary
    S["trades"] = n
    opens = [t["t_open"] if t["t_open"] is not None else t["t_close"] for t in trips]
    closes = [t["t_close"] if t["t_close"] is not None else t["t_open"] for t in trips]
    times = [x for x in opens + closes if x is not None]
    t0, t1 = (min(times), max(times)) if times else (None, None)
    S["period_start_utc"], S["period_end_utc"] = iso(t0), iso(t1)
    days = (t1 - t0) / 86400.0 if times else None
    S["period_days"] = days
    rate_days = max(days, 1.0) if days is not None else None
    S["trades_per_day"] = n / rate_days if (rate_days and n) else None
    active = set(int(x // 86400) for x in opens if x is not None)
    S["active_days"] = len(active) if active else None
    S["trades_per_active_day"] = n / float(len(active)) if active else None

    def total(key):
        vals = [t[key] for t in trips if t[key] is not None]
        return (sum(vals) if vals else None), len(vals)

    S["net_usd"], S["net_trades"] = total("net")
    S["gross_usd"], S["gross_trades"] = total("gross")
    S["fees_usd"], S["fees_trades"] = total("fee")
    S["funding_usd"], S["funding_trades"] = total("funding")
    fee_other = {}
    for t in trips:
        for asset, amount in t["fee_other"].items():
            fee_other[asset] = fee_other.get(asset, 0.0) + amount
    S["fees_other_assets"] = fee_other or None
    S["fees_incomplete_trades"] = sum(1 for t in trips if t["fee_incomplete"])
    both = [t for t in trips if t["gross"] is not None and t["net"] is not None]
    costs = sum(t["gross"] - t["net"] for t in both) if both else None
    S["costs_usd"] = costs
    net = S["net_usd"]
    S["costs_pct_of_net_loss"] = 100.0 * costs / abs(net) if (costs is not None and net is not None and net < 0) \
        else None
    nets = [t["net"] for t in trips if t["net"] is not None]
    wins = [x for x in nets if x > 0]
    losses = [x for x in nets if x < 0]
    gross_loss = -sum(losses) if losses else None
    S["gross_loss_usd"] = gross_loss                   # sum of the losing trades (profit-factor sense)
    S["costs_pct_of_gross_loss"] = 100.0 * costs / gross_loss if (costs is not None and gross_loss) else None
    turn = [t["turnover"] for t in trips if t["turnover"] is not None]
    S["turnover_usd"] = sum(turn) if turn else None
    S["turnover_trades"] = len(turn)
    S["turnover_per_day_usd"] = S["turnover_usd"] / rate_days if (turn and rate_days) else None
    tc = [t for t in both if t["turnover"]]
    S["costs_bps_of_turnover"] = 1e4 * sum(t["gross"] - t["net"] for t in tc) / sum(t["turnover"] for t in tc) \
        if tc else None
    tf = [t for t in trips if t["fee"] is not None and t["turnover"]]
    S["fee_bps_per_side"] = 1e4 * sum(t["fee"] for t in tf) / sum(t["turnover"] for t in tf) if tf else None

    # ---- equity
    equity = extras.get("equity") or []
    avg_equity = a.equity_usd
    eq_info = None
    if equity:
        if len(equity) > 1:
            area = sum((equity[i + 1][0] - equity[i][0]) * equity[i][1] for i in range(len(equity) - 1))
            span = equity[-1][0] - equity[0][0]
            avg_equity = area / span if span > 0 else equity[0][1]
        else:
            avg_equity = equity[0][1]
        peak, dd = equity[0][1], 0.0
        for _, v in equity:
            peak = max(peak, v)
            if peak > 0:
                dd = max(dd, (peak - v) / peak)
        eq_info = OrderedDict([("start_utc", iso(equity[0][0])), ("end_utc", iso(equity[-1][0])),
                               ("equity_start_usd", equity[0][1]), ("equity_end_usd", equity[-1][1]),
                               ("change_usd", equity[-1][1] - equity[0][1]),
                               ("max_drawdown_pct", 100.0 * dd), ("points", len(equity))])
        cash = [(ts, v) for ts, v in (extras.get("cashflows") or []) if equity[0][0] <= ts <= equity[-1][0]]
        if extras.get("cashflows") is not None:
            eq_info["net_deposits_usd"] = sum(v for _, v in cash)
            eq_info["account_result_usd"] = eq_info["change_usd"] - eq_info["net_deposits_usd"]
            jn = [t["net"] for t in trips if t["net"] is not None and t["t_close"] is not None
                  and equity[0][0] <= t["t_close"] <= equity[-1][0]]
            eq_info["journal_net_in_window_usd"] = sum(jn) if jn else None
            eq_info["unexplained_usd"] = eq_info["account_result_usd"] - sum(jn) if jn else None
    S["avg_equity_usd"] = avg_equity
    S["equity_source"] = "equity file" if equity else ("--equity-usd" if a.equity_usd else None)
    S["turnover_per_day_x_equity"] = S["turnover_per_day_usd"] / avg_equity \
        if (S["turnover_per_day_usd"] is not None and avg_equity) else None

    # ---- win / loss
    S["win_rate_pct"] = 100.0 * len(wins) / len(nets) if nets else None
    S["wins"], S["losses"], S["flat"] = len(wins), len(losses), len(nets) - len(wins) - len(losses)
    S["avg_win_usd"] = mean(wins)
    S["avg_loss_usd"] = mean(losses)
    S["payoff_ratio"] = S["avg_win_usd"] / abs(S["avg_loss_usd"]) if (wins and losses) else None
    S["breakeven_win_rate_pct"] = 100.0 / (1.0 + S["payoff_ratio"]) if S["payoff_ratio"] else None
    S["profit_factor"] = sum(wins) / -sum(losses) if (wins and losses) else None
    gross_all = [t["gross"] for t in trips if t["gross"] is not None]
    S["gross_win_rate_pct"] = 100.0 * sum(1 for x in gross_all if x > 0) / len(gross_all) if gross_all else None
    S["expectancy_usd"] = mean(nets)
    nn = [t for t in trips if t["net"] is not None and t["notional"]]
    S["expectancy_bps_of_notional"] = 1e4 * sum(t["net"] for t in nn) / sum(t["notional"] for t in nn) if nn else None
    gn = [t for t in trips if t["gross"] is not None and t["notional"]]
    S["gross_edge_bps_of_notional"] = 1e4 * sum(t["gross"] for t in gn) / sum(t["notional"] for t in gn) \
        if gn else None
    cn = [t for t in both if t["notional"]]
    S["round_trip_cost_bps"] = 1e4 * sum(t["gross"] - t["net"] for t in cn) / sum(t["notional"] for t in cn) \
        if cn else None

    # ---- taker share
    tk, mk = sum(t["taker"] for t in trips), sum(t["maker"] for t in trips)
    known_turn = tk + mk
    S["taker_share_pct"] = 100.0 * tk / known_turn if known_turn > 0 else None
    srcs = set(s for t in trips for s in t["role_src"])
    S["taker_share_source"] = ("maker/taker column" if srcs == {"role"} else
                               ("order type [estimate]" if srcs else None))
    S["taker_share_coverage_pct"] = 100.0 * known_turn / S["turnover_usd"] if (S["turnover_usd"] and known_turn) \
        else None

    # ---- stop distance vs cost
    stops = [abs(t["entry"] - t["stop"]) / t["entry"] * 100 for t in trips if t["stop"] and t["entry"]]
    stop_src = "stop_price column"
    if not stops:
        st = [t for t in trips if t["entry"] and t["exit"] and re.search(r"stop|sl\b|стоп", t["exit_reason"] or "")]
        stops = [abs(t["exit"] - t["entry"]) / t["entry"] * 100 for t in st]
        stop_src = "trades closed by stop (exit_reason)"
    if not stops:
        st = [t for t in trips if t["entry"] and t["exit"] and t["gross"] is not None and t["gross"] < 0]
        stops = [abs(t["exit"] - t["entry"]) / t["entry"] * 100 for t in st]
        stop_src = "price move of losing trades [estimate of the stop]"
    S["stop_distance_pct_mean"] = mean(stops) if stops else None
    S["stop_distance_pct_median"] = quantile(sorted(stops), 0.5) if stops else None
    S["stop_distance_source"] = stop_src if stops else None
    S["stop_distance_trades"] = len(stops)
    rt_pct = S["round_trip_cost_bps"] / 100.0 if S["round_trip_cost_bps"] is not None else None
    S["round_trip_cost_pct_of_stop"] = 100.0 * rt_pct / S["stop_distance_pct_mean"] \
        if (rt_pct is not None and S["stop_distance_pct_mean"]) else None

    # ---- holding time
    holds = sorted(t["t_close"] - t["t_open"] for t in trips if t["t_open"] is not None and t["t_close"] is not None)
    S["holding_seconds"] = OrderedDict([("n", len(holds)), ("min", holds[0]), ("p25", quantile(holds, 0.25)),
                                        ("median", quantile(holds, 0.5)), ("p75", quantile(holds, 0.75)),
                                        ("max", holds[-1]), ("mean", mean(holds))]) if holds else None
    levs = sorted(t["leverage"] for t in trips if t["leverage"])
    S["leverage_median"] = quantile(levs, 0.5) if levs else None
    S["leverage_max"] = levs[-1] if levs else None

    # ---- streaks, drawdown, curve
    seq = [t for t in trips if t["net"] is not None]
    if seq:
        flags = [t["net"] < 0 for t in seq]
        q = sum(flags) / float(len(flags))
        obs = longest_loss_streak(flags)
        S["longest_losing_streak"] = obs
        S["losing_streak_expected_by_chance"] = expected_longest_run(len(flags), q)
        S["losing_streak_p_value"] = prob_run_at_least(len(flags), q, obs)
        cum, peak, dd, peak_t, dd_from, dd_to, curve = 0.0, 0.0, 0.0, None, None, None, []
        for t in seq:
            cum += t["net"]
            curve.append(cum)
            if cum > peak:
                peak, peak_t = cum, t["t_close"]
            if peak - cum > dd:
                dd, dd_from, dd_to = peak - cum, peak_t, t["t_close"]
        S["max_drawdown_usd"] = dd
        S["max_drawdown_from_utc"] = iso(dd_from) if dd_from is not None else (S["period_start_utc"] if dd else None)
        S["max_drawdown_to_utc"] = iso(dd_to)
        eq_ref = a.equity_usd or (equity[0][1] if equity else None)
        S["max_drawdown_pct_of_equity"] = 100.0 * dd / eq_ref if eq_ref else None
        if all(t["t_close"] is not None for t in seq) and seq[-1]["t_close"] > seq[0]["t_close"]:
            lo, hi = seq[0]["t_close"], seq[-1]["t_close"]
            grid, j, val = [], 0, 0.0
            for b in range(48):
                edge = lo + (hi - lo) * (b + 1) / 48.0
                while j < len(seq) and seq[j]["t_close"] <= edge + 1e-9:
                    val = curve[j]
                    j += 1
                grid.append(val)
            S["equity_curve_sparkline"] = sparkline(grid, 48, a.ascii)
        else:
            S["equity_curve_sparkline"] = sparkline(curve, 48, a.ascii)
        S["equity_curve_end_usd"] = cum
    else:
        for k in ("longest_losing_streak", "losing_streak_expected_by_chance", "losing_streak_p_value",
                  "max_drawdown_usd", "max_drawdown_from_utc", "max_drawdown_to_utc",
                  "max_drawdown_pct_of_equity", "equity_curve_sparkline", "equity_curve_end_usd"):
            S[k] = None
    S["other_costs_usd"] = a.other_costs_usd
    S["net_after_other_costs_usd"] = net - a.other_costs_usd if (net is not None and a.other_costs_usd) else None

    # ---- what-if
    W = OrderedDict()
    W["as_is_net_usd"] = net
    full = [t for t in trips if t["net"] is not None and t["fee"] is not None]
    complete = bool(full) and len(full) == len(nets)
    W["zero_fees_net_usd"] = sum(t["net"] + t["fee"] for t in full) if complete else None
    fully = [t for t in full if t["turnover"]]
    if complete and len(fully) == len(full):
        W["maker_fees_net_usd"] = sum(t["net"] + t["fee"] - t["turnover"] * a.maker_fee_bps / 1e4 for t in full)
    else:
        W["maker_fees_net_usd"] = None
    W["maker_fee_bps_per_side"] = a.maker_fee_bps
    est = [t for t in trips if t["gross"] is not None and t["turnover"]]
    if est and len(est) == len(gross_all) and S["fees_usd"] is None:
        fnd = sum((t["funding"] or 0.0) for t in est)
        W["taker_fees_net_usd_estimate"] = sum(t["gross"] - t["turnover"] * a.taker_fee_bps / 1e4 for t in est) + fnd
        W["maker_fees_net_usd_estimate"] = sum(t["gross"] - t["turnover"] * a.maker_fee_bps / 1e4 for t in est) + fnd
    W["taker_fee_bps_per_side"] = a.taker_fee_bps
    if len(nets) >= 4:
        rng = random.Random(a.seed)
        k = len(nets) // 2
        sums = sorted(sum(rng.sample(nets, k)) for _ in range(HALF_DRAWS))
        W["half_trades"] = OrderedDict([("draws", HALF_DRAWS), ("trades_in_half", k),
                                        ("median_net_usd", quantile(sums, 0.5)), ("p05_net_usd", quantile(sums, 0.05)),
                                        ("p95_net_usd", quantile(sums, 0.95)),
                                        ("share_of_draws_positive_pct", 100.0 * sum(1 for s in sums if s > 0)
                                         / len(sums))])
    else:
        W["half_trades"] = None

    # ---- tables
    def entry_time(t):
        return t["t_open"] if t["t_open"] is not None else t["t_close"]

    def hour(t):
        x = entry_time(t)
        return None if x is None else int(x % 86400 // 3600)

    def weekday(t):
        x = entry_time(t)
        return None if x is None else WEEKDAYS[datetime.fromtimestamp(x, timezone.utc).weekday()]

    def month(t):
        x = t["t_close"] if t["t_close"] is not None else t["t_open"]
        return None if x is None else datetime.fromtimestamp(x, timezone.utc).strftime("%Y-%m")

    T = OrderedDict()
    T["symbol"] = group_table(trips, lambda t: t["symbol"] or None, "n")
    T["side"] = group_table(trips, lambda t: t["side"], ["long", "short"])
    T["hour_utc"] = group_table(trips, lambda t: (None if hour(t) is None else "%02d" % hour(t)), "key")
    T["hour_block_utc"] = group_table(
        trips, lambda t: (None if hour(t) is None else "%02d–%02d" % (hour(t) // 4 * 4, hour(t) // 4 * 4 + 4)), "key")
    T["weekday"] = group_table(trips, weekday, WEEKDAYS)
    T["holding"] = group_table(trips, hold_bucket, [b[1] for b in HOLD_BUCKETS])
    T["month"] = group_table(trips, month, "key")
    T["exit_reason"] = group_table(trips, lambda t: t["exit_reason"] or None, "n")
    T["strategy_tag"] = group_table(trips, lambda t: t["tag"] or None, "n")
    for name, title in (("exit_reason", "причины выхода"), ("strategy_tag", "метки стратегии")):
        if len(T[name]) > 20:                          # free text (an LLM's comment?), not a category
            ctx.note("Колонка %s — свободный текст (%d разных значений): таблица по ней не строится."
                     % (title, len(T[name])))
            T[name] = []

    # exit_reason is not tested: it is known only after the trade and is the outcome itself (a take-profit wins)
    tested = [(name, r) for name in ("symbol", "side", "hour_block_utc", "weekday", "holding", "month",
                                     "strategy_tag") for r in T[name] if not r["too_few"]]
    k_tests = len(tested)
    bonf = NormalDist().inv_cdf(1 - 0.025 / k_tests) if k_tests else None
    cands = []
    for name, r in tested:
        tval = r["t_net"] if r["t_net"] is not None else r["t_gross"]
        avg = r["avg_net_usd"] if r["avg_net_usd"] is not None else (r["gross_usd"] / r["n"] if r["gross_usd"]
                                                                     is not None else None)
        if tval is not None and avg is not None and avg > 0 and tval >= T_SIG:
            cands.append(OrderedDict([("table", name), ("table_ru", TABLE_RU[name]), ("key", r["key"]),
                                      ("n", r["n"]), ("t", tval), ("net_usd", r["net_usd"]),
                                      ("passes_bonferroni", tval >= bonf),
                                      ("known_before_entry", name != "holding")]))
    subsets = OrderedDict([("subsets_tested", k_tests), ("bonferroni_t", bonf),
                           ("expected_false_positives_at_t2", 0.0228 * k_tests), ("positive_candidates", cands)])

    # ---- classification
    day_keys = [None if entry_time(t) is None else int(entry_time(t) // 86400) for t in trips if t["gross"] is not None]
    t_g, t_plain, t_cl = conservative_t(gross_all, day_keys)
    bps = [1e4 * t["gross"] / t["notional"] for t in trips if t["gross"] is not None and t["notional"]]
    t_bps = tstat(bps) if len(bps) >= MIN_TRADES else None
    C = classify(n, gross_all, S["gross_usd"], net, len(nets), t_g, costs)
    C["t_gross_per_trade"] = t_g
    C["t_gross_plain"] = t_plain
    C["t_gross_clustered_by_day"] = t_cl
    C["t_gross_return_bps"] = t_bps
    C["thresholds"] = OrderedDict([("min_trades", MIN_TRADES), ("t_significant", T_SIG),
                                   ("min_share_of_trades_with_gross", GROSS_COVER)])
    if t_bps is not None and t_g is not None and C["label"] in ("NO-EDGE", "COSTS-KILLED", "NEGATIVE-EDGE"):
        zone = lambda t: (-1 if t <= -T_SIG else (1 if t >= T_SIG else 0))
        if zone(t_bps) != zone(t_g):
            C["caveats"].append("По доходности на сделку без учёта её размера картина другая (t = %s против %s "
                                "в долларах): результат сильно зависит от размера позиций." % (f_num(t_bps), f_num(t_g)))
    abs_sum = sum(abs(x) for x in gross_all)
    C["largest_trade_share_pct"] = 100.0 * max(abs(x) for x in gross_all) / abs_sum if abs_sum > 0 else None
    if C["largest_trade_share_pct"] is not None and C["largest_trade_share_pct"] >= 25 and len(gross_all) >= MIN_TRADES:
        C["caveats"].append("Одна сделка даёт %s всего движения результата до издержек: вывод держится на ней "
                            "(ликвидация или разовый выброс?)." % f_pct(C["largest_trade_share_pct"], 0))
    if S["period_days"] is not None and S["period_days"] < 14 and C["label"] != "INSUFFICIENT-DATA":
        C["caveats"].append("Период короче двух недель: это один рыночный режим, вывод может не повториться.")
    recon = extras.get("reconciliation")
    if recon and recon.get("status") == "MISMATCH":
        C["caveats"].append("Сверка PnL не сошлась (см. «Качество данных»): вывод предварительный.")

    # ---- parameter changes
    changes = None
    if extras.get("changes"):
        changes = []
        marks = [c for c in extras["changes"]]
        bounds = [(None, marks[0][0], "до первого изменения")]
        for i, (ts, label) in enumerate(marks):
            bounds.append((ts, marks[i + 1][0] if i + 1 < len(marks) else None, label))
        prev = None
        for lo, hi, label in bounds:
            seg = [t for t in trips if entry_time(t) is not None and (lo is None or entry_time(t) >= lo)
                   and (hi is None or entry_time(t) < hi)]
            vals = [t["net"] if t["net"] is not None else t["gross"] for t in seg]
            vals = [v for v in vals if v is not None]
            row = OrderedDict([("from_utc", iso(lo)), ("label", label), ("n", len(seg)),
                               ("net_usd", sum(t["net"] for t in seg if t["net"] is not None) if any(
                                   t["net"] is not None for t in seg) else None),
                               ("gross_usd", sum(t["gross"] for t in seg if t["gross"] is not None) if any(
                                   t["gross"] is not None for t in seg) else None),
                               ("avg_per_trade_usd", mean(vals)), ("t", tstat(vals)),
                               ("too_few", len(vals) < MIN_TRADES), ("shift_t_vs_previous", None),
                               ("shift_credible", None)])
            if prev is not None and len(prev) >= MIN_TRADES and len(vals) >= MIN_TRADES:
                w = welch_t(prev, vals)
                row["shift_t_vs_previous"] = w
                row["shift_credible"] = bool(w is not None and abs(w) >= T_SIG)
            changes.append(row)
            prev = vals

    return OrderedDict([("classification", C), ("summary", S), ("what_if", W), ("tables", T),
                        ("subsets", subsets), ("parameter_changes", changes), ("account_check", eq_info)])


def classify(n, gross_all, gross_sum, net, n_net, t_g, costs):
    """The rule, in this order:
    1. fewer than MIN_TRADES round trips, or a gross result for fewer than GROSS_COVER of them,
       or t cannot be computed                                   -> INSUFFICIENT-DATA
    2. t(gross per trade) <= -T_SIG                              -> NEGATIVE-EDGE
    3. net result known and >= 0                                 -> NET-POSITIVE (outside the loss classes)
    4. |t(gross)| < T_SIG                                        -> NO-EDGE
    5. t(gross) >= +T_SIG and net < 0                            -> COSTS-KILLED
       t(gross) >= +T_SIG and net unknown (no fee data)          -> INSUFFICIENT-DATA
    t = the one closer to zero of the plain t and the t clustered by UTC day of entry."""
    C = OrderedDict([("label", None), ("label_ru", None), ("evidence", None), ("meaning", None), ("caveats", [])])

    def done(label, evidence):
        C["label"], C["label_ru"], C["evidence"], C["meaning"] = label, LABEL_RU[label], evidence, MEANING_RU[label]
        return C

    if n < MIN_TRADES:
        return done("INSUFFICIENT-DATA", "закрытых сделок %d, а для вывода нужно не меньше %d." % (n, MIN_TRADES))
    if len(gross_all) < GROSS_COVER * n or len(gross_all) < MIN_TRADES:
        return done("INSUFFICIENT-DATA", "результат до комиссий можно посчитать только по %d из %d сделок: в журнале "
                    "нет цен и количества или нет комиссий, чтобы отделить издержки." % (len(gross_all), n))
    if t_g is None:
        return done("INSUFFICIENT-DATA", "все сделки дали одинаковый результат — статистику посчитать нельзя.")
    base = "валовой результат (до комиссий и фандинга) %s на %d сделок, t = %s" % (
        f_usd(gross_sum, True), len(gross_all), f_num(t_g))
    net_txt = ("; чистый результат %s" % f_usd(net, True)) if net is not None else "; чистый результат: нет данных"
    cost_txt = ("; издержки %s" % f_usd(costs)) if costs is not None else ""
    if t_g <= -T_SIG:
        return done("NEGATIVE-EDGE", base + " (t ≤ −%g: минус не случаен)%s%s." % (T_SIG, net_txt, cost_txt))
    if net is not None and n_net >= GROSS_COVER * n and net >= 0:
        return done("NET-POSITIVE", base + net_txt + cost_txt + ".")
    if abs(t_g) < T_SIG:
        tail = "" if net is not None else " Комиссий в журнале нет, но при нулевом валовом результате любые комиссии дают минус."
        return done("NO-EDGE", base + " (|t| < %g: не отличается от нуля)%s%s.%s" % (T_SIG, net_txt, cost_txt, tail))
    if net is None or n_net < GROSS_COVER * n:
        return done("INSUFFICIENT-DATA", base + " (плюс до комиссий), но комиссий в журнале нет: нельзя сказать, "
                    "съели ли издержки этот плюс.")
    return done("COSTS-KILLED", base + " (t ≥ %g: плюс до издержек не случаен)%s%s." % (T_SIG, net_txt, cost_txt))


# ---------------------------------------------------------------------------------- formatting (Russian)
def _ru(s):
    return s.replace(",", " ").replace(".", ",")


def f_usd(x, signed=False):
    if x is None:
        return ND
    if abs(x) < 0.00005:
        return "0,00 $"
    body = _ru(("{:,.2f}" if abs(x) >= 1 else "{:,.4f}").format(abs(x)))
    return ("-" if x < 0 else ("+" if signed else "")) + body + " $"


def f_num(x, d=1):
    if x is None:
        return ND
    return _ru(("{:,.%df}" % d).format(x))


def f_pct(x, d=1):
    return ND if x is None else f_num(x, d) + "%"


def f_bps(x):
    return ND if x is None else f_num(x, 1) + " bps"


def f_dur(sec):
    if sec is None:
        return ND
    if sec < 90:
        return "%d с" % round(sec)
    if sec < 90 * 60:
        return f_num(sec / 60.0, 0 if sec >= 600 else 1) + " мин"
    if sec < 36 * 3600:
        return f_num(sec / 3600.0, 1) + " ч"
    return f_num(sec / 86400.0, 1) + " дн"


def _cover(n_have, n_all):
    return "" if (n_have == n_all or not n_have) else " (по %d из %d сделок)" % (n_have, n_all)


def _table_md(title, rows, limit, key_title="Срез"):
    if not rows:
        return []
    out = ["", "**%s**" % title, "",
           "| %s | Сделок | Чистый итог | До издержек | На сделку | Побед | t |" % key_title, "|---|---|---|---|---|---|---|"]
    shown = rows[:limit]
    for r in shown:
        tval = r["t_net"] if r["t_net"] is not None else r["t_gross"]
        tcell = (f_num(tval) if tval is not None else "—") + (" (мало)" if r["too_few"] else "")
        out.append("| %s | %d | %s | %s | %s | %s | %s |" % (
            r["key"], r["n"], f_usd(r["net_usd"], True), f_usd(r["gross_usd"], True), f_usd(r["avg_net_usd"], True),
            f_pct(r["win_rate_pct"], 0), tcell))
    if len(rows) > limit:
        rest = rows[limit:]
        nets = [r["net_usd"] for r in rest if r["net_usd"] is not None]
        out.append("| …ещё %d | %d | %s | | | | |" % (len(rest), sum(r["n"] for r in rest),
                                                     f_usd(sum(nets), True) if nets else ND))
    return out


def render_md(R, level=0):
    S, C, W, T, I = R["summary"], R["classification"], R["what_if"], R["tables"], R["input"]
    n = S["trades"]
    L = []
    L.append("# Аудит журнала сделок: %s" % I["label"])
    L.append("")
    L.append("Файл: `%s` · формат: %s · строк: %d · время: UTC · расчёт %s UTC · journal_audit %s" % (
        I["file"], I["kind_ru"], I["rows_total"], R["generated_utc"], VERSION.split(" ")[0]))
    L.append("Это расчёт по журналу, не финансовая рекомендация. Чего в журнале нет, то помечено «%s». "
             "1 bps = 0,01%%." % ND)
    L.append("")
    L.append("## Вердикт: %s — %s" % (C["label"], C["label_ru"]))
    L.append("")
    L.append("- Доказательство: %s" % C["evidence"])
    if S["costs_pct_of_net_loss"] is not None:
        L.append("- Издержки (комиссии и фандинг) = %s чистого убытка." % f_pct(S["costs_pct_of_net_loss"], 0))
    L.append("- Что это значит: %s" % C["meaning"])
    for c in C["caveats"][:3]:
        L.append("- Оговорка: %s" % c)
    for w in I["warnings"][:4 if level < 2 else 2]:
        L.append("- ВНИМАНИЕ: %s" % w)
    if n == 0:
        L.append("")
        L.append("В файле нет ни одной закрытой сделки. Проверить, тот ли файл выгружен.")
    else:
        L += _main_table(S, W, n)
        L += _what_if_md(S, W)
        L += _slices_md(R, level)
    L += _account_md(R)
    L += _quality_md(R, level)
    L.append("")
    L.append("## Как читать")
    L.append("")
    L.append("- «До издержек» (валовой результат) — разница цен входа и выхода × количество. Спред и "
             "проскальзывание рыночных ордеров уже сидят внутри этих цен.")
    L.append("- t — насколько результат отличается от случайного: |t| < 2 — шум, |t| ≥ 2 — вряд ли случайность. "
             "Срез с пометкой «мало» (меньше %d сделок) выводов не даёт." % MIN_TRADES)
    L.append("- Классы: COSTS-KILLED — плюс до издержек (t ≥ 2), минус после; NO-EDGE — до издержек ноль "
             "(|t| < 2); NEGATIVE-EDGE — минус до издержек (t ≤ −2); INSUFFICIENT-DATA — мало данных.")
    L.append("- Для сравнения, наше исследование (trading/REPORT.md): внутридневные стратегии давали до издержек "
             "≈ 0 и теряли издержки; круг 0,10–0,14% съедает 20–40% риска при стопе 0,3–0,5%.")
    return L


def _main_table(S, W, n):
    L = ["", "## Главные цифры", "", "| Показатель | Значение |", "|---|---|"]

    def row(k, v):
        L.append("| %s | %s |" % (k, v))

    if S["period_days"] is not None:
        row("Период (UTC)", "%s … %s (%s дн)" % (S["period_start_utc"], S["period_end_utc"], f_num(S["period_days"])))
    else:
        row("Период", ND)
    tpd = "%s в день" % f_num(S["trades_per_day"]) if S["trades_per_day"] is not None else "в день: " + ND
    if S["active_days"]:
        tpd += "; торговых дней %d" % S["active_days"]
    if S["period_days"] is not None and S["period_days"] < 1:
        tpd += "; период меньше суток"
    row("Закрытых сделок", "%d (%s)" % (n, tpd))
    row("Чистый результат (после комиссий и фандинга)", f_usd(S["net_usd"], True) + _cover(S["net_trades"], n))
    row("Результат до издержек (валовой)", f_usd(S["gross_usd"], True) + _cover(S["gross_trades"], n))
    fees = f_usd(S["fees_usd"]) + _cover(S["fees_trades"], n)
    if S["fees_other_assets"]:
        fees += " + не пересчитано в доллары: " + ", ".join(
            "%s %s" % (f_num(v, 6), k) for k, v in sorted(S["fees_other_assets"].items()))
    row("Комиссии", fees)
    if S["funding_usd"] is None:
        row("Фандинг", ND)
    else:
        row("Фандинг", "%s (%s)" % (f_usd(S["funding_usd"], True), "уплачен" if S["funding_usd"] < 0 else "получен"))
    if S["costs_usd"] is not None:
        extra = []
        if S["costs_pct_of_net_loss"] is not None:
            extra.append("%s чистого убытка" % f_pct(S["costs_pct_of_net_loss"], 0))
        if S["costs_pct_of_gross_loss"] is not None:
            extra.append("%s суммы убыточных сделок" % f_pct(S["costs_pct_of_gross_loss"], 0))
        if S["costs_bps_of_turnover"] is not None:
            extra.append("%s от оборота" % f_bps(S["costs_bps_of_turnover"]))
        row("Издержки всего", f_usd(S["costs_usd"]) + (" = " + "; ".join(extra) if extra else ""))
    else:
        row("Издержки всего", ND)
    if S["turnover_usd"] is not None:
        t = "%s (%s в день" % (f_usd(S["turnover_usd"]), f_usd(S["turnover_per_day_usd"]))
        if S["turnover_per_day_x_equity"] is not None:
            t += " = %s× капитала в день" % f_num(S["turnover_per_day_x_equity"], 2)
        else:
            t += "; к капиталу: " + ND
        row("Оборот (вход + выход)", t + ")" + _cover(S["turnover_trades"], n))
    else:
        row("Оборот", ND)
    if S["fee_bps_per_side"] is not None:
        row("Комиссия по факту", "%s на сторону (тейкер ≈ %g, мейкер ≈ %g [оценка тарифа])" % (
            f_bps(S["fee_bps_per_side"]), W["taker_fee_bps_per_side"], W["maker_fee_bps_per_side"]))
    if S["taker_share_pct"] is not None:
        src = "по колонке maker/taker" if S["taker_share_source"] == "maker/taker column" else "по типу ордера [оценка]"
        row("Доля тейкерского объёма", "%s (%s)" % (f_pct(S["taker_share_pct"], 0), src))
    else:
        row("Доля тейкерского объёма", ND)
    if S["win_rate_pct"] is not None:
        be = " (для нуля при таком соотношении нужно %s)" % f_pct(S["breakeven_win_rate_pct"]) \
            if S["breakeven_win_rate_pct"] is not None else ""
        row("Доля прибыльных сделок", "%s%s; до издержек %s" % (f_pct(S["win_rate_pct"]), be,
                                                              f_pct(S["gross_win_rate_pct"])))
        row("Средняя прибыль / средний убыток", "%s / %s (соотношение %s)" % (
            f_usd(S["avg_win_usd"], True), f_usd(S["avg_loss_usd"], True),
            f_num(S["payoff_ratio"], 2) if S["payoff_ratio"] is not None else ND))
        row("Ожидание на сделку", "%s = %s от объёма входа" % (f_usd(S["expectancy_usd"], True),
                                                              f_bps(S["expectancy_bps_of_notional"])))
    else:
        row("Доля прибыльных сделок", ND)
    row("Преимущество до издержек / издержки круга", "%s / %s от объёма входа" % (
        f_bps(S["gross_edge_bps_of_notional"]), f_bps(S["round_trip_cost_bps"])))
    if S["stop_distance_pct_mean"] is not None:
        src = {"stop_price column": "по колонке стопа",
               "trades closed by stop (exit_reason)": "по сделкам, закрытым по стопу"}.get(
            S["stop_distance_source"], "ход цены в убыточных сделках [оценка стопа]")
        v = "%s в среднем, медиана %s (%s)" % (f_pct(S["stop_distance_pct_mean"], 2),
                                              f_pct(S["stop_distance_pct_median"], 2), src)
        if S["round_trip_cost_pct_of_stop"] is not None:
            v += "; издержки круга = %s этого расстояния" % f_pct(S["round_trip_cost_pct_of_stop"], 0)
        row("Расстояние стопа", v)
    else:
        row("Расстояние стопа", ND)
    H = S["holding_seconds"]
    if H:
        row("Время в сделке", "медиана %s (25%%: %s, 75%%: %s, макс. %s)" % (
            f_dur(H["median"]), f_dur(H["p25"]), f_dur(H["p75"]), f_dur(H["max"])))
    else:
        row("Время в сделке", ND)
    if S["leverage_median"] is not None:
        row("Плечо", "медиана %s×, макс. %s×" % (f_num(S["leverage_median"], 0), f_num(S["leverage_max"], 0)))
    if S["max_drawdown_usd"] is not None:
        dd = "-" + f_usd(S["max_drawdown_usd"]) if S["max_drawdown_usd"] > 0 else "0,00 $"
        if S["max_drawdown_pct_of_equity"] is not None:
            dd += " = %s капитала" % f_pct(S["max_drawdown_pct_of_equity"])
        if S["max_drawdown_to_utc"]:
            dd += " (%s → %s)" % ((S["max_drawdown_from_utc"] or "")[:10], S["max_drawdown_to_utc"][:10])
        row("Макс. просадка по закрытым сделкам", dd)
        p = S["losing_streak_p_value"]
        verdict = "в пределах случайного" if (p is None or p >= 0.05) else "длиннее случайного: убытки идут пачками"
        row("Самая длинная серия убытков", "%d подряд; при такой доле убытков случайно ожидается ≈ %s (%s)" % (
            S["longest_losing_streak"], f_num(S["losing_streak_expected_by_chance"]), verdict))
        row("Кривая результата (слева начало)", "`%s` итог %s" % (S["equity_curve_sparkline"],
                                                                  f_usd(S["equity_curve_end_usd"], True)))
    if S["other_costs_usd"]:
        row("Прочие расходы (LLM, сервер)", "%s → итог с ними %s" % (f_usd(S["other_costs_usd"]),
                                                                     f_usd(S["net_after_other_costs_usd"], True)))
    return L


def _what_if_md(S, W):
    L = ["", "## Что было бы, если… (те же сделки, меняем только условие)", "",
         "| Условие | Чистый результат |", "|---|---|"]
    L.append("| Как есть | %s |" % f_usd(W["as_is_net_usd"], True))
    L.append("| Комиссии = 0 | %s |" % f_usd(W["zero_fees_net_usd"], True))
    L.append("| Все ордера лимитные, комиссия мейкера %g bps на сторону [оценка; лимитные ордера исполняются не "
             "всегда] | %s |" % (W["maker_fee_bps_per_side"], f_usd(W["maker_fees_net_usd"], True)))
    if W.get("taker_fees_net_usd_estimate") is not None:
        L.append("| Комиссий в журнале нет. Если тейкер %g bps на сторону [оценка] | %s |" % (
            W["taker_fee_bps_per_side"], f_usd(W["taker_fees_net_usd_estimate"], True)))
        L.append("| Комиссий в журнале нет. Если мейкер %g bps на сторону [оценка] | %s |" % (
            W["maker_fee_bps_per_side"], f_usd(W["maker_fees_net_usd_estimate"], True)))
    H = W["half_trades"]
    if H:
        L.append("| Вдвое меньше сделок (случайная половина, %d выборок) | медиана %s; 90%% выборок от %s до %s; "
                 "в плюсе %s выборок |" % (H["draws"], f_usd(H["median_net_usd"], True), f_usd(H["p05_net_usd"], True),
                                           f_usd(H["p95_net_usd"], True), f_pct(H["share_of_draws_positive_pct"], 0)))
    else:
        L.append("| Вдвое меньше сделок | %s |" % ND)
    return L


def _slices_md(R, level):
    T, sub = R["tables"], R["subsets"]
    lim = {0: (8, 12), 1: (6, 8), 2: (5, 6), 3: (4, 4)}.get(level, (3, 3))
    L = ["", "## Срезы: есть ли часть сделок с достоверным плюсом"]
    L += _table_md("По монетам", T["symbol"], lim[0], "Монета")
    L += _table_md("По направлению", T["side"], 2, "Сторона")
    if level < 4:
        L += _table_md("По времени входа, часы UTC", T["hour_block_utc"], 6, "Часы")
    if level < 2:
        L += _table_md("По дням недели (вход, UTC)", T["weekday"], 7, "День")
    L += _table_md("По времени в сделке", T["holding"], 8, "Длительность")
    months = T["month"]
    if len(months) > lim[1]:
        months = months[-lim[1]:]
    L += _table_md("По месяцам (закрытие)" + (" — последние %d" % lim[1] if len(T["month"]) > lim[1] else ""),
                   months, lim[1], "Месяц")
    if level < 3 and len(T["exit_reason"]) > 1:
        L += _table_md("По причине выхода (описание, не срез для отбора)", T["exit_reason"], 5, "Причина")
    if level < 2 and len(T["strategy_tag"]) > 1:
        L += _table_md("По метке стратегии", T["strategy_tag"], 5, "Метка")
    L.append("")
    k = sub["subsets_tested"]
    if not k:
        L.append("Ни в одном срезе нет %d сделок — сравнивать нечего." % MIN_TRADES)
    else:
        L.append("Проверено срезов с ≥ %d сделок: %d. При чистой случайности t > 2 покажут примерно %s из них, "
                 "поэтому один «хороший» срез ничего не доказывает. Порог с поправкой на число сравнений: t ≥ %s."
                 % (MIN_TRADES, k, f_num(sub["expected_false_positives_at_t2"]), f_num(sub["bonferroni_t"], 2)))
        if sub["positive_candidates"]:
            for c in sub["positive_candidates"][:4]:
                tail = "проходит поправку; это повод проверить на новых данных, а не доказательство" \
                    if c["passes_bonferroni"] else "поправку НЕ проходит, вероятно случайность"
                if not c["known_before_entry"]:
                    tail += "; время в сделке известно только после выхода — правилом отбора быть не может"
                L.append("- Плюс с t ≥ 2: %s = %s (сделок %d, t = %s) — %s." % (
                    c["table_ru"], c["key"], c["n"], f_num(c["t"]), tail))
        else:
            L.append("Срезов с достоверным плюсом (t ≥ 2) нет.")
    ch = R["parameter_changes"]
    if ch:
        L += ["", "**Смена параметров (даты из git log)**", "",
              "| С даты (UTC) | Что изменили | Сделок | Итог | На сделку | Сдвиг к предыдущему |", "|---|---|---|---|---|---|"]
        rows = ch if len(ch) <= 9 else ch[:1] + ch[-8:]
        for r in rows:
            total = r["net_usd"] if r["net_usd"] is not None else r["gross_usd"]
            if r["shift_t_vs_previous"] is None:
                shift = "—" if r["from_utc"] is None else "мало сделок для сравнения"
            else:
                shift = "t = %s: %s" % (f_num(r["shift_t_vs_previous"]),
                                        "результат изменился" if r["shift_credible"] else "достоверного сдвига нет")
            L.append("| %s | %s | %d | %s | %s | %s |" % (r["from_utc"] or "начало", r["label"], r["n"],
                                                         f_usd(total, True), f_usd(r["avg_per_trade_usd"], True), shift))
    return L


def _account_md(R):
    E = R["account_check"]
    if not E:
        return []
    L = ["", "## Сверка со счётом", ""]
    L.append("- Капитал: %s → %s (%s … %s), изменение %s; макс. просадка капитала %s." % (
        f_usd(E["equity_start_usd"]), f_usd(E["equity_end_usd"]), E["start_utc"], E["end_utc"],
        f_usd(E["change_usd"], True), f_pct(E["max_drawdown_pct"])))
    if "account_result_usd" in E:
        L.append("- Пополнения минус выводы за это время: %s → результат счёта %s." % (
            f_usd(E["net_deposits_usd"], True), f_usd(E["account_result_usd"], True)))
        L.append("- По журналу за это же время: %s. Необъяснённая разница: %s (нереализованный результат, "
                 "фандинг, другие монеты, ликвидации, неполный журнал)." % (
                     f_usd(E["journal_net_in_window_usd"], True), f_usd(E["unexplained_usd"], True)))
    else:
        L.append("- Пополнения и выводы не переданы (--cashflows): результат счёта посчитать нельзя.")
    return L


def _quality_md(R, level):
    I = R["input"]
    L = ["", "## Качество данных и допущения", ""]
    L.append("- Колонки: %s." % "; ".join("%s ← «%s»" % (k, v) for k, v in I["mapping"].items()))
    if I["rows_skipped"]:
        L.append("- Пропущено строк: %d (%s)." % (I["rows_skipped"], "; ".join(
            "%s: %d" % (k, v) for k, v in I["skipped_reasons"].items())))
    if I["kind"] == "fills":
        L.append("- Исполнений %d → закрытых сделок %d. Сделка = позиция от нуля до нуля, средняя цена входа; "
                 "переворот закрывает одну сделку и открывает следующую." % (I["fills"], R["summary"]["trades"]))
    op = R["open_positions"]
    if op:
        L.append("- Не закрыто на конец журнала: %d поз. (%s). Нереализованный результат неизвестен и в итоги "
                 "не входит; уже зафиксировано по ним до издержек %s." % (
                     len(op), ", ".join("%s %s" % (p["symbol"], p["side"]) for p in op[:4]),
                     f_usd(sum(p["realized_gross_so_far"] for p in op), True)))
    orp = R["orphans"]
    if orp and orp["count"]:
        L.append("- Закрытий без открытия (позиция открыта до начала журнала): %d; в сделки не включены%s." % (
            orp["count"], ("; их PnL по данным биржи %s" % f_usd(orp["reported_pnl_usd"], True))
            if orp["reported_pnl_usd"] is not None else ""))
    rc = R["reconciliation"]
    if rc:
        L.append("- Сверка с %s: расхождение %s суммы — %s." % (
            "колонкой realized PnL" if rc["against"].startswith("realized") else "расчётом по ценам",
            f_pct(100 * rc["relative_difference"], 1), "сходится" if rc["status"] == "OK" else "НЕ СХОДИТСЯ"))
    if R.get("funding_unallocated_usd"):
        L.append("- Фандинг вне закрытых сделок (не распределён): %s." % f_usd(R["funding_unallocated_usd"], True))
    for note in I["notes"][:(10 if level < 2 else 5)]:
        L.append("- %s" % note)
    return L


def render(R):
    lines = None
    for level in range(0, 6):
        lines = render_md(R, level)
        if len(lines) <= MAX_MD_LINES:
            break
    if len(lines) > MAX_MD_LINES:
        lines = lines[:MAX_MD_LINES - 1] + ["… отчёт сокращён до %d строк; полные таблицы — в JSON." % MAX_MD_LINES]
    return "\n".join(lines) + "\n"


# ---------------------------------------------------------------------------------- output helpers
def _round(obj):
    if isinstance(obj, float):
        if math.isnan(obj) or math.isinf(obj):
            return None
        return float("%.10g" % obj)
    if isinstance(obj, dict):
        return OrderedDict((str(k), _round(v)) for k, v in obj.items())
    if isinstance(obj, (list, tuple)):
        return [_round(v) for v in obj]
    return obj


def _write(path, text, inputs):
    """Write one output file. A regular file is replaced atomically through a temporary file next to it.
    Anything else that already exists under that name (/dev/null, /dev/stdout, a pipe) is written INTO and is
    never replaced; a directory is refused."""
    real = os.path.realpath(path)
    if real in inputs:
        raise InputError("Refusing to overwrite an input file: %s" % path)
    try:
        if os.path.isdir(real):
            raise InputError("%s is a directory; give a file name." % path)
        if os.path.lexists(real) and not os.path.isfile(real):
            with io.open(real, "w", encoding="utf-8", newline="\n") as f:
                f.write(text)
            return
        d = os.path.dirname(real) or "."
        if not os.path.isdir(d):
            os.makedirs(d)
        fd, tmp = tempfile.mkstemp(dir=d, prefix=".journal_audit.", suffix=".tmp")     # mode 600
        try:
            with io.open(fd, "w", encoding="utf-8", newline="\n") as f:
                f.write(text)
            os.replace(tmp, real)
        except BaseException:
            if os.path.exists(tmp):
                os.unlink(tmp)
            raise
    except OSError as e:
        raise InputError("Cannot write %s: %s" % (path, e.strerror or e))


def _csv_text(header, rows):
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(header)
    for r in rows:
        w.writerow(["" if v is None else (("%.10g" % v) if isinstance(v, float) else v) for v in r])
    return buf.getvalue()


def _iso_z(t):
    return None if t is None else datetime.fromtimestamp(t, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def export_trades_csv(trips):
    head = ["ts_open_utc", "ts_close_utc", "symbol", "side", "qty", "entry_price", "exit_price", "fee_usd",
            "funding_usd", "pnl_usd_net", "pnl_usd_gross", "exit_reason", "order_type_entry", "order_type_exit",
            "leverage", "strategy_tag"]
    return _csv_text(head, [[_iso_z(t["t_open"]), _iso_z(t["t_close"]), t["symbol"], t["side"], t["qty"], t["entry"],
                             t["exit"], t["fee"], t["funding"], t["net"], t["gross"], t["exit_reason"], t["otype_in"],
                             t["otype_out"], t["leverage"], t["tag"]] for t in trips])


def export_fills_csv(fills):
    salt = os.urandom(16)
    head = ["ts_utc", "symbol", "side", "position_side", "qty", "price", "fee", "fee_asset", "realized_pnl",
            "order_type", "maker_taker", "order_id_hash"]
    rows = []
    for f in fills:
        if f["fee"] is not None:
            fee, asset = f["fee"], ("USDT" if f["fee_asset"] not in USD_LIKE else f["fee_asset"])
        elif f["fee_other"] is not None:
            asset, fee = f["fee_other"]
        else:
            fee, asset = None, ""
        oid = hashlib.sha256(salt + f["oid"].encode("utf-8")).hexdigest()[:12] if f["oid"] else ""
        rows.append([_iso_z(f["ts"]), f["symbol"], f["side"], f["ps"] or "", f["qty"], f["price"], fee, asset,
                     f["rpnl"], f["otype"], f["role"] or "", oid])
    return _csv_text(head, rows)


def load_changes(path, ctx):
    """Lines 'ISO-time<space, tab or comma>label', e.g. git log --date=iso-strict --format='%ad %h %s'."""
    if not os.path.isfile(path):
        raise InputError("File not found: %s" % path)
    out = []
    with io.open(path, "r", encoding="utf-8", errors="replace") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            m = re.match(r"^(\d{4}-\d{2}-\d{2}(?:[T ]\d{1,2}:\d{2}(?::\d{2})?)?\s*(?:Z|[+-]\d{2}:?\d{2})?)[\s,;]*(.*)$", line)
            if not m:
                continue
            try:
                ts = parse_ts(m.group(1).strip(), ctx.tz)
            except ValueError:
                continue
            out.append((ts, clean_text(m.group(2), 48) or "изменение"))
    out.sort()
    return out


# ---------------------------------------------------------------------------------- main
def build_parser():
    p = argparse.ArgumentParser(
        prog="journal_audit.py", formatter_class=argparse.RawDescriptionHelpFormatter,
        description="Honest diagnosis of a trading journal: gross edge, costs, and a classification\n"
                    "COSTS-KILLED / NO-EDGE / NEGATIVE-EDGE / INSUFFICIENT-DATA (and NET-POSITIVE if there is no loss).\n"
                    "Reads only the files you name; no network, no keys. Report in Russian + JSON.",
        epilog=SCHEMA_HELP + "\nClassification rule (t = gross result per trade, the more cautious of plain and "
               "day-clustered):\n  fewer than %d trades -> INSUFFICIENT-DATA;  t <= -%g -> NEGATIVE-EDGE;  net >= 0 -> "
               "NET-POSITIVE;\n  |t| < %g -> NO-EDGE;  t >= %g and net < 0 -> COSTS-KILLED.\n\n"
               "Exit codes: 0 report written (also for an empty journal), 2 the input cannot be read or mapped.\n"
               % (MIN_TRADES, T_SIG, T_SIG, T_SIG))
    p.add_argument("journal", nargs="*",
                   help="trades.csv or fills.csv (.csv, .csv.gz, .xlsx). Several files of the same kind (monthly "
                        "exports) are read as one journal; rows repeated in a later file are dropped")
    p.add_argument("--kind", choices=["auto", "trades", "fills"], default="auto",
                   help="what one row is: a closed round trip (trades) or one execution (fills). Default: detect")
    p.add_argument("--exchange", choices=["auto", "bingx", "bitunix", "generic"], default="auto",
                   help="only changes how an unlabelled PnL column is read (bitunix: before fees). Default: auto")
    p.add_argument("--map", action="append", default=[], metavar="FIELD=HEADER",
                   help="use column HEADER of the file as FIELD, e.g. --map qty='Filled Amount'. Repeatable. "
                        "Fields: see --show-mapping")
    p.add_argument("--show-mapping", action="store_true", help="print how the columns were understood and stop")
    p.add_argument("--tz", help="time zone of times that carry no offset: UTC (default), +02:00, Europe/Chisinau")
    p.add_argument("--datefmt", help="strptime format for unusual dates, e.g. '%%d/%%m/%%Y %%H:%%M:%%S'")
    g = p.add_mutually_exclusive_group()
    g.add_argument("--dayfirst", dest="dayfirst", action="store_true", default=None, help="03/04/2026 is 3 April")
    g.add_argument("--monthfirst", dest="dayfirst", action="store_false", help="03/04/2026 is 4 March")
    p.add_argument("--delimiter", help="CSV delimiter if detection fails: ',' ';' or tab")
    p.add_argument("--encoding", help="file encoding if detection fails, e.g. cp1251")
    p.add_argument("--sheet", type=int, default=1, help="worksheet number of an .xlsx file (default 1)")
    p.add_argument("--symbol", help="symbol to use when the file has no symbol column")
    p.add_argument("--qty-mult", type=float, default=1.0, help="multiply every quantity by this (contract size)")
    p.add_argument("--signed-qty", action="store_true", help="no side column: quantity > 0 is a buy, < 0 a sell")
    p.add_argument("--pnl-is", choices=["auto", "net", "gross"], default="auto",
                   help="what an unlabelled PnL column means: after fees (net) or before (gross). Default: test it")
    p.add_argument("--funding-sign", choices=["negative-paid", "positive-paid"], default="negative-paid",
                   help="sign of funding in the file. Default: a negative number means you paid")
    p.add_argument("--fee-asset-price", action="append", default=[], metavar="ASSET=USD",
                   help="price to convert fees paid in another asset, e.g. BNB=650. Marked as an estimate")
    p.add_argument("--funding", metavar="FILE", help="funding history: ts_utc, symbol, amount (minus = paid)")
    p.add_argument("--equity", metavar="FILE", help="equity.csv: ts_utc, equity_usd")
    p.add_argument("--cashflows", metavar="FILE", help="cashflows.csv: ts_utc, amount_usd (+ deposit, - withdrawal)")
    p.add_argument("--equity-usd", type=float, help="average account equity in USD, if there is no equity file")
    p.add_argument("--changes", metavar="FILE",
                   help="dated parameter changes, one per line: '2026-10-03T12:00:00+02:00 short label'")
    p.add_argument("--other-costs-usd", type=float, help="other costs of the period (LLM calls, server), shown apart")
    p.add_argument("--maker-fee-bps", type=float, default=DEFAULT_MAKER_BPS,
                   help="maker fee per side for the what-if table, in bps (default %g)" % DEFAULT_MAKER_BPS)
    p.add_argument("--taker-fee-bps", type=float, default=DEFAULT_TAKER_BPS,
                   help="taker fee per side, used only when the journal has no fees (default %g)" % DEFAULT_TAKER_BPS)
    p.add_argument("--seed", type=int, default=7, help="seed of the random halves (default 7)")
    p.add_argument("--label", default="Zhao", help="name of the bot in the report title (default Zhao)")
    p.add_argument("--ascii", action="store_true", help="draw the result curve with ASCII characters only")
    p.add_argument("--out-dir", metavar="DIR", help="write journal_audit.md and journal_audit.json into DIR")
    p.add_argument("--out-md", metavar="FILE", help="write the report here (default: print it)")
    p.add_argument("--out-json", metavar="FILE", help="write all numbers as JSON here")
    p.add_argument("--export-dir", metavar="DIR",
                   help="also write the journal in the standard sanitized form: trades.csv (round trips) and, for a "
                        "fills input, fills.csv with order ids hashed. Only whitelisted columns are written")
    p.add_argument("--quiet", action="store_true", help="do not print the report when it is written to a file")
    p.add_argument("--version", action="version", version="journal_audit " + VERSION)
    return p


def _parse_pairs(items, what, numeric=False):
    out = OrderedDict()
    for it in items:
        if "=" not in it:
            raise InputError("%s %r: expected NAME=VALUE" % (what, it))
        k, v = it.split("=", 1)
        k, v = k.strip(), v.strip()
        if numeric:
            x = num(v)
            if x is None or x <= 0:
                raise InputError("%s %r: the value must be a positive number" % (what, it))
            out[k.upper()] = x
        else:
            out[k] = v
    return out


def run(argv=None):
    args = build_parser().parse_intermixed_args(argv)      # files and options in any order
    if not args.journal:
        raise InputError("Give the journal file. Example: python3 deploy/journal_audit.py fills.csv   (see --help)")
    args.fee_asset_price = _parse_pairs(args.fee_asset_price, "--fee-asset-price", True)
    alias_field = {"ts_utc": "ts", "ts_open_utc": "ts_open", "ts_close_utc": "ts_close", "fee_usd": "fee",
                   "funding_usd": "funding", "pnl_usd_net": "pnl_net", "pnl_usd_gross": "pnl_gross",
                   "order_id_hash": "order_id"}
    user_map = OrderedDict((alias_field.get(k, k), v) for k, v in _parse_pairs(args.map, "--map").items())
    known_fields = set(FILL_ALIASES) | set(TRADE_ALIASES)
    for k in user_map:
        if k not in known_fields:
            raise InputError("--map %s=...: unknown field %r. Fields for fills: %s. Fields for trades: %s."
                             % (k, k, ", ".join(FILL_ALIASES), ", ".join(TRADE_ALIASES)))
    if args.qty_mult <= 0:
        raise InputError("--qty-mult must be positive")
    ctx = Ctx(args)
    journals = list(args.journal)
    inputs = set(os.path.realpath(x) for x in journals + [args.funding, args.equity, args.cashflows, args.changes]
                 if x)
    journals_real = set(os.path.realpath(x) for x in journals)

    files = [read_journal(path, args, user_map) for path in journals] if args.show_mapping else []
    if args.show_mapping:
        out, bad = [], False
        for J in files:
            out += ["file: %s" % J["name"], "format: %s" % J["fmt"], "kind: %s" % (J["kind"] or "NOT RECOGNISED"),
                    "header row: %s, data rows: %d" % ((J["h"] + 1) if J["h"] is not None else "none", J["rows"])]
            for field, i in J["cmap"].items():
                out.append("  %-18s <- column %d %r" % (field, i + 1, J["headers"][i]))
            unused = [hh for i, hh in enumerate(J["headers"]) if i not in J["cmap"].values() and hh.strip()]
            out.append("not used: %s" % (", ".join(repr(x) for x in unused) or "-"))
            out.append("fields you can set with --map FIELD=HEADER: %s" % ", ".join(
                FILL_ALIASES if J["kind"] == "fills" else TRADE_ALIASES))
            bad = bad or bool(J["headers"] and not J["kind"])
        _emit("\n".join(out) + "\n")
        return 2 if bad else 0

    fills, trips, open_positions, orphans, recon = [], [], [], [], None
    kind, has_fee_col, has_funding_col, any_tz_hint = None, True, True, False
    seen_fills, seen_trips, cross_dups = set(), set(), 0
    for path in journals:
        J = read_journal(path, args, user_map)                    # each file is parsed right after it is read:
        files.append(J)                                           # DECIMAL_COMMA belongs to the file just read
        headers, data, cmap, tz_hint = J["headers"], J["data"], J["cmap"], J["tz_hint"]
        if not headers:
            ctx.warn("Файл %s пуст: нет ни заголовка, ни строк." % J["name"] if len(journals) > 1
                     else "Файл пуст: нет ни заголовка, ни строк.")
            continue
        if not J["kind"]:
            raise InputError(
                "Cannot tell what the columns of %s mean.\n  Columns found: %s\n  For a fills file I need: time, "
                "side, quantity, price.\n  For a trades file I need: open and close time, or entry and exit price, "
                "or a PnL column.\n  Fix: name the columns with --map, e.g. --map ts='Time' --map qty='Filled' "
                "--map price='Avg Price' --map side='Direction', or see --help for the standard column names."
                % (J["name"], ", ".join(repr(x) for x in headers if x.strip())))
        if kind and J["kind"] != kind:
            raise InputError("%s is a %s file but the files before it are %s files. Audit them separately, or "
                             "force one reading with --kind." % (J["name"], J["kind"], kind))
        kind = J["kind"]
        any_tz_hint = any_tz_hint or bool(tz_hint)
        ctx.exchange = args.exchange if args.exchange != "auto" else (
            "bitunix" if J["fmt"].startswith("Bitunix") else ("bingx" if J["fmt"].startswith("BingX") else "generic"))
        first_rowno = J["h"] + 2
        if kind == "fills":
            missing = [f for f in ("ts", "qty", "price") if f not in cmap]
            if missing:
                raise InputError("%s: the fills file lacks the column(s): %s. Use --map FIELD=HEADER."
                                 % (J["name"], ", ".join(missing)))
            if "side" not in cmap and not args.signed_qty:
                if not any((num(_cell(r, cmap, "qty")) or 0) < 0 for r in data):
                    raise InputError("%s: the fills file has no side column (buy/sell). Use --map side=HEADER, or "
                                     "--signed-qty if sells are written as negative quantities." % J["name"])
            if "symbol" not in cmap and not args.symbol:
                ctx.note("В файле нет колонки монеты: все исполнения отнесены к одной монете (UNKNOWN).")
            has_fee_col = has_fee_col and "fee" in cmap
            part = parse_fills(data, cmap, tz_hint, ctx, first_rowno)
            keys = [(f["ts"], f["symbol"], f["side"], f["ps"], f["qty"], f["price"], f["fee"], f["oid"]) for f in part]
            keep = [f for f, k in zip(part, keys) if k not in seen_fills]
            cross_dups += len(part) - len(keep)
            seen_fills.update(keys)
            fills += keep
        else:
            if not any(k in cmap for k in ("pnl_net", "pnl_gross", "pnl")) and \
                    not all(k in cmap for k in ("side", "qty", "entry_price", "exit_price")):
                raise InputError("%s: the trades file has no PnL column and not all of side, qty, entry_price, "
                                 "exit_price. Use --map FIELD=HEADER (see --show-mapping)." % J["name"])
            has_fee_col = has_fee_col and "fee" in cmap
            has_funding_col = has_funding_col and "funding" in cmap
            part, rc = parse_trades(data, cmap, tz_hint, ctx, first_rowno)
            keys = [(t["t_open"], t["t_close"], t["symbol"], t["side"], t["qty"], t["entry"], t["exit"], t["net"],
                     t["gross"]) for t in part]
            keep = [t for t, k in zip(part, keys) if k not in seen_trips]
            cross_dups += len(part) - len(keep)
            seen_trips.update(keys)
            trips += keep
            if rc and (recon is None or rc["relative_difference"] > recon["relative_difference"]):
                recon = rc

    if ctx.dup_ids:
        ctx.note("Удалено повторов исполнений (одинаковый trade id): %d." % ctx.dup_ids)
    if cross_dups:
        ctx.note("Файлы пересекаются: %d одинаковых строк из более поздних файлов удалено." % cross_dups)
    if kind == "fills":
        fills.sort(key=lambda f: f["ts"])
        trips, open_positions, orphans = build_round_trips(fills)
        if any(f["ps"] for f in fills):
            ctx.note("Режим хеджирования: лонг и шорт одной монеты считаются отдельными позициями.")
        if not has_fee_col:
            ctx.warn("В файле нет колонки комиссий: комиссии и чистый результат — «нет данных».")
        rp = [t for t in trips if t["rpnl"] is not None]
        scale = sum(abs(t["gross"]) for t in rp)
        if rp and scale > 0:
            e_gross = sum(abs(t["rpnl"] - t["gross"]) for t in rp)
            e_net = sum(abs(t["rpnl"] - (t["gross"] - (t["fee"] or 0.0))) for t in rp)
            rel = min(e_gross, e_net) / scale
            recon = {"against": "realized PnL column of the fills", "trades_compared": len(rp),
                     "relative_difference": rel, "status": "OK" if rel <= RECON_TOL else "MISMATCH",
                     "column_meaning": "gross (before fees)" if e_gross <= e_net else "net (after fees)"}
            if rel > RECON_TOL:
                ctx.warn("Результат, собранный из исполнений, не сходится с колонкой realized PnL биржи "
                         "(расхождение %.0f%% суммы): в выгрузке не хватает исполнений или количество не в "
                         "монетах." % (100 * rel))
        if any(split_symbol(sym)[1] == "USD" for sym in set(f["symbol"] for f in fills)):
            ctx.warn("Есть контракты с расчётом в монете (…USD): для них формула PnL другая, цифры по ним неверны.")
    elif kind == "trades":
        if not has_fee_col:
            ctx.note("В файле нет колонки комиссий.")
        if not has_funding_col and not args.funding:
            ctx.note("Фандинг в журнале не выделен: если он был, он сидит внутри результата или не учтён.")

    n_data = sum(J["rows"] for J in files)
    n_skipped = sum(ctx.skipped.values())
    hard = sum(v for k, v in ctx.skipped.items() if not k.startswith("zero or empty quantity"))
    if n_data >= 10 and hard > 0.5 * n_data:
        raise InputError("%d of %d rows could not be read (%s). The column mapping is probably wrong: run with "
                         "--show-mapping.\n  %s" % (hard, n_data, "; ".join("%s: %d" % kv for kv in ctx.skipped.items()),
                                                    "\n  ".join(ctx.examples)))
    if ctx.naive_seen and not args.tz and not any_tz_hint:
        ctx.note("Время в файле без часового пояса: принято за UTC. Если это местное время — запустить с --tz.")
    first = next((J for J in files if J["kind"]), files[0])
    headers, cmap, fmt = first["headers"], first["cmap"], first["fmt"]

    funding_unalloc = None
    if args.funding and kind == "fills":
        fund = load_funding(args.funding, ctx)
        funding_unalloc, n_alloc = allocate_funding(trips, fund)
        ctx.note("Фандинг из отдельного файла: %d записей, из них отнесено к закрытым сделкам %d." % (len(fund), n_alloc))
    elif args.funding:
        load_funding(args.funding, ctx)
        ctx.note("Файл --funding не использован: он применяется только к журналу исполнений (fills); в журнале "
                 "сделок фандинг берётся из колонки funding_usd.")
    elif kind == "fills":
        ctx.note("Фандинг в исполнениях не виден: «нет данных», пока не передан отдельный файл (--funding).")
    extras = {"equity": load_equity(args.equity, ctx) if args.equity else None,
              "cashflows": load_cashflows(args.cashflows, ctx) if args.cashflows else None,
              "changes": load_changes(args.changes, ctx) if args.changes else None,
              "reconciliation": recon}
    if any(t["fee_incomplete"] for t in trips):
        ctx.warn("Часть комиссий уплачена в другой монете и не пересчитана в доллары (или пропущена): чистый "
                 "результат завышен на эту сумму. Цена для пересчёта: --fee-asset-price МОНЕТА=ЦЕНА.")

    R = OrderedDict()
    R["tool"] = "journal_audit"
    R["version"] = VERSION
    R["generated_utc"] = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M")
    R["input"] = OrderedDict([
        ("file", ", ".join(J["name"] for J in files[:3]) + (" и ещё %d" % (len(files) - 3) if len(files) > 3 else "")),
        ("files", [OrderedDict([("file", J["name"]), ("format_detected", J["fmt"]), ("rows", J["rows"])])
                   for J in files]),
        ("label", clean_text(args.label, 40) or "bot"),
        ("kind", kind or "empty"),
        ("kind_ru", {"fills": "исполнения (fills) → собраны сделки", "trades": "сделки (round trips)"}.get(kind, "пусто")),
        ("format_detected", fmt), ("rows_total", n_data), ("rows_skipped", n_skipped),
        ("skipped_reasons", ctx.skipped), ("fills", len(fills)),
        ("timezone_of_naive_times", "not needed: every time carries its zone" if not ctx.naive_seen else (
            ctx.tz_label if args.tz else ("from the column header" if any_tz_hint else "UTC (assumed)"))),
        ("mapping", OrderedDict((f, headers[i]) for f, i in cmap.items())),
        ("warnings", ctx.warnings), ("notes", ctx.notes)])
    R.update(analyze(trips, ctx, extras))
    R["open_positions"] = open_positions
    rp = [o["rpnl"] for o in orphans if o["rpnl"] is not None]
    R["orphans"] = OrderedDict([("count", len(orphans)), ("qty_by_symbol", _sum_by(orphans)),
                                ("reported_pnl_usd", sum(rp) if rp else None)])
    R["reconciliation"] = recon
    R["funding_unallocated_usd"] = funding_unalloc
    R = _round(R)

    md = render(R)
    out_md, out_json = args.out_md, args.out_json
    if args.out_dir:
        out_md = out_md or os.path.join(args.out_dir, "journal_audit.md")
        out_json = out_json or os.path.join(args.out_dir, "journal_audit.json")
    outputs = []
    if out_md:
        outputs.append((out_md, md))
    if out_json:
        outputs.append((out_json, json.dumps(R, ensure_ascii=False, indent=1) + "\n"))
    kept = []
    if args.export_dir:
        exports = [("trades.csv", export_trades_csv(trips))]
        if kind == "fills":
            exports.append(("fills.csv", export_fills_csv(fills)))
        for name, text in exports:
            path = os.path.join(args.export_dir, name)
            if os.path.realpath(path) in journals_real:          # the journal already lies there under this name
                kept.append(path)
            else:
                outputs.append((path, text))
    for path, _ in outputs:                                      # nothing is written if one target is an input
        if os.path.realpath(path) in inputs:
            raise InputError("Refusing to overwrite an input file: %s. Choose another --out-* / --export-dir." % path)
    written = []
    for path, text in outputs:
        _write(path, text, inputs)
        written.append(path)
    if not (out_md and args.quiet):
        _emit(md)
    for ex in ctx.examples:
        sys.stderr.write("journal_audit: skipped %s\n" % ex)
    for w in written:
        sys.stderr.write("journal_audit: wrote %s\n" % w)
    for w in kept:
        sys.stderr.write("journal_audit: kept %s as it is (it is the input; check yourself that it is sanitized)\n" % w)
    sys.stderr.write("journal_audit: %s (%d round trips)\n" % (R["classification"]["label"], R["summary"]["trades"]))
    return 0


def read_journal(path, args, user_map):
    """Read one journal file and work out what its columns mean. Nothing is parsed yet."""
    DECIMAL_COMMA[0] = False
    rows = read_table(path, args.delimiter, args.encoding, args.sheet)
    h = find_header(rows)
    headers = [str(x) for x in rows[h]] if h is not None else []
    data = rows[h + 1:] if h is not None else []
    kind, cmap, tz_hint = None, OrderedDict(), {}
    if headers:
        kind, cmap, tz_hint = detect_kind(headers, user_map, args.kind)
        if kind:
            cmap = resolve_ambiguous(headers, data, cmap, kind)
    name = re.sub(r"\d{6,}", "[id]", os.path.basename(path))      # export file names can carry an account id
    return {"path": path, "name": name, "h": h, "headers": headers, "data": data, "kind": kind,
            "cmap": cmap, "tz_hint": tz_hint, "fmt": detect_format(headers) if headers else "empty file",
            "rows": sum(1 for r in data if any(str(c).strip() for c in r))}


def _sum_by(orphans):
    out = OrderedDict()
    for o in orphans:
        out[o["symbol"]] = out.get(o["symbol"], 0.0) + o["qty"]
    return out


def _emit(text):
    try:
        sys.stdout.buffer.write(text.encode("utf-8"))
        sys.stdout.buffer.flush()
    except AttributeError:
        sys.stdout.write(text)


def main(argv=None):
    try:
        return run(argv)
    except InputError as e:
        sys.stderr.write("journal_audit: ERROR: %s\n" % e)
        return 2
    except (IOError, OSError) as e:
        if isinstance(e, BrokenPipeError):
            return 0
        sys.stderr.write("journal_audit: ERROR: %s%s\n" % (e.strerror or e, (": %s" % e.filename) if e.filename else ""))
        return 2
    except BrokenPipeError:
        return 0


if __name__ == "__main__":
    sys.exit(main())
