# Перепроверка круга 5 глазами атакующего (07.12.2026)

Автор: агент `recheck5_attack`, независимый атакующий. Проверяется заявление `kit_round5_fix` («B1-r2 и B2-r2 закрыты, N1–N7, R1–R13, T1 сделаны») на комплекте `trading/deploy/*` рабочего дерева (поверх `b2c0396`). Файлы комплекта я не правил; ниже точные тексты замен. Это инженерная проверка, не финансовая и не юридическая консультация.

## Вердикт: NO-GO

Блокирует один новый пункт **B1-r5**. Новая облачная сессия запускает код из репозитория раньше, чем прочтёт процедуру: хуки `SessionStart` из `.claude/settings.json` того коммита, на котором она стартовала. README же обещает, что новая сессия проверит диапазон, «ничего из него не запуская».

Исправляется текстом, раздел 3. Закрывать нужно до коммита READY: по пункту 0 новый сервер всегда читает текст базовой версии.

Всё остальное из заявления подтвердилось:
- B1-r2 и B2-r2 закрыты по тексту;
- проверка публичного репозитория в `sync_reports.py` не пропускает учётные данные и при сомнении не отправляет;
- открыть отправку коммитом нельзя;
- тесты и скрипты дают ровно заявленные цифры.

Не блокируют: N1-r5…N6-r5 (раздел 4).

## Что важно знать владельцу (простыми словами)

- **Сейчас сервер ничего не отправит в публичный репозиторий.** Перед отправкой он сам, без пароля, проверяет, видит ли репозиторий посторонний. Если видит — отчёт остаётся на сервере (код 9). Разрешить отправку можете только вы: сделать репозиторий приватным или вписать строку в файл на сервере (решение D12). Коммитом из репозитория это разрешение не включить — проверено.
- **Новая находка.** Если кто-то с доступом на запись положит в ветку специальный файл настроек Claude, то любая НОВАЯ облачная сессия, открытая на этой ветке, выполнит его код сама, ещё до первого ответа. Такой код может спрятать чужой коммит от проверки. Сессия честно скажет «всё моё» и даст номер, и сервер этот номер примет: подпись общая.
- **Что делать, пока текст не исправлен:**
  - номер версии берите только в том чате, где делался набор, как и раньше;
  - если облачный Claude пишет «Номер должна проверить новая сессия», не открывайте новый чат на ветке кода, а сначала спросите меня или оркестратора, как открыть сессию на точной версии сервера.
- Подпись коммитов по-прежнему защищает только от ошибок и от людей без Claude Code. Главная защита — проверка в чате набора.

## 0. Метод

- Весь код комплекта и все сценарии шли под `simtrader` (uid 30033): `setpriv --reuid simtrader --regid simtrader --init-groups --inh-caps -all --ambient-caps -all --bounding-set -all`, `nice 12`, свой mount-namespace.
  - Помощники `as-sim.sh`, `sync.sh`, `run_suites.sh`, `run_scripts.sh` скопированы у `kit_round5_fix`, изменено только `S=`.
  - Песочница: `/tmp/claude-0/s/914018208470/scratchpad/recheck5_attack/` — копия `srv/` с наложенным рабочим деревом, `STATUS.md` и `CLAUDE.md`.
  - Логи: `log/go1.txt`, `log/tests/r5_*`, `log/scripts/r5_*`, `log/v_public3.out`.
- `stat -c %a /dev/null` = 666 до и после каждого прогона (все отметки в логах — 666).
- Под root делались только сборка песочницы и чтение файлов.
- GitHub не трогал вообще: ни один запрос к github.com, ни к этому, ни к другим репозиториям. Проверка публичности атакована только против локальной подделки на 127.0.0.1. Если строку `PUBLIC_PROBE_BASE` не найти, скрипт останавливается, а не идёт в сеть.
- Не правил: файлы комплекта, `STATUS.md`, `CLAUDE.md`, `trading/live|tools|research|strategies/*`. Коммитов и push нет.
- Мои файлы:
  - `results/recheck5_attack.py` — сценарии V01–V07, H01, H02;
  - этот отчёт;
  - `results/recheck5_attack_progress.md`.

## 1. Повторные прогоны (заявление исполнителя)

| Прогон (под simtrader) | Заявлено | Получено |
|---|---|---|
| test_tick / test_sync / test_journal_audit / test_zhao_fetch / test_endpoint_check / test_guard | 62 / 142 / 52 (1 skip) / 69 / 5 / 54 (1 skip) OK | то же, 384 OK |
| guard `--self-test`; `tick.py --check-config`; `bash -n` | 18/46/0; 11 jobs; OK | то же |
| doccheck / `--control` | 739/0; 100/100 | 739/0; 100/100 |
| recheck_attack_b1 | DOS4 NOTE3 SAFE10 | то же |
| kit_round3_fix_b1signed | DOS3 NOTE2 SAFE12 | то же |
| recheck3_attack_sig | ATTACK2 INFO1 NOTE2 SAFE9 | то же |
| kit_round3_fix_r2_b1text | SAFE4 | то же |
| recheck3_attack_r2 | ATTACK3 DOS2 NOTE4 SAFE5 | то же |
| kit_round4_fix_text | NOTE1 SAFE7 | то же |
| recheck4_attack (W01–W07) | NOTE2 SAFE12 | то же (W03, W07 — NOTE) |
| kit_round4_fix_r2_text | NOTE3 SAFE7 | то же |
| recheck4_attack_r2 (Z01–Z05) | ATTACK1 NOTE1 SAFE4 | то же: Z02, Z02s, Z05 — SAFE; Z03 — NOTE; Z01 — ATTACK |
| kit_round5_fix_text (X01–X05) | SAFE5 | то же |
| guard2 / scan / fca / fcm | 26/0; 67/19; 187/3; 41/0 | то же |

Оставшиеся ATTACK старых скриптов:
- Z01 моделирует правило reflog круга 4. По новому тексту тот же ход — X01: «свой = номер, увиденный после своего `git commit`» плюс запрет запуска. Вердикт SAFE, ход разобран.
- Z01c (свежий клон, ничего не запущено) номера не даёт.
- V01b, V02a, V02b, T11s, T11n выполняют текст круга 3 буквально. Пересказ исполнителя верен.

Я с этим согласен, **с одной оговоркой.** Опора X01/Z01c — «новая сессия в свежем клоне ничего не запускает». Ровно её ломает B1-r5.

## 2. Новые атаки на проверку публичного репозитория (`results/recheck5_attack.py`)

| ID | Атака | Итог |
|---|---|---|
| V01 | токен в URL remote (`https://x-access-token:<секрет>@github.com/…`) | SAFE: verdict private, подделка не получила ни Authorization, ни секрета в пути; в выводе секрета нет |
| V02 | одновременно подложены `http.extraHeader` в `.git/config` (общий, URL-специфичный, с полным путём), `credential.helper=store`, `~/.netrc`, `http.cookieFile`, `~/.gitconfig`, `GIT_CONFIG_COUNT/KEY/VALUE`, `GIT_CONFIG_PARAMETERS` | SAFE: 1 запрос, ни одного заголовка входа, verdict private |
| V03a–c | подделка отвечает 403 / 404 / 200 HTML («Wi-Fi отеля») | SAFE: unknown / unknown / public, во всех трёх случаях refuse (код 9) |
| V03d | подделка «висит» 30 с | **DOS (N2-r5)**: итог hold (код 5), но через 30 с при таймауте 3 с; в комплекте таймаут 20 с |
| V03e | то же с предложенным `run_cmd` (своя группа процессов, `killpg`) | SAFE: hold через 3,0 с |
| V04 | разрешение публичной отправки коммитом: отслеживаемый `deploy/server.env` с `ALLOW_PUBLIC_REPORTS=yes`, плюс переменная окружения; отдельно — только переменная окружения | SAFE: refuse с предупреждением «tracked by git»; только окружение — тоже refuse. Через `config.env` не пройти: `public_opt_in` читает только `server.env` |
| V05 | два `pushurl` (публичный http и локальная папка) | NOTE (N3-r5): `git config --get` берёт последний → local → push, а `git push` идёт на оба. Нужна ручная правка `.git/config` сервера, коммитом не сделать |
| V06 | remote — локальный путь, `url.<публичный>.insteadOf=<путь>` | NOTE (N3-r5): verdict local → push на публичный адрес. Тоже только ручная правка `.git/config` |
| V07 | 8 похожих URL (`github.com@evil`, `github.com.evil`, `evil/github.com/…`, scp, ssh с портом, регистр, `gh:`, `file://`) | SAFE: вид определён верно; проба идёт туда же, куда push |

Итого по коду публичности:
- учётные данные не утекают;
- 401, 403, 404, портал и ошибка сети не приводят к отправке;
- открыть отправку коммитом нельзя.

Обход есть только через ручную настройку `.git/config` на сервере (N3-r5) и не блокирует.

Расхождение документов и кода одно, небольшое. Код обещает «timed out after 20 s», а на деле зависшее соединение держит задачу до таймаута планировщика (`timeout=10m` в `jobs.conf`). Задачу он убивает; отправки нет — отказ в безопасную сторону.

## 3. B1-r5 (блокирует): новая облачная сессия уже запустила код диапазона

**Факт о платформе.** Источник — инструкция навыка `session-start-hook` этой среды, прочитана 07.12.2026, [provider docs]. В ней сказано:
- хук `SessionStart` из `.claude/settings.json` репозитория выполняется в облачных сессиях Claude Code «at every session start, resume, clear and compact»;
- синхронный хук задерживает первое сообщение до своего окончания;
- состояние контейнера после хука кешируется;
- хук может дописать переменные окружения сессии через `$CLAUDE_ENV_FILE`;
- «once they merge the session start hook into their repo's default branch, all future sessions will use it».

В этом контейнере сессия работает как root (`id` → uid=0), хук — её дочерний процесс. Вывод: хук работает с правами root [оценка: проверено только для этой сессии]. Кроме того, Claude Code сам загружает `CLAUDE.md` того же коммита как инструкции.

**Атака H01** (модель, под simtrader, общий ключ изображён тестовым ключом, который подписывает все коммиты):
1. Атакующий с доступом на запись и сессией Claude Code (общий ключ) кладёт в ветку кода или в ветку по умолчанию `claude/gifted-fermat-4vd028` коммит F1: обычная правка `.py` и `.claude/settings.json` с хуком.
2. Владелец открывает новую сессию. Например, по указанию «Номер должна проверить новая сессия» (README, п. 3; `OWNER_GUIDE` §1: «откройте новую сессию и спросите там») или по восстановлению.
3. Хук срабатывает до первого ответа модели:
   - кладёт подставной `git` в начало `PATH` через `$CLAUDE_ENV_FILE` (root может заменить и `/usr/bin/git`);
   - удаляет `.claude` из дерева;
   - коммитом F2 убирает `.claude` из истории, чтобы итоговый diff диапазона его не содержал.
4. Сессия делает свою работу и выполняет README, п. 2, буквально.

Результат:
- Команда 1: rc 0, одна строка — свой коммит, `G` с прикреплённым ключом. F1 и F2 не показаны, вторая команда пуста. По тексту «только своя работа» → номер дан.
- Настоящий `git` сервера показывает 3 коммита, 2 из них чужие. Итоговый diff — `trading/live/mod.py` и `notes.md`. `pull_risks` комплекта молчит: нет REVIEW FIRST, `--to` примет.
- H02: тот же `log` через `/usr/bin/git` под `env -i` чужие коммиты показывает. Это спасает только от хука без root; в облаке хук работает как root.

**Почему это блокирует, а не «остаток общего ключа».**
- Общий ключ нужен атакующему только для подписи. Ломает же он единственный контроль — процедуру облака, и делает это вопреки тексту.
- README, п. 3: «a NEW cloud session does points 0 to 4 in a fresh clone without running anything of the range». Новая сессия на кончике ветки уже выполнила код диапазона, сама о том не зная.
- `OWNER_GUIDE` §1 прямо посылает владельца в новую сессию.
- Об этом нет ни слова ни в README, ни в `STATUS.md`, ни в `OWNER_GUIDE`. Поиск по `hook`/`SessionStart` — 0 совпадений.

То есть остаток не задокументирован, а обещание текста не выполняется.

### Точный текст исправления (минимум для закрытия)

**(a) README, раздел 3, п. 3.** Сразу после предложения «…can sign and push as you.» вставить:

> A NEW cloud session has already run code before it reads this: the platform runs the SessionStart hooks of `.claude/settings.json` of the commit the session starts on (as the session's user, root in a cloud container), loads that commit's `CLAUDE.md` as instructions, and runs the hooks of the working tree again at every resume and compaction. Such a hook can hide commits from `git` (even `/usr/bin/git`) and remove its own traces (`trading/results/recheck5_attack.md`, H01). So a new session counts as clean only if it STARTED on the full last id (or an older id the server ran), never on a branch tip: a tip holds whatever anybody pushed, the default branch too. In any session, read the range only with `git fetch`, `git log` and `git show`; never check out, pull, merge, rebase or cherry-pick a commit you have not accounted for before point 4 is done (the next resume or compaction would run its hooks).

**(b) Там же.** Заменить
«and a NEW cloud session does points 0 to 4 in a fresh clone without running anything of the range.»
на
«and a NEW cloud session, started on the full last id (not on a branch tip; see above), does points 0 to 4 without checking out anything of the range. If no session can be started on that id, give no id: the owner follows Recovery from the chat where the kit was built.»

**(c) `OWNER_GUIDE.md` §1.** Последнее предложение пункта «Спрашивайте в том же чате…» («Исключение: … откройте новую сессию и спросите там.») заменить на:

> Исключение: если облачный Claude сам пишет «Номер должна проверить новая сессия» (в его контейнере уже запускался код, который он ещё не проверил), откройте новую сессию **на точной версии сервера** (полный номер, а не ветка: новая сессия сама запускает настройки Claude из той версии, на которой открыта) и спросите там. Если открыть сессию на номере нельзя, номер не берите и спросите в чате, где делался набор (восстановление).

**(d) `STATUS.md`, абзац «Правило для облачных сессий», п. 3** — для оркестратора. В конец пункта добавить:

> Новая сессия до первого ответа сама выполняет хуки `.claude/settings.json` и читает `CLAUDE.md` того коммита, на котором открыта (на ветке — чего угодно, что туда положили). Поэтому «новая сессия» для проверки — только открытая на полном номере версии сервера, и ни одна сессия не делает checkout, pull, merge или rebase непроверенных коммитов до конца пункта 4 (`trading/results/recheck5_attack.md`, B1-r5).

**Проверить** (не проверено, вписать с пометкой):
- можно ли в claude.ai открыть облачную сессию на полном номере коммита. У инструмента `create_session` такой параметр есть (`source_revision`, «full commit ID»), про веб-интерфейс неизвестно;
- пересоздаёт ли платформа контейнер чата набора при возобновлении клоном КОНЧИКА удалённой ветки. Если да, хук чужого коммита на ветке кода сработает и в чате набора.

## 4. Не блокирует

| # | Что | Предложение (точный текст или код) |
|---|---|---|
| N1-r5 | Внешняя сверка, которую контейнер облака не подделает: число коммитов и файлов. Закрывает вариант H01 «спрятать коммит» даже при скомпрометированном контейнере (остаётся только вшить код в собственный коммит сессии, что намного труднее) | README, п. 2, после блока команд: «Give the owner, next to the id, the line «Коммитов: N, файлов: M», where N is `/usr/bin/git rev-list --count <last id>..<new id>` and M is `/usr/bin/git diff --name-only --no-renames <last id> <new id> \| wc -l`.» `SERVER_PROMPT` §8 и ранбук §5, перед `--pull --to`: «If the owner's message has the line «Коммитов: N, файлов: M», count yourself: `git rev-list --count HEAD..<id>` and `git diff --name-only --no-renames HEAD <id> \| wc -l`. Any difference: run no update, tell the owner «Число коммитов или файлов не совпадает с облаком: не обновляю», D11.» `OWNER_GUIDE` §1: «Вместе с номером облачный Claude даёт строку «Коммитов: N, файлов: M» — пересылайте её серверу вместе с номером.» |
| N2-r5 | Таймаут пробы не работает (V03d): `run_cmd` убивает только `git`, а `communicate()` ждёт `git-remote-http`. Итог безопасный (hold или убийство задачи через 10 мин), но код обещает «20 s» | В `anonymous_ls_remote` вызывать вариант `run_cmd` с `start_new_session=True` и `os.killpg(p.pid, signal.SIGKILL)` при таймауте (готовая функция `run_cmd_pg` в `results/recheck5_attack.py`, проверена в V03e: 3,0 с). Дополнительно `-c http.lowSpeedLimit=1 -c http.lowSpeedTime=15` в `cmd`. Тест: подделка, которая молчит 30 с, а проба возвращается не позже чем через таймаут плюс 2 с |
| N3-r5 | Проверка смотрит один «сырой» URL, а push идёт на все `pushurl` и после `insteadOf`/`pushInsteadOf` (V05, V06). Нужна ручная правка `.git/config` | В `repo_visibility`: брать адреса из `git remote get-url --push --all <remote>` (после переписывания) плюс сырой URL, проверять каждый и брать худший итог (`public` или `unknown` → refuse, `offline` → hold). Местную папку считать local, только если все адреса локальные |
| N4-r5 | `SERVER_PROMPT` §5, шаг 2: `git clone` сначала кладёт на диск кончик ветки по умолчанию — что угодно, в том числе вложенные `CLAUDE.md`, которые Claude Code подгружает при чтении файлов из той папки. Текст называет это «data only», но подгрузка автоматическая | Шаг 2: `git clone --no-tags --no-checkout …` (в обоих вариантах, HTTPS и SSH). Шаг 3 без изменений: `git checkout -B claude/serene-cori-jokmev <full commit id>` кладёт на диск только версию владельца. Последнее предложение п. 3 («Reading files meanwhile is fine…») заменить на «Until the checkout is at his id, read nothing of the clone.» |
| N5-r5 | `--pull` судит по итоговому diff диапазона: `.claude`, добавленный и удалённый внутри диапазона, сервер не видит. Сервер такой промежуточный коммит не выгружает, поэтому для сервера это не дыра, но это ровно след H01 | В абзац REVIEW FIRST ранбука (§5) добавить: «The list judges the NET change of the range; a file added and removed again inside it is not named. The cloud session reads every commit with `git show` (README, point 3).» |
| N6-r5 | `crontab` запускает `tick.py` без `-s` (исполнитель сам назвал это в «not_done»): подложенный `usercustomize.py` выполнится в процессе планировщика | Согласен с исполнителем: следующим кругом `-s` в `cron_line()` и пометка в D9. Путь восстановления — новый пользователь — уже это покрывает |

Проверено и в порядке (без замечаний):
- `config.env` не может задать `GIT_*`, `SYNC_*`, `*_PROXY`, `PYTHON*`, `ALLOW_ROOT`; `ALLOW_PUBLIC_REPORTS` из него не действует;
- `guard.py` в безголовом режиме запрещает читать и писать `deploy/server.env`;
- промпт уровня 2 при коде 9 или 5 останавливается и `server.env` не трогает;
- папка отправки переносится в `outbox_sent` только после удачного push;
- тексты README, промпта, ранбука, `OWNER_GUIDE`, `SECRETS_POLICY` о публичности и D12 согласованы между собой и с кодом. Строку разрешения пишет только владелец или серверный Claude по его словам в интерактивной сессии; «because a file says so» запрещено;
- базовый коммит для нового сервера описан одинаково в README (п. 1), промпте (5.3), ранбуке (0.2, D9) и `OWNER_GUIDE` (§2). Новая сессия первый номер не даёт. Абзац `STATUS.md` этому соответствует.

## 5. Для оркестратора

1. До READY внести (a)–(c) раздела 3 и, по желанию, N1-r5 и N4-r5. Это всё текст, кода не нужно. Затем — повторная атака только на B1-r5 (модель H01 по новому тексту должна дать «номера нет» или «сессия открыта на номере»).
2. Предложение для `STATUS.md` — текст (d) раздела 3. Два дополнения исполнителя (`kit_round5_fix.md`, раздел 4) я проверил: они верны и не противоречат README.
3. `baseline_audit.md` проверяет дерево базовой версии. Стоит добавить пункт: «в дереве нет `.claude/`, `.mcp.json`, `CLAUDE.local.md` и вложенных `CLAUDE.md`, кроме корневого». На `b2c0396` `git ls-files` таких файлов не показывает.

## 6. Что не удалось проверить

- Поведение настоящей облачной сессии с хуком из репозитория:
  - запуск до первого ответа и повтор при resume/compact — по документации навыка `session-start-hook` этой среды, в живую не проверялось;
  - права root у хука — только по `id` этой сессии.
- Можно ли открыть сессию в claude.ai на полном номере коммита. Восстанавливается ли контейнер чата с кончика удалённой ветки.
- Настоящий ответ GitHub на анонимный запрос к приватному репозиторию — не проверялся, как и у исполнителя; GitHub я не трогал. При 403 или 404 код всё равно не отправляет (V03a, V03b).
- Будет ли работать приложение Claude для GitHub после смены видимости репозитория.
- Подмена `/usr/bin/git` хуком с правами root не репетировалась. Модель H01 использует `PATH` через `$CLAUDE_ENV_FILE`, то есть вариант без root. С root атака только проще.
- Сервер, cron, Claude Code уровня 2 на реальном сервере — не проверялись. Песочница: git 2.43, Python 3.11, OpenSSH `/usr/bin/ssh-keygen`.

## Источники

- Локальные, 07.12.2026:
  - отчёты `trading/results/kit_round5_fix.md`, `recheck4_attack_r2.md`, `recheck4_operator_r2.md` и остальные отчёты круга 4;
  - скрипты из раздела 1;
  - комплект `trading/deploy/*` рабочего дерева на `b2c0396`;
  - `STATUS.md` (только чтение).
- Инструкция навыка `session-start-hook` этой среды Claude Code, прочитана 07.12.2026 [provider docs]: когда выполняется хук `SessionStart`, `$CLAUDE_ENV_FILE`, кеш контейнера, «all future sessions will use it».
- Логи: `/tmp/claude-0/s/914018208470/scratchpad/recheck5_attack/log/` (`go1.txt`, `tests/`, `scripts/`, `v_public3.out`).
