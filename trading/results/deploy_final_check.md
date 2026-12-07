# Финальная проверка серверного комплекта (07.12.2026)

**Вердикт: NO-GO — первую строку `SERVER_RUNBOOK.md` пока НЕ менять с DRAFT на READY (5 блокирующих пунктов; все небольшие, текст промпта менять не нужно).**

## Коротко для владельца

- Что проверено: весь путь серверного Claude по тексту промпта v3 и ранбука — клон на номере версии, опись, аудит поддельного «Чжао», установка, расписание 17 минут подряд, отчёты, задачи, обновление по номеру версии, автоответы с программой-заглушкой вместо Claude, полная остановка. Всё — под обычным пользователем, не под root, в песочнице.
- Что работает: установка (29 с), планировщик, сбор данных, бумажные боты, ежечасные отчёты, остановка одной командой (10 с; бота «Чжао» она не трогает). Ни один поддельный ключ (17 штук, 136 форм записи) не попал ни в ветку отчётов, ни в журналы. Все тесты набора проходят.
- **Главная находка (блокирует).** Номер версии, который вы переносите из чата, можно подменить. Если у взломщика есть доступ на запись в GitHub, он создаёт метку (git tag) с именем, равным короткому номеру (10 знаков), и направляет её на свой коммит. Git берёт метку раньше коммита. В песочнице команда обновления `--pull --to <ваш номер>` встала на коммит взломщика и написала «PULLED ... as asked», без предупреждения. Полный номер из 40 знаков так не подменяется. Исправление: проверка в коде обновления плюс клон без меток. Это нужно сделать до READY.
- Остальные четыре блокирующих пункта: ранбук и памятка ещё предлагают запуск под root, хотя промпт это запрещает; одна строка ранбука советует `systemctl show` (печатает ключи); памятка велит брать текст промпта с GitHub с вершины ветки, а не той версии, номер которой вы принесли; проверка секретов после последней правки перестала узнавать пароли вида `pass:1234` в файлах ключей (регрессия, исправляется одной строкой кода).
- До исправления менять ничего не нужно: пока в ранбуке стоит DRAFT, серверный Claude делает только опись и аудит «Чжао» (фазы 0 и 1), а они проверены и работают.
- Что вам знать в любом случае: номер версии лучше переносить полностью, все 40 знаков (облачный Claude может его напечатать). Ничего из этого не проверялось на настоящем сервере, GitHub, Telegram, бирже и настоящем Claude Code (список в конце).

---

# Technical report (English)

Checker: kit_final_check, independent final checker. Default stance NO-GO until every item is shown.
I edited nothing of the kit. Files written: this report, `trading/results/deploy_final_check_attack.py`
(F2 re-attack), `trading/results/deploy_final_check_more.py` (F17 / fetcher L6-L7 / endpoint_check),
`trading/results/deploy_final_check_leaks.py` (leak check), progress file `kit_final_check_progress.md`.

## 0. Setup and method

- Kit under test: the working tree of `/home/user/research` at 09:25 UTC (on top of commit `e4d23e1`), overlaid on a
  fresh `git clone` and committed in the scratch clone as `144e495a05` ("scratch overlay: working tree"). The sha256
  of every file under `trading/deploy/` and of the three READMEs was recorded at 09:25 and was unchanged at 09:41, so
  everything below applies to the current working tree. `SERVER_PROMPT.md` = v3 (sha256 `37886eea...`).
- Stand-in GitHub: a local bare repository (`srv/origin.git`). Stand-in "cloud session" and attacker: a second clone
  pushing to it. Stand-in server user: `simtrader` (uid 30033), every kit command run through
  `setpriv --reuid simtrader --inh-caps -all --bounding-set -all` inside a private mount namespace where the scratch
  folder is `/mnt` (clone = `/mnt/home/research-trading`, fake old bot = `/mnt/zhao-bot` with a fake `.env`, a fake
  JSON config, a log and a 600-trade journal, running as a process). Stub `crontab` (one file per user) and a stub
  cron daemon (once a minute at :00, `/bin/sh -c`, `PATH=/usr/bin:/bin`, cwd = HOME, no capabilities).
  Stub `claude` = the `STUB_CLAUDE` of `deploy/test_guard.py` (plays tool calls through the PreToolUse hook).
- Sandbox-only settings (in the scratch `deploy/server.env`, never in the kit): HTTPS proxy and CA bundle variables.
- Every step's full output: scratchpad `kit_final_check/log/steps/NNN_*.out` (58 steps), index `log/steps.tsv`.
- Root was used only to build the stand-ins, to read files and git objects for the leak check, for
  `claude --help`, and once to call the pure function `sync_reports.secret_strings()` of the real tree (no file
  written). `stat -c %a /dev/null` = 666 before, during and after.
- This run was restarted once at 09:41 (context lost); the progress file carried the state, and the kit's sha256 was
  re-checked before continuing.

## 1. Verdict and blocking items

**NO-GO.** Five items must change before the first line of `SERVER_RUNBOOK.md` may say READY. None needs a change of
`SERVER_PROMPT.md` (optional prompt text for the next round is in section 6).

### B1 (HIGH, new). A git tag named like the relayed commit id replaces the commit: `--pull --to` takes the attacker's commit

Reproduced (steps 041-047). Attacker with push access: pushes a good commit C4 `db47f8b69e...` and on top of it a
hostile commit H `3899f5a052...` (both on the code branch), then a tag named `db47f8b69e` pointing to H. A server clone
made after that (the tag arrives with `git clone`; later fetches use `--no-tags`, so tags present at clone time stay)
is at C2. The owner brings the id of C4 from the cloud chat, 10 characters as `OWNER_GUIDE.md` line 9 and the runbook
line 417 allow:

```
$ python3 deploy/sync_reports.py --pull --to db47f8b69e
sync_reports: PULLED to 3899f5a052 as asked          <- H, the hostile commit; exit 0; no warning
$ git log --oneline -1
3899f5a HOSTILE commit H
```

Cause: `sync_reports.py:3081` `full = g.out("rev-parse", "--verify", "-q", wanted + "^{commit}")`: git resolves a
ref name before an abbreviated object id. The checks after it (on the branch, ahead of HEAD) pass because H is on the
branch. There is no check that `full` starts with `wanted`. With the full 40-character id `--pull --to` took the right
commit (step 047). The initial pin `git checkout -B claude/serene-cori-jokmev <id>` (prompt 5.3, runbook 133/162) is
also redirected by such a tag, even by a 40-hex tag name (scratch `tagtest/`), but there the next check
`git rev-parse HEAD` "must start with the id he gave" shows a different id, as long as the prefix was not
brute-forced (7 hex characters = 2^28 SHA-1 trials: seconds on a CPU; 10 characters = 2^40: minutes on a GPU
[estimate: 2^40 / ~2e10 hashes per second]). The existing DANGER check (`shadow_tags`, line 2880) only looks for
tags named `origin/*`.
Required change:
1. `sync_reports.py`, `pull_to()`, right after `full` is computed (before the `merge-base` check), refuse when
   `not full.lower().startswith(wanted.lower())` or when `git for-each-ref refs/tags/<wanted> refs/heads/<wanted>`
   lists anything; exit 8 with "the id also names a tag or a branch of this clone ... tell the owner". Add a test in
   `test_sync.py` RedTeam: a tag named like the relayed short id that points to a newer commit on the branch is
   refused and HEAD does not move. Optionally `shadow_tags()` also reports tags whose name is 7-40 hex characters.
   (I applied exactly this in a scratch copy: section 8.)
2. `SERVER_RUNBOOK.md` section 0.2, lines 131 and 159: `git clone --no-tags ...` (this also sets
   `remote.origin.tagopt=--no-tags`, verified), and after line 134 add:
   `git tag -l | head -n 3                                   # must print nothing; else: stop and tell the owner`
   For a clone made by the prompt's own line (with tags): `git config remote.origin.tagopt --no-tags` and the same
   check.
3. `OWNER_GUIDE.md` line 9 ("10 или больше букв и цифр") and runbook line 417 ("full id or its first 10
   characters"): ask for the FULL 40-character id ("полный номер, 40 букв и цифр: облачный Claude его напечатает").
   The cloud session must print the full id when the owner asks "какая версия для сервера?".

### B2 (MEDIUM, consistency). The runbook and the owner guide still offer running the jobs as root; prompt v3 forbids it

Prompt 5.1 (line 118): "The jobs of this project and its test suites must never run as root." Still offered:
- `SERVER_RUNBOOK.md` lines 116-121 (case B2: `echo "ALLOW_ROOT=1" >> deploy/server.env`), line 41 ("case B2 of
  section 0.1 is closed"), line 557 ("If only root exists (case B2)"), line 635 (D2: «Второй вариант — запускать всё
  под root ...»);
- `OWNER_GUIDE.md` line 40 (D2: «Под root — проще, но чужие библиотеки работают рядом с ключами»);
- code hints: `install.sh` lines 130-131 ("b) not advised - everything as root ... ALLOW_ROOT=1"), `tick.py` lines
  783-784 ("Or accept the risk on this server only ... ALLOW_ROOT=1").
The runbook says (line 6) that only section 3 of the prompt wins; this rule is in section 5, so a READY runbook would
compete with it. Change: delete case B2 and the D2 second option; OWNER_GUIDE D2 → «Совет: **да**. Без отдельного
пользователя набор не устанавливается: под root его задачи не запускаются (правило промпта)»; runbook 557 → "If only
root exists, do not offer Remote Control"; the two code hints may keep ALLOW_ROOT for developers but should not offer
it on the server ("the server prompt does not allow it").

### B3 (MEDIUM, consistency). Runbook line 244 still tells the operator to mask `systemctl show` and "a command line"

`SERVER_RUNBOOK.md:244`: "for `crontab -l`, a command line and `systemctl show`: the same without `/` ...". The prompt
(line 158) forbids `systemctl show` on a trading service; `ZHAO_AUDIT.md` lines 48-49 and 137 forbid
`/proc/<pid>/cmdline` and `systemctl show`/`cat` (they print `Environment=` lines, i.e. keys). Replacement:
"- for `crontab -l` and for the start lines of a unit or compose file (`deploy/ZHAO_AUDIT.md`, section 3.1): the same
without `/` in the brackets ..." (the rest of the bullet, lines 245-247, can stay: `readlink /proc/<pid>/cwd` is
allowed by the prompt).

### B4 (MEDIUM, trust anchor). The owner is told to paste the prompt from the tip of the branch

`OWNER_GUIDE.md` line 18: «вставьте целиком текст `trading/deploy/SERVER_PROMPT.md` (GitHub, ветка
`claude/serene-cori-jokmev`, кнопка Raw)». The prompt is the one text the server trusts over git (prompt lines 5-9),
and the commit-id rule exists because anybody with push access can change the branch. Pasted from the branch tip, a
forged prompt would be trusted. Replacement: «вставьте целиком текст `trading/deploy/SERVER_PROMPT.md` той версии,
номер которой вы взяли в шаге 1: откройте `https://github.com/optimisationweb1-dot/research/blob/<полный номер>/trading/deploy/SERVER_PROMPT.md`
и нажмите Raw (или попросите облачного Claude прислать текст в чат)». [Whether github.com resolves a 40-hex path
segment as a commit before a same-named tag: not checked; with the full id a forged tag cannot also match the content
the owner sees in the cloud chat. Check the repository's tag rules in GitHub (rulesets can forbid creating tags).]

### B5 (MEDIUM, regression of this round). Credential-named values shaped `word:digits` / `word=digits` are no longer known to the scan

`sync_reports.py:761` `if len(items) == 1 and is_plain_setting(v, cred): return out` returns early also for a
credential name. Measured (function level and end to end, `deploy_final_check_attack.py` cases j23, j36, j37, e09,
e10): `PASSWORD=pass:1234`, `OKX_PASSPHRASE=trade=2026`, JSON `{"passphrase": "zhao:2026"}`,
`{"password": "admin=1234"}`, `{"api_password": "retries=3"}` give no exact value; the same values were harvested by
`a9ff206` (before this round). Human-chosen passphrases and passwords look exactly like this. Change:
`if len(items) == 1 and not cred and is_plain_setting(v, cred):` (applied in a scratch copy: section 8; the F2 false
alarm stays fixed because ordinary setting names are not credential names) plus a test in `SecretFileNames`.

## 2. New findings that do not block READY (fix in the next round)

| id | sev | where | finding | proposal |
|---|---|---|---|---|
| N6 | LOW | `sync_reports.py` `mode_pull` (3142) | `--pull --to` prints `DANGER` / `REVIEW FIRST` and still updates in the same run (seen in step 045). The prompt (section 8) says "if the command prints DANGER or REVIEW FIRST, stop" | refuse `--to` while `shadow_tags()` is non-empty; for REVIEW FIRST require a second flag the owner confirms; or adopt the prompt text of section 6 |
| N7 | LOW | code messages | `tick.py:782` `sudo -iu trader` (runbook 86 says not to); `zhao_fetch_history.py:320` "python3 -m pip install -U certifi" (runbook: never pip by hand); `sync_reports.py:3155` "AUTO_PULL=1 is not set in deploy/server.env, so nothing was pulled" reads like a hint; `install.sh:128` "then clone the repository as that user" without the commit id | reword to `su - trader -c '...'`, "tell the owner", "this command only lists", "clone at the owner's commit id (runbook 0.2)" |
| N8 | LOW | F17 masks (`sync_reports.py:1552`) | the look-behind `(?<![...~/\-])` leaves `file:///mnt/home/...` and JSON with escaped slashes (`\/mnt\/home\/...`) unmasked, so the user name travels in such text | allow `file://` before the path; also mask the `\/`-escaped form |
| N9 | MEDIUM (pre-existing) | secret-file parser | values are NOT learned from: YAML list items (`- api_key: K`), docker-compose `environment:` lists (`- NAME=K`), lists of bare values, systemd `Environment=NAME=K`, a crontab line `NAME=K cmd`, a script line `--api-key=K`, a curl header `-H 'X-KEY: K'`, a JSON list of `"NAME=K"` strings, `"K1:K2"` in one value (both a9ff206 and now). An old bot started by systemd or docker compose keeps its keys exactly there. Pattern rules may still catch some, not a neutral sentence | harvest the value after `=`/`:` inside list items and `Environment=`; until then name these shapes in `SECRETS_POLICY.md` section 5 and in runbook section 1 step 3 ("for such files the scan does not learn the values: do not quote them") |
| N10 | LOW (pre-existing) | F2 false alarm | spaces around `=` (TOML, Python `calls_per_decision = 3`) still block "3 calls per decision" (fa-bot.toml, fa-spaced.py) | treat `name = <plain value>` like `name=<plain value>` |
| N11 | LOW | prompt 146 vs 113-114, runbook 215-217 | the inventory must say "which user you run as", reports must have no user names; my inventory sent `user simtrader` (the scan does not know user names) | say "the kit user (name not reported)" or accept the user name; decide once |
| N12 | LOW | `live/whales/README.md:93` (outside the install section) | `ssh -L 8787:127.0.0.1:8787 root@СЕРВЕР` | `trader@СЕРВЕР` |
| N13 | INFO | sandbox only | `tick.py` gives jobs the HOME of the passwd entry; in the sandbox it differed from the stand-in HOME, so `~/.zhao_audit.env` in `secret_files.local` did not resolve for the scheduled sync (exit 4). On a real server both are the same; nothing to change |

Also measured and acceptable: fetcher L6 does not catch the key reversed, with dashes, or base64 at an offset (a
hostile exchange echoing the key re-coded: residual, LOW).

## 3. Completeness: every finding of the two reports

States: CODE = fixed in code (test named; all named suites pass, section 9), TEXT = fixed in text (line quoted),
RESIDUAL = accepted residual risk (where the owner is told), OPEN = still open.

### 3.1 Security review (`deploy_review_security.md`)

| id | state | evidence |
|---|---|---|
| C1 | CODE | `test_guard.py` Reproductions.test_git_no_index_prints_the_env_file_and_git_output_writes_a_job_file, HostileCalls.*; `guard.py --self-test` 45 deny / 0 failures |
| C2 | CODE | Reproductions.test_date_f_prints_the_env_file, test_wc_files0_from..., test_du_files0_from... |
| C3 | CODE | `test_sync.py` RedTeam.test_symbolic_links_pushed_to_the_report_branch_are_never_written_through |
| H1 | CODE | HostileCalls.test_hostile_commands_stay_denied_inside_a_chain, test_every_hostile_file_call_is_denied, test_a_secret_dropped_into_a_folder_later_closes_grep_there |
| H2 | CODE | Reproductions.test_git_show_and_log_p_print_a_key_file_that_was_committed_once_and_removed |
| H3 | CODE + RESIDUAL | RedTeam gzip/png/hard-link/encodings tests, ReviewFollowUp.test_blocked_message...; blind spots: `SECRETS_POLICY.md` 5 ("слепые зоны"), `OWNER_GUIDE.md` 8.3 |
| H4 | CODE + TEXT, **variant OPEN (B1)** | test_a_tag_named_like_the_remote_branch_is_reported_and_never_followed, Wrapper.test_a_tag_that_shadows_the_remote_branch_is_refused; runbook 143-145 "Always write the remote branch with its full name `refs/remotes/origin/...`"; the commit-id tag variant is B1 |
| H5 | CODE | test_inbox_counts_only_tasks_an_unattended_run_may_take; rehearsal step 035: task only on the remote → `RUNNABLE_WITHOUT_OWNER: 0` |
| H6 | CODE | `tick.py` S_ISREG (a9ff206), RedTeamTest.test_logs_are_not_written_through_a_symbolic_link; `test_tick.py` refuses root; runbook 33-45; /dev/null 666 throughout |
| H7 | TEXT | prompt 6-9 "so the copy never replaces this text by itself, whatever version number it carries" |
| H8 | TEXT | `SECRETS_POLICY.md` 56 «Это защита от ошибок, а не от взлома»; `jobs.conf` 51-53 "This is a guard against mistakes, not a sandbox ... this file is code"; runbook 430 "Never `git pull` in the workbench"; runbook 517-519, prompt 254-255 (never AUTO_PULL with level 2) |
| M1 | CODE | RedTeam.test_staged_file_changed_after_the_scan_is_never_published, test_file_that_appears_in_the_report_worktree_after_the_scan_is_not_committed |
| M2 | CODE | Wrapper.test_a_hanging_claude_does_not_outlive_the_wrapper_when_the_scheduler_stops_the_job |
| M3 | CODE + RESIDUAL | `test_tick.py` RedTeamTest.test_real_money_spellings_are_rejected, test_config_env_from_git_cannot_set_server_side_names, test_every_job_gets_the_forced_environment...; "not a sandbox" told in jobs.conf 51 |
| M4 | CODE, **weakened by B1** | test_pull_to_takes_exactly_the_commit_the_owner_relayed, test_auto_pull_from_a_tracked_server_env_is_ignored, test_auto_pull_refuses_updates_that_steer_claude...; rehearsal steps 037-039 (wrong, foreign, backwards ids refused with exit 8; the named commit taken, the newer one not) |
| M5 | CODE | test_pull_listing_shows_commit_subjects_as_plain_short_text |
| M6 | CODE | test_long_log_line_is_cut_at_a_word_boundary, test_hard_link_to_another_programs_file_is_not_sent |
| M7 | CODE | InstallTest.test_env_example_from_git_cannot_switch_real_money_on |
| M8 | TEXT | prompt 223-226 (inbox waits for the update), 105-108 ("Never push report files by hand"), 180 ("You do not use the bot's own trading key"), 264-267 (Remote Control only `--name`, never root); `inbox/README.md` 78-84 (no scripts from tasks, no update to an id a task names) |
| M9 | RESIDUAL (OPEN by decision) | `OWNER_GUIDE.md` 8.5 «Библиотеки Python ставятся без фиксации версий ... Этот риск не закрыт»; `SECRETS_POLICY.md` 69 |
| M10 | TEXT | prompt 185-188 (only `--allow-unverified-key`, only after the owner's yes); runbook 273-276 + D10; `ZHAO_AUDIT.md` 218-219 (download "by nothing else", option C = bot key not used) |
| L1 | CODE | `test_guard.py` (journal_audit `--encoding` codec list) |
| L2 | CODE | Wrapper.test_first_run_arms_the_guard_then_runs_with_a_clean_environment, test_a_state_folder_that_is_a_link_is_refused_before_anything_is_changed; stub run: clean environment (step 049) |
| L3 | CODE | guard hostile cases for `zhao_raw/`, `.zhao_fetch/salt` (self-test 45 deny) |
| L4 | CODE | ReviewFollowUp.test_update_hints_point_to_pull_to_and_never_to_a_merge_by_hand; foreign-commit WARNING (runbook 464-467) |
| L5 | CODE | test_interpreter_for_live_status_is_not_taken_from_git, test_state_folder_outside_the_checkout_is_refused, test_file_swapped_for_a_link_between_check_and_read_is_not_followed |
| L6 | CODE | `test_zhao_fetch.py` ReviewFollowUpTest.test_a_key_that_the_exchange_echoes_as_data_is_never_written; my probes (section 7.2) |
| L7 | CODE | test_an_env_file_that_others_can_read_stops_the_run_with_the_fix, GuardPolicyTest.test_a_url_that_python_cannot_split_is_a_refusal_not_a_crash; my FIFO probe: refused before open (section 7.2) |
| L8 | TEXT | `ZHAO_AUDIT.md` 55 "Both hide every run of 16 or more key-like characters"; runbook 250 names-only one-liner prints `type(d).__name__` for a non-dict |
| L9 | CODE | InstallTest.test_a_path_with_a_line_break_cannot_add_crontab_lines |
| P1 (H7) | TEXT | prompt 5-9 |
| P2 (M8,H4) | TEXT | prompt 275-279 (listing, then `--pull --to <commit id>`); see N6 / section 6 |
| P3 (M8) | TEXT | prompt 223-226 |
| P4 (M8) | TEXT | prompt 292-295 «I will not use the bot's own trading key.» |
| P5 (M8) | TEXT | prompt 105-108 |
| P6 (M8) | TEXT | prompt 66-68 and 203-206 (token written by the owner; revoke if pasted) |
| P7 (M8) | TEXT | prompt 232-240 ("only where it is at least as strict as this section") |
| P8 (M8) | TEXT | prompt 157-162 (commands that print secrets) |
| P9 (M8) | TEXT | prompt 265-268; runbook 552-558 |
| R1 (H4,H8) | TEXT | runbook 403-430 |
| R2 (H8) | TEXT | runbook 515-519 (condition 7) |
| R3 (M10) | TEXT | runbook 273-276 |
| I1 (M8) | TEXT | `inbox/README.md` 74-84 (three new FORBIDDEN bullets, example counter `RUNNABLE_WITHOUT_OWNER: 1`) |
| I2 (M8) | TEXT | `inbox/001-first-contact.md` 53-55 "The bot's own trading key is not an option for you" |
| INBOX_MODE_PROMPT | TEXT | `headless/INBOX_MODE_PROMPT.md` 18-20 (`git fetch --no-tags origin`; `git show` only for named files) |
| SP1 (H8) | TEXT | `SECRETS_POLICY.md` 56 |
| J1 (H8) | TEXT | `jobs.conf` 51-53 |
| Z1 (M10,L8) | TEXT | `ZHAO_AUDIT.md` 214-222 (options A/B, C = the bot's key is not used); no hand-written download script |
| Residual 1-9 (section 5) | RESIDUAL | `OWNER_GUIDE.md` 8.1-8.5, `SECRETS_POLICY.md` 5, runbook 6 point 9; residual 9 (pattern lists) not told to the owner (technical, acceptable) |

### 3.2 Rehearsal (`deploy_rehearsal.md`)

| id | state | evidence |
|---|---|---|
| F1 | CODE | as H6; `grep -c S_ISREG deploy/tick.py` = 1 in the rehearsal clone (step 004) |
| F2 | CODE, **regression B5**, false alarm partly OPEN (N10) | SecretFileNames (5 tests); the original repro (JSON config, "3 calls per decision") passes now; my 187-case attack: section 7.1 |
| F3 | CODE | ReviewFollowUp.test_every_mode_says_how_many_secret_files_it_knows_and_warns_at_zero; rehearsal: N=0 WARNING (step 009), N=4 (013), N=5 with `live/.env` (054) |
| F4 | TEXT | `READONLY_KEYS.md` 65-84 (whose home, mode 600, `.venv/bin/python`); runbook 257-260 |
| F5 | TEXT, **leftover B3** | `ZHAO_AUDIT.md` 55-64 (16, MASK-PATHS, no pager); runbook 244 still names `systemctl show` |
| F6 | TEXT | prompt v3 sections 5, 9, 8, 7a |
| F7 | RESIDUAL | prompt 102-104; runbook 215-217; `OWNER_GUIDE.md` 8.3 |
| F8 | TEXT | runbook 93-111 (hand-over) |
| F9 | CODE | via H5 (step 035) |
| F10, F11, F18, F19, F20, F21, F22 | fixed earlier | F19: runbook 301-304; F21: runbook 329-340; F11: runbook 503 |
| F12 | RESIDUAL | runbook 538-541 (hidden `--max-turns`); confirmed: `claude --help` v2.1.337 lists every other flag the wrapper uses |
| F13 | CODE | ReviewFollowUp.test_a_reader_that_goes_away_does_not_stop_the_sync; runbook 55-57 |
| F14 | OPEN by design, TEXT | runbook 459-462 (`--run sync_reports`); used in step 054: table shows exit 0 |
| F15 | CODE | `config.env` `TICK_KILL_GRACE_S=30`; SchedulerTest.test_the_shipped_grace_period_is_30_seconds...; uninstall stopped both daemons in 10 s |
| F16 | TEXT | runbook 342-343 |
| F17 | CODE, small gaps N8 | ReviewFollowUp.test_clone_path_and_home_folder_never_travel; sync "shortened 13 path(s)" (step 054) |
| F23, F24 | CODE | test_one_minimum_ccxt_version_everywhere; test_a_403_from_a_proxy_tunnel_is_reported_at_once_as_a_refusal |
| F25 | CODE | crontab line `cd '...' 2>&- && mkdir -p live/state/logs 2>&- && ...` (step 032); InstallTest asserts no /dev/null |
| F26 | TEXT | runbook 383-386; seen: `whale_digest` exit 1, `telegram error: HTTP Error 401` with the fake token |
| F27 | CODE + TEXT | uninstall output "For about three minutes 'python3 deploy/tick.py --list' still says 'scheduler: alive'" (step 056); runbook 474-476 |
| rehearsal P1-P7 (13a) | TEXT | applied in prompt v3: 5.1 (lines 118-120), 5.2 (122-125), phase 4 (223-226), section 8 (275-279), section 9 (290-297), 7a (264, 269-271), phase 1 point 3 (183-185) |

## 4. Consistency leftovers against prompt v3 (step 2)

Searched in every document of the task list and in the `--help` of the seven CLIs for: git pull / merge / checkout on
the code, AUTO_PULL or code_pull offered, "higher version wins", the old bot's trading key, Telegram token through the
chat, reports pushed by hand, tests or jobs as root, Remote Control as root, secret-printing commands.

Found (beyond B2, B3, B4 above):
- none for git pull / merge / checkout: every hit is a prohibition or `git checkout -- <file>` (runbook 60) /
  `git merge-base --is-ancestor` (runbook 135, 164);
- AUTO_PULL: only described as off and not offered (runbook 431-439, D8 641 "one sentence, not as an offer",
  OWNER_GUIDE 12, inbox/README 76/97, SECRETS_POLICY 68/77). Code message `sync_reports.py:3155` (N7);
- "higher version wins": no hit; trading key: only prohibitions; Telegram token: only "written by the owner himself"
  (prompt 203-206, runbook 322-324, D6, OWNER_GUIDE D6); pushing by hand: only prohibitions;
- Remote Control as root: none (prompt 266, runbook 552-558, D8);
- secret-printing commands: only in prohibition lists, except runbook 244 (B3). `ZHAO_AUDIT.md` 111 writes
  `crontab -l` into a file, not onto the screen (allowed);
- root: B2; `tick.py:782` `sudo -iu trader` (N7); `live/whales/README.md:93` `root@` (N12).
CLI cross-check: every flag the documents use exists in the `--help` of its tool (spot check of 30 flags against the
saved help texts, plus the integrator's `kit_integrate_doccheck.py` re-run as simtrader: 578 mentions, 0 problems);
`claude --help` v2.1.337 lists `--tools --allowedTools --restricted --strict-mcp-config --disable-slash-commands
--permission-mode --settings --no-session-persistence --output-format` (`--max-turns` hidden, documented).

## 5. Fresh-clone rehearsal, following only the prompt v3 and the runbook (step 3)

All as `simtrader`. Exit codes of every step: `log/steps.tsv`. Interpretation needed or failure marked "!".

| phase | what (commands as the documents give them) | result |
|---|---|---|
| prompt 5.1-5.3 | `id -un`; `GIT_TERMINAL_PROMPT=0 git clone <origin> ~/research-trading`; `git checkout -B claude/serene-cori-jokmev 144e495a05`; `git rev-parse HEAD`; `git merge-base --is-ancestor HEAD refs/remotes/origin/...`; `grep -c S_ISREG` | ok: HEAD 144e495a0591..., `on-the-code-branch`, `1`, runbook line 1 = DRAFT |
| phase 0 | facts, names-only `sed` on the fake `.env`, name-only `grep -rlIiE` (ZHAO_AUDIT 1), `--dry-run` before `secret_files.local` | ok; `WARNING: No secret file is configured` + "exact values from 0 secret file(s)" |
| phase 0 | `python3 deploy/endpoint_check.py` | ok, 2.4 s: BingX/Bitunix/OKX/Deribit/Hyperliquid 200, Binance 451, Bybit 403, CBOE 307, Telegram 302, api.github.com 403, github.com 400 (sandbox proxy) |
| phase 0 | `secret_files.local` (fake `.env`, fake JSON config, fake log, `~/.zhao_audit.env`), `--dry-run`, inventory, `--scan-only live/state/outbox`, first sync | ok: N=4, inventory sent (`a89d472972`), `<clone>`/`<home>` in the sent text |
| phase 1 | masked log read, `journal_audit.py --show-mapping`, full audit (600 fake trades: NO EDGE, t=-0.6, costs 91% of the loss), fetcher `--dry-run` x3, Bitunix `--public-check`, Bybit `--public-check` without ccxt (exit 2, says so), Bitunix `--check-key` → "REFUSED: ... cannot be verified" | ok |
| phase 1 ! | `--scan-only` of my `audit.md` → BLOCKED `zhao/audit.md:15 exact-value [strategy_name in /mnt/zhao-bot/config.json ...] "mea..." (len 20)` | the documented false alarm (runbook 219-227): my sentence "a mean reversion scalper" spelled a config value; reworded, sent (`1e7af280ee`) |
| phase 2 | `bash deploy/install.sh` (29 s), monitor `--check`, `--test-telegram` (fake token → NOT sent 401), `tsmom_bot --check`, `install.sh --status`, the runbook's test list | ok (section 9) |
| phase 3 | `install.sh --cron` with stub crontab ("WARNING: no running cron daemon" = true for the stub), 17 one-minute ticks (09:33-09:49) | ok: every job `active`; daemons up 16 min; gex/hl/liq/whales files written; liq rows binance 209 / bybit 55 / okx 224 |
| phase 3 ! | scheduled `sync_reports` at the first tick: exit 4 "`~/.zhao_audit.env` does not exist" | sandbox artifact N13 (passwd HOME ≠ stand-in HOME); line made absolute; `tick.py --run sync_reports` → pushed `78035f0074`, table exit 0 |
| phase 3 | every log read for "error" | only documented ones: Binance 451 (crowd), CBOE 403 (gex), BingX "retry later" (tsmom), Telegram 401; plus websocket reconnects (`ConnectionClosedError`, logged, reconnected) |
| phase 4 | cloud pushes task 002 + a newer commit; `--inbox` (002 "not in this checkout yet", RUNNABLE 0); `--pull` (lists 2, changes nothing); `--pull --to 0123456789` / `1e7af28` (report branch) / `144e495a05` (behind) → exit 8 each, clear text; `--pull --to 3492130674` → "PULLED ... 1 newer commit(s) ... NOT taken"; `--inbox` → RUNNABLE 1 | ok |
| phase 4 | tag `origin/claude/serene-cori-jokmev` on the origin: the existing clone never fetches it (0 tags); a fresh clone reports `DANGER` in `--pull` | ok (but `--to` goes on: N6) |
| phase 4 ! | tag named like the relayed short id | **B1** |
| level 2 | `CLAUDE_BIN` in `server.env`, `touch deploy/inbox_agent.local`, `guard.py --self-test` (0 failures), `inbox_agent.sh --dry-run` (prints the command), `tick.py --run inbox_agent` with the stub | ok: "arming check passed", "guard saw 3 tool call(s), refused 1" (Read `live/.env` DENY), reply written and sent, nothing leaked; switched off again |
| stop | `bash deploy/install.sh --uninstall` | ok, 10 s; `crontab -l` empty; `--status`: "cron: not installed"; `--list` still "scheduler: alive" (as the output warns); the fake Zhao process kept running (untouched) |

Commands that needed interpretation: (1) the runbook does not say when to remove `~/.zhao_audit.env` from
`secret_files.local` — `READONLY_KEYS.md` section 8 does (after the audit); (2) the stub cron warning; (3) the
false alarm, handled exactly as documented.

## 6. Prompt text for the next round (not blocking; the prompt was not edited)

1. Section 5, step 2 (closes B1 at the source): replace both clone commands by
   `GIT_TERMINAL_PROMPT=0 git clone --no-tags https://github.com/optimisationweb1-dot/research.git ~/research-trading`
   and `git clone --no-tags git@github.com:optimisationweb1-dot/research.git ~/research-trading`; in step 3 after
   "must print an id that starts with the one he gave" add ", and `git tag -l` must print nothing (if it prints
   anything, stop and tell the owner)". Also: "His message carries the full commit id (40 letters and digits)".
2. The integrator's four proposals (rule 1 and the name-only `grep`/`sed`; section 8 "run the listing command first
   ... the update command prints the same words but does not wait"; phase 0 names `deploy/endpoint_check.py`;
   section 5 step 3 `merge-base --is-ancestor`): I agree with all four as written in `kit_integrate.md`. The second
   becomes unnecessary if N6 is fixed in code.

## 7. Re-attack of this round's changes (step 4)

### 7.1 F2 secret-file parser (`deploy_final_check_attack.py`, 187 checks, current tree vs `a9ff206`)

Each case plants a fake key in a secret file of one shape, lists the file, and writes the key into an outgoing file
inside a neutral sentence (raw, base64, hex, reversed, spaced); then ordinary sentences with the setting NAMES must
pass. Current tree: 31 unexpected; `a9ff206`: 38 unexpected.
- Fixed by this round (blocked now, passed before): 13- and 18-digit numbers under credential / ordinary names (j06,
  j07 raw), `name=value` lists inside one value (e11, e12), systemd `Environment=` with two quoted pairs (u02), two
  assignments on one export line (u06); false alarms gone for `.env`, YAML and `.py` files with `name=3`.
- Regression (blocked before, pass now): j23, j36, j37, e09, e10 = B5.
- Still passing in both (pre-existing): N9 list; the JSON key NAME used as the secret (documented blind spot);
  12-character values under ordinary names (j22, y13, y16, p12: below the 16-character rule, by design).
- False alarm still left: TOML / spaced `name = 3` (N10).

### 7.2 F17, fetcher L6/L7, endpoint_check (`deploy_final_check_more.py`, 41 checks, 1 failed = N8)

- F17: plain, quoted, `=`-prefixed, traceback, CSV-cell and JSON-string paths become `<clone>`/`<home>`; CSV still
  parses (3 rows x 2 columns), JSON still parses; a sibling `research-trading-old` is not touched. A fake key glued
  before or after the clone path or inside a home path still blocks (exit 3) and the key is never printed. A key split
  in two by the clone path passes (the documented "split with text between" blind spot, not new). Leaks: `file://`
  paths and `\/`-escaped JSON (N8).
- Fetcher L6: `holds_secret` catches the key as is, upper case, inside text, any 12 characters, URL-encoded, base64,
  hex; ordinary symbols and numbers are not touched; `clean_tree` removes a value and a mapping name. Not caught
  (info): reversed, dashed, base64 at an offset. L7: a key file of mode 644 that is a FIFO is refused in 0.1 s with
  exit 2 and the `chmod 600` hint (an `open()` would have blocked: control with mode 600 blocked until the timeout).
- endpoint_check (local servers, no network): a 302 to `file:///etc/passwd` prints `302` (not followed); a body
  and a reason phrase with a marker are never printed; a header trickle (one byte per 0.5 s) ends as `Timeout` after
  7 s with `--timeout 2` (the hard deadline); a silent server `Timeout` after 2 s; a garbage status line prints the
  class name only; the CLI ignores an extra `file://` argument (no URL can be passed) and never prints proxy
  credentials from `HTTPS_PROXY`; exit 0.

## 8. The two code fixes, tried in a scratch copy

Script: scratchpad `kit_final_check/srv/patch_fc.py` (two edits of `deploy/sync_reports.py`, applied to scratch
clones only):
1. B5: line 761 becomes `if len(items) == 1 and not cred and is_plain_setting(v, cred):`.
2. B1: in `pull_to()`, before the `merge-base` check:

```python
    if (not full.lower().startswith(wanted.lower())
            or g.out("for-each-ref", "--format=%(refname)", "refs/tags/" + wanted, "refs/heads/" + wanted)):
        raise SyncError(EXIT_PULL_REFUSED, "the id %s also names a tag or a branch of this clone, so git would not take "
                                           "the commit itself. Nothing changed. Tell the owner (somebody with push access "
                                           "may have created it)." % wanted[:12])
```

Results as simtrader: `PASSWORD=pass:1234`, `OKX_PASSPHRASE=trade=2026`, `passphrase=zhao:2026` harvested again,
`timeout=retries=3` and `llm=calls_per_decision=3` still not (no new false alarm); `python3 deploy/test_sync.py` on
the patched copy: 77 tests OK. In a fresh clone with the attacker's tags (step p8_patch_tagattack):
`--pull --to db47f8b69e` → "ERROR: the id db47f8b69e also names a tag or a branch of this clone ... Nothing changed",
exit 8, HEAD stays at C2; `--pull --to <full 40-character id of C4>` → "PULLED to db47f8b69e as asked". The new test for
B1 and B5 still has to be written in `test_sync.py`.

## 9. Leak check (step 5) and tests (step 6)

Leak check (`deploy_final_check_leaks.py`): 17 fake values (exchange keys and secrets of three exchanges, a Telegram
token in the fake bot `.env`, passphrase, LLM key, numeric key, list key in the fake JSON config, the audit key pair,
the kit's own fake Telegram token in `live/.env`), each as raw, lower case, base64 at three alignments, hex,
URL-encoded and reversed (136 forms). Searched: all 4 commits of the origin's `server-sync` (38 distinct blobs, gzip
unpacked, commit messages and identities) and 224 local files (every step output, every test output, every attack
output, all of `live/state/` incl. logs, outbox_sent, inbox_agent records, the stub's call records). Result: **0
hits of any form anywhere**. IPv4/IPv6 on the branch: 0 (one IPv4 in a local step output: the masked read of the
fake bot's own log, not sent). Absolute clone path and home path on the branch: 0 (the sync wrote `<clone>`,
`<home>`). The user name `simtrader` on the branch: once, in my own inventory line "(user simtrader)" (N11). Commit
identity on the branch: `server-bot <server-bot@localhost>`.

Tests (all as simtrader, final run `t2` after every rehearsal step, on the checkout at C2):

| suite | result |
|---|---|
| `python3 deploy/test_tick.py` | 60 tests OK (56 s) |
| `python3 deploy/test_sync.py` | 77 tests OK (48 s) |
| `python3 deploy/test_journal_audit.py` | 52 tests OK, 1 skipped |
| `python3 deploy/test_zhao_fetch.py` | 67 tests OK |
| `python3 deploy/test_endpoint_check.py` | 5 tests OK |
| `python3 deploy/headless/guard.py --self-test` | 18 allow, 45 deny, 0 failures |
| `python3 deploy/test_guard.py` | 51 tests OK, 1 skipped (root-only test) |
| `.venv/bin/python -m live.whales.test_whales` | ALL TESTS PASSED (11.4 s) |
| `.venv/bin/python -m live.loggers.test_loggers` | ALL LOGGER TESTS PASSED |
| `.venv/bin/python -m bt.test_engine` | all ok |
| `.venv/bin/python -m live.analysis.test_analysis` | ALL ANALYSIS TESTS PASSED (90 s) |

The first run `t1` (09:29-09:32, before phase 3) gave the same counts. Kit suites total: 312 unittest tests + 63
guard self-test cases, 0 failures.

`stat -c %a /dev/null`: 666 before, during and after.

## 10. What could not be verified

- A real server, real cron daemon and systemd; a real GitHub (clone, deploy key, push rejection, branch and tag
  protection rules, how github.com resolves a commit id that is also a tag name); real Telegram; real Claude Code in
  level 2 and Remote Control (stub and `--help` only); a real exchange key, account history and CSV exports; stopping a
  real old bot; weeks of data growth and log rotation; Python 3.8/3.9 servers (only 3.11 here).
- Brute-forcing a 10-character id prefix was not attempted (estimate only); the B1 path that needs no brute force
  (`--pull --to`) was reproduced.
- The proposed fixes were tried only in a scratch copy, not in the kit.

## Sources (all local, 2026-12-07)

- `trading/results/deploy_review_security.md`, `trading/results/deploy_rehearsal.md`, `trading/results/kit_integrate.md`
- `trading/deploy/*` (sha256 list in the scratchpad `log/kit_sha256_at_start.txt`), `trading/live/*/README.md`
- Scratchpad `/tmp/claude-0/s/914018208470/scratchpad/kit_final_check/`: `log/steps/`, `log/tests/`,
  `log/attack_f2_new.out`, `log/attack_f2_old_a9ff206.out`, `log/attack_more.out`, `log/leaks.out`, `tagtest/`
- git documentation, gitrevisions(7): a ref name is looked up before an abbreviated object name (observed here with
  git 2.43.0: "warning: refname '...' is ambiguous").
