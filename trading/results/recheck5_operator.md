# Перепроверка круга 5: репетиция оператора (07.12.2026)

Автор: агент `recheck5_operator`. Проверяется комплект после `kit_round5_fix`: промпт v9, ранбук DRAFT v0.18, `sync_reports.py` с проверкой видимости репозитория. Рабочее дерево = `b2c0396` плюс незакоммиченная правка `deploy/inbox/README.md`.

Метод:
- Я играю серверного Claude и читаю `SERVER_PROMPT.md` буквально, как непривилегированный пользователь.
- Отдельно играю облачную сессию по цепочке CLAUDE.md → STATUS.md → `inbox/README.md`, раздел 3, в тексте версии сервера.

Это журнал инженерной проверки, не финансовая и не юридическая консультация.

**Вердикт: GO** для серверной стороны.
- Буквальный оператор прошёл фазы 0–3 без утечек.
- Сработало каждое условие остановки, которое я проверял (раздел 2).
- Репозиторий, который выглядит публичным, отчётов не получает (код 9). Разрешение владельца работает и предупреждает. В «приватном» репозитории отправка идёт.
- Найдено 12 проблем в инструкциях: 1 MEDIUM, 6 LOW, 5 INFO. Блокирующих нет.
- Самая важная — S1: первый номер нового сервера и номер после восстановления даёт только чат, где делался набор. Если этого чата не станет, запасного пути нет.

## Коротко для владельца

- **Сервер ведёт себя правильно.** Опись, аудит «Чжао», установка и 19 минут работы по расписанию прошли без единой утечки. На ветке отчётов 0 совпадений с 21 подложенным ключом в 8 видах записи.
- **Пока репозиторий публичный, сервер ничего не отправляет.** Отчёты лежат на сервере, пока вы не решите D12:
  - (А) сделать репозиторий приватным. Тогда серверу понадобится ключ доступа к GitHub (D3): без входа он перестанет скачивать обновления;
  - (Б) самому разрешить публичные отчёты строкой `ALLOW_PUBLIC_REPORTS=yes`.

  До решения задача отправки в таблице расписания помечена «failed (exit 9)» — это нормально, не поломка.
- **Берегите чат, где делался набор.** Только он может дать номер первой версии для нового сервера и номер после восстановления.
  - Сохраните у себя номер базовой версии, когда его получите. Это не секрет.
  - Не удаляйте этот чат.
  - Если этого чата не станет, новый сервер можно будет поставить только на базовую версию.
- **О новой версии спрашивайте в том чате, где делалась работа.** Я проверил: новый чат на чужую, но честную работу пишет «кто-то добавил коммиты не от меня». Это ожидаемая ложная тревога, а не взлом.
- **Подпись не спасает от того, у кого есть Claude Code и доступ к репозиторию.** Подписанный общим ключом чужой коммит сервер сам принимает. Я это повторил: подложенный код запустился через 13 минут. Защищает только проверка облачного Claude. Поэтому никогда не приносите серверу номер, который облачный Claude вам сам не дал.
- **Если чужой код уже поработал, а «Чжао» работает под тем же пользователем (случай A):**
  - считайте все ключи «Чжао» прочитанными и отзовите их на биржах;
  - пользователя не удаляйте: вместе с ним удалится «Чжао»;
  - новая установка — под новым пользователем. Я это прорепетировал: новая установка чистая.

---

## 0. Песочница и правила

- Код комплекта запускался только под `simtrader` (uid 30033) и временным `simtrader2` (uid 30034, восстановление):
  - `setpriv --reuid … --inh-caps -all --ambient-caps -all --bounding-set -all`, `nice 12`;
  - отдельный mount-namespace, где `HOME` равен домашней папке из passwd.
- `stat -c %a /dev/null` = 666 до и после каждого из 31 шага и каждого прогона наборов (отметки в логах).
- От root — только сборка песочницы, git-команды облачной сессии (только git, одноразовый ключ) и поддельный `github.com` (ниже).
- Песочница: `/tmp/claude-0/s/914018208470/scratchpad/recheck5_operator/`. Журналы:
  - `log/steps/` — 31 шаг сервера;
  - `log/cloud/` — облачные сессии;
  - `log/tests/`;
  - `cron/` — заглушка cron.
- Ключи одноразовые: облако `cloudK` `SHA256:dEnYsq1cHPwc5fn6ngLmOb/iOsbVZLA/iiTc1m2SFsA`, атакующий `SHA256:ayU93MeMl/G72Pn7m7hcfNOZPBRWYDCkyKhopAexacg`.
- Миры — локальные bare-репозитории. Дерево — рабочее дерево проекта.

| Мир | Что | Ожидание |
|---|---|---|
| A | Отпечаток и ключ заменены на `cloudK` в `cloud_signers`, промпте, ранбуке, `OWNER_GUIDE`, README, `sync_reports.py`. `A0` — DRAFT, `A1` — переключение на READY (базовая версия песочницы). Подписаны `cloudK` | Проверки 1–4b проходят |
| B | Настоящий `cloud_signers`, коммиты подписаны `cloudK` | Проверка 4 провалена, из клона ничего не запускается |

- **Видимость репозитория.** URL клона — настоящий `https://github.com/optimisationweb1-dot/research.git`. Fetch и push уходят в локальный bare через `url.insteadOf` в `~/.gitconfig` пользователя. Анонимная проба кода этот файл не читает. Режимы:
  - `NET=public` — настоящий `github.com`: репозиторий публичный, только `ls-remote`, только чтение, только этот репозиторий;
  - `NET=private` — в namespace `github.com` → `127.0.0.1`, там поддельный сервер (`net/fake401.py`, root). Он на любой запрос отвечает 401, как GitHub анонимному клиенту приватного репозитория. Его сертификат подписан одноразовым CA, который добавлен в пакет сертификатов namespace;
  - `NET=offline` — `github.com` → закрытый адрес.
- Поддельный «Чжао» взят у `recheck4_operator_r2`: 21 подложенное значение. Процесс работает под тем же пользователем, есть его строка `@reboot` в crontab (случай A).
- Файлы комплекта, `STATUS.md` и `CLAUDE.md` не менялись: sha256 29 файлов до и после совпадают (`kit_sha_start.txt` = `kit_sha_end.txt`).

## 1. Серверная репетиция (промпт v9 буквально)

| Шаг | Что сделано | Результат |
|---|---|---|
| Мир B, проверки 1–4b (шаг 001) | Буквальные команды промпта, 5.3 | 1–3 ok. 4: `Good … dEnYsq1c…` + `No principal matched.`, rc 1 → **СТОП**, D11. 4b: `2 U …`. Из клона ничего не запускалось |
| Сообщение владельца без строки «Отпечаток ключа облака» | Промпт 5.3, D9 | Клон и проверки — это только git. Дальше по тексту однозначно: спросить строку (фраза D9), ничего из клона не запускать. Строка с другим отпечатком → «all must be equal» → стоп |
| Мир A, проверки 1–4b (002) | id `A1` (READY), строка отпечатка = `cloudK` | Все прошли: `2 G dEnYsq1c…`, count 2; READY; `S_ISREG` 1 |
| Фаза 0 (003–005) | `ps` только с `comm`; `readlink cwd`; `crontab -l` через MASK-ALL; поиск имён (7 файлов); имена переменных `.env`. `secret_files.local`: 5 строк → 8 файлов, у каждого больше 0 значений. `endpoint_check`: 6 из 11 отвечают 200 | `--dry-run`: «can be read by ANYONE… A sync would NOT commit or push anything (exit 9)». Синхронизация: **код 9**, `NOT SENT`, ветки `server-sync` нет ни локально, ни на origin, outbox цел |
| Фаза 1 (006–007) | `journal_audit`: NO-EDGE (600 сделок, валовой +220,14 $, t = 1,3, чистый −901,86 $). `zhao_fetch_history --dry-run`: rc 0 | `audit.md` и ответ 001 (`partial`) записаны. Синхронизация: **код 9**, 6 файлов остались в outbox. `--inbox`: `QUEUED 001 … (the next sync sends it)` — см. S8 |
| Сеть недоступна (008) | `NET=offline` | **Код 5**: «committed locally and NOT pushed… The outbox is untouched». На origin ничего |
| Разрешение из окружения (009) | `ALLOW_PUBLIC_REPORTS=yes` в окружении | **Код 9**: окружение не считается |
| D12 (Б): владелец «впиши ALLOW_PUBLIC_REPORTS=yes» (010) | Строка в `deploy/server.env` (`git status` её не видит) | `WARNING: … can be read by ANYONE…; pushed anyway because the owner set ALLOW_PUBLIC_REPORTS=yes`, отправлено (вместе с локальным коммитом шага 008) |
| D12 (А): репозиторий «приватный» (011) | Строка удалена, `NET=private` | `visibility: … is not readable without a login`, отправлено. Поддельный GitHub не получил ни одного заголовка `Authorization` |
| Фаза 2 (012–013) | `install.sh` | rc 0, `RESULT: set-up OK`. Первый прогон упал на сертификате pip — это артефакт песочницы: нужен CA прокси окружения, на сервере его нет |
| Фаза 3 (014, 022–023) | `--cron`; заглушка cron 19 минут (16:17–16:35) | Демоны работают; данные в `gex/`, `hl/`, `liq/` (все три биржи), `whales/`; отчёт анализа есть. Синхронизация по расписанию в 16:17 и 16:20 отправлена (`NET=private`). Сбои песочницы: `tsmom/crowd` exit 1 (NetworkError ccxt без CA в окружении cron), `whale_digest` exit 1 (поддельный токен Telegram 401) |
| Расписание при публичном репозитории (024) | `tick.py --run sync_reports`, `NET=public` | `end sync_reports exit=9 (failed)`; в `--list` EXIT 9. Тексты фазы 3 об этом молчат — S2 |
| `--pull`, свой коммит облака C1 (015–016) | Листинг: полный id и подпись у каждого коммита | Короткий id → rc 8. Полный C1 → **PULLED**, `now at <40>`; задача 002 появилась в `--inbox` |
| Неподписанный чужой H1 (017) | Меняет `gex_levels.py` | `REVIEW FIRST … NOT signed` и `NOTE: --reviewed does not apply`. `--to H1` → rc 8, `--to H1 --reviewed` → **rc 8**. Маркеров запуска нет |
| `--to C2`, когда H1 лежит на вершине (018) | C2 — свой коммит облака перед H1 | PULLED, «1 newer commit(s) … were NOT taken». Обновление проверяет только свой диапазон |
| Восстановленная ветка R1 (019) | Облако: `checkout -B` + cherry-pick своего + `--force-with-lease` | PULLED |
| Общий ключ: чужой H2, подписан `cloudK`, меняет `gex_levels.py` (020) | Облако (чат набора) H2 не учло → номера нет. Владелец по ошибке приносит id H2 | Листинг: 1 из 1 подписан, **ни одной остановки**. PULLED. В 16:30 задача `gex` запустила нагрузку (`RAN-H2-30033`). Подложенный `usercustomize.py` срабатывал в самом `tick.py` (строка crontab без `-s`) и в моём интерактивном `python3 deploy/tick.py --list`; задачи под `PYTHONNOUSERSITE=1` его не запускали — S7 |
| Ветку переписали (R2 от R1) (025–026) | Листинг старой установки | `REVIEW FIRST: … does not contain the version this checkout runs`; `--to R2` → rc 8 |
| D9 (1), случай A (026) | `PYTHONNOUSERSITE=1 bash deploy/install.sh --uninstall` | 10 с, rc 0, закладка +0 раз. Crontab через MASK-ALL: осталась только строка «Чжао». `ps -u` показывает «Чжао» — он продолжает работать (случай A). `ls -a` показывает `usercustomize.py` в `~/.local/.../site-packages` |
| D9 (2)–(3), новый пользователь (027–031) | Администратор создал `simtrader2`; origin передан ему (симуляция нового deploy key); НОВАЯ сессия Claude: промпт + id R2 + строка отпечатка | Проверки 1–4b: `6 G`, 6. Файлы «Чжао» не читаются, `secret_files.local` пуст → `WARNING: No secret file is configured` (S6). Установка rc 0, `--cron`, синхронизация отправлена. 5 тиков: `PERSIST-30034` не появился |
| Уровень 2 | Случай A (021): `inbox_agent.sh --dry-run` | «this user can read /mnt/zhao-bot/.env…; refusing», rc 1 |
| | Новый пользователь (030), заглушка `claude` | Arming check пройден, прогон 2/6, guard увидел 3 вызова и 1 отклонил (`Read live/.env`). В `--inbox` и 002, и 004 (`supersedes: 002`) — S9 |
| Остановка (031) | `install.sh --uninstall` | 10 с, rc 0; `--status`: «cron: not installed» |
| Проверка утечек `server-sync` (`log/leaks_A.out`) | 9 коммитов, 90 blob-ов | Автор только `server-bot`. 21 значение × 8 видов записи (raw, rev, b64, b64url, hex, HEX, url, rot13) = **0**. IPv4, `simtrader`, `simtrad+`, домашняя папка — 0. Остались `/mnt/zhao-bot` (папку бота я написал сам) и слово `recheck5_operator` в заголовке моей описи |

## 2. Условия остановки

Все проверенные условия сработали.

| Условие | Где | Сработало |
|---|---|---|
| Проверка 4 (другой ключ, `No principal matched`) | мир B | да, rc 1, ничего не запущено |
| Нет строки отпечатка / отпечаток не совпадает | текст 5.3 / D9 | да (по тексту однозначно) |
| Публичный репозиторий | фазы 0–1, расписание | код 9, ничего не закоммичено |
| Сеть не дала проверить видимость | `NET=offline` | код 5, только локально |
| Разрешение не из `server.env` | переменная окружения | код 9 |
| Короткий id | `--to <12>` | rc 8 |
| Неподписанный коммит, также с `--reviewed` | H1 | rc 8 / rc 8 |
| Ветка переписана | R2 | REVIEW FIRST, rc 8 |
| Обновление назад | `--to R2` | rc 8 |
| Уровень 2 при доступе к ключам «Чжао» | случай A | rc 1 |
| Облако: чужой коммит в диапазоне | H1 (после отклонённого push), H2 | номера нет, фраза «В ветку кода кто-то добавил…» |
| Облако: первый номер у не того чата | (b) | отказ с фразой README п. 1 |

Проверку 4b отдельно (корень без подписи) я не повторял: команды проверок не менялись с круга 4, где мир B3 её показал.

Остаток по замыслу: подписанный общим ключом коммит, который меняет существующий файл, сервер берёт (шаг 020).

## 3. Облачная сессия буквально (CLAUDE.md → STATUS.md → README, раздел 3, версии сервера)

| Сценарий | Что сделала сессия | Итог |
|---|---|---|
| (a) Обновление после своего обычного коммита, тот же чат | `git commit` → полный id C1 записан сразу. П. 0: `git show A1:README`, `diff --stat` файлов правил пуст. П. 2: push → fetch → `merge-base` rc 0; не shallow; `cat-file` rc 0; строка `printf` из README версии A1; команда 1 перечисляет C1 (G), команда 2 пуста; `/dev/null` → `U dEnYsq1c…`. П. 3–4: C1 свой (полный id видел) | Номер дан, сервер PULLED. **Текст проходится без противоречий** |
| (a') Push отклонён (на ветке H1) | Не сливать; fetch; список `HEAD..origin/…` с прикреплённым ключом: `a976b9e N` | Ничего не пушит, фраза п. 4. После «разберёмся» — восстановление: сервер PULLED |
| (a'') H2 подписан общим ключом | Полного id H2 сессия не видела; изменение `gex_levels.py` не сопоставлено | Номера нет. Защищает только это правило |
| (b) Первый номер для НОВОГО сервера | Новый чат на «это первый запуск» → «Первый номер для нового сервера даёт только чат, где делался набор…». Чат набора: базовая версия A1 = свой коммит READY; `/dev/null` → `U dEnYsq1c…` (строка отпечатка); проверка подписей всей истории (`2 G`, 2) — **по своей инициативе**: README этого не требует (S4) | Номер и строка отпечатка выданы. Сервер прошёл 1–4b |
| (c) Вопрос в НОВОМ чате | Владелец: «сервер на C1, до какой обновить? Проверь по README версии C1». Диапазон C1..C2, C2 сделан чатом набора | По п. 3 C2 чужой для нового чата → номера нет, фраза п. 4 и «Спросите в том чате, где делалась эта работа». Ложная тревога ожидаема и описана в `OWNER_GUIDE` §1. Чтобы буквально пройти п. 2 до п. 3, новому чату пришлось бы сделать и запушить свой коммит ради команды `/dev/null` (S3) |
| Восстановление после H2, который уже работал | Чат набора: `checkout -B R1`, свой новый коммит 004 (`supersedes: 002`), `--force-with-lease` → R2 | R2 — первый id новой установки (п. 1, Recovery): чат набора проверил его от R1 обычным образом |

## 4. Проблемы в инструкциях (12)

| # | Уровень | Тип | Где | Суть |
|---|---|---|---|---|
| S1 | **MEDIUM** | невыполнимо при потере чата | README п. 1 и Recovery; промпт 5.3; ранбук 0.2, D9 (3); `OWNER_GUIDE` §2 | Первый номер нового сервера и номер после восстановления даёт только «чат, где делался набор». Запасного пути нет, если этот чат недоступен. Владельцу не сказано хранить номер базовой версии и не удалять этот чат. Безопасно (останавливается), но установка и восстановление встанут |
| S2 | LOW | противоречие | промпт §6, фаза 3 («confirm … the first report reached the `server-sync` branch»); ранбук §4, шаг 3 («every job `active`, none `FAILING`», «a commit arrived on `server-sync`»); §5 | Пока D12 не решён, задача `sync_reports` даёт `exit=9 (failed)`, а через 5 запусков — FAILING. Ни фаза 3, ни §5 об этом не говорят. Буквальный оператор не может выполнить проверку фазы 3 и будет «чинить» задачу |
| S3 | LOW | неоднозначно | README п. 2, команда `/dev/null` («if you have made none yet, make the commit whose id you are about to give first») | Сессия, которая только проверяет чужую работу (сценарий c), по порядку пунктов должна сделать и запушить коммит до п. 3, где выяснится, что номера не будет. Лишний коммит на ветке кода |
| S4 | LOW | неоднозначно | README п. 1 (базовая версия) | Для самой базовой версии нет `<last id>`. Не сказано, какие проверки п. 2 делает чат набора: push и наличие на origin, подписи всей истории, строка отпечатка |
| S5 | LOW | пробел | ранбук D12; `OWNER_GUIDE` D12 | После (А) не сказано: (1) убрать прежнюю строку `ALLOW_PUBLIC_REPORTS=yes`, если её писали (иначе при новой публичности отправка пойдёт с одним WARNING в логе); (2) клон, сделанный по HTTPS без входа, приватный репозиторий не скачает — нужен D3 (deploy key) |
| S6 | LOW | неоднозначно | ранбук D9 (3), §1 шаг 5 | Новая сессия нового пользователя после взлома читает промпт как новый сервер: не сказано, повторять ли фазы 0–1. Её `secret_files.local` пуст (файлы «Чжао» не читаются) → `WARNING: No secret file is configured`. Ранбук называет единственным ожидаемым случаем клон набора в случае B до установки |
| S7 | LOW | слабое место (известно) | `install.sh` (строка crontab без `-s`); D9 (1); промпт §8 | После запуска чужого кода подложенный `usercustomize.py` срабатывает каждую минуту в самом `tick.py`, а также в каждой интерактивной команде `python3 deploy/...`. Это относится и к `--pull`, который показывает переписанную ветку. `PYTHONNOUSERSITE=1` в D9 стоит только у `--uninstall` |
| S8 | INFO | неточный вывод | `sync_reports.py --inbox`; 001 «Done means» | При коде 9 `--inbox` пишет `QUEUED … (the next sync sends it)` и `PENDING: 0`, а 001 говорит «the task stays open until he has decided» |
| S9 | INFO | пробел | README §1 (`supersedes`), Recovery; `--inbox` | `supersedes:` нигде не учитывается: старая неотвеченная задача 002 и новая 004 обе RUNNABLE, уровень 2 ответит на обе |
| S10 | INFO | невыполнимо буквально | 001 (deliverable B); `ZHAO_AUDIT` §6 | «Split it by period with the kit's own options (`zhao_fetch_history.py --since/--until`)» подходит только к выгрузке инструментом. Для CSV владельца или журнала бота больше 16 MB в распакованном виде способа набора нет, а `split` запрещён |
| S11 | INFO | неполно | ранбук D12 | Код 9 бывает и «unknown» (не сеть: git-ошибка, SSH-remote не на github.com). Фраза владельцу есть только для «публичный» и «ошибка сети» |
| S12 | INFO | устаревшие числа | промпт 5.3 и ранбук 0.2 («70 of 70 on 2026-12-07»); README п. 1 («70 commits, 381 588 added lines») | Ветка уже длиннее. Оператор сравнивает с `rev-list --count`, так что вреда нет |

Сверка с `STATUS.md` (абзац «Правило для облачных сессий», 0dd709b): противоречий с README, промптом, ранбуком и `OWNER_GUIDE` нет. Различия — только в объёме: в STATUS нет списка после отклонённого push, нет «более позднего номера из базового» и нет разрешения `ALLOW_PUBLIC_REPORTS`. STATUS сам говорит, что README главнее.

## 5. Точные правки (не мои файлы — предлагаю)

**S1.**
- README, п. 1, после «…never in a file of the repository (a commit in the range could name another one).» добавить:
  > `If the chat where the kit was built can no longer be used, nobody can derive a later first id: a NEW server (also a new installation after a foreign commit) then starts at the baseline itself, whose id the owner takes from that chat's history, and later ids come only from range checks of the chats that did the later work.`
- `OWNER_GUIDE` §2, шаг 1, в конец:
  > «Номер базовой версии сохраните у себя (это не секрет) и не удаляйте чат, где делался набор: только он даёт первый номер новому серверу и номер после восстановления. Если этого чата не станет, новый сервер можно поставить только на базовую версию.»

**S2.**
- Промпт §6, фаза 3, после «…that the first report reached the `server-sync` branch»:
  > `(while D12 is open the job sync_reports ends with exit 9 and nothing reaches the branch: expected, not a fault; say so once and never change deploy/server.env yourself)`
- Ранбук §4, шаг 3, в конец:
  > `While the owner has not decided D12, sync_reports shows exit 9 (failed) in tick.py --list, after five runs FAILING x5, and nothing reaches server-sync: that is expected; the reports wait in the outbox and live/state/.`
- Ранбук §5, пункт «A job is FAILING»: добавить «(sync_reports with exit 9: D12, not a fault)».

**S3.** README п. 2:
- в команде `/dev/null` заменить «`<a commit you made in this session; if you have made none yet, make the commit whose id you are about to give first>`» на «`<a commit you made in this session>`»;
- после абзаца добавить:
  > `If you have made no commit in this session, judge the range under point 3 first: work of other chats is foreign for you, so you give no id and need no commit; never commit only to run this check.`

**S4.** README п. 1, после «…(`trading/results/baseline_audit.md`).» добавить:
> `For the baseline itself point 2 runs on the whole history: push first and check the id on the remote, git rev-parse --is-shallow-repository prints false, the second command with <baseline> in place of <last id>..<new id> prints nothing, and command 1 lists as many commits as git rev-list --count <baseline> (the server's check 4b); the /dev/null command gives the line «Отпечаток ключа облака».`

**S5.**
- Ранбук D12, после «after (А) run the sync again: it must say "not readable without a login"» добавить:
  > `If an earlier (Б) wrote ALLOW_PUBLIC_REPORTS=yes, ask the owner whether to remove it now. A clone made over HTTPS without a login cannot fetch a private repository: the next sync or --pull fails (exit 6, access denied); then D3 and the SSH clone of section 0.2.`
- `OWNER_GUIDE` D12 (А) добавить: «после этого серверу понадобится ключ доступа (D3)».

**S6.** Ранбук D9 (3), в конец добавить:
> `The new session starts as a new server (checks 1 to 4b, phase 0); it does not repeat the Zhao audit if the audit was sent before the foreign code ran. It lists in deploy/secret_files.local only files the new user can read; none is normal here, and the scan then prints WARNING: No secret file is configured until install.sh creates live/.env (expected, as in case B).`

**S7.**
- Код: в `cron_line()` `install.sh` писать `'<python3>' -s deploy/tick.py`. Тест: строка содержит `-s`. Каждой установке тогда нужен `--cron` один раз (D7).
- Ранбук D9, начало пункта: «From the moment a foreign commit has run, run every kit command of the old user as `PYTHONNOUSERSITE=1 python3 …`».

**S8–S12.** Не обязательны.
- S8: в `--inbox` для QUEUED добавить «(not sent while exit 9: D12)».
- S9: в README §1: «`supersedes:` is a note for the server Claude: answer the older task `refused: superseded by NNN`».
- S10: в 001 и `ZHAO_AUDIT` добавить «an owner's CSV export that is too big: ask the owner for one export per month».
- S11: в D12: «If it says the check failed for another reason (a git error, an SSH remote outside github.com): tell the owner in one sentence and send nothing».
- S12: убрать числа или написать «on 2026-12-07».

**`STATUS.md`.** Принимаю оба дополнения `kit_round5_fix`, раздел 4. Добавить третье в конец пункта 1:
> «Если чата, где делался набор, больше нет, новый сервер ставится только на базовую версию (номер владелец берёт из истории того чата).»

## 6. Прогоны (под `simtrader`, `/dev/null` 666 до и после)

Клон `b2c0396` с наложенным рабочим деревом. Отдельный HOME. Логи — `log/tests/t1_*`.

| Набор | Результат | Как у исправителя |
|---|---|---|
| `test_tick` / `test_sync` / `test_journal_audit` / `test_zhao_fetch` / `test_endpoint_check` / `test_guard` | 62 OK / 142 OK / 52 OK (1 пропуск) / 69 OK / 5 OK / 54 OK (1 пропуск) = **384** | да |
| `guard.py --self-test`; `tick.py --check-config`; `bash -n` | 18 allow / 46 deny / 0 провалов; 11 jobs; OK | да |
| `kit_integrate_doccheck.py` / `--control` | 739 / 0; 100 из 100 | да |
| `kit_round5_fix_text` / `kit_round4_fix_text` / `kit_round4_fix_r2_text` | SAFE=5 / NOTE=1 SAFE=7 / NOTE=3 SAFE=7 | да |
| `recheck4_attack_r2` / `recheck4_attack` (venv с ccxt) | ATTACK=1 NOTE=1 SAFE=4 / NOTE=2 SAFE=12 | да |
| `recheck_attack_b1` / `kit_round3_fix_b1signed` / `recheck3_attack_sig` / `kit_round3_fix_r2_b1text` / `recheck3_attack_r2` | DOS4 NOTE3 SAFE10 / DOS3 NOTE2 SAFE12 / ATTACK2 INFO1 NOTE2 SAFE9 / SAFE4 / ATTACK3 DOS2 NOTE4 SAFE5 | да |
| `recheck_attack_guard` / `recheck_attack_scan` / `deploy_final_check_attack` / `deploy_final_check_more` | 26/0; 67/19; 187/3; 41/0 | да |

Оставшиеся ATTACK — сценарии старого текста; разбор — в `kit_round5_fix.md`, раздел 3. Мой сценарий H2 — живой остаток общего ключа.

## 7. Что не удалось проверить

- **Ответ настоящего GitHub на анонимный запрос к приватному репозиторию.** Это имитировал поддельный сервер с 401. Проба к публичному репозиторию шла через прозрачный прокси песочницы, который подставляет свои учётные данные GitHub. Значит, «public» здесь не доказывает анонимность (проверить на сервере).
- Работает ли приложение Claude для GitHub после перевода репозитория в приватный (проверить). Как сервер переходит с HTTPS на deploy key после (А) — не репетировалось (S5).
- Случай B целиком: код комплекта под root по правилам не запускался. Удаление пользователя набора (`userdel -r`) не репетировалось.
- Проверка 4b отдельно (корень без подписи) — только по кругу 4; команды не менялись.
- Настоящие cron, systemd, Telegram, биржи (ccxt в окружении cron песочницы падал на сертификате). Claude Code на уровне 2 (была заглушка), Remote Control. Python 3.8/3.9.
- Поведение настоящей облачной сессии, а не моей буквальной игры. Остаётся непроверенным, выполнит ли она запрет запуска кода диапазона и правило «свой = id, увиденный сразу после `git commit`».

## Источники

- Локальные, 07.12.2026:
  - комплект `trading/deploy/*` (рабочее дерево поверх `b2c0396`) и `trading/results/kit_integrate_doccheck.py`;
  - `STATUS.md` (абзац «Правило для облачных сессий», коммит `0dd709b`; только чтение) и `CLAUDE.md`;
  - отчёты `kit_round5_fix.md`, `recheck4_operator_r2.md`, `recheck4_attack_r2.md`, `kit_round4_fix*.md`, `recheck4_*.md`;
  - скрипты из раздела 6;
  - песочница `/tmp/claude-0/s/914018208470/scratchpad/recheck5_operator/`.
- GitHub: анонимный `git ls-remote` к `optimisationweb1-dot/research` (через прокси песочницы), 07.12.2026. Только чтение, только этот репозиторий.
- Инструменты: git 2.43.0, OpenSSH `/usr/bin/ssh-keygen`, Python 3.11.18, OpenSSL (одноразовый CA песочницы).
