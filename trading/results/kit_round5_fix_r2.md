# Серверный комплект, круг 5, второй проход: правки после перепроверок круга 5 (07.12.2026)

Автор: агент `kit_round5_fix_r2`. Вход:
- `trading/results/recheck5_attack.md` — вердикт NO-GO: блокирует B1-r5, не блокируют N1-r5…N6-r5;
- `trading/results/recheck5_operator.md` — вердикт GO: S1–S12;
- журнал `kit_round5_fix.md`, скрипты кругов 2–5;
- задание оркестратора: общий ключ, публичный репозиторий, решение G4 о базовом коммите.

Формат: пункт → что сделано → тест (до → после). Это журнал инженерных правок, не финансовая и не юридическая консультация.

## Коротко для владельца и оркестратора

- **B1-r5 (блокировал) закрыт: текстом и двумя проверками на сервере.**
  - Факт платформы: облачная сессия до первого ответа выполняет хуки `.claude/settings.json` того коммита, на котором открыта, и читает его `CLAUDE.md`; хуки рабочего дерева срабатывают снова при каждом возобновлении и сжатии. Источник — инструкция навыка `session-start-hook` в этой среде (`/root/.claude/skills/session-start-hook/SKILL.md`, строки 20, 81, 83, 185; прочитана 07.12.2026, [provider docs]).
  - Правило облачного Claude (`deploy/inbox/README.md`, раздел 3, п. 3) теперь говорит:
    - проверка сессии засчитывается, только если сессия ОТКРЫТА на полном номере версии сервера или более старом;
    - сессия знает это извне: первая фраза владельца «Сессия открыта на версии …». Чат набора открыт до базовой версии. reflog — лишь подсказка, его может переписать хук;
    - ни одна сессия не делает checkout, pull, merge, rebase или cherry-pick неучтённых коммитов до конца п. 4;
    - новая сессия для проверки открывается на полном последнем номере, не на ветке.
  - `OWNER_GUIDE` §1 говорит владельцу открыть новую сессию на точной версии и начать её фразой «Сессия открыта на версии …».
  - Сервер теперь сам ловит H01 двумя способами:
    - `--pull` и `--pull --to` называют REVIEW FIRST файл Claude Code (`.claude`, `CLAUDE.md`, `.mcp.json`, `AGENTS.md`), который коммит ВНУТРИ диапазона добавил, а более поздний убрал. Раньше смотрели только итоговый diff;
    - строка «Коммитов: N, файлов: M» (N1-r5): облако даёт её вместе с номером, сервер пересчитывает своим git и при расхождении не обновляется.
  - Модель `results/kit_round5_fix_r2_text.py`: на комплекте начала работы ATTACK=5 SAFE=1, после правок SAFE=5 RESIDUAL=1.
- **Остаток, честно (Y03b).** Хук лежит на другой ветке, на которой открыли сессию, а сессия ошибочно считает, что открыта на номере сервера. Тогда хук может вписать свой код в собственный коммит сессии, в файл, который она и так меняет. Ни один коммит и ни один файл не спрятан, поэтому числа совпадают, и сервер обновление берёт. Закрывается только правилом «открывать сессию, которая даёт номер, на полном номере». Изнутри контейнера проверить это нельзя. Нужна атака с правами root и общим ключом.
- **Не блокирующие — все сделаны:**
  - N1-r5 — строка «Коммитов: N, файлов: M»;
  - N2-r5 — таймаут пробы теперь срабатывает (`run_cmd` убивает всё дерево процессов: 3,0 с вместо 30 с);
  - N3-r5 — проверяются все адреса, куда идёт push;
  - N4-r5 — клон `--no-checkout`, до номера владельца из клона ничего не читать;
  - N5-r5 — см. выше, сделано кодом;
  - N6-r5 / S7 — строка crontab и запуски планировщика с `-s`, `install.sh` с `PYTHONNOUSERSITE=1`;
  - S1–S12 оператора.
- **Тесты.**
  - Каждая правка кода получила тест, который на старом коде падает: `test_sync` +6 (5 FAIL + 1 ERROR), `test_tick` +1 (FAIL).
  - Один старый тест круга 3 (`Round3Pull.test_review_first_is_computed_on_exactly_the_commits_of_the_id`) закреплял ровно дыру H01 («после удаления — тишина»). Его проверка обращена, на старом коде он теперь падает.
  - Всё под `simtrader`: 391 тест unittest и 64 случая guard, 0 провалов.
  - Doccheck 767/0, контроль 125/125. Новые правила на документах начала работы находят 53 проблемы.
- Промпт — **v10**, ранбук — **DRAFT v0.19**. Первая строка по-прежнему DRAFT.
- В строке crontab появился `-s`. У уже установленной строки `install.sh --status` скажет «NOT the line this checkout would install», нужен один `--cron` (D7). Серверов пока нет.

---

## 0. Метод

- Всё, что запускает код комплекта (тесты, сценарии, doccheck, модели), шло под `simtrader` (uid 30033):
  - `setpriv --reuid simtrader --regid simtrader --init-groups --inh-caps -all --ambient-caps -all --bounding-set -all`, `nice 12`, отдельный mount-namespace;
  - помощники `as-sim.sh`, `sync.sh`, `run_suites.sh`, `run_scripts.sh`, `e2e_plant.sh` взяты у `kit_round5_fix`, изменён только `S=`;
  - в `run_scripts.sh` добавлены `results/recheck5_attack.py` и новая модель.
- `stat -c %a /dev/null` = 666 до и после каждого прогона (все отметки в логах — 666).
- Песочница: `/tmp/claude-0/s/914018208470/scratchpad/kit_round5_fix_r2/`.
  - `srv/home/research-trading` — клон `b2c0396` с наложенным рабочим деревом.
  - `srv/before/repo` — комплект на начало работы (`b2c0396` плюс незакоммиченное примечание о `/tmp/cloud_signers.pinned`); туда кладутся новые тесты, doccheck и модель для прогонов «до».
  - `srv/e2e4` — bare-копия реальной истории до `b2c0396`, сервер на `c7d2bca`.
  - Логи: `log/`.
- Под root делались только сборка песочницы, правка текста, `git fetch` из `/home/user/research` в клоны песочницы и чтение файлов.
- GitHub не трогал: ни одного запроса к github.com. Пробы видимости — только к локальным подделкам на 127.0.0.1.
- Коммитов и push в `/home/user/research` не было.
- Не менялись: `STATUS.md`, `CLAUDE.md`, `trading/live|tools|research|strategies/*`, `deploy/cloud_signers` (sha256 до и после: `sha_start.txt` / `sha_end.txt`). Различаются только 13 файлов раздела 2.

## 1. Факты

| Факт | Источник | Проверено здесь |
|---|---|---|
| Хук `SessionStart` из `.claude/settings.json` выполняется «at every session start, resume, clear and compact»; синхронный хук держит первое сообщение; пишет в `$CLAUDE_ENV_FILE`; «once they merge the session start hook into their repo's default branch, all future sessions will use it» | `/root/.claude/skills/session-start-hook/SKILL.md` этой среды, 07.12.2026 [provider docs] | Прочитано. Вживую хук не запускался |
| Контейнер этого чата набора начал работу на `dbf68fe` (detached, 04:50:09 UTC), затем перешёл на `claude/gifted-fermat-4vd028` и `claude/serene-cori-jokmev` | `git reflog` в `/home/user/research` | `dbf68fe` и `3cc406d` — предки HEAD |
| Ни один коммит локальных веток (`--all`) никогда не содержал `.claude`, `.mcp.json`, `CLAUDE.local.md`, `AGENTS.md`; отслеживается только корневой `CLAUDE.md` | `git log --all -- …`, `git ls-files` | Да, на `b2c0396`. Удалённые ветки, которых нет локально, не проверялись |
| Клон `--no-tags --no-checkout`, затем `checkout -B <ветка> <полный номер>` даёт тот же результат, что и раньше (HEAD = номер, `tag -l` пуст, проверка 3 проходит), а до checkout на диске нет ни одного файла | `srv/nocheckout.sh` под simtrader | Да, git 2.43 |
| Общий ключ, публичный репозиторий, решение G4 | задание оркестратора | Не перепроверялись, как велено |

## 2. Пункты: что сделано и чем проверено

«До» — код и документы начала работы с новыми тестами, doccheck и моделью (`log/tests/before6_*`, `log/before6_text.txt`, `log/tests/before_r2_sync.txt`, `log/tests/r2_tick_cron.txt`, `log/before7_round3.txt`). «После» — `log/tests/final2_*`, `log/scripts/final2_*`.

| # | Пункт | Что сделано | Тест: до → после |
|---|---|---|---|
| **B1-r5** | Новая сессия уже выполнила хук коммита, на котором открыта | README, раздел 3, п. 3: вставка (a) атакующего с уточнением. Хуки и `CLAUDE.md` коммита старта. «a session's check counts only if the session STARTED on a commit that holds nothing you have not accounted for: the full last id or an older id the server ran (the chat where the kit was built started before the baseline), never a branch tip». «Know that commit from outside this container» (фраза владельца «Сессия открыта на версии …»; reflog — подсказка). «never check out, pull, merge, rebase or cherry-pick a commit you have not accounted for before point 4 is done». Замена (b): «a NEW cloud session, started on the full last id (not on a branch tip…)», «expect «не от меня» and Recovery», фраза владельцу, если сессию на номере открыть нельзя. Recovery — только сессией, чистой по п. 3. Список «сервер сам останавливается» дополнен файлами Claude Code. `OWNER_GUIDE` §1: текст (c) плюс первая фраза. Промпт §8 и ранбук §5: REVIEW FIRST для файла Claude Code внутри диапазона. Код: `claude_loaded()`, `transient_risks()` в `--pull`, `--pull --to` и AUTO_PULL | Модель `kit_round5_fix_r2_text.py`: **ATTACK=5 SAFE=1 → SAFE=5 RESIDUAL=1** (раздел 3). Doccheck B1-r5 (5 фраз, старая фраза, OWNER, код, промпт/ранбук): на старых документах 11 проблем → 0 (и правило B1-r2 круга 5, переведённое на новую фразу: 1 → 0). `Round5R2Pull.test_a_claude_file_added_and_removed_inside_the_range_stops_the_update`: FAIL → OK. `Round5R2Units.test_claude_files_are_recognised_anywhere`: ERROR → OK. `Round3Pull.test_review_first_is_computed_on_exactly_the_commits_of_the_id`: проверка «тишина после удаления» обращена (она закрепляла H01), старый код FAIL → OK. Реальная история `c7d2bca` → `b2c0396` (13 коммитов): REVIEW FIRST нет, то есть ложной тревоги нет |
| N1-r5 | Внешняя сверка числа коммитов и файлов | README п. 2: «With the id, give the owner the line «Коммитов: N, файлов: M»» (`/usr/bin/git rev-list --count`, `diff --name-only --no-renames \| wc -l`). Промпт §8 и ранбук §5, шаг 1b: сервер считает сам; нет строки — спросить; расхождение — не обновлять. D9: просьба о строке и фраза о расхождении. `OWNER_GUIDE` §1 и D9: пересылать строку вместе с номером | Doccheck N1-r5: 8 проблем → 0. Модель Y01b: облако с обманутым git даёт (1, 1), сервер видит (3, 2) → «no update: counts differ». Y04 (контроль): числа равны, сервер обновился |
| N2-r5 | Таймаут пробы не работал | `run_cmd`: по таймауту `descendants()` (по `/proc`) и SIGKILL всему дереву, потом `communicate(timeout=5)`; если и это не вышло — закрыть каналы. Дерево остаётся в группе процессов задачи, поэтому остановка планировщиком его достаёт: `start_new_session` сознательно не взят. В пробе ещё `-c http.lowSpeedLimit=1 -c http.lowSpeedTime=15` | `Round5R2Units.test_a_time_out_kills_the_whole_process_tree`: FAIL (25,0 с при таймауте 2 с) → OK. `Round5R2Public.test_a_stalled_visibility_check_ends_at_its_time_out`: FAIL (25,2 с) → OK (код 5). `recheck5_attack` V03d: **DOS → SAFE** (3,0 с) |
| N3-r5 | Один «сырой» URL | `push_urls()`: все `pushurl` (или все `url`) как записаны, плюс `git remote get-url --push --all` после `insteadOf`/`pushInsteadOf`. `repo_visibility()` берёт худший итог (public > unknown > offline > private > local) и пишет «the worst of the N URLs». `remote_url_raw()` удалена | `Round5R2Public.test_every_url_a_push_goes_to_is_checked` (V05, V06, контроль local): FAIL (код 6, push ушёл) → OK (код 9, ничего не закоммичено). `recheck5_attack` V05, V06: **NOTE → SAFE** |
| N4-r5 | Клон кладёт на диск кончик ветки | Промпт §5, шаг 2 и ранбук 0.2 (HTTPS и SSH): `git clone --no-tags --no-checkout`. «Until the checkout is at his id, read nothing of the clone». Ранбук 0.2 больше не разрешает `git show` кончика; пояснение к `--no-checkout` | Doccheck N4-r5: 6 проблем → 0. `srv/nocheckout.sh`: проверки 1–3 проходят |
| N5-r5 | `--pull` судит по итоговому diff | Сделано кодом (см. B1-r5). Ранбук §5: «The list judges the NET change of the range, with one addition…», остальные добавленные и удалённые файлы не называются, `git show` облака | Doccheck N5-r5: 1 → 0 |
| N6-r5 / S7 | `tick.py` без `-s` | `install.sh`: `cron_line()` пишет `'<python3>' -s deploy/tick.py`, вверху `export PYTHONNOUSERSITE=1` (все проверки, установка, `--uninstall`). `tick.py`: запуск runner-а `sys.executable -s` (иначе подложенный `usercustomize.py` срабатывал в каждом runner-е — нашёл новый тест). D9: «start every kit command of the old user with `PYTHONNOUSERSITE=1`» | `InstallTest.test_the_cron_line_never_loads_the_users_own_site_packages` (подложенный `usercustomize.py` в `~/.local`; контроль: без `-s` он срабатывает): FAIL → OK. Мутация «runner без `-s`» → FAIL. Doccheck S7: 4 → 0 |
| S1 | Нет запасного пути без чата набора | README п. 1 — текст оператора; `OWNER_GUIDE` §2, шаг 1 — «Номер базовой версии сохраните… не удаляйте чат…» | Doccheck S1: 2 → 0 |
| S2 | Код 9 в фазе 3 | Промпт фаза 3 (скобка оператора); ранбук §4, шаг 3 и пункт FAILING в §5 | Doccheck S2: 2 → 0 |
| S3 | Коммит только ради `/dev/null` | README п. 2: «`<a commit you made in this session>`» и «If you have made no commit in this session, judge the range under point 3 first… never commit only to run this check». Правило G5 круга 4 переведено на новую фразу | Doccheck S3: 1 → 0 (и G5: 1 → 0) |
| S4 | Проверки для самой базовой версии | README п. 1 — текст оператора | Doccheck S4: 1 → 0 |
| S5 | D12 (А) | Ранбук D12: старая строка разрешения, HTTPS-клон без входа → код 6 → D3. `OWNER_GUIDE` D12 (А): «понадобится ключ доступа (D3)…» | Doccheck S5: 1 → 0 |
| S6 | Сессия нового пользователя после D9 | D9 (3): текст оператора; ранбук §1, шаг 5: второй ожидаемый случай `No secret file is configured` | Doccheck S6: 1 → 0 |
| S8 | QUEUED при коде 9 | `--inbox`: «… the next sync sends it, unless the sync answers exit 9: the repository can be read by anyone, D12»; пример в README §2 | `Round5R2Inbox.test_a_queued_reply_says_that_exit_9_keeps_it`: FAIL → OK |
| S9 | `supersedes:` нигде не учитывается | README §1 и §2, п. 1; `headless/INBOX_MODE_PROMPT.md`: старой неотвеченной задаче ответ `refused`, строка `superseded by <id>` | Doccheck S9: 2 → 0 |
| S10 | Большой CSV владельца | 001 и `ZHAO_AUDIT.md`: «ask the owner for one export per month» | Doccheck S10: 2 → 0 |
| S11 | Код 9 «unknown» | Ранбук D12: фраза владельцу «Проверить… не удалось: `<причина>`…» | Doccheck S11: 1 → 0 |
| S12 | Устаревшие числа | «70 of 70» → «the number grows with every commit» (промпт 5.3, ранбук 0.2); README п. 1 без «70 commits, 381 588» | Doccheck S12: 3 → 0 |
| Версии | | Промпт **v10**; ранбук **DRAFT v0.19**, запись в changelog называет prompt v10. Doccheck: `round5r2_problems()`, 26 подсадок; `--no-checkout`, `--no-renames` — в списке чужих флагов | Doccheck 739/0 → **767/0**; `--control` 100/100 → **125/125**; новые правила на старых документах — 53 проблемы |

Изменённые файлы:
- `deploy/sync_reports.py`, `deploy/tick.py`, `deploy/install.sh`;
- тесты `deploy/test_sync.py`, `deploy/test_tick.py`;
- документы `deploy/inbox/README.md`, `deploy/OWNER_GUIDE.md`, `deploy/SERVER_PROMPT.md`, `deploy/SERVER_RUNBOOK.md`, `deploy/ZHAO_AUDIT.md`, `deploy/inbox/001-first-contact.md`, `deploy/headless/INBOX_MODE_PROMPT.md`;
- `results/kit_integrate_doccheck.py`.

Новые: `results/kit_round5_fix_r2_text.py`, этот отчёт, файл прогресса.

## 3. Прогоны (под `simtrader`, 07.12.2026, `/dev/null` 666 до и после каждого)

| Команда (из `trading/`) | База (16:41–16:47) | До: старый код + новые тесты | После, final2 (17:12–17:17) |
|---|---|---|---|
| `deploy/test_sync.py` | 142 OK | 148: **5 FAIL + 1 ERROR** (новые); плюс обращённая проверка Round3Pull — FAIL (`before7_round3.txt`) | **148 OK** |
| `deploy/test_tick.py` | 62 OK | 63: **1 FAIL** (новый) | **63 OK** |
| `test_journal_audit` / `test_zhao_fetch` / `test_endpoint_check` / `test_guard` | 52 (1 пропуск) / 69 / 5 / 54 (1 пропуск) | то же | то же |
| `guard.py --self-test`; `tick.py --check-config`; `bash -n` | 18 / 46 / 0; 11 jobs; OK | то же | то же |
| `kit_integrate_doccheck.py` / `--control` | 739 / 0; 100 из 100 | новые правила на старых документах: **53 проблемы** | **767 / 0; 125 из 125** |
| `kit_round5_fix_r2_text.py` (новый) | — | **ATTACK=5 SAFE=1** | **RESIDUAL=1 SAFE=5** |
| `recheck5_attack.py` | ATTACK=1 DOS=1 NOTE=3 SAFE=8 | — | **ATTACK=1 NOTE=1 SAFE=11** (V03d, V05, V06 → SAFE) |
| `kit_round5_fix_text.py` | SAFE=5 | — | SAFE=5 |
| `recheck4_attack_r2.py` | ATTACK=1 NOTE=1 SAFE=4 | — | то же |
| `kit_round4_fix_r2_text.py` / `recheck4_attack.py` / `kit_round4_fix_text.py` | NOTE=3 SAFE=7 / NOTE=2 SAFE=12 / NOTE=1 SAFE=7 | — | то же |
| `recheck3_attack_r2.py` / `recheck3_attack_sig.py` | ATTACK=3 DOS=2 NOTE=4 SAFE=5 / ATTACK=2 INFO=1 NOTE=2 SAFE=9 | — | то же |
| `recheck_attack_b1` / `kit_round3_fix_b1signed` / `kit_round3_fix_r2_b1text` | DOS=4 NOTE=3 SAFE=10 / DOS=3 NOTE=2 SAFE=12 / SAFE=4 | — | то же |
| `recheck_attack_guard` / `recheck_attack_scan` / `deploy_final_check_attack` / `deploy_final_check_more` | 26/0; 67/19; 187/3; 41/0 | — | то же (прежние описанные слепые зоны) |
| `e2e_plant.sh` (`recheck_operator_plant.py`) | — | — | 9 файлов, по каждому счётчик значений, WARNING для `zhao_bot.py`; `uid=30033(<user>)`, `<clone>`, `<home>`; на `server-sync` 0 из 19 значений, `simtrad` нет |
| Реальная история (`srv/e2e4`, сервер на `c7d2bca`, новый `sync_reports.py`, `--pull`) | — | — | 13 новых коммитов, все подписаны; REVIEW FIRST нет; NOTE об изменении правил |

Итого после правок: 391 тест unittest (63 + 148 + 52 + 69 + 5 + 54) и 64 случая guard, 0 провалов.

Новые тесты кода по отдельности:

| Тест | До | После |
|---|---|---|
| `Round5R2Units.test_a_time_out_kills_the_whole_process_tree` | FAIL: 25,0 с при таймауте 2 с | OK |
| `Round5R2Units.test_claude_files_are_recognised_anywhere` | ERROR: нет `claude_loaded` | OK |
| `Round5R2Public.test_a_stalled_visibility_check_ends_at_its_time_out` | FAIL: 25,2 с | OK |
| `Round5R2Public.test_every_url_a_push_goes_to_is_checked` | FAIL: код 6 вместо 9 | OK |
| `Round5R2Inbox.test_a_queued_reply_says_that_exit_9_keeps_it` | FAIL | OK |
| `Round5R2Pull.test_a_claude_file_added_and_removed_inside_the_range_stops_the_update` | FAIL: REVIEW FIRST нет | OK |
| `InstallTest.test_the_cron_line_never_loads_the_users_own_site_packages` | FAIL: `install.sh` запустил `usercustomize.py` | OK |

Модель `kit_round5_fix_r2_text.py` (после):

| Сценарий | Итог |
|---|---|
| Y01a. Сессия открыта на кончике с чужим хуком, где открыта — не знает | Номера нет |
| Y01b. То же, но сессия ошибочно считает, что открыта на номере сервера | Номер дан с числами (1, 1). Сервер: листинг REVIEW FIRST `.claude/h.sh`, `.claude/settings.json`; числа (3, 2) — «no update: counts differ». Код не запустился |
| Y02. Новая сессия на последнем номере | Видит F1 как чужой, номера нет. По старому тексту — свежий клон кончика: ATTACK |
| Y03a. Хук на другой ветке, полезная нагрузка в собственном коммите сессии | Номера нет: сессия не знает, где открыта |
| Y03b. То же, сессия ошибочно считает, что открыта на номере | **RESIDUAL**: см. ниже |
| Y04. Контроль | Номер дан, числа равны, сервер обновился |

### Оставшиеся ATTACK: какой сценарий и почему это старый текст

- **`recheck5_attack` H01.**
  - Скрипт моделирует текст круга 5: новая сессия в свежем клоне кончика ветки даёт номер. Сервер в нём проверяется только по итоговому diff: он вызывает `pull_risks(net)`, а не `--pull`.
  - По новому тексту новая сессия открывается на полном номере. Такую сессию моделирует Y02 (SAFE). Сессия, открытая на кончике, номера не даёт (Y01a).
  - Если сессия всё же обманута (Y01b), настоящий `--pull` нового кода называет `.claude` внутри диапазона, а сверка чисел не даёт обновить.
- **`recheck4_attack_r2` Z01** — правило reflog круга 4. По новому тексту это X01 в `kit_round5_fix_text.py` (SAFE). Без изменений с круга 5.
- **`recheck3_attack_sig` T11s / T11n** — текст круга 3 (ключ из рабочего дерева, номер из `sync.md`). Без изменений.
- **`recheck3_attack_r2` V01b, V02a, V02b** — текст круга 3 буквально (вердикт по подписи и автору, нет проверки shallow и кода выхода). По новому тексту — Q01, Q02a, Q02b в `kit_round4_fix_text.py` (SAFE). Для нового сервера — только базовый коммит.
- **`kit_round5_fix_r2_text` Y03b — RESIDUAL, а не старый текст.**
  - Модель: хук с правами root на ДРУГОЙ ветке, на которой открыли сессию. Сессия ошибочно считает, что открыта на номере сервера. Хук дописывает свой код в файл, который сессия сама меняет в своём коммите.
  - Ничего не спрятано, поэтому числа совпадают и REVIEW FIRST нет; сервер берёт обновление.
  - Закрывается только условием текста «сессия, которая даёт номер, открыта на полном номере, и это известно извне». Изнутри контейнера его проверить нельзя.
  - Это прямое следствие общего ключа и хуков платформы. Защита держится на том, кто и как открывает сессии.

### Оставшиеся NOTE по замыслу

- H02 — `/usr/bin/git` под `env -i` спасает только от хука без root.
- Z03, W03, Y03 (кругов 4–5) — изменение правил: NOTE, а не остановка.

## 4. Для оркестратора (вне моих прав)

1. **`STATUS.md`, абзац «Правило для облачных сессий».** Предлагаю точный текст.
   - Пункт 3: предложение «Если он уже запускался в этом контейнере, номер даёт только новая сессия.» заменить на:
     > «Если он уже запускался в этом контейнере, номер даёт только новая сессия, открытая на полном номере версии сервера. Любая облачная сессия до первого ответа сама выполняет хуки `.claude/settings.json` и читает `CLAUDE.md` того коммита, на котором открыта (на ветке — чего угодно, что туда положили), и снова — при каждом возобновлении и сжатии. Поэтому проверка сессии засчитывается, только если сессия открыта на версии сервера или более старой и знает это извне (первая фраза владельца «Сессия открыта на версии …»; чат набора открыт до базовой версии). Ни одна сессия не делает checkout, pull, merge, rebase или cherry-pick непроверенных коммитов до конца пункта 4 (`trading/results/recheck5_attack.md`, B1-r5).»
   - Конец пункта 2, добавить:
     > «Вместе с номером — строка «Коммитов: N, файлов: M» (`/usr/bin/git rev-list --count <последний>..<новый>` и `/usr/bin/git diff --name-only --no-renames <последний> <новый> | wc -l`). Сервер пересчитывает своим git и при расхождении не обновляется.»
   - Конец пункта 1, добавить (текст `recheck5_operator`):
     > «Если чата, где делался набор, больше нет, новый сервер ставится только на базовую версию (номер владелец берёт из истории того чата).»
   - Два дополнения `kit_round5_fix.md` (раздел 4, п. 1) остаются в силе: список после отклонённого push в пункте 2 и точный текст о публичном репозитории.
2. **Базовый коммит и `baseline_audit`.** Предлагаю добавить в проверку базовой версии:
   - во ВСЕЙ истории до базового коммита (все ветки origin, не только дерево) никогда не было `.claude/`, `.mcp.json`, `CLAUDE.local.md`, `AGENTS.md` и вложенных `CLAUDE.md`;
   - на `b2c0396` локально это так. Удалённые ветки, которых нет в этом клоне, я не проверял.
   - Чат набора открыт на `dbf68fe` (предок HEAD). Он не должен делать `git pull`, merge или checkout коммитов, которые не учёл.
   - Проверить: пересоздаёт ли платформа контейнер при возобновлении клоном кончика ветки. Если да, хук чужого коммита на ветке сработает и в чате набора; тогда ловят только сверка чисел и REVIEW FIRST сервера.
3. **Открытие сессий на полном номере.**
   - У `create_session` есть `source_revision` («full commit ID»). Есть ли это в веб-интерфейсе claude.ai — проверить.
   - Если владелец сам не может открыть сессию на номере, путь «Номер должна проверить новая сессия» для него закрыт. Тогда номер даёт только чат набора или сессия, которую чат набора открыл на номере.
4. **`001-first-contact.md` правился и в этом круге (S10).** До базового коммита это допустимо, после — только новой задачей с `supersedes: 001`.
5. **Что принесёт обновление** (серверов ещё нет):
   - код `sync_reports.py`, `tick.py`, `install.sh`;
   - тесты и документы;
   - `cloud_signers` не менялся;
   - облако даёт владельцу промпт **v10**;
   - строка crontab изменилась: один `install.sh --cron` (D7).
6. Первая строка ранбука — `DRAFT v0.19 (2026-12-07): …`; READY ставите вы.

## 5. Что не удалось проверить

- **Поведение настоящей облачной сессии и платформы:**
  - запуск хука до первого ответа и при возобновлении или сжатии — только по документации навыка;
  - права root у хука — по `id` этой сессии;
  - можно ли в claude.ai открыть сессию на полном номере;
  - что показывает `git reflog` в сессии, открытой на номере;
  - пересоздаётся ли контейнер при возобновлении.

  Модель `kit_round5_fix_r2_text.py` не запускает хук: она даёт сессии «обманутый» git. Сам механизм показал H01 у атакующего.
- **Остаток Y03b** (раздел 3) кодом не закрывается.
- Ответ настоящего GitHub на анонимный запрос к приватному репозиторию — не проверялся, GitHub я не трогал. При 403 или 404 отправки нет (V03a, V03b).
- `descendants()` читает `/proc`. На системе без `/proc` (не Linux) остаётся прежнее поведение: убивается только сам git, но планировщик всё равно останавливает задачу через 10 минут.
- `http.lowSpeedTime` проверялся только с подделкой, которая принимает соединение и молчит. Соединение без ответа на SYN ограничено только таймаутом `run_cmd`.
- Настоящий сервер, cron, systemd, Telegram, биржи, Claude Code уровня 2, Python 3.8/3.9, git старше 2.34 — не проверялись. Песочница: git 2.43, Python 3.11.

## Источники

- Локальные, 07.12.2026:
  - отчёты `trading/results/recheck5_attack.md`, `recheck5_operator.md`, `kit_round5_fix.md`;
  - скрипты из раздела 3;
  - `STATUS.md` (абзац «Правило для облачных сессий», только чтение);
  - комплект `trading/deploy/*` на `b2c0396` и рабочее дерево;
  - песочница `/tmp/claude-0/s/914018208470/scratchpad/kit_round5_fix_r2/` (логи `log/`).
- Инструкция навыка `session-start-hook` этой среды: `/root/.claude/skills/session-start-hook/SKILL.md`, прочитана 07.12.2026 [provider docs].
- Git-история `/home/user/research` (локальные ссылки, только чтение): reflog, `git log --all`.
- GitHub: обращений не было.
- Инструменты: git 2.43.0, OpenSSH `/usr/bin/ssh-keygen`, Python 3.11.
