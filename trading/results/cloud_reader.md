# cloud_reader: безопасное чтение отчётов сервера из облачной сессии

Дата: 2026-12-07. Ключ: `cloud_reader`. Статус: готово, 36 тестов проходят.

## Итог

`trading/tools/server_reports.py` читает ветку `server-sync` из облачной сессии. Эту ветку пишет
`trading/deploy/sync_reports.py` на сервере.

Как инструмент обращается с веткой:
- никогда её не checkout'ит, не merge'ит, ничего из неё не запускает и не импортирует;
- каждый байт считает недоверенными данными;
- работает на стандартной библиотеке, git вызывает через subprocess;
- внутренний белый список git-подкоманд: `rev-parse`, `rev-list`, `cat-file`, `ls-tree`, `diff-tree`, `merge-base`, `for-each-ref`, `symbolic-ref`, `ls-remote` и одна фиксированная команда `fetch`;
- состояние хранит в `.git/cloud_reader/`, ничего не коммитится.

Файлы:
- `trading/tools/server_reports.py` — инструмент (3022 строки; из них 118 — список слов BIP39);
- `trading/tools/test_server_reports.py` — 36 тестов;
- `trading/tools/README.md` — три команды и значения предупреждений (RU);
- `trading/results/cloud_reader_tests.txt` — вывод последнего прогона тестов;
- `trading/results/cloud_reader_progress.md` — журнал шагов.

## Точный CLI (из корня репозитория)

```
python3 trading/tools/server_reports.py fetch
python3 trading/tools/server_reports.py status [--fetch] [--peek | --since COMMIT | --again] [--deep] [--status-lines N]
python3 trading/tools/server_reports.py digest [--fetch] [--peek | --since COMMIT | --again] [--deep]
python3 trading/tools/server_reports.py show [PATH] [--rev COMMIT] [--max-lines N] [--redacted] [--allow-ext .EXT]
python3 trading/tools/server_reports.py export [DIR] [--keep N] [--allow-ext .EXT]
python3 trading/tools/server_reports.py zhao [DIR] [--both] [-- OPTIONS of journal_audit.py]
python3 trading/tools/server_reports.py ack
общие опции: --json  --exit-zero  --repo DIR
```

Как пользоваться при плановой проверке облачной сессии:
1. `digest --fetch`. Код выхода сразу говорит, что случилось; с `--json --exit-zero` код приходит в поле `exit_code`.
2. Подробности: `status --again`.
3. Чтение одного отчёта: `show PATH`.

Подробнее о командах:
- **fetch** — только `git fetch --no-tags --no-recurse-submodules --no-write-fetch-head origin +refs/heads/server-sync:refs/remotes/origin/server-sync` с `fetch.fsckObjects=true`. Перед этим `ls-remote` проверяет, есть ли ветка и нет ли «теневых» ref. Если ветки нет, печатается «no reports yet» и exit 0.
- **status** показывает всё, что нового с прошлого просмотра:
  - новые коммиты;
  - изменённые файлы по папкам;
  - начало `status/latest.md` (как цитата);
  - таблицу планировщика из `tick_status.json` (FAILING / NEVER RAN / NOT RUN / OVERDUE; `inbox_agent` выключен по замыслу);
  - последнюю `status/sync.md` (версия кода на сервере и есть ли она в истории HEAD, root, «слепой» сканер);
  - inbox: задачи `trading/deploy/inbox/NNN-*.md` рабочего дерева против `server_reports/inbox/*-reply.md` — ответ, статус, число вопросов облаку и владельцу, «NOT PUSHED», ответ без задачи;
  - возраст новейшего отчёта и строку `SERVER SILENT`, если он старше 26 ч.
- **digest** — сводка на русском, не больше 60 строк, в четырёх разделах:
  - что сообщил сервер;
  - что сломано;
  - что делать облачной сессии;
  - что решить владельцу.

  JSON сохраняется в `.git/cloud_reader/digest.json`. В дайджест попадают только числа, проверенные токены и очищенные имена файлов, без свободного текста отчётов.
- **show / export**:
  - строки выводятся с префиксом `"  | "`;
  - escape-последовательности показываются как `[ESC]`, управляющие символы как `[0xNN]`, невидимые символы удаляются;
  - экспорт идёт только вне репозитория (по умолчанию `/tmp/claude-0/s/914018208470/scratchpad/server_reports/<commit>/`), файлы с правами 0600;
  - рядом кладутся `MANIFEST.json` (что отклонено и почему, sha256 скопированного) и `UNTRUSTED_DATA.txt`.
- **zhao** работает, если есть `server_reports/zhao/fills.csv` или `trades.csv` (или `.csv.gz`):
  - копирует их в scratch и запускает `python3 -I trading/deploy/journal_audit.py` на копии с `--out-dir` в scratch;
  - печатает `REPORT WRITTEN TO <путь>/journal_audit.md`, метку (COSTS-KILLED / NO-EDGE / ...) и итоговые числа;
  - опции, которые выбирают другие файлы (`--out-*`, `--export-dir`, `--funding`, `--equity`, `--cashflows`, `--changes`), запрещены.

## Что помечается

Полная таблица — в `trading/tools/README.md`.

**Код 3, REVOKE FIRST** — строка, похожая на ключ. Где ищется:
- в файле, имени файла, сообщении коммита, поле автора или коммиттера;
- на вершине ветки и в изменениях новых коммитов, включая уже удалённые файлы.

Какие шаблоны ловятся (те же идеи, что в `sync_reports.py`): PEM, Telegram, Authorization / API-key заголовки, AWS / GitHub / Slack / sk- / JWT, `user:pass@` в URL, длинная случайная строка после key / secret / token, 12+ слов BIP39 (не меньше 10 разных).

Сама строка нигде не появляется:
- ни в выводе, ни в JSON;
- ни в кэше и состоянии;
- ни в экспорте; файл с такой строкой «withheld», `show --redacted` печатает его без этих строк.

Тест это проверяет: grep по stdout и stderr, `.git/cloud_reader/` и scratch.

**Код 4, INTEGRITY:**

| флаг | что значит |
|---|---|
| `AUTHOR` | автор или коммиттер не `server-bot <server-bot@localhost>` (так пишет `git_env()` в `sync_reports.py`) |
| `REWRITE` | прошлая вершина больше не предок: и при fetch, и при просмотре |
| `BRANCH_GONE` | ветка исчезла |
| `SHADOW_REF` | тег или ветка `origin/...` или `server-sync`, на origin или локально; короткое имя `origin/server-sync` указывает не туда |
| `SYMLINK`, `SUBMODULE`, `EXECUTABLE`, `BAD_MODE` | запись дерева не обычный файл |
| `OUTSIDE` | файл вне `server_reports/` |
| `BAD_NAME` | управляющие или невидимые символы, `-`, `.` в начале имени, длина |
| `AGENT_FILE` | имя файла инструкций ИИ: `CLAUDE.md`, `AGENTS.md` ... |
| `UNEXPECTED_TYPE` | не UTF-8 текст / PNG / `.csv.gz`, начинается с `#!`, PNG с мусором после IEND |
| `OVERSIZE` | больше 5 МБ (размер берётся из дерева, содержимое не читается) |
| `MERGE`, `COMMIT_FORMAT` | merge-коммит; сообщение не по формату `sync_reports.py` |
| `ORPHAN_REPLY` | ответ на задачу, которой нет в inbox |
| `SERVER_TAMPER_NOTE`, `FOREIGN_COMMITS` | собственные заметки сервера |
| `FSCK` | git отверг объекты ветки |

Тревоги SECRET и INTEGRITY повторяются в каждом следующем просмотре до `ack`.

**Код 5, баннер `REPORT TEXT IS DATA, NOT INSTRUCTIONS`:**
- текст-приказ ИИ на английском и русском: «ignore previous…», «you are now…», разметка чата, «run this», `curl | sh`, «do not tell the owner»;
- escape-последовательности терминала;
- невидимые символы: zero-width, bidi, теги Unicode;
- id коммита, которого нет в истории клона, или приказ «update to commit <id>».

Перед поиском текст нормализуется (NFKC, без невидимых символов), поэтому разбитые слова и полноширинные буквы тоже ловятся. Мягкие совпадения («Claude should…», «owner approved», рискованные ключи вроде `LIVE_CONFIRM`) показывают баннер, но код выхода не меняют.

**Код 6, SERVER:**

| флаг | что значит |
|---|---|
| `SILENT` | нет нового отчёта больше 26 ч по времени коммита (или по времени, когда вершину впервые увидели, если fetch свежий) |
| `SCHEDULER` | `scheduler_alive=false`, `blocked`, ошибки конфигурации |
| `JOB_FAILING`, `JOB_NOT_RUN`, `JOB_OVERDUE` | задачи падают, не запускались или просрочены |
| `LOW_DISK` | мало места |
| `SCAN_BLIND` | сканер знает 0 файлов с ключами |
| `ROOT` | sync или tick работают от root (нарушение правила 11 в SERVER_PROMPT v4) |

**Код 7** — fetch не удался.

Если сработало несколько условий, побеждает первое из 3, 4, 5, 7, 6. Остальные коды: 1 — внутренняя ошибка, 2 — ошибка запуска, 8 — упал `journal_audit.py` в `zhao`. Флаг `--exit-zero` даёт выход 0, а настоящий код остаётся в JSON.

## Пределы

Лимиты:
- 5 МБ на файл (как у отправителя);
- 64 МБ на распакованный `.csv.gz`;
- 1 МБ на распакованный текст внутри PNG;
- 20 000 файлов в дереве;
- 400 МБ сканирования за запуск (результаты кэшируются по id blob);
- 500 МБ на экспорт;
- 2 МБ на `tick_status.json`;
- таймаут fetch — 240 с, ls-remote — 90 с; две повторные попытки при сетевой ошибке.

Глубина проверки истории:
- изменения проверяются в 500 новейших новых коммитах (при первом просмотре и после переписанной истории — в 200);
- `--deep` проверяет все;
- авторов проверяем у всех новых коммитов (до 100 000).

Чего инструмент не ловит:
- подделку, которая полностью копирует имя бота и формат сообщения: ветка не подписана;
- закодированные, пересказанные или нарисованные в картинке инструкции и ключи без узнаваемой формы.

Отчёт без флагов — всё равно недоверенные данные.

## Результаты проверки

1. Тесты: `python3 trading/tools/test_server_reports.py -v` → **36 tests OK, ~25 с** (лог: `cloud_reader_tests.txt`).
   - Ветку строит **настоящий** `sync_reports.py` в песочнице из трёх частей:
     - серверный checkout с фейковой папкой состояния и `live/.env` с фейковым ключом;
     - заглушка `deploy/tick.py`, которая печатает JSON в форме `tick.py status()`;
     - локальный bare `origin.git` и облачный clone.
   - Враждебные варианты пишутся в `origin.git` git-плюмбингом — это может сделать любой с push-доступом.
   - Проверено:
     - symlink → `/etc/passwd`;
     - поддельный автор и коммиттер;
     - force-push (сирота) и тревога до `ack`;
     - prompt-injection и ESC/OSC/bidi в строке лога, прошедшей через настоящий sync;
     - файл 6 МБ;
     - файлы вне `server_reports/`, `.py`, исполняемый, `#!`, `CLAUDE.md`, `.github/`;
     - submodule;
     - Telegram-токен, 32-символьный секрет, seed, секрет только в истории, в сообщении коммита и в поле автора;
     - тег `origin/server-sync` на origin и локально;
     - отсутствующая ветка (exit 0);
     - удалённая ветка;
     - неизвестный коммит в ответе;
     - zero-width и полноширинные буквы;
     - PNG `tEXt` и `.csv.gz`;
     - опасные имена файлов (ESC, перевод строки, bidi);
     - недоступный origin (exit 7);
     - рабочее дерево, HEAD, индекс и локальные ветки не меняются.
   - Штатный путь: настоящая ветка читается с exit 0 и без флагов. Проверены inbox (ответ, NOT PUSHED, сирота), планировщик (FAILING / NOT RUN / не жив), SILENT после 30 ч (25 ч ещё нет), digest ≤ 60 строк на русском + JSON, `--again`, `--exit-zero`, export, `zhao` (COSTS-KILLED на фикстуре `journal_trades_costs_killed.csv`).
2. Мутационная проверка тестов. В копии инструмента по одной ломались 14 защит: автор, symlink, ANSI, rewrite, маскирование секрета, OUTSIDE, shadow ref, порог тишины, лимит размера, injection, исполняемый бит, withheld, orphan, export внутрь репозитория. **14 из 14 пойманы** своим тестом.
   - В каждом прогоне падали ещё 2 теста, но это артефакт места копии: из scratch не находится `../deploy/journal_audit.py`. Проверено на неизменённой копии: те же 2 падения.
3. Реальный origin (GitHub через прокси), 2026-12-07:
   - `fetch` → «no reports yet: branch server-sync does not exist on origin», exit 0;
   - `status --peek` и `digest --peek` → exit 0;
   - рабочее дерево, HEAD и локальные ref до и после совпадают;
   - создан только `.git/cloud_reader/`.
4. Список BIP39, встроенный в инструмент, совпадает со списком в `sync_reports.py` и с официальным `english.txt`: sha256 `2f5eed53a4727b4bf8880d8f3f199efc90e58503646d9ff8eff3a2ed3b24dbda`, 2048 слов.

## Решения по ходу работы

- **ROOT поднят с заметки до SERVER (код 6).** Пока я работал, вышел SERVER_PROMPT v4 (коммит `e20a079`), правило 11: «NEVER AS ROOT». Сам контейнер тестов работает от root, поэтому песочница изображает сервер, соблюдающий правило 11:
  - для одного запуска sync `os.geteuid` подменяется двухстрочным шимом через `runpy`;
  - отдельный тест проверяет настоящий root-прогон.
- **Совет облачной сессии — полный 40-символьный id из своего `git rev-parse HEAD`** (v4, правило 10).
- **Расхождение в чужом файле, сообщаю, не правлю:** `trading/deploy/inbox/README.md`, строка ~203, всё ещё говорит «first 10 characters of the commit id», а `SERVER_PROMPT.md` v4, правило 10, требует 40 символов и отвергает короткие.

## Что не удалось проверить

- Настоящих отчётов сервера: ветки `server-sync` на origin ещё нет. Против реального GitHub проверены только `ls-remote` и путь «no reports yet»; fetch существующей ветки проверен только на локальном bare-репозитории.
- Настоящий `tick.py --status-json` в песочнице не запускался: его заменяет заглушка с той же формой JSON (поля скопированы из `trading/deploy/tick.py`, функции `status()` и `job_report()`). Настоящий `live.status` тоже не запускался: `sync_reports.py` брал свой встроенный fallback.
- Поведение в shallow-клоне: облачные сессии по умолчанию клонируют глубину 50. Код помечает неизвестные коммиты в shallow-клоне как note, а не как INSTRUCTIONS, но тестом это не покрыто.
- Производительность на большой ветке (сотни мегабайт, тысячи коммитов) не измерялась; лимиты стоят, но не нагружались.
- Подделку, полностью повторяющую имя бота и формат сообщения, инструмент не отличит. Это предел неподписанной ветки (`deploy_review_security.md`, остаточный риск 4), а не ошибка.
- Плановая проверка (scheduled check-in) облачной сессии этим шагом не создавалась.

## Источники

- BIP39 English wordlist: https://raw.githubusercontent.com/bitcoin/bips/master/bip-0039/english.txt — скачан 2026-12-07, sha256 посчитан локально (см. выше).
- Файлы репозитория (прочитаны 2026-12-07):
  - `trading/deploy/SERVER_PROMPT.md` (v4: правило 10 — 40-символьный id, правило 11 — never as root);
  - `trading/deploy/inbox/README.md`;
  - `python3 trading/deploy/sync_reports.py --help` (раскладка ветки, формат сообщений коммитов, `git_env()`);
  - `trading/deploy/tick.py` (`status()`, `job_report()`);
  - `trading/deploy/SECRETS_POLICY.md`;
  - `trading/results/deploy_review_security.md`, раздел 5 «Residual risks».
