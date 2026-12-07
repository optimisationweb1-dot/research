# Интеграция серверного комплекта: журнал изменений (07.12.2026)

Автор: агент `kit_integrate`. Вход: `trading/results/deploy_review_security.md` (проверка безопасности) и `trading/results/deploy_rehearsal.md` (репетиция установки), `SERVER_PROMPT.md` v3 (не редактировался). Это журнал инженерных правок, не финансовая и не юридическая консультация. Формат: находка → что сделано → чем проверено. Все тесты запускались под пользователем `simtrader` без прав, в отдельном клоне; `/dev/null` до и после — 666.

## 1. Код

| Находка | Что сделано | Тест |
|---|---|---|
| F2 (репетиция): ложная блокировка на именах настроек | `sync_reports.py`: файл, который целиком читается как JSON, даёт только значения-листья (строки и числа), имена настроек не берутся никогда; в построчных файлах слова вида `"name":`, `name:`, `name=3`, `--name=3` не собираются (`is_plain_setting`, `inline_pair`); `os.environ["X"]` без значения по умолчанию — не секрет. Сообщение BLOCKED для совпадений «split by separators / escapes / backwards / rot13» называет исходящий файл и строку и больше не утверждает, что в файле настоящий секрет | `test_sync.py`: класс `SecretFileNames` (5 тестов: JSON вложенный, в массивах, числа 13 и 18 цифр, unicode-escape, BOM, base64/hex/разбивка — всё блокируется; имена — нет), `ReviewFollowUp.test_blocked_message_names_the_outgoing_file_and_line_and_is_honest_about_split_matches` |
| F3: число файлов с секретами не печаталось | Все режимы (`sync`, `--dry-run`, `--no-push`, `--scan-only`) печатают «exact values from N secret file(s) + pattern rules»; при N = 0 — `WARNING` в выводе и строка `**WARNING**` в `status/sync.md` | `ReviewFollowUp.test_every_mode_says_how_many_secret_files_it_knows_and_warns_at_zero` |
| F17: путь клона и имя пользователя в отчётах | `set_path_masks()` + `scrub_text()`: абсолютный путь клона → `<clone>`, домашняя папка → `<home>` во всех исходящих текстах (хвосты логов, `tick_status.json`, статус, CSV.gz, outbox, `sync.md`) | `test_clone_path_and_home_folder_never_travel`, `test_path_masks_respect_path_boundaries` |
| F13: вывод в `head` обрывал отправку | `PipeSafe` для stdout/stderr в `sync_reports.py`; `say()` в `zhao_fetch_history.py` | `test_a_reader_that_goes_away_does_not_stop_the_sync`; ручной запуск `... --dry-run \| head -n 2` — exit 0 |
| Подсказки обновления против правила 10 промпта | `sync_reports.py`: вместо «update by hand: git merge» и «git checkout <branch>» — `--pull --to <commit id>` и `git checkout -B <branch>` (не меняет файлы); пометки `--inbox` «it waits for an update to a commit id from the owner (--pull --to ID)» | `test_update_hints_point_to_pull_to_and_never_to_a_merge_by_hand`; `InboxAndPull` (обновлён 1 assert) |
| F15: монитор не успевал остановиться за 10 с | `config.env`: `TICK_KILL_GRACE_S=30`. `tick.py` берёт значение из `config.env` (проверено); бюджеты: `inbox_agent` 1440 + 30 ≤ 1500 с; `sync_reports` 330 + 180 + 60 < 600 с; у каждой периодической задачи timeout + 30 с < периода | `test_tick.py`: `test_the_shipped_grace_period_is_30_seconds_and_every_time_budget_still_fits`, `test_a_job_that_needs_seconds_to_stop_is_not_killed_within_the_grace_period` (при 1 с — exit −9, при значении из `config.env` — чистый выход) |
| F25: строка cron зависела от `/dev/null` | `install.sh`: `2>&-` вместо `2>/dev/null` | `InstallTest.test_cron_install_refresh_and_uninstall_keep_other_lines` (в строке нет `/dev/null`; при перенесённой папке строка молчит и возвращает ошибку) |
| F27: после остановки вывод выглядел «живым» | `install.sh --uninstall` пишет, что тиков больше не будет и что `--list` ещё ~3 минуты показывает «alive»; текст `tick.py` «(not held: the next scheduler tick starts it again, if the crontab line is installed)» | тот же тест (`no scheduler tick will start them again`) |
| F1 (остаток): тесты под root | `test_tick.py` отказывается запускаться под root (`TEST_TICK_AS_ROOT=1` снимает отказ) | имитация root: exit 2, тесты не стартуют |
| L6 (безопасность): ключ, присланный «биржей» как данные | `zhao_fetch_history.py`: `Scrubber.holds_secret/clean_field/clean_tree` — поле CSV или JSON, содержащее ключ, секрет или passphrase (как есть, в другом регистре, обрезанное до 12+ знаков подряд, URL, base64, hex), пишется пустым; счётчик и строка `**SECURITY**` в `fetch_report.md`, WARNING на экране. Заодно: ключ в другом регистре или задом наперёд в тексте ошибки биржи заменяется на `[REDACTED]` | `test_zhao_fetch.py`: `ReviewFollowUpTest.test_a_key_that_the_exchange_echoes_as_data_is_never_written` (без исправления падает), `test_an_honest_exchange_gives_a_zero_count_and_no_warning`, `test_which_fields_count_as_holding_the_key` |
| L7: файл с ключом читаем другими | Ошибка (exit 2) до чтения файла, с точной командой `chmod 600 <путь>` | `test_an_env_file_that_others_can_read_stops_the_run_with_the_fix`, `SecretTest.test_env_file_rules` (изменён) |
| L7: `ValueError` из `urlsplit` | `GuardViolation("malformed URL")` | `GuardPolicyTest.test_a_url_that_python_cannot_split_is_a_refusal_not_a_crash` |
| F23: разные минимальные версии ccxt | Одна константа `CCXT_MIN = "4.5.64"` в сообщениях и описании; `requirements.txt`: `ccxt>=4.5.64`; сообщение больше не советует `pip install` | `test_one_minimum_ccxt_version_everywhere` |
| F24: 403 виден как NetworkError через 53 с | Отказ туннеля прокси («Tunnel connection failed: 403») и HTTP 403 сразу дают `http403` без повторов, текст «REFUSES this server … no VPN» | `test_a_403_from_a_proxy_tunnel_is_reported_at_once_as_a_refusal` |
| I2: скрипт проверки адресов внутри задачи | Новый `deploy/endpoint_check.py` (только стандартная библиотека, один запрос на хост без ключей и без переходов по redirect, печатает хост и код HTTP или класс ошибки, exit всегда 0) | `deploy/test_endpoint_check.py` (5 тестов, локальный HTTP-сервер); реальный прогон через прокси песочницы: 11 хостов, BingX/Bitunix/OKX/Deribit/Hyperliquid 200, Binance 451, Bybit 403 [замер 07.12.2026] |

Не делалось (с причиной): F9 — уже закрыто исправлением H5 (проверено: задача только на ветке даёт `RUNNABLE_WITHOUT_OWNER: 0`); F12 — скрытый параметр `claude --max-turns`, не код набора, описан в ранбуке; F14 — ручная отправка не пишет в состояние планировщика, правка не мелкая, в ранбуке остаётся `--run sync_reports`; F16, F26 — поведение `live/whales`, не код набора; M9 (фиксация версий с контрольными суммами) — по заданию не делается, описан как остаточный риск в `OWNER_GUIDE.md` и `SECRETS_POLICY.md`.

## 2. Документы

| Находка | Файл | Что сделано |
|---|---|---|
| R1, R2, R3, P9, L8, F4, F5, F2, F3, F12, F13, F15, F17, F25, F27 | `SERVER_RUNBOOK.md` → DRAFT v0.12 | Раздел 0.2: клон только на номере версии от владельца (`git checkout -B <ветка> <id>`, проверка `git rev-parse`, проверка ветки), то же для SSH; обновление набора и рабочего клона — только `--pull --to`, полные имена ссылок; `AUTO_PULL` описан, но не предлагается, готовой строки задачи нет; условия 7–9 уровня 2; исправление `/dev/null` — коммит `a9ff206`; ключ бота не используется; Bitunix — вопрос D10; Remote Control только под пользователем набора; фаза 5 как в промпте; D0 как в разделе 9 промпта, D8 без автообновления, D9, D10 |
| SP1, M9 | `SECRETS_POLICY.md` | Абзацы SP1; раздел 5 «от чего защищает (ошибки) и от чего нет»; слепые зоны проверки по замеру (см. раздел 4) |
| J1 | `jobs.conf` | Только комментарии: «этот файл — код», обновление по номеру версии; `tick.py --check-config` проходит |
| Z1, F5, L8 | `ZHAO_AUDIT.md` → v2 | Вариант C и самодельный скрипт убраны; маска с порогом 16 и вторая маска, сохраняющая пути; без `less`; без `/proc/<pid>/cmdline`, `systemctl show`, `docker inspect` (как требует промпт); имена настроек вместо значений; две папки `zhao/` и `zhao_journal/`; `.venv/bin/python` |
| F4, L7, M10 | `READONLY_KEYS.md` | В чьей домашней папке лежит ключ, `.venv/bin/python`, права 600 обязательны, Bitunix: владелец сам смотрит права ключа и говорит фразу про флаг |
| I1, I2 | `inbox/README.md`, `inbox/001-first-contact.md` | Классы задач, запреты (код из задач, обновление по просьбе задачи, вложения-программы), `server-sync` — недоверенные данные, номер версии только в чате; в задаче 001 — `python3 deploy/endpoint_check.py`, ключ бота не вариант |
| — | `OWNER_GUIDE.md` (92 строки) | Переписан под v3: правило номера версии и почему, первое сообщение, решения D0–D10, что не уходит, как остановить, 5 остаточных рисков, что не проверено |
| — | `live/README.md`, `live/analysis/README.md`, `live/whales/README.md` (разделы установки) | Номер версии, пользователь набора, без ручного `pip` и копирования `.env`, режим live закрыт, Python 3.9+ для двух задач |

## 3. Результаты проверок (под `simtrader`, 07.12.2026)

| Команда | Результат |
|---|---|
| `python3 deploy/test_tick.py` | 60 тестов, OK |
| `python3 deploy/test_sync.py` | 77 тестов, OK (было 66). Найден и устранён случайный сбой старого теста, см. ниже |
| `python3 deploy/test_guard.py` | 51 тест, OK (1 пропуск: тест только для root) |
| `python3 deploy/headless/guard.py --self-test` | 18 allow, 45 deny, 0 failures |
| `python3 deploy/test_journal_audit.py` | 52 теста, OK (1 пропуск) |
| `python3 deploy/test_zhao_fetch.py` | 67 тестов, OK (было 60) |
| `python3 deploy/test_endpoint_check.py` | 5 тестов, OK |
| `python3 deploy/tick.py --check-config` | OK: 11 job(s) |
| `bash -n deploy/install.sh`, `bash -n deploy/inbox_agent.sh` | без ошибок |
| `python3 results/kit_integrate_doccheck.py` | 578 упоминаний флагов, файлов и модулей в 13 документах сверены с `--help`; 0 расхождений (контроль: 5 из 5 подложенных ошибок найдены). Флаги `claude remote-control` сверены отдельно со справкой v2.1.337 |
| Случайный сбой `SecretBlocks.test_non_secret_env_values_do_not_block` | Существовал до правок: имя временной папки от `tempfile.mkdtemp` с цифрами примерно в 6 % запусков [замер: 20 000 имён] выглядит для сканера «случайной строкой», путь песочницы считается возможным секретом. 2 сбоя в 10 полных прогонах. Исправлено в тесте (`plain_tempdir()`, имя только из букв); после этого 30 запусков теста подряд и полный прогон — без сбоев |
| Мини-репетиция в отдельном клоне | Клон по номеру версии, предупреждение при N = 0, `endpoint_check.py`, отправка с `<clone>`, `--pull`, `--pull --to` (более новый коммит не взят), `--inbox` до и после — как в ранбуке |

## 4. Что не удалось проверить и что осталось

- Настоящий сервер, настоящий cron, GitHub (deploy key, HTTPS/SSH-клон), настоящий Telegram, настоящий Claude Code в уровне 2 и Remote Control, настоящая биржа и настоящий ключ — нет данных, как и в репетиции.
- Строка cron с `2>&-` проверена запуском через `/bin/sh` в тесте; на сервере со сломанным `/dev/null` не проверялась (нужен root).
- `install.sh` принимает Python 3.8, а `liq_logger` и `whale_monitor` требуют 3.9 (`asyncio.to_thread`). Код не менялся: добавлены строки в ранбук и README. Проверка версии в `install.sh` — предложение облачной сессии.
- `sync_reports.py --pull --to` печатает `REVIEW FIRST`, но всё равно обновляет: остановка по этому слову возможна только после команды-списка `--pull`. В ранбуке порядок такой; замена для промпта — в ответе агента.
- Слепые зоны проверки секретов [замер 07.12.2026]: ключ, разбитый на части с текстом между ними, base64 дважды, сжатие, пересказ по буквам — проходят; простой разрыв строкой или пробелами, base64, hex, обратный порядок, rot13 — блокируются.
- Секрет, записанный в JSON как имя настройки, проверка теперь не знает (по заданию: имена не собираются).
- Сканер считает возможным секретом путь, в котором есть «случайно выглядящая» папка (16+ знаков, буквы и цифры вперемешку), если такой путь записан в `live/.env` или в перечисленном файле: отчёт с этим путём блокируется. Это поведение не менялось; на сервере с обычными именами папок не проявится.
- `SERVER_PROMPT.md` не редактировался; предложения замен — в ответе агента.

## Источники

- `trading/results/deploy_review_security.md`, `trading/results/deploy_rehearsal.md` (07.12.2026).
- Запуск кода набора в песочнице 07.12.2026 (Python 3.11, git, Claude Code CLI 2.1.337 — только `--help`). Внешние источники не использовались.
