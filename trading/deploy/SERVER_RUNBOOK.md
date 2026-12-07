DRAFT v0.9 (2026-12-07): do only phases 0 and 1 until this first line says READY.

# Server runbook: exact steps for the server operator

This file is for the Claude that runs on the owner's server. Your role and your hard rules are in
`trading/deploy/SERVER_PROMPT.md`; this runbook only adds the exact commands. If the two ever
disagree, the hard rules in section 3 of the prompt win.

## 0. Conventions

- Your clone: `~/research-trading`, branch `claude/serene-cori-jokmev`. Run every command below from
  `~/research-trading/trading` unless a line says otherwise.
- Two interpreters: the SYSTEM `python3` runs the kit's own scripts (`deploy/tick.py`,
  `deploy/sync_reports.py`, `deploy/journal_audit.py`: standard library only). The VENV interpreter
  `.venv/bin/python` runs the project modules (`-m live....`). `install.sh` creates the venv.
- ONE scheduler only. All jobs are started by `deploy/tick.py` from one crontab line installed by
  `deploy/install.sh --cron`. The per-job cron lines and systemd units shown in
  `live/README.md`, `live/analysis/README.md` and `live/whales/README.md` are the stand-alone
  alternative: do NOT install them as well, or every job runs twice.
- Server-only files (git-ignored, never committed): `live/.env`, `deploy/server.env`,
  `deploy/jobs.local.conf`, `deploy/secret_files.local`, `deploy/scan_allow.local`,
  `deploy/inbox_agent.local`, everything under `live/state/`.
- What leaves the server: only what `deploy/sync_reports.py` publishes to branch `server-sync`
  after its secret scan. To send something yourself, put it into `live/state/outbox/` and run the sync.

## 1. Phase 0: inventory (read-only)

The task file `deploy/inbox/001-first-contact.md` lists the deliverables and contains the endpoint
check script. Order of work:

1. `git log -1 --format=%H` (the code commit you report).
2. Collect the facts of phase 0 from the prompt (system, Python, user, cron, disk, time zone,
   trading-related processes, where secrets live: paths and variable names only).
3. BEFORE the first sync, write the path of every file on this server that holds a secret of a
   trading process (the old bot's `.env`, config and key files, `~/.git-credentials`) into
   `deploy/secret_files.local`, one path or glob per line. The secret scan reads the values from
   those files into memory in order to block them. Never open those values into the conversation.
4. `python3 deploy/sync_reports.py --dry-run` (nothing is sent; shows what would be published).
5. Write `live/state/outbox/000-inventory.md`, check it with
   `python3 deploy/sync_reports.py --scan-only live/state/outbox`, then send:
   `python3 deploy/sync_reports.py`.

Exit codes of the sync: 0 ok; 3 a secret was found (nothing is sent; the message names file and
line, never the value: fix the file, do not add secrets to the allow-list); 4 the scan could not run
(for example a path in `secret_files.local` does not exist); 5 network error (the commit is kept
locally and sent next time); 6 push rejected (the script prints the deploy-key steps: do them with
the owner); 7 another sync is running; 8 `--pull` refused.

## 2. Phase 1: audit of the old bot "Zhao" (read-only)

Follow `deploy/ZHAO_AUDIT.md`. Summary of the mechanics:

1. Urgent check first: is it running with real funds? If yes, tell the owner and wait for his
   decision. You do not stop or change it yourself.
2. Discovery from the code and the logs, then the money facts.
3. Exchange history, the most trustworthy source. The owner has API access to Bybit, Bitunix and
   BingX on this server. The safe way is a SEPARATE READ-ONLY key that the owner creates for the
   audit (`deploy/READONLY_KEYS.md` explains it to him in Russian) and stores in a file only his
   user can read, for example `~/.zhao_audit.env` (chmod 600). Add that path to
   `deploy/secret_files.local`. Then, with his yes in this session:
   - `python3 deploy/zhao_fetch_history.py --help` (read it first);
   - `python3 deploy/zhao_fetch_history.py ... --dry-run` prints the exact read-only endpoints it
     would call: show that list to the owner before the real run;
   - `python3 deploy/zhao_fetch_history.py ... --check-key` verifies the key's permissions. The tool
     refuses a key that can trade or withdraw unless the owner explicitly chooses otherwise. Do not
     pass those override flags on your own.
   - the real run writes `live/state/outbox/zhao/fills.csv`, `funding.csv`, `cashflows.csv`,
     `positions_snapshot.json`, `fee_tier.json`, `fetch_report.md`.
   If the owner prefers not to create a key, or the tool is not in the repository yet, export the
   history from the exchange's web site (CSV) or work from the bot's own database and logs.
4. Diagnosis: `python3 deploy/journal_audit.py live/state/outbox/zhao/fills.csv --out-dir live/state/outbox/zhao`
   (see `--help`; `--show-mapping` shows how the columns were understood; for a web-site export use
   `--exchange bingx|bitunix|generic` and `--map FIELD=HEADER` where needed). Never edit numbers by
   hand. Missing data stays "no data".
5. Write `live/state/outbox/zhao/audit.md` (the discovery answers and your reading of the journal
   audit), scan the outbox, sync.
6. Tell the owner the result in plain Russian: how many trades, net result, how much of it was fees
   and funding, and whether the result before costs was positive, about zero, or negative.

## 3. Phase 2: install (owner's OK needed for OS packages and later for the crontab line)

1. If you are root, propose a dedicated unprivileged user for this project and create it only with
   the owner's OK (`sudo adduser --disabled-password --gecos "" trader`), then work as that user
   in its own clone. The scheduler refuses to start jobs as root unless `ALLOW_ROOT=1` is written
   into `deploy/server.env`: do not write that without the owner's explicit decision.
2. `bash deploy/install.sh` (from any directory). It checks Python >= 3.8, creates `.venv`, installs
   `deploy/requirements.txt`, creates `live/state/` and `live/.env` (chmod 600, `LIVE_CONFIRM=NO`;
   an existing `.env` is never opened or changed), then runs self-tests and one keyless connectivity
   probe. Exit 0 ok; 1 failed; 3 means the owner has to run the printed apt command first
   (`sudo apt-get update && sudo apt-get install -y python3 python3-venv python3-pip`).
3. Telegram for alerts: the owner creates a bot in @BotFather and writes `TELEGRAM_BOT_TOKEN` and
   `TELEGRAM_CHAT_ID` into `live/.env` himself (or tells you where he stored them). Do not ask him
   to paste the token into the chat. Whale-monitor settings are documented in
   `live/whales/env.example`; the defaults are fine.
4. Do NOT create `live/.env` by copying `live/.env.example` by hand; let `install.sh` create it.
5. Tests, all keyless: `python3 deploy/test_tick.py`, `python3 deploy/test_sync.py`,
   `python3 deploy/headless/guard.py --self-test`, `.venv/bin/python -m live.whales.test_whales`,
   `.venv/bin/python -m live.loggers.test_loggers`, `.venv/bin/python -m bt.test_engine`.
   `.venv/bin/python -m live.analysis.test_analysis` takes about two minutes.
6. Reachability from THIS server: `.venv/bin/python -m live.whales.monitor --check` and
   `.venv/bin/python -m live.tsmom_bot --check`. Report the output. If the owner has set the
   Telegram values: `.venv/bin/python -m live.whales.monitor --test-telegram`.
7. Report the full installer output and every failing test through the outbox.

## 4. Phase 3: start the keyless services

1. With the owner's OK: `bash deploy/install.sh --cron`. It shows the crontab diff and adds one
   managed block that calls `deploy/tick.py` every minute. Nothing else in the crontab is touched.
2. What starts (see `deploy/jobs.conf`; all times UTC, independent of the server's time zone):

   | job | when | what it writes under `live/state/` |
   |---|---|---|
   | `tsmom_paper` | daily 00:07 | `state_paper.json`, `trades_paper.csv`, `bot.log` |
   | `crowd_paper` | every 4 h | `state_crowd_paper.json`, `trades_crowd_paper.csv` |
   | `gex` | every 15 min | `gex/` |
   | `hl_whales` | every 15 min | `hl/` |
   | `liq_logger` | always running | `liq/` |
   | `whale_monitor` | always running | `whales/events_*.jsonl`, Telegram alerts |
   | `whale_digest` | every 4 h, and a daily one | Telegram digest, `dashboard.html` |
   | `analysis` | daily 01:30 | `analysis_report.md` |
   | `sync_reports` | hourly | pushes the sanitized status to branch `server-sync` |
   | `inbox_agent` | off unless the owner enables level 2 | see section 6 |

   Scheduled jobs always get `LIVE_CONFIRM=NO` and empty exchange-key variables from the scheduler.
3. After 10 minutes and again after one hour: `python3 deploy/tick.py --list` (every job `active`,
   none `FAILING`), read `live/state/logs/tick.log` and each `live/state/logs/<job>.log`, confirm
   that `gex/`, `hl/`, `liq/` and `whales/` received files, that the liquidation log shows rows
   from all three exchanges (Bybit and Binance could not be verified from the cloud: say what you
   see), and that a commit arrived on `server-sync`.
4. Tell the owner what is running and where the Telegram messages come from. To mute the whale
   alerts without stopping the collection: `touch live/state/whales/MUTE`.
5. Server-only changes go to `deploy/jobs.local.conf` (for example `hl_whales enabled=no` or
   `gex every=30m`), never to `deploy/jobs.conf`.

## 5. Phase 4: operate

- Health check (every session): `python3 deploy/tick.py --list`, `.venv/bin/python -m live.status`,
  `df -h .`, the last lines of `live/state/logs/sync_reports.log`.
- More than a day without a new commit on `server-sync` means the sync is blocked: read its log.
  A secret finding blocks ALL pushes until it is fixed (that is deliberate).
- Updating the code: `python3 deploy/sync_reports.py --pull` shows the new commits and the changed
  files. Read the list. Update with `git pull --ff-only` only if the changes are under `trading/`
  and you have looked at what changed in `deploy/`. After an update:
  `python3 deploy/tick.py --check-config`, then `bash deploy/install.sh --skip-tests` if
  `deploy/requirements.txt` changed, then `python3 deploy/tick.py --restart <daemon>` for a daemon
  whose code changed in a sub-package. `AUTO_PULL=1` in `deploy/server.env` makes the scheduler
  update by itself; it means every commit on the code branch runs here unreviewed. Leave it off
  unless the owner explicitly wants it.
- A job is FAILING: read its log. Operations problems (disk, permissions, a missing package, a
  blocked endpoint) are yours to fix or to report to the owner. Code problems go to the cloud
  session through the outbox with the traceback. Never patch strategy code.
- Stop everything: `bash deploy/install.sh --uninstall` (removes the crontab block and stops the
  daemons; data, `.env` and the venv stay). Stop one daemon: `python3 deploy/tick.py --stop NAME`;
  it stays held until `python3 deploy/tick.py --start NAME`.
- Disk: the scheduler stops starting jobs below 500 MB free. Report when less than 5 GB is free.
- Inbox: `python3 deploy/sync_reports.py --inbox` lists open tasks. The protocol and the reply
  template are in `deploy/inbox/README.md`. Replies go to `live/state/outbox/inbox/NNN-<slug>-reply.md`.

## 6. Automation level 2 (optional): unattended inbox run

Purpose: let the cloud session get answers to simple fact questions without the owner being
present. It is OFF unless the owner creates the switch file. What it is: once an hour, and only if a
task with `needs_owner: no` is waiting, `deploy/inbox_agent.sh` starts Claude Code in print mode
with permission mode `dontAsk`, a closed allow-list of read-only commands, and the guard
`deploy/headless/guard.py` on every tool call. It can read files in the clone (never `.env` or key
files), run the status, list and sync commands, and write replies into the outbox. It cannot
install, start or stop anything, change files outside the outbox, use the network tools, or touch
keys. At most 6 runs per UTC day.

Enable it only if ALL of this is true, and say so to the owner in plain words before he decides:
1. The jobs run as an unprivileged user that cannot read the exchange keys or the old bot's folder.
2. Claude Code on this server is version 2.1.302 or newer (`claude --version`).
3. That user is logged in to Claude Code with the owner's normal login (start `claude` once as
   that user and use `/login`). No `ANTHROPIC_API_KEY` is set anywhere for that user: with a key
   present, unattended runs bill the API key.
4. `bash deploy/inbox_agent.sh --dry-run` prints the command without errors, and
   `python3 deploy/headless/guard.py --self-test` reports 0 failures.
5. The clone contains no `.claude/settings.json` and no `.mcp.json` (unattended runs load project
   hooks and MCP servers without a trust question; the script refuses if they exist).
6. The owner understands that each run uses his Claude usage limits.

Switch on: `touch deploy/inbox_agent.local`. Switch off: `rm deploy/inbox_agent.local`.
If `claude` is not on the scheduler's PATH, add `CLAUDE_BIN=/full/path/to/claude` to
`deploy/server.env`. The result of the last run is in `live/state/inbox_agent/last_run.json`
(turns, cost estimate, denied tool calls). If you cannot guarantee point 1, do not enable level 2.

## 7. How the owner reaches you from his phone or browser (Remote Control)

On the server, inside `tmux` so that it survives the SSH disconnect:
`tmux new -s trading`, then `cd ~/research-trading && claude remote-control --name trading-server`.
The first start asks to trust the folder and to enable Remote Control: answer in the terminal.
It needs the owner's claude.ai login on this server (`claude`, then `/login`); an API key does not
work for Remote Control. The owner then opens the session by its name in the Claude app or at
claude.ai/code. After a stop, `claude remote-control --continue` in the same folder restores it.

## 8. Phase 5: real-money trading is locked

Unchanged from the prompt: only when `deploy/LIVE_READY.md` exists on the code branch AND the owner
asks in an interactive session. Until then, refuse and offer the paper mode.

## 9. Report template (every file you send)

```
# <title>
- time (UTC): 2026-12-08T10:15Z
- code commit: <git rev-parse --short HEAD>
- what I ran: <commands>
## Result
## Problems
## Questions for the cloud session
## Questions for the owner
```

## 10. Changelog

- v0.9 DRAFT (2026-12-07): first version; waiting for the security review and the clean-install
  rehearsal by the cloud session. Phases 0 and 1 may be done now.
