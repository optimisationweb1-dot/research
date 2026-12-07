#!/usr/bin/env python3
"""Final check, part 4b: re-attack of the F17 path scrubbing (deploy/sync_reports.py), of the fetcher's L6/L7
changes (deploy/zhao_fetch_history.py, mocked, no network) and of deploy/endpoint_check.py (local servers only).

    python3 deploy_final_check_more.py <trading dir of a SCRATCH clone>

Writes only into a temporary folder and into live/state/outbox/finalcheck_f17/ of that clone (removed at the
end). Run it as an unprivileged user. Prints one line per check (never a planted secret) and a summary.
"""
import base64
import csv
import io
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time

TR = os.path.abspath(sys.argv[1])
CLONE = os.path.dirname(TR)
HOME = os.path.expanduser("~")
sys.path.insert(0, os.path.join(TR, "deploy"))
import sync_reports as sr            # noqa: E402
import endpoint_check as ec          # noqa: E402
import zhao_fetch_history as zf      # noqa: E402

RES = []


def check(name, ok, detail=""):
    RES.append((name, bool(ok), detail))
    print("%-4s %-60s %s" % ("ok" if ok else "FAIL", name, detail))


# ---------------------------------------------------------------- F17 ---------------------------------------
def f17():
    sr.set_path_masks(clone=CLONE, home=HOME)
    cases = {
        "plain path in a sentence": "log at %s/trading/live/state/logs/x.log ok" % CLONE,
        "home path": "key file %s/.zhao_audit.env" % HOME,
        "path in a CSV cell": 'a,b\n1,"%s/trading/x.csv"\n2,%s/y\n' % (CLONE, CLONE),
        "path in JSON": json.dumps({"cwd": CLONE + "/trading", "home": HOME}),
        "JSON with escaped slashes": json.dumps({"cwd": CLONE}).replace("/", "\\/"),
        "file URL": "see file://%s/trading/x" % CLONE,
        "path after '='": "PWD=%s/trading" % CLONE,
        "path in quotes": "'%s'" % CLONE,
        "traceback line": '  File "%s/trading/live/x.py", line 3, in <module>' % CLONE,
        "longer sibling name": "%s-old/trading" % CLONE,
    }
    for name, text in cases.items():
        new, counts = sr.scrub_text(text)
        leaked = (CLONE in new) or (HOME + "/" in new) or new.endswith(HOME)
        if name == "longer sibling name":
            check("F17 %s: not masked inside a longer name" % name, new == text.replace(HOME, "<home>"), new[:70])
            continue
        if name in ("path in a CSV cell",):
            rows = list(csv.reader(io.StringIO(new)))
            check("F17 %s: CSV still parses, 3 rows x 2 cols" % name, len(rows) == 3 and all(len(r) == 2 for r in rows))
        if name == "path in JSON":
            try:
                json.loads(new)
                ok = True
            except ValueError:
                ok = False
            check("F17 %s: JSON still parses" % name, ok)
        check("F17 %s: masked" % name, not leaked,
              "-> %s" % new[:80].replace(CLONE, "<CLONE!>").replace(HOME, "<HOME!>"))


def f17_scan_end_to_end():
    """A known secret written right next to the clone path must still block (the scrub must not hide it)."""
    secrets = os.path.join(tempfile.mkdtemp(prefix="fcmore"), "bot.env")
    k = "Fz77QmXwLpZtHjKnPrVtYbMw"
    with open(secrets, "w") as f:
        f.write("SOME_SETTING=%s\n" % k)
    os.chmod(secrets, 0o600)
    lst = os.path.join(TR, "deploy", "secret_files.local")
    old = open(lst).read() if os.path.exists(lst) else None
    with open(lst, "w") as f:
        f.write(secrets + "\n")
    out = os.path.join(TR, "live", "state", "outbox", "finalcheck_f17")
    os.makedirs(out, exist_ok=True)
    forms = {
        "key glued after the clone path": "%s/%s" % (CLONE, k),
        "key glued before the clone path": "%s%s/trading" % (k, CLONE),
        "key split by the clone path": "%s%s%s" % (k[:12], CLONE, k[12:]),
        "key inside a home path": "%s/%s/x" % (HOME, k),
    }
    try:
        for name, text in forms.items():
            p = os.path.join(out, "f17.md")
            with open(p, "w") as f:
                f.write("Note: %s end\n" % text)
            r = subprocess.run([sys.executable, os.path.join(TR, "deploy", "sync_reports.py"), "--scan-only", p],
                               cwd=TR, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, universal_newlines=True)
            printed_key = k in r.stdout or k[:12] in r.stdout or k[12:] in r.stdout
            expect = 3 if name != "key split by the clone path" else None
            if expect is None:      # split with text between: a documented blind spot; report what happens
                check("F17 scan: %s (documented blind spot, info)" % name, True, "rc=%d" % r.returncode)
            else:
                check("F17 scan: %s -> blocked" % name, r.returncode == expect, "rc=%d" % r.returncode)
            check("F17 scan: %s -> output never shows the key" % name, not printed_key)
    finally:
        shutil.rmtree(out, ignore_errors=True)
        if old is None:
            os.remove(lst)
        else:
            with open(lst, "w") as f:
                f.write(old)


# ---------------------------------------------------------------- fetcher L6/L7 -----------------------------
def fetcher():
    s = zf.Scrubber()
    KEY, SEC = "Ab12Cd34Ef56Gh78Ij90Kl12", "zz98YY76xx54WW32vv10UU98tt76"
    s.add(KEY)
    s.add(SEC)
    probes = {
        "exact": (KEY, True), "upper": (KEY.upper(), True), "inside text": ("id=" + KEY + ";x", True),
        "12 in a row": ("x" + KEY[5:17] + "y", True), "url-encoded": ("a%3D" + KEY, True),
        "base64 of the key": (base64.b64encode(KEY.encode()).decode(), True),
        "hex": (KEY.encode().hex(), True),
        "base64 of the key at offset 1 (not aligned)": (base64.b64encode(("x" + KEY).encode()).decode(), None),
        "reversed": (KEY[::-1], None),
        "key with dashes every 4": ("-".join(KEY[i:i + 4] for i in range(0, len(KEY), 4)), None),
        "ordinary symbol": ("BTCUSDT", False), "ordinary number": ("123456789012", False),
    }
    for name, (field, want) in probes.items():
        got = s.holds_secret(field)
        if want is None:
            check("L6 holds_secret(%s) [info: %s]" % (name, "caught" if got else "NOT caught"), True)
        else:
            check("L6 holds_secret(%s) == %s" % (name, want), got == want)
    tree = s.clean_tree({"a": [KEY, {"b": "ok", KEY: 1}], "c": "BTCUSDT"})
    flat = json.dumps(tree)
    check("L6 clean_tree removes value and mapping name", KEY not in flat and "BTCUSDT" in flat, flat[:80])

    # L7: a group-readable env file is refused BEFORE it is opened: a FIFO would block any open()
    d = tempfile.mkdtemp(prefix="fcmore")
    fifo = os.path.join(d, "audit.env")
    os.mkfifo(fifo, 0o644)
    os.chmod(fifo, 0o644)
    t0 = time.time()
    r = subprocess.run([sys.executable, os.path.join(TR, "deploy", "zhao_fetch_history.py"), "--exchange", "bitunix",
                        "--env-file", fifo, "--key-var", "K", "--secret-var", "S", "--check-key"],
                       cwd=TR, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, universal_newlines=True, timeout=20)
    check("L7 env file mode 644 (a FIFO) -> exit 2 without opening it", r.returncode == 2 and time.time() - t0 < 15,
          "rc=%d %.1fs chmod-hint=%s" % (r.returncode, time.time() - t0, "chmod 600" in r.stdout))
    os.chmod(fifo, 0o600)
    # the same FIFO with mode 600 WOULD be opened (and block): proves the refusal above came before open()
    try:
        r = subprocess.run([sys.executable, os.path.join(TR, "deploy", "zhao_fetch_history.py"), "--exchange",
                            "bitunix", "--env-file", fifo, "--key-var", "K", "--secret-var", "S", "--check-key"],
                           cwd=TR, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, universal_newlines=True, timeout=4)
        check("L7 control: mode 600 FIFO is opened (blocks)", False, "rc=%d" % r.returncode)
    except subprocess.TimeoutExpired:
        check("L7 control: mode 600 FIFO is opened (blocks until timeout)", True)
    shutil.rmtree(d, ignore_errors=True)
    # malformed URL -> GuardViolation: covered by the suite (GuardPolicyTest), not repeated here


# ---------------------------------------------------------------- endpoint_check ----------------------------
MARK = "BODYMARKERq7Zx9"


def serve(handler_fn):
    srv = socket.socket()
    srv.bind(("127.0.0.1", 0))
    srv.listen(5)
    port = srv.getsockname()[1]

    def loop():
        while True:
            try:
                c, _ = srv.accept()
            except OSError:
                return
            threading.Thread(target=handler_fn, args=(c,), daemon=True).start()
    threading.Thread(target=loop, daemon=True).start()
    return srv, port


def h_redirect_file(c):
    c.recv(4096)
    c.sendall(("HTTP/1.1 302 Found %s\r\nLocation: file:///etc/passwd\r\nX-Leak: %s\r\nContent-Length: %d\r\n\r\n%s"
               % (MARK, MARK, len(MARK), MARK)).encode())
    c.close()


def h_body(c):
    c.recv(4096)
    body = ("secret %s " % MARK) * 50
    c.sendall(("HTTP/1.1 200 OK %s\r\nContent-Length: %d\r\n\r\n%s" % (MARK, len(body), body)).encode())
    c.close()


def h_trickle(c):
    c.recv(4096)
    try:
        for ch in "HTTP/1.1 200 OK\r\nX-A: " + "a" * 200:
            c.sendall(ch.encode())
            time.sleep(0.5)
    except OSError:
        pass


def h_silent(c):
    c.recv(4096)
    time.sleep(60)


def h_error_text(c):
    c.recv(4096)
    c.sendall(("garbage %s\r\n\r\n" % MARK).encode())
    c.close()


def endpoint():
    for name, fn, want in (("redirect to file:///etc/passwd", h_redirect_file, "302"), ("body with marker", h_body, "200"),
                           ("header trickle (0.5 s per byte)", h_trickle, "Timeout"),
                           ("silent server", h_silent, "Timeout"), ("garbage status line", h_error_text, None)):
        srv, port = serve(fn)
        out = io.StringIO()
        t0 = time.time()
        rows = ec.run(checks=(("t", "http://127.0.0.1:%d/x" % port, None),), timeout=2, out=out, proxies={})
        dt = time.time() - t0
        text = out.getvalue()
        status = rows[0][1]
        okv = (status == want) if want else (status.isidentifier())
        check("endpoint %s -> %s" % (name, status), okv and MARK not in text and "passwd" not in text and dt < 2 + 5.5,
              "%.1fs" % dt)
        srv.close()
    # the CLI itself: unknown arguments ignored, no URL argument possible
    r = subprocess.run([sys.executable, os.path.join(TR, "deploy", "endpoint_check.py"), "--timeout", "1", "file:///etc/passwd"],
                       cwd=TR, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, universal_newlines=True, timeout=200,
                       env={"PATH": "/usr/bin:/bin", "HOME": HOME, "HTTPS_PROXY": "http://user:pw%s@127.0.0.1:9" % MARK})
    check("endpoint CLI: extra argument ignored, proxy credentials never printed, exit 0",
          r.returncode == 0 and MARK not in r.stdout and "root:" not in r.stdout, "rc=%d" % r.returncode)


if __name__ == "__main__":
    f17()
    f17_scan_end_to_end()
    fetcher()
    endpoint()
    bad = [n for n, ok, _ in RES if not ok]
    print("\nSUMMARY: %d checks, %d failed%s" % (len(RES), len(bad), "".join("\n  FAILED " + b for b in bad)))
