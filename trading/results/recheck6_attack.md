# Перепроверка круга 6 глазами атакующего (07.12.2026)

Автор: агент `recheck6_attack`, независимый атакующий. Проверяется заявление `kit_round6_fix`: все пункты закрыты, B1-r5r2 описан как остаток по границе (а), `--expect` в коде. Объект — комплект `trading/deploy/*` рабочего дерева поверх `157cd33` (промпт v11, ранбук DRAFT v0.20). Файлы комплекта я не правил; ниже точные тексты замен. Это инженерная проверка, не финансовая и не юридическая консультация.

## Вердикт: GO (по границе модели угроз от 07.12.2026)

Блокирующих находок нет. Ни одна из найденных атак не доводит чужой код до запуска на сервере, если не выполняется одно из условий (а)–(г) границы. Секреты и содержимое отчётов не уходят. Буквальный оператор правил не нарушает.

Что проверено:
- Все прогоны исполнителя повторены под `simtrader`, числа совпали. Это 398 тестов unittest, 64 случая guard, doccheck 799/0, контроль 157/157 и все старые скрипты, буквально и через shim (раздел 1).
- Новая проверка `--expect` выдержала все попытки обхода (M01, M02):
  - числа облака и сервера совпадают на слиянии, переименовании, удалении, смене прав, символической ссылке, именах с пробелом, переводом строки и кириллицей, на пустом коммите, на файле «добавлен и удалён» и на файле «изменён и возвращён»;
  - число N совпадает с числом строк команды 1;
  - N±1 и M±1 отклоняются, в том числе с `--reviewed`;
  - пропущенная строка, неверный формат и `--expect` без `--to` тоже отклоняются.
- Проба видимости работает (M05):
  - сервер, который отдаёт по байту раз в 3 с, — проба закончилась через 15 с, git не остался;
  - SIGTERM во время пробы — git пробы исчез сразу.
- Проба не передаёт учётные данные, проверяются все адреса push: V01/V02/V05/V06 и K04a–c — SAFE.
- В строке crontab есть `-s`, тест проходит. Клон делается с `--no-checkout` (промпт §5, ранбук 0.2).

Не блокируют, но их стоит исправить до READY, раздел 3:
- **N1-r6 (M03)** — тексты обещают больше, чем делает код. Файл Claude Code, который чужой коммит внутри диапазона добавил с хуком, а следующий переписал, остаётся в итоговом diff. Тогда сервер печатает обычную строку REVIEW FIRST, и `--reviewed` её снимает. Справка кода, промпт §8 и ранбук §5 же пишут, что `--reviewed` «never applies to a file that Claude Code loads which a commit INSIDE the range added or changed». До сервера это доходит только при (в) или (а): честная сессия на номере видит оба коммита чужими, а скрытые коммиты ловит сверка чисел.
- **N2-r6 (M04)** — ветка отчётов как вход. Любой с доступом на запись может положить в `server-sync` файлы `CLAUDE.md`, `.claude/settings.json`, `.mcp.json`, `.gitattributes`, `.lfsconfig`. Следующая синхронизация скачивает их на диск сервера в `trading/live/state/_sync/worktree/` и потом снова отправляет. Если на сервере настроен git-lfs, сервер при этом обращается к адресу атакующего: тот узнаёт IP сервера, синхронизация падает. Содержимое отчётов не уходит: его останавливает проверка «holds N change(s) that this run did not scan» (M04b). Код не запускается. Нужен только доступ на запись — граница (а)–(г) это не покрывает. Не блокирует, потому что не уходят ни секреты, ни отчёты, только факт соединения, и только при git-lfs на сервере (нет данных). Решение за оркестратором; исправление дешёвое (раздел 3).
- **N3-r6 (M06, граница (а))** — README переоценивает осмотр п. 2. Он сказано ловит «a leftover that does not run as root». Но остаток без root (сохранённый `.claude/settings.json`, чей хук только задаёт окружение сессии: `GIT_CONFIG_*`, `PATH`) делает осмотр слепым. С обёрткой `git` в `PATH` он прячется и от `git show` (M06f: нагрузка дошла до сервера). Это остаток (а), он описан в разделе «What this does not protect against». Неверна только фраза про root. Есть дешёвый более крепкий осмотр.
- **N4-r6** — мелочи (раздел 3).

## Что важно знать владельцу (простыми словами)

- **Обновление сервера теперь проверяет числа само.** Облачный Claude даёт вам номер версии и строку «Коммитов: N, файлов: M». Сервер сам их пересчитывает. Если числа не совпали, он не обновится, даже если вы разрешите. Перешлите серверу обе вещи как есть; ошиблись при наборе — пришлите ещё раз.
- **Сервер пока ничего не отправляет в публичный репозиторий.** Это снова проверено.
- **Ветку отчётов `server-sync` может испортить любой, у кого есть право записи в ваш GitHub.**
  - Файлы, которые он туда положит, сервер скачает к себе в служебную папку отчётов (`trading/live/state/_sync/worktree/`).
  - Запустить их сам сервер не может. Но если на сервере установлен и включён git-lfs, сервер при этом обратится к адресу, который укажет этот человек, и тот узнает IP сервера.
  - Проверить на сервере (одна команда, ничего не меняет): `git config --system --get-regexp '^filter\.lfs'; git config --global --get-regexp '^filter\.lfs'`. Если что-то вывелось — скажите облачному Claude, исправление в коде небольшое.
- **Главные защиты остаются вашими решениями** (`OWNER_GUIDE.md`, раздел 8, п. 6):
  - двухфакторный вход в GitHub;
  - посмотреть, у кого есть право записи (соавторы, deploy keys);
  - отдельная среда claude.ai только для сессий, которые дают номер, открывать их только на полном номере;
  - не удалять чат, где делался набор;
  - сохранить номер базовой версии.
- **Не приносите серверу номер, который вам не дал облачный Claude.** Не отвечайте «обновляй» на строки REVIEW FIRST, пока облачный Claude их не подтвердил. От этого никакая проверка кода не спасает.

## 0. Метод

- Весь код комплекта и все сценарии запускались под `simtrader` (uid 30033):
  - `setpriv --reuid simtrader --regid simtrader --init-groups --inh-caps -all --ambient-caps -all --bounding-set -all`, `nice 12`, в своём mount-namespace;
  - помощники `as-sim.sh`, `sync.sh`, `run_suites.sh`, `run_scripts.sh`, `shim.sh` скопированы у `kit_round6_fix`, изменено только `S=`.
- `stat -c %a /dev/null` = 666 до и после каждого прогона (отметки в логах).
- Песочница: `/tmp/claude-0/s/914018208470/scratchpad/recheck6_attack/`.
  - `srv/` — копия песочницы исполнителя, рабочее дерево наложено заново.
  - Все файлы комплекта сверены с рабочим деревом через `cmp` до и после работы: 0 различий.
  - `srv/STATUS.md` — текущий `STATUS.md` (коммит `622265f`).
- Под root делались только:
  - сборка песочницы и чтение файлов;
  - один голый git в пустом репозитории песочницы: проверка `status.showUntrackedFiles`, без кода комплекта;
  - чтение `.git/hooks` и `git config --local` этого облачного клона.

  GitHub я не трогал вообще: ни одного запроса к github.com.
- Не правил: файлы комплекта, `STATUS.md`, `CLAUDE.md`, `trading/live|tools|research|strategies/*`. Коммитов и push нет.
- Мои файлы:
  - `results/recheck6_attack.py` — сценарии M01–M06;
  - этот отчёт;
  - `results/recheck6_attack_progress.md`.
- Логи:
  - `log/go1_*`, `log/tests/go1_*`, `log/scripts/go1_*`, `log/scripts/go1shim_*` — повторные прогоны;
  - `log/m_final.txt` — новые сценарии (`m_run1`…`m_run6` — промежуточные);
  - `srv/lfst/t.py` — проверка опций LFS.

## 1. Повторные прогоны (заявление исполнителя)

| Прогон (под simtrader, 18:35–18:44) | Заявлено | Получено |
|---|---|---|
| test_tick / test_sync / test_journal_audit / test_zhao_fetch / test_endpoint_check / test_guard | 63 / 155 / 52 (1 skip) / 69 / 5 / 54 (1 skip) | то же, 398 OK |
| guard `--self-test`; `tick.py --check-config`; `bash -n` | 18/46/0; 11 jobs; OK | то же |
| doccheck / `--control` | 799/0; 157/157 | то же |
| Буквально: b1 / b1signed / sig3 / b1text | DOS4 NOTE3 SAFE10 / DOS4 NOTE3 SAFE10 / DOS1 INFO1 NOTE2 SAFE10 / SAFE4 | то же |
| Буквально: r2 / text4 / r4 / text4r2 / r4r2 | ATTACK1 DOS3 NOTE2 SAFE8 / NOTE1 SAFE7 / NOTE1 SAFE13 / NOTE3 SAFE7 / SAFE6 | то же |
| Буквально: text5 / r5 / text5r2 / r5r2 / text6 | NOTE1 SAFE4 / ATTACK1 NOTE1 SAFE11 / NOTE1 SAFE5 / NOTE2 SAFE6 / RESIDUAL1 SAFE7 | то же |
| Shim (пропущенный `--expect` = истинные числа) | как база круга 5 | то же: b1signed DOS3 NOTE2 SAFE12, sig3 ATTACK2 INFO1 NOTE2 SAFE9, r2 ATTACK3 DOS2 NOTE4 SAFE5, r4 NOTE2 SAFE12, r4r2 ATTACK1 NOTE1 SAFE4, text5 SAFE5, text5r2 RESIDUAL1 SAFE5, r5r2 COND1 NOTE2 SAFE5, text6 ATTACK1 RESIDUAL1 SAFE6 |
| guard2 / scan / fca / fcm | 26/0; 67/19; 187/3; 41/0 | то же |

Разбор оставшихся ATTACK/COND исполнителем (раздел 4 его отчёта) верен:
- H01, Z01, T11s/T11n, V01b/V02a/V02b моделируют старый текст;
- K02 (COND) моделирует текст круга 5 без осмотра п. 2;
- Z04 в shim — артефакт самого shim.

Оговорка: Z02 SAFE держится на том, что остаток не прячется. M06 показывает, что спрятаться он может и без root (N3-r6).

## 2. Новые атаки (`results/recheck6_attack.py`, лог `log/m_final.txt`)

Итог: **SAFE=3, NOTE=5, RESIDUAL=1**. RESIDUAL относится к границе (а).

| ID | Атака | Итог |
|---|---|---|
| M01 | Паритет чисел облака и сервера. Диапазон из 14 коммитов: слияние (2 коммита сбоку), переименование, удаление, смена прав, ссылка, имена с пробелом, `\n` и кириллицей, пустой коммит, «добавлен и удалён», «изменён и возвращён». Числа облака — командами README в оболочке (`| wc -l`) | **SAFE.** N=14 = строк команды 1, M=8. `--expect 14,8` → rc 0, обновлено. N±1, M±1 → rc 8 и с `--reviewed`, HEAD не сдвинулся. Имя с переводом строки git без `-z` берёт в кавычки, поэтому `wc -l` даёт одну строку, как `-z` на сервере |
| M02 | Разбор `--expect` | **SAFE.** Код 8: нет `--expect` (и с `--reviewed`), `1;1`, `1,1,1`, `+1,1`, `1e0,1`, пустая строка, `2,1 --reviewed`. Код 2: `-1,1` (argparse), `--expect` без `--to`. Код 0: ` 1 , 1 `, арабско-индийские цифры (то же значение, безвредно), `--expect 9,9 --expect 1,1` (argparse берёт последнее значение; безвредно, N4-r6) |
| M03 | F1 кладёт `.claude/settings.json` с хуком и `.claude/h.sh`, F2 переписывает оба на безвредные (`{}`, `true`), потом свой коммит. Сессия на F1 хук запустила | **NOTE (N1-r6).** В листинге два обычных REVIEW FIRST («settings, hooks, skills or agents…»), строки INSIDE нет. `--to` → 8, `--to --reviewed` → **0, взято**. Справка кода (стр. 64–67, 81–84), промпт §8 (388–390) и ранбук §5 шаг 2 (604–605) обещают, что `--reviewed` к такому файлу «never applies». Чтобы номер с F1/F2 дошёл до сервера, нужна (в) или (а): честная сессия на номере видит F1/F2 чужими, скрытие ловит `--expect` |
| M04a | Атакующий с доступом на запись кладёт в `server-sync` `CLAUDE.md` с «правилами сервера», `.claude/settings.json`, `.mcp.json`, `.lfsconfig` (поддельный сервер LFS на 127.0.0.1), `.gitattributes` и указатель LFS `big.bin`. На сервере git-lfs настроен как после `git lfs install` | **NOTE (N2-r6).** Синхронизация: `reset --hard` скачивает ветку, git-lfs **дважды обращается к поддельному серверу** (`POST /lfs/objects/batch`, download). Заголовков входа нет. git-lfs сам ставит свои хуки в `.git/hooks` клона кода (`post-checkout`, `post-commit`, `post-merge`, `pre-push`). Синхронизация падает (rc 1) и падала бы так при каждом запуске |
| M04b | То же, `.gitattributes`: `server_reports/** filter=lfs` (отчёты пошли бы в LFS атакующего) | **NOTE.** Обращений нет. Проверка «the report worktree holds 8 change(s) that this run did not scan» останавливает коммит (rc 1): содержимое отчётов не уходит. Хуки git-lfs поставлены |
| M04c | То же, фильтр только на `README.md` (без указателя) | **NOTE.** Синхронизация проходит (rc 0, предупреждение о чужих коммитах ветки отчётов есть). Обращений нет. `CLAUDE.md`, `.claude/settings.json`, `.mcp.json`, `.gitattributes`, `.lfsconfig` лежат в `trading/live/state/_sync/worktree/` и уходят дальше в каждом коммите сервера. Claude Code на сервере подгрузит этот `CLAUDE.md`, если прочтёт любой файл этой папки. Процедура туда не посылает, но guard уровня 2 чтение обычных файлов клона, в том числе этой папки, разрешает |
| M05 | Проба видимости: (a) сервер отдаёт по байту раз в 3 с; (b) SIGTERM синхронизации, пока проба ждёт молчащий сервер | **SAFE.** (a) rc 128 через 15,0 с (таймаут 20 с, low-speed 15 с), git не остался, отправки нет. (b) до SIGTERM 4 процесса git пробы, после — 0. Программа завершилась сигналом 15 |
| M06 | Граница (а). Среда сохранила исключённый `.claude/settings.json`, хук которого только пишет окружение сессии (`GIT_CONFIG_COUNT`: `status.showUntrackedFiles=no`, `core.hooksPath=<папка вне клона>` с `pre-commit`). Root не нужен | **NOTE (N3-r6).** Три команды осмотра README п. 2 печатают **пусто**. Свой коммит сессии несёт нагрузку. `git show` его показывает, поэтому номера нет. Мой осмотр (`env -i`, `/usr/bin/git`, `-uall`, `env \| grep GIT_CONFIG`) находит `!! .claude/settings.json` и `GIT_CONFIG_COUNT=2` |
| M06f | То же плюс `PATH` с обёрткой `git`, которая убирает нагрузку из `git show` | **RESIDUAL, граница (а).** Осмотр пуст, `git show` чист, числа (1,1) = строк команды 1, номер дан. Сервер: `--to --expect 1,1` → rc 0, нагрузка в `live/__init__.py` на сервере. Ни один шаг не требовал root |

Дополнительно (`srv/lfst/t.py`, под simtrader): `GIT_LFS_SKIP_SMUDGE=1` или пустые `-c filter.lfs.process= -c filter.lfs.smudge= -c filter.lfs.clean= -c filter.lfs.required=false` убирают обращение к чужому серверу LFS при `reset --hard`. Без них — 2 обращения и rc 128.

Проверено и в порядке, без замечаний:
- `check_counts` идёт после проверки подписей и строки INSIDE и до `--reviewed`, в обоих вызовах `pull_to` (есть обновления и нет);
- `update_counts` считается через `ctx.git` с `GIT_NO_REPLACE_OBJECTS=1` и `GIT_GRAFT_FILE=/dev/null`;
- уровень 2 запустить `--pull` не может (`guard.py`: только без аргументов, `--inbox`, `--dry-run`, `--scan-only`);
- `AUTO_PULL` честно описан как выключенный и опасный (ранбук §5, промпт, `OWNER_GUIDE`, `SECRETS_POLICY`);
- случай B («те же числа» в верстаке): при другом HEAD верстака сверка просто откажет;
- облачный клон этого контейнера: `.git/hooks` без файлов кроме `*.sample`, в `git config --local` нет ничего, что запускало бы код. Осмотр п. 2 на чистом клоне ложной тревоги не даёт;
- refspec по умолчанию `+refs/heads/*` — `refs/replace/*` в облачный клон не приходят;
- первая строка ранбука — `DRAFT v0.20`, промпт — `v11`;
- README «What this does not protect against» и `OWNER_GUIDE` §8 п. 6 описывают (а)–(г) и все меры из решения оркестратора, где нужно — с пометкой «проверить»;
- `STATUS.md` (абзац «Правило для облачных сессий», пункт о публичном репозитории) не противоречит README, промпту, ранбуку, `OWNER_GUIDE` и коду: коды 9 и 5, `ALLOW_PUBLIC_REPORTS` только в `server.env`, строка INSIDE и несовпадение чисел — «не обновляйте».

## 3. Находки и точные тексты исправлений

### N1-r6 (M03): «INSIDE … added or changed» в текстах шире, чем в коде

Код (`transient_risks`) называет строкой INSIDE только файл, которого нет в итоговом diff. Файл, который остался в итоговом diff, получает обычную строку REVIEW FIRST, и `--reviewed` её снимает. Предлагаю привести тексты к коду (минимум).

**`deploy/sync_reports.py`, справка (стр. 64–67).**

Заменить:

«It never takes a commit that no pinned key signed (nor one whose signature cannot be checked), a Claude Code file that a commit INSIDE the range added or changed, or counts that differ: such an update is refused whatever anybody says»

на:

> It never takes a commit that no pinned key signed (nor one whose signature cannot be checked), a Claude Code file that a commit INSIDE the range added or changed and a later one took out again (one that is still in the net change is an ordinary REVIEW FIRST line), or counts that differ: such an update is refused whatever anybody says

**`deploy/sync_reports.py`, EXIT CODES (стр. 83).**

Заменить «a Claude Code file that a commit INSIDE the range added or changed,» на:

> a Claude Code file that a commit INSIDE the range added or changed and a later one took out again,

**`SERVER_PROMPT.md` §8 (стр. 388–389) и `SERVER_RUNBOOK.md` §5, шаг 2 (стр. 604–605).**

Заменить «to a file that Claude Code loads which a commit INSIDE the range added or changed» на:

> to a file that Claude Code loads which a commit INSIDE the range added or changed and a later one took out again (the line «added or changed by a commit INSIDE this range»)

**Changelog ранбука (стр. 806).** «a Claude Code file that a commit INSIDE the range added or changed is refused» → «… added or changed and a later one took out again is refused».

**По желанию, код.** В `transient_risks` строкой INSIDE называть и `.claude/…` или `.mcp.json`, у которых внутри диапазона была промежуточная версия, отличная от итоговой. Это то, что исполняется; `CLAUDE.md` сюда не входит, иначе две правки корневого `CLAUDE.md` в одном диапазоне навсегда остановят сервер.

```python
    # recheck6_attack N1-r6 / M03: a hook that a commit inside the range put in and a later one rewrote is still in the
    # net change, so the loop above does not name it; for what EXECUTES any intermediate version counts as INSIDE
    rc, raw, _e = ctx.git("log", "--no-renames", "-m", "--raw", "--no-abbrev", "-z", "--format=", "%s..%s" % (start, end))
    f = raw.split("\0")
    i = 0
    while rc == 0 and i < len(f) - 1:
        meta, path = f[i].strip(), f[i + 1]
        i += 2 if meta.startswith(":") else 1
        parts = meta[1:].split()
        low = [x.lower() for x in path.split("/")]
        if len(parts) < 4 or path in seen or not (".claude" in low or low[-1] == ".mcp.json"):
            continue
        final = ctx.git("rev-parse", "-q", "--verify", "%s:%s" % (end, path))[1].strip()
        if parts[3].strip("0") and parts[3] != final:
            seen.add(path)
            risks.append((path, INSIDE_WHY))
```

`seen` — множество уже названных путей. Формулировку `INSIDE_WHY` нужно расширить: «… or rewrote again».

Тест: модель M03 — строка INSIDE, rc 8 и с `--reviewed`. Контроль: одна правка `.claude/settings.json` в диапазоне — обычный REVIEW FIRST. Реальная история `c7d2bca..157cd33` — без ложной тревоги: `.claude` там нет ни разу. Doccheck нужно перевести на новые фразы.

### N2-r6 (M04): ветка `server-sync` — вход на диск сервера, а с git-lfs — и наружу

Что делает код:
- `ensure_worktree` делает `reset --hard <origin/server-sync>` в `trading/live/state/_sync/worktree`;
- `purge_links` удаляет только ссылки и особые файлы;
- зеркало чистит только автоматические папки внутри `server_reports/`.

Поэтому любые файлы в корне ветки отчётов остаются и уходят в каждом следующем коммите сервера. `.gitattributes` и `.lfsconfig` применяются уже при `reset --hard`.

Предлагаю код, дёшево.

(1) `git_env()`, после `GIT_GRAFT_FILE`:

```python
    # recheck6_attack N2-r6 / M04: a .gitattributes/.lfsconfig that somebody pushed to the report branch must not make a
    # checkout or a push of this script talk to a server of their choosing (git-lfs, if the server has it set up)
    env["GIT_LFS_SKIP_SMUDGE"] = "1"
    env["GIT_LFS_SKIP_PUSH"] = "1"
```

И в `Git.__call__` к общим `-c` добавить:

```python
"-c", "filter.lfs.process=", "-c", "filter.lfs.smudge=", "-c", "filter.lfs.clean=", "-c", "filter.lfs.required=false",
```

Проверено в `srv/lfst/t.py`: обращений 0, `reset` rc 0.

(2) `ensure_worktree`, до первого `reset --hard remote` (в обеих ветках, fast-forward и «re-based»):

```python
REPORT_TOP = ("README.md", REPORT_ROOT)

def foreign_report_paths(wg, rev):
    """Paths on the remote report branch that this script never writes (recheck6_attack N2-r6 / M04)."""
    rc, out, _e = wg("ls-tree", "-r", "-z", "--name-only", rev)
    if rc != 0:
        return ["(git ls-tree failed)"]
    return [n for n in out.split("\0") if n and (n.split("/", 1)[0] not in REPORT_TOP or claude_loaded(n)
                                                 or os.path.basename(n).lower() in PULL_RISK_NAMES)]
```

Если список не пуст — ничего не скачивать и не отправлять, остановиться с текстом «TAMPERING? the report branch on '<remote>' holds N file(s) this script never writes (first: …): nothing was checked out, committed or pushed. Tell the owner (somebody with push access wrote to server-sync)». Код выхода — на выбор исправителя, с отдельной строкой в D-таблице и в «FAILING» ранбука §5.

Отказ — это остановка синхронизации, но её атакующий с доступом на запись может устроить и сейчас.

Тесты: M04a/b/c — 0 обращений к поддельному серверу, ничего вне `server_reports/` и `README.md` не скачано, остановка TAMPERING. Контроль: обычная синхронизация без изменений.

(3) `OWNER_GUIDE.md` §8, п. 4, в конец:

> Такой человек может и положить в `server-sync` свои файлы: при следующей отправке сервер скачает их в свою служебную папку `trading/live/state/_sync/worktree/` (сам он их не запускает). Если на сервере включён git-lfs, сервер при этом обратится к адресу, который укажет этот человек, и тот узнает IP сервера (`trading/results/recheck6_attack.md`, M04). Проверить на сервере: `git config --system --get-regexp '^filter\.lfs'; git config --global --get-regexp '^filter\.lfs'`.

Тот же смысл по-английски — в README §3, в абзац о `server-sync` («Everything on `server-sync` is untrusted data…»).

### N3-r6 (M06, граница (а)): осмотр п. 2 ловит не «всё без root»

**README §3, п. 2, стр. 261–269.** Блок осмотра заменить на:

> First look at what git and Claude Code would run here by themselves, before any other git command (`git status` already runs a `core.fsmonitor` command), with a clean environment and the system git: `env | grep -E '^(GIT_|PATH=)'` must show no `GIT_*` variable and a `PATH` of system folders only (a SessionStart hook can set both through `$CLAUDE_ENV_FILE`); `ls -A .git/hooks | grep -v '\.sample$'` must print nothing; `env -i PATH=/usr/bin:/bin /usr/bin/git config --local --list` must hold no `core.fsmonitor`, `core.hooksPath`, `include`, `includeif`, `alias.`, `status.` or `filter.` line and nothing else you cannot explain; then `env -i PATH=/usr/bin:/bin /usr/bin/git -c core.fsmonitor=false status --porcelain --ignored -uall -- .claude CLAUDE.local.md .mcp.json ':(glob)**/.claude/**' ':(glob)**/CLAUDE.md' ':(glob)**/CLAUDE.local.md'` must print nothing you did not change yourself (no Claude Code file outside git). Anything else was left in this clone to run by itself: it is foreign code, so point 4 applies (no id, its sentence for the owner), and the check is done by a new session (point 3) (`trading/results/recheck5_attack_r2.md`, K02, K02d; `trading/results/recheck6_attack.md`, M06). This catches only a leftover that does not hide itself from these commands: one that ran as root can hide anything here, and so can one that already set the session's environment, if it also changed what these commands print (point 3).

**Там же, п. 3, стр. 354–356.** Заменить «The look of point 2 (hooks, the local git config, Claude Code files outside git) catches a leftover that does not run as root; against one that does, only such a separate environment helps (section «What this does not protect against» below).» на:

> The look of point 2 catches only a leftover that does not hide itself; one that ran as root, or that sets the session's environment through a SessionStart hook (`PATH` with its own `git`, `GIT_CONFIG_*`), can hide from it and from `git show`, and against that only such a separate environment helps (section «What this does not protect against» below; `trading/results/recheck6_attack.md`, M06f).

Почему осмотр с `env -i` — не полная защита. M06f с `PATH` им ловится (`env | grep` показывает чужой `PATH`). Но root может подменить и `/usr/bin/git`. Так и задумано: это остаток (а).

### N4-r6: мелочи

- `--expect` дважды: argparse берёт последнее значение. Безвредно: последнее — то, что передал оператор. Можно `action="append"` и отказ при двух значениях.
- Если планировщик сразу шлёт SIGKILL, группа пробы переживает задачу до `http.lowSpeedTime`. Исполнитель это честно описал. На SIGTERM проба убивается (M05b).
- Хуки git-lfs (`pre-push` и др.), которые git-lfs ставит сам при первом срабатывании фильтра (M04), остаются в `.git/hooks` клона кода. После исправления N2-r6 (1) они не появятся. На уже установленном сервере их можно увидеть командой `ls .git/hooks`. Серверов пока нет.

## 4. Предложение для `STATUS.md` (абзац «Правило для облачных сессий»)

Три дополнения исполнителя (`kit_round6_fix.md`, раздел 5) верны. Первое предлагаю в усиленном виде, в соответствии с N3-r6.

1. В п. 2, после «…иначе пункт 4.» добавить:

   > «Перед проверкой сессия смотрит, что git и Claude Code запустят сами, чистым окружением и системным git: `env | grep -E '^(GIT_|PATH=)'` (никаких `GIT_*`, `PATH` только из системных папок), `ls -A .git/hooks` (кроме `*.sample`), `env -i PATH=/usr/bin:/bin /usr/bin/git config --local --list` (`core.fsmonitor`, `core.hooksPath`, `alias.`, `include`, `status.`, `filter.`) и файлы Claude вне git (`env -i PATH=/usr/bin:/bin /usr/bin/git -c core.fsmonitor=false status --porcelain --ignored -uall -- .claude CLAUDE.local.md .mcp.json`). Что-то неожиданное — чужой код: пункт 4. Код, который уже задал окружение сессии или работал как root, этот осмотр может обмануть (`trading/results/recheck6_attack.md`, M06).»

2. Замена в п. 2 о `--expect` — текст исполнителя без изменений.
3. Дополнение в конец п. 4 о `git show` своих коммитов — текст исполнителя без изменений.
4. В пункт о публичном репозитории, по желанию, добавить в конец:

   > «Файлы, которые кто-то с правом записи положит в `server-sync`, сервер скачивает в `trading/live/state/_sync/worktree/`; с включённым git-lfs он при этом обращается к адресу из этих файлов (`trading/results/recheck6_attack.md`, N2-r6).»

## 5. Для оркестратора

1. Блокирующих нет. До READY желательно:
   - N1-r6 — текст (4 места) и, по желанию, код;
   - N2-r6 — код (1) и (2), текст (3);
   - N3-r6 — текст README п. 2 и п. 3.

   После правок — повторно M03, M04a–c, M06 (`results/recheck6_attack.py`). Doccheck надо будет перевести на новые фразы.
2. Если оркестратор считает IP сервера персональными данными по смыслу границы, N2-r6 становится блокирующим. Тогда до READY нужен хотя бы код (1). Он однострочный, проверен в `srv/lfst/t.py`.
3. Проверить на платформе и на сервере:
   - настроен ли git-lfs на сервере владельца (команда из N2-r6 (3));
   - всё из раздела 6 исполнителя (поведение сред, сессия на номере, ruleset).
4. Первая строка ранбука — `DRAFT v0.20`; READY ставите вы.

## 6. Что не удалось проверить

- **Поведение платформы** (сохраняет ли среда папку или контейнер между сессиями, хуки из другой версии, возобновление с вершины ветки) — не проверялось. M06 и M06f эмулируют сохранённую папку и окружение, которое записал бы хук. Настоящий хук Claude Code не запускался.
- **Загрузка вложенного `CLAUDE.md` из `_sync/worktree`.** Подгрузит ли Claude Code на сервере `trading/live/state/_sync/worktree/CLAUDE.md` при чтении файлов этой папки — по документации Claude Code вложенные `CLAUDE.md` грузятся при чтении файлов в их папке. Вживую не проверялось.
- **git-lfs на сервере владельца** — нет данных. Модель M04 ставит фильтр в `~/.gitconfig`, как делает `git lfs install`. В этом облачном контейнере фильтр системный и с `--skip`.
- **Настоящий ответ GitHub на анонимный запрос к приватному репозиторию** — не проверялся, GitHub я не трогал.
- **Настоящий сервер**, cron, systemd, уровень 2 с настоящим Claude Code, Python 3.8/3.9, git старше 2.34 — не проверялись. Песочница: git 2.43, git-lfs 3.4.1, Python 3.11.

## Источники

- Локальные, 07.12.2026:
  - отчёты `trading/results/kit_round6_fix.md`, `kit_round5_fix.md`, `kit_round5_fix_r2.md`, `recheck5_attack.md`, `recheck5_attack_r2.md`, `recheck5_operator.md`, `recheck5_operator_r2.md`;
  - скрипты кругов 2–6 из раздела 1;
  - комплект `trading/deploy/*` рабочего дерева поверх `157cd33`;
  - `STATUS.md` (абзац «Правило для облачных сессий» и пункт о публичном репозитории, коммит `622265f`; только чтение).
- Песочница `/tmp/claude-0/s/914018208470/scratchpad/recheck6_attack/`: `log/go1_*`, `log/tests/`, `log/scripts/`, `log/m_final.txt`, `srv/lfst/t.py`.
- Документация Claude Code о загрузке `CLAUDE.md` из подпапок — по памяти модели, [provider docs], не перечитана; проверить.
- GitHub: обращений не было.
- Инструменты: git 2.43, git-lfs 3.4.1, OpenSSH `/usr/bin/ssh-keygen`, Python 3.11.
