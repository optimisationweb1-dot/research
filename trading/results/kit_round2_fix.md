# Серверный комплект, круг 2: журнал правок после NO-GO (07.12.2026)

Автор: агент `kit_round2_fix`. Вход: `trading/results/deploy_final_check.md` (вердикт NO-GO, B1–B5, N6–N13), `trading/results/kit_integrate.md`, `trading/deploy/SERVER_PROMPT.md` v4 (не редактировался). Формат: пункт → что сделано → тест (до правки → после). Это журнал инженерных правок, не финансовая и не юридическая консультация.

## Коротко для владельца

- Все пять блокирующих пунктов закрыты в коде и в тексте; первая строка ранбука по-прежнему DRAFT (теперь v0.13): решение READY — за следующей проверкой.
- Главное (B1): обновление `--pull --to` теперь принимает только полный номер версии из 40 знаков. Короткий номер, номер, совпадающий с именем метки или ветки, «подменный» объект (replace) и итог, отличный от названного номера, — отказ, ничего не меняется. Атака из финальной проверки (метка с именем короткого номера) повторена: отказ.
- Если список обновлений говорит DANGER или REVIEW FIRST, само обновление тоже останавливается; продолжить можно только флагом `--reviewed` — это ваше прямое решение в сессии.
- Под root ничего из набора не запускается, вариантов «под root» больше нет ни в коде, ни в текстах.
- Проверка секретов снова узнаёт пароли вида `pass:1234` и теперь узнаёт ключи в unit-файлах systemd, docker compose, crontab, строках запуска и заголовках curl. На наборе атак прошлой проверки: не узнанных вариантов ключа 3 из 117 (было 25), ложных блокировок 0 из 70 (было 6).
- Не проверялось на настоящем сервере, GitHub, Telegram, бирже и настоящем Claude Code (как и раньше).

---

## 0. Метод

- Всё запускалось под непривилегированным пользователем `simtrader` (uid 30033) через `setpriv` без capabilities, в отдельном mount-namespace, где папка песочницы — `/mnt`. Песочница: `/tmp/claude-0/s/914018208470/scratchpad/kit_round2_fix/` (клон репозитория + рабочее дерево; `srv/before/` — исходный комплект для прогонов «до»; `srv/e2e/` — мини-репетиция с локальным bare-репозиторием вместо GitHub). `stat -c %a /dev/null` = 666 до, во время и после.
- Root использовался только для сборки песочницы, чтения файлов, `claude --help` / `claude remote-control --help`, и (по неосторожности, без записи файлов комплекта) для нескольких вызовов чистых функций `sync_reports.secret_strings()` / `parse_secret_file()` / `scrub_text()` при отладке и одного `sync_reports.py --help`. Ни один тест, установщик или задача набора под root не запускались.
- «До»: новые тестовые файлы запускались против исходного кода (`srv/before`, состояние после e20a079); «после» — против рабочего дерева.

## 1. Код

| Пункт | Что сделано | Тест: до → после |
|---|---|---|
| **B1** `--pull --to` | `sync_reports.py`: `pull_to()` принимает только `^[0-9a-f]{40}$` (иначе exit 8, текст не повторяется, только длина и вид); `refs_named_like()` отказывает (exit 8, и с `--reviewed` тоже), если id — часть имени любой ссылки (`refs/tags/*`, `refs/heads/*`, `refs/remotes/*`, `refs/replace/*`, loose и packed) или файла в `$GIT_DIR`; только потом `git rev-parse --verify -q --end-of-options <id>^{commit}` (для git < 2.30 без `--end-of-options` — запасной вызов, id уже проверен как 40 hex); отказ, если git вернул другой id; после `merge --ff-only` HEAD обязан быть ровно этим id, иначе `git reset --keep` на прежний HEAD и exit 8. `git_env()`: `GIT_NO_REPLACE_OBJECTS=1`, убраны `GIT_REPLACE_REF_BASE`, `GIT_GRAFT_FILE`. Все `git fetch` — с `--no-tags` и явным refspec (теги и `refs/replace` не приходят даже при `remote.origin.tagopt=--tags` и fetch-refspec на replace). DANGER (`danger_refs()`): метки `origin/*`, метки и локальные ветки с именем из 7–64 hex, любые `refs/replace/*`. `inbox_agent.sh`: `GIT_NO_REPLACE_OBJECTS=1` для себя и в чистом окружении агента; отказ при replace-ссылке или метке/ветке с именем как у id. `tick.py`: `GIT_NO_REPLACE_OBJECTS=1` в своём `git ls-files` | `test_sync.py` класс `FullCommitId` (8 тестов): короткий id (7, 10), 39/41 знак, верхний регистр, ведущий `-`, опция, пробел, пусто, не-hex, `<id>^{commit}` → exit 8; метка с именем короткого id (повтор B1), метка/ветка/remote/replace с именем полного id (+ packed-refs, + файл в `.git`), replace-объект для блоба (с `--reviewed` пишется настоящее содержимое), fetch не приносит меток и replace, HEAD≠id после merge (подменённый `merge`), env. **До: 7 из 8 тестов класса падают (24 записи FAIL с подпроверками, одна из них — тест N6 ниже); тест «fetch не приносит меток» проходит и до (свойство уже было, оставлен как страж). После: 8 OK.** `test_guard.py` `Wrapper.test_a_replace_ref_or_a_ref_named_like_a_commit_id_is_refused` (4 случая) и `test_first_run_arms...clean_environment` (новая переменная в окружении): **до — 5 падений, после — OK**. Мини-репетиция (раздел 4): короткий id → exit 8, полный → PULLED |
| **N6** DANGER / REVIEW FIRST | `--pull --to` отказывает (exit 8, «STOP ... tell the owner ... only if he ... run the same command again with --reviewed added»), если в этом прогоне напечатаны DANGER или REVIEW FIRST; новый флаг `--reviewed` (в `--help`: «Only on the owner's explicit decision in this session»); `--reviewed` без `--to` → exit 2; при `--to` и отсутствии новых коммитов проверки id тоже выполняются | `FullCommitId.test_danger_and_review_first_stop_the_update_until_the_owner_said_reviewed`: **до — падает (обновляло сразу), после — OK** |
| **B5** пароли `слово:цифры` | `secret_strings()`: ранний выход «это настройка name=3» только для НЕ-секретных имён (`and not cred`) | `ScanRound2.test_credential_values_shaped_like_settings_are_secrets`: `PASSWORD=pass:1234`, `OKX_PASSPHRASE=trade=2026`, `{"passphrase": "zhao:2026"}`, `{"password": "admin=1234"}`, `{"api_password": "retries=3"}`; обычные имена (`TIMEOUT=retries=3`, `LLM=calls_per_decision=3`) по-прежнему не секреты. **До: 5 подпроверок падают, после — OK.** Атака j23/j36/j37/e09/e10: до — проходят, после — блокируются |
| **N8** маски путей | `set_path_masks()`: кроме прежнего вида — `file://` и `file://localhost` перед путём, JSON-экранированный путь (`\/home\/...`, также `file:\/\/`), URL-кодированный (`%2Fhome%2F...`, регистр hex любой, также `file%3A%2F%2F`); соседние пути (`/mnt/home/...`, `trader2`) не трогаются | `ScanRound2.test_path_masks_cover_file_urls_json_escapes_and_url_encoding`: **до — падает, после — OK**. `deploy_final_check_more.py`: до — 41 проверка, 1 провал («F17 file URL»), после — 0 провалов |
| **N9** формы записи ключей | Узнаются: systemd `Environment=NAME=K`, compose `- NAME=K`, элементы YAML-списков (`- api_key: K`, `- K`), строка crontab `NAME=K cmd`, `--api-key=K`, `--api-key K`, `--secret K` в JSON-списке аргументов, заголовок `'X-API-KEY: K'` и `Authorization: Bearer K`, JSON-список `"NAME=K"`, `"K1:K2"` под секретным именем, JSON внутри кавычек shell (`{\"apiKey\":\"K\"}`), ключ как имя INI-секции `[K]`. Только для имён со словом key/secret/token/pass/...; значение-имя переменной (`ZHAO_AUDIT_KEY`, `$TOKEN`, `${SIGN}`) не берётся; обычная секция `[Service]` больше не считается значением | `ScanRound2.test_keys_in_unit_compose_crontab_list_and_command_line_shapes_are_learned` (16 форм + «имена не значения»): **до — падают все 16 форм, после — OK**. Атака `deploy_final_check_attack.py`: до 31 неожиданный результат (25 непойманных вариантов ключа + 6 ложных блокировок) → после 3 (j07 — 18-значное число задом наперёд под обычным именем, j16 — ключ как ИМЯ JSON-настройки, j22 — 12 знаков под обычным именем; все три описаны как слепые зоны), 70 из 70 обычных фраз проходят |
| **N10** `name = 3` с пробелами | `SPACED_PAIR_RE`: `name = value` (только `=`, не `==`, `>=`, не `:`) склеивается в `name=value` до разбиения значения на слова; имя настройки больше не попадает в значения | `ScanRound2.test_spaced_assignments_are_read_like_name_equals_value` (TOML inline table, Python-вызов с пробелами, 12-значный ключ в TOML): **до — 2 подпроверки падают (ложная блокировка «3 calls per decision»), после — OK**; атака fa-bot.toml / fa-spaced.py: до 6 ложных блокировок, после 0 |
| **N7** сообщения | `tick.py`: вариант `ALLOW_ROOT` удалён из кода (root отказ всегда; `ALLOW_ROOT=1` в любом файле → предупреждение «not honoured ... rule 11»); отказ — одна строка со ссылкой на ранбук 0.1, без `sudo`. `install.sh`: установка и `--cron` под root отказываются одной строкой (ранбук 0.1, клон `--no-tags` на полном id, раздел 0.2), `--status` только предупреждает, `--uninstall` разрешён (остановка); строки про `ALLOW_ROOT` и «not advised» удалены. `zhao_fetch_history.py`: вместо `pip install -U certifi` — «report it to the owner, do not install or update anything by hand». `sync_reports.py`: вместо «AUTO_PULL=1 is not set...» — «this command only lists; ... only at the FULL commit id ...»; `--help` для `--pull` без AUTO_PULL. Почему код-вариант `ALLOW_ROOT` удалён, а не оставлен: тесты, на которые опирается проверка безопасности (M3 `test_config_env_from_git_cannot_set_server_side_names`, H6 отказ root), без него проходят (свойство только сильнее); поменялись 3 утверждения в `test_tick.py`, тест `test_root_is_refused_unless_server_env_allows_it` заменён на `test_root_is_always_refused_and_no_text_offers_a_root_option` | `test_tick.py` `SchedulerTest.test_root_is_always_refused...` и `InstallTest.test_root_is_refused_with_one_line_and_no_root_option` (поддельный `id` с uid 0): **до — оба падают, после — OK**; `test_zhao_fetch.py` `TlsTest.test_detection` (нет `pip`): **до — падает, после — OK**; формулировка `--pull`: `FullCommitId.test_danger_and_review_first...` |

Две регрессии моих же правок найдены полным прогоном и исправлены до сдачи: склейка `name: value` ломала распознавание JSON-имён (`"llm": {...}`), а значение с хвостовой запятой (`os.environ["X"],`) бралось как секрет (`SecretFileNames`, 3 теста упали, после правки — OK).

Известное поведение: удалённая ветка с именем, равным полному id (`refs/remotes/origin/<id>`, приходит при первом `git clone`), тоже даёт отказ `--pull --to` без обхода через `--reviewed`. Git сам такую ветку за id не принимает (проверено: `git checkout -B ... <id>` в клоне `--no-tags` с такими ветками встаёт на верный коммит), но набор отказывает осторожно; убрать её можно `git update-ref -d refs/remotes/origin/<id>` после слова владельца.

## 2. Документы

| Пункт | Файл | Что сделано |
|---|---|---|
| B2 | `SERVER_RUNBOOK.md` | Раздел 0.1: `id -u`; A — не root, один клон; B — root: отдельный пользователь `trader` с согласия владельца, иначе только фазы 0–1 и стоп. Случай B2, строки `ALLOW_ROOT`, «sudo -u / sudo -iu» удалены; ссылки «case B1/B2» → «case B»; раздел 0 «NOTHING OF THE KIT RUNS AS ROOT»; раздел 7 «If only root exists (the owner did not agree to a kit user), do not offer Remote Control»; D2 без второго варианта |
| B2 | `OWNER_GUIDE.md` | D2: «Совет: да. Без отдельного пользователя набор не устанавливается: под root его задачи не запускаются (правило промпта). Опись и аудит „Чжао“ он сделает в любом случае» |
| B3 | `SERVER_RUNBOOK.md` раздел 2 | MASK-PATHS только для `crontab -l` и стартовых строк unit- или compose-файла (`ZHAO_AUDIT.md` 3.1); никогда `systemctl show`/`cat`, `/proc/<pid>/cmdline` и командные строки |
| B4 | `OWNER_GUIDE.md` раздел 2 | Текст промпта — той версии, номер которой принесён: `https://github.com/optimisationweb1-dot/research/blob/<полный номер>/trading/deploy/SERVER_PROMPT.md` (Raw) или из чата облачного Claude; не с вершины ветки — «ветку может изменить любой, у кого есть доступ на запись, а этому тексту серверный Claude доверяет больше всего остального» |
| B1, prompt v4 | `SERVER_RUNBOOK.md` 0.2, 5, 6, 11; `OWNER_GUIDE.md` 1, 2, D9; `inbox/README.md`; `inbox/001-first-contact.md`; `jobs.conf`; `live/README.md`, `live/analysis/README.md` (разделы установки) | Полный id из 40 знаков везде; `git clone --no-tags` (HTTPS и SSH); три проверки шага 3 промпта после каждого `checkout -B`; обновление — сначала список `--pull`, затем `--pull --to <full commit id>`, `--reviewed` только по слову владельца; D9 по-русски просит номер ПОЛНОСТЬЮ и говорит, что облачный Claude всегда даёт его полностью; шаблон отчёта — `git rev-parse HEAD`; в `inbox/README` облачной сессии велено всегда давать полный id |
| N11 | `SERVER_RUNBOOK.md` 0.1 и раздел 1; `ZHAO_AUDIT.md` 3.1; `inbox/001-first-contact.md` | В описи и отчётах нет имён пользователей: «root», «the kit user», «another user» |
| N12 | `live/whales/README.md` (строка туннеля) | `ssh -L 8787:127.0.0.1:8787 ПОЛЬЗОВАТЕЛЬ@СЕРВЕР` (пользователь набора, не root) |
| N9 | `SECRETS_POLICY.md` раздел 2; `SERVER_RUNBOOK.md` раздел 1 шаг 3; docstring `sync_reports.py` | Какие формы теперь узнаются, какие слепые зоны остались (с замером); unit-, compose-, crontab-файлы и скрипты запуска старого бота — тоже в `secret_files.local` |
| Остаток раздела 5 финальной проверки | `SERVER_RUNBOOK.md` раздел 2 шаг 3 | Когда владелец удалил ключ аудита (`READONLY_KEYS.md`, раздел 8) — удалить файл и строку из `secret_files.local` |
| Прочее | `config.env`, `inbox/README.md` | Строка про `ALLOW_ROOT` удалена; запрет «running anything of the kit as root (rule 11)» вместо «setting ALLOW_ROOT» |
| Версия | `SERVER_RUNBOOK.md` | `DRAFT v0.13`, запись в changelog |
| Проверка документов | `results/kit_integrate_doccheck.py` | Новые правила по промпту v4: нет вариантов root (`ALLOW_ROOT`, `sudo -iu`, B2), нет короткого id, каждый `git clone` с `--no-tags`, каждый `--pull --to` с полным id, после каждого `checkout -B` в ранбуке — три проверки, `systemctl show/cat` только в запрете, `--reviewed` рядом со словом владельца, первая строка ранбука DRAFT; `--control` подкладывает 10 ошибок — найдены все 10 |

## 3. Итоговые прогоны (под `simtrader`, 07.12.2026)

| Команда (из `trading/`, под `simtrader`) | Результат |
|---|---|
| `python3 deploy/test_tick.py` | 61 тест, OK (было 60: +1 тест установщика под root, тест root переписан) |
| `python3 deploy/test_sync.py` | 89 тестов, OK (было 77: +8 `FullCommitId`, +4 `ScanRound2`; 3 старых утверждения обновлены под полный id и новую формулировку) |
| `python3 deploy/test_journal_audit.py` | 52 теста, OK (1 пропуск) |
| `python3 deploy/test_zhao_fetch.py` | 67 тестов, OK |
| `python3 deploy/test_endpoint_check.py` | 5 тестов, OK |
| `python3 deploy/headless/guard.py --self-test` | 18 allow, 45 deny, 0 failures |
| `python3 deploy/test_guard.py` | 52 теста, OK (1 пропуск: тест только для root; было 51) |
| `python3 deploy/tick.py --check-config` | OK: 11 job(s) |
| `bash -n deploy/install.sh`, `bash -n deploy/inbox_agent.sh` | без ошибок |
| `python3 results/kit_integrate_doccheck.py --control` | 10 из 10 подложенных ошибок найдены |
| `PY_MODULES=python3 python3 results/kit_integrate_doccheck.py` | 634 упоминания; 1 проблема — `live/whales/README.md:104` (вне моих прав на правку, см. раздел 5). Флаги `claude remote-control` (`--name`, `--continue`, `--allow-unattended-tool-calls`, `--permission-mode`) сверены отдельно под root со справкой v2.1.337: есть; `--max-turns` по-прежнему скрыт (описано) |
| `python3 results/deploy_final_check_attack.py <scratch>` | 187 проверок, 3 неожиданных (j07, j16, j22 — описанные слепые зоны); 70 из 70 обычных фраз проходят. На исходном коде тем же скриптом: 31 неожиданный |
| `python3 results/deploy_final_check_more.py <scratch>` | 41 проверка, 0 провалов (у прошлой проверки 1 провал: N8) |
| Новые тесты против исходного кода («до») | `test_sync` `FullCommitId` + `ScanRound2`: 12 тестов, 48 FAIL (11 из 12 тестов); `test_tick` 2 новых — 2 FAIL; `test_zhao_fetch` — 1 FAIL; `test_guard` 2 — 5 FAIL |
| `stat -c %a /dev/null` | 666 до и после каждого прогона |

Итого по комплекту: 326 тестов unittest + 63 случая самопроверки guard, 0 провалов. Тесты `live.*` и `bt.*` (нужен venv) в этом круге не запускались: их код не менялся.

## 4. Мини-репетиция (локальный bare-репозиторий вместо GitHub)

- Облачная «сессия» положила комплект (коммит `4a3b6bb100...`), «взломщик» — метки с именем короткого и полного id, `refs/replace/<id>` и метку с коротким id следующего коммита C5. Клон по ранбуку v0.13, раздел 0.2: `git clone --no-tags`, `checkout -B ... <полный id>`, три проверки — `rev-parse` = id, `git tag -l` пусто, `on-the-code-branch`; `remote.origin.tagopt=--no-tags`; меток и replace в клоне 0.
- Поддельный старый бот: unit-файл, compose, crontab с `--api-key=`, скрипт с `curl -H`, `.env` с `PASSWORD=pass:1234` и `OKX_PASSPHRASE=trade=2026`, JSON с `passphrase`. 8 значений × (как есть, base64) = 16 исходящих файлов — все 16 заблокированы (exit 3).
- Опись с путями `file://<клон>`, `\/...` и `%2F...` отправлена: в ветке `<clone>`. `--pull --to <10 знаков C5>` → exit 8; `--pull --to <полный C5>` → PULLED.
- Проверка утечек (`deploy_final_check_leaks.py`): 8 значений в 64 формах, плюс имя пользователя и пути — в ветке `server-sync` **0 совпадений**; локально (не отправляется) — только исходная копия описи в `outbox_sent/` и служебный `.git` рабочей копии.

## 5. Что не удалось проверить и что осталось

- Настоящий сервер, cron, systemd, GitHub (в т. ч. как github.com разрешает 40-значный путь, совпадающий с именем метки, и правила, запрещающие создавать метки), Telegram, биржа, Claude Code в уровне 2 и Remote Control — нет данных, как и раньше.
- Запасной путь `resolve_commit()` для git < 2.30 (без `--end-of-options` в `rev-parse`) не проверен: в песочнице git 2.43.
- `live/whales/README.md`, раздел «Установка» (строка ~104): `python3 deploy/sync_reports.py --pull --to <номер>` — вне моих прав на правку (разрешена только строка N12); `kit_integrate_doccheck.py` честно показывает это как 1 проблему. Замена: «обновление — сначала список `python3 deploy/sync_reports.py --pull`, затем только `python3 deploy/sync_reports.py --pull --to <полный номер>` (40 знаков; ранбук, раздел 5)».
- Слепые зоны проверки секретов (замер атакой): ключ как ИМЯ настройки JSON, значение короче 16 знаков под обычным именем, длинное число задом наперёд под обычным именем, плюс прежние (картинка, части с текстом между ними, base64 дважды, сжатие, пересказ).
- Сообщение `--inbox` «it waits for an update to a commit id from the owner (--pull --to ID)» не менялось (на него опирается тест); слово «full» в нём не стоит.

## 6. SERVER_PROMPT.md v4 (не редактировался)

Противоречий между промптом v4 и комплектом после правок не найдено: каждая команда промпта (клон `--no-tags`, `checkout -B` на полном id, три проверки, `id -u`, `endpoint_check.py`, список `--pull` первым, `--pull --to <full commit id>` с отказом на DANGER / REVIEW FIRST и `--reviewed`) выполнена в мини-репетиции или в тестах. Проверено и то, что клон `--no-tags` с ветками на origin, названными как полный и короткий id, после `git checkout -B ... <полный id>` стоит на верном коммите.
Необязательное уточнение на следующий круг (промпт не говорит, что делать, если владелец отказал в отдельном пользователе; ранбук 0.1 говорит): в разделе 5, шаг 1, после «read it before phase 0).» добавить: «If he does not agree, do phases 0 and 1 only and stop there.»

## Источники

- `trading/results/deploy_final_check.md`, `trading/results/kit_integrate.md`, `trading/deploy/SERVER_PROMPT.md` v4 (`git show e20a079`), 07.12.2026.
- Логи песочницы: `/tmp/claude-0/s/914018208470/scratchpad/kit_round2_fix/log/` (`tests/final_*`, `before_*`, `attack_*`, `more_*`, `e2e/`), 07.12.2026.
- git 2.43.0, Python 3.11.18, Claude Code 2.1.337 (только `--help`).
