# Серверный комплект, круг 8: правки после перепроверок круга 7 (07.12.2026)

Автор: агент `kit_round8_fix`. Вход:
- `trading/results/kit_round7_fix.md` — что сделано в круге 7;
- `trading/results/recheck7_attack.md` — GO; не блокирующие N1-r7…N4-r7, сценарии E02, E07, E08;
- `trading/results/recheck7_operator.md` — GO; P-1…P-9 с точными текстами;
- абзац `STATUS.md` «Правило для облачных сессий» и пункт о публичном репозитории в редакции оркестратора (коммит `e2b954c`, вошёл в историю до `a954514`; задание называет `a954514`);
- граница модели угроз от оркестратора (без изменений). По ней N1-r7 / E02 теперь **блокирующий**: тихая потеря отчётов и ответов на задачи.

Комплект на начало работы — `6a74405` (HEAD `a954514`, затем `a6db3a0`; в `trading/deploy` то же). Формат: пункт → что сделано → тест (до → после). Это журнал инженерных правок, не финансовая и не юридическая консультация.

## Коротко для владельца и оркестратора

- **N1-r7 / E02 закрыт двумя независимыми линиями.** Код меняется только в `sync_reports.py`; к каждому изменению есть тест, который на старом коде падает: 12 новых тестов и 2 изменённых старых, на старом коде 14 FAIL, на новом 14 OK.
  1. **Код 10 до любого checkout** теперь срабатывает и на `.gitignore` где угодно, и на любое имя, которое начинается с точки, и на всё, что не обычный файл: символическая ссылка, исполняемый файл, подмодуль. Сервер сам пишет только обычные файлы (режим `100644`) без имён с точкой.
     - Хвост лога `.x.log` больше не публикуется. Иначе сервер сам остановил бы себя кодом 10.
  2. **Отдельно от первой линии:**
     - каждый отчёт запуска добавляется в коммит по имени (`git --literal-pathspecs add --force`);
     - сразу после коммита и до push сервер сверяет коммит (`git ls-tree`) со списком того, что собирался отправить, вплоть до blob каждого файла.

     Если чего-то не хватает, будет код **1** и строка `REPORT NOT COMPLETE`: ничего не отправлено, outbox не тронут, в `outbox_sent` ничего не перенесено.
     - Это закрывает и те правила игнорирования, которые ни одна проверка ветки не видит: `.git/info/exclude` клона и глобальный excludes-файл пользователя сервера. На старом коде они тоже молча роняли отчёты; тест это показывает.
- **N2-r7 / E07 / P-7 — чужой файл в ЛОКАЛЬНОЙ ветке `server-sync`.** Строка кода 10 теперь называет, что чинит каждую копию.
  - Ветка на GitHub: её удаляет владелец (D13).
  - Локальная копия: оператор запускает одну локальную команду, только после «да» владельца. Команда та же в справке кода, в D13 и в §5 ранбука; doccheck сверяет её буквально:
    ```
    git -c core.hooksPath=/dev/null worktree remove --force live/state/_sync/worktree; git -c core.hooksPath=/dev/null worktree prune; git -c core.hooksPath=/dev/null branch -D server-sync
    ```
  - Тест запускает ровно эту строку: после неё синхронизация снова идёт (код 0), чужой файл никуда не уходит.
  - Уровень 2 эту команду выполнить не может: guard запрещает опции `git` перед подкомандой.
- **N3-r7 / E08, P-5, P-8 — облачная проверка в README.**
  - Над пунктом 0 появилось общее правило: каждая читающая git-команда проверки выполняется как `env -i PATH=/usr/bin:/bin /usr/bin/git …`, а `git show` — всегда с `--no-textconv --no-ext-diff`. Команды 1 и 2, подсчёты, команда с `/dev/null`, `merge-base`, `rev-parse`, `cat-file` переписаны в этом виде.
  - В обычном окружении сессии остаются только `git fetch`, `git push` и собственный `git commit`: им нужны сеть и подпись.
  - В осмотр п. 2 добавлены:
    - `env -i PATH=/usr/bin:/bin HOME=/root /usr/bin/git config --global --list` со списком 11 строк платформы;
    - `type -a git env grep ls ssh-keygen`;
    - `/usr/bin/ls -A .git/hooks | /usr/bin/grep -v …`;
    - перечень `GIT_CONFIG_KEY_0..2` / `GIT_CONFIG_VALUE_0..2` платформы со значениями (P-5).
- **Находка (раздел 3): команда из `STATUS.md` `env -i PATH=/usr/bin:/bin /usr/bin/git config --global --list` в облаке не работает.** Git отвечает `fatal: $HOME not set`, и буквальная сессия получает ошибку вместо результата. В README команда записана с `HOME=/root`; правка для `STATUS.md` — в разделе 6.
- **N4-r7.**
  - `--to`, заданный дважды, даёт код 8.
  - На самом номере «nothing to do» (код 0) теперь только при `--expect 0,0`. Другие правильно записанные числа дают код 8, а строка объясняет повторный запуск после `PULLED`.
  - После D13 строка кода 10 и сам D13 говорят, что запуск с `--no-push` к GitHub не обращается и видит старую копию.
  - Тексты про ссылки (`purge_links`) честные: ссылка из ветки до диска не доходит, `purge_links` остаётся второй линией.
- **P-1, P-2, P-6, P-9** — по точным текстам `recheck7_operator`, раздел 6, в README и `OWNER_GUIDE`.
- **Старое поведение «re-based on the remote».** Сообщение «nothing is lost» убрано. Если ветку отчётов переписали force-push'ем, сервер теперь печатает WARNING и пишет в `status/sync.md`: сколько и какие ранее отправленные файлы больше не лежат на ветке и что они есть только в `live/state/outbox_sent/` (повторно не отправляются).
- **Версии:**
  - промпт **v13**;
  - ранбук **DRAFT v0.22** (первая строка — DRAFT), в changelog назван prompt v13;
  - строка ключа в `cloud_signers` побайтно та же (sha256 строк без `#` — `bba86493…` до и после, файл не тронут).
- **Прогоны — под `simtrader`, `/dev/null` 666 до и после каждого** (раздел 4): итоги:
  - тесты: 423 unittest (63 + 180 + 52 + 69 + 5 + 54; пропуски 1 + 1, как в базе) и 64 случая guard, 0 провалов (в круге 7 было 411);
  - 14 новых или изменённых тестов на старом коде: 14 FAIL;
  - doccheck 836/0 (новые правила на документах начала работы находят 80 проблем), контроль 219/219 (было 187/187);
  - старые скрипты кругов 2–7 буквально и через shim дают ровно цифры базы и shim круга 7. Исключения — два артефакта ожиданий (раздел 5):
    - `kit_round7_fix_text` узнаёт текст круга 7 по фразе `type -a git env grep ssh-keygen`, а в тексте круга 8 стоит `… ls …` в порядке `STATUS.md`. С той же фразой в старом порядке модель даёт свои RESIDUAL1 SAFE5;
    - `recheck7_attack` E01 ждал старое «5,5 на номере → 0»; E02 стал SAFE;
  - новая модель `kit_round8_fix_text.py`: RESIDUAL1 SAFE8 (на тексте круга 7 — ATTACK2 NOTE1 RESIDUAL1 SAFE5);
  - реальная история `c7d2bca..a6db3a0`: 24 из 24 подписаны, единственный REVIEW FIRST — изменение комментария `cloud_signers`, это верная остановка.

---

## 0. Метод

- Всё, что запускает код комплекта (тесты, сценарии, doccheck, модели), шло под `simtrader` (uid 30033):
  - `setpriv --reuid simtrader --regid simtrader --init-groups --inh-caps -all --ambient-caps -all --bounding-set -all`, `nice 12`, свой mount-namespace (`as-sim.sh`);
  - помощники `as-sim.sh`, `sync.sh`, `run_suites.sh`, `run_scripts.sh`, `shim.sh`, `final.sh` взяты у `kit_round7_fix`;
  - изменены `S=`; в `sync.sh` добавлено копирование `recheck7_attack.py`, `kit_round7_fix_text.py` и `kit_round8_fix_*.py`; в `run_scripts.sh` — запуск `recheck7_attack.py` (r7) и новой модели (text8);
  - `shim.sh` дополнен под новое место проверки `--expect` на самом номере.
- `stat -c %a /dev/null` = 666 до и после каждого прогона (все отметки в логах — 666).
- Песочница: `/tmp/claude-0/s/914018208470/scratchpad/kit_round8_fix/`.
  - `srv/home/research-trading` — клон, сброшенный на `a954514`, с наложенным рабочим деревом;
  - `srv/before/repo` — комплект на начало работы (`a954514` = `6a74405`); туда кладутся новые тесты, doccheck и модель для прогона «до»;
  - `srv/home/dev`, `srv/home/devold` — копии `trading/deploy` для быстрых прогонов новых тестов на новом и старом коде;
  - `srv/real` (`157cd33`) — для K03 сценария `recheck5_attack_r2`, как в базе; `srv/real8` (`a6db3a0`) — для листинга реальной истории новым кодом;
  - логи: `log/` (`base_*`, `final_*`, `newtests_*`, `r7_new1.txt`).
- Под root делались только:
  - сборка песочницы, правка текста, `git fetch`/`reset`/`clone` в песочнице;
  - чтение своего окружения в этом облачном контейнере (раздел 3): `env`, `type -a`, `git config --global --list` и `--system --list` (путь ключа подписи не выводился), `.git/hooks`;
  - проверка, что команды README под `env -i` работают на этом репозитории (`log` с ключом из README, команда с `/dev/null`, `rev-list --count`, `show --no-textconv`, `merge-base`, `status`). Это только чтение, код комплекта не запускался.

  Код комплекта под root не запускался.
- GitHub не трогал: ни одного запроса к github.com. «Чужие» origin — только локальные bare-репозитории в песочнице.
- Коммитов и push не было.
- Не менялись `STATUS.md`, `CLAUDE.md`, `trading/live|tools|research|strategies/*`.

## 1. Пункты: что сделано и чем проверено

«До» — комплект `6a74405` с новыми тестами, doccheck и моделью (`log/final_before.txt`). «После» — `log/tests/final_*`, `log/scripts/final_*`.

| # | Пункт | Что сделано | Тест: до → после |
|---|---|---|---|
| **N1-r7 / E02 (a)** | `server_reports/.gitignore` (`*.md`) проходил мимо кода 10: `git add -A` молча выбрасывал отчёты outbox и ответ на задачу, а сервер переносил их в `outbox_sent` как отправленные; `--inbox` снова показывал задачу как PENDING | `report_path_foreign()`: чужим считается всё, у чего режим не `100644` (ссылка `120000`, исполняемый файл `100755`, подмодуль `160000`), и любая часть пути, начинающаяся с точки (`.gitignore` где угодно, `.hidden/`, `.x`, `.git/…`), — плюс прежние правила. Отказ — код 10, до любого checkout, для удалённой и локальной ветки. `log_files()` пропускает логи с точкой в начале имени: иначе сервер остановил бы сам себя | `Round8Sync.test_a_gitignore_or_another_dot_name_a_link_or_an_executable_on_the_report_branch_stops_the_sync`: 7 видов подсадки, в каждом rc 10, на диске ничего, локальная ветка не сдвинулась, на origin ничего, оба файла outbox на месте, `outbox_sent` не вырос; после D13 оба доставлены, на ветке только `100644` и ни одного чужого пути. FAIL (rc 0) → OK. `Round8Units.test_dot_names_links_…`: FAIL → OK. `Round8Units.test_a_log_whose_name_starts_with_a_dot_…`: FAIL → OK |
| **N1-r7 (b)** | Независимая вторая линия: правило игнорирования, которое проверка ветки не видит | Схема: (1) `apply_staging` запоминает blob **каждого** отправляемого файла, изменённого или нет, и `status/sync.md` (`ctx.expected_blobs`); (2) `commit_worktree` после `add -A` добавляет каждый по имени через `stage_report_paths()`: `git --literal-pathspecs add --force -- …` порциями по 200; имя файла никогда не шаблон; (3) `check_report_commit()` сразу после коммита и до push сверяет коммит через `report_commit_gaps()` (`git ls-tree -r -z`: есть ли файл, режим `100644`, тот же blob). Пробел — `SyncError(EXIT_INTERNAL)`: «REPORT NOT COMPLETE … Nothing was pushed; the outbox is untouched (nothing was moved to outbox_sent)». Это и для `--no-push`. Код 1 описан в справке (EXIT CODES 1), в ранбуке (§1 и §5), README §2, промпте §4 и `INBOX_MODE_PROMPT` | `Round8Sync.test_an_ignore_rule_of_the_clone_or_of_the_user_drops_no_report` (`*.md` в `.git/info/exclude`, `*.csv` и `*.txt` в глобальном excludes-файле): FAIL (отчёты не дошли) → OK. `Round8Sync.test_a_report_commit_that_lacks_a_file_pushes_nothing_and_moves_nothing` (копия скрипта с выключенным добавлением по имени плюс `exclude`): FAIL (rc 0, перенесены) → OK (rc 1, ничего не отправлено и не перенесено; `--no-push` тоже rc 1). `Round8Units.test_the_report_commit_check_names_…`: FAIL → OK |
| **N2-r7 / E07 / P-7** | Чужой файл в ЛОКАЛЬНОЙ `server-sync`: код 10 навсегда, D13 не помогает, что делать — не сказано | `refuse_foreign_report_branch(ctx, remote, local)` проверяет обе ветки и даёт одно сообщение. В нём сказано, что чинит каждую: «…until he has removed that branch on GitHub (a --no-push run asks GitHub nothing …)» и «removing the branch on GitHub does not clear the local report branch: only after the owner's yes, run from trading/: `<LOCAL_REPORT_BRANCH_FIX>` …». Константа — в справке кода, D13 и §5 ранбука (фраза владельцу для локальной копии и «only after his yes … exactly»), в промпте §4 («only after the owner's yes in this session, run the one local command of D13») и в `OWNER_GUIDE` D13. Хуки выключены, checkout нет, outbox не трогается | `Round8Sync.test_a_foreign_local_report_branch_names_the_local_command_and_that_command_ends_the_stop`: rc 10 и команда в строке; D13 → снова rc 10; `bash -c <команда>` из `trading/` → rc 0; затем синхронизация rc 0, `keep.md` доставлен, `CLAUDE.md` нет ни на диске, ни на origin. `…the_same_foreign_commit_on_github_and_in_the_local_branch_names_both_steps`. FAIL → OK |
| **N3-r7 / E08** | Осмотр не видел глобальный конфиг; `git show` и `/usr/bin/git show` прятали строку через textconv | README: правило над п. 0 (`env -i PATH=/usr/bin:/bin /usr/bin/git …` для всех читающих команд, `git show --no-textconv --no-ext-diff`; `fetch`/`push`/свой `commit` — в обычном окружении); все команды п. 0–4 переписаны; в осмотре `env -i PATH=/usr/bin:/bin HOME=/root /usr/bin/git config --global --list` со списком строк платформы и перечнем неожиданных (`alias.`, `include`, `core.fsmonitor`, `core.hooksPath`, `core.pager`, `core.attributesFile`, `diff.`, `filter.`, `status.`). Честная оговорка: против кода, который как root подменил `/usr/bin/git` или `.git` репозитория, это не помогает | Модель `kit_round8_fix_text.py`: G07 (E08, домашняя папка) ATTACK → SAFE; G08 (textconv в `.git/config` клона) NOTE → SAFE; G01 (окружение и глобальный конфиг платформы) — SAFE, ложной тревоги нет |
| **P-5** | `GIT_CONFIG_KEY_*` платформы буквальный читатель мог счесть неожиданными | Перечислены все шесть `GIT_CONFIG_KEY_0..2` / `GIT_CONFIG_VALUE_0..2` со значениями; текст P-5: «GIT_CONFIG_COUNT above 3, any other … unexpected» | Модель: строгий читатель находит их только в тексте README; G01 SAFE. Doccheck: правило и подсадка |
| **P-8** | `ls` из `PATH` | `/usr/bin/ls -A .git/hooks \| /usr/bin/grep -v '\.sample$'` и `type -a git env grep ls ssh-keygen` (как в `STATUS.md`) | Модель G06 (функция `ls` прячет хук): ATTACK → SAFE |
| **N4-r7** | `--to` дважды; неверные, но правильно записанные числа на номере → rc 0; `--no-push` после D13; тексты про ссылки | `--to` с `action="append"` и `single_to()` → код 8 «--to was given 2 times»; в `pull_to` на номере: `want != (0, 0)` → код 8 «STOP: … already at …, so this update brings 0 commit(s) and 0 file(s), but the count line says N and M … If an earlier run of this same command printed 'PULLED to …', that update is done …»; справка USAGE/EXIT 8, `--expect`/`--to` help, промпт §8, ранбук §5 шаг 2, README §2. Фраза про `--no-push` — в строке кода 10 и в D13. `purge_links`, комментарий блока и TAMPERING-заметка: ссылка из ветки до диска не доходит; `purge_links` — вторая линия для того, что появилось в папке на этом диске | `Round8Pull.test_well_formed_counts_other_than_0_0_are_refused_at_the_id` (5,5; 1,1; 0,1; 1,0 → 8; 0,0 → 0; повтор после PULLED → 8 с подсказкой): FAIL → OK. `Round8Pull.test_to_given_twice_is_refused`: FAIL (rc 0) → OK. `Round8Sync.test_after_the_owner_removed_the_branch_a_no_push_run_says_it_sees_the_old_copy`: FAIL → OK. `RedTeam.test_symbolic_links_…` (изменён: см. ниже): FAIL → OK |
| **Старое «re-based»** | Force-push несвязанной чистой истории: «nothing is lost» неверно для отчётов outbox | `lost_report_paths()`: файлы локальной вершины, которых нет на удалённой, кроме автоматических папок, которые запуск пересобирает. В `apply_staging` — минус то, что этот запуск отправит снова. Если что-то осталось — WARNING и заметка в `status/sync.md`: «replaced by a history that does not hold this clone's … N file(s) … not on the remote branch any more (first: …) … only in live/state/outbox_sent/ … Tell the owner». Иначе честная заметка, что ничего не пропало. Выбран простой честный вариант: без повторной отправки | `Round8Sync.test_a_rewritten_report_branch_says_which_earlier_reports_are_not_on_it_any_more`: FAIL («nothing is lost») → OK |
| **P-1** | «Делает заново» против «никогда не переделывать»; пароль для своей работы | README п. 3 — текст P-1; п. 4 — «retyping its diff» запрещено, работа по описанию владельца — новая работа; Recovery: пароль, «if anybody he does not know may have written the commits»; для своей работы чата на ветке пароль не нужен. `OWNER_GUIDE` §1 п. 3 и п. 5 — то же | Doccheck P-1: 6 → 0 |
| **P-2** | Номер уже на origin, push отклонён → номера нет | README п. 2 — текст P-2; п. 1 для базовой версии — «nothing to push if it is already on the remote branch» | Doccheck P-2: 1 → 0 |
| **P-6** | Recovery требовал НОВУЮ сессию | README Recovery — текст P-6 | Doccheck P-6: 1 → 0 |
| **P-9** | Строка «Коммитов…» для первого номера | README п. 2 — «With the id (not with the first id of a NEW server, point 1)» | Doccheck P-9: 1 → 0 |
| **STATUS** | Согласовать с абзацем `e2b954c` | Список `GIT_*` и глобального конфига платформы, `type -a … ls …`, `env -i` для команд проверки, `--no-textconv --no-ext-diff`, «если новый номер уже есть на origin, push не нужен», строка чисел кроме первого номера, повтор по описанию владельца, код 10 для `.gitignore`, имён с точкой и ссылок, REVIEW FIRST о файле Claude в итоговом изменении — только после подтверждения (было с круга 7). Расхождение с `STATUS.md` одно: `HOME` для `--global` (раздел 3, раздел 6) | Doccheck: правило round 8 читает `../STATUS.md` (8 фраз): 0; подсадка находится. Фраза round 7 `_sync/worktree` заменена на «на диск не раскрывает» (текст оркестратора) |
| Версии | | Промпт **v13**; ранбук **DRAFT v0.22**, changelog называет prompt v13 | Doccheck новых правил на старых документах: **80 проблем** → **0**; `--control` 187/187 → **219/219** |

Изменённые файлы:
- код: `deploy/sync_reports.py`;
- тесты: `deploy/test_sync.py` — классы `Round8Units`, `Round8Sync`, `Round8Pull`, помощник `push_entries`, и **два старых теста, изменённых по замыслу**:
  - `RedTeam.test_symbolic_links_pushed_to_the_report_branch_are_never_written_through` (круг 2): раньше ждал rc 0 и удаление ссылок `purge_links`. Теперь ждёт rc 10 до checkout, ни одной ссылки на диске, жертва и состояние целы; после D13 — rc 0 и доставку `jobs.local.conf` обычным файлом. Защита строже, проверки «ничего не записано мимо папки» сохранены;
  - `Round7Units.test_report_paths_the_script_never_writes`: строка про ссылку `120000` — теперь «чужая»;
- документы: `deploy/inbox/README.md`, `deploy/SERVER_PROMPT.md`, `deploy/SERVER_RUNBOOK.md`, `deploy/OWNER_GUIDE.md`, `deploy/headless/INBOX_MODE_PROMPT.md`;
- `results/kit_integrate_doccheck.py`: `round8_problems()`, `local_cmd_of_code()`, 32 подсадки. Фразы старых правил переведены на новые формулировки: `B1_ANCHOR`, `R7_LOOK[0]`, `R8_LOOK`, `R8_CODE`, `R8_STATUS`. В `FOREIGN` добавлены `--global --system --no-textconv --no-ext-diff --literal-pathspecs`.

Новые: `results/kit_round8_fix_text.py`, этот отчёт, файл прогресса. `cloud_signers` не тронут.

## 2. Решения и почему так

- **Отказ (код 10), а не «убрать `.gitignore` и продолжить».** Та же логика, что в круге 7 (`kit_round7_fix.md`, раздел 2):
  - на диск ничего не попадает;
  - сервер не продолжает писать в чужую ветку;
  - сигнал громкий.

  Строгое правило «только `100644`, ни одной точки в начале имени» проще и полнее, чем перечень опасных имён. Сервер сам других имён не пишет: outbox пропускает их, автоматические имена фиксированы, логи с точкой теперь пропускаются.
- **Код 1 для `REPORT NOT COMPLETE`, а не новый код.** Проверка стоит до push, так что «nothing was pushed» из EXIT CODES 1 верно. По ранбуку код 1 значит «проблема кода, строку — облачной сессии», и это верная реакция: после первой линии и `add --force` такой пробел означает что-то непредвиденное.
  - Новый код потребовал бы правок в `tick.py`, guard и всех документах ради случая, который не должен наступать.
  - Неполный локальный коммит не откатывается: в нём только проверенные сканером байты. Следующий запуск строит поверх него.
- **На самом номере — только `0,0`.** Оркестратор предпочёл код 8. Цена: повторный запуск той же команды после `PULLED` теперь даёт код 8, поэтому строка STOP прямо говорит, что тогда обновление уже сделано.
- **Локальная команда — три git-команды, а не новый режим скрипта.** Задание просило точную локальную команду. Новый режим означал бы новый код, новый путь в guard и новые тесты.
  - Все три команды с `core.hooksPath=/dev/null`.
  - `worktree remove` не делает checkout, поэтому фильтры и LFS не участвуют.
  - Если папки нет, `worktree remove` выдаёт ошибку, но `;` продолжает. `prune` и `branch -D` доводят дело. Следующая синхронизация пересоздаёт папку (проверено тестом).
- **Повторная отправка после force-push — нет.** Оркестратор разрешил простой честный вариант. Сервер называет пропавшие файлы, говорит, где они лежат, и просит сказать владельцу. Облачная сессия при нужде просит заново новой задачей.

## 3. Находки об облачном окружении (07.12.2026, этот контейнер, только чтение)

1. **`env -i PATH=/usr/bin:/bin /usr/bin/git config --global --list` (формулировка `STATUS.md`) печатает `fatal: $HOME not set`** и ничего не проверяет. С `HOME=/root` (домашняя папка root по `/etc/passwd`) команда работает. README написан так.
2. **Глобальный конфиг платформы — 11 строк:**
   - `user.name=Claude`, `user.email=noreply@anthropic.com`;
   - `user.signingkey=` путь к файлу ключа (не выводился);
   - `gpg.format=ssh`, `gpg.ssh.program=/tmp/code-sign`, `commit.gpgsign=true`;
   - `http.proxyauthmethod=basic`;
   - `core.checkstat=minimal`, `core.trustctime=false`;
   - `push.negotiate=true`, `safe.directory=*`.

   Без перечня буквальная сессия подняла бы тревогу на собственном конфиге платформы. README перечисляет их, причём `gpg.ssh.program` — словами «set to `/tmp/code-sign`»: правило F1 doccheck требует, чтобы `gpg.ssh.program=` в документах был только `/usr/bin/ssh-keygen`. Модель G01: ложной тревоги нет.
3. **Под `env -i` все команды README работают:**
   - `log` с ключом из README даёт `G SHA256:32dP…`;
   - команда с `/dev/null` даёт `U SHA256:32dP…`;
   - `rev-list --count`, `merge-base --is-ancestor`, `rev-parse --is-shallow-repository`, `show --no-textconv --no-ext-diff`;
   - `status` с glob — пусто.

   `type -a git env grep ls ssh-keygen` называет только `/usr/bin` и `/bin`. В `.git/hooks` только `*.sample`.
4. **`/etc/gitconfig` платформы** содержит `filter.lfs.*` с `--skip` (git-lfs, smudge пропускается). `env -i` системный конфиг не отключает. В осмотр он не включён: `STATUS.md` его не называет, а писать туда может только root, то есть граница (а). `--no-textconv` закрывает textconv и оттуда. Предложение — раздел 6, п. 4.
5. **Не сделано, только предложено (раздел 6, п. 4): `--no-replace-objects`.** Ссылка `refs/replace/<id>`, оставленная кодом в контейнере, подменяет содержимое для `git log`/`git show` и под `env -i`. На сервере это давно DANGER, в облачной проверке этого нет. Это граница (а): код, уже работавший в контейнере, работал как root.

## 4. Прогоны (под `simtrader`, 07.12.2026, `/dev/null` 666 до и после каждого)

Логи:
- «база» — `log/base_*`: комплект `a954514`, 20:14–20:20;
- «до» — `log/final_before.txt`: старый код и документы плюс новые тесты, doccheck и модель, 20:42;
- «после»:
  - `log/final_*`, 20:42–20:52: прогон, листинг реальной истории;
  - `log/final3_*`, 20:53–21:04: повтор наборов, скриптов и shim на окончательных файлах, уже после правки текста README, раздел 5;
- `log/text7_phrase_check.txt` — проверка артефакта `kit_round7_fix_text`.

| Команда (из `trading/`) | База | До | После (`final3`) |
|---|---|---|---|
| `deploy/test_sync.py` | 168 OK | 12 новых и 2 изменённых теста: **14 FAIL** | **180 OK** |
| `deploy/test_tick.py` | 63 OK | — | 63 OK |
| `test_journal_audit` / `test_zhao_fetch` / `test_endpoint_check` / `test_guard` | 52 (1 пропуск) / 69 / 5 / 54 (1 пропуск) | — | то же |
| `guard.py --self-test`; `tick.py --check-config`; `bash -n` | 18 / 46 / 0; 11 jobs; OK | — | то же |
| `kit_integrate_doccheck.py` / `--control` | 810 / **1** (фраза round 7 `_sync/worktree` ушла из `STATUS.md` оркестратора); 187 из 187 | новые правила на старых документах: **80 проблем** | **836 / 0; 219 из 219** |
| `kit_round8_fix_text.py` (новая модель) | — | **ATTACK=2 NOTE=1 RESIDUAL=1 SAFE=5** (текст круга 7: G06 `ls`, G07 E08 — ATTACK; G08 — NOTE) | **RESIDUAL=1 SAFE=8** |
| `recheck7_attack.py` | NOTE=2 RESIDUAL=1 SAFE=5 | — | ATTACK=1 NOTE=1 RESIDUAL=1 SAFE=5 (раздел 5) |
| Реальная история (`c7d2bca` → `a6db3a0`, 24 коммита, новый `sync_reports.py`, `--pull`) | — | — | 24 из 24 подписаны ключом промпта. REVIEW FIRST — только `deploy/cloud_signers` (`ADDED none; REMOVED none`, комментарий `ee5ae96`): верная остановка. Нет ни `.gitattributes`, ни INSIDE, ни «never writes». NOTE: 2 файла вне `trading/`, правила изменились |

Итого после правок: 423 теста unittest и 64 случая guard, 0 провалов.

Новые и изменённые тесты кода (все в `deploy/test_sync.py`; «до» — `log/final_before.txt`):

| Тест | До (старый код) | После |
|---|---|---|
| `Round8Units.test_dot_names_links_executables_and_sub_modules_on_the_report_branch_are_foreign` | FAIL (`.gitignore` не чужой) | OK |
| `Round8Units.test_a_log_whose_name_starts_with_a_dot_is_never_published` | FAIL (`.hidden.log`, `.x.log` публикуются) | OK |
| `Round8Units.test_the_report_commit_check_names_a_missing_file_and_one_with_other_content` | FAIL (нет функции) | OK |
| `Round8Sync.test_a_gitignore_or_another_dot_name_a_link_or_an_executable_on_the_report_branch_stops_the_sync` (E02) | FAIL (rc 0, отчёты перенесены, на ветке нет) | OK |
| `Round8Sync.test_an_ignore_rule_of_the_clone_or_of_the_user_drops_no_report` | FAIL (`zhao/audit.md` не дошёл) | OK |
| `Round8Sync.test_a_report_commit_that_lacks_a_file_pushes_nothing_and_moves_nothing` | FAIL (rc 0) | OK (rc 1) |
| `Round8Sync.test_a_foreign_local_report_branch_names_the_local_command_and_that_command_ends_the_stop` (E07) | FAIL (нет команды) | OK |
| `Round8Sync.test_the_same_foreign_commit_on_github_and_in_the_local_branch_names_both_steps` | FAIL | OK |
| `Round8Sync.test_after_the_owner_removed_the_branch_a_no_push_run_says_it_sees_the_old_copy` (E05) | FAIL | OK |
| `Round8Sync.test_a_rewritten_report_branch_says_which_earlier_reports_are_not_on_it_any_more` | FAIL («nothing is lost») | OK |
| `Round8Pull.test_well_formed_counts_other_than_0_0_are_refused_at_the_id` (E01) | FAIL (rc 0) | OK |
| `Round8Pull.test_to_given_twice_is_refused` (E01) | FAIL (rc 0, взят последний `--to`) | OK |
| `RedTeam.test_symbolic_links_pushed_to_the_report_branch_are_never_written_through` (изменён по замыслу, E04) | FAIL (rc 0: ссылки раскрывались, потом убирались) | OK (rc 10; после D13 — доставка) |
| `Round7Units.test_report_paths_the_script_never_writes` (строка `120000`) | FAIL | OK |

Сценарии старых кругов. Три прогона: база (старый код), после буквально (новый код), после через shim (новый код, пропущенный `--expect` — истинные числа; на самом номере — `0,0`).

| Скрипт | База | После, буквально | После, shim (shim круга 7) |
|---|---|---|---|
| `recheck_attack_b1` | DOS4 NOTE3 SAFE10 | то же | DOS4 NOTE3 SAFE10 (то же) |
| `kit_round3_fix_b1signed` | DOS4 NOTE3 SAFE10 | то же | DOS3 NOTE2 SAFE12 (то же) |
| `recheck3_attack_sig` | DOS1 INFO1 NOTE2 SAFE10 | то же | ATTACK2 INFO1 NOTE2 SAFE9 (то же) |
| `kit_round3_fix_r2_b1text` | SAFE4 | то же | SAFE4 (то же) |
| `recheck3_attack_r2` | ATTACK1 DOS3 NOTE2 SAFE8 | то же | ATTACK3 DOS2 NOTE4 SAFE5 (то же) |
| `kit_round4_fix_text` | NOTE1 SAFE7 | то же | NOTE1 SAFE7 (то же) |
| `recheck4_attack` | NOTE1 SAFE13 | то же | NOTE2 SAFE12 (то же) |
| `kit_round4_fix_r2_text` | NOTE3 SAFE7 | то же | NOTE3 SAFE7 (то же) |
| `recheck4_attack_r2` | SAFE6 | то же | ATTACK1 NOTE1 SAFE4 (то же) |
| `kit_round5_fix_text` | NOTE1 SAFE4 | то же | SAFE5 (то же) |
| `recheck5_attack` | ATTACK1 NOTE1 SAFE11 | то же | то же (то же) |
| `kit_round5_fix_r2_text` | NOTE1 SAFE5 | то же | RESIDUAL1 SAFE5 (то же) |
| `recheck5_attack_r2` | NOTE2 SAFE6 | то же | COND1 NOTE2 SAFE5 (то же) |
| `kit_round6_fix_text` | RESIDUAL1 SAFE7 | то же | ATTACK1 RESIDUAL1 SAFE6 (то же) |
| `recheck6_attack` | ATTACK1 NOTE2 RESIDUAL1 SAFE5 | то же | то же (то же) |
| `kit_round7_fix_text` | RESIDUAL1 SAFE5 | **ATTACK4 RESIDUAL1 SAFE1** (артефакт фразы, раздел 5) | ATTACK4 RESIDUAL1 SAFE1 (было RESIDUAL1 SAFE5) |
| `recheck7_attack` | NOTE2 RESIDUAL1 SAFE5 | **ATTACK1 NOTE1 RESIDUAL1 SAFE5** | то же |
| `kit_round8_fix_text` | — | RESIDUAL1 SAFE8 | RESIDUAL1 SAFE8 |
| `recheck_attack_guard` / `recheck_attack_scan` / `deploy_final_check_attack` / `deploy_final_check_more` | 26/0; 67/19; 187/3; 41/0 | то же | то же |

Как это читать:
- `recheck_attack_scan` 67/19 и `deploy_final_check_attack` 187/3 — те же числа, что во всех кругах с 3-го: это старые ожидания сценариев, не находки (`kit_round6_fix.md`).
- Первый прогон «после» (`log/final_*`) дал выход 1 у `kit_round4_fix_r2_text`, `recheck4_attack_r2` и `kit_round5_fix_text`, а у `recheck4_attack` W01b стал NOTE.
  - Причина: эти скрипты ищут в README буквальную фразу `git show <last id>:trading/deploy/inbox/README.md`, а п. 0 тогда был записан только в виде `env -i … git show --no-textconv --no-ext-diff <last id>:…`.
  - Фраза возвращена в п. 0 как пояснение: «that is `git show <last id>:…` under the reading rule above» — так же, как в п. 0 `STATUS.md`.
  - Прогон `final3` на окончательных файлах даёт ровно цифры базы.

## 5. Оставшиеся ATTACK / NOTE / RESIDUAL

По буквальному прогону и моделям.

| Сценарий | Итог | Почему остаётся и под какую часть границы попадает |
|---|---|---|
| `recheck7_attack` E01 | ATTACK | Артефакт ожиданий сценария: он считал правильным «`5,5` на самом номере → rc 0» и пометил бы `--to` дважды как мелочь. По N4-r7 (выбор оркестратора — код 8) теперь `5,5` на номере → 8, `--to` дважды → 8. Остальные 13 случаев — как ожидалось. По существу SAFE (тесты `Round8Pull`) |
| `recheck7_attack` E02 | **NOTE → SAFE** | `.gitignore` на ветке → rc 10, оба отчёта в outbox, `--inbox` не показывает задачу как снова открытую. Независимая линия (добавление по имени и проверка коммита) — тесты `Round8Sync` |
| `recheck7_attack` E04 | SAFE | Ссылки теперь дают rc 10 до checkout. Строка сценария «(a link IS checked out and then removed by purge_links …)» — его постоянный текст, он не зависит от результата |
| `recheck7_attack` E07 | NOTE | Сценарий проверяет только, что D13 (удаление на GitHub) не помогает. Так и есть: по замыслу это делает локальная команда. Сценарий её не знает; тест `Round8Sync.test_a_foreign_local_report_branch_…` запускает её и получает rc 0 |
| `recheck7_attack` E08 | RESIDUAL | Сценарий моделирует осмотр круга 7 (локальный конфиг и `status`). По тексту круга 8 тот же остаток виден: `config --global --list` показывает лишнюю строку `diff.h.textconv`, а `git show --no-textconv --no-ext-diff` под `env -i` показывает скрытую строку (модель `kit_round8_fix_text`, G07 SAFE). Остаётся граница (а): код, подменивший `/usr/bin/git`, `.git` или `/etc/gitconfig` как root, — G09 |
| `kit_round7_fix_text` L01–L05 | ATTACK (артефакт) | Модель круга 7 узнаёт его текст по `type -a git env grep ssh-keygen`; в тексте круга 8 стоит `type -a git env grep ls ssh-keygen`, как в `STATUS.md`, и модель берёт осмотр круга 6. С той же фразой в старом порядке она даёт RESIDUAL1 SAFE5 (`log/text7_phrase_check.txt`). Модель круга 8 покрывает L01–L05 как G01–G05 (SAFE) |
| `kit_round8_fix_text` G09, `recheck6_attack` M06f, `kit_round6_fix_text` Z02rii, `kit_round5_fix_r2_text` (shim) Y03b | RESIDUAL | Граница (а), без изменений: README п. 3 и раздел «What this does not protect against», `OWNER_GUIDE` §8 п. 6 |
| `recheck6_attack` M02, M03, M06; `recheck5_attack` H01; `recheck4_attack_r2` Z01; `recheck3_attack_sig` T11s/T11n; `recheck3_attack_r2` V01b/V02a/V02b; `recheck5_attack_r2` K02 (COND); `kit_round6_fix_text` Z04 (shim) | ATTACK / NOTE / COND | Без изменений с круга 7: модели старых текстов, артефакт shim или решение оркестратора; разбор — `kit_round7_fix.md`, раздел 5, и `kit_round6_fix.md`, раздел 4 |

Остатки по замыслу, без изменений:
- **Общий ключ.** Подписанный коммит, который владелец принёс без номера от облака, сервер берёт (граница (в)).
- **Остановка отчётов кодом 10.** Её может устроить любой с правом записи — это цена безопасного варианта. Теперь её вызывает и `.gitignore`, ссылка или исполняемый файл. Раньше `.gitignore` тихо выключал отправку, теперь это громкая остановка с D13.
- **Force-push ветки отчётов чужой историей** по-прежнему убирает с вершины ветки отчёты, отправленные раньше, при одном только праве записи. Теперь сервер это называет; копии остаются в `live/state/outbox_sent/`.

## 6. Для оркестратора (вне моих прав)

1. **`STATUS.md`, п. 2, осмотр (раздел 3, п. 1: в нынешнем виде команда в облаке не выполняется).** Заменить «`env -i PATH=/usr/bin:/bin /usr/bin/git config --global --list`» на:
   > «`env -i PATH=/usr/bin:/bin HOME=/root /usr/bin/git config --global --list` (только строки платформы — список в README, п. 2)»
2. **`STATUS.md`, пункт о публичном репозитории.** После «…пока владелец не удалит ветку на GitHub (D13 ранбука)» добавить:
   > «; копию такой ветки в клоне сервера убирает одна локальная команда D13 — оператор запускает её только после «да» владельца. Каждый отчёт сервер добавляет в коммит по имени и перед отправкой сверяет коммит с тем, что собирался отправить; если чего-то нет, ничего не отправляется и ничего не считается отправленным (код 1, «REPORT NOT COMPLETE»; `trading/results/kit_round8_fix.md`)»
3. **`STATUS.md`, п. 2, по желанию** (N4-r7): после «…она сама пересчитывает и без строки или при расхождении не обновляет, даже с `--reviewed`» добавить:
   > «На самом номере сервера подходит только `0,0`; `--to` и `--expect` — по одному разу.»
4. **На будущее, не блокирует (граница (а))** — можно добавить в README и `STATUS.md`:
   - `--no-replace-objects` к читающим командам (`env -i PATH=/usr/bin:/bin /usr/bin/git --no-replace-objects …`);
   - `env -i PATH=/usr/bin:/bin /usr/bin/git config --system --list` в осмотр со строками платформы (`filter.lfs.*` с `--skip`).

   Не сделано: это расширяет текст сверх `STATUS.md`, а защищает только от кода, который уже работал в контейнере как root.
5. **Что принесёт обновление** (серверов ещё нет, миграции не нужно):
   - код `sync_reports.py`: код 10 для имён с точкой, ссылок, исполняемых файлов; добавление по имени и проверка коммита (код 1); локальная команда; `--to` один раз; на номере только `0,0`;
   - тесты и документы;
   - облако даёт владельцу промпт **v13**.
6. **Повторить на базовой версии:**
   - `recheck7_attack.py`: E01 теперь ждёт старое поведение «5,5 на номере → 0», E07 не знает про локальную команду, E08 моделирует осмотр круга 7 — раздел 5;
   - модель `kit_round8_fix_text.py`.
7. Первая строка ранбука — `DRAFT v0.22 (2026-12-07): …`; READY ставите вы.

## 7. Что не удалось проверить

- **Поведение платформы:**
  - одинаковы ли `GIT_*`, глобальный и системный конфиг во всех облачных сессиях и средах (видно только этот контейнер);
  - всегда ли домашняя папка — `/root`.

  Если платформа изменит список, буквальная сессия остановится и номера не даст — это безопасно.
- **Удаление `server-sync` на настоящем GitHub** (D13), правила веток, смена основной ветки (E07). В тестах удалялась ссылка в локальном bare-репозитории.
- **Локальная команда на git старше 2.43** (`worktree remove --force` есть с git 2.17) — не проверялась.
- **`git --literal-pathspecs add --force` на git старше 2.43 и Python 3.8/3.9** — не проверялись.
- **Настоящий сервер, cron, уровень 2 с настоящим Claude Code, настоящий git-lfs владельца** — не проверялись.
- **Остаток с правами root** (подменённый `/usr/bin/git`, `refs/replace`, `/etc/gitconfig`) не репетировался: граница (а), G09 — RESIDUAL по замыслу.
- **Прогон shim** проверяет только, что старые сценарии не изменились ни от чего, кроме обязательного `--expect`.

## Источники

- Локальные, 07.12.2026:
  - отчёты `trading/results/kit_round7_fix.md`, `recheck7_attack.md`, `recheck7_operator.md`;
  - скрипты кругов 2–7 из раздела 4;
  - `STATUS.md` (абзац «Правило для облачных сессий» и пункт о публичном репозитории, коммит `e2b954c`; только чтение);
  - комплект `trading/deploy/*` на `6a74405` и рабочее дерево.
- Окружение этого облачного контейнера (раздел 3): `env`, `type -a`, `git config --global/--system --list`, `.git/hooks`, команды README под `env -i` на этом репозитории — только чтение.
- Песочница `/tmp/claude-0/s/914018208470/scratchpad/kit_round8_fix/` (логи `log/`).
- GitHub: обращений не было.
- Инструменты: git 2.43, git-lfs 3.4.1, OpenSSH `/usr/bin/ssh-keygen`, Python 3.11.
