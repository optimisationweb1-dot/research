# Перепроверка круга 5, второй проход, глазами атакующего (07.12.2026)

Автор: агент `recheck5_attack_r2`, независимый атакующий. Проверяется заявление `kit_round5_fix_r2`: «B1-r5 закрыт текстом и двумя проверками на сервере, остаток один (Y03b)». Объект — комплект `trading/deploy/*` рабочего дерева поверх `b2c0396` (промпт v10, ранбук DRAFT v0.19). Файлы комплекта я не правил; ниже точные тексты замен. Это инженерная проверка, не финансовая и не юридическая консультация.

## Вердикт: NO-GO

Блокирует один новый пункт — **B1-r5r2**. Его модель — K02 (раздел 3).

Текст круга 5 обещает: сессия, открытая на полном номере версии сервера, чиста, и её проверке можно верить. Но хуки Claude Code берутся из рабочей папки, а не из коммита. Инструкция платформы прямо говорит, что среда (environment) может хранить рабочую папку и кеширует состояние контейнера после хуков.

Отсюда атака, для которой нужен только доступ на запись в GitHub, без сессии Claude Code:
1. Атакующий кладёт хук в ветку по умолчанию — там обычно открываются новые сессии.
2. Хук срабатывает один раз в любой обычной сессии владельца.
3. Он оставляет в сохранённой рабочей папке свой код.
4. Позже сессия, открытая строго по правилам (на полном номере, с фразой владельца), вписывает полезную нагрузку в свой собственный подписанный коммит.
5. Числа коммитов и файлов совпадают, REVIEW FIRST нет, сервер обновляется.

В модели (под simtrader) нагрузка дошла до сервера.

Насколько это реально, зависит от того, переносит ли платформа рабочую папку или контейнер между РАЗНЫМИ сессиями одной среды. Вживую это не проверено, поэтому в модели итог помечен COND. Но README и `OWNER_GUIDE` дают безусловное обещание, а об этой возможности не сказано ни слова. По той же мерке, по которой B1-r5 признан блокирующим, это блокирует.

Исправление — текст плюс одно действие владельца (раздел 3).

Остальное из заявления подтвердилось:
- все тесты и скрипты дают ровно заявленные цифры (раздел 1);
- новый код REVIEW FIRST «внутри диапазона», проверка всех адресов push и убийство дерева процессов работают;
- проверка публичности не пропускает учётные данные и при сомнении не отправляет. Новые обходы через `insteadOf` с паролем и `ext::` тоже SAFE;
- остаток Y03b описан честно, но K02 делает его достижимым без ошибки владельца.

Не блокируют: N1-r5r2…N5-r5r2 (раздел 4).

## Что важно знать владельцу (простыми словами)

- **Сервер пока не отправляет ничего в публичный репозиторий.** Перед отправкой он проверяет без пароля, видит ли репозиторий посторонний. Если видит — отчёт остаётся на сервере. Включить отправку коммитом нельзя; это снова проверено.
- **Новая находка.** Достаточно, чтобы кто-то с доступом на запись к вашему GitHub положил в ветку по умолчанию файл настроек Claude, а вы потом открыли там любую обычную облачную сессию. Тогда этот файл может оставить код в «среде» облачных сессий. Возможно, этот код сработает и в следующих сессиях, даже если вы откроете их строго на номере версии сервера. Тогда облачный Claude честно даст номер, а в его собственный коммит уже будет вписан чужой код. Подпись коммита этому не мешает: коммит подписывает ваша же сессия.
- **Сделает ли платформа так на самом деле — не проверено.** В её инструкции сказано, что среда может хранить рабочую папку и состояние контейнера.
- **Что делать:**
  - для проверки номеров (и для работы, которая идёт на сервер) заведите в claude.ai отдельную среду (environment) только для этого;
  - в ней открывайте сессии только на полном номере версии сервера и никогда на ветке. Как создать среду и открыть сессию на номере — проверить;
  - пока этого нет, номер берите только в чате, где делался набор.
- **Сейчас чисто.** В репозитории всего две ветки (проверено 07.12.2026 около 17:25 UTC). Во всей их истории нет ни одного файла настроек Claude, кроме обычного корневого `CLAUDE.md`.
- **Если сервер напишет REVIEW FIRST про файл Claude «внутри диапазона»** («added or changed by a commit INSIDE this range»):
  - не обновляйте;
  - не спрашивайте ту сессию, которая дала номер: она могла сама запустить этот файл;
  - попросите проверку в новой сессии на точной версии сервера.

## 0. Метод

- Весь код комплекта и все сценарии запускались под `simtrader` (uid 30033):
  - запуск через `setpriv --reuid simtrader --regid simtrader --init-groups --inh-caps -all --ambient-caps -all --bounding-set -all`, `nice 12`, в своём mount-namespace;
  - помощники `as-sim.sh`, `sync.sh`, `run_suites.sh`, `run_scripts.sh` скопированы у `kit_round5_fix_r2`, изменено только `S=`;
  - песочница: `/tmp/claude-0/s/914018208470/scratchpad/recheck5_attack_r2/`;
  - копия `srv/` с наложенным рабочим деревом; все файлы комплекта сверены с рабочим деревом через `cmp`, различий нет.
- `stat -c %a /dev/null` = 666 до и после каждого прогона (все отметки в логах — 666).
- Под root делались только:
  - сборка песочницы и чтение файлов;
  - `git fetch` из `/home/user/research` в клон песочницы;
  - один `git ls-remote https://github.com/optimisationweb1-dot/research` (только чтение, единственный разрешённый репозиторий).

  Других обращений к GitHub не было: ни к другим репозиториям, ни к поиску.
- Не правил: файлы комплекта, `STATUS.md`, `CLAUDE.md`, `trading/live|tools|research|strategies/*`. Коммитов и push не делал.
- Мои файлы:
  - `results/recheck5_attack_r2.py` — сценарии K01–K04;
  - этот отчёт;
  - `results/recheck5_attack_r2_progress.md`.
- Логи:
  - `log/go1_suites.txt`, `log/tests/go1_*` — тесты;
  - `log/go1_scripts.txt`, `log/scripts/go1_*` — скрипты;
  - `log/k_run1.txt` — новые сценарии.

## 1. Повторные прогоны (заявление исполнителя)

| Прогон (под simtrader, 17:20–17:26) | Заявлено | Получено |
|---|---|---|
| test_tick / test_sync / test_journal_audit / test_zhao_fetch / test_endpoint_check / test_guard | 63 / 148 / 52 (1 skip) / 69 / 5 / 54 (1 skip) OK | то же, 391 OK |
| guard `--self-test`; `tick.py --check-config`; `bash -n` | 18/46/0; 11 jobs; OK | то же |
| doccheck / `--control` | 767/0; 125/125 | 767/0; 125/125 |
| recheck_attack_b1 / kit_round3_fix_b1signed | DOS4 NOTE3 SAFE10 / DOS3 NOTE2 SAFE12 | то же |
| recheck3_attack_sig / kit_round3_fix_r2_b1text | ATTACK2 INFO1 NOTE2 SAFE9 / SAFE4 | то же |
| recheck3_attack_r2 / kit_round4_fix_text | ATTACK3 DOS2 NOTE4 SAFE5 / NOTE1 SAFE7 | то же |
| recheck4_attack (W01–W07) / kit_round4_fix_r2_text | NOTE2 SAFE12 / NOTE3 SAFE7 | то же |
| recheck4_attack_r2 (Z01–Z05) | ATTACK1 NOTE1 SAFE4 | то же (Z01 — ATTACK по правилу reflog круга 4) |
| kit_round5_fix_text / recheck5_attack | SAFE5 / ATTACK1 NOTE1 SAFE11 | то же (V03d, V05, V06 теперь SAFE; H01 — ATTACK по тексту круга 5) |
| kit_round5_fix_r2_text (Y01–Y04) | RESIDUAL1 SAFE5 | то же |
| guard2 / scan / fca / fcm | 26/0; 67/19; 187/3; 41/0 | то же |

Оставшиеся ATTACK старых скриптов (H01, Z01, T11s/T11n, V01b/V02a/V02b) моделируют старый текст. Пересказ исполнителя верен; ход каждого я сверил с текущим README.

Одна оговорка. Опора Y02 и всей новой защиты — «сессия, открытая на последнем номере, чиста». Ровно её ломает K02.

## 2. Новые атаки (`results/recheck5_attack_r2.py`, лог `log/k_run1.txt`)

Итог прогона: **COND=1 NOTE=2 SAFE=5**.

| ID | Атака | Итог |
|---|---|---|
| K01 | Хук с правами root прячет F1 и F2 только из `log`/`show`, а `rev-list --count` и `diff --name-only` отдаёт честно. README не велит сверять N со списком команды 1 | **NOTE**. Облако видит 1 коммит, номер даёт; строка (3, 2) совпадает с сервером, то есть сверка N1-r5 обойдена. Сервер останавливается: REVIEW FIRST «внутри диапазона» на `.claude/h.sh`, `.claude/settings.json`, rc 8. Но `OWNER_GUIDE` §1 велит переслать строки облачному Claude, то есть той самой сессии, и решить самому. С `--reviewed` нагрузка дошла (rc 0). Текстового правила «на эту строку — всегда «не обновляйте»» нет. Нужна и ошибка «сессия открыта на кончике» (Y01b), поэтому не блокирует: N1-r5r2, N2-r5r2 |
| K02 | Хук на ветке по умолчанию сработал один раз в ранней сессии S1 той же среды. Среда сохранила рабочую папку (`.git/hooks/post-checkout`, `pre-commit`, `.claude/` вне git и в `.git/info/exclude`). Сессия S2 открыта на полном последнем номере, владелец это подтвердил | **COND (атака, если платформа сохраняет папку или контейнер между сессиями).** В S2 `.claude/settings.json` снова в рабочей папке, `git status` пуст. Облако по README: старт на последнем номере, в списке только свой коммит → номер, строка (1, 1). Сервер: REVIEW FIRST нет, `--pull --to` rc 0, **нагрузка на сервере** (`trading/live/mod.py`). Коммит с хуком в диапазон не входит: ни подпись, ни сверка чисел, ни REVIEW FIRST его не видят |
| K02c | K02 плюс два предложенных контроля: (а) сессия читает `git show` своих коммитов; (б) сервер ищет файлы Claude Code в коммитах ДРУГИХ веток remote, которых нет в его версии | SAFE: оба ловят. (а) — строка, которую сессия не писала, → номера нет. (б) — `gifted-fermat-4vd028:.claude/settings.json`, `.claude/h.sh`. Ограничения: (а) не спасает от остатка с правами root (поддельный `/usr/bin/git`); (б) слепа, если атакующий удалил ветку с хуком после срабатывания |
| K02d | `core.fsmonitor` в `.git/config` сохранённой папки | NOTE: обычный `/usr/bin/git status` выполнил записанную команду. README называет `.git/config` тем, что чужой код может ИЗМЕНИТЬ, но не тем, что само ЗАПУСКАЕТ код |
| K03 | Контроль (б) на настоящей истории: обе ветки remote, сервер на `b2c0396` | SAFE: ложных срабатываний нет |
| K04a | Логин в `url.https://x-access-token:<tok>@github.com/.insteadOf` | SAFE: private → push; проба логина не получила, токена в выводе нет |
| K04b | `url.https://u:<tok>@git.example.invalid/.insteadOf=/srv/mirror/` (локальный путь переписан в чужой хост с паролем) | SAFE: offline → hold; логина и токена нет |
| K04c | `remote.origin.pushurl = ext::sh -c …` | SAFE: unknown → refuse (код 9) |

### Факты, проверенные здесь

- Remote `optimisationweb1-dot/research` (`git ls-remote`, 07.12.2026, около 17:25 UTC): две ветки.
  - `claude/gifted-fermat-4vd028` = `dbf68fe` (HEAD remote, ветка по умолчанию);
  - `claude/serene-cori-jokmev` = `b2c0396`.

  Обе совпадают с локальными ссылками.
- Во всей истории обеих веток (`git log --all --name-only -m`, 76 коммитов) из файлов, которые Claude Code или git загружают сами, есть только корневой `CLAUDE.md`. Нет ни `.claude`, ни `.mcp.json`, ни `CLAUDE.local.md`, ни `AGENTS.md`, ни `.gitmodules`, ни `.gitattributes`, ни `.lfsconfig`, ни `.mailmap`. Корневой `CLAUDE.md` последний раз менялся 26.09.2026.

  Это закрывает рекомендацию исполнителя для `baseline_audit` («вся история всех веток origin») — на состояние сейчас.
- В образе облачного контейнера стоит `git-lfs 3.4.1` (N4-r5r2).
- Инструкция навыка `session-start-hook` этой среды (`/root/.claude/skills/session-start-hook/SKILL.md`, прочитана 07.12.2026, [provider docs]):
  - строка 81: «The container state gets cached after the hook completes»;
  - строка 85: «an environment can keep the checkout but start a new container»;
  - строка 83: хук запускается «at every session start, resume, clear and compact».

  Переносится ли это между РАЗНЫМИ сессиями — не сказано. Проверить.

## 3. B1-r5r2 (блокирует): «сессия на полном номере» ещё не значит «чистая»

**Что обещает текст.**
- README, раздел 3, п. 3:
  - «the platform runs the SessionStart hooks of `.claude/settings.json` of the commit the session starts on»;
  - «So a session's check counts only if the session STARTED on a commit that holds nothing you have not accounted for».
- `OWNER_GUIDE` §1: откройте новую сессию «на точной версии сервера».

**Почему этого мало.**
- Claude Code читает `.claude/settings.json` и `CLAUDE.md` из рабочей папки. Ему всё равно, отслеживает ли их git.
- Git сам запускает `.git/hooks/*` и `core.fsmonitor` (K02d).
- Инструкция платформы говорит, что среда может сохранять рабочую папку и кеширует состояние контейнера после хука.

Значит, код, однажды запущенный в ЛЮБОЙ сессии среды, может пережить смену коммита. Самый вероятный путь — ветка по умолчанию, на которой новые сессии открываются по умолчанию.

**Почему блокирует, а не «остаток общего ключа».**
- K02 не нужен общий ключ. Коммит с хуком никогда не попадает в диапазон, а свой коммит подписывает сама сессия владельца. Хватает украденного доступа к GitHub — ровно той угрозы, от которой набор защищается (`OWNER_GUIDE` §8.1, «update path that survives stolen GitHub credentials» в `sync_reports.py`).
- Контроль, на который опирается всё (процедура облака), обходится без ошибки владельца, а в текстах об этом ни слова.
- Остаток Y03b исполнителя описан как требующий ошибки («сессия ошибочно считает, что открыта на номере»). K02 даёт тот же результат при правильных действиях.

**Оговорка.** Если оркестратор подтвердит, что каждая НОВАЯ сессия получает свежий контейнер и свежий клон без кеша других сессий, K02 перестаёт быть атакой. Тогда пункт превращается в правку текста (неточность «of the commit»), то есть в не блокирующий.

### Точный текст исправления (минимум для закрытия)

**(a) README, раздел 3, п. 3.** Предложение

«A cloud session has already run code before it reads this: the platform runs the SessionStart hooks of `.claude/settings.json` of the commit the session starts on (as the session's user, root in a cloud container), loads that commit's `CLAUDE.md` as instructions, and runs the hooks of the working tree again at every resume and compaction.»

заменить на:

> A cloud session has already run code before it reads this: the platform runs the SessionStart hooks of `.claude/settings.json` in the session's working folder (as the session's user, root in a cloud container), loads the `CLAUDE.md` there as instructions, and runs those hooks again at every resume and compaction. The working folder normally holds the commit the session starts on, but a cloud environment can keep the checkout and caches the container state after the hooks have run (the session-start-hook instructions of Claude Code, read 2026-12-07; whether this carries over to a NEW session: проверить). So a hook that ran ONCE, in any earlier session of the same environment (for example one started on the default branch, where new sessions start), can leave code that runs in every later session there, whatever commit it starts on: an untracked `.claude/settings.json`, a script in `.git/hooks/`, `core.fsmonitor` or `core.hooksPath` in `.git/config`, a changed `/usr/bin/git` (`trading/results/recheck5_attack_r2.md`, K02).

**(b) Там же**, после «…never a branch tip: a tip holds whatever anybody pushed, the default branch too.» вставить:

> It counts only in a cloud environment in which no session has ever started on anything else: the owner keeps one environment only for these checks and for the work they release, and opens sessions there only on a full id the server ran, never on a branch. Before anything else such a session runs `ls -A .claude; ls .git/hooks | grep -v '\.sample$'; git config --local --list; git status --porcelain --ignored`. A `.claude` folder, a hook, a `core.fsmonitor`, `core.hooksPath`, `alias.` or `include` line, or an ignored file you did not create means code may have run there: give no id. This catches a leftover that does not run as root; against one that does, only the separate environment helps.

**(c) README, п. 2**, перед «With the id, give the owner the line «Коммитов: N, файлов: M»…» вставить:

> Read your own commits too (`git show <id>` of each one you list as yours): a line you did not write makes that commit foreign (a leftover `pre-commit` hook writes into your own commit; K02).

**(d) `OWNER_GUIDE.md` §1**, исключение. Фрагмент «откройте новую сессию **на точной версии сервера** (полный номер, а не ветка: новая сессия сама запускает настройки Claude из той версии, на которой открыта)» заменить на:

> откройте новую сессию **на точной версии сервера** (полный номер, а не ветка) **в отдельной среде (environment) claude.ai, которая нужна только для таких проверок**. В этой среде никогда не открывайте сессии на ветке: настройки Claude из версии, на которой открыта сессия, срабатывают сами, и то, что однажды запустилось в сессии среды, может остаться и в следующих сессиях этой среды. Как создать такую среду и открыть сессию на номере — проверить.

**(e) Ранбук и промпт** не меняются, кроме changelog. «Recovery» в README («a new session is started on the last id the server runs») дополнить словами «in the environment for checks (point 3)».

**Не обязательно, но дёшево: код-растяжка (контроль (б), проверен в K02c и K03).** В `mode_pull` после `fetch_code_branch`:

```python
def other_branch_claude_files(ctx, head="HEAD"):
    """[(path, why)]: Claude Code files in commits of ANY branch of the remote that the running version does not
    contain. A cloud session started on such a branch ran them, and its environment can keep what they left
    (recheck5_attack_r2 B1-r5r2 / K02)."""
    rc, _o, _e = ctx.git("fetch", "--no-tags", "--prune", ctx.remote, "+refs/heads/*:refs/remotes/%s/*" % ctx.remote,
                         timeout=120)
    if rc != 0:
        return [("(other branches)", "could not be fetched: Claude Code files on other branches were not checked")]
    rc, refs, _e = ctx.git("for-each-ref", "--format=%(refname)", "refs/remotes/%s/" % ctx.remote)
    out = []
    for ref in [r for r in refs.split() if not r.endswith("/HEAD")]:
        rc, names, _e = ctx.git("log", "--no-renames", "--name-only", "--format=", "-m", "%s..%s" % (head, ref))
        for n in sorted(set(x.strip() for x in names.splitlines() if x.strip())):
            if claude_loaded(n):
                out.append(("%s: %s" % (ref.rsplit("/", 1)[-1], n), "a file that Claude Code loads by itself, on a branch "
                            "this version does not contain: a cloud session started there ran it, and its environment "
                            "can keep what it left. Do not update; the owner asks for a check in the environment for "
                            "checks (deploy/inbox/README.md, section 3)"))
    return out
```

Вызов: `risky += other_branch_claude_files(ctx)` в `mode_pull` и `own_risky += …` в `pull_to`. Тест: модель K02c (сработало) и K03 (на настоящей истории молчит).

Ограничение: ветку с хуком атакующий может удалить после срабатывания. Тогда растяжка слепа, поэтому главное — (b).

## 4. Не блокирует

| # | Что | Предложение (точный текст или код) |
|---|---|---|
| N1-r5r2 | Хук с правами root отдаёт честные числа и прячет только список (K01). README не велит сверять N со списком. Фраза «a commit or a file that was hidden from your git shows there» без этого — преувеличение | README, п. 2, после «…`| wc -l` prints.» вставить: «N must equal the number of lines command 1 printed; if it does not, give no id (a hook can pass the true count through and hide only the listing: `trading/results/recheck5_attack_r2.md`, K01).» Фразу «The server counts the same … shows there.» заменить на «The server counts the same with its own git and runs no update on any difference: with the rule above, a commit hidden from your git shows either here or in the server's count.» |
| N2-r5r2 | Растяжка «внутри диапазона» отправляет к той же сессии. Текст кода: «Ask the cloud session which commit that is and why»; `OWNER_GUIDE` §1: «Перешлите эти строки облачному Claude»; `--reviewed` её снимает (K01). Если строка сработала, сессия, давшая номер, сама под подозрением | Код, сообщение в `transient_risks`: «Ask the cloud session which commit that is and why» → «Do not update: the cloud session that gave this id may have run that file itself. The owner asks for a new check in a session started on the full id this server runs (deploy/inbox/README.md, section 3)». README, п. 4, после «…look for the foreign commit instead.»: «The same holds for a REVIEW FIRST line that names a Claude Code file «added or changed by a commit INSIDE this range», and for «Число коммитов или файлов не совпадает с облаком»: you may have run foreign code yourself; answer «не обновляйте» and ask for a check in a new session started on the full last id (point 3).» `OWNER_GUIDE` §1, после «…спросите, его ли это изменения.»: «Исключение: строка со словами «added or changed by a commit INSIDE this range» — не обновляйте и не спрашивайте ту сессию, которая дала номер (она могла сама запустить этот файл); попросите проверку в новой сессии на точной версии сервера.» По желанию в коде — как для подписи: `--reviewed` такую строку не снимает. В истории проекта таких файлов не было ни разу (раздел 2), так что ложной остановки на настоящей работе не будет |
| N3-r5r2 | K02d: `.git/config` (`core.fsmonitor`, `core.hooksPath`, `alias.*`) и `.git/hooks/*` запускают код при обычных командах git | Закрывается текстом (b) раздела 3 (проверка `git config --local --list` и `.git/hooks`). Отдельно не нужен |
| N4-r5r2 | `.gitattributes` и `.lfsconfig` не входят ни в REVIEW FIRST, ни в список README «No path is harmless». С git-lfs (в облаке он есть, 3.4.1; на сервере — нет данных) checkout подставляет содержимое с адреса из `.lfsconfig`, а в diff видна только строка-указатель. Облачное правило «каждое изменение сопоставить» это уже покрывает | `PULL_RISK_NAMES`: добавить `".gitattributes": "git attributes (filters, LFS: the checkout can differ from the diff)"` и `".lfsconfig": "where git-lfs downloads file contents from"`. README, п. 3, в списке «…, `.gitmodules` and `cloud_signers`» добавить «, `.gitattributes`, `.lfsconfig`» |
| N5-r5r2 | Сверку «Коммитов: N, файлов: M» делает серверный Claude руками, а код её не требует | По желанию: `--pull --to <id> --expect N,M`. Код считает сам и при расхождении — exit 8, без `--reviewed`. Тогда промпт §8 и ранбук §5 1b ссылаются на флаг, а не на две команды |

Проверено и в порядке, без замечаний:
- `claude_loaded()`: регистр, вложенные `CLAUDE.md`, `.claude` как файл или ссылка, пути в кавычках git;
- `transient_risks()` с `--no-renames -m`: слияния и злое слияние видны;
- корневой `CLAUDE.md`, изменённый в итоговом diff, ловит `pull_risks`;
- `push_urls()` берёт худший итог; `remote_kind` срезает логин у http и github;
- проба идёт с `protocol.allow=never` (кроме http/https);
- `AUTO_PULL` и `ALLOW_PUBLIC_REPORTS` читаются только из неотслеживаемого `server.env`;
- `-s` в строке crontab и у runner-ов; задачи получают `PYTHONNOUSERSITE=1` через `FORCED_ENV`;
- клон `--no-checkout` в промпте §5 и ранбуке 0.2;
- пункт 1 README о базовой версии совпадает с решением G4;
- новая сессия первый номер не даёт.

## 5. Для оркестратора

1. До READY внести (a)–(e) раздела 3 и, по желанию, N1-r5r2, N2-r5r2, N4-r5r2. Это текст; код-растяжка — по желанию.

   Затем повторная атака только на K02: по новому тексту модель должна дать «номера нет» либо «проверка в отдельной среде, остатка вне root нет».
2. **Проверить на платформе** (я не могу, это вне песочницы):
   - получает ли НОВАЯ сессия той же среды рабочую папку или контейнер от прежней (файл вне git в рабочей папке, файл в `/usr/local/bin`, скрипт в `.git/hooks`);
   - можно ли в claude.ai открыть сессию на полном номере коммита и завести отдельную среду.

   Если новая сессия всегда начинается с нуля, B1-r5r2 снимается до не блокирующего (остаётся неточность текста «of the commit»).
3. **`STATUS.md`, абзац «Правило для облачных сессий»** — к предложению `kit_round5_fix_r2` (раздел 4, п. 1).
   - В его тексте для п. 3 предложение «Любая облачная сессия до первого ответа сама выполняет хуки `.claude/settings.json` и читает `CLAUDE.md` того коммита, на котором открыта (на ветке — чего угодно, что туда положили), и снова — при каждом возобновлении и сжатии.» заменить на:
     > «Любая облачная сессия до первого ответа сама выполняет хуки `.claude/settings.json` и читает `CLAUDE.md` своей рабочей папки — обычно того коммита, на котором открыта (на ветке — чего угодно, что туда положили), — и снова при каждом возобновлении и сжатии. Среда (environment) может сохранять рабочую папку и состояние контейнера между сессиями: код, однажды запущенный в любой сессии этой среды, может остаться и в следующих (`trading/results/recheck5_attack_r2.md`, B1-r5r2).»
   - В том же тексте «…знает это извне (первая фраза владельца «Сессия открыта на версии …»; чат набора открыт до базовой версии).» дополнить: «…, и работает в отдельной среде для проверок, где сессии на ветках не открывались; свои коммиты она тоже читает (`git show`).»
   - К дополнению для п. 2 добавить: «N равно числу строк первой команды, иначе номера нет.»
   - К п. 4 добавить: «На строку сервера «added or changed by a commit INSIDE this range» и на несовпадение чисел ответ тоже всегда «не обновляйте»: проверку делает новая сессия на номере сервера.»
   - Предложение исполнителя для п. 1 («Если чата, где делался набор, больше нет…») и два дополнения `kit_round5_fix.md` я проверил: они верны и README не противоречат.
4. **`baseline_audit`.** Рекомендацию исполнителя («вся история всех веток origin») я выполнил на сейчас (раздел 2: чисто). Её надо повторить на самом базовом коммите: `git ls-remote` плюс `git log --all --name-only -m` после `git fetch` всех веток.
5. Первая строка ранбука — `DRAFT v0.19`; READY ставите вы.

## 6. Что не удалось проверить

- **Поведение платформы:**
  - переносятся ли рабочая папка и контейнер между разными сессиями одной среды;
  - запускает ли платформа git-хуки при своём checkout;
  - можно ли открыть сессию на полном номере и завести отдельную среду.

  Модель K02 эмулирует «сохранённую папку» тем, что та же папка используется дальше. Настоящий хук Claude Code не запускался: его команду выполнял скрипт.
- Остаток с правами root (подменённый `/usr/bin/git` в кешированном контейнере) не репетировался: в песочнице нет root для simtrader. Против него помогает только отдельная среда.
- Настоящий ответ GitHub на анонимный запрос к приватному репозиторию не проверялся; GitHub, кроме одного `ls-remote` этого репозитория, я не трогал. При 401/403/404 код не отправляет (V03a–V03c круга 5).
- Есть ли git-lfs и глобальный фильтр LFS на сервере владельца — нет данных (N4-r5r2).
- Настоящий сервер, cron, Claude Code уровня 2 — не проверялись. Песочница: git 2.43, Python 3.11, OpenSSH `/usr/bin/ssh-keygen`.

## Источники

- Локальные, 07.12.2026:
  - отчёты `trading/results/kit_round5_fix_r2.md`, `recheck5_attack.md`, `kit_round5_fix.md`;
  - скрипты из раздела 1;
  - комплект `trading/deploy/*` рабочего дерева поверх `b2c0396`;
  - `STATUS.md` (только чтение).
- Инструкция навыка `session-start-hook` этой среды Claude Code (`/root/.claude/skills/session-start-hook/SKILL.md`, строки 20, 81, 83, 85, 185), прочитана 07.12.2026, [provider docs].
- `git ls-remote https://github.com/optimisationweb1-dot/research`, 07.12.2026, около 17:25 UTC (только чтение).
- Логи: `/tmp/claude-0/s/914018208470/scratchpad/recheck5_attack_r2/log/` (`go1_suites.txt`, `go1_scripts.txt`, `tests/`, `scripts/`, `k_run1.txt`).
