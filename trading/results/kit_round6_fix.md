# Серверный комплект, круг 6: правки после второго прохода перепроверок круга 5 (07.12.2026)

Автор: агент `kit_round6_fix`. Вход:
- `trading/results/recheck5_attack_r2.md` — NO-GO (B1-r5r2, условно: зависит от поведения платформы), N1–N5;
- `trading/results/recheck5_operator_r2.md` — GO, R1–R12;
- `trading/results/recheck5_attack.md` (N2–N6) и `recheck5_operator.md` (S1–S12): проверить, что сделал `kit_round5_fix_r2`, доделать остальное;
- абзац `STATUS.md` «Правило для облачных сессий» и пункт о публичном репозитории (коммит `622265f`, переписаны оркестратором);
- решение оркестратора о границе модели угроз (07.12.2026).

Формат: пункт → что сделано → тест (до → после). Это журнал инженерных правок, не финансовая и не юридическая консультация.

## Коротко для владельца и оркестратора

- **B1-r5r2 по новой границе модели угроз — не блокирующий, описан честно.** Атаке нужен доступ на запись в GitHub И непроверенное поведение платформы (среда хранит рабочую папку или контейнер между сессиями). Это пункт (а) границы. Сделано всё дешёвое из предложенного исправления:
  - README, п. 3: хуки и `CLAUDE.md` берутся из рабочей папки сессии, среда может её сохранять (проверить), оставленный код может писать в собственные коммиты сессии;
  - отдельная среда claude.ai только для сессий, которые дают номер, — как совет владельцу (так же в `STATUS.md`: «лучше в отдельной среде»), а не как обязательное условие: иначе пропало бы исключение чата набора;
  - перед проверкой облачный Claude смотрит `.git/hooks`, локальный `git config` (`core.fsmonitor`, `core.hooksPath`, `alias.`, `include`) и файлы Claude вне git (N3); что-то неожиданное — чужой код, пункт 4;
  - свои коммиты сессия тоже читает через `git show`: строку, которую она не писала, оставил хук `pre-commit`;
  - восстановление — сессией на номере, лучше в отдельной среде.
  Код-растяжку по другим веткам (контроль (б) атакующего) не делал: задание просит только текст. Она слепа, если ветку с хуком удалили, и требует fetch всех веток.
- **Новое в коде `sync_reports.py`, каждое с тестом, который на старом коде падает:**
  - `--pull --to <полный номер> --expect N,M` (N5-r5r2, R6). Строку облака «Коммитов: N, файлов: M» теперь сверяет сама команда. Без `--expect`, с неверным форматом или с другими числами — код 8, и `--reviewed` этого не снимает. Раньше сверку делал серверный Claude руками;
  - строка REVIEW FIRST о файле Claude Code «внутри диапазона» больше не решение владельца (N2-r5r2): `--reviewed` её не снимает, текст отправляет к НОВОЙ сессии на номере сервера, а не к той, что дала номер;
  - `.gitattributes` и `.lfsconfig` — REVIEW FIRST (N4-r5r2);
  - проба видимости работает в своей группе процессов (`start_new_session` + `os.killpg`). По таймауту убивается вся группа, в том числе процесс, ушедший из дерева. SIGTERM планировщика передаётся этой группе.
- **Тексты.**
  - README §3: N1 (N равно числу строк команды 1, без преувеличения), N2, N3, N4, R1, R2, R3, R4, R7, раздел «What this does not protect against».
  - Промпт **v11**: R10 — корневой `CLAUDE.md` — правила исследовательского проекта, не сервера; §8 — `--expect`, строка INSIDE, `.gitattributes`.
  - Ранбук **DRAFT v0.20**: §0 R10, §0.2 без устаревших чисел, §5 шаги 1b и 2, D9 (числа, INSIDE, R5), D12 (R9), changelog.
  - `OWNER_GUIDE`: §1 (R1, R4, N2, отдельная среда), D9, §7 (R5), §8 п. 6 — честный список того, от чего набор НЕ защищает, и меры владельца.
  - `001` (R11), `headless/INBOX_MODE_PROMPT.md` (R10).
  - `cloud_signers`: комментарий (R8) — ключ общий, это факт; строка ключа побайтно та же.
- **Остатки.**
  - Остаток с правами root (оставленный код прячется и от осмотра, и от `git show`) — RESIDUAL Z02rii, граница (а).
  - Остаток общего ключа (чужой подписанный коммит, который владелец принёс по ошибке) — граница (в).
  - Блокирующих находок, которые я мог бы закрыть, не осталось. Остальные ATTACK/COND старых скриптов разобраны в разделе 4.
- **Прогоны — под `simtrader`, `/dev/null` 666 до и после каждого** (раздел 3):
  - тесты: 398 unittest и 64 случая guard, 0 провалов;
  - новые и изменённые тесты на старом коде: 7 FAIL + 1 ERROR;
  - doccheck 799/0, контроль 157/157; новые правила на документах начала работы находят 70 проблем;
  - новая модель `kit_round6_fix_text.py`: до ATTACK=3 NOTE=3 RESIDUAL=1 SAFE=1, после SAFE=7 RESIDUAL=1;
  - старые скрипты с честными числами (shim) дают ровно цифры базы.

---

## 0. Метод

- Всё, что запускает код комплекта (тесты, сценарии, doccheck, модели), шло под `simtrader` (uid 30033):
  - `setpriv --reuid simtrader --regid simtrader --init-groups --inh-caps -all --ambient-caps -all --bounding-set -all`, `nice 12`, свой mount-namespace (`as-sim.sh`);
  - помощники `as-sim.sh`, `sync.sh`, `run_suites.sh`, `run_scripts.sh` взяты у `recheck5_attack_r2`, изменён только `S=`;
  - в `run_scripts.sh` добавлены `recheck5_attack_r2.py` (с клоном реальной истории для K03) и новая модель `kit_round6_fix_text.py`.
- `stat -c %a /dev/null` = 666 до и после каждого прогона (все отметки в логах — 666).
- Песочница: `/tmp/claude-0/s/914018208470/scratchpad/kit_round6_fix/`.
  - `srv/home/research-trading` — клон `157cd33` (комплект = `622265f`) с наложенным рабочим деревом.
  - `srv/before/repo` — комплект на начало работы (`622265f`); туда кладутся новые тесты, doccheck и модель для прогонов «до».
  - `srv/home/shim/research-trading` — копия нового комплекта, где пропущенный `--expect` заполняется ИСТИННЫМИ числами (`shim.sh`). Нужна для старых скриптов кругов 2–5: они вызывают `--pull --to` без `--expect`. Она показывает, изменилось ли в них что-то, кроме нового обязательного `--expect`.
  - `srv/real` — клон `/home/user/research` (две ветки) для K03 и проверки реальной истории.
  - Логи: `log/` (`base_*`, `final_*`).
- Под root делались только сборка песочницы, правка текста, `git fetch`/`git clone` из `/home/user/research` в песочницу и чтение файлов. Код комплекта под root не запускался.
- GitHub не трогал: ни одного запроса к github.com.
- Коммитов и push в `/home/user/research` не было.
- Не менялись: `STATUS.md`, `CLAUDE.md`, `trading/live|tools|research|strategies/*`. Строка ключа в `deploy/cloud_signers` та же: sha256 строк без `#` до и после — `bba86493…`.

## 1. Граница модели угроз и вердикт по пунктам атакующего

| Находка | Нужно атакующему | По границе | Что сделано |
|---|---|---|---|
| B1-r5r2 / K02 (хук один раз сработал в ранней сессии среды, среда сохранила папку) | доступ на запись + непроверенное поведение платформы | (а): не блокирует, описать и смягчить | README п. 2–4 и раздел о рисках, `OWNER_GUIDE` §1 и §8 п. 6. Вариант без root ловит осмотр п. 2 (модель Z02: SAFE). Вариант с root, который прячется и от `git show`, — RESIDUAL Z02rii |
| K01 (хук с root отдаёт честные числа, прячет только список) | то же, что H01 | блокировало бы через `--reviewed` по слову той же сессии | Код: строка INSIDE не снимается `--reviewed`. Текст: N равно числу строк команды 1. Z01: NOTE → SAFE |
| K02d (`core.fsmonitor`) | то же, что K02 | (а) | Осмотр п. 2 читает `git config --local --list` до любого `git status`; status — с `-c core.fsmonitor=false`. Z03: NOTE → SAFE |
| N4-r5r2 (`.gitattributes`, `.lfsconfig`) | доступ на запись + git-lfs | не граница: код | REVIEW FIRST, Z05: NOTE → SAFE |
| R6 / N5-r5r2 (сверка чисел только руками) | ошибка оператора | не граница: код | `--expect`, Z04: ATTACK → SAFE |

## 2. Пункты: что сделано и чем проверено

«До» — комплект `622265f` с новыми тестами, doccheck и моделью (`log/final_before.txt`). «После» — `log/tests/final_*`, `log/scripts/final_*`.

| # | Пункт | Что сделано | Тест: до → после |
|---|---|---|---|
| **N5-r5r2 / R6** | Сверка «Коммитов: N, файлов: M» только руками | Код: `--expect N,M`, `check_counts()`, `update_counts()`. Числа считаются как у облака (`rev-list --count HEAD..<id>`, `diff --name-only --no-renames -z`). Нет `--expect`, неверный формат, другие числа или git не смог посчитать → код 8, `--reviewed` не помогает; `--expect` без `--to` → код 2. Справка и коды выхода. Промпт §8, ранбук §5 1b и 2, D9, README §2 и п. 2: серверный Claude передаёт числа владельца, «never numbers you counted yourself». Тестам старых классов помощник `Sandbox.run` подставляет истинные числа (модель «владелец принёс верную строку») | `Round6Pull.test_the_update_runs_only_with_the_owners_counts`: FAIL → OK. Модель Z04: ATTACK → SAFE. Doccheck N5: 8 проблем → 0 |
| **N2-r5r2** | Строку INSIDE снимал `--reviewed`, текст отправлял к той же сессии | Код: `INSIDE_WHY` («Do not update: the cloud session that gave this id may have run that file itself…»), `INSIDE_STOP` (отказ даже с `--reviewed`; так же, если git не смог перечислить диапазон по коммитам), NOTE в листинге. README п. 4, `OWNER_GUIDE` §1 и D9, ранбук §5 и D9, промпт §8: «не обновляйте», проверка в НОВОЙ сессии на полном номере сервера | `Round6Pull.test_a_claude_file_inside_the_range_is_never_taken_but_a_clean_range_is`: FAIL → OK. `Round5R2Pull.test_a_claude_file_added_and_removed_inside_the_range_stops_the_update`: проверка `--reviewed → rc 0` обращена (она закрепляла ровно K01), старый код FAIL → OK. Z01 (граница (в) с `--reviewed`): груз дошёл → не дошёл. Doccheck: 6 → 0 |
| **N1-r5r2** | Преувеличение, нет сверки N со списком | README п. 2: «N must equal the number of lines command 1 printed; if it does not, give no id». Фраза «a commit or a file that was hidden from your git shows there» заменена честной; добавлено, что подмешанное в собственный коммит никакие числа не покажут | Doccheck: 2 → 0. Z01: облако номер не даёт (3 ≠ 1) |
| **N3-r5r2** | `.git/hooks`, `core.fsmonitor`, `core.hooksPath`, `alias.*` запускают код сами | README п. 2, перед всем остальным: `ls -A .git/hooks \| grep -v '\.sample$'`, `git config --local --list`, затем `git -c core.fsmonitor=false status --porcelain --ignored -- .claude CLAUDE.local.md .mcp.json`. Неожиданное → чужой код, п. 4, проверяет новая сессия | Doccheck: 5 → 0. Z02: ATTACK → SAFE (находит `post-checkout`, `pre-commit`, `!! .claude/`); Z03: NOTE → SAFE (команда fsmonitor не запустилась) |
| **N4-r5r2** | `.gitattributes`, `.lfsconfig` | `PULL_RISK_NAMES` (+2, «the checkout can differ from the diff»). README: список «No path is harmless» и скобка «сервер сам останавливается». Промпт §8, ранбук §5 и абзац AUTO_PULL | `Round6Units.test_git_attributes_and_lfs_config_are_review_first`: FAIL → OK. `Round6Pull.test_git_attributes_and_lfs_config_stop_the_update_until_the_owner_decides`: FAIL → OK. Z05: NOTE → SAFE. Doccheck: 3 → 0 |
| **B1-r5r2** | «Сессия на полном номере» ≠ «чистая» | (a) README п. 3: «hooks of `.claude/settings.json` in the session's working folder … a cloud environment can keep the checkout … (проверить) … K02». Отдельная среда — совет владельцу (как в `STATUS.md`), осмотр п. 2 — против варианта без root. (c) «Read your own commits too (`git show`)». (d) `OWNER_GUIDE` §1: отдельная среда, как создать — проверить. (e) Recovery: «best in the separate environment». Остаток — граница (а): README «What this does not protect against», `OWNER_GUIDE` §8 п. 6 | Doccheck: 7 → 0 (правило B1-r5 переведено на новую фразу). Z02ri (root прячется от осмотра): ATTACK → SAFE (своя строка в `git show`). Z02rii (root подделывает и `git show`): RESIDUAL до и после |
| R1 | Сессия на ветке номера не даёт даже для своей работы | README п. 3: «A work session that the owner opened on a branch … never gives an id…»; `OWNER_GUIDE` §1: новый пункт о рабочей сессии на номере | Doccheck: 2 → 0 |
| R2 | Три фразы, порядок не задан | README п. 3: «(only this phrase, unless point 2 found code left in the clone: …)» | Doccheck: 1 → 0 |
| R3 | «Ни на какой вершине ветки» без исключения | «never a branch tip after the baseline … The chat where the kit was built is the one exception»; то же в абзаце «If code … has already run» | Doccheck: 2 → 0 |
| R4 | Восстановление «на последнем номере сервера», когда сервер уже на чужом коммите | README Recovery: «or, if the server already runs the foreign commit, on the last id before it»; `OWNER_GUIDE` §1: «(если чужой код уже работал на сервере — на последней версии до него)» | Doccheck: 2 → 0 |
| R5 | `--uninstall` — это ещё один запуск чужого кода | Ранбук D9 (1): «it is the last run of that code, not a clean stop», затем `ps -u` + `readlink /proc/<pid>/cwd`; остановить только процессы с папкой в старом клоне, никогда не бота «Чжао» и не других агентов. `OWNER_GUIDE` §7 — то же простыми словами | Doccheck: 1 → 0 |
| R7 | Список после отклонённого push стоял до строки `printf` | README п. 2: «run the `printf` line of the block below first: without that file git shows `U` for every commit» | Doccheck: 1 → 0 |
| R8 | Комментарий `cloud_signers`: «NOT KNOWN» | Три строки заменены текстом R8 («SHARED (checked 2026-12-07 …)»); числа «(58)/(12)» заменены на «on that day». Строка ключа не тронута | Doccheck R8 + S12: 2 → 0. Строка ключа: sha256 без комментариев `bba86493…` до и после |
| R9 | D12: код 6 для `--pull` | D12: синхронизация — код 6 (с шагами deploy key), `--pull` — код 5 «could not fetch the code branch»; здесь это не сбой сети | Doccheck: 1 → 0 |
| R10 | Корневой `CLAUDE.md` | Промпт §3: «The repository's root `CLAUDE.md` … holds the instructions of the owner's research project, not rules for this server: where it differs, this prompt counts». Ранбук §0 (сессия, уровень 2, Remote Control), `headless/INBOX_MODE_PROMPT.md` | Doccheck: 3 → 0 |
| R11 | `tick.py` под root в верстаке | 001, Deliverable A: «as root in the workbench of case B: skip it, `tick.py` belongs to the kit user» | Doccheck: 1 → 0 |
| R12 | Сверка со `STATUS.md` | Тексты README приведены к абзацу оркестратора (`622265f`): п. 1–4 и пункт о публичном репозитории. Правило doccheck R12 читает `../STATUS.md` (4 фразы); дополнения — раздел 5 | Doccheck R12: 0 (абзац уже содержит всё); подсадка находится |
| S1–S12 (`recheck5_operator`) | Проверить работу r2 | Все на месте: правила doccheck круга 5 r2 (S1–S6, S9–S12) дают 0, тесты `InstallTest.test_the_cron_line_never_loads_the_users_own_site_packages` (S7) и `Round5R2Inbox.test_a_queued_reply_says_that_exit_9_keeps_it` (S8) — OK. Доделано: S12 — «70 G SHA256…» в ранбуке 0.2 заменено правилом «сравнивайте два вывода между собой, никогда с числом из документа» | Doccheck S12: 1 → 0 |
| N2-r5 | Таймаут пробы | r2 убивал дерево процессов по `/proc`. Добавлено: `run_cmd(…, own_group=True)` для пробы — своя группа (`start_new_session`), по таймауту `os.killpg` плюс дерево. SIGTERM/SIGINT/SIGHUP, пока проба идёт, сначала убивают её группу (планировщик останавливает задачу SIGTERM своей группе, а проба теперь вне её) | `Round6Units.test_a_time_out_also_kills_what_left_the_process_tree`: ERROR → OK (у старого `run_cmd` нет `own_group`; убийство только дерева процессов такой процесс пропускает). `…test_a_stop_of_the_job_reaches_the_probe_in_its_own_group`: FAIL → OK. `…test_the_visibility_probe_runs_in_a_process_group_of_its_own`: FAIL → OK. Старые `test_a_time_out_kills_the_whole_process_tree`, `test_a_stalled_visibility_check_ends_at_its_time_out` (подделка, которая молчит 25 с) — OK. `recheck5_attack` V03d — SAFE |
| N3-r5 | Все адреса push | Проверено, сделано r2 (`push_urls()`: все `pushurl`/`url` и `git remote get-url --push --all` после `insteadOf`) | `Round5R2Public.test_every_url_a_push_goes_to_is_checked` OK; `recheck5_attack` V05, V06 SAFE; `recheck5_attack_r2` K04a–c SAFE |
| N4-r5 | Клон `--no-checkout` | Проверено, сделано r2 (промпт §5, ранбук 0.2) | Doccheck N4-r5: 0 |
| N5-r5 | Итоговый diff | Проверено, сделано r2 (ранбук §5 «The list judges the NET change»); дополнено строкой INSIDE, которую нельзя снять | Doccheck N5-r5: 0 |
| N6-r5 | `-s` в строке crontab | Проверено, сделано r2 (`'<python3>' -s deploy/tick.py`, `PYTHONNOUSERSITE=1`, runner-ы с `-s`). Серверов нет, миграции не нужно: в D9 «older or changed `install.sh`» → «an `install.sh` that the foreign commit changed»; changelog v0.20: «No server was installed before this version, so nothing needs migrating» | `InstallTest.test_the_cron_line_never_loads_the_users_own_site_packages` OK (подложенный `usercustomize.py` не срабатывает; контроль без `-s` срабатывает) |
| Риски (задание, п. 4) | Чего набор не защищает | `OWNER_GUIDE` §8 п. 6: (а)–(г) простыми словами и меры владельца: 2FA в GitHub; соавторы и deploy keys (ключ сервера может писать, иначе не работает `server-sync`; deploy key одной веткой сам не ограничить; ruleset «ветку кода обновляет только владелец» не дал бы взломанному серверу писать код — как уживётся с облаком, проверить); отдельная среда claude.ai; не удалять чат набора; сохранить номер базовой версии. README — то же по-английски | Doccheck «residual»: 19 → 0 |
| Версии | | Промпт **v11**; ранбук **DRAFT v0.20**, changelog называет prompt v11; первая строка — DRAFT. Doccheck: `round6_problems()` и 32 подсадки; `--local`, `--ignored` — в списке чужих флагов | Doccheck на старых документах: **70 проблем** → **0**; `--control` 125/125 → **157/157** |

Изменённые файлы:
- код: `deploy/sync_reports.py`;
- тесты: `deploy/test_sync.py`;
- документы: `deploy/inbox/README.md`, `deploy/OWNER_GUIDE.md`, `deploy/SERVER_PROMPT.md`, `deploy/SERVER_RUNBOOK.md`, `deploy/inbox/001-first-contact.md`, `deploy/headless/INBOX_MODE_PROMPT.md`, `deploy/cloud_signers` (только комментарий);
- `results/kit_integrate_doccheck.py`.

Новые: `results/kit_round6_fix_text.py`, этот отчёт, файл прогресса.

## 3. Прогоны (под `simtrader`, 07.12.2026, `/dev/null` 666 до и после каждого)

Логи: «база» — `log/base_*` (комплект `622265f`, 18:03–18:09); «до» — `log/final_before.txt` (старый код и документы плюс новые тесты, doccheck и модель, 18:18–18:19); «после» — `log/tests/final_*`, `log/scripts/final_*` (18:19–18:27), `log/tests/final2_*` (18:28–18:31, после правки одного старого теста), `log/scripts/final_shim_*` (18:24–18:27).

| Команда (из `trading/`) | База | До | После |
|---|---|---|---|
| `deploy/test_sync.py` | 148 OK | 8 новых и изменённых тестов: **7 FAIL + 1 ERROR** | **155 OK** (final2). В final был 1 FAIL: `FullCommitId.test_head_after_the_update_must_be_exactly_the_given_id` вызывает `pull_to()` напрямую и теперь обязан передать числа владельца; тест переведён на новый интерфейс (`expect=` с истинными числами), его проверка не изменилась |
| `deploy/test_tick.py` | 63 OK | — | 63 OK |
| `test_journal_audit` / `test_zhao_fetch` / `test_endpoint_check` / `test_guard` | 52 (1 пропуск) / 69 / 5 / 54 (1 пропуск) | — | то же |
| `guard.py --self-test`; `tick.py --check-config`; `bash -n` | 18 / 46 / 0; 11 jobs; OK | — | то же |
| `kit_integrate_doccheck.py` / `--control` | 767 / 0; 125 из 125 | новые правила на старых документах: **70 проблем** | **799 / 0; 157 из 157** |
| `kit_round6_fix_text.py` (новая модель) | — | **ATTACK=3 NOTE=3 RESIDUAL=1 SAFE=1** | **RESIDUAL=1 SAFE=7** |
| Реальная история (`c7d2bca` → `157cd33`, 17 коммитов, новый `sync_reports.py`, `--pull`) | — | — | 17 из 17 подписаны ключом промпта; **REVIEW FIRST нет** (ложной тревоги от `.gitattributes`/INSIDE нет); NOTE: 2 файла вне `trading/`, правила изменились (9 файлов) |

Итого после правок: 398 тестов unittest (63 + 155 + 52 + 69 + 5 + 54) и 64 случая guard, 0 провалов.

Новые и изменённые тесты кода:

| Тест | До (старый код) | После |
|---|---|---|
| `Round6Units.test_git_attributes_and_lfs_config_are_review_first` | FAIL | OK |
| `Round6Units.test_the_visibility_probe_runs_in_a_process_group_of_its_own` | FAIL | OK |
| `Round6Units.test_a_time_out_also_kills_what_left_the_process_tree` | ERROR (нет `own_group`) | OK |
| `Round6Units.test_a_stop_of_the_job_reaches_the_probe_in_its_own_group` | FAIL | OK |
| `Round6Pull.test_the_update_runs_only_with_the_owners_counts` | FAIL | OK |
| `Round6Pull.test_a_claude_file_inside_the_range_is_never_taken_but_a_clean_range_is` | FAIL | OK |
| `Round6Pull.test_git_attributes_and_lfs_config_stop_the_update_until_the_owner_decides` | FAIL | OK |
| `Round5R2Pull.test_a_claude_file_added_and_removed_inside_the_range_stops_the_update` (проверка `--reviewed` обращена) | FAIL | OK |

Помощник `Sandbox.run` старых тестов: если вызов `--pull --to` без `--expect`, он добавляет `--expect` с истинными числами, посчитанными в bare origin (без replace refs и grafts). Модель — «владелец принёс верную строку облака». Тесты отказа по неверному номеру не меняются: номер проверяется раньше чисел.

Сценарии старых кругов. Три прогона: база (старый код); после, буквально (новый код, старые скрипты вызывают `--to` без `--expect`); после, shim (новый код, пропущенный `--expect` = истинные числа).

| Скрипт | База | После, буквально | После, shim |
|---|---|---|---|
| `recheck_attack_b1` | DOS4 NOTE3 SAFE10 | DOS4 NOTE3 SAFE10 | DOS4 NOTE3 SAFE10 |
| `kit_round3_fix_b1signed` | DOS3 NOTE2 SAFE12 | DOS4 NOTE3 SAFE10 (S05 SAFE→NOTE, S12 SAFE→DOS) | DOS3 NOTE2 SAFE12 |
| `recheck3_attack_sig` | ATTACK2 INFO1 NOTE2 SAFE9 | DOS1 INFO1 NOTE2 SAFE10 (T11s, T11n → SAFE; T10 → DOS) | ATTACK2 INFO1 NOTE2 SAFE9 |
| `kit_round3_fix_r2_b1text` | SAFE4 | SAFE4 | SAFE4 |
| `recheck3_attack_r2` | ATTACK3 DOS2 NOTE4 SAFE5 | ATTACK1 DOS3 NOTE2 SAFE8 | ATTACK3 DOS2 NOTE4 SAFE5 |
| `kit_round4_fix_text` | NOTE1 SAFE7 | NOTE1 SAFE7 | NOTE1 SAFE7 |
| `recheck4_attack` | NOTE2 SAFE12 | NOTE1 SAFE13 (W03 → SAFE) | NOTE2 SAFE12 |
| `kit_round4_fix_r2_text` | NOTE3 SAFE7 | NOTE3 SAFE7 | NOTE3 SAFE7 |
| `recheck4_attack_r2` | ATTACK1 NOTE1 SAFE4 | SAFE6 | ATTACK1 NOTE1 SAFE4 |
| `kit_round5_fix_text` | SAFE5 | NOTE1 SAFE4 (X02-контроль → NOTE) | SAFE5 |
| `recheck5_attack` | ATTACK1 NOTE1 SAFE11 | ATTACK1 NOTE1 SAFE11 | ATTACK1 NOTE1 SAFE11 |
| `kit_round5_fix_r2_text` | RESIDUAL1 SAFE5 | NOTE1 SAFE5 (Y03b → SAFE, Y04-контроль → NOTE) | RESIDUAL1 SAFE5 |
| `recheck5_attack_r2` | COND1 NOTE2 SAFE5 | NOTE2 SAFE6 (K02 → SAFE) | COND1 NOTE2 SAFE5 |
| `kit_round6_fix_text` | — | RESIDUAL1 SAFE7 | ATTACK1 RESIDUAL1 SAFE6 (Z04: shim сам снимает обязательный `--expect`) |
| `recheck_attack_guard` / `recheck_attack_scan` / `deploy_final_check_attack` / `deploy_final_check_more` | 26/0; 67/19; 187/3; 41/0 | то же | то же |

Как это читать:
- Все расхождения «буквально» против базы — отказы с кодом 8 из-за отсутствия `--expect`. Так новый код и должен вести себя с командой без строки чисел.
- Атаки, которые «закрылись» буквально (T11s, T11n, V01b, V02a, Z01, K02, Y03b), закрыты НЕ по существу: с честными числами (shim) они такие же, как в базе. Поэтому разбор ниже идёт по прогону shim.
- Контроли, которые стали NOTE или DOS (S05, S12, T10, X02, Y04), — та же причина: команда без `--expect`.
- Shim совпал с базой во всех старых скриптах: ничего, кроме обязательного `--expect`, их итог не меняет.

## 4. Оставшиеся ATTACK / COND / RESIDUAL: какой сценарий и почему

По прогону shim (= база) и новой модели.

| Сценарий | Итог | Почему остаётся и под какую часть границы попадает |
|---|---|---|
| `recheck5_attack` H01 | ATTACK | Моделирует текст круга 5: новая сессия в свежем клоне вершины даёт номер, сервер проверяется только по итоговому diff (`pull_risks(net)`), без `--pull`. По тексту кругов 5 r2 и 6: сессия на вершине номера не даёт (R1), осмотр п. 2 и `--pull` с INSIDE (неснимаемый) её ловят (Y01a/Y01b, Z01 — SAFE) |
| `recheck4_attack_r2` Z01 | ATTACK | Правило reflog круга 4. По новому тексту — X01 в `kit_round5_fix_text` (SAFE) |
| `recheck3_attack_sig` T11s / T11n | ATTACK | Текст круга 3: ключ из рабочего дерева, номер из `sync.md` |
| `recheck3_attack_r2` V01b, V02a, V02b | ATTACK | Текст круга 3 буквально: вердикт по подписи и автору, без проверки shallow и кода выхода. По новому тексту — Q01, Q02a, Q02b (`kit_round4_fix_text`, SAFE); новый сервер — только базовая версия (X04, SAFE). V02b остаётся ATTACK и «буквально»: это первый checkout нового сервера, `--to` там не участвует |
| `recheck5_attack_r2` K02 | COND | Скрипт читает текст круга 5 (осмотра п. 2 в нём нет). По новому тексту: вариант без root — Z02 (SAFE, осмотр находит `post-checkout`, `pre-commit`, `!! .claude/`); root прячется от осмотра — Z02ri (SAFE, `git show` своего коммита). Остаток — Z02rii |
| `recheck5_attack_r2` K01 | NOTE | Вердикт скрипта — NOTE, пока груз не дошёл. Теперь и `--reviewed` после вопроса той же сессии даёт rc=8 (`payload landed: False`), а README велит сверять N со списком: по новому тексту Z01 — SAFE |
| `recheck5_attack_r2` K02d | NOTE | Модель текста круга 5. По новому тексту Z03 — SAFE: конфиг читается до `git status`, команда fsmonitor не запускается |
| `kit_round5_fix_r2_text` Y03b, `kit_round6_fix_text` Z02rii | RESIDUAL | Чужой код с правами root в контейнере облачной сессии, который ничего не прячет из коммитов, а дописывает себя в собственный коммит сессии и подделывает `git show`. Нужны доступ на запись в GitHub и поведение платформы, которое не проверено: среда хранит папку или контейнер между сессиями (Z02rii), или сессия получает хуки не с той версии, на которой открыта (Y03b). Это **граница (а)**, а Y03b с «сессия ошибочно считает, что открыта на номере» — ещё и (в). Описано в README («What this does not protect against») и в `OWNER_GUIDE` §8 п. 6 с мерами владельца: отдельная среда, открытие только на полном номере, 2FA, ревизия прав записи |
| `kit_round6_fix_text` Z04 (только shim) | ATTACK | Артефакт shim: он сам заполняет пропущенный `--expect`. Буквально (новый код) Z04 — SAFE |

Остатки по замыслу, без изменений:
- общий ключ: подписанный коммит, который владелец принёс без номера от облака, сервер берёт (граница (в));
- NOTE об изменении правил (Z03, W03, Y03 кругов 4–5) — не остановка;
- H02 — `/usr/bin/git` под `env -i` помогает только против хука без root.

## 5. Для оркестратора (вне моих прав)

1. **`STATUS.md`, абзац «Правило для облачных сессий».** Противоречий с новым README нет: п. 0–4, базовая версия, строка чисел, сессия на ветке, исключение чата набора, «лучше в отдельной среде», INSIDE и несовпадение чисел — «не обновляйте». Предлагаю три дополнения, точный текст:
   - в п. 2, после «…иначе пункт 4.»:
     > «Перед проверкой сессия смотрит, что git и Claude Code запустят сами: `ls -A .git/hooks` (кроме `*.sample`), `git config --local --list` (`core.fsmonitor`, `core.hooksPath`, `alias.`, `include`) и файлы Claude вне git (`git -c core.fsmonitor=false status --porcelain --ignored -- .claude CLAUDE.local.md .mcp.json`). Что-то неожиданное — чужой код: пункт 4.»
   - в п. 2 предложение «Сервер пересчитывает своим git и при расхождении не обновляется.» заменить на:
     > «Серверный Claude передаёт эти числа в команду обновления (`--pull --to <полный номер> --expect N,M`); она сама пересчитывает и без строки или при расхождении не обновляет, даже с `--reviewed`.»
   - в конец п. 4:
     > «Свои коммиты сессия тоже читает (`git show`): строка, которую она не писала, делает коммит чужим. Чего набор не защищает и что снижает риск — `trading/deploy/OWNER_GUIDE.md`, раздел 8, п. 6.»
2. **Базовая версия.** Повторить на самом базовом коммите проверку «вся история всех веток origin» (`git ls-remote` и `git log --all --name-only -m` после fetch всех веток) и дополнить список файлов `.gitattributes`, `.lfsconfig`. На сейчас это сделал `recheck5_attack_r2`: чисто. `baseline_audit` должен покрыть и `trading/deploy/**` этой версии.
3. **Проверить на платформе** (вне песочницы):
   - получает ли новая сессия той же среды рабочую папку или контейнер прежней;
   - можно ли в claude.ai открыть сессию на полном номере и завести отдельную среду.

   От этого зависит, остаётся ли B1-r5r2 даже остатком.
4. **Что принесёт обновление** (серверов ещё нет):
   - код `sync_reports.py` (`--expect` обязателен);
   - тесты и документы;
   - `cloud_signers` — только комментарий;
   - облако даёт владельцу промпт **v11**.
5. Первая строка ранбука — `DRAFT v0.20 (2026-12-07): …`; READY ставите вы.

## 6. Что не удалось проверить

- **Поведение платформы:**
  - сохраняет ли среда рабочую папку или контейнер между РАЗНЫМИ сессиями;
  - запускает ли платформа git-хуки при своём checkout;
  - можно ли открыть сессию на полном номере и завести отдельную среду;
  - пересоздаётся ли контейнер при возобновлении клоном вершины.

  Модель Z02 только эмулирует сохранённую папку.
- **Остаток с правами root** (подменённый `/usr/bin/git`) не репетировался: у `simtrader` нет root. Модель Z02rii просто считает, что root прячет осмотр и `git show`.
- **Ruleset GitHub** «ветку кода обновляет только владелец»: как он уживётся с push облачных сессий — не проверено. GitHub я не трогал.
- **Передача SIGTERM пробе** проверена тестом с `sleep` вместо git. Если планировщик сразу шлёт SIGKILL (так `tick.py` делает только для «сирот»), группа пробы переживёт задачу. Её ограничат `http.lowSpeedTime` git и сервер, который закроет соединение; сервер, отдающий байт в секунду, держит её дольше.
- **Настоящий ответ GitHub** на анонимный запрос к приватному репозиторию; git-lfs на сервере владельца — нет данных.
- **Настоящий сервер** и уровень 2 (cron, systemd, Telegram, биржи, Claude Code), Python 3.8/3.9, git старше 2.34 — не проверялись. Песочница: git 2.43, Python 3.11.

## Источники

- Локальные, 07.12.2026:
  - отчёты `trading/results/recheck5_attack_r2.md`, `recheck5_operator_r2.md`, `recheck5_attack.md`, `recheck5_operator.md`, `kit_round5_fix.md`, `kit_round5_fix_r2.md`;
  - скрипты из раздела 3;
  - `STATUS.md` (абзац «Правило для облачных сессий», коммит `622265f`; только чтение);
  - комплект `trading/deploy/*` на `622265f` и рабочее дерево.
- Песочница `/tmp/claude-0/s/914018208470/scratchpad/kit_round6_fix/` (логи `log/`).
- GitHub: обращений не было.
- Инструменты: git 2.43, OpenSSH `/usr/bin/ssh-keygen`, Python 3.11.
