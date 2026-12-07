#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""zhao_fetch_history.py - READ-ONLY download of an account's own trading history from the exchange.

Purpose: the audit of the losing bot "Zhao" (deploy/ZHAO_AUDIT.md). The exchange's own history is the most
trustworthy source, so this tool downloads it and writes sanitized files into live/state/outbox/<name>/,
the folder that deploy/sync_reports.py publishes. Exchanges: Bybit (v5), BingX (USDT-M perpetual swap),
Bitunix (futures).

    cd <clone>/trading
    python3 deploy/zhao_fetch_history.py --exchange bingx --dry-run          # list of calls, no network, no key
    python3 deploy/zhao_fetch_history.py --exchange bingx --public-check     # one public call, no key
    python3 deploy/zhao_fetch_history.py --exchange bingx --env-file ~/.zhao_audit.env \
            --key-var ZHAO_AUDIT_KEY --secret-var ZHAO_AUDIT_SECRET --check-key   # permissions only
    python3 deploy/zhao_fetch_history.py --exchange bingx --env-file ~/.zhao_audit.env \
            --key-var ZHAO_AUDIT_KEY --secret-var ZHAO_AUDIT_SECRET               # the download (180 days)

SAFETY BY CONSTRUCTION
  1. One choke point. Every HTTP request passes HttpGuard.check(): only GET, only https, only the official
     API host of the selected exchange, only a path that is listed in SPECS (exact match, no prefixes,
     because BingX serves "query" and "set" on the same path with different methods). Anything else raises
     GuardViolation BEFORE any network I/O. For ccxt the guard is installed twice: around the exchange
     object's low-level fetch() and as a transport adapter of its requests session (this one also sees
     redirects). If either cannot be installed and proven by a self-test, the tool refuses to start.
     No read-only query of this tool needs POST on any of the three exchanges (docs read 2026-12-07), so
     the POST allowlist is empty.
  2. The key's permissions are checked first (Bybit and BingX have an endpoint for it, Bitunix has none).
     A key that can trade, transfer or withdraw is refused unless the owner passes the explicit flags.
     RECOMMENDED: a dedicated read-only key bound to this server's IP (deploy/READONLY_KEYS.md).
  3. Secrets come only from an env-style file (variable NAMES on the command line) or from a hidden prompt.
     Never from argv, never from the process environment, never printed, never written, never in an error
     message: every message is scrubbed (known values, URL query strings, signatures, auth headers).
     There is no verbose or debug mode. Core dumps are switched off. Keys never go through a proxy.
  4. --dry-run prints the exact list of calls (method + path) and touches neither the network nor the key.
  5. Writes only below live/state/ (outbox/<name>/ and the private folder .zhao_fetch/ for the hash salt).

Exit codes: 0 done (gaps, if any, are listed in fetch_report.md), 1 failed, 2 wrong command line or key file,
3 the key was refused by the permission rules, 4 blocked by the read-only guard, 5 stopped early (auth error,
HTTP 403, failed TLS certificate check or call budget in the middle of a run; the files hold what was fetched
until then).

Python 3.8+. Bybit and BingX are read through ccxt 4.5.64 or newer (CCXT_MIN below; 4.5.64 is the last release
for Python 3.8 and the oldest one the tests ran with, they also pass with 4.5.96; with an older ccxt, for
example 4.2.100, BingX endpoints are missing and the tool stops with "upgrade ccxt"). Bitunix uses the
standard library only. Not tested against real accounts: the cloud sandbox has no keys. See fetch_report.md
for what a run covered.
Research tool, not financial advice.
"""
from __future__ import print_function

import argparse
import csv
import getpass
import gzip
import hashlib
import hmac
import io
import json
import logging
import os
import re
import secrets as _secrets
import sys
import time
from collections import OrderedDict
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation

try:
    from urllib.parse import quote, urlencode, urlsplit
except ImportError:                                            # pragma: no cover (Python 2 is not supported)
    raise SystemExit("zhao_fetch_history.py needs Python 3.8+")

VERSION = "1.0 (2026-12-07)"
HERE = os.path.dirname(os.path.abspath(__file__))
STATE_ROOT = os.path.normpath(os.path.join(HERE, "..", "live", "state"))     # the ONLY tree this tool writes to
PRIVATE_DIRNAME = ".zhao_fetch"      # dot-folder: sync_reports.py never publishes names that start with "."
DAY_MS = 86400000
DEFAULT_DAYS = 180
USER_AGENT = "zhao-fetch-history/1.0 (read-only audit)"
USD_LIKE = ("USDT", "USDC", "USD", "FDUSD", "BUSD", "USDE", "DAI", "TUSD")
CSV_GZIP_ABOVE = 4 * 1024 * 1024     # sync_reports.py refuses files above 5 MB; it accepts .csv.gz

FILLS_HEADER = ["ts_utc", "symbol", "side", "position_side", "qty", "price", "fee", "fee_asset", "realized_pnl",
                "order_type", "maker_taker", "order_id_hash"]        # EXACTLY what deploy/journal_audit.py reads
FUNDING_HEADER = ["ts_utc", "symbol", "amount", "asset", "type"]                    # amount: minus = paid
CASHFLOW_HEADER = ["ts_utc", "type", "asset", "amount", "amount_usd"]               # plus = into the trading account
DEPWD_HEADER = ["ts_utc", "type", "asset", "amount", "detail"]
LEDGER_HEADER = ["ts_utc", "type", "symbol", "asset", "amount", "cash_flow", "funding", "fee"]
CLOSED_HEADER = ["ts_open_utc", "ts_close_utc", "symbol", "side", "qty", "entry_price", "exit_price", "fee_usd",
                 "funding_usd", "pnl_usd_gross", "pnl_usd_net", "pnl_reported", "leverage", "basis"]

_HOOKS = {}      # tests only (never reachable from the command line): adapter, bitunix_transport, sleep,
                 # now_ms, getpass, isatty


# =====================================================================================================
# The allowlist. Exact paths; GET only. Every entry cites the official documentation page it was taken
# from (all pages read 2026-12-07). "rule" is the pagination / window rule the fetcher follows.
# =====================================================================================================
_BYBIT_DOC = "https://bybit-exchange.github.io/docs/v5/"
# BingX has two official doc sites, both single-page apps (their JS bundles were read on 2026-12-07):
#   https://developers.bingx.com/api-docs/en   the current one ("NEW" below; endpoint ids like "apikey-create")
#   https://bingx-api.github.io/docs/          the older one ("OLD" below)
# Where they differ the NEW one is followed and the OLD rule is kept as a fallback (see BingxFetcher.sweep).
_BINGX_DOC = "https://developers.bingx.com/api-docs/en and https://bingx-api.github.io/docs/"
_BITUNIX_DOC = "https://www.bitunix.com/api-docs/futures/"


def _e(ccxt_name, auth, doc, why, rule=""):
    return {"ccxt": ccxt_name, "auth": auth, "doc": doc, "why": why, "rule": rule}


SPECS = {
    "bybit": {
        "label": "Bybit v5",
        "transport": "ccxt",
        # https://bybit-exchange.github.io/docs/v5/guide : "Mainnet (both endpoints are available):
        # https://api.bybit.com https://api.bytick.com" (read 2026-12-07)
        "hosts": ("api.bybit.com", "api.bytick.com"),
        # rate limits https://bybit-exchange.github.io/docs/v5/rate-limit (2026-12-07): 600 requests / 5 s per IP;
        # per UID: execution/list 50/s, closed-pnl 50/s, transaction-log 25/s, fee-rate 5/s, query-api 10/s,
        # inter-transfer-list 60/min, deposit records 100/min. 0.25 s between calls stays far below all of them
        # except inter-transfer-list (60/min), which gets its own pause in the fetcher.
        "min_interval": 0.25,
        "public_check": "/v5/market/time",
        "get": OrderedDict([
            ("/v5/market/time", _e("publicGetV5MarketTime", False, _BYBIT_DOC + "market/time",
                                   "server clock (public, no key)")),
            ("/v5/user/query-api", _e("privateGetV5UserQueryApi", True, _BYBIT_DOC + "user/apikey-info",
                                      "permissions of THIS key (readOnly flag, scopes, IP binding)")),
            ("/v5/account/info", _e("privateGetV5AccountInfo", True, _BYBIT_DOC + "account/account-info",
                                    "margin mode and account type")),
            ("/v5/account/wallet-balance", _e("privateGetV5AccountWalletBalance", True,
                                              _BYBIT_DOC + "account/wallet-balance",
                                              "total equity in USD (written rounded to 2 significant digits)")),
            ("/v5/account/fee-rate", _e("privateGetV5AccountFeeRate", True, _BYBIT_DOC + "account/fee-rate",
                                        "the account's real maker / taker rates")),
            ("/v5/execution/list", _e("privateGetV5ExecutionList", True, _BYBIT_DOC + "order/execution",
                                      "fills (executions) and funding executions",
                                      "window <= 7 days (endTime - startTime), limit 100, cursor; history 2 years "
                                      "(the docs menu names the page 'Get Trade History (2 years)')")),
            ("/v5/position/closed-pnl", _e("privateGetV5PositionClosedPnl", True, _BYBIT_DOC + "position/close-pnl",
                                           "closed-position PnL records",
                                           "window <= 7 days, limit 100, cursor")),
            ("/v5/account/transaction-log", _e("privateGetV5AccountTransactionLog", True,
                                               _BYBIT_DOC + "account/transaction-log",
                                               "ledger of the unified account: funding, transfers in/out, trade cash flow",
                                               "window <= 7 days, limit 50, cursor; history 2 years")),
            # NOT listed on purpose: /v5/account/contract-transaction-log (ledger of a classic, non-unified
            # account). Its page is gone from the official docs (HTTP 404 on 2026-12-07), so it cannot be cited.
            ("/v5/position/list", _e("privateGetV5PositionList", True, _BYBIT_DOC + "position",
                                     "open positions; position mode per symbol (positionIdx)", "limit 200, cursor")),
            ("/v5/order/realtime", _e("privateGetV5OrderRealtime", True, _BYBIT_DOC + "order/open-order",
                                      "open orders (incl. conditional)", "limit 50, cursor")),
            ("/v5/asset/deposit/query-record", _e("privateGetV5AssetDepositQueryRecord", True,
                                                  _BYBIT_DOC + "asset/deposit/deposit-record",
                                                  "on-chain deposits: coin, amount, time only",
                                                  "window < 30 days, limit 50, cursor")),
            ("/v5/asset/deposit/query-internal-record", _e("privateGetV5AssetDepositQueryInternalRecord", True,
                                                           _BYBIT_DOC + "asset/deposit/internal-deposit-record",
                                                           "off-chain deposits: coin, amount, time only",
                                                           "window <= 30 days, limit 50, cursor")),
            ("/v5/asset/withdraw/query-record", _e("privateGetV5AssetWithdrawQueryRecord", True,
                                                   _BYBIT_DOC + "asset/withdraw/withdraw-record",
                                                   "withdrawals: coin, amount, time only",
                                                   "window < 30 days, limit 50, cursor")),
            ("/v5/asset/transfer/query-inter-transfer-list", _e("privateGetV5AssetTransferQueryInterTransferList",
                                                                True, _BYBIT_DOC + "asset/transfer/inter-transfer-list",
                                                                "transfers between the owner's own wallets",
                                                                "window <= 7 days, limit 50, cursor")),
        ]),
        "post": OrderedDict(),
    },
    "bingx": {
        "label": "BingX USDT-M perpetual swap",
        "transport": "ccxt",
        "hosts": ("open-api.bingx.com",),
        # OLD docs, "Rate limits" table (2026-12-07): 2-10 requests/s per UID and endpoint (apiPermissions 2,
        # positionSide/dual 2, transferRecord 2, the rest 5 or 10). NEW docs: "UID Rate Limit: 5/second | IP Rate
        # Limit: 2" on the history endpoints (allOrders: IP 3). One call per 0.6 s is below all of them.
        "min_interval": 0.6,
        "public_check": "/openApi/swap/v2/server/time",
        "get": OrderedDict([
            ("/openApi/swap/v2/server/time", _e("swapV2PublicGetServerTime", False,
                                                _BINGX_DOC + " (USDT-M Perp Futures > Market Data > Server time)",
                                                "server clock (public, no key)")),
            ("/openApi/v1/account/apiPermissions", _e("accountV1PrivateGetAccountApiPermissions", True,
                                                      _BINGX_DOC + " (Account & Wallet > Query user API Key permissions)",
                                                      "permissions of THIS key: 1 spot trade, 2 read, 3 futures trade, "
                                                      "4 universal transfer, 5 withdraw, 7 sub-account transfer")),
            ("/openApi/swap/v2/user/commissionRate", _e("swapV2PrivateGetUserCommissionRate", True,
                                                        _BINGX_DOC + " (Trades > Query Trading Commission Rate)",
                                                        "the account's real maker / taker rates")),
            ("/openApi/swap/v1/positionSide/dual", _e("swapV1PrivateGetPositionSideDual", True,
                                                      _BINGX_DOC + " (Trades > Query position mode)",
                                                      "hedge or one-way mode. The SAME path with POST changes the "
                                                      "mode: only GET is allowed")),
            ("/openApi/swap/v3/user/balance", _e("swapV3PrivateGetUserBalance", True,
                                                 _BINGX_DOC + " (Account > Query account data)",
                                                 "futures equity (written rounded to 2 significant digits)")),
            ("/openApi/swap/v2/user/positions", _e("swapV2PrivateGetUserPositions", True,
                                                   _BINGX_DOC + " (Account > Query position data)", "open positions")),
            ("/openApi/swap/v2/trade/openOrders", _e("swapV2PrivateGetTradeOpenOrders", True,
                                                     _BINGX_DOC + " (Trades > Current All Open Orders)", "open orders")),
            ("/openApi/swap/v2/trade/allOrders", _e("swapV2PrivateGetTradeAllOrders", True,
                                                    _BINGX_DOC + " (Trades > Query Order history)",
                                                    "order history: one row per filled order (avg price, qty, fee, PnL)",
                                                    "window <= 7 days (error 109400 / 80014 beyond), limit 1000, no "
                                                    "cursor: a full page is split in two halves; without a symbol = all "
                                                    "symbols (NEW docs), USDT first, then currency=USDC; per symbol if refused")),
            ("/openApi/swap/v2/trade/fillHistory", _e("swapV2PrivateGetTradeFillHistory", True,
                                                      _BINGX_DOC + " (Trades > Query historical transaction details)",
                                                      "single fills, used for the maker / taker flag only",
                                                      "docs: 'up to past 7 days & maximum of 1000 historical filled "
                                                      "orders'; pageIndex, pageSize 1000; 7-day windows, newest first, "
                                                      "at most 28 days, stops at the first refused window")),
            ("/openApi/swap/v2/user/income", _e("swapV2PrivateGetUserIncome", True,
                                                _BINGX_DOC + " (Account > Get Account Profit and Loss Fund Flow)",
                                                "ledger: funding fees, trading fees, realized PnL",
                                                "OLD docs: 'Only keep the last 3 months data'; limit 1000, no cursor: "
                                                "7-day windows, a full page is split; USDT first, then currency=USDC")),
            ("/openApi/swap/v1/trade/positionHistory", _e("swapV1PrivateGetTradePositionHistory", True,
                                                          _BINGX_DOC + " (Trades > Query Position History)",
                                                          "closed positions with PnL, fees and funding",
                                                          "span <= 3 months per call (OLD docs); pageIndex, pageSize 100; "
                                                          "without a symbol (NEW docs), per symbol if refused")),
            ("/openApi/api/v3/asset/transferRecord", _e("apiV3PrivateGetAssetTransferRecord", True,
                                                        _BINGX_DOC + " (Account & Wallet > Asset transfer records new)",
                                                        "transfers into / out of the futures account: amount, time only",
                                                        "fromAccount + toAccount both given (required in the NEW docs): "
                                                        "USDTMPerp <-> fund / spot / stdFutures / coinMPerp; pageSize "
                                                        "100, pageIndex")),
            ("/openApi/api/v3/capital/deposit/hisrec", _e("spotV3PrivateGetCapitalDepositHisrec", True,
                                                          _BINGX_DOC + " (Account & Wallet > Deposit records)",
                                                          "deposits: coin, amount, time only", "limit 1000, offset")),
            ("/openApi/api/v3/capital/withdraw/history", _e("spotV3PrivateGetCapitalWithdrawHistory", True,
                                                            _BINGX_DOC + " (Account & Wallet > Withdraw records)",
                                                            "withdrawals: coin, amount, time only", "limit 1000, offset")),
        ]),
        "post": OrderedDict(),
    },
    "bitunix": {
        "label": "Bitunix futures",
        "transport": "builtin",
        # https://www.bitunix.com/api-docs/futures/common/introduction.html : "Primary Domain https://fapi.bitunix.com"
        "hosts": ("fapi.bitunix.com",),
        # every private endpoint below: "Rate Limit: 10 req/sec/uid" (docs, 2026-12-07). 0.25 s = 4 per second.
        "min_interval": 0.25,
        "public_check": "/api/v1/futures/market/tickers",
        "get": OrderedDict([
            ("/api/v1/futures/market/tickers", _e(None, False, _BITUNIX_DOC + "market/get_tickers.html",
                                                  "reachability check (public, no key)")),
            ("/api/v1/futures/account", _e(None, True, _BITUNIX_DOC + "account/get_single_account.html",
                                           "futures account: position mode; equity estimate (rounded)")),
            ("/api/v1/futures/account/position_mode", _e(None, True, _BITUNIX_DOC + "account/get_position_mode.html",
                                                         "hedge or one-way mode")),
            ("/api/v1/futures/position/get_pending_positions", _e(None, True,
                                                                  _BITUNIX_DOC + "position/get_pending_positions.html",
                                                                  "open positions")),
            ("/api/v1/futures/trade/get_pending_orders", _e(None, True, _BITUNIX_DOC + "trade/get_pending_orders.html",
                                                            "open orders", "limit 100, skip")),
            ("/api/v1/futures/tpsl/get_pending_orders", _e(None, True, _BITUNIX_DOC + "tp_sl/get_pending_tp_sl_order.html",
                                                           "open take-profit / stop-loss orders", "limit 100, skip")),
            ("/api/v1/futures/trade/get_history_trades", _e(None, True, _BITUNIX_DOC + "trade/get_history_trades.html",
                                                            "fills: price, qty, fee, realized PnL, maker / taker",
                                                            "limit 100, skip; 7-day windows; look-back not documented")),
            ("/api/v1/futures/position/get_history_positions", _e(None, True,
                                                                  _BITUNIX_DOC + "position/get_history_positions.html",
                                                                  "closed positions: PnL, fee and total funding per position",
                                                                  "limit 100, skip; 30-day windows by position create time")),
        ]),
        "post": OrderedDict(),
    },
}

# Documented retention per dataset (days). None = the documentation states no limit; the report then shows the
# oldest record that came back.
LOOKBACK_DAYS = {
    ("bybit", "fills"): 730, ("bybit", "ledger"): 730, ("bybit", "closed_pnl"): None, ("bybit", "transfers"): None,
    ("bingx", "orders"): None, ("bingx", "ledger"): 90, ("bingx", "closed_pnl"): None,
    ("bingx", "transfers"): None,
    ("bitunix", "fills"): None, ("bitunix", "closed_pnl"): None,
}


# =====================================================================================================
# Errors
# =====================================================================================================
CCXT_MIN = "4.5.64"                  # the one minimum this file names; deploy/requirements.txt asks for the same


class GuardViolation(RuntimeError):
    """A request that is not on the read-only allowlist. Raised before any network I/O."""


class ApiError(Exception):
    """A failed call, already scrubbed: it never carries a URL query, a header or a key."""

    def __init__(self, kind, message, path=""):
        Exception.__init__(self, "%s: %s" % (kind, message))
        self.kind = kind
        self.path = path


class UsageError(Exception):
    """A problem the operator can fix (plain English, no secrets)."""


class KeyRefused(Exception):
    """The key has more rights than the owner allowed for this run."""


FATAL_KINDS = ("auth", "permission", "http403", "unsupported", "budget", "tls")   # stop asking this endpoint
ABORT_KINDS = ("auth", "http403", "budget", "tls")                                # stop the whole download
RETRY_KINDS = ("rate_limit", "timeout", "network")

TLS_HELP = ("the TLS certificate of the exchange could not be verified, so nothing was sent (no request, no key). "
            "Something between this server and the exchange answers in its place (a proxy, a TLS-inspecting "
            "firewall) or the certificate store of this server is outdated: report it to the owner, do not install "
            "or update anything by hand. This tool never switches the certificate check off and does not retry.")


HTTP403_HELP = ("HTTP 403: the exchange (or a proxy on the way) REFUSES this server. Usually a geo-block of the "
                "server's location or an IP ban. Reported at once, not retried: wait 10 minutes before another try, "
                "no VPN and no other proxy. Tell the owner.")


def _refused_403(text):
    """A 403 that never became an HTTP response of the exchange: the CONNECT request to a proxy was refused."""
    return re.search(r"(?i)tunnel connection failed: 403|\b403 forbidden\b", text or "") is not None


def _cert_failure(e):
    """Is a failed certificate check at the bottom of this exception? (ccxt and urllib wrap it several times.)
    Only the classes and one fixed marker are looked at; the text of the exception is never passed on."""
    c, depth = e, 0
    while c is not None and depth < 8:
        names = set(k.__name__ for k in type(c).__mro__)
        if names & set(["SSLCertVerificationError", "CertificateError"]) or "CERTIFICATE_VERIFY_FAILED" in str(c):
            return True
        c = c.__cause__ or c.__context__ or getattr(c, "reason", None)
        if not isinstance(c, BaseException):
            c = None
        depth += 1
    return False


# =====================================================================================================
# Secrets and scrubbing
# =====================================================================================================
class Creds(object):
    __slots__ = ("key", "secret", "passphrase")

    def __init__(self, key, secret, passphrase=""):
        self.key, self.secret, self.passphrase = key, secret, passphrase

    def __repr__(self):                  # never show values, not even in a debugger line
        return "<Creds hidden>"

    __str__ = __repr__


_URL_QUERY_RE = re.compile(r"((?:https?|wss?)://[^\s?#\"'<>]+)[?#][^\s\"'<>]*")
_KV_RE = re.compile(
    r"(?i)((?:x-bapi-[a-z\-]+|x-bx-apikey|x-source-key|api[-_ ]?key|apikey|secret[-_ ]?key|secret|signature|sign"
    r"|passphrase|password|authorization|cookie|nonce)[\"']?\s*[:=]\s*[\"']?)(?!\[removed\]|\[REDACTED\])([^\s\"'&,;}\]]{3,})")
_AUTH_RE = re.compile(r"(?i)((?:proxy-)?authorization[\"']?\s*[:=]\s*[\"']?)(?!\[removed\])(?:(?:bearer|basic|token|digest)\s+)?"
                      r"[^\s\"',;}\]]+")
_LONG_TOKEN_RE = re.compile(r"(?<![A-Za-z0-9_\-+=])[A-Za-z0-9_\-+=]{32,}(?![A-Za-z0-9_\-+=])")
_CTRL_RE = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")
_WORD_RE = re.compile(r"[A-Za-z0-9_\-+=/%]{12,}")


class Scrubber(object):
    """Removes secrets from any text that is about to be printed, raised or written."""

    def __init__(self):
        self._values = []

    def add(self, value):
        if not value or len(value) < 4:
            return
        forms = set([value, quote(value, safe=""), value.strip()])
        try:
            import base64
            forms.add(base64.b64encode(value.encode("utf-8")).decode("ascii"))
            forms.add(value.encode("utf-8").hex())
        except Exception:                                    # pragma: no cover
            pass
        for f in forms:
            if f and len(f) >= 4 and f not in self._values:
                self._values.append(f)
        self._values.sort(key=len, reverse=True)

    WINDOW = 12                          # a run of this many characters of a credential counts as the credential

    def _field_index(self):
        """(set of lower-case WINDOW-grams of every long form, list of the short forms); cached per value list."""
        key = tuple(self._values)
        if getattr(self, "_index_key", None) != key:
            grams, short = set(), []
            for v in self._values:
                if len(v) >= self.WINDOW:
                    low = v.lower()
                    grams.update(low[i:i + self.WINDOW] for i in range(len(low) - self.WINDOW + 1))
                elif len(v) >= 6:
                    short.append(v)
            self._index_key, self._index = key, (grams, short)
        return self._index

    def holds_secret(self, field):
        """True when a data field of an exchange answer contains the key, the secret or the passphrase of this
        run: as is, in another letter case, cut (any 12 characters in a row), URL-encoded, base64 or hex."""
        if field is None or isinstance(field, (bool, int, float)):
            return False
        s = field if isinstance(field, str) else str(field)
        if len(s) < 6 or not self._values:
            return False
        grams, short = self._field_index()
        for v in short:
            if v in s:
                return True
        if grams and len(s) >= self.WINDOW:
            low = s.lower()
            for i in range(len(low) - self.WINDOW + 1):
                if low[i:i + self.WINDOW] in grams:
                    return True
        return False

    def clean_field(self, field):
        """The field, or an empty string (counted) when it holds a credential of this run."""
        if self.holds_secret(field):
            self.blanked = getattr(self, "blanked", 0) + 1
            return ""
        return field

    def clean_tree(self, node):
        """The same for a JSON document: every text leaf and every name of a mapping."""
        if isinstance(node, dict):
            out = type(node)()
            for k, v in node.items():
                k2 = self.clean_field(k) if isinstance(k, str) else k
                out[k2 if k2 != "" or k == "" else "removed_%d" % len(out)] = self.clean_tree(v)
            return out
        if isinstance(node, (list, tuple)):
            return [self.clean_tree(v) for v in node]
        if isinstance(node, str):
            return self.clean_field(node)
        return node

    def scrub(self, text, limit=2000, strict=False):
        s = text if isinstance(text, str) else str(text)
        for v in self._values:
            if v in s:
                s = s.replace(v, "[REDACTED]")
        s = _URL_QUERY_RE.sub(lambda m: m.group(1) + "?[query-removed]", s)      # idempotent: no blank inside
        s = _AUTH_RE.sub(lambda m: m.group(1) + "[removed]", s)
        s = _KV_RE.sub(lambda m: m.group(1) + "[removed]", s)
        if strict:                       # text that came from outside (exception, exchange message)
            s = _WORD_RE.sub(lambda m: "[REDACTED]" if self.holds_secret(m.group(0)) or self.holds_secret(m.group(0)[::-1])
                             else m.group(0), s)             # the key in another letter case, cut or backwards
            s = _LONG_TOKEN_RE.sub("[token]", s)
            s = _CTRL_RE.sub(" ", s)
            s = re.sub(r"\s+", " ", s).strip()
        if len(s) > limit:
            s = s[:limit] + " ...[cut]"
        return s


SCRUB = Scrubber()


def say(msg, err=False):
    stream = sys.stderr if err else sys.stdout
    try:
        stream.write(SCRUB.scrub(msg, limit=20000) + "\n")
        stream.flush()
    except BrokenPipeError:              # `... | head`: the reader is gone; the run goes on without its output
        try:
            null = os.open(os.devnull, os.O_WRONLY)
            os.dup2(null, stream.fileno())
            os.close(null)
        except (OSError, ValueError, AttributeError):
            pass


def harden_process():
    """No core dumps, private files, no library logging (ccxt and urllib3 log URLs and headers at DEBUG)."""
    os.umask(0o077)
    try:
        import resource
        resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    except Exception:
        pass
    try:                                 # Linux: not dumpable, /proc/<pid>/mem not readable by other processes
        import ctypes
        ctypes.CDLL(None).prctl(4, 0, 0, 0, 0)
    except Exception:
        pass
    logging.disable(logging.CRITICAL)
    try:
        import http.client
        http.client.HTTPConnection.debuglevel = 0
    except Exception:                                        # pragma: no cover
        pass


_NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,63}$")


def _shell_quote(text):
    """A path as it can be pasted after `chmod 600 ` (control characters never reach the terminal)."""
    text = _CTRL_RE.sub("?", str(text))
    if re.match(r"^[A-Za-z0-9_@%+=:,./~-]+$", text):
        return text
    return "'" + text.replace("'", "'\\''") + "'"


def parse_env_text(text):
    out = {}
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[7:].lstrip()
        if "=" not in line:
            continue
        name, _, val = line.partition("=")
        name, val = name.strip(), val.strip()
        if not _NAME_RE.match(name):
            continue
        if len(val) >= 2 and val[0] == val[-1] and val[0] in "\"'":
            val = val[1:-1]
        elif " #" in val:
            val = val.split(" #", 1)[0].rstrip()
        out[name] = val
    return out


def load_creds_from_file(path, key_var, secret_var, pass_var=None):
    """Reads the two (three) named variables. Error messages never echo what was typed after --key-var:
    somebody may have pasted the key itself there by mistake."""
    for label, name in (("--key-var", key_var), ("--secret-var", secret_var), ("--passphrase-var", pass_var)):
        if name is None:
            continue
        if not _NAME_RE.match(name):
            raise UsageError("%s must be the NAME of a variable in the env file (letters, digits, underscore), "
                             "not a value. If you pasted a key on the command line: it is now in your shell "
                             "history, revoke that key on the exchange." % label)
    p = os.path.expanduser(path)
    try:
        st = os.stat(p)
    except OSError as e:
        raise UsageError("cannot read the env file given with --env-file (%s)" % (e.strerror or "error"))
    if st.st_mode & 0o077:               # like ssh with a private key: refused before a single byte is read
        raise UsageError("the env file given with --env-file can be read or changed by other users of this server "
                         "(mode %03o). A key file must be private. Nothing was read. Fix it and run again:  "
                         "chmod 600 %s" % (st.st_mode & 0o777, _shell_quote(path)))
    try:
        with io.open(p, "r", encoding="utf-8", errors="replace") as f:
            text = f.read(1 << 20)
    except OSError as e:
        raise UsageError("cannot read the env file given with --env-file (%s)" % (e.strerror or "error"))
    warnings = []
    real = os.path.realpath(p)
    if _inside(real, os.path.realpath(os.path.join(STATE_ROOT, "outbox"))):
        raise UsageError("the env file lies inside the outbox, which is published. Move it out (e.g. ~/.zhao_audit.env).")
    env = parse_env_text(text)
    vals = []
    for label, name in (("--key-var", key_var), ("--secret-var", secret_var), ("--passphrase-var", pass_var)):
        if name is None:
            vals.append("")
            continue
        v = env.get(name, "")
        if not v:
            raise UsageError("the variable named with %s is missing or empty in the env file" % label)
        vals.append(v)
    return Creds(vals[0], vals[1], vals[2]), warnings


def load_creds_from_prompt():
    isatty = _HOOKS.get("isatty") or (lambda: sys.stdin.isatty())
    if not isatty():
        raise UsageError("--prompt needs an interactive terminal (the input is hidden). Use --env-file instead.")
    gp = _HOOKS.get("getpass") or getpass.getpass
    key = (gp("API key (input is hidden): ") or "").strip()
    secret = (gp("API secret (input is hidden): ") or "").strip()
    if not key or not secret:
        raise UsageError("empty key or secret")
    return Creds(key, secret, ""), []


# =====================================================================================================
# Small helpers: time, numbers, text
# =====================================================================================================
def now_ms():
    fn = _HOOKS.get("now_ms")
    return int(fn()) if fn else int(time.time() * 1000)


def _sleep(seconds):
    fn = _HOOKS.get("sleep")
    if fn:
        fn(seconds)
    elif seconds > 0:
        time.sleep(seconds)


def to_ms(v):
    """Epoch seconds / milliseconds / microseconds, or an ISO string -> epoch ms (None if unreadable)."""
    if v is None or v == "":
        return None
    try:
        n = int(Decimal(str(v)))
    except (InvalidOperation, ValueError):
        s = str(v).strip()
        m = re.match(r"^(\d{4}-\d{2}-\d{2})[T ](\d{2}:\d{2}:\d{2})(\.\d+)?\s*(Z|[+-]\d{2}:?\d{2})?$", s)
        if not m:
            return None
        frac = (m.group(3) or ".0")[:7]
        tz = m.group(4) or "Z"
        dt = datetime.strptime(m.group(1) + " " + m.group(2), "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc)
        ms = int(dt.timestamp() * 1000) + int(float("0" + frac) * 1000)
        if tz != "Z":
            sign = 1 if tz[0] == "+" else -1
            hh, mm = int(tz[1:3]), int(tz[-2:])
            ms -= sign * (hh * 3600 + mm * 60) * 1000
        return ms
    if n <= 0:
        return None
    if n < 10 ** 11:
        return n * 1000
    if n < 10 ** 14:
        return n
    return n // 1000


def iso(ms):
    if ms is None:
        return ""
    return datetime.fromtimestamp(ms / 1000.0, timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.") + "%03dZ" % (ms % 1000)


def day(ms):
    return iso(ms)[:10] if ms is not None else "-"


def dec(v):
    if v is None or isinstance(v, bool):
        return None
    try:
        d = Decimal(str(v).strip())
    except (InvalidOperation, ValueError):
        return None
    return d if d.is_finite() else None


def num(v):
    """A validated plain decimal string ('' if the cell is not a number). Output cells are never raw text."""
    d = v if isinstance(v, Decimal) else dec(v)
    if d is None:
        return ""
    s = format(d, "f")
    if "." in s:
        s = s.rstrip("0").rstrip(".")
    return s if s not in ("-0", "") else "0"


def round_sig(d, digits=2):
    if d is None:
        return None
    if d == 0:
        return Decimal(0)
    exp = d.copy_abs().adjusted()
    q = Decimal(1).scaleb(exp - digits + 1)
    return d.quantize(q)


_SYMBOL_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:/\-]{0,39}$")


def sym(v):
    s = str(v or "").strip()
    return s if _SYMBOL_RE.match(s) else ("" if not s else "INVALID")


def word(v, maxlen=32):
    """An enumerated token from the exchange (side, order type, status): lower case, [a-z0-9_-] only."""
    return re.sub(r"[^a-z0-9_\-]", "", str(v or "").strip().lower())[:maxlen]


def windows(start_ms, end_ms, span_ms):
    """[a, b] windows that cover start..end without overlap, newest first."""
    out = []
    b = end_ms
    while b >= start_ms:
        a = max(start_ms, b - span_ms + 1)
        out.append((a, b))
        b = a - 1
    return out


def _inside(path, root):
    try:
        return os.path.commonpath([path, root]) == root
    except ValueError:
        return False


# =====================================================================================================
# The choke point
# =====================================================================================================
class HttpGuard(object):
    """check() is the one policy every request of this tool has to pass. It does no I/O itself."""

    def __init__(self, exchange, host=None, max_calls=6000):
        spec = SPECS[exchange]
        host = host or spec["hosts"][0]
        if host not in spec["hosts"]:
            raise GuardViolation("host is not an official API host of %s" % exchange)
        self.exchange = exchange
        self.host = host
        self.allowed = {"GET": frozenset(spec["get"]), "POST": frozenset(spec["post"])}
        self.min_interval = float(spec["min_interval"])
        self.max_calls = int(max_calls)
        self.calls = OrderedDict()       # path -> number of requests that were let through
        self.total = 0
        self.blocked = 0
        self.deny_all = False            # self-test switch
        self._last = None

    def check(self, method, url):
        """Returns the path if (method, url) is allowed, else raises GuardViolation. No network I/O."""
        m = method if isinstance(method, str) else ""
        u = url if isinstance(url, str) else ""
        try:
            if self.deny_all:
                raise GuardViolation("self-test: everything is denied")
            if re.search(r"[\x00-\x20\x7f\\]", u):
                raise GuardViolation("malformed URL")
            try:
                parts = urlsplit(u)
            except ValueError:               # e.g. a broken IPv6 bracket: a refusal like any other, not a crash
                raise GuardViolation("malformed URL")
            if parts.scheme != "https":
                raise GuardViolation("only https is allowed")
            if "@" in parts.netloc:
                raise GuardViolation("user-info in the URL")
            try:
                port = parts.port
            except ValueError:
                raise GuardViolation("malformed port")
            if (parts.hostname or "") != self.host or port not in (None, 443):
                raise GuardViolation("host is not %s" % self.host)
            path = parts.path
            if parts.fragment or "%" in path or ".." in path or "//" in path or ";" in path:
                raise GuardViolation("malformed path")
            if m not in self.allowed or path not in self.allowed[m]:
                raise GuardViolation("%s %s is not on the read-only allowlist of %s"
                                     % (re.sub(r"[^A-Za-z]", "?", m)[:10] or "?", path[:120], self.exchange))
            return path
        except GuardViolation:
            self.blocked += 1
            raise

    def before_request(self, path):
        """Budget, polite pause, bookkeeping. Called once per request that passed check()."""
        if self.total >= self.max_calls:
            raise ApiError("budget", "the call budget of this run (%d, --max-calls) is used up" % self.max_calls, path)
        if self._last is not None:
            wait = self.min_interval - (time.monotonic() - self._last)
            if wait > 0:
                _sleep(wait)
        self._last = time.monotonic()
        self.total += 1
        self.calls[path] = self.calls.get(path, 0) + 1


def plan_lines(exchange, host=None):
    """The exact list of calls a run may make: method + URL without query, no auth. Used by --dry-run and
    written into fetch_report.md."""
    spec = SPECS[exchange]
    host = host or spec["hosts"][0]
    out = []
    for path, e in spec["get"].items():
        out.append("GET https://%s%s  [%s]  %s%s" % (host, path, "signed" if e["auth"] else "public, no key", e["why"],
                                                       ("; " + e["rule"]) if e["rule"] else ""))
    return out


# =====================================================================================================
# Transport 1: ccxt (Bybit, BingX) behind the guard
# =====================================================================================================
def _import_ccxt():
    try:
        import ccxt
        import requests
        from requests.adapters import BaseAdapter
    except Exception:
        raise UsageError(
            "the Python package 'ccxt' is not importable, and Bybit / BingX are read through it (ccxt %s or newer). "
            "Run this tool with the project's virtual environment: .venv/bin/python deploy/zhao_fetch_history.py ... "
            "(deploy/install.sh creates it and installs ccxt there). Bitunix works without ccxt." % CCXT_MIN)
    return ccxt, requests, BaseAdapter


class CcxtSession(object):
    """A ccxt exchange object that can do nothing but allowlisted GETs. get(path, params) is the only door."""

    def __init__(self, exchange, creds, guard, allow_env_proxy=False):
        ccxt, requests, BaseAdapter = _import_ccxt()
        self.exchange = exchange
        self.guard = guard
        self.spec = SPECS[exchange]
        self.version = str(getattr(ccxt, "__version__", "?"))
        self._expect = None
        self._wrapped_calls = 0          # how often OUR fetch wrapper was entered (self-test)
        self._last_status = None         # HTTP status of the last response (ccxt's error text may not have it)
        cls = getattr(ccxt, exchange, None)
        if cls is None:
            raise UsageError("ccxt %s has no exchange class '%s'" % (self.version, exchange))
        conf = {"enableRateLimit": True, "timeout": 20000, "verbose": False}
        if creds is not None:
            conf["apiKey"], conf["secret"] = creds.key, creds.secret
        ex = cls(conf)
        ex.verbose = False
        for attr in ("enableLastHttpResponse", "enableLastJsonResponse", "enableLastResponseHeaders",
                     "returnResponseHeaders"):
            if hasattr(ex, attr):
                setattr(ex, attr, False)
        null = logging.getLogger("zhao_fetch.null")
        null.addHandler(logging.NullHandler())
        null.propagate = False
        null.disabled = True
        ex.logger = null
        if exchange == "bybit":
            ex.hostname = guard.host[len("api."):]
            ex.options["recvWindow"] = 10000
        self.ex = ex
        self._install(requests, BaseAdapter, allow_env_proxy)

    # ---- guard installation -------------------------------------------------------------------------
    def _install(self, requests, BaseAdapter, allow_env_proxy):
        ex, guard, outer = self.ex, self.guard, self
        refuse = "refusing to start: the read-only guard cannot be installed on ccxt %s (%%s)" % self.version
        orig_fetch = getattr(ex, "fetch", None)
        session = getattr(ex, "session", None)
        if not callable(orig_fetch):
            raise GuardViolation(refuse % "no low-level fetch()")
        try:
            import inspect
            names = list(inspect.signature(orig_fetch).parameters)[:4]
        except (TypeError, ValueError):
            names = []
        if names != ["url", "method", "headers", "body"]:
            raise GuardViolation(refuse % "fetch() has an unknown signature")
        if not isinstance(session, requests.Session) or not hasattr(session, "mount"):
            raise GuardViolation(refuse % "the exchange object has no requests session")

        def guarded_fetch(url, method="GET", headers=None, body=None):
            outer._wrapped_calls += 1
            path = guard.check(method, url)                  # raises before any I/O
            if body not in (None, "", b""):
                guard.blocked += 1
                raise GuardViolation("a GET with a body is not allowed")
            if getattr(ex, "verbose", False):
                guard.blocked += 1
                raise GuardViolation("verbose mode would print the request with its auth headers")
            if outer._expect is None or path != outer._expect:
                guard.blocked += 1
                raise GuardViolation("GET %s was not requested through CcxtSession.get()" % path)
            guard.before_request(path)
            return orig_fetch(url, method, headers, body)

        class GuardAdapter(BaseAdapter):
            """Second line: every request the session really sends, redirects included."""

            def __init__(self, inner):
                BaseAdapter.__init__(self)
                self.inner = inner

            def send(self, request, **kwargs):
                guard.check(request.method, request.url)
                resp = self.inner.send(request, **kwargs)
                outer._last_status = getattr(resp, "status_code", None)
                return resp

            def close(self):
                try:
                    self.inner.close()
                except Exception:
                    pass

        class Blackhole(BaseAdapter):
            hits = 0

            def send(self, request, **kwargs):
                Blackhole.hits += 1
                raise requests.exceptions.ConnectionError("self-test: the transport was reached")

            def close(self):
                pass

        inner = _HOOKS.get("adapter") or session.adapters.get("https://")
        if inner is None:
            raise GuardViolation(refuse % "the session has no https adapter")
        ex.fetch = guarded_fetch
        if getattr(ex, "fetch", None) is not guarded_fetch:
            raise GuardViolation(refuse % "fetch() cannot be replaced")
        session.adapters.clear()
        hole = Blackhole()
        session.mount("https://", GuardAdapter(hole))
        session.mount("http://", GuardAdapter(hole))
        session.max_redirects = 3
        # no proxy and no environment-derived settings when a key is in play
        session.trust_env = bool(allow_env_proxy)
        for attr in ("proxies", "proxy", "proxyUrl", "proxy_url", "httpProxy", "http_proxy", "httpsProxy",
                     "https_proxy", "socksProxy", "socks_proxy"):
            if getattr(ex, attr, None):
                raise GuardViolation(refuse % "a proxy is configured on the exchange object")

        # ---- self-test: prove that both lines hold before a real adapter is mounted --------------
        public_path = self.spec["public_check"]
        public_fn = getattr(ex, self.spec["get"][public_path]["ccxt"], None)
        base = "https://%s" % guard.host
        ok = callable(public_fn)
        blocked0 = guard.blocked
        probes = [
            lambda: ex.fetch(base + "/zhao-guard-selftest", "POST", None, None),
            lambda: ex.fetch(base + public_path, "DELETE", None, None),
            lambda: ex.fetch(base + public_path, "GET", None, None),           # allowlisted, but not via get()
            lambda: session.request("POST", base + "/zhao-guard-selftest"),
            lambda: session.request("GET", "https://example.invalid" + public_path),
        ]
        for probe in probes:
            try:
                probe()
                ok = False
            except GuardViolation:
                pass
            except Exception:
                ok = False
        if ok:                           # does ccxt's own request path really go through OUR fetch wrapper?
            guard.deny_all = True
            seen = self._wrapped_calls
            try:
                outer._call(public_fn, public_path, {})
                ok = False
            except GuardViolation:
                ok = self._wrapped_calls == seen + 1
            except Exception:
                ok = False
        guard.deny_all = False
        guard.blocked = blocked0
        if not ok or Blackhole.hits:
            raise GuardViolation(refuse % "the self-test did not block a forbidden request")
        session.adapters.clear()
        session.mount("https://", GuardAdapter(inner))
        session.mount("http://", GuardAdapter(hole))         # plain http never reaches a real transport

    def _call(self, fn, path, params):
        self._expect = path
        self._last_status = None
        try:
            return fn(params)
        finally:
            self._expect = None

    # ---- the only door --------------------------------------------------------------------------------
    def get(self, path, params=None):
        ent = self.spec["get"].get(path)
        if ent is None:
            self.guard.blocked += 1
            raise GuardViolation("GET %s is not on the read-only allowlist of %s" % (str(path)[:120], self.exchange))
        fn = getattr(self.ex, ent["ccxt"], None)
        if not callable(fn):
            raise ApiError("unsupported", "ccxt %s has no method for GET %s; upgrade ccxt in the venv (this tool "
                           "needs ccxt %s or newer)" % (self.version, path, CCXT_MIN), path)
        params = dict(params or {})
        if self.exchange == "bingx" and ent["auth"]:
            params.setdefault("recvWindow", 10000)
        delays = [2, 5, 15, 30]
        attempt = 0
        while True:
            err = None
            try:
                return self._call(fn, path, params)
            except GuardViolation:
                raise
            except ApiError as e:
                err = e
            except Exception as e:                           # ccxt / requests: the text may hold URL and headers
                err = self._convert(e, path)
            if err.kind in RETRY_KINDS and attempt < len(delays):
                _sleep(delays[attempt])
                attempt += 1
                continue
            raise err                                        # raised outside the except block: no chained context

    def _convert(self, e, path):
        if _cert_failure(e):                                 # the handshake failed: nothing was sent
            return ApiError("tls", TLS_HELP, path)
        names = set(c.__name__ for c in type(e).__mro__)
        raw = str(e)
        if self._last_status == 403 or _refused_403(raw):
            kind = "http403"
        elif self._last_status == 429:
            kind = "rate_limit"
        elif "PermissionDenied" in names or "AccountNotEnabled" in names or "AccountSuspended" in names:
            kind = "permission"
        elif "AuthenticationError" in names:
            kind = "auth"
        elif "RateLimitExceeded" in names or "DDoSProtection" in names:
            kind = "rate_limit"
        elif "RequestTimeout" in names:
            kind = "timeout"
        elif "NetworkError" in names:
            kind = "network"
        elif "BadRequest" in names or "ArgumentsRequired" in names:
            kind = "bad_request"
        else:
            kind = "exchange"
        msg = SCRUB.scrub(raw, limit=300, strict=True)
        if kind == "http403":
            return ApiError(kind, "%s | answer of the library: %s (%s)" % (HTTP403_HELP, msg, type(e).__name__), path)
        return ApiError(kind, "%s (%s)" % (msg, type(e).__name__), path)

    def set_clock_skew(self, skew_ms):
        """skew = local clock - server clock. Signed requests then use the server's time."""
        if self.exchange == "bybit":
            self.ex.options["timeDifference"] = int(skew_ms)
        else:
            self.ex.nonce = lambda: now_ms() - int(skew_ms)


# =====================================================================================================
# Transport 2: Bitunix futures, standard library only
# Signature (https://www.bitunix.com/api-docs/futures/common/sign.html, read 2026-12-07):
#   headers api-key, nonce (random string), timestamp (ms), sign, Content-Type: application/json
#   queryParams = all query parameters sorted ascending by key, concatenated as key+value ("id1uid200")
#   digest = SHA256(nonce + timestamp + api-key + queryParams + body)     (hex; body is empty for GET)
#   sign   = SHA256(digest + secretKey)                                    (hex)
# NOT verified against a live account (no key in the cloud sandbox). Error 10007 = "Sign signature error".
# =====================================================================================================
def bitunix_sign(key, secret, nonce, timestamp, pairs, body=""):
    qp = "".join(k + v for k, v in sorted(pairs))
    digest = hashlib.sha256((nonce + timestamp + key + qp + body).encode("utf-8")).hexdigest()
    return hashlib.sha256((digest + secret).encode("utf-8")).hexdigest()


def _urllib_transport(allow_env_proxy):
    import urllib.error
    import urllib.request

    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, req, fp, code, msg, headers, newurl):
            return None                                      # a redirect becomes an HTTP error, never a new request

    handlers = [NoRedirect()]
    if not allow_env_proxy:
        handlers.append(urllib.request.ProxyHandler({}))     # direct connection only
    opener = urllib.request.build_opener(*handlers)

    def send(method, url, headers, timeout):
        req = urllib.request.Request(url, headers=headers, method=method)
        try:
            resp = opener.open(req, timeout=timeout)
            return resp.getcode(), resp.read(8 << 20)
        except urllib.error.HTTPError as e:
            return e.code, e.read(1 << 16)
    return send


class BitunixSession(object):
    version = "builtin"

    def __init__(self, creds, guard, allow_env_proxy=False):
        self.exchange = "bitunix"
        self.guard = guard
        self.spec = SPECS["bitunix"]
        self._creds = creds
        self._send = _HOOKS.get("bitunix_transport") or _urllib_transport(allow_env_proxy)

    def get(self, path, params=None):
        return self.request("GET", path, params)

    def request(self, method, path, params=None):
        """The choke point of this client. Anything but an allowlisted GET raises before any I/O."""
        pairs = sorted((str(k), str(v)) for k, v in (params or {}).items() if v is not None)
        url = "https://%s%s" % (self.guard.host, path)
        if pairs:
            url += "?" + urlencode(pairs)
        checked = self.guard.check(method, url)
        ent = self.spec["get"][checked]
        delays = [2, 5, 15, 30]
        attempt = 0
        while True:
            headers = {"Content-Type": "application/json", "language": "en-US", "User-Agent": USER_AGENT}
            if ent["auth"]:
                if self._creds is None:
                    raise ApiError("auth", "this call needs a key", checked)
                nonce = _secrets.token_hex(16)
                ts = str(now_ms())
                headers.update({"api-key": self._creds.key, "nonce": nonce, "timestamp": ts,
                                "sign": bitunix_sign(self._creds.key, self._creds.secret, nonce, ts, pairs)})
            self.guard.check(method, url)
            self.guard.before_request(checked)
            err = None
            data = None
            try:
                status, body = self._send(method, url, headers, 20)
                data, err = self._parse(status, body, checked)
            except (GuardViolation, ApiError):
                raise
            except Exception as e:                           # urllib: the text may hold the URL
                if _cert_failure(e):
                    err = ApiError("tls", TLS_HELP, checked)
                elif _refused_403(str(e)):
                    err = ApiError("http403", HTTP403_HELP, checked)
                else:
                    kind = "timeout" if "timed out" in str(e).lower() else "network"
                    err = ApiError(kind, "%s (%s)" % (SCRUB.scrub(str(e), limit=300, strict=True), type(e).__name__), checked)
            if err is None:
                return data
            if err.kind in RETRY_KINDS and attempt < len(delays):
                _sleep(delays[attempt])
                attempt += 1
                continue
            raise err

    @staticmethod
    def _parse(status, body, path):
        text = body.decode("utf-8", "replace") if isinstance(body, (bytes, bytearray)) else str(body or "")
        if status == 403:
            return None, ApiError("http403", HTTP403_HELP, path)
        if status == 429:
            return None, ApiError("rate_limit", "HTTP 429", path)
        if status >= 500:
            return None, ApiError("network", "HTTP %d" % status, path)
        try:
            data = json.loads(text)
        except ValueError:
            return None, ApiError("exchange", "HTTP %d, the body is not JSON" % status, path)
        if not isinstance(data, dict):
            return None, ApiError("exchange", "unexpected response shape", path)
        code = data.get("code")
        if code in (0, "0"):
            return data, None
        msg = SCRUB.scrub(str(data.get("msg", "")), limit=200, strict=True)
        # error codes: https://www.bitunix.com/api-docs/futures/ErrorCode/error_code.html (2026-12-07)
        kind = {"10003": "auth", "10007": "auth", "10011": "auth", "10004": "permission", "403": "permission",
                "10005": "rate_limit", "10006": "rate_limit", "10001": "network", "10002": "bad_request",
                "10008": "bad_request"}.get(str(code), "exchange")
        return None, ApiError(kind, "code %s %s" % (word(code, 12), msg), path)

    def set_clock_skew(self, skew_ms):                       # Bitunix has no server-time endpoint in its docs
        pass


def make_session(exchange, creds, guard, allow_env_proxy=False):
    if SPECS[exchange]["transport"] == "ccxt":
        return CcxtSession(exchange, creds, guard, allow_env_proxy)
    return BitunixSession(creds, guard, allow_env_proxy)


# =====================================================================================================
# Key permissions
# =====================================================================================================
class KeyInfo(object):
    def __init__(self):
        self.verified = False            # did the exchange tell us the permissions?
        self.can_trade = None            # True / False / None (unknown)
        self.can_transfer = None
        self.can_withdraw = None
        self.ip_bound = None
        self.unified = None              # Bybit only
        self.vip = ""                    # Bybit only (fee tier name)
        self.details = []

    def lines(self):
        def yn(v):
            return "unknown" if v is None else ("YES" if v else "no")
        out = ["key permissions: %s" % ("reported by the exchange" if self.verified else "NOT VERIFIABLE"),
               "  can trade:    %s" % yn(self.can_trade),
               "  can transfer: %s" % yn(self.can_transfer),
               "  can withdraw: %s" % yn(self.can_withdraw),
               "  bound to IP:  %s" % yn(self.ip_bound)]
        return out + ["  " + d for d in self.details]


def bybit_key_info(session):
    """GET /v5/user/query-api. The response repeats the API key: it is used here and never stored."""
    r = session.get("/v5/user/query-api")
    res = r.get("result") if isinstance(r, dict) else None
    info = KeyInfo()
    if not isinstance(res, dict) or "readOnly" not in res or not isinstance(res.get("permissions"), dict):
        info.details.append("the answer of /v5/user/query-api has an unexpected shape")
        return info
    perms = res["permissions"]
    write = str(res.get("readOnly")) != "1"
    wallet = [str(x) for x in (perms.get("Wallet") or [])]
    trade_scopes = sorted(k for k, v in perms.items() if k != "Wallet" and v)
    info.verified = True
    info.can_trade = bool(write and trade_scopes)
    info.can_withdraw = bool(write and "Withdraw" in wallet)
    info.can_transfer = bool(write and any(x != "Withdraw" for x in wallet))
    ips = [str(x) for x in (res.get("ips") or [])]
    info.ip_bound = bool(ips) and "*" not in ips
    info.unified = str(res.get("uta", res.get("unified", ""))) == "1"
    info.vip = re.sub(r"[^A-Za-z0-9 \-]", "", str(res.get("vipLevel", "")))[:20]
    info.details.append("readOnly flag of the key: %s" % ("1 (read-only)" if not write else "0 (read AND write)"))
    if write:
        info.details.append("write scopes: %s" % (", ".join(word(s) for s in trade_scopes + wallet) or "none"))
    return info


def bingx_key_info(session):
    """GET /openApi/v1/account/apiPermissions -> permissions: 1 spot trade, 2 read, 3 futures trade,
    4 universal transfer, 5 withdraw, 7 sub-account internal transfer (docs, 2026-12-07)."""
    r = session.get("/openApi/v1/account/apiPermissions")
    d = r.get("data") if isinstance(r, dict) and isinstance(r.get("data"), dict) else r
    info = KeyInfo()
    # NEW docs: "An empty body or an empty object {} must not be treated as a successful permissions query."
    if not isinstance(d, dict) or not isinstance(d.get("permissions"), list) or not d["permissions"]:
        info.details.append("the answer of apiPermissions has an unexpected shape or lists no permission at all")
        return info
    perms = set()
    for p in d["permissions"]:
        try:
            perms.add(int(p))
        except (TypeError, ValueError):
            perms.add(-1)
    unknown = sorted(p for p in perms if p not in (1, 2, 3, 4, 5, 7))
    info.verified = True
    info.can_trade = bool(perms & set([1, 3])) or bool(unknown)
    info.can_transfer = bool(perms & set([4, 7]))
    info.can_withdraw = 5 in perms
    info.ip_bound = bool(d.get("ipAddresses"))
    names = {1: "spot trading", 2: "read", 3: "futures trading", 4: "universal transfer", 5: "withdraw",
             7: "sub-account transfer"}
    info.details.append("permissions: %s" % ", ".join(names.get(p, "unknown code %d (treated as trading)" % p)
                                                      for p in sorted(perms)))
    return info


def bitunix_key_info(session):
    info = KeyInfo()
    info.details.append("Bitunix publishes no 'API key info' endpoint (futures API docs read 2026-12-07): the "
                        "permissions of this key cannot be checked by a program. Look at the key in the Bitunix "
                        "API management page: it must be read-only and bound to this server's IP.")
    return info


KEY_INFO = {"bybit": bybit_key_info, "bingx": bingx_key_info, "bitunix": bitunix_key_info}
RECOMMEND = ("RECOMMENDED: a dedicated READ-ONLY key bound to this server's IP, made only for the audit and deleted "
             "after it (deploy/READONLY_KEYS.md).")


def key_policy(info, args):
    """-> (allowed, [messages]). Trading / transfer rights need --allow-trading-key, withdrawal rights need
    --allow-withdraw-key as well, an unverifiable key needs --allow-unverified-key."""
    msgs = []
    ok = True
    if not info.verified:
        if args.allow_unverified_key:
            msgs.append("WARNING: the permissions of this key could NOT be verified; continuing because "
                        "--allow-unverified-key was given. This tool only sends allowlisted GET requests.")
        else:
            ok = False
            msgs.append("REFUSED: the permissions of this key cannot be verified. The OWNER checks the key in the "
                        "exchange's web page; only after his explicit yes in this session repeat with "
                        "--allow-unverified-key (deploy/SERVER_RUNBOOK.md, section 11, D10).")
    else:
        if info.can_withdraw:
            if args.allow_trading_key and args.allow_withdraw_key:
                msgs.append("WARNING: this key can WITHDRAW funds. Continuing only because --allow-trading-key and "
                            "--allow-withdraw-key were both given. A key like this should not exist on a server.")
            else:
                ok = False
                msgs.append("REFUSED: this key can WITHDRAW funds. The owner creates a read-only key instead. "
                            "(--allow-trading-key and --allow-withdraw-key are not for the owner's server (server "
                            "prompt, phase 1).)")
        elif info.can_trade or info.can_transfer:
            if args.allow_trading_key:
                msgs.append("WARNING: this key can %s. Continuing because --allow-trading-key was given. This tool "
                            "only sends allowlisted GET requests." % ("TRADE" if info.can_trade else "TRANSFER funds"))
            else:
                ok = False
                msgs.append("REFUSED: this key can %s. The owner creates a read-only key instead. (--allow-trading-key "
                            "is not for the owner's server (server prompt, phase 1).)"
                            % ("TRADE" if info.can_trade else "TRANSFER funds"))
        else:
            msgs.append("OK: the exchange reports this key as read-only.")
    if info.ip_bound is False:
        msgs.append("NOTE: the key is not bound to an IP address. Bind it to this server's IP.")
    msgs.append(RECOMMEND)
    return ok, msgs


# =====================================================================================================
# What one run collects
# =====================================================================================================
class Run(object):
    def __init__(self, exchange, start_ms, end_ms, salt):
        self.exchange, self.start, self.end, self.salt = exchange, start_ms, end_ms, salt
        self.fills, self.closed, self.funding, self.cashflows, self.depwd, self.ledger = [], [], [], [], [], []
        self.positions, self.open_orders = [], []
        self.snapshot_ok = {"positions": False, "open_orders": False}
        self.position_mode = OrderedDict()
        self.fee_tier = OrderedDict()
        self.equity = None
        self.equity_note = ""
        self.coverage = []               # dicts for the report table
        self.gaps = []
        self.notes = []
        self.abort = None                # set by an auth error, an HTTP 403 or the call budget: no further calls
        self.taken = now_ms()

    def oid(self, order_id):
        if order_id in (None, ""):
            return ""
        return hmac.new(self.salt, (self.exchange + "|" + str(order_id)).encode("utf-8"), hashlib.sha256).hexdigest()[:16]

    def note(self, text):
        t = SCRUB.scrub(text, limit=600, strict=False)
        if t not in self.notes:
            self.notes.append(t)

    def gap(self, dataset, a, b, why):
        if isinstance(why, ApiError) and why.kind in ABORT_KINDS and self.abort is None:
            self.abort = why.kind
        self.gaps.append((dataset, a, b, SCRUB.scrub(str(why), limit=400, strict=False)))

    def check_abort(self, path=""):
        if self.abort:
            raise ApiError("skipped", "not requested: the download was stopped after an earlier '%s' error" % self.abort, path)

    def cover(self, dataset, path, a, b, rows, ts_list, ok, failed, lookback):
        ts = sorted(t for t in ts_list if t is not None)
        self.coverage.append({"dataset": dataset, "path": path, "from": a, "to": b, "rows": rows,
                              "first": ts[0] if ts else None, "last": ts[-1] if ts else None,
                              "ok": ok, "failed": failed, "lookback": lookback})


def clip_start(run, dataset, start):
    """Apply the documented retention of a dataset; record the part that cannot be asked for as a gap."""
    lb = LOOKBACK_DAYS.get((run.exchange, dataset))
    if lb is None:
        return start, "not documented"
    floor = run.end - lb * DAY_MS
    if start < floor:
        run.gap(dataset, start, floor - 1, "older than the %d days the exchange keeps for this endpoint "
                                           "(official docs): not available through the API" % lb)
        return floor, "%d days (docs)" % lb
    return start, "%d days (docs)" % lb


def fetch_windows(run, dataset, start, end, span_ms, page_fn):
    """Calls page_fn(a, b) for every window, newest first. A failed window is recorded as a gap; after an
    auth / permission error or three failures in a row the rest of the range is recorded as one gap."""
    rows, ok, failed, streak = [], 0, 0, 0
    wins = windows(start, end, span_ms)
    for i, (a, b) in enumerate(wins):
        if run.abort:
            run.gap(dataset, start, b, "not requested: the download was stopped after an earlier '%s' error" % run.abort)
            failed += len(wins) - i
            break
        try:
            rows.extend(page_fn(a, b))
            ok += 1
            streak = 0
        except ApiError as e:
            failed += 1
            streak += 1
            run.gap(dataset, a, b, e)
            if e.kind in FATAL_KINDS or streak >= 3:
                if i + 1 < len(wins):
                    run.gap(dataset, start, a - 1, "not requested: stopped after the error above")
                    failed += len(wins) - i - 1
                break
    return rows, ok, failed


def dedup(rows, key_fn):
    seen, out, dups = set(), [], 0
    for r in rows:
        k = key_fn(r)
        if k in seen:
            dups += 1
            continue
        seen.add(k)
        out.append(r)
    return out, dups


def settle_asset(symbol):
    s = symbol.upper().replace("-", "").replace("_", "")
    for q in ("USDT", "USDC"):
        if s.endswith(q):
            return q
    if s.endswith("PERP"):
        return "USDC"
    return ""


def usd_amount(asset, amount):
    return num(amount) if str(asset).upper() in USD_LIKE else ""


# =====================================================================================================
# Bybit v5
# =====================================================================================================
_CURSOR_RE = re.compile(r"^[A-Za-z0-9%_.:,=+\-~]{1,2048}$")


class BybitFetcher(object):
    def __init__(self, session, run, args, key_info):
        self.s, self.run, self.args, self.ki = session, run, args, key_info

    def result(self, path, params=None):
        self.run.check_abort(path)
        r = self.s.get(path, params)
        if not isinstance(r, dict) or str(r.get("retCode")) != "0":
            code = word(r.get("retCode"), 12) if isinstance(r, dict) else "?"
            raise ApiError("exchange", "retCode %s %s" % (code, SCRUB.scrub(str((r or {}).get("retMsg", "")), 200, True)), path)
        res = r.get("result")
        return res if isinstance(res, dict) else {}

    def paged(self, path, params, a=None, b=None, limit=100, pause=0.0):
        out, cursor, seen, pages = [], "", set(), 0
        while True:
            p = dict(params)
            p["limit"] = limit
            if a is not None:
                p["startTime"], p["endTime"] = a, b
            if cursor:
                p["cursor"] = cursor
            if pause:
                _sleep(pause)
            res = self.result(path, p)
            lst = res.get("list")
            if not isinstance(lst, list):
                lst = res.get("rows") if isinstance(res.get("rows"), list) else []
            out.extend(x for x in lst if isinstance(x, dict))
            nxt = res.get("nextPageCursor") or ""
            pages += 1
            if not nxt or not lst:
                break
            if not isinstance(nxt, str) or not _CURSOR_RE.match(nxt) or nxt in seen or pages >= 3000:
                self.run.note("Bybit %s: pagination stopped early (unusable or repeated cursor after %d pages)." % (path, pages))
                break
            seen.add(nxt)
            cursor = nxt
        return out

    def fetch(self):
        run, args = self.run, self.args
        unified = self.ki.unified if self.ki is not None and self.ki.unified is not None else True
        cats = ["linear", "inverse"] + (["spot"] if args.spot else [])

        # --- account facts ---------------------------------------------------------------------------
        try:
            info = self.result("/v5/account/info")
            run.position_mode["margin_mode"] = word(info.get("marginMode"))
            run.position_mode["account"] = "unified" if unified else "classic"
        except ApiError as e:
            run.gap("account_info", None, None, e)
        if not unified:
            run.note("Bybit: the key reports a CLASSIC (non-unified) account. The current official docs describe the "
                     "ledger and the wallet balance for unified accounts only, so equity, ledger and transfers of the "
                     "trading account are NOT fetched (see Gaps); funding comes from the execution records.")
            run.gap("equity", None, None, "classic account: /v5/account/wallet-balance is documented for accountType UNIFIED only")
        else:
            try:
                res = self.result("/v5/account/wallet-balance", {"accountType": "UNIFIED"})
                lst = res.get("list") or []
                eq = dec(lst[0].get("totalEquity")) if lst and isinstance(lst[0], dict) else None
                run.equity, run.equity_note = eq, "Bybit totalEquity (USD), all assets of the unified trading account"
            except ApiError as e:
                run.gap("equity", None, None, e)

        # --- executions --------------------------------------------------------------------------------
        start, lb = clip_start(run, "fills", run.start)
        raw_exec = []
        for cat in cats:
            rows, ok, failed = fetch_windows(run, "fills", start, run.end, 7 * DAY_MS,
                                             lambda a, b, c=cat: self.paged("/v5/execution/list", {"category": c}, a, b, 100))
            for r in rows:
                r["_cat"] = cat
            rows, dups = dedup(rows, lambda r: (r.get("execId"), r.get("symbol"), r.get("execTime"), r.get("execQty")))
            run.cover("fills (%s)" % cat, "/v5/execution/list", start, run.end, len(rows),
                      [to_ms(r.get("execTime")) for r in rows], ok, failed, lb)
            if dups:
                run.note("Bybit executions (%s): %d duplicate rows removed." % (cat, dups))
            raw_exec.extend(rows)

        # --- ledger ------------------------------------------------------------------------------------
        lstart, llb = clip_start(run, "ledger", run.start)
        lpath = "/v5/account/transaction-log"
        led, ok, failed = [], 0, 0
        if unified:
            led, ok, failed = fetch_windows(run, "ledger", lstart, run.end, 7 * DAY_MS,
                                            lambda a, b: self.paged(lpath, {"accountType": "UNIFIED"}, a, b, 50))
        else:
            run.gap("ledger", lstart, run.end, "classic account: the ledger endpoint of classic accounts is no longer in "
                                              "the official docs; cashflows.csv and ledger.csv are empty")
        led, dups = dedup(led, lambda r: tuple(str(r.get(k)) for k in ("id", "type", "tradeId", "transactionTime",
                                                                       "symbol", "currency", "change", "cashFlow",
                                                                       "funding", "fee", "qty")))
        run.cover("ledger", lpath, lstart, run.end, len(led), [to_ms(r.get("transactionTime")) for r in led], ok, failed, llb)
        if dups:
            run.note("Bybit ledger: %d duplicate rows removed." % dups)
        pnl_by_trade = {}
        have_ledger_funding = False
        for r in led:
            typ = word(r.get("type"))
            ts = to_ms(r.get("transactionTime"))
            asset = sym(r.get("currency"))
            run.ledger.append([iso(ts), typ, sym(r.get("symbol")), asset, num(r.get("change")), num(r.get("cashFlow")),
                               num(r.get("funding")), num(r.get("fee"))])
            f = dec(r.get("funding"))
            if typ == "settlement" and f is not None and f != 0:
                run.funding.append([iso(ts), sym(r.get("symbol")), num(f), asset, "funding"])
                have_ledger_funding = True
            if typ in ("transfer_in", "transfer_out"):
                amt = dec(r.get("change"))
                if amt is None or amt == 0:
                    amt = dec(r.get("cashFlow"))
                if amt is not None:
                    amt = abs(amt) if typ == "transfer_in" else -abs(amt)
                    run.cashflows.append([iso(ts), typ, asset, num(amt), usd_amount(asset, amt)])
            if typ == "trade" and r.get("tradeId"):
                cf = dec(r.get("cashFlow"))
                if cf is not None:
                    pnl_by_trade[str(r.get("tradeId"))] = pnl_by_trade.get(str(r.get("tradeId")), Decimal(0)) + cf

        # --- position mode per traded symbol (needed to label fills) + open positions -------------------
        counts = {}
        for r in raw_exec:
            if r.get("_cat") == "linear" and str(r.get("execType")) != "Funding":
                counts[r.get("symbol")] = counts.get(r.get("symbol"), 0) + 1
        hedge = {}
        probe_failed = False
        for s_ in sorted(counts, key=lambda k: -counts[k])[:15]:
            if not sym(s_) or sym(s_) == "INVALID":
                continue
            try:
                res = self.result("/v5/position/list", {"category": "linear", "symbol": s_})
                idx = set(str(p.get("positionIdx")) for p in (res.get("list") or []) if isinstance(p, dict))
                hedge[s_] = bool(idx & set(["1", "2"]))
            except ApiError as e:
                if not probe_failed:
                    run.gap("position_mode", None, None, e)
                probe_failed = True
                if e.kind in FATAL_KINDS:
                    break
        if hedge:
            modes = set(hedge.values())
            run.position_mode["mode"] = "hedge" if modes == set([True]) else ("one-way" if modes == set([False]) else "mixed")
            run.position_mode["hedge_symbols"] = sorted(sym(k) for k, v in hedge.items() if v)
            run.position_mode["source"] = ("positionIdx of /v5/position/list, asked for the %d most traded symbols; it "
                                           "is the mode NOW, the mode at the time of each fill is not in the API" % len(hedge))
        else:
            run.position_mode["mode"] = "unknown"
        self.snapshot(cats)

        # --- fills + funding from executions --------------------------------------------------------------
        skipped = {}
        rpnl_join = 0
        for r in raw_exec:
            et = str(r.get("execType") or "")
            ts = to_ms(r.get("execTime"))
            s_ = sym(r.get("symbol"))
            if et == "Funding":
                if not have_ledger_funding:                   # execFee of a Funding execution: plus = paid
                    fee = dec(r.get("execFee"))
                    if fee is not None and fee != 0:
                        run.funding.append([iso(ts), s_, num(-fee), sym(r.get("feeCurrency")) or settle_asset(s_), "funding"])
                continue
            if et not in ("Trade", "AdlTrade", "BustTrade", "Delivery", "BlockTrade", "MovePosition"):
                skipped[et] = skipped.get(et, 0) + 1
                continue
            side = word(r.get("side"))
            closed = dec(r.get("closedSize")) or Decimal(0)
            ps = ""
            if hedge.get(r.get("symbol")):
                closing = closed > 0
                ps = ("SHORT" if side == "buy" else "LONG") if closing else ("LONG" if side == "buy" else "SHORT")
            rp = dec(r.get("closedPnl"))
            if rp is None and str(r.get("execId")) in pnl_by_trade:
                rp = pnl_by_trade[str(r.get("execId"))]
                rpnl_join += 1
            otype = word(r.get("orderType"))
            stop = word(r.get("stopOrderType"))
            if et != "Trade":
                otype = {"AdlTrade": "adl", "BustTrade": "liquidation", "Delivery": "delivery"}.get(et, word(et))
            elif stop and stop != "unknown":
                otype = (otype + "/" + stop)[:32]
            mk = r.get("isMaker")
            run.fills.append([iso(ts), s_, side, ps, num(r.get("execQty")), num(r.get("execPrice")), num(r.get("execFee")),
                              sym(r.get("feeCurrency")) or (settle_asset(s_) if r.get("_cat") != "spot" else ""),
                              num(rp) if rp is not None else "", otype,
                              "maker" if mk is True or str(mk).lower() == "true" else ("taker" if mk is not None else ""),
                              run.oid(r.get("orderId"))])
        if skipped:
            run.note("Bybit executions not written as fills (by execType): %s."
                     % ", ".join("%s=%d" % (word(k) or "blank", v) for k, v in sorted(skipped.items())))
        if rpnl_join:
            run.note("Bybit: realized_pnl of %d fills was taken from the ledger (cashFlow of the TRADE entry with the "
                     "same trade id), because the execution record carries no PnL field." % rpnl_join)
        run.note("Bybit: position_side is filled only for symbols that are in hedge mode NOW and is INFERRED from "
                 "closedSize (closing buy = SHORT, closing sell = LONG). One-way symbols have an empty position_side.")
        if not have_ledger_funding and any(r.get("execType") == "Funding" for r in raw_exec):
            run.note("Bybit: funding rows come from execution records of type Funding (the ledger had none).")

        # --- closed PnL -------------------------------------------------------------------------------------
        cstart, clb = clip_start(run, "closed_pnl", run.start)
        for cat in ("linear", "inverse"):
            rows, ok, failed = fetch_windows(run, "closed_pnl", cstart, run.end, 7 * DAY_MS,
                                             lambda a, b, c=cat: self.paged("/v5/position/closed-pnl", {"category": c}, a, b, 100))
            rows, dups = dedup(rows, lambda r: tuple(str(r.get(k)) for k in ("symbol", "orderId", "createdTime", "updatedTime",
                                                                             "closedSize", "avgExitPrice", "closedPnl")))
            run.cover("closed_pnl (%s)" % cat, "/v5/position/closed-pnl", cstart, run.end, len(rows),
                      [to_ms(r.get("updatedTime")) for r in rows], ok, failed, clb)
            for r in rows:
                side = "long" if word(r.get("side")) == "sell" else "short"       # the closing order's side
                ev, xv = dec(r.get("cumEntryValue")), dec(r.get("cumExitValue"))
                gross = None
                if ev is not None and xv is not None and cat == "linear":
                    gross = (xv - ev) if side == "long" else (ev - xv)
                of, cf = dec(r.get("openFee")), dec(r.get("closeFee"))
                fee = (of or Decimal(0)) + (cf or Decimal(0)) if (of is not None or cf is not None) else None
                run.closed.append(["", iso(to_ms(r.get("updatedTime"))), sym(r.get("symbol")), side, num(r.get("closedSize")),
                                   num(r.get("avgEntryPrice")), num(r.get("avgExitPrice")), num(fee) if fee is not None else "",
                                   "", num(gross) if gross is not None else "", "", num(r.get("closedPnl")),
                                   num(r.get("leverage")),
                                   "bybit: pnl_reported = closedPnl as returned. In the example of the API page it equals "
                                   "exit value - entry value - fee of both legs, i.e. AFTER trading fees (not said in "
                                   "words: check). pnl_usd_gross = cumExitValue - cumEntryValue [computed]. Entry and "
                                   "exit prices of this endpoint are cost-based, not execution prices (Bybit API FAQ)"])

        # --- fee tier -----------------------------------------------------------------------------------------
        self.fee_tier(sorted(counts))

        # --- deposits, withdrawals, wallet-to-wallet transfers (amounts only) ------------------------------------
        self.wallet_history()

    def snapshot(self, cats):
        run = self.run
        pos_ok = ord_ok = True
        for cat, extra in (("linear", {"settleCoin": "USDT"}), ("linear", {"settleCoin": "USDC"}), ("inverse", {})):
            try:
                for p in self.paged("/v5/position/list", dict(extra, category=cat), limit=200):
                    size = dec(p.get("size"))
                    if size is None or size == 0:
                        continue
                    run.positions.append(OrderedDict([
                        ("symbol", sym(p.get("symbol"))), ("side", "long" if word(p.get("side")) == "buy" else "short"),
                        ("size", num(size)), ("entry_price", num(p.get("avgPrice"))), ("leverage", num(p.get("leverage"))),
                        ("mode", {"0": "one-way", "1": "hedge", "2": "hedge"}.get(str(p.get("positionIdx")), "")),
                        ("unrealized_pnl", num(p.get("unrealisedPnl"))), ("has_stop_loss", bool(dec(p.get("stopLoss")))),
                        ("has_take_profit", bool(dec(p.get("takeProfit"))))]))
            except ApiError as e:
                pos_ok = False
                run.gap("open_positions", None, None, e)
                if e.kind in FATAL_KINDS:
                    break
        order_queries = [("linear", {"settleCoin": "USDT"}), ("linear", {"settleCoin": "USDC"}), ("inverse", {})]
        if "spot" in cats:
            order_queries.append(("spot", {}))
        raw = []
        for cat, extra in order_queries:
            for flt in ({}, {"orderFilter": "StopOrder"}):
                try:
                    raw.extend(self.paged("/v5/order/realtime", dict(extra, category=cat, **flt), limit=50))
                except ApiError as e:
                    ord_ok = False
                    run.gap("open_orders", None, None, e)
                    if e.kind in FATAL_KINDS:
                        break
        raw, _ = dedup(raw, lambda o: o.get("orderId"))
        for o in raw:
            run.open_orders.append(OrderedDict([
                ("symbol", sym(o.get("symbol"))), ("side", word(o.get("side"))), ("type", word(o.get("orderType"))),
                ("stop_type", word(o.get("stopOrderType"))), ("qty", num(o.get("qty"))), ("price", num(o.get("price"))),
                ("trigger_price", num(o.get("triggerPrice"))), ("reduce_only", bool(o.get("reduceOnly"))),
                ("has_stop_loss", bool(dec(o.get("stopLoss")))), ("has_take_profit", bool(dec(o.get("takeProfit"))))]))
        run.snapshot_ok = {"positions": pos_ok, "open_orders": ord_ok}

    def fee_tier(self, traded):
        run = self.run
        ft = run.fee_tier
        ft["vip_level"] = self.ki.vip if self.ki is not None else ""
        for cat in ["linear"] + (["spot"] if self.args.spot else []):
            try:
                lst = self.result("/v5/account/fee-rate", {"category": cat}).get("list") or []
            except ApiError as e:
                run.gap("fee_tier", None, None, e)
                continue
            pairs = {}
            per_symbol = OrderedDict()
            for x in lst:
                if not isinstance(x, dict):
                    continue
                k = (num(x.get("makerFeeRate")), num(x.get("takerFeeRate")))
                pairs[k] = pairs.get(k, 0) + 1
                if x.get("symbol") in traded:
                    per_symbol[sym(x.get("symbol"))] = {"maker": k[0], "taker": k[1]}
            if pairs:
                top = max(pairs, key=lambda k: pairs[k])
                ft[cat] = OrderedDict([("maker", top[0]), ("taker", top[1]), ("symbols_with_this_rate", pairs[top]),
                                       ("other_rates", [{"maker": k[0], "taker": k[1], "symbols": v}
                                                        for k, v in sorted(pairs.items()) if k != top][:10]),
                                       ("traded_symbols", per_symbol)])
        if "linear" in ft:
            ft["maker"], ft["taker"] = ft["linear"]["maker"], ft["linear"]["taker"]
            ft["source"] = "GET /v5/account/fee-rate (the account's own rates)"

    def wallet_history(self):
        run = self.run
        start, lb = clip_start(run, "transfers", run.start)
        # withdrawType 2 = on-chain and off-chain withdrawals (the default 0 is on-chain only)
        jobs = [("deposit", "/v5/asset/deposit/query-record", 30, "successAt", 0.0, {}),
                ("internal_deposit", "/v5/asset/deposit/query-internal-record", 30, "createdTime", 0.0, {}),
                ("withdraw", "/v5/asset/withdraw/query-record", 30, "createTime", 0.0, {"withdrawType": 2}),
                ("internal_transfer", "/v5/asset/transfer/query-inter-transfer-list", 7, "timestamp", 1.0, {})]
        for typ, path, span_days, tkey, pause, extra in jobs:
            # "endTime - startTime should be less than 30 days": the window is one millisecond shorter
            rows, ok, failed = fetch_windows(run, typ, start, run.end, span_days * DAY_MS - 1,
                                             lambda a, b, p=path, z=pause, x=extra: self.paged(p, x, a, b, 50, z))
            rows, _ = dedup(rows, lambda r: tuple(str(r.get(k)) for k in ("id", "withdrawId", "transferId", "txID", tkey,
                                                                          "coin", "amount")))
            run.cover(typ, path, start, run.end, len(rows), [to_ms(r.get(tkey)) for r in rows], ok, failed, lb)
            for r in rows:
                amt = dec(r.get("amount"))
                if amt is None:
                    continue
                detail = ""
                if typ == "internal_transfer":
                    detail = "%s>%s %s" % (word(r.get("fromAccountType")), word(r.get("toAccountType")), word(r.get("status")))
                elif typ == "withdraw":
                    amt = -abs(amt)
                    detail = "status %s" % word(r.get("status"))
                else:
                    detail = "status %s" % word(r.get("status"))
                run.depwd.append([iso(to_ms(r.get(tkey))), typ, sym(r.get("coin")), num(amt), detail])


# =====================================================================================================
# BingX USDT-M perpetual swap
# =====================================================================================================
class BingxFetcher(object):
    def __init__(self, session, run, args, key_info):
        self.s, self.run, self.args, self.ki = session, run, args, key_info

    def data(self, path, params=None):
        self.run.check_abort(path)
        r = self.s.get(path, params)
        if isinstance(r, dict) and "code" in r:
            if str(r.get("code")) != "0":
                raise ApiError("exchange", "code %s %s" % (word(r.get("code"), 12),
                                                           SCRUB.scrub(str(r.get("msg", "")), 200, True)), path)
            return r.get("data")
        return r

    def split(self, path, params, a, b, list_key, limit=1000, depth=0):
        """No cursor on these endpoints: when a window returns a full page it is split in two halves."""
        p = dict(params)
        p.update({"startTime": a, "endTime": b, "limit": limit})
        d = self.data(path, p)
        lst = d.get(list_key) if isinstance(d, dict) else d
        lst = [x for x in (lst or []) if isinstance(x, dict)] if isinstance(lst, list) else []
        if len(lst) < limit:
            return lst
        if b - a < 2000 or depth >= 24:
            self.run.gap(path, a, b, "more than %d records in a window that cannot be split further: some are missing" % limit)
            return lst
        mid = (a + b) // 2
        return self.split(path, params, a, mid, list_key, limit, depth + 1) + \
            self.split(path, params, mid + 1, b, list_key, limit, depth + 1)

    def fetch(self):
        run = self.run
        # --- account facts ----------------------------------------------------------------------------
        try:
            d = self.data("/openApi/swap/v2/user/commissionRate") or {}
            c = d.get("commission") if isinstance(d.get("commission"), dict) else d
            run.fee_tier["maker"], run.fee_tier["taker"] = num(c.get("makerCommissionRate")), num(c.get("takerCommissionRate"))
            run.fee_tier["source"] = "GET /openApi/swap/v2/user/commissionRate (the account's own rates)"
        except ApiError as e:
            run.gap("fee_tier", None, None, e)
        dual = None
        try:
            d = self.data("/openApi/swap/v1/positionSide/dual") or {}
            dual = str(d.get("dualSidePosition")).lower() == "true"
            run.position_mode["mode"] = "hedge" if dual else "one-way"
            run.position_mode["source"] = "GET /openApi/swap/v1/positionSide/dual (the mode NOW)"
        except ApiError as e:
            run.gap("position_mode", None, None, e)
        try:
            d = self.data("/openApi/swap/v3/user/balance")
            lst = d if isinstance(d, list) else ([d.get("balance")] if isinstance(d, dict) and d.get("balance") else [])
            eq = Decimal(0)
            seen = False
            for x in lst:
                if isinstance(x, dict) and str(x.get("asset")).upper() in ("USDT", "USDC") and dec(x.get("equity")) is not None:
                    eq += dec(x.get("equity"))
                    seen = True
            if seen:
                run.equity, run.equity_note = eq, "BingX perpetual futures account, equity in USDT + USDC"
        except ApiError as e:
            run.gap("equity", None, None, e)
        symbols = set(x for x in (self.args.symbols or "").split(",") if x)
        pos_ok = ord_ok = True
        try:
            for p in self.data("/openApi/swap/v2/user/positions") or []:
                if not isinstance(p, dict):
                    continue
                symbols.add(p.get("symbol"))
                run.positions.append(OrderedDict([
                    ("symbol", sym(p.get("symbol"))), ("side", word(p.get("positionSide"))),
                    ("size", num(p.get("positionAmt"))), ("entry_price", num(p.get("avgPrice"))),
                    ("leverage", num(p.get("leverage"))), ("mode", "isolated" if p.get("isolated") else "cross"),
                    ("unrealized_pnl", num(p.get("unrealizedProfit")))]))
        except ApiError as e:
            pos_ok = False
            run.gap("open_positions", None, None, e)
        try:
            d = self.data("/openApi/swap/v2/trade/openOrders") or {}
            for o in (d.get("orders") if isinstance(d, dict) else d) or []:
                if not isinstance(o, dict):
                    continue
                run.open_orders.append(OrderedDict([
                    ("symbol", sym(o.get("symbol"))), ("side", word(o.get("side"))),
                    ("position_side", word(o.get("positionSide"))), ("type", word(o.get("type"))),
                    ("qty", num(o.get("origQty"))), ("price", num(o.get("price"))),
                    ("trigger_price", num(o.get("stopPrice"))),
                    ("reduce_only", str(o.get("reduceOnly")).lower() == "true")]))
        except ApiError as e:
            ord_ok = False
            run.gap("open_orders", None, None, e)
        run.snapshot_ok = {"positions": pos_ok, "open_orders": ord_ok}

        # --- ledger ------------------------------------------------------------------------------------------
        known = sorted(s_ for s_ in symbols if s_ and sym(s_) not in ("", "INVALID"))
        lstart, llb = clip_start(run, "ledger", run.start)
        inc, ok, failed = self.sweep("ledger", lstart, 7 * DAY_MS - 1,
                                     lambda extra, a, b: self.split("/openApi/swap/v2/user/income", extra, a, b, None),
                                     known, "the ledger")
        inc, dups = dedup(inc, lambda r: tuple(str(r.get(k)) for k in ("tranId", "tradeId", "time", "incomeType", "symbol",
                                                                       "income", "asset")))
        run.cover("ledger", "/openApi/swap/v2/user/income", lstart, run.end, len(inc), [to_ms(r.get("time")) for r in inc],
                  ok, failed, llb)
        for r in inc:
            typ = word(r.get("incomeType"))
            ts = to_ms(r.get("time"))
            symbols.add(r.get("symbol"))
            run.ledger.append([iso(ts), typ, sym(r.get("symbol")), sym(r.get("asset")), num(r.get("income")), "", "", ""])
            if typ == "funding_fee" and dec(r.get("income")) is not None:
                run.funding.append([iso(ts), sym(r.get("symbol")), num(r.get("income")), sym(r.get("asset")), "funding"])
        known = sorted(s_ for s_ in symbols if s_ and sym(s_) not in ("", "INVALID"))

        # --- order history: the journal -----------------------------------------------------------------
        start, lb = clip_start(run, "orders", run.start)
        orders, ok, failed = self.sweep("orders", start, 7 * DAY_MS - 1,
                                        lambda extra, a, b: self.split("/openApi/swap/v2/trade/allOrders", extra, a, b, "orders"),
                                        known, "the order history")
        orders, dups = dedup(orders, lambda o: str(o.get("orderId")))
        filled = [o for o in orders if (dec(o.get("executedQty")) or Decimal(0)) > 0]
        run.cover("orders -> fills.csv (one row per filled order)", "/openApi/swap/v2/trade/allOrders", start, run.end,
                  len(filled), [to_ms(o.get("updateTime") or o.get("time")) for o in filled], ok, failed, lb)
        if dups:
            run.note("BingX orders: %d duplicate rows removed." % dups)
        cnt = {}
        for o in filled:
            symbols.add(o.get("symbol"))
            cnt[o.get("symbol")] = cnt.get(o.get("symbol"), 0) + 1
        known = sorted((s_ for s_ in symbols if s_ and sym(s_) not in ("", "INVALID")), key=lambda k: (-cnt.get(k, 0), k))

        # --- maker / taker flag from single fills (recent period only) ---------------------------------------------
        roles = self.fill_roles(known)
        for o in filled:
            ps = word(o.get("positionSide")).upper()
            r = roles.get(str(o.get("orderId")))
            s_ = sym(o.get("symbol"))
            comm = dec(o.get("commission"))
            run.fills.append([iso(to_ms(o.get("updateTime") or o.get("time"))), s_, word(o.get("side")),
                              ps if ps in ("LONG", "SHORT") else "", num(o.get("executedQty")), num(o.get("avgPrice")),
                              num(-comm) if comm is not None else "", settle_asset(s_) or "USDT", num(o.get("profit")),
                              word(o.get("type")), (list(r)[0] if len(r) == 1 else "mixed") if r else "",
                              run.oid(o.get("orderId"))])
        run.note("BingX: fills.csv has ONE ROW PER FILLED ORDER (executedQty at avgPrice, the order's total commission "
                 "and profit) from the order history, because the single-fill endpoints reach back only 7-30 days "
                 "(official docs). ts_utc is the order's updateTime. fee = -commission (BingX reports a paid fee as a "
                 "negative number). realized_pnl = the order's 'profit' field as returned (the docs do not say whether "
                 "the fee is inside). fee_asset is assumed from the symbol's quote currency.")
        run.note("BingX: maker_taker is known only for orders whose single fills were still available (%d orders); "
                 "for older orders it is empty." % len(roles))

        # --- closed positions --------------------------------------------------------------------------------------
        cstart, clb = clip_start(run, "closed_pnl", run.start)
        pos, ok, failed = self.sweep(
            "closed_pnl", cstart, 89 * DAY_MS,
            lambda extra, a, b: self.pages("/openApi/swap/v1/trade/positionHistory", dict(extra, startTs=a, endTs=b),
                                           "positionHistory", 100),
            known, "the position history")
        pos, _ = dedup(pos, lambda r: tuple(str(r.get(k)) for k in ("positionId", "symbol", "openTime", "updateTime",
                                                                    "closePositionAmt", "netProfit")))
        ts_all = []
        for r in pos:
            tc = to_ms(r.get("closeTime") or r.get("updateTime"))
            ts_all.append(tc)
            comm = dec(r.get("positionCommission"))
            run.closed.append([iso(to_ms(r.get("openTime"))), iso(tc), sym(r.get("symbol")),
                               word(r.get("positionSide")), num(r.get("closePositionAmt") or r.get("positionAmt")),
                               num(r.get("avgPrice")), num(r.get("avgClosePrice")),
                               num(-comm) if comm is not None else "", num(r.get("totalFunding")),
                               num(r.get("realisedProfit")), num(r.get("netProfit")), num(r.get("netProfit")),
                               num(r.get("leverage")),
                               "bingx: gross = realisedProfit, net = netProfit, fee = -positionCommission, funding = "
                               "totalFunding (meaning taken from the field names of the docs; not verified live)"])
        run.cover("closed_pnl", "/openApi/swap/v1/trade/positionHistory", cstart, run.end, len(pos), ts_all, ok, failed, clb)
        self.wallet_history()

    def sweep(self, dataset, start, span, call, symbols, what):
        """call(extra_params, a, b) -> rows of one window. Asked WITHOUT a symbol first: the current docs
        (developers.bingx.com/api-docs, 2026-12-07) say that all symbols of the settlement currency come back,
        USDT by default. Then once more with currency=USDC. If the exchange refuses every window of the first
        pass (the older docs mark 'symbol' as required on some of these endpoints), the same is asked symbol by
        symbol; the symbols come from the ledger, the open positions, the orders and --symbols."""
        run = self.run
        rows, ok, failed = fetch_windows(run, dataset, start, run.end, span, lambda a, b: call({}, a, b))
        if not ok and failed and not run.abort and symbols:
            run.note("BingX: %s without a symbol was refused (see Gaps); it was asked per symbol instead: %s. A symbol "
                     "that is in none of ledger / open positions / orders / --symbols is MISSING."
                     % (what, ", ".join(sym(k) for k in symbols[:60])))
            ok = failed = dead = 0
            for s_ in symbols[:60]:
                if run.abort or dead >= 2:
                    break
                extra = {"symbol": s_}
                if s_.upper().endswith("USDC"):
                    extra["currency"] = "USDC"
                r2, o2, f2 = fetch_windows(run, dataset, start, run.end, span, lambda a, b, x=extra: call(x, a, b))
                rows.extend(r2)
                ok, failed = ok + o2, failed + f2
                dead = dead + 1 if (f2 and not o2) else 0
            if dead >= 2:
                run.note("BingX: the per-symbol calls for %s were stopped after two symbols in a row failed completely." % what)
        elif ok and not run.abort:
            r2, o2, f2 = fetch_windows(run, dataset + " (USDC contracts)", start, run.end, span,
                                       lambda a, b: call({"currency": "USDC"}, a, b))
            rows.extend(r2)
            ok, failed = ok + o2, failed + f2
        return rows, ok, failed

    def pages(self, path, params, list_key, page_size, max_pages=200):
        out, page = [], 1
        while page <= max_pages:
            p = dict(params)
            p.update({"pageIndex": page, "pageSize": page_size})
            d = self.data(path, p)
            lst = d.get(list_key) if isinstance(d, dict) else d
            lst = [x for x in (lst or []) if isinstance(x, dict)] if isinstance(lst, list) else []
            out.extend(lst)
            if len(lst) < page_size:
                break
            page += 1
        return out

    def fill_roles(self, symbols):
        """orderId -> set of 'maker' / 'taker' from GET /openApi/swap/v2/trade/fillHistory. The docs give this
        endpoint 'up to past 7 days' (the sister endpoint allFillOrders 30 days): four 7-day windows are tried,
        newest first, and the first refused window ends the attempt - with ONE gap entry, not one per window."""
        run = self.run
        path = "/openApi/swap/v2/trade/fillHistory"
        first = max(run.start, run.end - 28 * DAY_MS + 1)
        acc = {"roles": {}, "rows": 0, "ts": [], "ok": 0, "failed": 0, "floor": run.end}

        def scan(extra, label, start):
            good = 0
            for a, b in windows(start, run.end, 7 * DAY_MS - 1):
                if run.abort:
                    break
                try:
                    rows = self.pages(path, dict(extra, startTs=a, endTs=b), "fill_history_orders", 1000, 50)
                except ApiError as e:
                    acc["failed"] += 1
                    run.gap("maker/taker flag" + label, start, b, e)
                    break
                good += 1
                acc["ok"] += 1
                acc["floor"] = min(acc["floor"], a)
                for f in rows:
                    acc["rows"] += 1
                    acc["ts"].append(to_ms(f.get("filledTime") or f.get("filledTm")))
                    role = word(f.get("role"))
                    if role in ("maker", "taker"):
                        acc["roles"].setdefault(str(f.get("orderId")), set()).add(role)
            return good

        if scan({}, "", first):
            scan({"currency": "USDC"}, " (USDC contracts)", acc["floor"])
        elif not run.abort and symbols:
            dead = 0
            for s_ in symbols[:60]:
                if run.abort or dead >= 2:
                    break
                extra = {"symbol": s_}
                if s_.upper().endswith("USDC"):
                    extra["currency"] = "USDC"
                good = scan(extra, " (per symbol)", first if acc["floor"] == run.end else acc["floor"])
                dead = 0 if good else dead + 1
        run.cover("single fills (maker/taker flag only)", path, first, run.end, acc["rows"], acc["ts"], acc["ok"],
                  acc["failed"], "7 days (docs); 28 days tried")
        return acc["roles"]

    def wallet_history(self):
        run = self.run
        start, lb = clip_start(run, "transfers", run.start)
        # transfers into / out of the perpetual futures account ("USDTMPerp" in the docs). The NEW docs mark
        # fromAccount AND toAccount as required ("Required when tranId is not provided"; the OLD docs: only
        # toAccount), so every pair with the other wallets of the docs' list is asked for explicitly.
        others = ("fund", "spot", "stdFutures", "coinMPerp")
        pairs = [(o, "USDTMPerp", "transfer_in") for o in others] + [("USDTMPerp", o, "transfer_out") for o in others]
        rows_all, failed = [], 0
        for frm, to, typ in pairs:
            if run.abort:
                failed += 1
                continue
            page = 1
            try:
                while page <= 200:
                    p = {"fromAccount": frm, "toAccount": to, "startTime": start, "endTime": run.end,
                         "pageIndex": page, "pageSize": 100}
                    d = self.data("/openApi/api/v3/asset/transferRecord", p)
                    lst = d.get("rows") if isinstance(d, dict) else d
                    lst = [x for x in (lst or []) if isinstance(x, dict)] if isinstance(lst, list) else []
                    for x in lst:
                        x["_typ"] = typ
                    rows_all.extend(lst)
                    if len(lst) < 100:
                        break
                    page += 1
            except ApiError as e:
                failed += 1
                run.gap("transfers", start, run.end, e)
                if e.kind in FATAL_KINDS:
                    break
        rows_all, _ = dedup(rows_all, lambda r: tuple(str(r.get(k)) for k in ("transferId", "tranId", "timestamp", "asset",
                                                                              "amount", "_typ")))
        ts_all = []
        for r in rows_all:
            amt = dec(r.get("amount"))
            if amt is None or word(r.get("status")) not in ("", "confirmed", "success"):
                continue
            amt = abs(amt) if r["_typ"] == "transfer_in" else -abs(amt)
            ts = to_ms(r.get("timestamp"))
            ts_all.append(ts)
            asset = sym(r.get("asset"))
            run.cashflows.append([iso(ts), r["_typ"], asset, num(amt), usd_amount(asset, amt)])
        run.cover("transfers of the futures account", "/openApi/api/v3/asset/transferRecord", start, run.end, len(ts_all),
                  ts_all, len(pairs) - failed, failed, lb)
        for typ, path, tkey in (("deposit", "/openApi/api/v3/capital/deposit/hisrec", "insertTime"),
                                ("withdraw", "/openApi/api/v3/capital/withdraw/history", "applyTime")):
            rows, offset, bad = [], 0, 0
            try:
                while offset <= 50000:
                    d = self.data(path, {"startTime": start, "endTime": run.end, "offset": offset, "limit": 1000})
                    lst = d if isinstance(d, list) else ((d or {}).get("rows") or (d or {}).get("data") or [])
                    lst = [x for x in lst if isinstance(x, dict)] if isinstance(lst, list) else []
                    rows.extend(lst)
                    if len(lst) < 1000:
                        break
                    offset += 1000
            except ApiError as e:
                bad = 1
                run.gap(typ, start, run.end, e)
            rows = [r for r in rows if start <= (to_ms(r.get(tkey)) or start) <= run.end]     # only the asked range
            for r in rows:
                amt = dec(r.get("amount"))
                if amt is None:
                    continue
                run.depwd.append([iso(to_ms(r.get(tkey))), typ, sym(r.get("coin")), num(-abs(amt) if typ == "withdraw" else amt),
                                  "status %s" % word(r.get("status"))])
            run.cover(typ, path, start, run.end, len(rows), [to_ms(r.get(tkey)) for r in rows], 1 - bad, bad, lb)


# =====================================================================================================
# Bitunix futures
# =====================================================================================================
class BitunixFetcher(object):
    def __init__(self, session, run, args, key_info):
        self.s, self.run, self.args, self.ki = session, run, args, key_info

    def data(self, path, params=None):
        self.run.check_abort(path)
        return self.s.get(path, params).get("data")

    def skip_pages(self, path, params, list_key):
        out, skip = [], 0
        while skip <= 100000:
            p = dict(params)
            p.update({"skip": skip, "limit": 100})
            d = self.data(path, p)
            lst = d.get(list_key) if isinstance(d, dict) else d
            lst = [x for x in (lst or []) if isinstance(x, dict)] if isinstance(lst, list) else []
            out.extend(lst)
            if len(lst) < 100:
                break
            skip += 100
        return out

    def fetch(self):
        run = self.run
        mode = ""
        try:
            d = self.data("/api/v1/futures/account/position_mode") or {}
            mode = word(d.get("positionMode"))
        except ApiError as e:
            run.gap("position_mode", None, None, e)
        try:
            d = self.data("/api/v1/futures/account", {"marginCoin": "USDT"})
            acc = d[0] if isinstance(d, list) and d else d
            if isinstance(acc, dict):
                mode = mode or word(acc.get("positionMode"))
                parts = [dec(acc.get(k)) for k in ("available", "frozen", "margin", "crossUnrealizedPNL", "isolationUnrealizedPNL")]
                if any(p is not None for p in parts):
                    run.equity = sum((p or Decimal(0)) for p in parts)
                    run.equity_note = ("Bitunix futures account, USDT only [estimate: available + frozen + margin + "
                                       "crossUnrealizedPNL + isolationUnrealizedPNL; the API has no equity field]")
        except ApiError as e:
            run.gap("equity", None, None, e)
        run.position_mode["mode"] = {"hedge": "hedge", "one_way": "one-way"}.get(mode, "unknown")
        run.position_mode["source"] = "GET /api/v1/futures/account/position_mode (the mode NOW)"

        pos_ok = ord_ok = True
        try:
            for p in self.data("/api/v1/futures/position/get_pending_positions") or []:
                if isinstance(p, dict):
                    run.positions.append(OrderedDict([
                        ("symbol", sym(p.get("symbol"))), ("side", word(p.get("side"))), ("size", num(p.get("qty"))),
                        ("entry_price", num(p.get("avgOpenPrice"))), ("leverage", num(p.get("leverage"))),
                        ("mode", word(p.get("marginMode"))), ("unrealized_pnl", num(p.get("unrealizedPNL"))),
                        ("funding_so_far", num(p.get("funding")))]))
        except ApiError as e:
            pos_ok = False
            run.gap("open_positions", None, None, e)
        try:
            for o in self.skip_pages("/api/v1/futures/trade/get_pending_orders", {}, "orderList"):
                run.open_orders.append(OrderedDict([
                    ("symbol", sym(o.get("symbol"))), ("side", word(o.get("side"))),
                    ("type", word(o.get("orderType") or o.get("type"))), ("qty", num(o.get("qty"))),
                    ("price", num(o.get("price"))), ("reduce_only", bool(o.get("reduceOnly"))),
                    ("has_stop_loss", bool(dec(o.get("slPrice")))), ("has_take_profit", bool(dec(o.get("tpPrice"))))]))
            for o in self.skip_pages("/api/v1/futures/tpsl/get_pending_orders", {}, None):
                run.open_orders.append(OrderedDict([
                    ("symbol", sym(o.get("symbol"))), ("side", ""), ("type", "tpsl"),
                    ("qty", num(o.get("slQty") or o.get("tpQty"))), ("price", ""),
                    ("stop_loss_trigger", num(o.get("slPrice"))), ("take_profit_trigger", num(o.get("tpPrice")))]))
        except ApiError as e:
            ord_ok = False
            run.gap("open_orders", None, None, e)
        run.snapshot_ok = {"positions": pos_ok, "open_orders": ord_ok}

        # --- closed positions ---------------------------------------------------------------------------
        cstart, clb = clip_start(run, "closed_pnl", run.start)
        pos, ok, failed = fetch_windows(
            run, "closed_pnl", cstart, run.end, 30 * DAY_MS,
            lambda a, b: self.skip_pages("/api/v1/futures/position/get_history_positions", {"startTime": a, "endTime": b},
                                         "positionList"))
        pos, dups = dedup(pos, lambda r: str(r.get("positionId")) if r.get("positionId") else json.dumps(r, sort_keys=True))
        run.cover("closed_pnl", "/api/v1/futures/position/get_history_positions", cstart, run.end, len(pos),
                  [to_ms(r.get("mtime")) for r in pos], ok, failed, clb)
        for r in pos:
            tc = to_ms(r.get("mtime"))
            s_ = sym(r.get("symbol"))
            run.closed.append([iso(to_ms(r.get("ctime"))), iso(tc), s_, word(r.get("side")), num(r.get("maxQty")),
                               num(r.get("entryPrice")), num(r.get("closePrice")), num(r.get("fee")), num(r.get("funding")),
                               num(r.get("realizedPNL")), "", num(r.get("realizedPNL")), num(r.get("leverage")),
                               "bitunix: realizedPNL excludes fee and funding (docs); fee and funding as returned, "
                               "their sign convention is not verified live"])
            f = dec(r.get("funding"))
            if f is not None and f != 0:
                run.funding.append([iso(tc), s_, num(f), "USDT", "funding_position_total"])
        run.note("Bitunix: closed positions are selected by their CREATE time (docs). A position that was opened before "
                 "the start of the range and closed inside it is in neither closed_pnl.csv nor funding.csv.")
        if run.funding:
            run.note("Bitunix: the API has no list of single funding payments. funding.csv holds ONE row per closed "
                     "position (total funding of that position, dated at its last update), type funding_position_total. "
                     "The sign is written as returned (assumed: minus = paid).")

        # --- fills -----------------------------------------------------------------------------------------
        start, lb = clip_start(run, "fills", run.start)
        trades, ok, failed = fetch_windows(
            run, "fills", start, run.end, 7 * DAY_MS,
            lambda a, b: self.skip_pages("/api/v1/futures/trade/get_history_trades", {"startTime": a, "endTime": b},
                                         "tradeList"))
        trades, dups = dedup(trades, lambda r: str(r.get("tradeId")) if r.get("tradeId") else json.dumps(r, sort_keys=True))
        run.cover("fills", "/api/v1/futures/trade/get_history_trades", start, run.end, len(trades),
                  [to_ms(r.get("ctime")) for r in trades], ok, failed, lb)
        if dups:
            run.note("Bitunix trades: %d duplicate rows removed." % dups)
        conv = self.args.bitunix_hedge_side
        votes = bitunix_side_votes(trades, pos)
        if conv == "auto":
            total = votes["position"] + votes["trade"]
            if total >= 3 and max(votes.values()) >= 0.9 * total:
                conv = "position" if votes["position"] > votes["trade"] else "trade"
                how = "detected from the data (%d closing fills agree, %d disagree)" % (max(votes.values()), min(votes.values()))
            else:
                conv = "position"
                how = ("NOT detectable from the data (%d vs %d votes): the convention of the order-placement docs is "
                       "assumed. CHECK 2-3 closing trades against the exchange's web page"
                       % (votes["position"], votes["trade"]))
        else:
            how = "forced with --bitunix-hedge-side"
        hedge_rows = 0
        for r in trades:
            raw_side = word(r.get("side"))
            hedge = word(r.get("positionMode")) == "hedge"
            rp = dec(r.get("realizedPNL"))
            closing = bool(r.get("reduceOnly")) or (rp is not None and rp != 0)
            side, ps = raw_side, ""
            if hedge and raw_side in ("buy", "sell"):
                hedge_rows += 1
                if conv == "position":                       # side names the POSITION (buy = long), also on a close
                    ps = "LONG" if raw_side == "buy" else "SHORT"
                    if closing:
                        side = "sell" if raw_side == "buy" else "buy"
                else:                                        # side is the direction of the trade itself
                    ps = ("SHORT" if raw_side == "buy" else "LONG") if closing else ("LONG" if raw_side == "buy" else "SHORT")
            role = word(r.get("roleType"))
            run.fills.append([iso(to_ms(r.get("ctime"))), sym(r.get("symbol")), side, ps, num(r.get("qty")), num(r.get("price")),
                              num(r.get("fee")), "USDT", num(rp) if rp is not None else "",
                              word(r.get("orderType") or r.get("type")), role if role in ("maker", "taker") else "",
                              run.oid(r.get("orderId"))])
        if hedge_rows:
            run.note("Bitunix hedge mode (%d fills): the trade record has no 'open/close' or 'position side' field. "
                     "Convention used: '%s' - %s. With 'position' the exchange's side names the position (BUY = long, "
                     "also when it is closed, as in the place_order docs), so a closing fill is written with the "
                     "opposite side; with 'trade' the side is the direction of the trade. A fill counts as closing "
                     "when reduceOnly is true or realizedPNL is not zero." % (hedge_rows, conv, how))
        run.note("Bitunix: fee is written as returned (assumed: plus = paid); fee_asset USDT is assumed (USDT-margined "
                 "futures); realized_pnl = realizedPNL of the trade record.")
        run.gap("cash flows", run.start, run.end, "Bitunix publishes no deposit / withdrawal / transfer / ledger endpoint in "
                                                  "its futures API docs: cashflows.csv is empty. Ask the owner for the numbers.")
        run.fee_tier["source"] = "none: Bitunix has no fee-rate endpoint; see observed_from_fills"


def bitunix_side_votes(trades, positions):
    """Which convention does the 'side' of a closing fill follow in hedge mode? A closing fill that falls
    into the lifetime of closed positions of ONE direction only votes: its side equals the position's
    direction (BUY for LONG) -> 'position'; the opposite -> 'trade'."""
    by_sym = {}
    for p in positions:
        a, b, side = to_ms(p.get("ctime")), to_ms(p.get("mtime")), word(p.get("side"))
        if a is not None and b is not None and side in ("long", "short"):
            by_sym.setdefault(p.get("symbol"), []).append((a, b, side))
    votes = {"position": 0, "trade": 0}
    for t in trades:
        if word(t.get("positionMode")) != "hedge":
            continue
        rp = dec(t.get("realizedPNL"))
        if not (bool(t.get("reduceOnly")) or (rp is not None and rp != 0)):
            continue
        ts, side = to_ms(t.get("ctime")), word(t.get("side"))
        if ts is None or side not in ("buy", "sell"):
            continue
        dirs = set(d for a, b, d in by_sym.get(t.get("symbol"), []) if a <= ts <= b + 2000)
        if len(dirs) != 1:
            continue
        d = dirs.pop()
        votes["position" if (side == "buy") == (d == "long") else "trade"] += 1
    return votes


FETCHERS = {"bybit": BybitFetcher, "bingx": BingxFetcher, "bitunix": BitunixFetcher}


def observed_fee_rates(fills):
    """Median fee / notional per role, from the fills themselves (a cross-check of the fee tier)."""
    by = {"maker": [], "taker": [], "": []}
    for f in fills:
        qty, price, fee = dec(f[4]), dec(f[5]), dec(f[6])
        if qty and price and fee is not None and f[7] in USD_LIKE and f[10] in by:
            by[f[10]].append(fee / (qty * price))
    out = OrderedDict()
    for role, label in (("maker", "maker"), ("taker", "taker"), ("", "role_unknown")):
        v = sorted(by[role])
        if v:
            out[label] = {"median_rate": num(round_sig(v[len(v) // 2], 3)), "fills": len(v)}
    return out


# =====================================================================================================
# Output (only below live/state)
# =====================================================================================================
def safe_path(path):
    root = os.path.realpath(STATE_ROOT)
    real = os.path.realpath(path)
    if not _inside(real, root) or real == root:
        raise UsageError("refusing to write outside trading/live/state/")
    return real


def write_bytes(path, data):
    real = safe_path(path)
    d = os.path.dirname(real)
    if not os.path.isdir(d):
        os.makedirs(d, 0o700)
    safe_path(d)
    tmp = real + ".tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "wb") as f:
        f.write(data)
    os.replace(tmp, real)
    return real


def load_salt():
    """32 random bytes, created once per server, kept OUTSIDE the outbox (dot-folder, mode 0600). The same
    order id gives the same hash in every run on this server; without the salt a hash cannot be turned back
    into an order id or matched against a list of ids."""
    d = safe_path(os.path.join(STATE_ROOT, PRIVATE_DIRNAME))
    if _inside(d, os.path.realpath(os.path.join(STATE_ROOT, "outbox"))):
        raise UsageError("the private folder must not be inside the outbox")
    if not os.path.isdir(d):
        os.makedirs(d, 0o700)
    p = os.path.join(d, "salt")
    try:
        fd = os.open(p, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w") as f:
            f.write(_secrets.token_hex(32) + "\n")
    except FileExistsError:
        pass
    with io.open(p, "r", encoding="ascii") as f:
        text = f.read().strip()
    if not re.match(r"^[0-9a-f]{64}$", text):
        raise UsageError("the salt file live/state/%s/salt is damaged; delete it to start a new one (hashes of "
                         "earlier exports will then no longer match)" % PRIVATE_DIRNAME)
    return bytes.fromhex(text)


def csv_bytes(header, rows):
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(header)
    for r in sorted(rows, key=lambda r: [str(c) for c in r[:3]]):
        # an exchange answer must never carry the key of this run into the outbox: such a field is written empty
        w.writerow(["" if c is None else SCRUB.clean_field(c) for c in r])
    return buf.getvalue().encode("utf-8")


def write_csv(out_dir, name, header, rows, written):
    data = csv_bytes(header, rows)
    plain, gz = os.path.join(out_dir, name), os.path.join(out_dir, name + ".gz")
    if len(data) > CSV_GZIP_ABOVE:
        blob = io.BytesIO()
        with gzip.GzipFile(filename="", mode="wb", fileobj=blob, mtime=0) as g:
            g.write(data)
        write_bytes(gz, blob.getvalue())
        if os.path.exists(plain):
            os.remove(safe_path(plain))
        written.append((name + ".gz", len(rows)))
    else:
        write_bytes(plain, data)
        if os.path.exists(gz):
            os.remove(safe_path(gz))
        written.append((name, len(rows)))


def build_report(run, args, guard, session, key_info, key_msgs, written, clock_note):
    L = []
    L.append("# Zhao audit: exchange history export (%s)" % SPECS[run.exchange]["label"])
    L.append("")
    L.append("- generated (UTC): %s" % iso(run.taken))
    L.append("- tool: deploy/zhao_fetch_history.py %s, transport: %s" % (VERSION, "ccxt " + session.version
                                                                           if session.version != "builtin" else "built-in client"))
    L.append("- API host: %s; requests made: %d; requests blocked by the read-only guard: %d"
             % (guard.host, guard.total, guard.blocked))
    L.append("- requested range (UTC): %s .. %s (%d days)" % (iso(run.start), iso(run.end), round((run.end - run.start) / DAY_MS)))
    L.append("- equity is written %s" % ("exactly (--exact-equity)" if args.exact_equity else "rounded to 2 significant digits"))
    if clock_note:
        L.append("- clock: %s" % clock_note)
    L.append("")
    L.append("## Key check")
    L.append("")
    for line in (key_info.lines() if key_info is not None else ["not run"]):
        L.append("- " + line.strip())
    for m in key_msgs:
        L.append("- " + m)
    L.append("")
    L.append("## Calls this tool may make (the --dry-run list)")
    L.append("")
    for line in plan_lines(run.exchange, guard.host):
        L.append("- `%s`" % line.split("  [")[0] + "  [" + line.split("  [", 1)[1])
    L.append("")
    L.append("## Calls made")
    L.append("")
    L.append("| endpoint | requests |")
    L.append("|---|---|")
    for path, n in guard.calls.items():
        L.append("| GET %s | %d |" % (path, n))
    L.append("")
    L.append("## Coverage")
    L.append("")
    L.append("| dataset | endpoint | asked from | asked to | rows | oldest row | newest row | windows ok / failed | "
             "retention of the endpoint |")
    L.append("|---|---|---|---|---|---|---|---|---|")
    for c in run.coverage:
        L.append("| %s | %s | %s | %s | %d | %s | %s | %d / %d | %s |"
                 % (c["dataset"], c["path"], day(c["from"]), day(c["to"]), c["rows"], day(c["first"]), day(c["last"]),
                    c["ok"], c["failed"], c["lookback"]))
    L.append("")
    L.append("An empty answer for an old window does not prove that nothing was traded then: where the retention "
             "is 'not documented' the exchange may simply not keep older records.")
    L.append("")
    L.append("## Gaps (what could not be fetched and why)")
    L.append("")
    if run.gaps:
        for dataset, a, b, why in run.gaps:
            rng = "%s .. %s" % (day(a), day(b)) if a is not None else "-"
            L.append("- **%s** [%s]: %s" % (dataset, rng, why))
    else:
        L.append("- none reported by the tool")
    L.append("")
    L.append("## Conventions and warnings")
    L.append("")
    L.append("- fills.csv: side = direction of the trade (buy / sell); fee: plus = paid, minus = rebate; position_side "
             "only in hedge mode; order ids are salted hashes (the salt stays on the server).")
    L.append("- funding.csv: amount minus = paid, plus = received. cashflows.csv: only transfers into (+) and out of (-) "
             "the TRADING account; deposits_withdrawals.csv: deposits and withdrawals of the whole exchange account, "
             "amounts only (do not add the two files together: the same money appears in both).")
    L.append("- Not written: addresses, transaction ids, account ids, raw order / trade / position ids, wallet balances "
             "(only the total equity, rounded unless --exact-equity).")
    blanked = int(getattr(run, "blanked", 0))
    L.append("- data fields written empty because they contained the API key, secret or passphrase of this run "
             "(as is, in another letter case, cut, URL-encoded, base64 or hex): %d" % blanked)
    if blanked:
        L.append("- **SECURITY**: an exchange does not send a key back as data. %d field(s) did hold it and were "
                 "blanked before writing. Tell the owner, delete this key on the exchange after the audit, and report "
                 "this line to the cloud session." % blanked)
    for n in run.notes:
        L.append("- " + n)
    L.append("")
    L.append("## Files")
    L.append("")
    for name, rows in written:
        L.append("- `%s`: %s" % (name, ("%d rows" % rows) if rows is not None else "written"))
    L.append("")
    L.append("## Not verified")
    L.append("")
    L.append("- This tool was tested against mocked HTTP only (response shapes from the official docs). The first "
             "real run is the first live test: compare 2-3 rows of fills.csv with the exchange's web page.")
    L.append("- Totals here are the exchange's records as returned, not an audit. deploy/journal_audit.py does the audit.")
    return "\n".join(L) + "\n"


def write_outputs(run, args, guard, session, key_info, key_msgs, clock_note):
    out_dir = os.path.join(STATE_ROOT, "outbox", args.out_name)
    written = []
    SCRUB.blanked = 0                    # fields written empty because they held a credential of this run
    write_csv(out_dir, "fills.csv", FILLS_HEADER, run.fills, written)
    write_csv(out_dir, "funding.csv", FUNDING_HEADER, run.funding, written)
    write_csv(out_dir, "cashflows.csv", CASHFLOW_HEADER, run.cashflows, written)
    write_csv(out_dir, "deposits_withdrawals.csv", DEPWD_HEADER, run.depwd, written)
    write_csv(out_dir, "ledger.csv", LEDGER_HEADER, run.ledger, written)
    write_csv(out_dir, "closed_pnl.csv", CLOSED_HEADER, run.closed, written)
    eq = run.equity
    if eq is not None and not args.exact_equity:
        eq = round_sig(eq, 2)
    snap = OrderedDict([
        ("exchange", run.exchange), ("taken_utc", iso(run.taken)), ("position_mode", run.position_mode),
        ("equity_usd", num(eq) if eq is not None else None),
        ("equity_precision", "exact" if args.exact_equity else "rounded to 2 significant digits"),
        ("equity_note", run.equity_note),
        ("positions_complete", run.snapshot_ok["positions"]), ("open_orders_complete", run.snapshot_ok["open_orders"]),
        ("positions", run.positions), ("open_orders", run.open_orders)])
    snap = SCRUB.clean_tree(snap)
    write_bytes(os.path.join(out_dir, "positions_snapshot.json"), (json.dumps(snap, indent=1) + "\n").encode("utf-8"))
    written.append(("positions_snapshot.json", None))
    ft = OrderedDict([("exchange", run.exchange), ("taken_utc", iso(run.taken))])
    ft.update(run.fee_tier)
    ft.setdefault("maker", None)
    ft.setdefault("taker", None)
    ft["observed_from_fills"] = observed_fee_rates(run.fills)
    ft["note"] = "rates are fractions of the notional per side (0.0005 = 5 bps)"
    ft = SCRUB.clean_tree(ft)
    write_bytes(os.path.join(out_dir, "fee_tier.json"), (json.dumps(ft, indent=1) + "\n").encode("utf-8"))
    written.append(("fee_tier.json", None))
    run.blanked = int(getattr(SCRUB, "blanked", 0))
    report = build_report(run, args, guard, session, key_info, key_msgs, written + [("fetch_report.md", None)], clock_note)
    write_bytes(os.path.join(out_dir, "fetch_report.md"), SCRUB.scrub(report, limit=10 ** 7).encode("utf-8"))
    written.append(("fetch_report.md", None))
    if run.blanked:
        say("WARNING: %d data field(s) of the exchange's answers contained the key or secret of this run and were "
            "written EMPTY (see fetch_report.md). An exchange does not send a key back as data: tell the owner."
            % run.blanked, err=True)
    return out_dir, written


# =====================================================================================================
# Command line
# =====================================================================================================
class _QuietParser(argparse.ArgumentParser):
    """argparse repeats a wrong argument in its error message. If somebody typed a key on the command line
    by mistake, it would be printed (and logged) once more: so arguments are never echoed back."""

    def error(self, message):
        self.print_usage(sys.stderr)
        sys.stderr.write("ERROR: invalid command line (arguments are not repeated here, one of them could be a key). "
                         "See --help. Keys are given only as --env-file PATH --key-var NAME --secret-var NAME.\n")
        raise SystemExit(2)


def build_parser():
    p = _QuietParser(
        prog="zhao_fetch_history.py",
        description="Read-only download of the account's own trading history (Bybit, BingX, Bitunix) for the Zhao audit. "
                    "Only allowlisted HTTP GET requests are possible. NEVER put a key or a secret on the command line: "
                    "the command line is visible to other processes and stays in the shell history.",
        epilog=RECOMMEND)
    p.add_argument("--exchange", required=True, choices=sorted(SPECS))
    p.add_argument("--host", help="official API host to use (default: the first of the exchange's list)")
    g = p.add_argument_group("where the key comes from (names only, never values)")
    g.add_argument("--env-file", metavar="PATH", help="env-style file (NAME=VALUE lines), readable only by you (chmod 600)")
    g.add_argument("--key-var", metavar="NAME", help="NAME of the variable in the env file that holds the API key")
    g.add_argument("--secret-var", metavar="NAME", help="NAME of the variable that holds the API secret")
    g.add_argument("--passphrase-var", metavar="NAME", help="NAME of a passphrase variable (none of the three exchanges "
                                                            "needs one; accepted so that it is scrubbed from all output)")
    g.add_argument("--prompt", action="store_true", help="type the key and the secret at a hidden prompt instead of --env-file")
    m = p.add_argument_group("modes")
    m.add_argument("--dry-run", action="store_true", help="print the exact list of calls and stop: no network, no key")
    m.add_argument("--public-check", action="store_true", help="one public call without a key, through the same guard")
    m.add_argument("--check-key", action="store_true", help="only ask the exchange what this key may do, then stop")
    o = p.add_argument_group("overrides (server prompt, phase 1; runbook, section 11, D10)")
    o.add_argument("--allow-trading-key", action="store_true", help="never on the owner's server (server prompt, phase 1). "
                                                                   "Continue with a key that can trade or transfer")
    o.add_argument("--allow-withdraw-key", action="store_true", help="never on the owner's server (server prompt, phase "
                                                                    "1). Together with --allow-trading-key: continue "
                                                                    "with a key that can withdraw")
    o.add_argument("--allow-unverified-key", action="store_true", help="Bitunix only (no way to check a key's "
                                                                      "permissions there), and only after the owner's "
                                                                      "explicit yes in this session (runbook, section "
                                                                      "11, D10)")
    o.add_argument("--allow-env-proxy", action="store_true", help="only with --public-check: use the proxy of the "
                                                                  "environment. A run with a key never uses a proxy")
    r = p.add_argument_group("what to fetch")
    r.add_argument("--days", type=int, default=DEFAULT_DAYS, help="days back from now (default %d)" % DEFAULT_DAYS)
    r.add_argument("--since", metavar="YYYY-MM-DD", help="start date (UTC) instead of --days")
    r.add_argument("--until", metavar="YYYY-MM-DD", help="end date (UTC, inclusive), default now")
    r.add_argument("--spot", action="store_true", help="also spot executions (Bybit only)")
    r.add_argument("--symbols", metavar="A,B", help="BingX only: extra symbols (as the exchange writes them, e.g. BTC-USDT) "
                                                    "for the per-symbol calls")
    r.add_argument("--exact-equity", action="store_true", help="write the equity exactly instead of 2 significant digits")
    r.add_argument("--bitunix-hedge-side", choices=["auto", "position", "trade"], default="auto",
                   help="meaning of 'side' in Bitunix hedge-mode trades (default: detect from the data)")
    r.add_argument("--out-name", default="zhao", help="folder name below live/state/outbox/ (default zhao)")
    r.add_argument("--max-calls", type=int, default=6000, help="stop after this many requests (default 6000)")
    return p


def parse_range(args):
    end = now_ms()
    if args.until:
        if not re.match(r"^\d{4}-\d{2}-\d{2}$", args.until):
            raise UsageError("--until must be YYYY-MM-DD")
        end = min(end, to_ms(args.until + " 00:00:00") + DAY_MS - 1)
    if args.since:
        if not re.match(r"^\d{4}-\d{2}-\d{2}$", args.since):
            raise UsageError("--since must be YYYY-MM-DD")
        start = to_ms(args.since + " 00:00:00")
    else:
        if not 1 <= args.days <= 730:
            raise UsageError("--days must be between 1 and 730")
        start = end - args.days * DAY_MS + 1
    if start is None or start >= end:
        raise UsageError("the date range is empty")
    if end - start > 730 * DAY_MS:
        raise UsageError("the date range is longer than 730 days")
    return start, end


def measure_clock(session, exchange):
    """Public server-time call. Returns (skew_ms or None, note). skew = local - server."""
    path = SPECS[exchange]["public_check"]
    if exchange == "bitunix":
        return None, "Bitunix documents no server-time endpoint; a clock that is off by more than 60 s gives error 10011"
    t0 = now_ms()
    r = session.get(path)
    t1 = now_ms()
    server = None
    if exchange == "bybit" and isinstance(r, dict):
        server = to_ms(r.get("time")) or to_ms((r.get("result") or {}).get("timeSecond"))
    elif isinstance(r, dict):
        d = r.get("data") if isinstance(r.get("data"), dict) else r
        server = to_ms(d.get("serverTime"))
    if server is None:
        return None, "the server time could not be read"
    skew = (t0 + t1) // 2 - server
    return skew, "local clock minus exchange clock = %d ms" % skew


def run_public_check(args):
    guard = HttpGuard(args.exchange, args.host, max_calls=5)
    session = make_session(args.exchange, None, guard, allow_env_proxy=args.allow_env_proxy)
    path = SPECS[args.exchange]["public_check"]
    params = {"symbols": "BTCUSDT"} if args.exchange == "bitunix" else None
    r = session.get(path, params)
    shape = sorted(str(k)[:20] for k in r.keys())[:8] if isinstance(r, dict) else type(r).__name__
    say("public check OK: GET https://%s%s answered (keys: %s); requests made: %d; no key was used"
        % (guard.host, path, shape, guard.total))
    return 0


def main(argv=None):
    harden_process()
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return _main(args)
    except KeyRefused:
        return 3
    except UsageError as e:
        say("ERROR: %s" % e, err=True)
        return 2
    except GuardViolation as e:
        say("BLOCKED by the read-only guard: %s" % SCRUB.scrub(str(e), 400, True), err=True)
        return 4
    except ApiError as e:
        say("FAILED: %s" % SCRUB.scrub(str(e), 500, False), err=True)
        return 1
    except KeyboardInterrupt:
        say("interrupted", err=True)
        return 130
    except Exception as e:                                   # never a traceback with request data in it
        say("FAILED: unexpected %s: %s" % (type(e).__name__, SCRUB.scrub(str(e), 300, True)), err=True)
        return 1


def _main(args):
    if not re.match(r"^[a-z0-9][a-z0-9_\-]{0,39}$", args.out_name or ""):
        raise UsageError("--out-name: lower-case letters, digits, '-' and '_' only")
    if args.symbols and not all(_SYMBOL_RE.match(x) for x in args.symbols.split(",")):
        raise UsageError("--symbols: a comma-separated list of exchange symbols, e.g. BTC-USDT,ETH-USDT")
    if args.host and args.host not in SPECS[args.exchange]["hosts"]:
        raise UsageError("--host must be one of: %s" % ", ".join(SPECS[args.exchange]["hosts"]))
    host = args.host or SPECS[args.exchange]["hosts"][0]
    if args.dry_run:
        say("DRY RUN for %s. Nothing is sent, no key is read. A real run can make only these calls:" % SPECS[args.exchange]["label"])
        for line in plan_lines(args.exchange, host):
            say("  " + line)
        say("Everything else (any POST / PUT / DELETE, any other path or host) is refused before it reaches the network.")
        say("Output folder of a real run: trading/live/state/outbox/%s/" % args.out_name)
        say(RECOMMEND)
        return 0
    if args.public_check:
        return run_public_check(args)
    if args.allow_env_proxy:
        raise UsageError("--allow-env-proxy is accepted only together with --public-check: a key never goes through a proxy")
    start, end = parse_range(args)

    # ---- the key --------------------------------------------------------------------------------------
    if args.prompt and args.env_file:
        raise UsageError("use either --env-file or --prompt")
    if args.prompt:
        creds, warns = load_creds_from_prompt()
    elif args.env_file:
        if not args.key_var or not args.secret_var:
            raise UsageError("--env-file needs --key-var NAME and --secret-var NAME (the names of the variables)")
        creds, warns = load_creds_from_file(args.env_file, args.key_var, args.secret_var, args.passphrase_var)
    else:
        raise UsageError("no key source: give --env-file PATH --key-var NAME --secret-var NAME, or --prompt. "
                         "(--dry-run and --public-check need no key.) " + RECOMMEND)
    for v in (creds.key, creds.secret, creds.passphrase):
        SCRUB.add(v)
    for w in warns:
        say("WARNING: " + w)

    guard = HttpGuard(args.exchange, host, max_calls=args.max_calls)
    session = make_session(args.exchange, creds, guard)
    say("%s, host %s, read-only guard installed%s" % (SPECS[args.exchange]["label"], host,
                                                     (" on ccxt " + session.version) if session.version != "builtin" else ""))
    clock_note = ""
    try:
        skew, clock_note = measure_clock(session, args.exchange)
        if skew is not None and abs(skew) > 1500:
            session.set_clock_skew(skew)
            clock_note += " (corrected in the signed requests; fix the server clock with NTP)"
    except ApiError as e:
        if e.kind in ("http403", "tls"):
            raise
        clock_note = "the public server-time call failed (%s)" % e.kind

    # ---- permissions first -------------------------------------------------------------------------------
    info = KEY_INFO[args.exchange](session)
    for line in info.lines():
        say(line)
    allowed, msgs = key_policy(info, args)
    for m in msgs:
        say(m)
    if not allowed:
        say("Nothing was downloaded and nothing was written.")
        raise KeyRefused()
    if args.check_key:
        if args.exchange == "bitunix":   # no permission endpoint: at least prove that the key, signature and IP work
            d = session.get("/api/v1/futures/account/position_mode").get("data")
            say("the signed read call was accepted (position mode: %s)"
                % (word((d or {}).get("positionMode")) if isinstance(d, dict) else "unknown"))
        say("--check-key: done, nothing was downloaded. Requests made: %d." % guard.total)
        return 0

    # ---- the download ---------------------------------------------------------------------------------------
    run = Run(args.exchange, start, end, load_salt())
    say("downloading %s .. %s (UTC); this takes a few minutes, the tool pauses between calls" % (day(start), day(end)))
    fetcher = FETCHERS[args.exchange](session, run, args, info)
    try:
        fetcher.fetch()
    except ApiError as e:
        run.gap("run", None, None, e)
    got = sum(len(x) for x in (run.fills, run.closed, run.funding, run.cashflows, run.depwd, run.ledger, run.positions,
                               run.open_orders))
    if run.abort in ("auth", "http403", "tls") and not got:
        # nothing came back at all: do not replace an earlier good export with empty files
        say("FAILED: the exchange refused the key or the connection (%s) and nothing was downloaded. Nothing was "
            "written. First error: %s" % (run.abort, run.gaps[0][3] if run.gaps else "?"), err=True)
        return 1
    out_dir, written = write_outputs(run, args, guard, session, info, msgs, clock_note)
    say("written to %s:" % os.path.relpath(out_dir, os.path.dirname(os.path.dirname(STATE_ROOT))))
    for name, rows in written:
        say("  %-28s %s" % (name, ("%d rows" % rows) if rows is not None else ""))
    say("requests made: %d, blocked by the guard: %d, gaps reported: %d (see fetch_report.md)"
        % (guard.total, guard.blocked, len(run.gaps)))
    if run.abort:
        say("INCOMPLETE: the download was stopped early (%s). The files hold what was fetched until then; "
            "fetch_report.md lists what is missing." % run.abort, err=True)
        return 5
    say("next: python3 deploy/sync_reports.py --scan-only live/state/outbox/%s/fetch_report.md ; "
        "python3 deploy/journal_audit.py live/state/outbox/%s/fills.csv --out-dir live/state/outbox/%s"
        % (args.out_name, args.out_name, args.out_name))
    return 0


if __name__ == "__main__":
    sys.exit(main())
