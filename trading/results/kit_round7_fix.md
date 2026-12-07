# Серверный комплект, круг 7: правки после перепроверок круга 6 (07.12.2026)

Автор: агент `kit_round7_fix`. Вход:
- `trading/results/kit_round6_fix.md` — что сделано в круге 6;
- `trading/results/recheck6_attack.md` — GO, не блокирующие N1-r6…N4-r6 с точными текстами;
- `trading/results/recheck6_operator.md` — GO, P1–P9 с точными текстами (раздел 5);
- абзац `STATUS.md` «Правило для облачных сессий» и пункт о публичном репозитории в редакции оркестратора (коммит `9681aff`, вошёл в `ee5ae96`);
- граница модели угроз от оркестратора (без изменений с круга 6).

Комплект на начало работы — `ee5ae96` (HEAD `cabffa9`, в `trading/deploy` то же). Формат: пункт → что сделано → тест (до → после). Это журнал инженерных правок, не финансовая и не юридическая консультация.

## Коротко для владельца и оркестратора

- **Все пункты N1-r6…N4-r6 и P1–P9 закрыты.** Код меняется только в `sync_reports.py`, к каждому изменению есть тест, который на старом коде падает: 13 новых тестов, на старом коде 12 FAIL + 1 ERROR, на новом 13 OK.
- **N2-r6 — выбран более безопасный вариант: отказ, а не удаление.** Ветку `server-sync` с файлом, который сервер сам никогда не пишет, сервер теперь вообще не раскрывает на диске. Такие файлы:
  - всё вне `server_reports/` и `README.md`;
  - `CLAUDE.md`, `CLAUDE.local.md`, `AGENTS.md`, `.claude`, `.mcp.json`, `.gitmodules`, `.gitattributes`, `.lfsconfig` где угодно;
  - git-подмодуль.

  Синхронизация останавливается с **новым кодом выхода 10** (`TAMPERING?`): ничего не раскрыто, не закоммичено и не отправлено, outbox цел. Так продолжается, пока владелец не удалит ветку на GitHub (новый D13). Почему это безопаснее удаления — раздел 2.
  - Кроме того, **каждая** git-команда `sync_reports.py` идёт с выключенным git-lfs (`GIT_LFS_SKIP_SMUDGE=1`, `GIT_LFS_SKIP_PUSH=1`, пустые `filter.lfs.smudge/process/clean`, `filter.lfs.required=false`) и без хуков (`core.hooksPath=/dev/null`). Это касается и ветки отчётов, и ветки кода.
  - Поддельный LFS-сервер на 127.0.0.1 не получил ни одного запроса: ни при синхронизации, ни при обновлении кода, принятом с `--reviewed`. Контрольный прогон обычного git к нему обращается.
  - Outbox больше не отправляет файлы с именами `CLAUDE.md`, `CLAUDE.local.md`, `AGENTS.md`: иначе сервер сам остановил бы себя кодом 10.
- **N1-r6 / P1 — тексты приведены к коду; код не менялся.** Описание делит файлы Claude Code на два случая:
  - файл добавлен или изменён ВНУТРИ диапазона, а потом убран или возвращён к прежнему виду: жёсткая остановка, `--reviewed` её не снимает;
  - файл Claude Code в итоговом изменении: обычная строка REVIEW FIRST. Владелец решает по ней только после подтверждения облачной сессии, открытой на полном номере сервера (или чата набора). Строка STOP сервера теперь сама это напоминает.
- **N3-r6 — осмотр п. 2 README усилен.** Добавлены `env -i PATH=/usr/bin:/bin /usr/bin/git`, `-uall`, ключи `status.` и `filter.`, «в начале сессии и снова перед push» (P4). Ложное утверждение про «не root» убрано.
- **Важная находка (раздел 3): осмотр в формулировке `STATUS.md` в настоящей облачной сессии даёт ложную тревогу всегда.** В этом контейнере Claude Code (07.12.2026) платформа сама ставит:
  - `GIT_CONFIG_COUNT=3`: `credential.interactive=false` и два `url.https://github.com/.insteadOf`;
  - `GIT_SSL_CAINFO`, `GIT_EDITOR=true`, `GIT_ASKPASS=` (пусто), `GIT_TERMINAL_PROMPT=0`;
  - `PATH` с десятком папок инструментов.

  «Никаких `GIT_*`, `PATH` только из системных папок» буквально не выполнить, и ни одна сессия не дала бы номер. README поэтому перечисляет то, что ставит платформа, и проверяет `PATH` через `type -a git env grep ssh-keygen`: должны быть только `/usr/bin/…` и `/bin/…`. Точный текст замены для `STATUS.md` — раздел 6.
  - Новая модель `kit_round7_fix_text.py`:
    - на тексте круга 6: ATTACK=4 RESIDUAL=1 SAFE=1;
    - на тексте круга 7: SAFE=5 RESIDUAL=1. M06, M06f, функция `git` и скрытый `.claude` находятся, ложной тревоги на окружении платформы нет.
- **N4-r6 / P8.** Код выхода 8:
  - `--expect`, заданный дважды;
  - `--expect` неверного формата — сразу, до всего остального, и когда сервер уже на этом номере;
  - пропущенный `--expect` — после листинга, как раньше; на самом номере тоже код 8.
- **P2–P9** — точные тексты `recheck6_operator`, раздел 5, по документам (раздел 1).
- **Версии:** промпт **v12**, ранбук **DRAFT v0.21** (первая строка — DRAFT), changelog называет prompt v12. Строка ключа в `cloud_signers` побайтно та же.
- **Прогоны — под `simtrader`, `/dev/null` 666 до и после каждого** (раздел 4). Итоги:
  - тесты: 411 unittest (63 + 168 + 52 + 69 + 5 + 54) и 64 случая guard, 0 провалов (в круге 6 было 398);
  - 13 новых тестов на старом коде: 12 FAIL + 1 ERROR;
  - doccheck 810/0 (новые правила на документах начала работы находят 73 проблемы), контроль 187/187 (было 157/157);
  - старые скрипты кругов 2–6 буквально дают ровно цифры базы, кроме `recheck6_attack`: NOTE=5 RESIDUAL=1 SAFE=3 → ATTACK=1 NOTE=2 RESIDUAL=1 SAFE=5;
    - M04a/b/c: NOTE → SAFE;
    - M02 «ATTACK» — сценарий ждал старое поведение «два `--expect` → берётся последний» (N4-r6), это и есть исправление;
  - shim (пропущенный `--expect` = истинные числа) — ровно цифры shim круга 6.

---

## 0. Метод

- Всё, что запускает код комплекта (тесты, сценарии, doccheck, модели), шло под `simtrader` (uid 30033):
  - `setpriv --reuid simtrader --regid simtrader --init-groups --inh-caps -all --ambient-caps -all --bounding-set -all`, `nice 12`, свой mount-namespace (`as-sim.sh`);
  - помощники `as-sim.sh`, `sync.sh`, `run_suites.sh`, `run_scripts.sh`, `shim.sh` взяты у `kit_round6_fix`;
  - изменены `S=`; в `sync.sh` добавлено копирование `recheck6_attack.py`, `kit_round7_fix_*.py` и текущего `STATUS.md`;
  - в `run_scripts.sh` добавлены `recheck6_attack.py` (r6) и новая модель (text7);
  - `shim.sh` переписан под новое место проверки `--expect`.
- `stat -c %a /dev/null` = 666 до и после каждого прогона (все отметки в логах — 666).
- Песочница: `/tmp/claude-0/s/914018208470/scratchpad/kit_round7_fix/`.
  - `srv/home/research-trading` — клон, сброшенный на `cabffa9`, с наложенным рабочим деревом.
  - `srv/before/repo` — комплект на начало работы (`cabffa9` = `ee5ae96`); туда кладутся новые тесты, doccheck и модель для прогона «до».
  - `srv/home/dev`, `srv/home/devold` — копии `trading/deploy` для быстрых прогонов новых тестов на новом и старом коде.
  - `srv/real` — реальная история на `157cd33`, для K03 сценария `recheck5_attack_r2` (как в базе); `srv/real7` — на `cabffa9`, для листинга реальной истории новым кодом.
  - Логи: `log/` (`base_*`, `final_*`).
- Под root делались только:
  - сборка песочницы, правка текста, `git fetch`/`checkout` в песочнице;
  - чтение `env`, `.git/hooks`, `git config --local` и `git status --ignored` этого облачного клона — чтобы проверить осмотр README на ложную тревогу (раздел 3);
  - один голый git в пустом репозитории песочницы: проверка, что `core.hooksPath=/dev/null` отключает хуки.

  Код комплекта под root не запускался.
- GitHub не трогал: ни одного запроса к github.com.
- Коммитов и push не было.
- Не менялись `STATUS.md`, `CLAUDE.md`, `trading/live|tools|research|strategies/*`. Строка ключа в `deploy/cloud_signers` та же: sha256 строк без `#` — `bba86493…` до и после, файл не тронут вообще.

## 1. Пункты: что сделано и чем проверено

«До» — комплект `cabffa9` с новыми тестами, doccheck и моделью (`log/final_before.txt`). «После» — `log/tests/final_*`, `log/scripts/final_*`.

| # | Пункт | Что сделано | Тест: до → после |
|---|---|---|---|
| **N1-r6 / P1** | Тексты обещали, что `--reviewed` не снимает ЛЮБОЙ файл Claude Code, который коммит внутри диапазона «added or changed»; код отказывает только по файлу, которого нет в итоговом изменении | Тексты приведены к коду (код поведения не менял, как решил оркестратор). Справка `sync_reports.py` (usage и EXIT CODES 8), `INSIDE_WHY`/`INSIDE_STOP`, промпт §8 (текст P1 + «or changed back»), ранбук §5 шаги 1 и 2 (текст P1), changelog v0.20, README §2 (текст P1) и §3 п. 3–4: «added or changed INSIDE the range and taken out again or changed back» — отказ даже с `--reviewed`; файл Claude Code в итоговом изменении — обычный REVIEW FIRST, владелец решает только после подтверждения облачной сессии на полном номере сервера (или чата набора). Строка STOP кода для такого файла это и говорит. D9 ранбука — фраза владельцу, `OWNER_GUIDE` §1 и D9 | `Round7Pull.test_a_claude_file_in_the_net_change_is_the_owners_line_after_a_clean_check` (модель M03: F1 кладёт хук, F2 переписывает): FAIL → OK. Doccheck N1-r6/P1: 13 проблем → 0 |
| **N2-r6 (1)** | `server-sync` с `.gitattributes`/`.lfsconfig`: git-lfs сервера стучится к адресу атакующего | `GIT_INERT` в каждой git-команде скрипта: `-c core.hooksPath=/dev/null -c filter.lfs.smudge= -c filter.lfs.process= -c filter.lfs.clean= -c filter.lfs.required=false`; `git_env()`: `GIT_LFS_SKIP_SMUDGE=1`, `GIT_LFS_SKIP_PUSH=1`. Действует и на ветку отчётов, и на обновление кода | `Round7Units.test_every_git_command_…_git_lfs_inert`: FAIL → OK; `…test_a_checkout_through_the_scripts_git_asks_no_lfs_server` (поддельный LFS на 127.0.0.1, контроль обычным git — запросы есть): FAIL (2 запроса) → OK (0, указатель остался указателем, хуков git-lfs нет); `Round7Pull.test_an_update_that_brings_lfs_files_asks_no_lfs_server` (код с `.gitattributes`+`.lfsconfig`+указателем, `--reviewed`): FAIL → OK (0 запросов) |
| **N2-r6 (хуки)** | Хуки клона (и поставленные git-lfs сам) запускались при `worktree add`, коммите отчёта, обновлении ссылок, `merge --ff-only` | `core.hooksPath=/dev/null` в каждой git-команде скрипта (проверено: git 2.43 не ищет хуки в `/dev/null/…`) | `Round7Sync.test_no_hook_of_the_clone_runs_during_a_sync`: FAIL (сработал `reference-transaction` и др.) → OK; `Round7Pull.test_no_hook_of_the_clone_runs_during_an_update`: FAIL → OK |
| **N2-r6 (2)** | Файлы, которые сервер не пишет, ложились в `_sync/worktree` и уходили с каждым коммитом | `report_path_foreign()`, `foreign_report_paths()` (`git ls-tree -r -z` коммита), `refuse_foreign_report_branch()` в `ensure_worktree` ДО любого checkout — и для удалённой ветки (fast-forward, «re-base», новый клон), и для локальной. Код выхода 10 `EXIT_TAMPERED`, текст «TAMPERING? … never writes … D13». Outbox пропускает `CLAUDE.md`/`CLAUDE.local.md`/`AGENTS.md` (иначе сервер остановил бы сам себя). Ссылки внутри `server_reports/` по-прежнему убирает `purge_links` (тест круга 2 без изменений) | `Round7Units.test_report_paths_the_script_never_writes`: ERROR → OK; `Round7Sync.test_a_report_branch_with_files_the_script_never_writes_is_never_checked_out` (8 видов подсадки, каждый: rc 10, на диске пусто, локальная ветка не сдвинулась, на origin ничего, outbox цел; после удаления ветки владельцем — rc 0 и ветка чиста; контроль — обычный файл в `server_reports/` идёт как раньше): FAIL → OK; `…test_a_new_clone_never_checks_out_a_tampered_report_branch`: FAIL → OK; `…test_with_git_lfs_set_up_a_tampered_report_branch_asks_no_lfs_server` (M04a/b/c с `git lfs install` в `~/.gitconfig`): FAIL → OK; `…test_the_outbox_never_sends_a_file_that_claude_code_loads`: FAIL → OK |
| **N2-r6 (3)** | Тексты | README §2 (код 10) и §3 (абзац о `server-sync`), промпт §4 (код 10: ничего не трогать, сказать владельцу), ранбук §1 (код 10), §4 п. 3, §5 (абзац `TAMPERING?`, строка FAILING), новый **D13** (фраза владельцу, что делать после), `OWNER_GUIDE` §8 п. 4 и D13, `headless/INBOX_MODE_PROMPT.md` (код 10 — остановиться) | Doccheck N2-r6: 23 проблемы (13 в коде, 10 в документах) → 0 |
| **N3-r6 / P4** | Осмотр п. 2 слеп к остатку, который задаёт окружение сессии; «до любой другой git-команды» невыполнимо | README п. 2: «at the start of the session and again now, before the push» (P4); `/usr/bin/env \| /usr/bin/grep -E '^(GIT_\|PATH=)'` со списком того, что ставит платформа (раздел 3); `type -a git env grep ssh-keygen` — только `/usr/bin/…`, `/bin/…`; `env -i PATH=/usr/bin:/bin /usr/bin/git config --local --list` (плюс `includeif`, `status.`, `filter.`); `env -i … /usr/bin/git -c core.fsmonitor=false status --porcelain --ignored -uall -- …` с glob вложенных `.claude`/`CLAUDE.md`. Честная фраза: ловит только остаток, который не прячется; root и код, задавший окружение, могут обмануть. П. 3 — текст N3-r6; раздел (a) — ссылка на M06f | Модель `kit_round7_fix_text.py`: L02–L05 ATTACK → SAFE, L01 (окружение платформы) SAFE → SAFE. Doccheck N3-r6 (с фразой осмотра круга 6 и строкой «без строки чисел»): 14 → 0 |
| **N4-r6** | `--expect` дважды брал последнее значение | `action="append"`, `single_expect()`: два значения → код 8 «--expect was given 2 times» (и с `--reviewed`); без `--to` — по-прежнему код 2 | `Round7Pull.test_expect_given_twice_is_refused`: FAIL → OK. Doccheck N4-r6/P8: 9 (4 в коде, 5 в документах) → 0 |
| **P8** | Неверный `--expect` на уже текущем номере давал «nothing to do» (rc 0) | `parse_expect()` в `mode_pull` для заданного `--expect` — до всего (и на номере); пропущенный — после листинга, как раньше, а на самом номере — тоже код 8 (перед «nothing to do»). Первая попытка проверять и пропущенный `--expect` до всего сломала 14 старых тестов (они ждут сначала отказ по номеру и листинг до ошибки): возвращено «сначала листинг» | `Round7Pull.test_a_missing_or_malformed_expect_is_refused_even_when_already_at_the_id`: FAIL → OK |
| **P2** | Петля «спросите в прежнем чате» | `OWNER_GUIDE` §1 п. 3 — точный текст P2; README п. 3: спрашивать в чате работы, «if that chat was opened on the server's full id (or it is the chat where the kit was built)»; работа чата на ветке на сервер не попадает, её повторяет сессия на номере после восстановления (так и в `STATUS.md`) | Doccheck P2: 2 → 0 |
| **P3** | Кто проверяет номера после восстановления и в каком порядке | README Recovery — точный текст P3 и порядок: первый номер — чат набора, дальше обычные обновления от сессии, делавшей работу, открытой на номере новой установки; ранбук D9 (3), `OWNER_GUIDE` D9 — то же | Doccheck P3: 5 → 0 |
| **P5** | Осмотр после `--uninstall` ловил свою оболочку и останавливающийся демон | Ранбук D9 (1) — точный текст P5; `OWNER_GUIDE` §7 «примерно через минуту … из своей домашней папки» | Doccheck P5: 1 → 0 |
| **P6** | `--dry-run` уровня 2 до `CLAUDE_BIN` | Ранбук §6, условие 4: «After `CLAUDE_BIN` is set in `deploy/server.env` …» и что печатается до этого | Doccheck P6: 1 → 0 |
| **P7** | Первый номер и строка «Коммитов…» | README п. 1 — точный текст P7; промпт §5 шаг 3, ранбук 0.2, `OWNER_GUIDE` §2 — строки для первого номера нет и не нужно (проверка 4b) | Doccheck P7: 4 → 0 |
| **P9** | Верстак случая B с теми же числами | Ранбук §5, Case B: верстак обновлять только при той же версии, что у набора; иначе оставить (код 8 там — не подмена) или попросить вторую строку чисел от его номера | Doccheck P9: 1 → 0 |
| **STATUS** | Согласовать README, промпт, ранбук, `OWNER_GUIDE` с абзацем оркестратора | Осмотр с `env -i` и `/usr/bin/git`, `-uall`, ключи `status.`/`filter.`, «в начале сессии и снова перед push»; формулировка `--expect` («без строки или при расхождении не обновляет, даже с `--reviewed`») — README п. 2; свои коммиты через `git show` — уже было; «тот же чат» — P2; заметка о `server-sync` — N2-r6. Расхождения, которые нельзя закрыть без правки `STATUS.md`, — раздел 6 | Doccheck: правило round 7 читает `../STATUS.md` (6 фраз): 0; подсадка находится |
| Версии | | Промпт **v12**; ранбук **DRAFT v0.21**, changelog называет prompt v12; первая строка — DRAFT | Doccheck на старых документах: **73 проблемы** → **0**; `--control` 157/157 → **187/187** |

Изменённые файлы:
- код: `deploy/sync_reports.py`;
- тесты: `deploy/test_sync.py` (классы `Round7Units`, `Round7Sync`, `Round7Pull`; помощники `FakeLfs`, `plant_hooks`);
- документы: `deploy/inbox/README.md`, `deploy/SERVER_PROMPT.md`, `deploy/SERVER_RUNBOOK.md`, `deploy/OWNER_GUIDE.md`, `deploy/headless/INBOX_MODE_PROMPT.md`;
- `results/kit_integrate_doccheck.py` (`round7_problems()`, 30 подсадок; фраза осмотра круга 6 переведена на `-uall`).

Новые: `results/kit_round7_fix_text.py`, этот отчёт, файл прогресса. `cloud_signers` не тронут.

## 2. N2-r6: почему отказ, а не удаление

Задание разрешало два варианта: предупредить и убрать чужие файлы из следующего коммита отчёта или отказаться с понятным кодом. Выбран отказ (код 10) до любого checkout.

- **Чужие файлы не попадают на диск сервера.** При удалении «после» они лежали бы в `live/state/_sync/worktree/` от `reset --hard` до коммита. Если запуск оборвётся, они остались бы до следующего запуска. Атрибуты из такого `.gitattributes` уже применились бы при checkout. Это не только LFS: любой фильтр, настроенный у пользователя сервера, например `git-crypt`, сработал бы на файлах атакующего. Удалить их без checkout можно только тонкой работой с индексом — новый путь кода с новыми краями.
- **Сервер не продолжает писать в ветку, которую пишет кто-то ещё**, и не пушит удаление поверх чужих коммитов (с гонкой «атакующий снова запушил» → non-ff → код 6).
- **Сигнал громкий.** Код 10 виден в `tick.py --list`, у D13 есть фраза владельцу. Удаление дало бы только строку в `sync.md`, которую никто может не прочитать. При этом чужие файлы в `server-sync` означают право записи во ВЕСЬ репозиторий, то есть и в ветку кода.
- **Цена — доступность:** отчёты ждут на сервере, пока владелец не удалит ветку на GitHub. Остановить отчёты человек с правом записи может и сейчас: force-push мусора, переписанная история. Новой возможности у него не появилось.
- После удаления ветки на GitHub сервер сам пушит свою локальную ветку: в неё чужой коммит не попадал, проверено тестом.

## 3. Находка: осмотр из `STATUS.md` в настоящей облачной сессии всегда даёт тревогу

В этом контейнере (сессия Claude Code в облаке, 07.12.2026, только чтение своего окружения) `env | grep -E '^(GIT_|PATH=)'` печатает:
- `GIT_CONFIG_COUNT=3` с `credential.interactive=false`, `url.https://github.com/.insteadOf=git@github.com:` и `url.https://github.com/.insteadOf=ssh://git@github.com/`;
- `GIT_SSL_CAINFO=/root/.ccr/ca-bundle.crt`;
- `GIT_ASKPASS=` (пусто), `GIT_EDITOR=true`, `GIT_TERMINAL_PROMPT=0`;
- `PATH` с папками `/root/.claude/rm-guard/<hex>/refuse` (там только `rm`), `/nix/…`, `/root/.local/bin`, `/root/.cargo/bin`, `/opt/node22/bin` и другими.

Платформа ставит это сама. Правило `STATUS.md` «никаких `GIT_*`, `PATH` только из системных папок» здесь не выполняется никогда. Буквальная сессия всегда находила бы «что-то неожиданное» и не давала бы номер.

Остальные команды осмотра здесь чисты:
- `.git/hooks` — только `*.sample`;
- `git config --local` — только `core.*`, `gc.auto`, `remote.*`, `branch.*`;
- `status --ignored -uall` с glob — пусто;
- `type -a git env grep ssh-keygen` называет только `/usr/bin` и `/bin`.

В README поэтому проверка разделена:
- `GIT_*` — список того, что ставит платформа (наблюдение 07.12.2026); любой другой `GIT_*` или `GIT_CONFIG_KEY_*` неожидан;
- `PATH` — через `type -a`: функция, alias или такая программа в другой папке неожиданны.

Модель `kit_round7_fix_text.py`, L01 — окружение платформы: SAFE, ложной тревоги нет. Предложение для `STATUS.md` — раздел 6. Насколько этот список одинаков в разных сессиях и средах, не проверено. Если платформа его изменит, буквальная сессия остановится, номера не даст: это безопасно.

## 4. Прогоны (под `simtrader`, 07.12.2026, `/dev/null` 666 до и после каждого)

Логи:
- «база» — `log/base_*` (комплект `cabffa9`, 19:11–19:17);
- «до» — `log/final_before.txt` (старый код и документы плюс новые тесты, doccheck и модель, 19:28);
- «после» — `log/tests/final_*`, `log/scripts/final_*` (19:28–19:35), `log/scripts/final_shim_*` (19:35–19:38), `log/final_realhistory.txt`;
- `log/final3_doccheck.txt` (19:39) — doccheck, контроль и модель на окончательных файлах (после последней перестановки строки D13 в `OWNER_GUIDE`).

| Команда (из `trading/`) | База | До | После |
|---|---|---|---|
| `deploy/test_sync.py` | 155 OK | 13 новых тестов: **12 FAIL + 1 ERROR** | **168 OK** |
| `deploy/test_tick.py` | 63 OK | — | 63 OK |
| `test_journal_audit` / `test_zhao_fetch` / `test_endpoint_check` / `test_guard` | 52 (1 пропуск) / 69 / 5 / 54 (1 пропуск) | — | то же |
| `guard.py --self-test`; `tick.py --check-config`; `bash -n` | 18 / 46 / 0; 11 jobs; OK | — | то же |
| `kit_integrate_doccheck.py` / `--control` | 799 / 0; 157 из 157 | новые правила на старых документах: **73 проблемы** | **810 / 0; 187 из 187** |
| `kit_round7_fix_text.py` (новая модель осмотра) | — | **ATTACK=4 RESIDUAL=1 SAFE=1** (текст круга 6) | **RESIDUAL=1 SAFE=5** |
| Реальная история (`c7d2bca` → `cabffa9`, 20 коммитов, новый `sync_reports.py`, `--pull`) | — | — | 20 из 20 подписаны ключом промпта. Единственный REVIEW FIRST — изменение `deploy/cloud_signers` в `ee5ae96` (только комментарий: ADDED none, REMOVED none), это верная остановка. Ложной тревоги нет: ни `.gitattributes`, ни INSIDE, ни «never writes». NOTE: 2 файла вне `trading/`, правила изменились |

Итого после правок: 411 тестов unittest и 64 случая guard, 0 провалов.

Новые тесты кода (все в `deploy/test_sync.py`):

| Тест | До (старый код) | После |
|---|---|---|
| `Round7Units.test_every_git_command_of_the_script_runs_without_hooks_and_with_git_lfs_inert` | FAIL | OK |
| `Round7Units.test_a_checkout_through_the_scripts_git_asks_no_lfs_server` | FAIL (2 запроса к поддельному LFS) | OK (0) |
| `Round7Units.test_report_paths_the_script_never_writes` | ERROR (нет функции) | OK |
| `Round7Sync.test_a_report_branch_with_files_the_script_never_writes_is_never_checked_out` | FAIL | OK |
| `Round7Sync.test_a_new_clone_never_checks_out_a_tampered_report_branch` | FAIL | OK |
| `Round7Sync.test_with_git_lfs_set_up_a_tampered_report_branch_asks_no_lfs_server` | FAIL | OK |
| `Round7Sync.test_no_hook_of_the_clone_runs_during_a_sync` | FAIL (`reference-transaction`, `post-checkout`, …) | OK |
| `Round7Sync.test_the_outbox_never_sends_a_file_that_claude_code_loads` | FAIL | OK |
| `Round7Pull.test_expect_given_twice_is_refused` | FAIL (rc 0) | OK |
| `Round7Pull.test_a_missing_or_malformed_expect_is_refused_even_when_already_at_the_id` | FAIL (rc 0) | OK |
| `Round7Pull.test_a_claude_file_in_the_net_change_is_the_owners_line_after_a_clean_check` | FAIL (нет фразы о проверке) | OK |
| `Round7Pull.test_an_update_that_brings_lfs_files_asks_no_lfs_server` | FAIL (запросы к LFS, merge упал) | OK (0 запросов, указатель) |
| `Round7Pull.test_no_hook_of_the_clone_runs_during_an_update` | FAIL (`reference-transaction`) | OK |

Тесты с поддельным LFS-сервером проверяют себя контролем: обычный git с `git lfs install` к нему обращается. Если git-lfs не установлен, тест пропускается с причиной. Старые тесты не менялись.

Сценарии старых кругов. Три прогона: база (старый код), после буквально (новый код), после через shim (новый код, пропущенный `--expect` = истинные числа).

| Скрипт | База | После, буквально | После, shim |
|---|---|---|---|
| `recheck_attack_b1` | DOS4 NOTE3 SAFE10 | DOS4 NOTE3 SAFE10 | DOS4 NOTE3 SAFE10 |
| `kit_round3_fix_b1signed` | DOS4 NOTE3 SAFE10 | DOS4 NOTE3 SAFE10 | DOS3 NOTE2 SAFE12 |
| `recheck3_attack_sig` | DOS1 INFO1 NOTE2 SAFE10 | то же | ATTACK2 INFO1 NOTE2 SAFE9 |
| `kit_round3_fix_r2_b1text` | SAFE4 | SAFE4 | SAFE4 |
| `recheck3_attack_r2` | ATTACK1 DOS3 NOTE2 SAFE8 | то же | ATTACK3 DOS2 NOTE4 SAFE5 |
| `kit_round4_fix_text` | NOTE1 SAFE7 | NOTE1 SAFE7 | NOTE1 SAFE7 |
| `recheck4_attack` | NOTE1 SAFE13 | NOTE1 SAFE13 | NOTE2 SAFE12 |
| `kit_round4_fix_r2_text` | NOTE3 SAFE7 | NOTE3 SAFE7 | NOTE3 SAFE7 |
| `recheck4_attack_r2` | SAFE6 | SAFE6 | ATTACK1 NOTE1 SAFE4 |
| `kit_round5_fix_text` | NOTE1 SAFE4 | NOTE1 SAFE4 | SAFE5 |
| `recheck5_attack` | ATTACK1 NOTE1 SAFE11 | то же | то же |
| `kit_round5_fix_r2_text` | NOTE1 SAFE5 | NOTE1 SAFE5 | RESIDUAL1 SAFE5 |
| `recheck5_attack_r2` | NOTE2 SAFE6 | NOTE2 SAFE6 | COND1 NOTE2 SAFE5 |
| `kit_round6_fix_text` | RESIDUAL1 SAFE7 | RESIDUAL1 SAFE7 | ATTACK1 RESIDUAL1 SAFE6 |
| `recheck6_attack` | NOTE5 RESIDUAL1 SAFE3 | **ATTACK1 NOTE2 RESIDUAL1 SAFE5** | ATTACK1 NOTE2 RESIDUAL1 SAFE5 |
| `kit_round7_fix_text` | — | RESIDUAL1 SAFE5 | RESIDUAL1 SAFE5 |
| `recheck_attack_guard` / `recheck_attack_scan` / `deploy_final_check_attack` / `deploy_final_check_more` | 26/0; 67/19; 187/3; 41/0 | то же | то же |

Как это читать:
- «База» здесь — комплект круга 6 буквально (у него `--expect` уже обязателен). Поэтому база совпадает со столбцом «после, буквально» отчёта круга 6.
- Столбец shim совпадает с shim круга 6 во всех старых скриптах (`kit_round6_fix.md`, раздел 3): кроме обязательного `--expect`, их итог ничего не меняет.
- Единственное новое расхождение — `recheck6_attack` (раздел 5).
- `recheck_attack_scan` 67/19 и `deploy_final_check_attack` 187/3 — те же числа, что во всех кругах с 3-го: это старые ожидания сценариев, не находки (`kit_round6_fix.md`).

## 5. Оставшиеся ATTACK / NOTE / RESIDUAL

По буквальному прогону и новой модели.

| Сценарий | Итог | Почему остаётся и под какую часть границы попадает |
|---|---|---|
| `recheck6_attack` M02 | ATTACK | Артефакт ожиданий сценария: он считал правильным `--expect 9,9 --expect 1,1` → rc 0 («argparse берёт последнее, безвредно»). Исправление N4-r6 делает это кодом 8; остальные 11 случаев разбора — как ожидалось. По существу SAFE |
| `recheck6_attack` M03 | NOTE | По решению оркестратора (docs-match-code): файл Claude Code в итоговом изменении — строка владельца, и `--reviewed` её снимает. Теперь тексты говорят это и требуют подтверждения чистой сессии (на полном номере сервера или чат набора), а строка STOP кода это напоминает. Чтобы номер с F1/F2 дошёл до сервера, нужна граница (в) или (а): честная сессия на номере видит F1/F2 чужими. Текстовая эвристика сценария (подстрока «INSIDE the range added or changed») теперь находит её только в промпте и ранбуке: там стоит точный текст P1 «…a commit INSIDE the range added or changed and a later one took out again or changed back». Это правильное, уже не завышенное описание |
| `recheck6_attack` M06 | NOTE | Сценарий моделирует осмотр текста круга 6 (зашит в скрипт). По тексту круга 7 тот же остаток находится: модель `kit_round7_fix_text` L02, L05 — SAFE |
| `recheck6_attack` M06f, `kit_round7_fix_text` L06, `kit_round6_fix_text` Z02rii, `kit_round5_fix_r2_text` (shim) Y03b | RESIDUAL | Граница (а). Обёртка `git` в `PATH` (M06f) осмотром круга 7 находится (L03, через `type -a`). Остаётся код, который подменил `/usr/bin/git` как root или подменил и сами команды осмотра. Описано в README п. 2–3 и в разделе «What this does not protect against», а также в `OWNER_GUIDE` §8 п. 6 |
| `recheck5_attack` H01, `recheck4_attack_r2` Z01, `recheck3_attack_sig` T11s/T11n, `recheck3_attack_r2` V01b/V02a/V02b, `recheck5_attack_r2` K02 (COND), `kit_round6_fix_text` Z04 (shim) | ATTACK / COND | Без изменений с круга 6: модели старых текстов или артефакт shim; разбор — `kit_round6_fix.md`, раздел 4 |

Остатки по замыслу, без изменений:
- общий ключ: подписанный коммит, который владелец принёс без номера от облака, сервер берёт (граница (в));
- остановку отчётов кодом 10 может устроить любой с правом записи: это цена безопасного варианта N2-r6 (раздел 2), такая же, как раньше от force-push.

## 6. Для оркестратора (вне моих прав)

1. **`STATUS.md`, п. 2, осмотр (раздел 3: в нынешнем виде он невыполним в настоящей облачной сессии).** Заменить «`env | grep -E '^(GIT_|PATH=)'` (никаких `GIT_*`, `PATH` только из системных папок)» на:
   > «`/usr/bin/env | /usr/bin/grep -E '^(GIT_|PATH=)'` (только то, что ставит сама платформа, — список в README, п. 2; любой другой `GIT_*` или `GIT_CONFIG_KEY_*` неожидан) и `type -a git env grep ssh-keygen` (только `/usr/bin/…` и `/bin/…`: ни функции, ни своей программы в другой папке `PATH`)»
2. **`STATUS.md`, пункт о публичном репозитории.** Заменить последнее предложение «Файлы, которые кто-то с правом записи положит в `server-sync`, сервер скачивает в служебную папку `trading/live/state/_sync/worktree/` и не запускает (`trading/results/recheck6_attack.md`, N2-r6).» на:
   > «Если кто-то с правом записи положит в `server-sync` файл, который сервер сам не пишет (вне `server_reports/`, или `CLAUDE.md`, `.claude`, `.mcp.json`, `.gitattributes`, `.lfsconfig` где угодно), сервер эту версию ветки на диск не раскрывает, ничего не отправляет и останавливается с кодом 10, пока владелец не удалит ветку на GitHub (D13 ранбука); git-lfs и хуки во всех git-командах сервера выключены (`trading/results/kit_round7_fix.md`, N2-r6).»
3. **`STATUS.md`, п. 4, по желанию** (N1-r6): после «…проверку делает новая сессия на номере сервера.» добавить:
   > «Строку REVIEW FIRST о файле Claude без слова INSIDE (он остаётся в итоговом изменении) владелец решает сам, но только после того, как это изменение подтвердила сессия на номере сервера или чат набора.»
4. **Что принесёт обновление** (серверов ещё нет, миграции не нужно):
   - код `sync_reports.py`: код выхода 10, git-lfs и хуки выключены, `--expect` один раз;
   - тесты и документы;
   - облако даёт владельцу промпт **v12**.
5. Повторить на базовой версии: `recheck6_attack.py` (M02 ждёт старое поведение двойного `--expect`, раздел 5), модель `kit_round7_fix_text.py`.
6. Первая строка ранбука — `DRAFT v0.21 (2026-12-07): …`; READY ставите вы.

## 7. Что не удалось проверить

- **Поведение платформы:**
  - одинаков ли набор `GIT_*` и `PATH` во всех облачных сессиях и средах (видно только в этом контейнере);
  - сохраняет ли среда папку или контейнер между сессиями;
  - можно ли открыть сессию на полном номере и завести отдельную среду.
- **Настоящий git-lfs на сервере владельца** — нет данных. Модели ставят фильтр в `~/.gitconfig`, как `git lfs install`: git-lfs 3.4.1, git 2.43. Старые версии git-lfs могут читать иные переменные: пустые `filter.lfs.*` выключают его на уровне git, это от версии git-lfs не зависит.
- **Удаление ветки `server-sync` владельцем на GitHub** (D13) по-настоящему не репетировалось. В тестах удаляется ссылка в локальном bare origin. Как это выглядит в интерфейсе GitHub и мешают ли правила ветки — проверить.
- **Остаток с правами root** (подменённый `/usr/bin/git`) и остаток, который подменяет и `type`/`env` (функции с именами встроенных команд, `BASH_ENV`), не репетировались: граница (а), L06 — RESIDUAL по замыслу.
- **Настоящий сервер**, уровень 2 с настоящим Claude Code, Python 3.8/3.9, git старше 2.34 — не проверялись.

## Источники

- Локальные, 07.12.2026:
  - отчёты `trading/results/kit_round6_fix.md`, `recheck6_attack.md`, `recheck6_operator.md`;
  - скрипты кругов 2–6 из раздела 4;
  - `STATUS.md` (абзац «Правило для облачных сессий» и пункт о публичном репозитории, коммит `9681aff`; только чтение);
  - комплект `trading/deploy/*` на `cabffa9` и рабочее дерево.
- Окружение этого облачного контейнера (раздел 3): `env`, `type -a`, `.git/hooks`, `git config --local`, `git status --ignored -uall` — только чтение.
- Песочница `/tmp/claude-0/s/914018208470/scratchpad/kit_round7_fix/` (логи `log/`).
- GitHub: обращений не было.
- Инструменты: git 2.43, git-lfs 3.4.1, OpenSSH `/usr/bin/ssh-keygen`, Python 3.11.
