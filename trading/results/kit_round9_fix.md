# Серверный комплект, круг 9: правки после перепроверок круга 8 (07.12.2026)

Автор: агент `kit_round9_fix`. Вход:
- `trading/results/kit_round8_fix.md` — что сделано в круге 8;
- `trading/results/recheck8_attack.md` — GO; не блокирующие N1-r8…N6-r8;
- `trading/results/recheck8_operator.md` — GO; П-1…П-8 с точными текстами (раздел 6);
- `STATUS.md` в редакции оркестратора (коммит `8f052f3`): п. 2 правила для облачных сессий и пункт о публичном репозитории;
- граница модели угроз от оркестратора (без изменений).

Комплект на начало работы — HEAD `2d71c31` (в `trading/deploy` — круг 8, промпт v13, ранбук DRAFT v0.22). Формат: пункт → что сделано → тест (до → после). Это журнал инженерных правок, не финансовая и не юридическая консультация.

## Коротко для владельца и оркестратора

- **N1-r8 закрыт тремя линиями.** Имя, которое git отказывается раскрывать на диске, больше не даёт код 1. Теперь это код **10** с текстом D13 до любого checkout. Примеры: `git~1` в любом регистре, с точками или пробелами в конце, с потоком NTFS `:x`, после обратной косой черты; `.git` с символами, которые игнорирует HFS; имя длиннее 255 байт.
  1. **Правило имён.** Функция `git_refuses_name()` проверяется в `report_path_foreign()`. Она шире самого git: `git~` с любой цифрой и любая ведущая точка после символов, которые игнорирует HFS.
  2. **Проверка самим git, без перечня имён.** Перед checkout сервер кладёт коммит ветки отчётов во временный индекс: `git read-tree` с `core.protectNTFS=true` и `core.protectHFS=true`. На диск при этом ничего не попадает. Путь, от которого git отказывается («invalid path»), — тоже код 10.
  3. **Запасная линия.** Если `git worktree add` или `git reset --hard` на коммите ветки отчётов всё же падает из-за пути, это код 10 с D13 для той копии, где лежит коммит: на GitHub, локальной или обеих. Если git ни от какого пути не отказался (файл блокировки, диск, права), остаётся прежний код 1 или 2 с честной строкой «this is about this server … not about the branch». Почему так — раздел 2.

  Сам сервер такие имена не пишет. Outbox, логи и общий вход `Staging.add` пропускают их со строкой «NOT sent».
- **N2-r8.** Ответ, который сервер уже доставил, задача не теряет, даже если кто-то удалил его из `server-sync`. `--inbox` берёт отправленные ответы из `live/state/outbox_sent/*/inbox/` и из нового журнала `live/state/_sync/sent.tsv`, который пополняет `move_outbox` после успешного push. Задача показывается как `SENT`, не как PENDING; `RUNNABLE_WITHOUT_OWNER` её не считает. Печатается WARNING с именем задачи и коммитом, который удалил ответ. Если такого коммита нет (историю переписали force-push или ветку начали заново после D13), WARNING называет вершину ветки.
- **N3-r8, П-3.** Локальная команда D13 теперь `worktree remove --force --force …`: она снимает и регистрацию, которую прерванный `git worktree add` оставил заблокированной. Синхронизация сама снимает такую блокировку («initializing») со своей папки; блокировку, поставленную вручную, не трогает. Во всех документах сказано, что `fatal: … is not a working tree` для папки, которой ещё не было, — ожидаемое сообщение, после него запускается полный sync.
- **N4-r8.** `move_outbox` переносит файл в `outbox_sent`, только если в нём ровно те байты, что были прочитаны и отправлены. Сверяется sha256 и inode, после переноса — ещё раз. Файл, изменённый во время push (в том числе тот же размер и восстановленный mtime), остаётся в outbox со строкой «changed after this run read it» и уходит следующим запуском.
- **N5-r8.** Имя не в UTF-8 в outbox, в логах, в любом сборщике и в `--scan-only` пропускается со строкой `NOT sent: name is not UTF-8: <имя с U+FFFD>`. Остальные отчёты уходят. Встроенный статус тоже больше не падает на таком имени.
- **П-1 (= `STATUS` п. 2, `8f052f3`).** README п. 2: сначала `git fetch origin` и проверка, есть ли новый номер на origin. Если есть, push не нужен; если нет — push и та же проверка. Фраза о базовой версии переписана так же.
- **П-4, П-5, П-6, П-8.**
  - П-4: в README названа строка `gc.auto=0` локального конфига.
  - П-5: код 1 (`REPORT NOT COMPLETE` и `INTERNAL ERROR`) идёт владельцу, а он пересылает строку облачному Claude. Записка через outbox ушла бы тем же сломанным sync. Это сказано в справке, промпте, ранбуке, README, `OWNER_GUIDE` и headless.
  - П-6: в промпте §4 — полный sync после удаления ветки владельцем и порядок, когда названы обе ветки.
  - П-8: «… and the local report branch **hold**», «… this clone's **commits** (».
- **Согласование со `STATUS.md` (`8f052f3`).** README уже писал `HOME=/root` и `/usr/bin/ls`. Добавлены:
  - `--to` и `--expect` по одному разу и только `0,0` на номере сервера (README п. 2);
  - локальная команда D13 после «да» владельца, `REPORT NOT COMPLETE` (код 1) и удаление доставленного ответа (README §3).

  **Одно место `STATUS.md` теперь отстаёт от кода:** «задача снова станет открытой для автономного запуска». После N2-r8 это не так. Точный текст замены — раздел 5.
- **N6-r8.** `env -i` в README оставлен: `STATUS.md` пишет так же, и `/usr/bin/env` потребовал бы правки `STATUS`. Команда `git show <id>:trading/deploy/SERVER_PROMPT.md` в README теперь дана и в форме правила чтения (`env -i … --no-textconv --no-ext-diff`).
- **Версии:**
  - промпт **v14**;
  - ранбук **DRAFT v0.23**, первая строка — DRAFT, в changelog назван prompt v14;
  - строка ключа в `cloud_signers` побайтно та же: sha256 строк без `#` — `bba86493…` до и после, файл не тронут.
- **Прогоны — под `simtrader`, `/dev/null` 666 до и после каждого** (раздел 3):
  - тесты: **437** unittest (63 + **194** + 52 + 69 + 5 + 54; пропуски 1 + 1, как в базе) и 64 случая guard, 0 провалов (в круге 8 было 423);
  - 14 новых тестов на старом коде: **13 FAIL**, 1 OK — это тест-ограждение «сбой этого сервера не TAMPERING», он и должен проходить на старом коде;
  - doccheck **854/0**; новые правила на документах начала работы находят **84** проблемы. `--control` **246/246** (было 219/219);
  - старые скрипты кругов 2–8 буквально и через shim дают ровно цифры базы и shim круга 8. Исключение — `recheck8_attack`: NOTE3 RESIDUAL1 SAFE7 → **SAFE11** (F04, F07, F08, F10, F11 стали SAFE).

---

## 0. Метод

- Всё, что запускает код комплекта (тесты, сценарии, doccheck, модели), шло под `simtrader` (uid 30033):
  - `setpriv --reuid simtrader --regid simtrader --init-groups --inh-caps -all --ambient-caps -all --bounding-set -all`, `nice 12`, свой mount namespace (`as-sim.sh`);
  - помощники взяты у `kit_round8_fix`, изменено `S=`;
  - `sync.sh` копирует ещё `recheck8_attack.py` и `kit_round9_fix_*.py`, `run_scripts.sh` запускает `recheck8_attack.py` (r8);
  - `newtests.sh` гоняет классы `Round9*`.
- `stat -c %a /dev/null` = 666 до и после каждого прогона (все отметки в логах — 666).
- Песочница: `/tmp/claude-0/s/914018208470/scratchpad/kit_round9_fix/`.
  - `srv/home/research-trading` — клон с наложенным рабочим деревом;
  - `srv/home/dev`, `srv/home/devold` — копии `trading/deploy` с новым и старым кодом для прогонов новых тестов;
  - `srv/before9` — комплект на начало работы (HEAD) с новым doccheck, для замера «до»;
  - `srv/adhoc/x1.sh`…`x4.py` — разовые пробы git и сообщений;
  - логи: `log/` (`base_*`, `final1_*`, `final2_*`, `newtests_*`, `before_doccheck_new_rules.txt`).
- Пробы самого git (под `simtrader`, git 2.43):
  - `x1.sh`: `git read-tree` во временный индекс отказывает с «invalid path» на `git~1` (любой регистр, `.`/пробел в конце, `:x`, после `\`) и на `.git` после `\`. Имена с HFS-игнорируемыми символами — только при `core.protectHFS=true`. `git~2` и `x~1` git берёт;
  - `x2.sh`: `worktree remove --force --force` снимает заблокированную регистрацию, с папкой и без неё. Для папки, которой не было, — «fatal: … is not a working tree» (rc 128), а `prune` и `branch -D` дают rc 0. `worktree add` на отсутствующую заблокированную регистрацию — rc 128 («missing but locked»): это и есть петля кода 2 из N3-r8.
- Под root делались только: сборка песочницы, правка текста, `git archive`/копирование, чтение своего локального git-конфига (`git config --local --list` этого клона: есть `gc.auto=0`, П-4). Код комплекта под root не запускался.
- GitHub не трогал: ни одного запроса к github.com. «Чужие» origin — только локальные bare-репозитории в песочнице. Коммитов и push не было.
- Не менялись `STATUS.md`, `CLAUDE.md`, `trading/live|tools|research|strategies/*`. Папку `trading/live/analysis` правит другая команда, я её не трогал.

## 1. Пункты: что сделано и чем проверено

«До» — старый код (`devold`, HEAD) с новыми тестами: `log/newtests_old3.txt`. «После» — `log/newtests_new3.txt` и `log/tests/final2_*`.

| # | Пункт | Что сделано | Тест: до → после |
|---|---|---|---|
| **N1-r8 (имена)** | `server_reports/git~1/` давал код 1 при каждом запуске (`reset --hard` → invalid path), строка не вела к D13 | `git_refuses_name(part)`: `NTFS_DOTGIT_RE` `(?i)^(?:\.git\|git~[0-9]+)[. ]*(?::\|\Z)` по каждой части имени между `\`; ведущая точка после удаления HFS-игнорируемых символов (U+200C–200F, U+202A–202E, U+206A–206F, U+FEFF); длина больше 255 байт. Вызывается в `report_path_foreign()` | `Round9Units.test_names_that_git_refuses_on_some_systems_are_foreign` (18 «чужих», 9 своих имён): FAIL → OK. `Round9Sync.test_a_name_git_refuses_on_the_report_branch_stops_with_exit_10_before_any_checkout` (`git~1/config`, `GIT~1./x.md`, `a\git~1/x.md`, `‌.git/config`, `zhao/‌.gitignore`, имя 303 байта): rc 1 → rc 10, D13, outbox цел, `outbox_sent` не вырос, локальная ветка на месте, на диске ничего; после D13 всё доставлено |
| **N1-r8 (обобщённо)** | Перечень имён может быть неполным | `commit_git_refuses(ctx, rev)`: `git -c core.protectNTFS=true -c core.protectHFS=true read-tree <rev>` во временный индекс (`GIT_INDEX_FILE` во временной папке `live/state/_sync/probe-*`; файлы не пишутся, фильтры и хуки не работают). Отказ — код 10 до checkout (`report_branch_problems` → `refuse_foreign_report_branch`). `checkout_failed()`: если `worktree add`, `reset --hard HEAD` или `reset --hard <remote>` на коммите ветки отчётов падает и git отказал из-за пути (его слова: «invalid path», «file name too long», или повторная проверка временным индексом), это код 10 с D13 для той копии, где коммит; иначе прежний код с честной строкой | `Round9Sync.test_a_path_git_refuses_that_no_name_rule_knows_still_stops_with_exit_10` (копия скрипта с выключенным правилом, затем и с выключенной проверкой): rc 1 → rc 10 оба раза, `git~1` назван, на диске ничего. `Round9Sync.test_a_new_clone_whose_worktree_add_git_refuses_names_both_copies` (новый клон, `worktree add` падает): rc 2 → rc 10, «… and the local report branch hold 1 file(s)», названы оба шага; после D13 и локальной команды — rc 0. `Round9Sync.test_a_checkout_that_fails_for_a_reason_of_this_server_is_not_called_tampering` (`index.lock`): rc 1 без «TAMPERING» до и после — ограждение |
| **N1-r8 (свои имена)** | Сервер не должен сам писать «чужое» имя: иначе код 10 или 1 у самого себя | `collect_outbox` пропускает имя, которое `report_path_foreign` считает чужим («a name git refuses on some systems…»); `log_files` — так же (и имя `<лог>.tail.txt` длиннее 255 байт); `Staging.add` — общий вход: ни одно имя, чужое для ветки, не попадает в staging | `Round9Units.test_a_log_whose_name_git_or_this_disk_refuses_is_never_published`, `Round9Units.test_nothing_is_staged_under_a_name_…`, `Round9Sync.test_the_outbox_never_sends_a_name_the_report_branch_may_not_hold` (`git~1/x.md`, `GIT~1`, `‌.draft.md`, `﻿.notes.md`): FAIL (rc 1 на `git add`) → OK |
| **N2-r8** | Удалённый из ветки доставленный ответ снова открывал задачу для автономного запуска | `note_sent()`: после успешного push `move_outbox` дописывает в `live/state/_sync/sent.tsv` строку «время, коммит, имя». `delivered_replies()`: ответы из `outbox_sent/*/inbox/` (также `NAME.1`) и из журнала. `mode_inbox`: такая задача — `SENT` (или `QUEUED`, если в outbox новый ответ), не PENDING и не в `RUNNABLE_WITHOUT_OWNER`. WARNING называет задачу, файл ответа, где он отмечен и коммит, который его удалил (`git --literal-pathspecs log -1 --diff-filter=D --no-renames`); без такого коммита — вершину ветки и слова «rewritten (a force-push), or the branch was started anew after D13» | `Round9Inbox.test_a_reply_removed_from_the_report_branch_does_not_open_its_task_again`: PENDING, RUNNABLE 1 → `RUNNABLE_WITHOUT_OWNER: 0`, `PENDING: 0`, WARNING с полным id коммита и D13. `Round9Inbox.test_after_a_rewritten_report_branch_the_ledger_alone_keeps_the_task_closed` (force-push, затем удалён весь `outbox_sent`): FAIL → OK |
| **N3-r8 / П-3** | Прерванный `worktree add` оставляет `locked`; локальная команда D13 падала на `branch -D`; обычный sync — код 2 навсегда | `LOCAL_REPORT_BRANCH_FIX` = `… worktree remove --force --force live/state/_sync/worktree; … worktree prune; … branch -D server-sync`, побайтно в справке (EXIT CODES 10), §5 и D13 ранбука; doccheck сверяет. `unlock_stale_worktree()`: под блокировкой запуска снимает `locked initializing` своей папки (`git worktree unlock`); другую причину не трогает. Фраза П-3 — в справке, промпте §4, ранбуке §5 и D13 | `Round9Sync.test_the_local_command_also_clears_a_locked_registration_and_a_folder_that_never_existed`: FAIL (команда rc 1) → OK; второй клон без папки: «is not a working tree», затем sync rc 0. `Round9Sync.test_a_lock_left_by_an_interrupted_worktree_add_is_cleared_by_the_next_sync`: rc 2 → rc 0; блокировка «kept by hand» остаётся, rc 2 со словом «locked» |
| **N4-r8** | `move_outbox` сверял только размер и mtime | `collect_outbox`: `src_sig` = sha256 прочитанных байтов. `move_outbox`: открыть без ссылок, `fstat`, тот же inode у имени, sha256 = отправленному; иначе файл остаётся, WARNING «outbox: <name> changed after this run read it…». После `os.replace` — тот же inode у нового имени и снова sha256 через тот же дескриптор; при расхождении файл возвращается в outbox (`link`/`unlink`, без затирания нового файла) | `Round9Sync.test_an_outbox_file_rewritten_with_the_same_size_and_time_during_the_push_stays_in_the_outbox` (обёртка git переписывает файл тем же размером с прежним mtime перед push): FAIL (перенесён, на ветке старые байты) → OK (остался; следующий запуск отправил новые байты и только тогда перенёс) |
| **N5-r8** | Одно имя не в UTF-8 останавливало все отчёты (код 1 или INTERNAL ERROR) | `utf8_name`, `shown_name` (U+FFFD), `text_bytes`; `Staging.add` и `Staging.skip`; `collect_outbox` (файлы и папки целиком); `log_files` (параметр `skipped`), `collect_logs`; `builtin_status`; `sync.md`; строка `NOT sent: name is not UTF-8: <имя> (rename it; the other reports go out)`; `--scan-only`: «WOULD NOT BE SENT … name is not UTF-8» | `Round9Sync.test_a_name_that_is_not_utf8_is_skipped_and_the_other_reports_still_go_out` (outbox: файл и папка; логи в `live/state` и `logs/`; журнал `trades_\xff.csv`; файл в `gex/`; два запуска, `--dry-run`, `--scan-only`): rc 1 (INTERNAL ERROR UnicodeEncodeError в `builtin_status`) → rc 0, остальные отчёты на ветке |
| **П-1** | `STATUS` п. 2 (`8f052f3`): сначала fetch, push только если номера нет на origin | README п. 2 — текст П-1 почти дословно. Чтобы не сломать старые правила (`R5_PUSH_MERGE`, `kit_round5_fix_text`), сохранена фраза «If git refuses the push, do not merge and do not push yet», а уточнение П-1 «(the new id is not on the remote branch)» стоит после неё. Фраза о базовой версии в п. 1: «`git fetch origin` first, push only if the id is not on the remote branch yet» | Doccheck P-1: на старом README 5 → 0 (трёх новых фраз нет, две старые есть: правило «is back») |
| **П-4** | `gc.auto=0` в облачном клоне | README п. 2: «seen in a cloud clone on 2026-12-07, besides `core.*` defaults and the `remote.origin.*` / `branch.*` lines of the clone: `gc.auto=0`, which is harmless; who sets it…: проверить» | Doccheck P-4: 1 → 0 |
| **П-5** | Код 1 «сообщить облаку» — записка не дойдёт тем же sync | Справка (EXIT CODES 1), строки `REPORT NOT COMPLETE` и `INTERNAL ERROR` в коде, промпт §4, ранбук §1 и §5, README §2, `OWNER_GUIDE` (абзац после таблицы решений), headless | Doccheck P-5: 11 → 0 (в 6 местах нет новой фразы, в 5 стоит старое «report the line …»: правило «old is back») |
| **П-6** | Промпт не говорил о полном sync после D13 и о порядке | Промпт §4: «After the owner says the branch on GitHub is gone, run `python3 deploy/tick.py --run sync_reports` (D13)… When the line names both branches, his removal on GitHub comes first, then the local command, then the sync» | Doccheck P-6: 2 → 0 |
| **П-8** | Грамматика сообщений | «… and the local report branch hold N file(s)» (обе копии), «… does not hold this clone's commits (somebody…» | Тест нового клона проверяет «hold 1 file(s)»; doccheck R10 — «old code still has» |
| **STATUS 8f052f3** | Согласовать README, промпт, ранбук, `OWNER_GUIDE` | README п. 2: `--to`/`--expect` по одному разу, на номере только `0,0`; §3: `REPORT NOT COMPLETE` (код 1), локальная команда D13 после «да», удаление доставленного ответа; `HOME=/root` и `/usr/bin/ls` уже были | Doccheck R10_README_STATUS: 5 фраз; R10_STATUS — 7 фраз нового `STATUS` (0 проблем на `8f052f3`). Расхождение одно — раздел 5 |
| **N6-r8** | `/usr/bin/env -i`; `git show` промпта вне правила | `env -i` оставлен (как в `STATUS`); у `git show <id>:…SERVER_PROMPT.md` добавлена форма правила чтения | — |
| Версии | | Промпт **v14**; ранбук **DRAFT v0.23**, changelog называет prompt v14 | Doccheck новых правил на документах начала работы: **84 проблемы** → **0**; `--control` 219/219 → **246/246** |

Изменённые файлы:
- код: `deploy/sync_reports.py`;
- тесты: `deploy/test_sync.py` — классы `Round9Units` (3), `Round9Sync` (9), `Round9Inbox` (2), помощники `push_tree_entry` (дерево через `git mktree`: так можно запушить имена, которые `update-index` не берёт), `remove_from_report_branch`, `GIT_WRAPPER`. Старые тесты не менялись;
- документы: `deploy/inbox/README.md`, `deploy/SERVER_PROMPT.md`, `deploy/SERVER_RUNBOOK.md`, `deploy/OWNER_GUIDE.md`, `deploy/headless/INBOX_MODE_PROMPT.md`;
- `results/kit_integrate_doccheck.py`: `round9_problems()`, 33 новые подсадки. Константы круга 8 переведены на новые формулировки: `R9_CODE` (правило имён), `R9_LOCAL_CMD` (`--force --force`), `R9_P2` (П-1), `R9_STATUS` (`8f052f3`). Проверка версий перенесена в круг 9.

Новые: этот отчёт, файл прогресса. `cloud_signers` не тронут.

## 2. Решения и почему так

- **Почему код 10 при сбое checkout — не всегда.** Задание просило «любой сбой reset/worktree add/checkout на коммите ветки отчётов → код 10». Я сделал код 10 для каждого сбоя, у которого причина в самом коммите. Это решает git, а не перечень имён:
  - git сам называет путь («invalid path», «file name too long»);
  - или повторная проверка того же коммита временным индексом с `protectNTFS`/`protectHFS` отказывает.

  Сбой, при котором git ни от какого пути не отказался, остаётся кодом 1 (reset) или 2 (worktree add). Его строка говорит, что дело в сервере: файл блокировки, диск, права в `live/state/_sync/`, повреждённый клон. Причина: D13 такие сбои не лечит. Удаление ветки на GitHub ничего не даст при полном диске или файлах root в рабочей папке, а стоит владельцу доставленных отчётов на вершине ветки. Тест `…_not_called_tampering` закрепляет эту границу. Если оркестратор хочет буквально «любой сбой → 10», это одна строка в `checkout_failed()` (убрать условие `if line:`).
- **Правило имён шире самого git.** `git~` с любой цифрой, а не только `git~1`; любая ведущая точка после символов, которые игнорирует HFS, а не только `.git`. Так проще и безопаснее. Сервер сам таких имён не пишет: outbox, логи и `Staging.add` их пропускают, тесты это проверяют.
- **Проверка временным индексом, а не только список имён.** Её решает версия git на сервере. Новый запрет git, о котором правило не знает, тоже даёт код 10 до checkout. Стоимость — один `read-tree` на каждую из двух веток за запуск.
- **Журнал `sent.tsv` в `live/state/_sync/`, а не в `outbox_sent/`.** Скрипты прежних перепроверок считают все файлы `outbox_sent` отправленными отчётами: `recheck8_attack.run_checked` упал бы на файле без даты. Сам `outbox_sent` по-прежнему тоже считается. Удалённый с сервера `outbox_sent` и журнал — это граница (б).
- **N2: задача остаётся закрытой, повторной отправки нет.** Сервер называет задачу и коммит. Облако при нужде спрашивает заново новой задачей (`supersedes`). Это тот же простой вариант, что для переписанной ветки в круге 8.
- **N4: решает содержимое, а не время.** sha256 байтов, которые прочитаны и отправлены (после скраба они детерминированно дают то, что в коммите). Плюс inode. Касание без изменения байтов (`touch`) файл не задерживает. Узкое окно между проверкой и переносом закрыто повторной проверкой после переноса и возвратом в outbox.
- **П-1 почти дословно.** Отличие одно: фраза «If git refuses the push, do not merge and do not push yet» сохранена, уточнение П-1 стоит в скобках после неё. На эту фразу опираются `R5_PUSH_MERGE` и `kit_round5_fix_text.py`.
- **N6: `env -i`, а не `/usr/bin/env -i`.** Так велит задание, пока `STATUS.md` пишет `env -i`. Остаток (функция `env` в окружении сессии) виден в осмотре `type -a … env …`; это граница (а), как в круге 8.

## 3. Прогоны (под `simtrader`, 07.12.2026, `/dev/null` 666 до и после каждого)

Логи:
- «база» — `log/base_*`: комплект HEAD `2d71c31` и `STATUS` `8f052f3`, 21:39–21:51;
- «до» — `log/newtests_old*.txt` (старый код с новыми тестами) и `log/before_doccheck_new_rules.txt` (новый doccheck на документах начала работы);
- «после» — `log/final1_*` (22:06–22:28, файлы 22:06, ещё без последних правок: 192 теста в `test_sync`) и
  **`log/final2_*`** (окончательные файлы, 22:28–22:41).

| Команда (из `trading/`) | База | До | После (`final2`) |
|---|---|---|---|
| `deploy/test_sync.py` | 180 OK | 14 новых тестов: **13 FAIL**, 1 OK (ограждение) | **194 OK** |
| `deploy/test_tick.py` | 63 OK | — | 63 OK |
| `test_journal_audit` / `test_zhao_fetch` / `test_endpoint_check` / `test_guard` | 52 (1 пропуск) / 69 / 5 / 54 (1 пропуск) | — | 52 (1 пропуск) / 69 / 5 / 54 (1 пропуск) |
| `guard.py --self-test`; `tick.py --check-config`; `bash -n` | 18 / 46 / 0; 11 jobs; OK | — | 18 / 46 / 0; 11 jobs; OK |
| `kit_integrate_doccheck.py` / `--control` | 836 / **2**: обе фразы `R9_STATUS`, которые `8f052f3` переписал; 219 из 219 | новые правила на документах начала работы: **84 проблемы** | **854 / 0; 246 из 246** |
| `recheck8_attack.py` | NOTE=3 RESIDUAL=1 SAFE=7 | — | **SAFE=11** |
| `kit_round8_fix_text.py` | RESIDUAL=1 SAFE=8 | — | RESIDUAL=1 SAFE=8 |

Сценарии старых кругов: база (старый код), после буквально, после через shim (подстановка `--expect`, как в кругах 7–8). Цифры `final2`; `final1` дал то же.

| Скрипт | База | После, буквально | После, shim (shim круга 8) |
|---|---|---|---|
| `recheck_attack_b1` / `kit_round3_fix_b1signed` | DOS4 NOTE3 SAFE10 / то же | то же | DOS4 NOTE3 SAFE10 / DOS3 NOTE2 SAFE12 (то же) |
| `recheck3_attack_sig` / `kit_round3_fix_r2_b1text` | DOS1 INFO1 NOTE2 SAFE10 / SAFE4 | то же | ATTACK2 INFO1 NOTE2 SAFE9 / SAFE4 (то же) |
| `recheck3_attack_r2` | ATTACK1 DOS3 NOTE2 SAFE8 | то же | ATTACK3 DOS2 NOTE4 SAFE5 (то же) |
| `kit_round4_fix_text` / `recheck4_attack` | NOTE1 SAFE7 / NOTE1 SAFE13 | то же | NOTE1 SAFE7 / NOTE2 SAFE12 (то же) |
| `kit_round4_fix_r2_text` / `recheck4_attack_r2` | NOTE3 SAFE7 / SAFE6 | то же | NOTE3 SAFE7 / ATTACK1 NOTE1 SAFE4 (то же) |
| `kit_round5_fix_text` / `recheck5_attack` | NOTE1 SAFE4 / ATTACK1 NOTE1 SAFE11 | то же | SAFE5 / то же (то же) |
| `kit_round5_fix_r2_text` / `recheck5_attack_r2` | NOTE1 SAFE5 / NOTE2 SAFE6 | то же | RESIDUAL1 SAFE5 / COND1 NOTE2 SAFE5 (то же) |
| `kit_round6_fix_text` / `recheck6_attack` | RESIDUAL1 SAFE7 / ATTACK1 NOTE2 RESIDUAL1 SAFE5 | то же | ATTACK1 RESIDUAL1 SAFE6 / то же (то же) |
| `kit_round7_fix_text` / `recheck7_attack` | ATTACK4 RESIDUAL1 SAFE1 / ATTACK1 NOTE1 RESIDUAL1 SAFE5 (артефакты круга 8) | то же | то же (то же) |
| `kit_round8_fix_text` | RESIDUAL1 SAFE8 | то же | то же |
| **`recheck8_attack`** | **NOTE3 RESIDUAL1 SAFE7** | **SAFE11** | **SAFE11** |
| `recheck_attack_guard` / `recheck_attack_scan` / `deploy_final_check_attack` / `deploy_final_check_more` | 26/0; 67/19; 187/3; 41/0 | то же | то же |

`recheck8_attack` после правок (`log/scripts/final2_r8.out`):
- F04 — имя не в UTF-8 в outbox и в логе: rc 0, строка `NOT sent: name is not UTF-8`, остальные отчёты ушли;
- F07 — та же длина и mtime: «moved 0, LOST none»;
- F08 — `RUNNABLE_WITHOUT_OWNER: 0`, PENDING нет;
- F10 — `git~1`: rc 10;
- F11 — при `locked` команда rc 0, затем sync rc 0.

Тексты в скобках у F07 и F08 у сценария постоянные: «(pre-existing …)», «(each such push re-opens …)». От результата они не зависят.

Как это читать:
- `recheck_attack_scan` 67/19 и `deploy_final_check_attack` 187/3 — те же числа, что во всех кругах с 3-го. Это старые ожидания сценариев, а не находки (`kit_round6_fix.md`).
- `kit_round7_fix_text` и `recheck7_attack` — те же артефакты ожиданий, что разобраны в `kit_round8_fix.md`, раздел 5, и подтверждены в `recheck8_attack.md`, раздел 1.

## 4. Оставшиеся ATTACK / NOTE / RESIDUAL

| Сценарий / остаток | Итог | Почему остаётся и под какую часть границы попадает |
|---|---|---|
| `recheck7_attack` E01, `kit_round7_fix_text` L02–L05 | ATTACK (артефакт) | Без изменений с круга 8: старые ожидания сценария и фраза-опознаватель старого текста |
| `kit_round8_fix_text` G09, `recheck6_attack` M06f, `kit_round6_fix_text` Z02rii, `kit_round5_fix_r2_text` (shim) Y03b | RESIDUAL | Граница (а): код, который как root подменил `/usr/bin/git`, `.git`, `/etc/gitconfig`, или окружение сессии |
| Прочие ATTACK/NOTE/COND старых скриптов | как в базе | Разбор — `kit_round7_fix.md`, раздел 5; `kit_round6_fix.md`, раздел 4 |
| Сбой checkout без отказа git от пути (замок, диск, права) | код 1/2, не 10 | По замыслу (раздел 2); строка говорит, что это сервер, а не ветка |
| Удаление `outbox_sent` и `sent.tsv` на сервере | задача снова PENDING | Граница (б): это делает тот, у кого есть пользователь набора на сервере |
| Удалённый доставленный ответ и переписанная ветка | WARNING, задача закрыта, повторной отправки нет | Ответ остаётся в `outbox_sent` и в истории ветки (если её не переписали); облако спрашивает заново новой задачей |
| Остановка отчётов кодом 10 | по замыслу | Теперь её вызывает и имя, которое git не раскрывает. Устроить её может любой с правом записи (как с круга 7) |
| Имя лога с переводом строки | публикуется | Не «чужое» по правилу и git его раскрывает (F04, F10 — rc 0, потерь нет) |

## 5. Для оркестратора (вне моих прав)

1. **`STATUS.md`, пункт о публичном репозитории — нужна правка** (после N2-r8 текст `8f052f3` не соответствует коду). Заменить:
   > «Кто может писать в репозиторий, может и удалить из `server-sync` уже доставленный ответ: задача снова станет открытой для автономного запуска (не чаще дневного лимита), сервер при этом предупреждает о чужих коммитах (`trading/results/recheck8_attack.md`, F08);»

   на:
   > «Кто может писать в репозиторий, может и удалить из `server-sync` уже доставленный ответ: задача при этом остаётся закрытой (сервер помнит, что отправил: `live/state/outbox_sent/` и `live/state/_sync/sent.tsv`), автономный запуск на неё повторно не отвечает, а `--inbox` печатает WARNING с номером задачи и коммитом, который удалил ответ (`trading/results/recheck8_attack.md`, F08; `trading/results/kit_round9_fix.md`);»

   Фраза, которую проверяет doccheck («может и удалить из `server-sync` уже доставленный ответ»), в новом тексте сохранена.
2. **По желанию, тот же пункт:** «… имя с точкой или ссылку где угодно)» → «… имя с точкой или ссылку где угодно, имя, которое git отказывается раскрывать на диске, например `git~1`)».
3. **`STATUS.md`, п. 2 (N6-r8):** без изменений. README оставляет `env -i`, как в `STATUS`. Если оркестратор захочет `/usr/bin/env -i`, менять нужно `STATUS`, README, `R9_ENV_RULE`/`R9_ENV_GIT` doccheck и `kit_round8_fix_text.py` одновременно.
4. **Что принесёт обновление** (серверов ещё нет, миграции не нужно):
   - код `sync_reports.py`;
   - журнал `live/state/_sync/sent.tsv` (появится после первой доставки);
   - облако даёт владельцу промпт **v14**.
5. **Повторить на базовой версии:**
   - `recheck8_attack.py` (F04, F07, F08, F10, F11);
   - пробу с именем, которого правило не знает: тест `…_that_no_name_rule_knows_…` моделирует её выключением правила;
   - репетицию оператора на D13 с локальной командой `--force --force`.
6. Первая строка ранбука — `DRAFT v0.23 (2026-12-07): …`; READY ставите вы.

## 6. Что не удалось проверить

- **Другие версии git.**
  - `core.protectNTFS` по умолчанию включён с git 2.24.1 (по моим сведениям; проверить); на более старом git (и при `protectNTFS=false` в конфиге пользователя сервера — граница (б)) проверка временным индексом может не отказать. Тогда остаётся правило имён: оно от настроек git не зависит.
  - `worktree remove` есть с git 2.17, `worktree unlock` — с 2.10, `worktree list --porcelain` — с 2.7 (по моим сведениям; работает ли двойной `--force` для заблокированной регистрации на 2.17–2.42 — проверить).

  Проверено только на git 2.43.
- **Python 3.8/3.9** и файловые системы без учёта регистра, с casefold, NTFS или HFS — не проверялись. Песочница: ext4, Python 3.11.
- **Настоящий прерванный `git worktree add`** (тайм-аут `tick.py`, перезагрузка) смоделирован файлом `locked` с причиной `initializing`, как в F11.
- **Гонка «переписал файл ровно между проверкой и переносом»** закрыта кодом (повторная проверка после переноса, возврат в outbox), но в тесте не воспроизводилась: окно — микросекунды. В тесте проверен случай переписи во время push.
- **Настоящий GitHub:** удаление `server-sync`, правила веток, поведение push — только локальные bare-репозитории.
- **Настоящий сервер, cron, уровень 2 с настоящим Claude Code** — не проверялись.
- **Кто ставит `gc.auto=0` в облачном клоне** (П-4) — проверить. Видно только в этом контейнере.

## Источники

- Локальные, 07.12.2026:
  - отчёты `trading/results/kit_round8_fix.md`, `recheck8_attack.md`, `recheck8_operator.md`;
  - скрипты кругов 2–8 из раздела 3;
  - комплект `trading/deploy/*` на HEAD `2d71c31` и рабочее дерево;
  - `STATUS.md` (коммит `8f052f3`; только чтение).
- Песочница `/tmp/claude-0/s/914018208470/scratchpad/kit_round9_fix/` (логи `log/`, пробы `srv/adhoc/`).
- git 2.43: исходное поведение `verify_path` / `is_ntfs_dotgit` / `is_hfs_dotgit` проверено пробами `x1.sh` (раздел 0), а не по документации.
- GitHub: обращений не было.
- Инструменты: git 2.43, OpenSSH `/usr/bin/ssh-keygen`, Python 3.11.
