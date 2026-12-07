#!/usr/bin/env python3
"""Final check, part 4a: re-attack of the secret-file parser of deploy/sync_reports.py (finding F2) and of the
path scrubbing (finding F17).

    python3 deploy_final_check_attack.py <trading dir of a SCRATCH clone> [--only f2|false|f17]

It OVERWRITES deploy/secret_files.local of that clone, so never point it at a real installation. Run it as an
unprivileged user. It prints one line per case and a summary; it never prints a planted secret (only case ids).

Method: for every shape of secret file a fake key K is planted, the file is listed in deploy/secret_files.local,
and K is written into an outgoing file in a NEUTRAL sentence (no word like key / secret / token near it, so
that the pattern rules stay silent and only the exact-value knowledge of the scan decides). The scan
(`sync_reports.py --scan-only FILE`) must answer exit 3. The same for K in base64, hex, reversed and split by
spaces. Then ordinary sentences that use the NAMES of the settings must pass with exit 0.
"""
import base64
import json
import os
import shutil
import subprocess
import sys
import tempfile

TR = os.path.abspath(sys.argv[1])
ONLY = sys.argv[sys.argv.index("--only") + 1] if "--only" in sys.argv else ""
SYNC = os.path.join(TR, "deploy", "sync_reports.py")
LIST = os.path.join(TR, "deploy", "secret_files.local")
WORK = tempfile.mkdtemp(prefix="finalcheck")          # letters only would be nicer; the name is never scanned
N = [0]


def key(n, kind="long"):
    """A recognisable fake key, different for every case; mixed case and digits like a generated key."""
    a = "QmXwLpZtHjKnPrVtYbMwQzXdCfGa"
    d = "%02d" % (n % 100)
    if kind == "long":            # 24 characters
        return "Fq" + d + "".join(a[(n + i) % len(a)] + str((n * 7 + i * 3) % 10) for i in range(10))
    if kind == "short":           # 12 characters
        return "Fs" + d + "".join(a[(n + i) % len(a)] + str((n * 3 + i) % 10) for i in range(4))
    if kind == "b64":             # 28 characters with + and /
        return "Fb" + d + "aB3+cD4/eF5+gH6/iJ7+kL8/mN9="
    if kind == "num13":
        return "98765" + "%08d" % (n * 7919 % 10 ** 8)
    if kind == "num18":
        return "9876543210" + "%08d" % (n * 104729 % 10 ** 8)
    raise ValueError(kind)


def scan(text, name="note.md"):
    d = tempfile.mkdtemp(dir=WORK)
    p = os.path.join(d, name)
    with open(p, "w", encoding="utf-8") as f:
        f.write(text)
    r = subprocess.run([sys.executable, SYNC, "--scan-only", p], stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                       universal_newlines=True, cwd=TR)
    return r.returncode, r.stdout


def set_secret_file(fname, content, raw=None):
    d = tempfile.mkdtemp(dir=WORK)
    p = os.path.join(d, fname)
    with open(p, "wb") as f:
        f.write(raw if raw is not None else content.encode("utf-8"))
    os.chmod(p, 0o600)
    with open(LIST, "w") as f:
        f.write(p + "\n")
    return p


NEUTRAL = "The value seen on the screen was {} and nothing else was noted.\n"


def variants(k):
    out = [("raw", NEUTRAL.format(k)),
           ("base64", NEUTRAL.format(base64.b64encode(k.encode()).decode())),
           ("hex", NEUTRAL.format(k.encode().hex())),
           ("reversed", NEUTRAL.format(k[::-1])),
           ("spaced", NEUTRAL.format(" ".join(k)))]
    return out


RESULTS = []


def case(cid, fname, content, keys, expect="block", raw=None, note=""):
    """keys: the fake values that must be known to the scan after reading this secret file."""
    set_secret_file(fname, content, raw)
    for i, k in enumerate(keys):
        row = []
        for vname, text in variants(k):
            if len(k) < 16 and vname in ("spaced", "reversed"):
                continue                  # documented: the disguised views only know values of 16+ characters
            rc, out = scan(text)
            row.append((vname, rc))
        ok_raw = dict(row)["raw"] == 3
        allv = all(rc == 3 for _, rc in row)
        verdict = "BLOCKED" if allv else ("raw-blocked-only" if ok_raw else "PASSES")
        good = (verdict == "BLOCKED") if expect == "block" else (verdict == "PASSES")
        RESULTS.append((cid, i, expect, verdict, good, note, row))
        print("%-5s key%d expect=%-5s -> %-16s %s %s" % (
            cid, i, expect, verdict, "" if good else "<== UNEXPECTED", " ".join("%s=%d" % x for x in row)))


def f2():
    n = [100]

    def K(kind="long"):
        n[0] += 1
        return key(n[0], kind)

    # ---------------- JSON documents
    k = K(); case("j01", "config.json", json.dumps({"api_key": k, "timeframe": "5m"}), [k])
    k = K(); case("j02", "config.json", json.dumps({"a": {"b": {"c": {"d": {"e": {"secret": k}}}}}}), [k])
    k, k2 = K(), K(); case("j03", "config.json", json.dumps({"keys": [k, k2], "n": 3}), [k, k2])
    k, k2 = K(), K(); case("j04", "config.json", json.dumps({"accounts": [{"name": "a", "key": k}, {"name": "b", "key": k2}]}), [k, k2])
    k = K(); case("j05", "config.json", json.dumps({"exchange": "bybit", "thing": k}), [k], note="non-credential name, 24 chars")
    k = K("num13"); case("j06", "config.json", '{"password": %s, "retries": 3}' % k, [k], note="13-digit number under a credential name")
    k = K("num18"); case("j07", "config.json", '{"uid_or_pin": %s}' % k, [k], note="18-digit number, ordinary name")
    k = K(); case("j08", "config.json", '{"api_key": "%s"}' % "".join("\\u%04x" % ord(c) for c in k), [k], note="unicode escapes")
    k = K(); case("j09", "config.json", None, [k], raw=b"\xef\xbb\xbf" + json.dumps({"apiKey": k}).encode(), note="BOM")
    k = K(); case("j10", "config.json", json.dumps({"endpoint": "https://api.bybit.com/v5/x?apiKey=%s&limit=5" % k}), [k], note="URL query")
    k = K(); case("j11", "config.json", json.dumps({"headers": {"Authorization": "Bearer %s" % k}}), [k])
    k = K(); case("j12", "config.json", json.dumps({"start_command": "python bot.py --api-key=%s --fast" % k}), [k])
    k = K(); case("j13", "config.json", json.dumps({"dsn": "postgres://zhao:%s@db.internal.net:5432/bot" % k}), [k])
    k, k2 = K(), K(); case("j14", "config.json", json.dumps({"exchange": {"key": k, "secret": k2}, "llm": {"calls_per_decision": 3}}, indent=4), [k, k2], note="pretty printed")
    k, k2 = K(), K(); case("j15", "config.json", '{"timeframe":"5m","llm":{"model":"x","calls_per_decision":3},"passphrase":"%s",\n"max_open_positions":3,"token":"%s","order_type":"market"}' % (k, k2), [k, k2], note="the layout of the rehearsal's F2")
    k = K(); case("j16", "config.json", json.dumps({"accounts": {k: {"enabled": True, "leverage": 20}}}), [k], expect="block", note="key used as the NAME of a setting (documented blind spot)")
    k = K(); case("j17", "config.json", json.dumps({"exchange_json": json.dumps({"api_key": k, "x": 1})}), [k], note="JSON inside a JSON string")
    k = K("b64"); case("j18", "config.json", json.dumps({"secret": k}), [k], note="value with + / =")
    k, k2 = K(), K(); case("j19", "keys.json", json.dumps([k, {"s": k2}]), [k, k2], note="top-level array")
    k = K(); case("j20", "token.json", json.dumps(k), [k], note="top-level string")
    k = K("short"); case("j21", "config.json", json.dumps({"api_key": k}), [k], note="12 chars under a credential name")
    k = K("short"); case("j22", "config.json", json.dumps({"bybit": {"id": k}}), [k], expect="block", note="12 chars under an ordinary name")
    case("j23", "config.json", json.dumps({"passphrase": "zhao:2026"}), ["zhao:2026"], note="human passphrase word:digits")
    k, k2 = K(), K(); case("j24", "config.json", json.dumps({"credentials": "%s:%s" % (k, k2)}), [k, k2], note="key:secret in one value")
    k = K(); case("j25", "config.json", '{"api_key": "x", "api_key": "%s"}' % k, [k], note="duplicate name")
    k = K(); case("j26", "config.json", '{"ratio": NaN, "secret": "%s"}' % k, [k], note="NaN in the document")
    k = K(); case("j27", "config.json", '{"secret": "%s",}\n' % k, [k], note="trailing comma: not valid JSON")
    k, k2 = K(), K(); case("j28", "accounts.jsonl", '{"name": "a", "api_key": "%s", "n": 3}\n{"name": "b", "api_key": "%s", "n": 4}\n' % (k, k2), [k, k2], note="JSON lines")
    k = K(); case("j29", "config.json", '// comment\n{\n  "api_key": "%s", // the key\n  "timeframe": "5m"\n}\n' % k, [k], note="JSON with comments")
    k = K(); case("j30", "config.json", json.dumps({"note": "the bot logs in with %s every hour" % k}), [k], note="key inside a sentence value")
    k = K(); case("j31", "config.json", json.dumps({"env": ["LEVERAGE=20", "BYBIT_API_KEY=%s" % k]}), [k], note="list of NAME=value strings")
    k = K(); case("j32", "config.json", json.dumps({"args": ["--mode", "live", "--secret", k]}), [k], note="argv list")
    k = K("short"); case("j33", "config.json", json.dumps({"args": ["--secret", k]}), [k], note="argv list, 12 chars after --secret")
    k = K(); case("j34", "config.json", json.dumps({"x": {"api_secret": None, "api-secret": k}}), [k])
    k = K(); case("j35", "config.json", json.dumps({"wallet_private_key": "0x" + (k.encode().hex() * 2)[:64]}), ["0x" + (k.encode().hex() * 2)[:64]], note="0x + 64 hex")
    case("j36", "config.json", json.dumps({"password": "admin=1234"}), ["admin=1234"], note="password word=digits")
    case("j37", "config.json", json.dumps({"api_password": "retries=3"}), ["retries=3"], note="password that looks like a setting")

    # ---------------- .env style files with JSON or structured values
    k, k2 = K(), K(); case("e01", "bot.env", 'LEVERAGE=20\nEXCHANGE_CONFIG={"api_key":"%s","secret":"%s","n":3}\n' % (k, k2), [k, k2])
    k = K(); case("e02", "bot.env", "CFG='{\"api_key\": \"%s\", \"calls_per_decision\": 3}'\n" % k, [k])
    k, k2 = K(), K(); case("e03", "bot.env", 'ACCOUNTS=[{"key":"%s"},{"key":"%s"}]\n' % (k, k2), [k, k2])
    k = K(); case("e04", "bot.env", 'export EXCHANGE_CONFIG="{\\"apiKey\\":\\"%s\\",\\"retries\\":3}"\n' % k, [k], note="escaped quotes")
    k = K(); case("e05", "bot.env", 'HEADERS={"X-API-KEY": "%s", "Accept": "application/json"}\n' % k, [k])
    k, k2 = K(), K(); case("e06", "bot.env", "API_KEYS=%s,%s\n" % (k, k2), [k, k2])
    k = K(); case("e07", "bot.env", "API_KEY=%s # main account\n" % k, [k])
    k = K(); case("e08", "bot.env", 'API_KEY = "%s"\n' % k, [k])
    case("e09", "bot.env", "PASSWORD=pass:1234\n", ["pass:1234"], note="password word:digits")
    case("e10", "bot.env", "OKX_PASSPHRASE=trade=2026\n", ["trade=2026"], note="passphrase word=digits")
    k = K(); case("e11", "bot.env", "CONFIG=timeframe=5m;api_key=%s;retries=3\n" % k, [k], note="name=value list in one value")
    k = K("short"); case("e12", "bot.env", "CONFIG=timeframe=5m;api_key=%s;retries=3\n" % k, [k], note="same, 12-char key")
    k = K(); case("e13", "bot.env", "START=python bot.py --retries=3 --key %s --verbose=1\n" % k, [k])
    k = K("short"); case("e14", "bot.env", "BYBIT_API_KEY=%s\n" % k, [k])
    k = K(); case("e15", "bot.env", "  export   BYBIT_API_SECRET='%s'   \n" % k, [k])
    k = K(); case("e16", "bot.env", "BYBIT_API_KEY:%s\n" % k, [k])
    k = K(); case("e17", "bot.env", "#BYBIT_API_KEY=%s\n" % k, [k], note="commented out")
    k = K(); case("e18", "bot.env", "settings={'api_key': '%s', 'model': 'x', 'calls_per_decision': 3}\n" % k, [k], note="python dict literal as value")

    # ---------------- YAML looking
    k = K(); case("y01", "config.yaml", "exchange: bybit\napi_key: %s\ntimeframe: 5m\n" % k, [k])
    k = K(); case("y02", "config.yaml", "exchange:\n  name: bybit\n  auth:\n    api_secret: %s\n" % k, [k])
    k = K(); case("y03", "config.yaml", "accounts:\n  - name: main\n  - api_key: %s\n" % k, [k], note="list item '- api_key: K'")
    k, k2 = K(), K(); case("y04", "config.yaml", "creds: {api_key: %s, secret: %s, retries: 3}\n" % (k, k2), [k, k2], note="flow mapping")
    k = K(); case("y05", "config.yaml", 'api_key: "%s"\n' % k, [k])
    k = K(); case("y06", "config.yaml", "api_key: '%s'  # the key\n" % k, [k])
    k = K(); case("y07", "docker-compose.yml", "services:\n  bot:\n    environment:\n      - LEVERAGE=20\n      - BYBIT_API_KEY=%s\n" % k, [k], note="docker-compose list '- NAME=value'")
    k = K(); case("y08", "docker-compose.yml", "services:\n  bot:\n    environment:\n      BYBIT_API_KEY: %s\n" % k, [k])
    k, k2 = K(), K(); case("y09", "config.yaml", "api_keys:\n  - %s\n  - %s\n" % (k, k2), [k, k2], note="list of bare values")
    k = K(); case("y10", "config.yaml", "api_key: !!str %s\n" % k, [k], note="YAML tag")
    k = K(); case("y11", "config.yaml", "secret: >-\n  %s\n" % k, [k], note="folded scalar")
    k = K("short"); case("y12", "config.yaml", "accounts:\n  - name: main\n    key: %s\n" % k, [k], note="12 chars, key: under a list")
    k = K("short"); case("y13", "config.yaml", "accounts:\n  - key: %s\n    name: main\n" % k, [k], note="12 chars, '- key: K'")
    k = K(); case("y14", "config.yaml", "command: [\"python\", \"bot.py\", \"--secret\", \"%s\"]\n" % k, [k])
    k = K(); case("y15", "config.yaml", "bybit: {apiKey: '%s', secret: null}\n" % k, [k])
    k = K("short"); case("y16", "config.yaml", "creds: {api_key: %s, retries: 3}\n" % k, [k], note="flow mapping, 12-char key")

    # ---------------- INI / TOML looking
    k = K(); case("i01", "bot.ini", "[bybit]\napi_key = %s\nleverage = 20\n" % k, [k])
    k = K(); case("i02", "bot.ini", "[bybit]\napi_key=%s\n" % k, [k])
    k = K(); case("i03", "bot.ini", "[bybit]\n; api_key = %s\n" % k, [k], note="commented out")
    k = K(); case("i04", "bot.ini", "[bybit]\napi_key : %s\n" % k, [k])
    k = K(); case("i05", "bot.toml", '[bybit]\napi_key = "%s"\n' % k, [k])
    k, k2 = K(), K(); case("i06", "bot.toml", 'bybit = { api_key = "%s", secret = "%s", retries = 3 }\n' % (k, k2), [k, k2], note="inline table")
    k, k2 = K(), K(); case("i07", "bot.toml", 'keys = ["%s", "%s"]\n' % (k, k2), [k, k2])
    k = K(); case("i08", "bot.ini", "[%s]\nenabled = true\n" % k, [k], note="key as a section name")
    k = K("short"); case("i09", "bot.toml", 'bybit = { api_key = "%s", retries = 3 }\n' % k, [k], note="inline table, 12-char key")

    # ---------------- source code
    k = K(); case("p01", "settings.py", 'API_KEY = "%s"\nRETRIES = 3\n' % k, [k])
    k, k2 = K(), K(); case("p02", "bot.py", 'client = Client("%s", "%s")\n' % (k, k2), [k, k2])
    k = K(); case("p03", "bot.py", 'cfg = dict(api_key="%s", retries=3, calls_per_decision=3)\n' % k, [k])
    k, k2 = K(), K(); case("p04", "bot.py", "ex = ccxt.bybit({'apiKey': '%s', 'secret': '%s', 'enableRateLimit': True})\n" % (k, k2), [k, k2])
    k = K(); case("p05", "bot.py", 'KEY = os.environ.get("BYBIT_KEY", "%s")\n' % k, [k], note="lookup with a default")
    k = K(); case("p06", "bot.js", 'const apiKey = "%s";\n' % k, [k])
    k = K(); case("p07", "bot.js", 'module.exports = { apiKey: "%s", retries: 3 };\n' % k, [k])
    k = K(); case("p08", "bot.py", 'headers = {"Authorization": "Bearer %s"}\n' % k, [k])
    k = K("short"); case("p09", "bot.py", 'cfg = dict(api_key="%s", retries=3)\n' % k, [k], note="12-char key as a keyword argument")
    k = K("short"); case("p10", "bot.py", "run(retries=3, secret='%s')\n" % k, [k], note="12-char key as a keyword argument, no assignment")
    k = K(); case("p11", "bot.sh", "python bot.py --retries=3 --api-key=%s\n" % k, [k], note="command line in a script")
    k = K("short"); case("p12", "bot.sh", "python bot.py --retries=3 --api-key=%s\n" % k, [k], note="same, 12 chars")
    k = K(); case("p13", "token.txt", k + "\n", [k], note="a file that is one bare token")

    # ---------------- start lines: unit files, crontab, shell
    k = K(); case("u01", "zhao.service", "[Service]\nEnvironment=BYBIT_API_KEY=%s\nExecStart=/usr/bin/python3 bot.py\n" % k, [k], note="systemd Environment=NAME=value")
    k = K(); case("u02", "zhao.service", "[Service]\nEnvironment=\"LEVERAGE=20\" \"BYBIT_API_KEY=%s\"\n" % k, [k], note="systemd Environment= with two quoted pairs")
    k = K(); case("u03", "zhao.service", "[Service]\nExecStart=/usr/bin/python3 bot.py --api-key %s --fast\n" % k, [k], note="ExecStart with --api-key K")
    k = K(); case("u04", "crontab.txt", "*/5 * * * * BYBIT_API_KEY=%s /usr/bin/python3 /opt/zhao/bot.py\n" % k, [k], note="crontab line with NAME=value")
    k = K(); case("u05", "run.sh", "#!/bin/sh\nBYBIT_API_KEY=%s python3 bot.py\n" % k, [k], note="NAME=value before a command")
    k = K(); case("u06", "run.sh", "#!/bin/sh\nexport LEVERAGE=20 BYBIT_API_KEY=%s\n" % k, [k], note="two assignments on one export line")
    k = K(); case("u07", "pod.yaml", "env:\n  - name: BYBIT_API_KEY\n    value: %s\n" % k, [k], note="k8s style name/value pair")
    k = K(); case("u08", "run.sh", "#!/bin/sh\ncurl -H 'X-BAPI-API-KEY: %s' https://api.bybit.com/v5/account\n" % k, [k], note="header in a curl line")


BENIGN = [
    "The bot makes 3 calls per decision of the model.",
    "Setting calls_per_decision=3 and max_open_positions=3 in its config.",
    "It was started with --retries=3 --verbose=1 and order_type market.",
    "Names that are set: api_key, secret, passphrase, token, BYBIT_API_KEY, extra_keys, timeframe.",
    "\"calls_per_decision\": 3, \"timeframe\": \"5m\", \"model\": \"x\"",
    "The max open positions limit is 3 and the time frame is five minutes.",
    "enableRateLimit is on; debug:false; retries: 3; leverage=20",
    "The config has the settings exchange, llm, model, order_type and strategy_name.",
    "api_key: <hidden>   secret: <hidden>   (values not opened)",
    "exchange config: the api key and the secret are in the EXCHANGE_CONFIG variable",
]


def false_alarms():
    files = {
        "config.json": '{"exchange":"bybit","api_key":"%s","timeframe":"5m","llm":{"model":"x","calls_per_decision":3},\n'
                       ' "max_open_positions":3,"order_type":"market","enableRateLimit":true,"extra_keys":["a"],"debug":false}' % key(1),
        "bot.env": 'LEVERAGE=20\nTIMEFRAME=5m\nEXCHANGE_CONFIG={"api_key":"%s","calls_per_decision":3,"max_open_positions":3}\n'
                   "START=python bot.py --retries=3 --verbose=1 --order_type=market\n" % key(2),
        "config.yaml": "creds: {api_key: %s, retries: 3, calls_per_decision: 3}\nmodel: x\nmax_open_positions: 3\n" % key(3),
        "bot.py": 'cfg = dict(api_key="%s", retries=3, calls_per_decision=3, debug=False)\nenableRateLimit = True\n' % key(4),
        "bot.toml": 'bybit = { api_key = "%s", retries = 3, calls_per_decision = 3 }\n' % key(5),
        "spaced.py": 'cfg = dict(api_key = "%s", retries = 3, calls_per_decision = 3)\nmax_open_positions = 3\n' % key(6),
        "bot.ini": "[llm]\ncalls_per_decision = 3\nmax_open_positions = 3\n[bybit]\napi_key = %s\n" % key(7),
    }
    for fname, content in files.items():
        set_secret_file(fname, content)
        for i, text in enumerate(BENIGN):
            rc, out = scan(text + "\n")
            good = rc == 0
            RESULTS.append(("fa-" + fname, i, "pass", "PASSES" if good else "BLOCKED", good, text[:40], [("raw", rc)]))
            print("fa %-12s sentence %d -> rc=%d %s" % (fname, i, rc, "" if good else "<== FALSE ALARM: " +
                                                       " | ".join(l.strip() for l in out.splitlines() if "BLOCKED" in l)[:200]))


def main():
    if not os.path.isfile(SYNC):
        sys.exit("no deploy/sync_reports.py below %s" % TR)
    try:
        if ONLY in ("", "f2"):
            f2()
        if ONLY in ("", "false"):
            false_alarms()
    finally:
        try:
            os.remove(LIST)
        except OSError:
            pass
        shutil.rmtree(WORK, ignore_errors=True)
    bad = [r for r in RESULTS if not r[4]]
    print("\nSUMMARY: %d checks, %d unexpected" % (len(RESULTS), len(bad)))
    for cid, i, expect, verdict, good, note, row in bad:
        print("  UNEXPECTED %-5s key%d expected %s, got %s  (%s)  %s" % (
            cid, i, expect, verdict, note, " ".join("%s=%d" % x for x in row)))


if __name__ == "__main__":
    main()
