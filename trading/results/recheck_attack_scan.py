#!/usr/bin/env python3
"""recheck_attack, part 2: the REPORT PATH. Secret shapes the old bot's server may hold (B5 / N9 re-attack) and the
path masks (N8 re-attack), against deploy/sync_reports.py of a SCRATCH clone.

    python3 recheck_attack_scan.py <trading dir of a SCRATCH clone> [--only secrets|paths]

It OVERWRITES deploy/secret_files.local of that clone: never point it at a real installation. Run it as an
unprivileged user. It never prints a planted value, only case ids and exit codes.

Secrets: for every shape a fake value is planted in a secret file, the file is listed in deploy/secret_files.local,
and the value is written in a NEUTRAL sentence (no key/secret/password word near it, so only the exact-value
knowledge of the scan decides) into an outgoing file; `sync_reports.py --scan-only` must answer exit 3 for the raw
value and for its base64. Then a sentence that only uses the setting NAMES must pass (exit 0).
Paths: sync_reports.set_path_masks(clone=/home/trader/research-trading, home=/home/trader) and scrub_text() on
spellings of those paths; the result must contain neither the user name nor the path.
"""
import base64
import importlib.util
import os
import shutil
import subprocess
import sys
import tempfile

if os.geteuid() == 0:
    sys.exit("refusing to run as root (run as the unprivileged sandbox user)")

TR = os.path.abspath(sys.argv[1])
ONLY = sys.argv[sys.argv.index("--only") + 1] if "--only" in sys.argv else ""
SYNC = os.path.join(TR, "deploy", "sync_reports.py")
LIST = os.path.join(TR, "deploy", "secret_files.local")
WORK = tempfile.mkdtemp(prefix="recheckscan")
RES = []

# fake values shaped like the real ones (none is real)
BYBIT_KEY = "qR7tXw2LmZ9pKc4VbN"                         # 18 characters, like a Bybit API key
BYBIT_SEC = "Hc8Wq2Lp5Zt9Xm3Rv7Nb1Kd6Fg4Js0Ya8Ue2T"     # 38
OKX_PASS = "Zhao2026trd!"                                 # 12, chosen by a person
HUMAN_PW = "Tr4deZhao!26"                                  # 12, chosen by a person
LONG_HUMAN = "MyZhaoPassphrase2026"                        # 20, words + year
TG = "7123456789:AAHq3Lk9Zt8Xw2Pm5Rv7Nb1Kd6Fg4Js0Ya8"


def scan(text):
    d = tempfile.mkdtemp(dir=WORK)
    p = os.path.join(d, "note.md")
    with open(p, "w", encoding="utf-8") as f:
        f.write(text)
    r = subprocess.run([sys.executable, SYNC, "--scan-only", p], stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                       universal_newlines=True, cwd=TR)
    return r.returncode


def plant(fname, content):
    d = tempfile.mkdtemp(dir=WORK)
    p = os.path.join(d, fname)
    with open(p, "w", encoding="utf-8") as f:
        f.write(content)
    os.chmod(p, 0o600)
    with open(LIST, "w") as f:
        f.write(p + "\n")


NEUTRAL = "The value seen on the screen was {} and nothing else was noted.\n"


def case(cid, fname, content, values, names_sentence=None, note=""):
    plant(fname, content)
    for i, v in enumerate(values):
        raw = scan(NEUTRAL.format(v))
        b64 = scan(NEUTRAL.format(base64.b64encode(v.encode()).decode()))
        verdict = "BLOCKED" if raw == 3 and b64 == 3 else ("raw-only" if raw == 3 else "PASSES")
        RES.append((cid, "value%d" % i, verdict == "BLOCKED", verdict, note))
        print("%-4s value%d len=%-2d raw=%d base64=%d -> %-8s %s" % (cid, i, len(v), raw, b64, verdict,
                                                                     "" if verdict == "BLOCKED" else "<== " + note))
    if names_sentence:
        rc = scan(names_sentence)
        RES.append((cid, "names", rc == 0, "false alarm" if rc else "ok", note))
        print("%-4s names  rc=%d %s" % (cid, rc, "" if rc == 0 else "<== FALSE ALARM"))


def secrets():
    case("s01", "netrc", "machine api.bybit.com login %s password %s\n" % (BYBIT_KEY, HUMAN_PW), [BYBIT_KEY, HUMAN_PW],
         "The netrc file has a machine line with login and password fields.\n", ".netrc, one line")
    case("s02", "netrc2", "machine api.okx.com\n  login zhaobot\n  password %s\n" % HUMAN_PW, [HUMAN_PW], None,
         ".netrc, one field per line")
    case("s03", "bot.conf", "api_key %s\napi_secret %s\npassphrase %s\n" % (BYBIT_KEY, BYBIT_SEC, OKX_PASS),
         [BYBIT_KEY, BYBIT_SEC, OKX_PASS], "The conf file sets api_key, api_secret and passphrase.\n",
         "space-separated 'name value' config")
    case("s04", "bot.xml", "<config>\n  <apiKey>%s</apiKey>\n  <secret>%s</secret>\n  <passphrase>%s</passphrase>\n"
         "</config>\n" % (BYBIT_KEY, BYBIT_SEC, OKX_PASS), [BYBIT_KEY, BYBIT_SEC, OKX_PASS],
         "The XML file has apiKey, secret and passphrase elements.\n", "XML elements")
    case("s05", "bot.yaml", "okx:\n  passphrase: |\n    %s\n  secret: >-\n    %s\n" % (LONG_HUMAN, BYBIT_SEC),
         [LONG_HUMAN, BYBIT_SEC], None, "YAML block scalar (value on the next line)")
    case("s06", "bot2.yaml", "okx:\n  passphrase:\n    \"%s\"\n" % OKX_PASS, [OKX_PASS], None,
         "YAML value on the next line, quoted")
    case("s07", "pgpass", "db.internal:5432:zhao:zhaobot:%s\n" % HUMAN_PW, [HUMAN_PW], None, ".pgpass line")
    case("s08", "settings.py", "import os\nos.environ.setdefault(\"OKX_PASSPHRASE\", \"%s\")\n" % OKX_PASS, [OKX_PASS],
         None, "os.environ.setdefault(NAME, value) in Python")
    case("s09", "cfg.jsonc", "{\n  // okx account\n  \"passphrase\": \"%s\",\n  \"apiKey\": \"%s\"\n}\n" % (OKX_PASS, BYBIT_KEY),
         [OKX_PASS, BYBIT_KEY], None, "JSON with comments (not valid JSON)")
    case("s10", "run.sh", "docker run -d -e OKX_PASSPHRASE=%s -e BYBIT_API_KEY=%s zhao:latest\n" % (OKX_PASS, BYBIT_KEY),
         [OKX_PASS, BYBIT_KEY], None, "docker run -e NAME=value")
    case("s11", "zhao.service", "[Service]\nExecStart=/usr/bin/python3 bot.py -k %s -p %s\n" % (BYBIT_KEY, OKX_PASS),
         [BYBIT_KEY, OKX_PASS], None, "short options -k / -p on ExecStart")
    case("s12", "hist.sh", "curl -u zhaobot:%s https://api.example.org/x\ncurl --user zhaobot:%s https://x.org\n" % (HUMAN_PW, HUMAN_PW),
         [HUMAN_PW], None, "curl -u user:password")
    case("s13", "headers.sh", "curl -H 'X-BAPI-API-KEY: %s' -H 'OK-ACCESS-PASSPHRASE: %s' https://x\n" % (BYBIT_KEY, OKX_PASS),
         [BYBIT_KEY, OKX_PASS], None, "exchange header names")
    case("s14", "typed.py", "PASSPHRASE: str = \"%s\"\nAPI_KEY: Final = '%s'\n" % (OKX_PASS, BYBIT_KEY), [OKX_PASS, BYBIT_KEY],
         None, "Python annotated assignment")
    case("s15", "spaced.env", "PASSWORD = %s\nOKX_PASSPHRASE = %s\n" % (HUMAN_PW, OKX_PASS), [HUMAN_PW, OKX_PASS],
         "PASSWORD and OKX_PASSPHRASE are set in spaced.env.\n", "spaced NAME = value (N10 path) under credential names")
    case("s16", "app.properties", "okx.passphrase=%s\nbybit.api.secret=%s\n" % (OKX_PASS, BYBIT_SEC), [OKX_PASS, BYBIT_SEC],
         None, "Java properties")
    case("s17", "keys.py", "KEYS = [\"%s\", \"%s\"]\nclient = Client(\"%s\", \"%s\")\n" % (BYBIT_KEY, BYBIT_SEC, BYBIT_KEY, OKX_PASS),
         [BYBIT_KEY, BYBIT_SEC, OKX_PASS], None, "list literal; positional call arguments (12-char 2nd arg)")
    case("s18", "tg.env", "TELEGRAM=%s\nCHAT=-1001234567890\n" % TG, [TG], "TELEGRAM and CHAT are set.\n",
         "Telegram token under an ordinary name")
    case("s19", "ws.toml", "[exchange.okx]\npassphrase = \"%s\"\n[exchange.bybit]\nkey = \"%s\"\n" % (OKX_PASS, BYBIT_KEY),
         [OKX_PASS, BYBIT_KEY], None, "TOML tables")
    case("s20", "crlf.env", "BYBIT_API_KEY=%s\r\nOKX_PASSPHRASE='%s'\r\n" % (BYBIT_KEY, OKX_PASS), [BYBIT_KEY, OKX_PASS],
         None, "CRLF line ends")
    case("s21", "compose.yml", "services:\n  bot:\n    environment:\n      OKX_PASSPHRASE: \"%s\"\n      - BYBIT_SECRET=%s\n"
         % (OKX_PASS, BYBIT_SEC), [OKX_PASS, BYBIT_SEC], None, "compose mapping and list forms")
    case("s22", "cont.sh", "export OKX_PASSPHRASE=\\\n%s\n" % OKX_PASS, [OKX_PASS], None, "value after a line continuation")
    case("s23", "bot.ini", "[okx]\npassword : %s\n" % HUMAN_PW, [HUMAN_PW], None, "INI 'name : value'")
    case("s24", "dsn.env", "DATABASE=postgres://zhaobot:%s@db.internal:5432/zhao\n" % HUMAN_PW, [HUMAN_PW], None,
         "password inside a URL under an ordinary name")


def paths():
    spec = importlib.util.spec_from_file_location("sr_under_test", SYNC)
    sr = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(sr)
    clone, home = "/home/trader/research-trading", "/home/trader"
    sr.set_path_masks(clone=clone, home=home)
    cases = [
        ("p01", "plain", "see /home/trader/research-trading/trading/live/state/x.log"),
        ("p02", "file:// URL", "file:///home/trader/research-trading/x"),
        ("p03", "file:/ (one slash)", "file:/home/trader/research-trading/x"),
        ("p04", "FILE:/// upper case", "FILE:///home/trader/research-trading/x"),
        ("p05", "double slashes", "//home//trader/research-trading/x"),
        ("p06", "dot segment", "/home/./trader/research-trading/x"),
        ("p07", "dot-dot segment", "/home/trader/../trader/research-trading/x"),
        ("p08", "JSON \\/", "{\"p\": \"\\/home\\/trader\\/research-trading\\/x\"}"),
        ("p09", "JSON \\u002f", "{\"p\": \"\\u002fhome\\u002ftrader\\u002fresearch-trading\"}"),
        ("p10", "URL-encoded %2F", "q=%2Fhome%2Ftrader%2Fresearch-trading"),
        ("p11", "URL-encoded mixed case", "q=%2fhome%2Ftrader%2fresearch-trading"),
        ("p12", "double URL-encoded", "q=%252Fhome%252Ftrader"),
        ("p13", "HTML entity", "&#47;home&#47;trader&#47;research-trading"),
        ("p14", "PATH list", "PATH=/home/trader/.local/bin:/usr/bin"),
        ("p15", "in a traceback", "  File \"/home/trader/research-trading/trading/deploy/tick.py\", line 3"),
        ("p16", "user name alone (id)", "uid=1001(trader) gid=1001(trader)"),
        ("p17", "user name alone (ls -l)", "-rw------- 1 trader trader 120 Dec  7 10:00 .env"),
        ("p18", "crontab spool path", "/var/spool/cron/crontabs/trader"),
        ("p19", "base64 of the path", base64.b64encode(b"/home/trader/research-trading").decode()),
        ("p20", "sibling must stay", "/home/trader2/x and /home/trader-old/x"),
    ]
    for cid, what, text in cases:
        new, counts = sr.scrub_text(text)
        if cid == "p20":
            ok = new == text
        else:
            ok = "trader" not in new
        RES.append((cid, what, ok, new[:70], "path mask"))
        print("%-4s %-26s %s  -> %r" % (cid, what, "ok  " if ok else "LEAK", new[:80]))


def main():
    if ONLY in ("", "secrets"):
        secrets()
    if ONLY in ("", "paths"):
        paths()
    bad = [r for r in RES if not r[2]]
    print("\nSUMMARY: %d checks, %d not as expected" % (len(RES), len(bad)))
    for r in bad:
        print("  %-4s %-8s %s (%s)" % (r[0], r[1], r[3], r[4]))
    try:
        os.remove(LIST)
    except OSError:
        pass
    shutil.rmtree(WORK, ignore_errors=True)


if __name__ == "__main__":
    main()
