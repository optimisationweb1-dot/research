#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Tests of deploy/endpoint_check.py. No network: a small HTTP server on 127.0.0.1 plays the hosts.

    python3 deploy/test_endpoint_check.py        (from trading/, a few seconds; never needs root)
"""
from __future__ import print_function

import importlib.util
import io
import os
import re
import socket
import subprocess
import sys
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import urlsplit

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.path.join(HERE, "endpoint_check.py")
BODY_MARK = "BODY-MARKER-7f3a-must-never-be-printed"
HEADER_MARK = "HEADER-MARKER-91c2-must-never-be-printed"


def load():
    sys.dont_write_bytecode = True
    spec = importlib.util.spec_from_file_location("endpoint_check_under_test", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


EC = load()


class Handler(BaseHTTPRequestHandler):
    seen = []                 # (method, path, body)

    def _answer(self):
        length = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(length) if length else b""
        Handler.seen.append((self.command, self.path, body, dict(self.headers)))
        path = urlsplit(self.path).path
        if path == "/slow":
            time.sleep(4)
        code = {"/ok": 200, "/geo": 451, "/forbidden": 403, "/boom": 500, "/moved": 302, "/slow": 200,
                "/elsewhere": 200, "/post": 200 if self.command == "POST" else 405}.get(path, 404)
        payload = ('{"secret": "%s", "path": "%s"}' % (BODY_MARK, self.path)).encode()
        self.send_response(code, "Status-Text-" + HEADER_MARK)
        self.send_header("X-Account-Id", HEADER_MARK)
        self.send_header("Content-Length", str(len(payload)))
        if code == 302:
            self.send_header("Location", "http://127.0.0.1:%d/elsewhere?token=%s" % (self.server.server_port, HEADER_MARK))
        self.end_headers()
        try:
            self.wfile.write(payload)
        except OSError:
            pass

    do_GET = do_POST = _answer

    def log_message(self, *a):
        pass


class EndpointCheckTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = HTTPServer(("127.0.0.1", 0), Handler)
        cls.port = cls.server.server_port
        cls.thread = threading.Thread(target=cls.server.serve_forever, kwargs={"poll_interval": 0.05})
        cls.thread.daemon = True
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def setUp(self):
        del Handler.seen[:]

    def url(self, path):
        return "http://127.0.0.1:%d%s" % (self.port, path)

    def closed_port(self):
        s = socket.socket()
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
        s.close()
        return port

    def test_status_only_one_request_each_and_nothing_else_is_printed(self):
        checks = (("ok", self.url("/ok?symbol=BTCUSDT"), None), ("geo-block", self.url("/geo"), None),
                  ("forbidden", self.url("/forbidden"), None), ("server error", self.url("/boom"), None),
                  ("redirect", self.url("/moved"), None), ("post", self.url("/post"), {"type": "meta"}),
                  ("nothing listens", "http://127.0.0.1:%d/x" % self.closed_port(), None),
                  ("no such name", "http://no-such-host.invalid/x", None),
                  ("not a url", "http://[broken/x", None))
        out = io.StringIO()
        rows = EC.run(checks, timeout=5, out=out, proxies={})
        text = out.getvalue()
        self.assertEqual([s for _h, s in rows[:6]], ["200", "451", "403", "500", "302", "200"])
        self.assertEqual(rows[6], ("127.0.0.1", "ConnectionRefusedError"))
        self.assertEqual(rows[7][0], "no-such-host.invalid")
        self.assertRegex(rows[7][1], r"^[A-Za-z]+$")                       # gaierror or the like: a class name
        self.assertRegex(rows[8][1], r"^[A-Za-z]+$")
        # one request per check, the redirect was NOT followed, the POST carried the small JSON body
        self.assertEqual([(m, urlsplit(p).path) for m, p, _b, _h in Handler.seen],
                         [("GET", "/ok"), ("GET", "/geo"), ("GET", "/forbidden"), ("GET", "/boom"), ("GET", "/moved"),
                          ("POST", "/post")])
        self.assertEqual(Handler.seen[5][2], b'{"type": "meta"}')
        for _m, _p, _b, headers in Handler.seen:                           # no key, no cookie, a generic client name
            self.assertEqual(sorted(k.lower() for k in headers if k.lower() not in ("content-length", "content-type")),
                             ["accept", "accept-encoding", "connection", "host", "user-agent"])
            self.assertEqual(headers.get("User-Agent"), "endpoint-check/1 (python-urllib)")
        # the output: a header line and one "host status" line per check, nothing from a body or a header
        lines = text.splitlines()
        self.assertEqual(len(lines), 1 + len(checks))
        for line in lines[1:]:
            self.assertRegex(line, r"^[A-Za-z0-9.?\-]+\s+(\d{3}|[A-Za-z]+)$")
        for mark in (BODY_MARK, HEADER_MARK, "elsewhere", "symbol", "token", "Status-Text", "/ok", "http"):
            self.assertNotIn(mark, text)

    def test_a_host_that_does_not_answer_in_time_is_a_timeout(self):
        t0 = time.monotonic()
        out = io.StringIO()
        rows = EC.run((("slow", self.url("/slow"), None),), timeout=1, out=out, proxies={})
        self.assertEqual(rows, [("127.0.0.1", "Timeout")])
        self.assertLess(time.monotonic() - t0, 3.5)

    def test_the_shipped_list_has_one_public_request_per_host(self):
        hosts = [urlsplit(u).hostname for _w, u, _b in EC.CHECKS]
        self.assertEqual(len(hosts), len(set(hosts)), "one request per host")
        self.assertEqual(sorted(hosts), sorted([
            "open-api.bingx.com", "fapi.bitunix.com", "fapi.binance.com", "api.bybit.com", "www.okx.com",
            "www.deribit.com", "api.hyperliquid.xyz", "cdn.cboe.com", "api.telegram.org", "api.github.com",
            "github.com"]))
        for what, url, body in EC.CHECKS:
            parts = urlsplit(url)
            self.assertEqual(parts.scheme, "https", url)
            self.assertNotIn("@", parts.netloc)
            self.assertNotRegex(url.lower(), r"key|secret|token|sign|bot\d")   # nothing that could be a credential
            self.assertNotRegex(parts.path.lower(), r"order|trade/|transfer|withdraw|leverage|margin")
            self.assertTrue(body is None or body == {"type": "meta"})

    def run_script(self, *args, **kw):
        env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "LANG": "C.UTF-8"}
        env.update(kw.get("env", {}))
        p = subprocess.run([sys.executable, SCRIPT] + list(args), env=env, stdin=subprocess.DEVNULL,
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=120, cwd="/")
        return p.returncode, p.stdout.decode("utf-8", "replace"), p.stderr.decode("utf-8", "replace")

    def test_help_and_the_exit_code_is_always_zero(self):
        rc, out, err = self.run_script("--help")
        self.assertEqual((rc, err), (0, ""))
        for word in ("--timeout", "One request per host", "exit code is always 0", "no VPN"):
            self.assertIn(word, out)
        # a real run with every host unreachable (a proxy that refuses at once): still exit 0, one line per host,
        # and the proxy URL with its password is not printed
        dead = "http://user:Pr0xyPassw0rd@127.0.0.1:%d" % self.closed_port()
        rc, out, err = self.run_script("--timeout", "2", env={"HTTPS_PROXY": dead, "https_proxy": dead})
        self.assertEqual(rc, 0, err)
        self.assertEqual(err, "")
        lines = out.splitlines()
        self.assertIn("a proxy is set in the environment", out)
        self.assertNotIn("Pr0xyPassw0rd", out)
        table = lines[lines.index([l for l in lines if l.startswith("host ")][0]) + 1:-1]
        self.assertEqual(len(table), len(EC.CHECKS))
        for line, (_w, url, _b) in zip(table, EC.CHECKS):
            self.assertRegex(line, r"^%s\s+[A-Za-z]+$" % re.escape(urlsplit(url).hostname))
        self.assertIn("0 of %d hosts answered 200" % len(EC.CHECKS), lines[-1])
        rc, out, err = self.run_script("--bogus", "x", env={"HTTPS_PROXY": dead, "https_proxy": dead})
        self.assertEqual(rc, 0)
        self.assertIn("unknown arguments are ignored", out)

    def test_standard_library_only(self):
        with io.open(SCRIPT, encoding="utf-8") as f:
            src = f.read()
        mods = set(re.findall(r"^\s*(?:import|from)\s+([A-Za-z_][A-Za-z0-9_]*)", src, re.M))
        self.assertLessEqual(mods, set(["__future__", "json", "os", "sys", "threading", "urllib"]))
        self.assertNotRegex(src, r"\.read\(")                              # a response body is never read
        compile(src, SCRIPT, "exec")


if __name__ == "__main__":
    unittest.main(verbosity=1)
