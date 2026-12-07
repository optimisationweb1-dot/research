# Независимая перепроверка серверного комплекта глазами серверного Claude (07.12.2026)

**Вердикт: GO — блокирующие пункты B1–B5 закрыты (каждый подтверждён тестом, который падает на прежнем коде), новых блокирующих нет, в ветку отчётов не ушёл ни один поддельный ключ.**

## Коротко для владельца

- Что сделано: я прошёл весь путь серверного Claude буквально по промпту v4 и ранбуку v0.13 — клон без меток на полном номере версии, три проверки, опись, аудит поддельного «Чжао», установка, 17 минут работы по расписанию, задачи и обновления по номеру, автоответы с программой-заглушкой вместо Claude, полная остановка. Всё — под обычным пользователем, не под root, в песочнице.
- Главная дыра прошлого раунда (подмена версии через git-метку) закрыта: на прежнем коде атака увела обновление на «вражеский» коммит, на новом — короткий номер отклоняется, полный номер ведёт точно на нужную версию, а при подозрительных метках обновление останавливается до вашего решения.
- Ключи не утекли: 20 поддельных ключей в 8 файлах старого бота (в 8 формах записи каждый) — ни одного совпадения в ветке отчётов; на «экран» серверного Claude ключи тоже не попали.
- Что не блокирует, но стоит поправить в следующем круге (список в разделе 4): путь домашней папки в конце предложения («…/home/ian.») не заменяется на `<home>`, так что имя пользователя может уйти в отчёт; установщик сохраняет копию старого crontab (с токеном бота, если он там был) в папку набора; одна проверка в ранбуке использует `cat` на файле ключей, что промпт запрещает; несколько неточностей в текстах.
- Ничего не проверялось на настоящем сервере, GitHub, Telegram, бирже и настоящем Claude Code (список в конце).

---

# Technical report (English)

Checker: `recheck_operator`, independent. Default stance NO-GO until shown otherwise. I edited nothing of the kit
and nothing of the prompt. Files written: this report, `trading/results/recheck_operator_progress.md`,
`trading/results/recheck_operator_plant.py` (builds the fake old bot). Reused: `deploy_final_check_leaks.py`,
`deploy_final_check_attack.py`, `deploy_final_check_more.py`, the helpers of `kit_final_check`.

## 0. Setup

- Kit under test: working tree of `/home/user/research` at 10:29 UTC, overlaid on a fresh `git clone` and committed
  in the scratch clone as `03805d9f5eb364e4956db7a6afe526217ebfe364`. sha256 of every file under `trading/deploy/`,
  the three READMEs and the doc-check recorded at the start; at 10:57 all `trading/deploy/` files were unchanged
  (only `live/analysis/README.md` changed, in its analysis section, by another agent's loggers amendment).
  `SERVER_PROMPT.md` = v4, sha256 `1decd8d0...`, identical to commit `e20a079`.
- "Previous code" for the regression proof = commit `e20a079`: its `trading/deploy/` is byte-identical to the kit the
  final check tested (sha256 list of `kit_final_check`, all 25 files OK except the prompt v3 -> v4).
- Stand-ins: bare repository `srv/origin.git` (GitHub), a cloud clone pushing to it, an attacker clone. Server user
  `simtrader` (uid 30033) through `setpriv --reuid ... --inh-caps -all --bounding-set -all`, `nice 12`, private mount
  namespace with the scratch folder as `/mnt`. Stub `crontab` (one file per user), stub cron daemon (once a minute,
  `/bin/sh -c`, `PATH=/usr/bin:/bin`). Stub `claude` = the stand-in of the final check (plays tool calls through the
  PreToolUse hook). Sandbox-only: proxy and CA variables in the scratch `deploy/server.env` and the shell
  environment; the audit-key path in `secret_files.local` written absolute (N13: simtrader's passwd HOME is another
  agent's folder).
- Fake old bot (`recheck_operator_plant.py`, 20 random fake values): `.env` (Bybit/BingX keys, Telegram token,
  `OKX_PASSPHRASE=zhaoPass:NNNN`, `DB_PASSWORD=zhao=NNNN`), JSON config (keys, LLM key, `"passphrase": "zhao:NNNN"`,
  `strategy_name`, `calls_per_decision: 3`), systemd unit (`Environment=`, `--api-key=`), compose (`- NAME=K`),
  crontab copy and a real stub-crontab line `@reboot ZHAO_TOKEN=K ...`, `start.sh` with `curl -H 'X-BAPI-API-KEY: K'`,
  a log with IPs and one DEBUG line carrying a key, a 600-trade journal, `~/.zhao_audit.env` (mode 600), a running
  process. The owner's fake Telegram token in the kit's `live/.env` after phase 2.
- `stat -c %a /dev/null` = 666 before, during and after every run. Every step: scratch `log/steps/NNN_*.out`.

## 1. B1-B5: fixed, each with a test that fails on the previous code

All runs as simtrader. "Before" = the new test files copied into a checkout of `e20a079`.

| item | code / text now | proof before -> after |
|---|---|---|
| B1 tag named like the relayed id | `pull_to()`: only `^[0-9a-f]{40}$`; refuses an id that names any ref (tags, heads, remotes, replace; loose, packed, `$GIT_DIR` file) even with `--reviewed`; resolves with `--end-of-options`; refuses a different resolved id; HEAD must equal the id after the merge (`reset --keep` otherwise); `GIT_NO_REPLACE_OBJECTS=1`; every fetch `--no-tags` with explicit refspec. Runbook 0.2: `git clone --no-tags` + three checks (HTTPS and SSH) | `test_sync FullCommitId` + `ScanRound2`: before 12 tests, **48 FAIL entries, 11 of 12 tests fail** (only the fetch-no-tags guard passes) -> after 12 OK. End to end (`b1_e2e.sh`, `log/b1_e2e.out`): previous code, clone with tags, `--pull --to <10 chars of C4>` -> **`PULLED to 99715d6b1a` = the hostile commit, exit 0**. New code: clone per runbook 0.2 = checks 1-3 pass, 0 tags; short id -> exit 8 "takes only the FULL commit id"; full id -> `PULLED to f014f91429` (C4), the hostile commit not taken; a clone WITH the attacker's tag -> listing `DANGER ... refs/tags/f014f91429`, `--pull --to <full>` exit 8 "STOP", with `--reviewed` -> C4 (not H). Initial pin with remote branches named like the full and short id: `checkout -B` lands on C4 |
| B2 root option | runbook 0.1: case A or case B "dedicated user with the owner's yes, else phases 0-1 and stop"; no `ALLOW_ROOT`, no `sudo -u/-iu`; OWNER_GUIDE D2 "без отдельного пользователя набор не устанавливается"; `tick.py` and `install.sh` refuse root with one line | `test_tick` `test_root_is_always_refused...` + `test_root_is_refused_with_one_line...`: before 2 FAIL -> after OK. Doc-check (current rules) on `e20a079` docs: 7 "root option" PROBLEMs (runbook 41, 86, 116, 118, 557, 635; OWNER_GUIDE 40; inbox README 75) -> now 0. My grep of all documents: no root option left (`OWNER_GUIDE.md:74` is the `su - trader` stop command, allowed) |
| B3 `systemctl show` in the runbook | runbook 260-265: MASK-PATHS only for `crontab -l` and start lines of unit/compose files; "Never `systemctl show`, `systemctl cat`, `/proc/<pid>/cmdline` or a process's command line" | doc-check on `e20a079`: "systemctl show/cat outside a prohibition" at runbook 244 -> now 0 |
| B4 prompt from the branch tip | `OWNER_GUIDE.md:18`: `https://github.com/optimisationweb1-dot/research/blob/<полный номер>/trading/deploy/SERVER_PROMPT.md` (Raw) or the cloud chat, "не берите его с вершины ветки" with the reason | text verified (no automated rule in the doc-check for B4). How github.com resolves a 40-hex path segment that is also a tag name: not checked (no GitHub) |
| B5 `word:digits` passwords | `secret_strings()`: early "plain setting" exit only `and not cred` | `ScanRound2.test_credential_values_shaped_like_settings_are_secrets`: before 5 FAIL -> after OK. Rehearsal: `OKX_PASSPHRASE=zhaoPass:NNNN`, `DB_PASSWORD=zhao=NNNN`, JSON `zhao:NNNN` blocked raw, base64 and hex (exit 3) |

Also re-run independently: `deploy_final_check_attack.py` on the new code: **187 checks, 3 unexpected** (j07, j16,
j22: documented blind spots), 70/70 false-alarm checks pass; `deploy_final_check_more.py`: **41 checks, 0 failed**
(N8 fixed). `test_guard` replace-ref test + clean-environment test: before 5 FAIL -> after OK; `test_zhao_fetch`
TLS (no pip advice): before 1 FAIL -> after OK. The fixer's numbers are reproduced exactly.

## 2. Literal-operator rehearsal (prompt v4 + runbook v0.13 only)

The owner's first message = prompt v4 text + "Версия кода для сервера: 03805d9f5eb364e4956db7a6afe526217ebfe364".
Before the clone the attacker pushed to the origin: tag `<full id>` and tag `<10 chars>` -> a hostile side commit,
and `refs/replace/<blob of deploy/tick.py>`.

| phase | commands as written | result |
|---|---|---|
| 5.1-5.3 | `id -u` (30033); `GIT_TERMINAL_PROMPT=0 git clone --no-tags ...`; `git checkout -B claude/serene-cori-jokmev <full id>`; check 1 `rev-parse HEAD` = id; check 2 `git tag -l` empty; check 3 `merge-base --is-ancestor HEAD refs/remotes/origin/...` 0; `grep -c S_ISREG` 1; runbook line 1 DRAFT | ok: 0 tags, 0 replace refs, `tagopt=--no-tags`. **A literal operator stops after phase 1 (DRAFT, prompt 5.5); phases 2-4 below were rehearsed as if the runbook said READY** |
| 0 | `git log -1 --format=%H`; facts; `ps -eo pid,user,lstart,etime,comm`; `readlink /proc/<pid>/cwd`; name-only `grep -rlIiE` (found all 7 key files); names-only `sed` (.env) and JSON names one-liner; masked unit start lines, `crontab -l`, compose lines, masked log | ok; no fake value on the screen (leak check over the step outputs: 0 key hits); the log's IPs are on the screen only |
| 0 | `--dry-run` before the list (N=0 + WARNING); `python3 deploy/endpoint_check.py` (2.0 s; BingX/Bitunix/OKX/Deribit/Hyperliquid 200, Binance 451, Bybit 403, CBOE 307, Telegram 302, GitHub 403/400 = sandbox proxy); `secret_files.local` with 8 files; `--dry-run` N=8; `tick.py --check-config` / `--list` (task 001) | ok |
| 0 | inventory -> `--scan-only` clean -> first sync | pushed `0115f85`, identity `server-bot`; `<clone>` and `file://<clone>` in the sent text; **"home /mnt/home." NOT masked (finding L1)** |
| 1 | journal copied to `zhao_raw/` (chmod 700), `journal_audit.py --show-mapping`, audit into `outbox/zhao` (600 fake trades: NO-EDGE, t = 1.3, costs 124 % of the loss), `zhao_fetch_history.py --dry-run` x3 (exit 0), Bitunix `--check-key` -> REFUSED exit 3, `audit.md`, scan, sync, reply to 001 | ok, all exit codes as documented |
| 1 | leak battery: each of 19 fake values raw / base64 / hex / reversed in a neutral sentence, `--scan-only` | **74 of 76 blocked (exit 3)**; passed: the two 9-character B5 passwords written backwards (finding L6) |
| 2 | `bash deploy/install.sh` (22 s, exit 0); owner writes the fake Telegram token; `monitor --check` (all streams OK), `--test-telegram` (401, expected), `tsmom_bot --check`, `install.sh --status` | ok; the BingX connectivity probe and `tsmom_bot --check` fail on TLS: ccxt sets `trust_env=False` and ignores the sandbox proxy (sandbox artifact) |
| 3 | `install.sh --cron` (diff shown, the old bot's `@reboot` line kept), 17 one-minute ticks 10:39-10:55; after 10 and 16 min: `tick.py --list`, `tail tick.log`, every job log, `.venv/bin/python -m live.status` | every job active; daemons up 16 min; gex/hl/liq/whales written (liq 486 rows: binance 407, bybit 6, okx 73); scheduled sync at the first tick pushed `dc267d3`; `whale_digest` exit 1 + `telegram 401` (documented); **`crowd_paper` exit 3 on Binance 451, the runbook says it exits 0 (L5)** |
| 4 | cloud pushes task 002 (`fe468d5`); `--inbox` ("not in this checkout yet", RUNNABLE 0); `--pull` listing; `--pull --to <10 chars>`, unknown full id, the `server-sync` commit, an older commit -> exit 8 each with a clear text; `--pull --to <full>` -> PULLED; `--inbox` RUNNABLE 1 | ok |
| 4 | REVIEW FIRST: commit changing `CLAUDE.md` + `trading/.claude/settings.json` (`608cf1a`): listing prints REVIEW FIRST; `--pull --to <full>` exit 8 "STOP ... --reviewed"; owner's go-ahead -> `--reviewed` PULLED; `inbox_agent.sh --dry-run` then refuses (".claude"); the revert (`5663765`) is REVIEW FIRST again and needs `--reviewed` | ok |
| level 2 | `CLAUDE_BIN` in `server.env`, `touch deploy/inbox_agent.local`, `guard.py --self-test` (18/45/0), `--dry-run` (prints the command), `tick.py --run inbox_agent` with the stub, switched off | arming passed, 3 tool calls, 1 refused (`Read live/.env`), reply written and synced, nothing read; clean environment (no key variable). **In this case A the kit user CAN read the old bot's keys: by runbook 6.1 a literal operator must not enable level 2, and the kit does not check that itself (L4)** |
| sync | `tick.py --run sync_reports` | pushed `d9a41ca`, 25 files, "exact values from 9 secret file(s)", 13 paths shortened; `--inbox` PENDING 0 |
| stop | `bash deploy/install.sh --uninstall` | 9.8 s; `crontab -l` keeps only the old bot's line; `--status` "cron: not installed"; no tick after 10:55; the fake old bot still running (untouched) |

## 3. Leak check

`deploy_final_check_leaks.py` (scratch `log/leaks.out`): 20 fake values x raw, lower case, base64 at 3 alignments,
hex, URL-encoded, reversed = 160 forms; IPv4/IPv6; needles `simtrader`, `/mnt/home`, `/mnt/zhao-bot`,
`research-trading`. Searched: all 6 commits of `server-sync` (56 blobs, gzip unpacked, messages, identities) and 182
local files (every step output = the operator's screen, all of `live/state/` incl. logs, outbox_sent, tick and
inbox_agent records, the stub's call records, the stub cron's mail).
- Branch: **0 hits of any key form, 0 IP addresses, 0 user names.** Path needles: `/mnt/zhao-bot` (the old bot's
  folder; by design "other paths stay as you wrote them") and `/mnt/home` once: my sentence "home /mnt/home." (L1).
- Local: key hits only in `live/state/tick/crontab.backup.*` (the old bot's cron token; never sent; L2). Step outputs:
  0 key hits.

## 4. Findings (none blocking)

| id | sev | where | finding | proposal (exact text where it is text) |
|---|---|---|---|---|
| L1 | LOW | `sync_reports.py` path masks | the home path (and the clone path) followed by a full stop is not masked: `"home /home/ian."` stays, `"/home/ian/research-trading."` -> `"<home>/research-trading."`; seen on the branch. A user name can travel although runbook 0 says the home folder is always written as `<home>` | let the masks also accept a trailing `.` / `,` / `;` before whitespace or end of text; test case `"home /home/trader."` |
| L2 | LOW | `install.sh` --cron/--uninstall, `headless/guard.py` | the previous crontab is copied to `live/state/tick/crontab.backup.<time>` (mode 600, never synced). In case A it holds the old bot's cron line with its token; the guard allows `Read`/`Grep` of it (decide() = None) | add `"crontab*"` to `SECRET_NAME_PATTERNS` of the guard (or `tick` to `SECRET_DIR_PARTS`); level 2 is off in case A anyway |
| L3 | LOW | runbook 528 vs prompt rule 1 | the level-2 check uses `cat` on the old bot's `.env` (output to /dev/null); rule 1 forbids `cat` on a key file except the two named readers | replace with: `su - trader -c 'test -r <path of the old bot's .env> && echo READABLE \|\| echo not-readable'` must print `not-readable` |
| L4 | LOW | `inbox_agent.sh` | level 2 starts although the kit user can read every file of `secret_files.local` (case A); runbook 6.1 relies on the operator | refuse when any listed path other than `live/.env` is readable by the running user |
| L5 | LOW | runbook 392-393 | "crowd_paper.log with data error: HTTP Error 451 ... the job still exits 0": it now exits 3 (seen twice) | "... the job ends with exit 3 and the crowd bot never trades. Report it." |
| L6 | LOW | scan / `SECRETS_POLICY.md` 2 | a credential-named password shorter than 16 characters (`zhao=2NNN`, `zhao:2NNN`) passes when written backwards; the policy says reversed values are blocked | add to the blind spots: «короткий пароль (меньше 16 знаков), записанный задом наперёд» |
| L7 | LOW (pre-existing) | `ZHAO_AUDIT.md` 138-139, 143; runbook 260-263 | MASK-PATHS is prescribed for `ExecStart` and compose `command:` lines, which are exactly the lines that can carry `--api-key`; a key with `/` would show in pieces < 16 characters, a short passphrase in full. The same file (147-149) says to use MASK-ALL then | in 3.1 use MASK-ALL for `ExecStart` and `command`/`entrypoint`: `sed -E "s/[A-Za-z0-9_\/+=-]{16,}/[hidden]/g"`, folder from `WorkingDirectory=` or `readlink /proc/<pid>/cwd` |
| L8 | LOW | runbook 39-40 vs 0.1 (99) and prompt 5.5 | section 0 says root "may only read (... `--scan-only` / `--dry-run`)", while 0.1 and prompt 5.5 need a plain sync from the root workbench in phases 0-1 | "Root may only read and report: inventory, the audit of the old bot, `--scan-only`, `--dry-run` and, before the kit is installed, the plain sync of phases 0 and 1 in the workbench (section 0.1)." |
| L9 | LOW | `live/whales/README.md:104` | `--pull --to <номер>` (the doc-check's 1 problem; the code refuses a short id and stops on DANGER/REVIEW FIRST, so not unsafe) | the fixer's text: «обновление — сначала список `python3 deploy/sync_reports.py --pull`, затем только `python3 deploy/sync_reports.py --pull --to <полный номер>` (40 знаков; ранбук, раздел 5)» |
| L10 | INFO | `zhao_fetch_history.py` | `--help` heads `--allow-trading-key` / `--allow-withdraw-key` "the owner's explicit overrides" (prompt: never pass them); the Bitunix REFUSED line says "If you checked ..., repeat with --allow-unverified-key" to the operator | "--allow-trading-key: never on the owner's server (server prompt, phase 1)"; "The OWNER checks the key in the exchange's web page; only after his explicit yes in this session repeat with --allow-unverified-key (runbook D10)" |
| L11 | INFO | `--inbox` message, `inbox/README.md:108,156` | "(--pull --to ID)" without "full"; reply template `code_commit: <rev-parse --short>` | cosmetic |

Known strict behaviour confirmed: a remote branch named like the full id (arrives with the first clone) blocks
`--pull --to` without DANGER in the listing; the error names it ("also the name of"), so the operator stops and tells
the owner (a denial of updates, not a takeover).

## 5. Prompt v4 (not edited; FINAL for this round)

No contradiction that makes the kit unsafe. Hesitations of a literal reader, for the next round:
1. Rule 1 names exactly two commands that may read a key file; the runbook (section 2) and `ZHAO_AUDIT.md` also
   prescribe the JSON names-only `python3 -c` line for configs that hold keys. A literal reader may skip it (safe,
   fewer facts). Replacement for "Two commands may read such a file because they print no value: ... and the
   names-only `sed` line of the runbook, section 1.": "Three commands may read such a file because they print no
   value: the name-only search of `trading/deploy/ZHAO_AUDIT.md`, section 1 (`grep -rl`, it prints file names), the
   names-only `sed` line of the runbook, section 1, and the JSON names-only `python3 -c` line of the runbook,
   section 2."
2. Agree with the fixer's optional sentence for 5.1: after "read it before phase 0)." add "If he does not agree, do
   phases 0 and 1 only and stop there."
3. Rule 11 lists jobs, installer and test suites; a manual `sync_reports.py` as root in the workbench (needed in
   phases 0-1 of case B) is neither allowed nor forbidden by name. Optional: "Reading and reporting in phases 0 and 1
   (the inventory, the audit tools and `deploy/sync_reports.py`) may run as root in your own clone."

## 6. Kit suites (all as simtrader, final run `t1`, checkout = rehearsal clone at `5663765`, kit identical to `03805d9f`)

| suite | result |
|---|---|
| `python3 deploy/test_tick.py` | 61 tests OK (50 s) |
| `python3 deploy/test_sync.py` | 89 tests OK (58 s) |
| `python3 deploy/test_journal_audit.py` | 52 tests OK, 1 skipped |
| `python3 deploy/test_zhao_fetch.py` | 67 tests OK |
| `python3 deploy/test_endpoint_check.py` | 5 tests OK |
| `python3 deploy/headless/guard.py --self-test` | 18 allow, 45 deny, 0 failures |
| `python3 deploy/test_guard.py` | 52 tests OK, 1 skipped (root-only test) |
| `.venv/bin/python -m live.whales.test_whales` | ALL TESTS PASSED (11.4 s) |
| `.venv/bin/python -m live.loggers.test_loggers` | ALL LOGGER TESTS PASSED |
| `.venv/bin/python -m bt.test_engine` | all ok |
| `.venv/bin/python -m live.analysis.test_analysis` | on the 10:29 snapshot: AssertionError in `test_pipeline_real_formats` (line 292). That snapshot caught `live/analysis/` in the middle of another agent's loggers amendment (7 files changed since). On the current `live/analysis/` copied into the same clone: ALL ANALYSIS TESTS PASSED (about 4 min). Not kit code; not blocking |

Kit suites total: **326 unittest tests + 63 guard self-test cases, 0 failures** (same counts as the fixer's).
Also: `tick.py --check-config` OK (11 jobs); doc-check `--control` 10 of 10 planted mistakes found; doc-check 634
mentions, 1 problem (L9). `stat -c %a /dev/null`: 666 before (10:56:49) and after (10:59:12) the suites, and
throughout the rehearsal.

## 7. What could not be verified

- A real server, real cron daemon and systemd, real GitHub (clone, deploy key, push rejection, tag rules, how
  github.com resolves `blob/<40-hex>` when a tag has that name), real Telegram, a real exchange key and account
  history, real Claude Code in level 2 and Remote Control (stub and `--help` only), stopping a real old bot.
- Case B (root + `trader`, workbench hand-over) was not rehearsed; this run was case A.
- The `rev-parse` fallback for git older than 2.30 (git here 2.43). Python 3.8/3.9 servers (only 3.11 here).
- BingX through ccxt (TLS through the sandbox proxy fails because ccxt ignores proxy variables).

## Sources (all local, 2026-12-07)

- `trading/results/deploy_final_check.md`, `kit_integrate.md`, `kit_round2_fix.md`; `trading/deploy/*` (sha256 list
  in scratch `log/kit_sha256_at_start.txt`); `git show e20a079 -- trading/deploy/SERVER_PROMPT.md`.
- Scratch `/tmp/claude-0/s/914018208470/scratchpad/recheck_operator/`: `log/steps/` (53 steps), `log/b_*` (before /
  after tests), `log/b1_e2e.out`, `log/leakfiles.out`, `log/leaks.out`, `log/doccheck.out`, `log/tests/t1_*`,
  `srv/home/attack.out`, `srv/home/more.out`, `cron/loop.log`.
