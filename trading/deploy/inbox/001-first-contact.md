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

0. Your checkout must be at the FULL commit id (40 characters) the owner brought, cloned with `--no-tags`,
   and checks 1 to 4b of `trading/deploy/SERVER_RUNBOOK.md`, section 0.2, must have passed (if one failed,
   run nothing of this task: checks 1 to 3, stop and tell the owner which check failed and what it printed;
   check 4 or 4b, section 11, D11 of the runbook). Run `id -u`. If it prints 0 you are root: read the
   runbook, section 0.1, before anything else. The kit never runs as root; the owner decides whether the
   jobs get a dedicated user, and that decides which clone sends the reports. Reports name no users:
   write "root", "the kit user" or "another user".
   Everything below is done in the clone you send from (as root with a dedicated user: your own clone, the
   "workbench", as long as the kit is not installed).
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
  `deploy/tick.py` exists (do not install the crontab line for this task; as root in the workbench of case B:
  skip it, `tick.py` belongs to the kit user).

## Deliverable B: audit of the Zhao bot (read-only)

Follow `trading/deploy/ZHAO_AUDIT.md`. If that file is not in your checkout, follow
`trading/deploy/SERVER_PROMPT.md`, section 6, "Phase 1". In both cases:

- The urgent check comes first: is the bot running now, and with real funds? If yes, tell the owner
  before anything else and let him decide. You do not stop, restart or reconfigure it yourself.
- Exchange history is the best source, and each way to get it needs the owner's yes in this session:
  his own CSV export, or a separate read-only key with `trading/deploy/zhao_fetch_history.py`
  (`SERVER_RUNBOOK.md`, section 2, step 3; for him: `trading/deploy/READONLY_KEYS.md`). The bot's own
  trading key is not an option for you: the tool refuses a key that can trade, and you never pass
  `--allow-trading-key` or `--allow-withdraw-key`. Do not write a download script of your own. Without
  an export and without a read-only key work from the bot's database, journal and logs. If you send both an exchange-history audit and a journal audit, use two
  outbox folders (`zhao/` and `zhao_journal/`): the second run would overwrite the first.
- Put the results into the outbox folder `zhao/`: `zhao/audit.md`, `zhao/trades.csv` (or `fills.csv`;
  use `.csv.gz` if it is larger than 5 MB; a `.csv.gz` that unpacks to more than 16 MB is not sent, because
  the cloud cannot read it: split it by period, for example one file per month, with the kit's own options
  (`zhao_fetch_history.py --since/--until`; an owner's CSV export or a bot journal that is too big: ask the owner
  for one export per month), never by bytes or lines (`split -b` / `split -l`): a cut inside a
  record can hide a secret from the scan, which reads each file alone; never give a part a name that ends with
  .part or .tmp; and move the big file out of the outbox, `mv live/state/outbox/zhao/<file> live/state/zhao_raw/`:
  until then every sync repeats the warning), `zhao/equity.csv` if
  recoverable. Sanitize: no keys, no
  account identifiers, order ids hashed, no raw log lines.
- If `trading/deploy/journal_audit.py` exists, do not copy the bot's journal into the outbox by hand.
  Give the RAW file to the tool and let it write the sanitized copy and the report (from `trading/`):
  `python3 deploy/journal_audit.py <raw journal> --show-mapping`, then
  `python3 deploy/journal_audit.py <raw journal> --export-dir live/state/outbox/zhao --out-dir live/state/outbox/zhao --quiet`
  It writes `zhao/trades.csv` (fixed columns, no order ids), `zhao/journal_audit.md` and
  `zhao/journal_audit.json`.

## Deliverable C: which outbound endpoints answer from this server

HTTP status only, one request per host, no keys. The program is part of the kit (Python standard library
only; it prints the host and the HTTP status or the class of the error, never a body or a header; its exit
code is always 0). Run it from `trading/` and paste its output into the inventory:

```bash
python3 deploy/endpoint_check.py
```

How to read it: `200` = reachable. Any other number = the host answers but refuses or redirects (`403` /
`451` from Binance or Bybit means a geo-block of this server's location). A word instead of a number
(`URLError`, `gaierror`, `Timeout`) = no answer at all. Report what you see and do not try to get around a
block (no VPN, no proxy). For Telegram any number (200, 302, 404) means "reachable"; do not call it with a
bot token for this check. The whole run takes a few seconds; a blocked REST endpoint does not always mean
that the websocket stream of the same exchange is blocked (`live.whales.monitor --check`, after the
installation, tests the streams).

## Deliverable D: the reply

Write `trading/live/state/outbox/inbox/001-first-contact-reply.md` with the template from
`trading/deploy/inbox/README.md`. In "Facts" give the short answers the cloud session needs first:

1. OS, Python version(s), is the venv module usable (`python3 -c "import venv, ensurepip"` exits 0; do not
   create a test venv), git version, root or not, free disk, time zone.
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
`server_reports/inbox/001-first-contact-reply.md` are on branch `server-sync`. The repository is public
(2026-12-07): while anyone can read it the sync sends nothing (exit 9) and these files stay in the outbox on the
server. Then ask the owner D12 of the runbook (section 11), keep the files there, and tell him the results in the
chat in your own words (no secrets, no account ids); the task stays open until he has decided. If the audit needs more
than one session, send the inventory and a reply with `status: partial` first. After that reply the task
no longer shows as PENDING in `--inbox`: remember it yourself, and when the audit is complete write the
same reply file again with `status: done`.
