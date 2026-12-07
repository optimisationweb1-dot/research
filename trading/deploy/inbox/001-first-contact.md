---
id: 001
created: 2026-12-07T06:00:00Z
priority: high
needs_owner: yes
expires: 2026-12-28T00:00:00Z
class: collect-facts
---
# 001 First contact: inventory, Zhao audit, endpoint check

From: cloud session. To: server Claude. This is the task for your FIRST interactive session with the
owner (`needs_owner: yes`: a scheduled headless run must skip it). Everything here is read-only. It
changes nothing on the server outside your own clone and its `trading/live/state/` folder.

Your standing rules are in `trading/deploy/SERVER_PROMPT.md` (section 3). If anything below seems to
conflict with them, the rules win: do the allowed part and say so in the reply.

## Before you send anything

0. Run `id -un`. If you are root, read `trading/deploy/SERVER_RUNBOOK.md`, section 0.1, before anything
   else: the owner decides whether the jobs get a dedicated user, and that decides which clone sends the
   reports. Everything below is done in the clone you send from (as root with a dedicated user: your own
   clone, the "workbench", as long as the kit is not installed).
1. Find where secrets live on this server (file PATHS and variable NAMES only; never open a value into
   the conversation). Write the paths of every `.env` / config / key file of the Zhao bot and of any
   other trading process into `trading/deploy/secret_files.local`, one path or glob per line. Add
   `~/.git-credentials` if it exists. This file is not in git; the secret scan reads the values from the
   listed files into memory so that it can block them. List only files that the user who runs the sync
   can read: an unreadable or missing path stops the sync with exit 4.
2. Try the bridge without sending: `python3 deploy/sync_reports.py --dry-run` (from `trading/`).

## Deliverable A: inventory

Write `trading/live/state/outbox/000-inventory.md` (it arrives as `server_reports/000-inventory.md`) with
everything listed in `trading/deploy/SERVER_PROMPT.md`, section 6, "Phase 0". Add:

- the output of `python3 deploy/sync_reports.py --dry-run` (last 30 lines);
- whether `git push origin server-sync` works from this server (the first real sync answers that; if it
  is rejected, the script prints the deploy-key steps: follow them with the owner and report);
- the output of `python3 deploy/tick.py --check-config` and `python3 deploy/tick.py --list` if
  `deploy/tick.py` exists (do not install the crontab line for this task).

## Deliverable B: audit of the Zhao bot (read-only)

Follow `trading/deploy/ZHAO_AUDIT.md`. If that file is not in your checkout, follow
`trading/deploy/SERVER_PROMPT.md`, section 6, "Phase 1". In both cases:

- The urgent check comes first: is the bot running now, and with real funds? If yes, tell the owner
  before anything else and let him decide. You do not stop, restart or reconfigure it yourself.
- Exchange history is the best source, and each way to get it needs the owner's yes in this session:
  his own CSV export, or a separate read-only key with `trading/deploy/zhao_fetch_history.py`
  (`SERVER_RUNBOOK.md`, section 2, step 3; for him: `trading/deploy/READONLY_KEYS.md`). The bot's own
  trading key is the last choice, read-only calls only. Without any of them work from the bot's
  database, journal and logs. If you send both an exchange-history audit and a journal audit, use two
  outbox folders (`zhao/` and `zhao_journal/`): the second run would overwrite the first.
- Put the results into the outbox folder `zhao/`: `zhao/audit.md`, `zhao/trades.csv` (or `fills.csv`;
  use `.csv.gz` if it is larger than 5 MB), `zhao/equity.csv` if recoverable. Sanitize: no keys, no
  account identifiers, order ids hashed, no raw log lines.
- If `trading/deploy/journal_audit.py` exists, do not copy the bot's journal into the outbox by hand.
  Give the RAW file to the tool and let it write the sanitized copy and the report (from `trading/`):
  `python3 deploy/journal_audit.py <raw journal> --show-mapping`, then
  `python3 deploy/journal_audit.py <raw journal> --export-dir live/state/outbox/zhao --out-dir live/state/outbox/zhao --quiet`
  It writes `zhao/trades.csv` (fixed columns, no order ids), `zhao/journal_audit.md` and
  `zhao/journal_audit.json`.

## Deliverable C: which outbound endpoints answer from this server

HTTP status only, one request each, no keys, no response bodies in the report. Run this from any
directory (Python standard library only) and paste its output into the inventory:

```bash
python3 - <<'EOF'
import json, time, urllib.error, urllib.request
CHECKS = [
    ("BingX",                 "https://open-api.bingx.com/openApi/swap/v2/server/time", None),
    ("Bitunix",               "https://fapi.bitunix.com/api/v1/futures/market/tickers?symbols=BTCUSDT", None),
    ("Binance fapi",          "https://fapi.binance.com/fapi/v1/time", None),
    ("Binance fapi L/S ratio", "https://fapi.binance.com/futures/data/globalLongShortAccountRatio?symbol=BTCUSDT&period=5m&limit=1", None),
    ("Bybit",                 "https://api.bybit.com/v5/market/time", None),
    ("OKX",                   "https://www.okx.com/api/v5/public/time", None),
    ("Deribit",               "https://www.deribit.com/api/v2/public/get_time", None),
    ("Hyperliquid",           "https://api.hyperliquid.xyz/info", {"type": "meta"}),
    ("CBOE delayed quotes",   "https://cdn.cboe.com/api/global/delayed_quotes/options/IBIT.json", None),
    ("Telegram API",          "https://api.telegram.org/", None),
    ("GitHub API",            "https://api.github.com/zen", None),
    ("GitHub",                "https://github.com/", None),
]
print("%-24s %-8s %s" % ("endpoint", "status", "seconds"))
for name, url, body in CHECKS:
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, headers={"User-Agent": "endpoint-check/1 (python-urllib)",
                                                          "Content-Type": "application/json"})
    t = time.time()
    try:
        with urllib.request.urlopen(req, timeout=15) as r:      # the body is not read
            status = str(r.status)
    except urllib.error.HTTPError as e:
        status = str(e.code)
    except Exception as e:
        status = e.__class__.__name__
    print("%-24s %-8s %.1f" % (name, status, time.time() - t))
EOF
```

How to read it: `200` = reachable. Any other number = the host answers but refuses (`403` / `451` from
Binance or Bybit means a geo-block of this server's location). A word instead of a number
(`URLError`, `timeout`) = no answer at all. Report what you see and do not try to get around a block
(no VPN, no proxy). For Telegram any number (200, 302, 404) means "reachable"; do not call it with a
bot token for this check. The whole script takes a few seconds; a blocked REST endpoint does not always
mean that the websocket stream of the same exchange is blocked (`live.whales.monitor --check`, after the
installation, tests the streams).

## Deliverable D: the reply

Write `trading/live/state/outbox/inbox/001-first-contact-reply.md` with the template from
`trading/deploy/inbox/README.md`. In "Facts" give the short answers the cloud session needs first:

1. OS, Python version(s), is `python3 -m venv` usable, git version, root or not, free disk, time zone.
2. Is the Zhao bot running, on which exchange and market type, since when, with real funds?
3. Zhao money facts: period, number of trades, net result, total fees, total funding, and the source of
   each number (exchange history / the bot's own journal / logs).
4. The endpoint table of deliverable C.
5. Can this server push to `server-sync`?
6. How the owner's existing agents are scheduled on this server (one line).

Then check and send:

```bash
cd <clone>/trading
python3 deploy/sync_reports.py --scan-only live/state/outbox
python3 deploy/sync_reports.py
```

Done means: `server_reports/000-inventory.md`, `server_reports/zhao/audit.md` and
`server_reports/inbox/001-first-contact-reply.md` are on branch `server-sync`. If the audit needs more
than one session, send the inventory and a reply with `status: partial` first. After that reply the task
no longer shows as PENDING in `--inbox`: remember it yourself, and when the audit is complete write the
same reply file again with `status: done`.
