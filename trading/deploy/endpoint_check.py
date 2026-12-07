#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""endpoint_check.py - which outbound hosts answer from THIS server (phase 0 of the server prompt).

    python3 deploy/endpoint_check.py               # from trading/; works from any directory
    python3 deploy/endpoint_check.py --timeout 10  # seconds per host (1..60, default 15)

One request per host, without any key. For every host one line is printed: the host and either the HTTP
status code or the class name of the error. Nothing else from the network is printed, stored or returned: no
response body, no header, no redirect target, no error text. Redirects are not followed (a 30x is the answer).
The exit code is always 0: this tool reports, it never fails a job. Paste its output into the inventory.

How to read it
    200            reachable
    another number the host answers and refuses or redirects. 403 / 451 from an exchange usually means a
                   geo-block of this server's location. For api.telegram.org any number means "reachable".
                   A 30x only says that the host answers: whether the data behind the redirect can be read
                   shows later in the log of the job that uses it (CBOE: live/state/logs/gex.log).
    a word         no answer at all (URLError, gaierror = name not resolved, Timeout, ConnectionRefusedError,
                   SSLCertVerificationError ...).
Report what you see. Do not try to get around a block (no VPN, no proxy). A blocked REST host does not always
mean that the websocket streams of the same exchange are blocked: after the installation
`.venv/bin/python -m live.whales.monitor --check` tests the streams.

Python standard library only. Python 3.8+. Research tool, not financial advice.
"""
from __future__ import print_function

import json
import os
import sys
import threading

try:
    import urllib.error
    import urllib.request
    from urllib.parse import urlsplit
except ImportError:                                          # pragma: no cover - Python 2
    print("endpoint_check.py needs Python 3.8 or newer")
    sys.exit(0)

VERSION = "1.0"
USER_AGENT = "endpoint-check/1 (python-urllib)"
DEFAULT_TIMEOUT = 15.0

# (what it is, URL, JSON body or None). Exactly one entry per host; every URL is a public, keyless read.
CHECKS = (
    ("BingX REST", "https://open-api.bingx.com/openApi/swap/v2/server/time", None),
    ("Bitunix futures REST", "https://fapi.bitunix.com/api/v1/futures/market/tickers?symbols=BTCUSDT", None),
    # the long/short ratio the crowd paper bot reads: the same host as every other Binance futures call
    ("Binance futures REST", "https://fapi.binance.com/futures/data/globalLongShortAccountRatio"
                             "?symbol=BTCUSDT&period=5m&limit=1", None),
    ("Bybit REST", "https://api.bybit.com/v5/market/time", None),
    ("OKX REST", "https://www.okx.com/api/v5/public/time", None),
    ("Deribit REST", "https://www.deribit.com/api/v2/public/get_time", None),
    ("Hyperliquid info", "https://api.hyperliquid.xyz/info", {"type": "meta"}),
    ("CBOE delayed quotes", "https://cdn.cboe.com/api/global/delayed_quotes/options/IBIT.json", None),
    ("Telegram API", "https://api.telegram.org/", None),
    ("GitHub API", "https://api.github.com/zen", None),
    ("GitHub", "https://github.com/", None),
)

PROXY_VARS = ("HTTPS_PROXY", "https_proxy", "HTTP_PROXY", "http_proxy", "ALL_PROXY", "all_proxy")


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """A redirect is the answer of the host. It is never followed: one request per host, no other host."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _class_name(exc):
    """The class name of the innermost cause. Never the text of an error: it can quote the URL or a header."""
    reason = getattr(exc, "reason", None)
    if isinstance(reason, BaseException):
        exc = reason
    name = type(exc).__name__
    if name in ("timeout", "TimeoutError") or "timed out" in str(exc).lower():
        return "Timeout"
    return name if name.isidentifier() and len(name) <= 40 else "Error"


def check_one(url, body=None, timeout=DEFAULT_TIMEOUT, proxies=None):
    """One request. Returns the HTTP status as text ('200') or an error class name. The body is never read."""
    handlers = [_NoRedirect()]
    if proxies is not None:                                  # {} = direct connection (tests); None = environment
        handlers.append(urllib.request.ProxyHandler(proxies))
    opener = urllib.request.build_opener(*handlers)
    data = json.dumps(body).encode("utf-8") if body is not None else None
    headers = {"User-Agent": USER_AGENT, "Accept": "*/*"}
    if data is not None:
        headers["Content-Type"] = "application/json"
    try:
        req = urllib.request.Request(url, data=data, headers=headers)
        resp = opener.open(req, timeout=timeout)
        try:
            return str(int(resp.getcode()))
        finally:
            resp.close()                                     # closed unread
    except urllib.error.HTTPError as e:                      # the host answered with an error status
        try:
            return str(int(e.code))
        finally:
            try:
                e.close()
            except Exception:
                pass
    except Exception as e:                                   # no answer: only the class name leaves this function
        return _class_name(e)


def check_with_deadline(url, body, timeout, proxies=None):
    """check_one() with a hard limit: a name lookup that hangs is cut off too."""
    box = []
    t = threading.Thread(target=lambda: box.append(check_one(url, body, timeout, proxies)))
    t.daemon = True
    t.start()
    t.join(timeout + 5.0)
    return box[0] if box else "Timeout"


def run(checks=CHECKS, timeout=DEFAULT_TIMEOUT, out=None, proxies=None):
    """Prints the table. Returns [(host, status)]."""
    out = out or sys.stdout
    rows = []
    out.write("%-24s %s\n" % ("host", "status"))
    for _what, url, body in checks:
        try:
            host = urlsplit(url).hostname or "?"
        except ValueError:
            host = "?"
        status = check_with_deadline(url, body, timeout, proxies)
        rows.append((host, status))
        out.write("%-24s %s\n" % (host, status))
        out.flush()
    return rows


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    timeout = DEFAULT_TIMEOUT
    if "-h" in argv or "--help" in argv:
        print(__doc__.strip())
        return 0
    if argv[:1] == ["--timeout"] and len(argv) == 2:
        try:
            timeout = min(60.0, max(1.0, float(argv[1])))
        except ValueError:
            print("endpoint_check: --timeout needs a number of seconds; using %d" % DEFAULT_TIMEOUT)
    elif argv:
        print("endpoint_check: unknown arguments are ignored (usage: endpoint_check.py [--timeout SECONDS])")
    print("endpoint_check %s: one keyless request per host, HTTP status only (python %d.%d)"
          % (VERSION, sys.version_info[0], sys.version_info[1]))
    if any(os.environ.get(v) for v in PROXY_VARS):
        # the value is not printed: a proxy URL can hold a user name and a password
        print("note: a proxy is set in the environment of this shell: the answers describe the way through that "
              "proxy, not a direct connection of this server")
    rows = run(timeout=timeout)
    ok = sum(1 for _h, s in rows if s == "200")
    print("%d of %d hosts answered 200. Other numbers: the host answers but refuses or redirects (403 / 451 = "
          "usually a geo-block). A word: no answer." % (ok, len(rows)))
    return 0


if __name__ == "__main__":
    try:
        main()
    except BaseException as e:                               # this tool reports; it never fails a job
        try:
            print("endpoint_check: stopped early (%s)" % type(e).__name__)
        except Exception:
            pass
    try:
        sys.stdout.flush()
    except Exception:                                        # `... | head`: the reader is gone, still exit 0
        try:
            os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
        except Exception:
            pass
    sys.exit(0)
