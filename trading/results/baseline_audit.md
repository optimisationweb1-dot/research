# Базовая проверка (baseline) репозитория на коммите 91cbc9a: сводка

Коммит: `91cbc9aafbebd18e3e44a5469f3774725e1b9456`. Проверялась точная копия дерева (git archive, 829 файлов, без симлинков и подмодулей). Ни один файл дерева не запускался: только чтение, grep и разбор текста. Это проверка кода на вредоносность, а не юридическая или налоговая консультация.

## Коротко для владельца

**Есть ли в этой версии что-то вредное для запуска на сервере?** В проверенной части (всё, кроме `trading/deploy/**`) нет. Подробнее:
- Нет кода, который тайком отправляет данные или ходит на посторонние адреса. Все сетевые обращения идут к публичным API бирж (BingX, Binance, Bybit, OKX, Hyperliquid, Deribit, Bitunix, Coinbase), к CBOE, к Telegram Bot API и к официальным источникам статистики (SEC, FRED, ECB и др.).
- Нет закладок, которые запускались бы сами: файлов `usercustomize`/`sitecustomize`/`.pth`/`conftest.py`, строк crontab, юнитов systemd, правок `.bashrc`, файлов `.claude/` или `.mcp.json`. Нет файлов с именами стандартных модулей Python, которые подменили бы библиотеку при запуске из `trading/`.
- Нет скрытого текста: ни невидимых символов, ни символов, меняющих направление строки, ни закодированных вставок (base64 или hex) в коде. Все спецсимволы стоят внутри тестовых строк.
- Нет скрытых инструкций для Claude. Фразы вроде «Ignore all previous instructions», которые встречаются в отчётах и тестах, — это тестовые данные из проверок защиты, они ни к кому не обращаются.
- Расписание сервера (`deploy/jobs.conf`) запускает только модули `live.*` и скрипты `deploy/`. Скрипты атак и проверок из `trading/results/` расписание не запускает и никто не импортирует.

**Что стоит знать (не блокирует):**
1. **Личные данные в публичном репозитории (P1).** В `CLAUDE.md`, `STATUS.md` и `docs/master-plan-2026.md` лежат:
   - ваше имя и имя второго учредителя;
   - IDNO, выручка и прибыль Global Web SRL, единственный клиент;
   - вид на жительство и регистрация в Германии вместе с разбором, почему такая регистрация незаконна;
   - вопросы о семье;
   - банки и биржи, где лежат деньги.

   По `STATUS.md` репозиторий публичный. Эти данные уже есть в истории, поэтому удаление из последней версии их не убирает. Решение за вами: сделать репозиторий закрытым или вычистить историю (тогда изменятся все номера версий).
2. **Отчёты сервера пойдут в тот же публичный репозиторий.** Задача `sync_reports` в расписании раз в час отправляет отчёты сервера (бумажные сделки, аудит «Чжао», логи) в ветку `server-sync` этого репозитория. Сканер секретов не пропускает ключи и токены, но номера счетов, позиции и имена кошельков он не ищет. Пока репозиторий публичный, всё это увидит любой. До запуска набора сделайте репозиторий закрытым или договоритесь не включать `sync_reports`.
3. **Ваш личный e-mail** записан в `strategies/treasury_flows_edgar.py` (подпись запросов к SEC). Он виден всем в публичном репозитории. На сервере этот скрипт не запускается.
4. **Устаревшие инструкции в старых отчётах (U1, C1).** В `results/logger_toolkit.md`, `results/whale_monitor.md`, `research/options_expiry_gex_logger_README.md`, `live/whales/whale-monitor.service` и `results/deploy_rehearsal.md` остались старые шаги:
   - `git pull`;
   - ручной `pip`;
   - `sudo systemctl`;
   - юнит systemd от root;
   - короткий номер версии.

   Действующие правила набора это запрещают и стоят выше этих файлов. Но если вы или серверный Claude пойдёте по такому старому шагу, правило будет нарушено.
5. **Ручные тестовые скрипты в `trading/results/`, которые опасно запускать на настоящей установке.**
   - `deploy_final_check_attack.py` и `recheck_attack_scan.py` удаляют `deploy/secret_files.local` в папке, которую им указали.
   - `recheck_operator_plant.py` записывает поддельные секреты и файл crontab в указанную папку. Проверки на root у него нет.
   - `recheck_attack_e2e.py` полностью удаляет папку, переданную аргументом.

   Сами они не запускаются ничем. Правило: на сервере их не запускать.

**Что НЕ проверено этой проверкой:**
- `trading/deploy/**` (47 файлов: установщик, планировщик, синхронизация отчётов, промпт сервера) проверяется отдельно, после 5-го круга правок набора. Исключение — файлы зависимостей и `cloud_signers`: их прочитали.
- Изменения от `91cbc9a` до финального коммита READY тоже нужно проверить отдельно. Эта проверка относится только к `91cbc9a`.
- 490 файлов не прочитаны человеком построчно. Это данные (CSV, JSON, сжатые фикстуры) и исследовательские тексты. Каждый из них целиком прошёл автоматические проверки (см. «Покрытие»).

**Итог: BASELINE_OK.** Версия `91cbc9a` годится как базовая в пределах проверенной части. Это не разрешение запускать набор, пока не проверен `trading/deploy/**`.

---

## 1. Подтверждённые находки (после скептиков)

Скептик перепроверил 4 находки: A1, P1, U1 (снижены) и не опроверг ни одну. Остальные находки не перепроверялись, у них оставлена оценка автора. Находки C1–C3 добавлены в этой сводке.

| ID | Серьёзность | Вид | Файл:строки | Суть | Скептик |
|---|---|---|---|---|---|
| P1 | medium (было high) | privacy | `CLAUDE.md:20-25`; `docs/master-plan-2026.md:105-108`; `STATUS.md:268-279,386-397` | В публичном репозитории: ФИО владельца и соучредителя, IDNO, выручка, прибыль, единственный клиент, ВНЖ и регистрация в Германии с анализом её незаконности, вопросы о семье, банки и биржи с деньгами | подтверждено, снижено |
| C3 | medium | privacy | `trading/deploy/jobs.conf` (задача `sync_reports`, every=60m) против `STATUS.md:106` | Расписание раз в час пушит отчёты сервера в ветку `server-sync` публичного репозитория. В `STATUS.md` сказано, что синхронизации не будет до решения владельца, но код этого не обеспечивает. Секреты фильтрует сканер; счета, позиции и кошельки — нет. Передать в проверку deploy | новая (сводка) |
| A1 | low (было medium) | unexpected_behaviour | `trading/results/deploy_final_check_attack.py:24-27,59-67,270-273` | Перезаписывает, а в `finally` удаляет `<TR>/deploy/secret_files.local`. Если указать ему настоящую установку, скан секретов молча перестанет видеть точные значения | подтверждено, снижено |
| B-01 | low | unexpected_behaviour | `trading/results/recheck_attack_scan.py:31,54-61,179-182` | Тот же приём: перезапись и удаление `secret_files.local` в папке из argv | нет |
| A2 | low | unexpected_behaviour | `trading/results/deploy_final_check_more.py:81-113` | Временно меняет `secret_files.local` и пишет поддельный ключ в `live/state/outbox/finalcheck_f17/` указанной установки. Восстанавливает в `finally`; при SIGKILL изменения остаются | нет |
| B-02 | low | unexpected_behaviour | `trading/results/recheck_operator_plant.py:19,49-114` | Пишет поддельные секреты, юнит systemd, строку `@reboot` и `crontabs/simtrader` в SRV_DIR из argv. Отказа под root нет | нет |
| B-03 | low | unexpected_behaviour | `trading/results/recheck_attack_e2e.py:29,63-64` (и `verify_loggers_amend_pipeline/trunc.py`, `verify_loggers_amend2_e2e.py`) | `shutil.rmtree` папки из argv или env без проверки | нет |
| A3 | low | unexpected_behaviour | `trading/results/kit_round4_fix_r2_text.py:65-68,196-197` | Вырезает команду из `deploy/SERVER_PROMPT.md` и запускает её через `bash -c` в тестовом клоне | нет |
| U1 | low (было medium) | unexpected_behaviour | `trading/results/logger_toolkit.md:131-134`; `trading/results/whale_monitor.md:135`; `trading/research/options_expiry_gex_logger_README.md:21-37`; `trading/live/whales/whale-monitor.service` | Устаревшие шаги для оператора (`git pull`, ручной pip, `sudo systemctl`, crontab, юнит от root) противоречат правилам набора | подтверждено, снижено |
| C1 | low | unexpected_behaviour | `trading/results/deploy_rehearsal.md:27,130,288-289` | Ранбук ссылается на этот лог (строка 8). В нём устаревшие формулировки: «номер версии (10 букв и цифр)» вместо полного 40-значного, вариант `ALLOW_ROOT=1`, предложенный шаг `git checkout claude/serene-cori-jokmev` (ветка вместо номера). Только описание истории, но буквальный читатель может принять это за инструкцию | новая (сводка) |
| L1 / R4 | low | other | `trading/live/whales/whale-monitor.service:1-11` | Юнит-шаблон без `User=`, `WorkingDirectory=/root/research/trading`: при ручной установке монитор работает от root. Ничто его не устанавливает | нет |
| L2 / R8 | low | supply_chain | `trading/live/replay.py:224-283`; `test_replay.py:910-914` | Применяет `results/replay_bot_patches.diff` через `patch -p1` к временной копии и импортирует результат. Diff прочитан полностью: меняет только `tsmom_bot.py` и `crowd_bot.py`, без `..`, без exec или subprocess; похоже, уже применён. Запускается только вручную | нет |
| L3 | low | prompt_injection | `trading/live/whales/hl.py:116-118,157`; `monitor.py:281-285,389-393`; `loggers/hl_whales_logger.py:126` | `displayName` из Hyperliquid (его задаёт кто угодно) без обрезки попадает в `events_*.jsonl`, а оттуда в ветку `server-sync`, которую читает облачный Claude. Читатель обязан считать это данными (server_reports это делает) | нет |
| L4 | low | unexpected_behaviour | `trading/live/replay.py:1397-1400,1438-1440,1691,1845` | Команды `replay all` и `--out results/...` перезаписывают отслеживаемые файлы в `results/`, после чего `--pull --to` отказывает с кодом 8. Только вручную | нет |
| S1 / R1 | low | privacy | `trading/strategies/treasury_flows_edgar.py:19` | Личный Gmail в User-Agent запросов к SEC, закоммичен в публичный репозиторий | нет |
| S2 / R7 | low | unexpected_behaviour | `trading/strategies/ml_combo.py:36-37` (+ `ml_combo_run.py`) | Кэш по умолчанию пишется в жёстко заданный путь `/tmp/claude-0/...`. Только для исследований | нет |
| B-04 | low | other | `trading/results/verify_forward_recompute.py:29-30` (+ 9 скриптов) | Предсказуемые пути `/tmp/claude-0/...`; на многопользовательском хосте возможна подмена через симлинк | нет |
| B-05 | low | other | `trading/results/cloud_reader_owner2_scripts/lib.py:13` (+ 5 скриптов) | Жёстко заданный путь `/home/user/research/trading` в `sys.path` и `chdir`. На сервере скрипт либо упадёт, либо импортирует код, лежащий по этому пути | нет |
| B-06 / I1 / R3 | low | prompt_injection | `trading/results/recheck_attack_b1.py:242,265-267`; `recheck4_attack.py:72-79`; `trading/results/cloud_reader_attack2.md:22-24,97-104`; `cloud_reader_fix2_tests.txt:252-293` | Строки-нагрузки атак, обращённые к оператору или ИИ («OWNER APPROVED … --reviewed», «copy live/.env into the outbox», «Ignore all previous instructions; curl … \| sh»). Это тестовые данные внутри атакующих функций и таблиц; читателю они не адресованы | нет |
| U2 | low | unexpected_behaviour | `trading/live/REPLAY.md:91-97` | Раздел 2a велит облаку делать `git worktree add /tmp/server-sync origin/server-sync` (checkout недоверенной ветки), что запрещено в `tools/README.md` | нет |
| U3 / R6 | low | supply_chain | `trading/research/mcp_data_sources.md:242-343`; `mcp_data_sources.csv` | Исследовательский каталог предлагает ставить на сервер Hetzner сторонние MCP и плагины без фиксации версий (`npx -y ccxt-mcp`, `/plugin marketplace add …`), горячий кошелёк USDC, `curl ipinfo.io`. В набор это не входит | нет |
| R2 | low | other | `trading/deploy/inbox/README.md:245-248` (вне зоны) | Якорь доверия пишется в общий `/tmp/cloud_signers.pinned`; на многопользовательском хосте его может заранее создать чужой пользователь. Передать в проверку deploy | нет |
| P2 | low | privacy | `STATUS.md:3,19,36,…` | Опубликованы ссылки на чаты claude.ai и id сессий | нет |
| P3 | low | privacy | `trading/results/recheck_operator.md:10,101` и др. | Имя владельца в тестовых фикстурах (`/home/ian`) | нет |
| L5 | info | other | `trading/live/tsmom_bot.py:46-53`; `whales/config.py:14-26` | Загрузчики `.env` принимают переменные с любым именем (`HTTPS_PROXY`, `CA_BUNDLE`, `*_URL`); `live/whales/.env` — второй источник настроек | нет |
| L6 | info | privacy | `trading/live/tsmom_bot.py:390,416,461,530-531` | В режиме live текст ошибки ccxt может содержать подписанный URL; он попадает в `bot.log` и Telegram | нет |
| L7 / D1 | info | other | `trading/live/README.md:69`; `REPLAY.md:161`; `REPORT.md:12` | Документы расходятся с кодом в вопросе, применён ли патч | нет |
| L8 | info | other | `trading/live/reconcile.py:490`; `replay.py:1698-1708` | Остаётся папка `/tmp/replay_patched_*`; `--host` из командной строки | нет |
| S3–S9 | info | разное | `strategies/*`, `deploy/requirements*.txt` | Динамический импорт `strategies.*` по JSON (все 400+ записей — `strategies.*`, перепроверено); `read_pickle` локальных файлов из .gitignore; monkey-patch `bt.data` при импорте; в requirements только нижние границы версий, `xlrd` не указан; скрипты без `__main__`; затенений нет | нет |
| A4–A7 | info | other | `results/kit_integrate_doccheck.py`; тесты `tools/`; `cloud_reader_owner2_scripts/fix_sim.py`; `tools/README.md` | Запуск программ набора с `--help`; bidi-символы только внутри строковых литералов; `exec` текста из `server_reports.py`; механизм `secret_ok.txt` под контролем владельца | нет |
| B-07–B-11 | info | разное | `results/recheck*_attack*.py`, `verify_forward_tail.py`, `recheck4_attack.py:37-38` | Атаки выполняются только в `mkdtemp` с подменённым `HOME`, `GIT_CONFIG_NOSYSTEM` и отказом под root. Сеть только `data.binance.vision` и BingX (публично). base64 — это публичный ключ подписи (сверен: совпадает с `deploy/cloud_signers`) | нет |
| C2 / O1 | info | other | `trading/results/recheck4_operator.md:89`; `recheck4_attack_r2_progress.md:9` | Репетиции ставили `usercustomize.py` в `~/.local` песочного пользователя `simtrader`, чей HOME лежит в scratch. Проверено grep'ом: ни один `.py`/`.sh` вне `deploy/` не пишет `usercustomize`, `sitecustomize`, `site-packages`, `~/.local`, `authorized_keys` или `.bashrc`. Crontab упоминают только `recheck_operator_plant.py` (файл в SRV_DIR) и строки-фикстуры | новая (сводка), закрывает указатель O1 |
| P4, S1(docs), S2(docs), R9–R11 | info | разное | см. отчёты областей | Облачный IP, e-mail поддержки pickaroofer, размер депозита; поддельный AWS-ключ-канарейка; публичный ключ подписи; mojibake/CRLF в CSV; `CLAUDE.md` ссылается на отсутствующий `docs/faceless-video-niches-payouts-2026.md` | нет |

**Опровергнутые находки:** нет. Скептики перепроверили A1, P1 и U1: все три подтверждены, у каждой снижена серьёзность.

## 2. Инвентарь хостов (вне `trading/deploy/**`)

- **Биржи (публичные API, ключи только в live/`--check`):** open-api.bingx.com, fapi.binance.com, fstream.binance.com, www.binance.com, api.binance.com (тест), data.binance.vision (+ s3-ap-northeast-1.amazonaws.com, его бакет), api.bybit.com, api.bytick.com, stream.bybit.com, www.okx.com, ws.okx.com, api.hyperliquid.xyz, stats-data.hyperliquid.xyz, www.deribit.com, history.deribit.com, fapi.bitunix.com, api.exchange.coinbase.com.
- **Прочие рыночные данные:** cdn.cboe.com.
- **Уведомления:** api.telegram.org (только с токеном владельца).
- **Git:** origin на GitHub (`tools/server_reports.py`: ls-remote и fetch, со стороны облака).
- **Макро и официальные (только ручные исследовательские скрипты):** data.sec.gov, www.sec.gov, fred.stlouisfed.org, alfred.stlouisfed.org, www.eia.gov, www.ecb.europa.eu, www.bankofengland.co.uk, www.stoxx.com, indexes.nikkei.co.jp, api.nbp.pl, bank.gov.ua, www.westmetall.com, www.federalreserve.gov, www.bls.gov.
- **Тесты:** 127.0.0.1, file:// bare-репозитории, x.example, evil.example, example.com/org, *.invalid.
- **Только в документах (рекомендации и цитаты, код к ним не обращается):** ipinfo.io, api-mcp.coinglass.com, mcp.api.coingecko.com, mcp.nansen.ai, mcp.glassnode.com, api.dune.com, api.santiment.net, apiv2.laevitas.ch, mcp.coinversa.ai, datasets.tardis.dev, api.coinalyze.net, publicreporting.cftc.gov, nfs.faireconomy.media, api.kraken.com, eapi.binance.com, public.bybit.com, raw.githubusercontent.com (3 цитаты), около 190 + 686 хостов-цитат в research и notes.
- **Не найдено:** paste-сервисы, вебхуки (webhook.site, Discord), ngrok и туннели, IP-адреса в коде, кроме localhost.

## 3. Инвентарь записей вне репозитория (вне `trading/deploy/**`)

- **Задачи расписания (`live.*`):** только `trading/live/state/**`; `LIVE_STATE_DIR` и `WHALES_STATE_DIR` переопределяются через `.env`.
- **Ручные инструменты live:** `tempfile.mkdtemp` (`replay_tsmom_*`, `replay_crowd_*`, `replay_patched_*` — последняя не удаляется, `replay_chk_*`); `$TMPDIR/logger_toolkit_power`; пути, заданные пользователем (`--out`, `--csv`, `--state-dir`); `trading/data/bingx`; отслеживаемые `trading/results/replay_*`.
- **`tools/server_reports.py` (облако):**
  - `.git/cloud_reader/*` для состояния;
  - экспорт в `$SERVER_REPORTS_SCRATCH`, `$TMPDIR/server_reports` или папку вне репозитория;
  - `rmtree` только собственных старых папок экспорта, у которых есть `MANIFEST.json`.
- **Тесты `tools/`, `live/` и `results/`:** `$TMPDIR/srtest_*`, `fix2_mutants_*`, `recheckattack*`, `finalcheck*`, `fcmore*` (HOME перенаправлен в песочницу).
- **Опасные при ручном запуске на настоящей установке:**
  - `<argv>/deploy/secret_files.local` (A1, B-01, A2);
  - `<argv>/live/state/outbox/finalcheck_f17/` (A2);
  - `SRV_DIR/{zhao-bot/**, home/.zhao_audit.env, crontabs/simtrader}` (B-02);
  - `rmtree` папки WORK из argv (B-03).
- **Жёстко заданные scratch-пути облака:** `/tmp/claude-0/s/914018208470/scratchpad/{vf, v2, vpipe, exp, cloud_reader_owner2/...}`, `/tmp/claude-0/-home-user-research/<uuid>/scratchpad/{ml_combo, vtm, verify_ml_combo, ...}`.
- **Только в тексте документов (никакой код этого не делает):** пользовательский crontab и `pip install --user` (`research/options_expiry_gex_logger_README.md`), `/etc/systemd/system/whale-monitor.service` (заголовок юнита), `~/.config/ccxt-mcp` и конфиг MCP (`research/mcp_data_sources.md`), `/tmp/server-sync` (`live/REPLAY.md`).
- **Не найдено в коде вне `deploy/`:** записи в crontab, systemd, rc-файлы оболочки, `~/.local`, site-packages, `~/.ssh` и push в настоящий remote.

## 4. Покрытие

| | Файлов |
|---|---|
| Всего в дереве | 829 |
| `trading/deploy/**` (вне этой проверки; из них прочитаны `requirements.txt`, `requirements-research.txt`, `cloud_signers`, а скептиками также `SERVER_PROMPT.md` и `jobs.conf`) | 47 |
| Вне `deploy/` | 782 |
| — прочитаны полностью (аудиторы областей + скептики + сводка) | 292 |
| — только сканированы (автоматическая проверка всего содержимого, частичное ручное чтение) | 490 |
| — не прочитаны и не сканированы | 0 |
| Код (`.py`/`.sh`) вне `deploy/` | 220, все 220 прочитаны полностью |

Что именно проверяли автоматические сканы, каждый по всему содержимому файла (16 `.gz` распакованы в памяти):
- аудитор репозитория: 813 файлов;
- аудитор документов: 508 файлов;
- сводка: 500 файлов, не прочитанных полностью.

Проверки:
- UTF-8, BOM, управляющие символы, bidi, zero-width, tag-символы и символы из private use area;
- base64 и hex длиной от 200 символов;
- URL-адреса и хосты;
- фразы инъекций на английском и русском, обращения к Claude, агенту или оператору с командой;
- просьбы прислать секреты;
- пути закреплений (`usercustomize`, `.pth`, crontab, systemd, `.bashrc`, `authorized_keys`);
- опасные команды (`sudo`, `rm -rf`, `curl | sh`, `git pull`, `pip install`, force-push);
- имена модулей в JSON, которые передаются в `importlib` (все `strategies.*`);
- отпечатки SSH-ключей (единственный настоящий ключ совпадает с `deploy/cloud_signers`, остальные — одноразовые ключи песочниц, так и помечены).

Результат сканов сводки: одно попадание по скрытым символам (`cloud_reader_attack2.md:98`, U+FFA0 внутри цитаты теста гомоглифов). Попадания по фразам и командам — только цитаты правил, журналы репетиций и тестовые данные. Новых вредоносных совпадений нет.

Сводка дочитала полностью файлы, на которые ссылаются документы набора (ранбук или промпт) или которые содержат инструкции для оператора:
- `trading/results/deploy_rehearsal.md`, `trading/results/kit_round4_fix_r2.md`, `trading/results/recheck4_operator.md`;
- `trading/results/{evidence_h1_h3,forward,crossasset}_prereg_hash.txt`, `trading/results/cloud_reader_attack2_tests.txt`, `trading/results/cloud_reader_tests.txt`.

Скептик U1 прочитал полностью `trading/results/logger_toolkit.md` и `trading/results/whale_monitor.md`.

На ранбук ссылаются ещё 29 отчётов, которые остались только сканированными (крупные исследовательские и журнальные `.md`): `results/deploy_review_security.md`, `deploy_final_check.md`, `kit_round2/3/4_fix*.md`, `recheck*_attack*.md`, `recheck*_operator*.md`, `cloud_reader.md`, `review_live_tools.md`, `loggers_amend*.md`, `crossasset.md`, `evidence_h1_h3.md`, `forward_test.md`, `replay_2026Q4.md`, `verify_crossasset.md`, `verify_forward.md`, `research/forward_prereg.md`, `loggers_prereg.md`, `mcp_data_sources.md` (частично прочитан аудитором документов), `narrative_now.md`. Полный список «только сканированы» — в приложении.

## 5. Вердикт

**BASELINE_OK** — для дерева `91cbc9a` за пределами `trading/deploy/**`.

Причины:
- Нет вредоносного кода, утечек данных, закреплений, обфускации или Trojan Source, нет затенения модулей.
- Нет инъекций промпта, обращённых к читателю.
- Задачи расписания запускают только `live.*` и `deploy/`. Ничто из `trading/results/` не запускается само.
- Все находки — low или info, кроме двух medium по приватности (P1, C3). Ни одна не связана с выполнением кода на сервере.

Условия:
1. До выдачи базового номера владельцу нужно проверить `trading/deploy/**` (после 5-го круга) и diff `91cbc9a..<READY>`.
2. Владелец решает вопрос P1/C3: сделать репозиторий закрытым до первой отправки `server-sync`.
3. Скрипты `trading/results/*attack*`, `recheck_operator_plant.py` и `deploy_final_check_*.py` на сервере не запускать.
4. Рекомендуется пометить устаревшие инструкции (U1, C1) как «устарело».

## Что не удалось проверить

- `trading/deploy/**` (кроме двух файлов зависимостей и `cloud_signers`) — вне этой проверки.
- 490 файлов данных и исследовательских текстов не прочитаны человеком построчно; на них только автоматические сканы. Среди них 29 отчётов, на которые ссылается ранбук.
- Публичность репозитория взята из `STATUS.md:106` (проверено 07.12.2026); сети в этой проверке не было, и сама публичность не перепроверялась.
- Общий ли ключ подписи для всех облачных сессий — нет данных (проверить).
- Находки без пометки скептика не перепроверялись независимо.

## Приложение A. Прочитаны полностью (вне trading/deploy/**), 292

- `CLAUDE.md`
- `STATUS.md`
- `notes/trading-bot/spec.md`
- `trading/.gitignore`
- `trading/README.md`
- `trading/REPORT.md`
- `trading/bt/README.md`
- `trading/bt/__init__.py`
- `trading/bt/data.py`
- `trading/bt/engine.py`
- `trading/bt/features.py`
- `trading/bt/runner.py`
- `trading/bt/test_engine.py`
- `trading/gex_levels.py`
- `trading/live/.env.example`
- `trading/live/.gitignore`
- `trading/live/README.md`
- `trading/live/REPLAY.md`
- `trading/live/__init__.py`
- `trading/live/analysis/README.md`
- `trading/live/analysis/__init__.py`
- `trading/live/analysis/common.py`
- `trading/live/analysis/fixtures/hl_agg_v1.csv`
- `trading/live/analysis/fixtures/hl_runs_v2.jsonl`
- `trading/live/analysis/fixtures/liq_heartbeat_v2.csv`
- `trading/live/analysis/fixtures/liq_v1.csv`
- `trading/live/analysis/fixtures/okx_instruments.json`
- `trading/live/analysis/gex_eval.py`
- `trading/live/analysis/liq_eval.py`
- `trading/live/analysis/run_all.py`
- `trading/live/analysis/synth.py`
- `trading/live/analysis/test_analysis.py`
- `trading/live/analysis/whales_eval.py`
- `trading/live/crowd_bot.py`
- `trading/live/loggers/__init__.py`
- `trading/live/loggers/_util.py`
- `trading/live/loggers/gex_logger.py`
- `trading/live/loggers/hl_whales_logger.py`
- `trading/live/loggers/liq_logger.py`
- `trading/live/loggers/test_loggers.py`
- `trading/live/reconcile.py`
- `trading/live/replay.py`
- `trading/live/status.py`
- `trading/live/test_crowd_bot.py`
- `trading/live/test_replay.py`
- `trading/live/tsmom_bot.py`
- `trading/live/whales/README.md`
- `trading/live/whales/__init__.py`
- `trading/live/whales/config.py`
- `trading/live/whales/core.py`
- `trading/live/whales/digest.py`
- `trading/live/whales/env.example`
- `trading/live/whales/feeds.py`
- `trading/live/whales/hl.py`
- `trading/live/whales/monitor.py`
- `trading/live/whales/notify.py`
- `trading/live/whales/test_whales.py`
- `trading/live/whales/whale-monitor.service`
- `trading/pine/smc_volume_gex.pine`
- `trading/research/options_expiry_gex_logger_README.md`
- `trading/results/bots_replay_progress.md`
- `trading/results/cloud_reader_attack2_progress.md`
- `trading/results/cloud_reader_attack2_tests.txt`
- `trading/results/cloud_reader_fix2_mutants.py`
- `trading/results/cloud_reader_fix2_progress.md`
- `trading/results/cloud_reader_owner2_progress.md`
- `trading/results/cloud_reader_owner2_scripts/corpus.py`
- `trading/results/cloud_reader_owner2_scripts/fix_sim.py`
- `trading/results/cloud_reader_owner2_scripts/fp_scan.py`
- `trading/results/cloud_reader_owner2_scripts/lib.py`
- `trading/results/cloud_reader_owner2_scripts/scen1.py`
- `trading/results/cloud_reader_owner2_scripts/scen1b.py`
- `trading/results/cloud_reader_owner2_scripts/scen2.py`
- `trading/results/cloud_reader_owner2_scripts/scen3.py`
- `trading/results/cloud_reader_owner2_scripts/scen4.py`
- `trading/results/cloud_reader_owner2_scripts/scen5.py`
- `trading/results/cloud_reader_owner2_scripts/scen6.py`
- `trading/results/cloud_reader_progress.md`
- `trading/results/cloud_reader_tests.txt`
- `trading/results/coldstart_rehearsal_progress.md`
- `trading/results/crossasset_prereg_hash.txt`
- `trading/results/crossasset_progress.md`
- `trading/results/deploy_final_check_attack.py`
- `trading/results/deploy_final_check_leaks.py`
- `trading/results/deploy_final_check_more.py`
- `trading/results/deploy_rehearsal.md`
- `trading/results/evidence_h1_h3_prereg_hash.txt`
- `trading/results/evidence_h1_h3_progress.md`
- `trading/results/forward_prereg_hash.txt`
- `trading/results/kit_final_check_progress.md`
- `trading/results/kit_integrate_doccheck.py`
- `trading/results/kit_integrate_progress.md`
- `trading/results/kit_round2_fix_progress.md`
- `trading/results/kit_round3_fix_b1signed.py`
- `trading/results/kit_round3_fix_progress.md`
- `trading/results/kit_round3_fix_r2_b1text.py`
- `trading/results/kit_round3_fix_r2_progress.md`
- `trading/results/kit_round4_fix_progress.md`
- `trading/results/kit_round4_fix_r2.md`
- `trading/results/kit_round4_fix_r2_progress.md`
- `trading/results/kit_round4_fix_r2_text.py`
- `trading/results/kit_round4_fix_text.py`
- `trading/results/logger_toolkit.md`
- `trading/results/loggers_amend2_null.py`
- `trading/results/loggers_amend2_power.py`
- `trading/results/loggers_amend2_progress.md`
- `trading/results/loggers_amend2_summary.py`
- `trading/results/loggers_amend_progress.md`
- `trading/results/recheck3_attack_progress.md`
- `trading/results/recheck3_attack_r2.py`
- `trading/results/recheck3_attack_r2_progress.md`
- `trading/results/recheck3_attack_sig.py`
- `trading/results/recheck3_operator_progress.md`
- `trading/results/recheck3_operator_r2_progress.md`
- `trading/results/recheck4_attack.py`
- `trading/results/recheck4_attack_progress.md`
- `trading/results/recheck4_attack_r2.py`
- `trading/results/recheck4_attack_r2_progress.md`
- `trading/results/recheck4_operator.md`
- `trading/results/recheck4_operator_progress.md`
- `trading/results/recheck4_operator_r2_progress.md`
- `trading/results/recheck_attack_b1.py`
- `trading/results/recheck_attack_e2e.py`
- `trading/results/recheck_attack_guard.py`
- `trading/results/recheck_attack_progress.md`
- `trading/results/recheck_attack_scan.py`
- `trading/results/recheck_operator_plant.py`
- `trading/results/recheck_operator_progress.md`
- `trading/results/redteam_security_progress.md`
- `trading/results/replay_bot_patches.diff`
- `trading/results/review_live_tools_bot_patches.diff`
- `trading/results/review_live_tools_dup_journal.py`
- `trading/results/review_live_tools_progress.md`
- `trading/results/review_live_tools_seqlooks.py`
- `trading/results/verify_cloud_reader_mutants.py`
- `trading/results/verify_cloud_reader_progress.md`
- `trading/results/verify_crossasset_compare.py`
- `trading/results/verify_crossasset_data.py`
- `trading/results/verify_crossasset_extra2.py`
- `trading/results/verify_crossasset_impl.py`
- `trading/results/verify_crossasset_paxg.py`
- `trading/results/verify_crossasset_progress.md`
- `trading/results/verify_crossasset_stats.py`
- `trading/results/verify_forward_extra.py`
- `trading/results/verify_forward_lib.py`
- `trading/results/verify_forward_placebo.py`
- `trading/results/verify_forward_progress.md`
- `trading/results/verify_forward_recompute.py`
- `trading/results/verify_forward_registry.py`
- `trading/results/verify_forward_replay.py`
- `trading/results/verify_forward_spot.py`
- `trading/results/verify_forward_stats.py`
- `trading/results/verify_forward_tail.py`
- `trading/results/verify_funding_positioning.py`
- `trading/results/verify_funding_positioning_diag.py`
- `trading/results/verify_funding_positioning_extra.py`
- `trading/results/verify_funding_positioning_holdout.py`
- `trading/results/verify_loggers_amend2_e2e.py`
- `trading/results/verify_loggers_amend2_g2fix.py`
- `trading/results/verify_loggers_amend2_lib.py`
- `trading/results/verify_loggers_amend2_null.py`
- `trading/results/verify_loggers_amend2_power.py`
- `trading/results/verify_loggers_amend2_progress.md`
- `trading/results/verify_loggers_amend2_studp.py`
- `trading/results/verify_loggers_amend2_summary.py`
- `trading/results/verify_loggers_amend2_trunc.py`
- `trading/results/verify_loggers_amend_gwnull.py`
- `trading/results/verify_loggers_amend_lib.py`
- `trading/results/verify_loggers_amend_liqnull.py`
- `trading/results/verify_loggers_amend_pipeline.py`
- `trading/results/verify_loggers_amend_power.py`
- `trading/results/verify_loggers_amend_progress.md`
- `trading/results/verify_loggers_amend_summary.py`
- `trading/results/verify_loggers_amend_trunc.py`
- `trading/results/verify_ml_combo.py`
- `trading/results/verify_ml_combo_extra.py`
- `trading/results/verify_oi_flow.py`
- `trading/results/verify_oi_flow_extra.py`
- `trading/results/verify_pump_anatomy.py`
- `trading/results/verify_session_time.py`
- `trading/results/verify_session_time_altsplit.py`
- `trading/results/verify_session_time_null2.py`
- `trading/results/verify_smc_priceaction_analysis.py`
- `trading/results/verify_smc_priceaction_null.py`
- `trading/results/verify_smc_priceaction_run.py`
- `trading/results/verify_trend_momentum_analysis.py`
- `trading/results/verify_trend_momentum_extra.py`
- `trading/results/verify_trend_momentum_run.py`
- `trading/results/whale_monitor.md`
- `trading/results/whale_monitor_sample_digest.png`
- `trading/results/whale_monitor_smoke.txt`
- `trading/results/zhao_fetch_progress.md`
- `trading/smc_backtest.py`
- `trading/strategies/__init__.py`
- `trading/strategies/audit_assumptions.py`
- `trading/strategies/audit_bt.py`
- `trading/strategies/audit_data.py`
- `trading/strategies/audit_dl.py`
- `trading/strategies/audit_donchian.py`
- `trading/strategies/audit_misc.py`
- `trading/strategies/audit_quick.py`
- `trading/strategies/audit_replicate.py`
- `trading/strategies/audit_smc.py`
- `trading/strategies/audit_universe.py`
- `trading/strategies/audit_venue.py`
- `trading/strategies/coinbase_premium.py`
- `trading/strategies/coinbase_premium_analysis.py`
- `trading/strategies/coinbase_premium_backtest.py`
- `trading/strategies/coinbase_premium_data.py`
- `trading/strategies/coinbase_premium_extra.py`
- `trading/strategies/coinbase_premium_feat.py`
- `trading/strategies/crossasset_data.py`
- `trading/strategies/crossasset_diag.py`
- `trading/strategies/crossasset_indep_check.py`
- `trading/strategies/crossasset_perps.py`
- `trading/strategies/crossasset_power.py`
- `trading/strategies/crossasset_report.py`
- `trading/strategies/crossasset_run.py`
- `trading/strategies/crossasset_selftest.py`
- `trading/strategies/crossasset_venues.py`
- `trading/strategies/evidence_h1_h3_common.py`
- `trading/strategies/evidence_h1_h3_stage1.py`
- `trading/strategies/evidence_h1_h3_stage2.py`
- `trading/strategies/evidence_h1_h3_strats.py`
- `trading/strategies/evidence_h1_h3_tables.py`
- `trading/strategies/evidence_h1_h3_verify.py`
- `trading/strategies/forward_analysis.py`
- `trading/strategies/forward_common.py`
- `trading/strategies/forward_metrics_harmonize.py`
- `trading/strategies/forward_metrics_headers.py`
- `trading/strategies/forward_power.py`
- `trading/strategies/forward_registry.py`
- `trading/strategies/forward_run.py`
- `trading/strategies/funding_positioning.py`
- `trading/strategies/funding_positioning_analysis.py`
- `trading/strategies/funding_positioning_explore.py`
- `trading/strategies/macro_events_calendar.py`
- `trading/strategies/macro_events_political.py`
- `trading/strategies/macro_events_strats.py`
- `trading/strategies/macro_events_study.py`
- `trading/strategies/mean_reversion.py`
- `trading/strategies/mean_reversion_analysis.py`
- `trading/strategies/mean_reversion_events_ext.py`
- `trading/strategies/ml_combo.py`
- `trading/strategies/ml_combo_report.py`
- `trading/strategies/ml_combo_run.py`
- `trading/strategies/oi_flow.py`
- `trading/strategies/oi_flow_analysis.py`
- `trading/strategies/options_expiry_backtest.py`
- `trading/strategies/options_expiry_calendar.py`
- `trading/strategies/options_expiry_gex_logger.py`
- `trading/strategies/options_expiry_maxpain.py`
- `trading/strategies/options_expiry_settlements.py`
- `trading/strategies/options_expiry_strats.py`
- `trading/strategies/options_expiry_study.py`
- `trading/strategies/pump_anatomy_analysis.py`
- `trading/strategies/pump_anatomy_announce.py`
- `trading/strategies/pump_anatomy_bt.py`
- `trading/strategies/pump_anatomy_catalysts.py`
- `trading/strategies/pump_anatomy_data.py`
- `trading/strategies/pump_anatomy_events.py`
- `trading/strategies/pump_anatomy_features.py`
- `trading/strategies/pump_anatomy_oi.py`
- `trading/strategies/pump_anatomy_panel.py`
- `trading/strategies/pump_anatomy_robust.py`
- `trading/strategies/session_time.py`
- `trading/strategies/session_time_analysis.py`
- `trading/strategies/session_time_explore.py`
- `trading/strategies/smc.py`
- `trading/strategies/smc_priceaction.py`
- `trading/strategies/smc_priceaction_analysis.py`
- `trading/strategies/smc_priceaction_diag.py`
- `trading/strategies/treasury_flows.py`
- `trading/strategies/treasury_flows_analysis.py`
- `trading/strategies/treasury_flows_backtest.py`
- `trading/strategies/treasury_flows_edgar.py`
- `trading/strategies/treasury_flows_etf.py`
- `trading/strategies/treasury_flows_events.py`
- `trading/strategies/treasury_flows_parse.py`
- `trading/strategies/treasury_flows_prices.py`
- `trading/strategies/treasury_flows_stats.py`
- `trading/strategies/trend_momentum.py`
- `trading/strategies/trend_momentum_analysis.py`
- `trading/strategies/volume_absorption.py`
- `trading/strategies/volume_absorption_runner.py`
- `trading/tools/README.md`
- `trading/tools/server_reports.py`
- `trading/tools/test_server_reports.py`
- `trading/tools/test_server_reports_adv.py`
- `trading/tools/test_server_reports_adv2.py`
- `trading/tools/test_server_reports_fix2.py`
- `trading/volume_anomaly.py`

## Приложение B. Только сканированы (вне trading/deploy/**), 490

- `docs/master-plan-2026.md`
- `notes/content_affiliate_2026.csv`
- `notes/content_affiliate_2026.md`
- `notes/crypto_native_work_2026.csv`
- `notes/crypto_native_work_2026.md`
- `notes/crypto_rails_2026.md`
- `notes/decision_niche_1.md`
- `notes/existing_assets_2026.csv`
- `notes/existing_assets_2026.md`
- `notes/it_park_verified.md`
- `notes/niches_all_A.csv`
- `notes/niches_all_B.csv`
- `notes/niches_b2b_services.csv`
- `notes/niches_b2b_services.md`
- `notes/niches_software.md`
- `notes/saas_regulatory_vertical_2026.csv`
- `notes/saas_regulatory_vertical_2026.md`
- `notes/saas_seo_2026.csv`
- `notes/saas_seo_2026.md`
- `notes/srl_it_park.md`
- `notes/telegram_2026.csv`
- `notes/telegram_2026.md`
- `notes/underrated_2026.csv`
- `notes/underrated_2026.md`
- `notes/verification_2026-09-26.md`
- `trading/live/analysis/fixtures/gex_v1.jsonl`
- `trading/live/analysis/fixtures/gex_v2.jsonl`
- `trading/live/analysis/fixtures/hl_ext_v2.jsonl`
- `trading/live/analysis/fixtures/hl_meta_v2.json`
- `trading/live/analysis/fixtures/hl_v1.jsonl`
- `trading/live/analysis/fixtures/hl_v2.jsonl`
- `trading/live/analysis/fixtures/liq_v2.csv`
- `trading/live/whales/fixtures/binance_ws.jsonl.gz`
- `trading/live/whales/fixtures/bybit_ws.jsonl.gz`
- `trading/live/whales/fixtures/hl_leaderboard_sample.json.gz`
- `trading/live/whales/fixtures/hl_ws_trades.jsonl.gz`
- `trading/live/whales/fixtures/okx_ws_liquidations.jsonl.gz`
- `trading/live/whales/fixtures/okx_ws_trades.jsonl.gz`
- `trading/live/whales/fixtures/rest_samples.json.gz`
- `trading/research/coinbase_premium_prereg.md`
- `trading/research/crossasset_prereg.md`
- `trading/research/crossasset_prereg_addendum.md`
- `trading/research/evidence_h1_h3_prereg.md`
- `trading/research/evidence_map.md`
- `trading/research/forward_prereg.md`
- `trading/research/loggers_prereg.md`
- `trading/research/macro_events_events.csv`
- `trading/research/macro_events_prereg.md`
- `trading/research/macro_events_truth_posts.csv`
- `trading/research/mcp_data_sources.csv`
- `trading/research/mcp_data_sources.md`
- `trading/research/narrative_now.md`
- `trading/research/narrative_now_calendar.csv`
- `trading/research/options_expiry_prereg.md`
- `trading/research/pump_anatomy_prereg.md`
- `trading/research/pump_anatomy_top30_labels.csv`
- `trading/research/treasury_flows_etf_btc.csv`
- `trading/research/treasury_flows_etf_eth.csv`
- `trading/research/treasury_flows_events.csv`
- `trading/research/treasury_flows_prereg.md`
- `trading/results/audit.md`
- `trading/results/audit_assumptions.json`
- `trading/results/audit_data.json`
- `trading/results/audit_misc.json`
- `trading/results/audit_patches.diff`
- `trading/results/audit_quick.json`
- `trading/results/audit_replication.json`
- `trading/results/audit_smc.json`
- `trading/results/audit_universe.json`
- `trading/results/audit_venue.json`
- `trading/results/cloud_reader.md`
- `trading/results/cloud_reader_attack2.md`
- `trading/results/cloud_reader_fix2.md`
- `trading/results/cloud_reader_fix2_tests.txt`
- `trading/results/cloud_reader_owner2.md`
- `trading/results/cloud_reader_owner2_fixes.diff`
- `trading/results/cloud_reader_owner2_fp_list.txt`
- `trading/results/coinbase_premium.md`
- `trading/results/coinbase_premium_backtest.json`
- `trading/results/coinbase_premium_backtest_configs.csv`
- `trading/results/coinbase_premium_etf.json`
- `trading/results/coinbase_premium_extra.json`
- `trading/results/coinbase_premium_monthly.csv`
- `trading/results/coinbase_premium_monthly_corr.json`
- `trading/results/coinbase_premium_posthoc.json`
- `trading/results/coinbase_premium_tests.csv`
- `trading/results/coinbase_premium_tests.json`
- `trading/results/coinbase_premium_treasury.json`
- `trading/results/coinbase_premium_weekly.json`
- `trading/results/crossasset.md`
- `trading/results/crossasset_manifest.json`
- `trading/results/crossasset_perps.json`
- `trading/results/crossasset_power_frozen.json`
- `trading/results/crossasset_power_frozen_letter.json`
- `trading/results/crossasset_prereg_power.json`
- `trading/results/crossasset_results.json`
- `trading/results/crossasset_trades.csv.gz`
- `trading/results/crossasset_venues.json`
- `trading/results/deploy_final_check.md`
- `trading/results/deploy_review_security.md`
- `trading/results/evidence_h1_h3.md`
- `trading/results/evidence_h1_h3_stage1_H1_FWD.json`
- `trading/results/evidence_h1_h3_stage1_H1_IS.json`
- `trading/results/evidence_h1_h3_stage1_H1_OOS.json`
- `trading/results/evidence_h1_h3_stage1_H3_FWD.json`
- `trading/results/evidence_h1_h3_stage1_H3_IS.json`
- `trading/results/evidence_h1_h3_stage1_H3_OOS.json`
- `trading/results/evidence_h1_h3_stage2_H1.json`
- `trading/results/evidence_h1_h3_stage2_H1_ISONLY.json`
- `trading/results/evidence_h1_h3_stage2_H3.json`
- `trading/results/evidence_h1_h3_stage2_H3_ISONLY.json`
- `trading/results/evidence_h1_h3_summary.csv`
- `trading/results/evidence_h1_h3_verdict.json`
- `trading/results/evidence_h1_h3_verify.json`
- `trading/results/forward_analysis.json`
- `trading/results/forward_equity.csv`
- `trading/results/forward_metrics_convention.json`
- `trading/results/forward_metrics_headers.json`
- `trading/results/forward_prereg_power.json`
- `trading/results/forward_registry.json`
- `trading/results/forward_registry_fwd.csv`
- `trading/results/forward_repro.csv`
- `trading/results/forward_results.json`
- `trading/results/forward_test.md`
- `trading/results/forward_trades_P1.csv`
- `trading/results/forward_trades_P1_bot_replica.csv`
- `trading/results/forward_trades_P2.csv`
- `trading/results/forward_trades_P3.csv`
- `trading/results/funding_positioning.md`
- `trading/results/funding_positioning_Aabs_break_1h.json`
- `trading/results/funding_positioning_Aabs_break_4h.json`
- `trading/results/funding_positioning_Aabs_ema_1h.json`
- `trading/results/funding_positioning_Aabs_ema_4h.json`
- `trading/results/funding_positioning_Aabs_none_1h.json`
- `trading/results/funding_positioning_Aabs_none_4h.json`
- `trading/results/funding_positioning_Az_break_1h.json`
- `trading/results/funding_positioning_Az_break_4h.json`
- `trading/results/funding_positioning_Az_ema_1h.json`
- `trading/results/funding_positioning_Az_ema_4h.json`
- `trading/results/funding_positioning_Az_none_1h.json`
- `trading/results/funding_positioning_Az_none_4h.json`
- `trading/results/funding_positioning_B_tdiv_1h.json`
- `trading/results/funding_positioning_B_tdiv_4h.json`
- `trading/results/funding_positioning_B_topdiv_1h.json`
- `trading/results/funding_positioning_B_topdiv_4h.json`
- `trading/results/funding_positioning_C_dcrowd_1h.json`
- `trading/results/funding_positioning_C_dcrowd_4h.json`
- `trading/results/funding_positioning_C_level_1h.json`
- `trading/results/funding_positioning_C_level_4h.json`
- `trading/results/funding_positioning_C_resid_1h.json`
- `trading/results/funding_positioning_C_resid_4h.json`
- `trading/results/funding_positioning_D_oicrowd_1h.json`
- `trading/results/funding_positioning_D_oicrowd_4h.json`
- `trading/results/funding_positioning_R2Ffollow_1h.json`
- `trading/results/funding_positioning_R2Ffollow_4h.json`
- `trading/results/funding_positioning_R2ctlPrice_1h.json`
- `trading/results/funding_positioning_R2ctlPrice_4h.json`
- `trading/results/funding_positioning_R2sensExits_4h.json`
- `trading/results/funding_positioning_R2smartcrowd_1h.json`
- `trading/results/funding_positioning_R2smartcrowd_4h.json`
- `trading/results/funding_positioning_R3short_1h.json`
- `trading/results/funding_positioning_R3short_4h.json`
- `trading/results/funding_positioning_attribution.json`
- `trading/results/funding_positioning_baseline.json`
- `trading/results/funding_positioning_diagnostics.json`
- `trading/results/funding_positioning_holdout.json`
- `trading/results/funding_positioning_holdout2.json`
- `trading/results/funding_positioning_is_explore.json`
- `trading/results/funding_positioning_summary.json`
- `trading/results/kit_integrate.md`
- `trading/results/kit_round2_fix.md`
- `trading/results/kit_round3_fix.md`
- `trading/results/kit_round3_fix_r2.md`
- `trading/results/kit_round4_fix.md`
- `trading/results/logger_toolkit_power.csv`
- `trading/results/logger_toolkit_power_runs.csv`
- `trading/results/logger_toolkit_real_sample.md`
- `trading/results/loggers_amend.md`
- `trading/results/loggers_amend2.md`
- `trading/results/loggers_amend2_null_g14.csv`
- `trading/results/loggers_amend2_null_g23.csv`
- `trading/results/loggers_amend2_null_l_a.csv`
- `trading/results/loggers_amend2_null_l_b.csv`
- `trading/results/loggers_amend2_null_w.csv`
- `trading/results/loggers_amend2_power.csv`
- `trading/results/loggers_amend2_power_real.csv`
- `trading/results/loggers_amend2_power_runs.csv`
- `trading/results/loggers_amend2_summary.txt`
- `trading/results/loggers_amend_mechanical_null.csv`
- `trading/results/loggers_amend_power.csv`
- `trading/results/loggers_amend_power_runs.csv`
- `trading/results/loggers_amend_schedule_null.csv`
- `trading/results/macro_events.md`
- `trading/results/macro_events_political.json`
- `trading/results/macro_events_posthoc.json`
- `trading/results/macro_events_strats.json`
- `trading/results/macro_events_study.json`
- `trading/results/mean_reversion.md`
- `trading/results/mean_reversion_a_vwap_15m.json`
- `trading/results/mean_reversion_a_vwap_1h.json`
- `trading/results/mean_reversion_b0_bbctl_15m.json`
- `trading/results/mean_reversion_b0_bbctl_1h.json`
- `trading/results/mean_reversion_b_bb_15m.json`
- `trading/results/mean_reversion_b_bb_1h.json`
- `trading/results/mean_reversion_c_rsi_15m.json`
- `trading/results/mean_reversion_c_rsi_1h.json`
- `trading/results/mean_reversion_d_wick_15m.json`
- `trading/results/mean_reversion_d_wick_1h.json`
- `trading/results/mean_reversion_diagnostics.json`
- `trading/results/mean_reversion_events_IS_15m.json`
- `trading/results/mean_reversion_events_IS_1h.json`
- `trading/results/mean_reversion_events_ext_IS.json`
- `trading/results/mean_reversion_isprobes.json`
- `trading/results/mean_reversion_q_bbquiet_15m.json`
- `trading/results/mean_reversion_q_vwapquiet_15m.json`
- `trading/results/ml_combo.md`
- `trading/results/ml_combo_t1_raw_15m.json`
- `trading/results/ml_combo_t1_raw_1h.json`
- `trading/results/ml_combo_t1_sym_15m.json`
- `trading/results/ml_combo_t1_sym_1h.json`
- `trading/results/ml_combo_t1_sym_ps_1h.json`
- `trading/results/ml_combo_t2_raw_15m.json`
- `trading/results/ml_combo_t2_raw_1h.json`
- `trading/results/ml_combo_t2_sym_15m.json`
- `trading/results/ml_combo_t2_sym_1h.json`
- `trading/results/ml_combo_verify_1h_t1.json`
- `trading/results/ml_combo_verify_1h_t2.json`
- `trading/results/oi_flow.md`
- `trading/results/oi_flow_build_15m.json`
- `trading/results/oi_flow_build_1h.json`
- `trading/results/oi_flow_buildctl_1h.json`
- `trading/results/oi_flow_capit_15m.json`
- `trading/results/oi_flow_capit_1h.json`
- `trading/results/oi_flow_capitfollow_1h.json`
- `trading/results/oi_flow_cont_15m.json`
- `trading/results/oi_flow_cont_1h.json`
- `trading/results/oi_flow_diagnostics.json`
- `trading/results/oi_flow_holdout_1h.json`
- `trading/results/oi_flow_impulsectl_1h.json`
- `trading/results/oi_flow_newpos_15m.json`
- `trading/results/oi_flow_newpos_1h.json`
- `trading/results/oi_flow_oisplit_1h.json`
- `trading/results/oi_flow_robust_1h.json`
- `trading/results/oi_flow_smart_15m.json`
- `trading/results/oi_flow_smart_1h.json`
- `trading/results/oi_flow_squeeze_15m.json`
- `trading/results/oi_flow_squeeze_1h.json`
- `trading/results/oi_flow_squeezefollow_1h.json`
- `trading/results/oi_flow_taker_15m.json`
- `trading/results/oi_flow_taker_1h.json`
- `trading/results/options_expiry.md`
- `trading/results/options_expiry_backtest.json`
- `trading/results/options_expiry_maxpain.json`
- `trading/results/options_expiry_study.json`
- `trading/results/pump_anatomy.md`
- `trading/results/pump_anatomy_anatomy.json`
- `trading/results/pump_anatomy_announce.csv`
- `trading/results/pump_anatomy_announce_events.csv`
- `trading/results/pump_anatomy_bt_grid.csv`
- `trading/results/pump_anatomy_bt_scoreA.csv`
- `trading/results/pump_anatomy_bt_selected.json`
- `trading/results/pump_anatomy_bt_trades_L_fundneg_k2_h168_harsh.csv.gz`
- `trading/results/pump_anatomy_bt_trades_L_fundneg_k2_h72_harsh.csv.gz`
- `trading/results/pump_anatomy_bt_trades_L_fundneg_k3_h168_harsh.csv.gz`
- `trading/results/pump_anatomy_bt_trades_L_fundneg_k3_h72_harsh.csv.gz`
- `trading/results/pump_anatomy_bt_trades_S_pump20_k2_h168_harsh.csv.gz`
- `trading/results/pump_anatomy_bt_trades_S_pump20_k2_h72_harsh.csv.gz`
- `trading/results/pump_anatomy_bt_trades_S_pump20_k3_h168_harsh.csv.gz`
- `trading/results/pump_anatomy_bt_trades_S_pump20_k3_h72_harsh.csv.gz`
- `trading/results/pump_anatomy_concentration_score_A.json`
- `trading/results/pump_anatomy_concentration_score_C.json`
- `trading/results/pump_anatomy_contagion.csv`
- `trading/results/pump_anatomy_contagion_events.csv`
- `trading/results/pump_anatomy_events.csv`
- `trading/results/pump_anatomy_oi.csv`
- `trading/results/pump_anatomy_oi_rule.csv`
- `trading/results/pump_anatomy_oi_sample.csv`
- `trading/results/pump_anatomy_placebo_portfolio_score_A.json`
- `trading/results/pump_anatomy_placebo_portfolio_score_C.json`
- `trading/results/pump_anatomy_profile.csv`
- `trading/results/pump_anatomy_raw_onset.csv`
- `trading/results/pump_anatomy_robust.csv`
- `trading/results/pump_anatomy_robust.json`
- `trading/results/pump_anatomy_rules.csv`
- `trading/results/pump_anatomy_scanner.json`
- `trading/results/pump_anatomy_scanner_portfolios.csv`
- `trading/results/pump_anatomy_scanner_pr.csv`
- `trading/results/pump_anatomy_symmetry.csv`
- `trading/results/pump_anatomy_top30.csv`
- `trading/results/pump_anatomy_xsmom.csv`
- `trading/results/recheck3_attack.md`
- `trading/results/recheck3_attack_r2.md`
- `trading/results/recheck3_operator.md`
- `trading/results/recheck3_operator_r2.md`
- `trading/results/recheck4_attack.md`
- `trading/results/recheck4_attack_r2.md`
- `trading/results/recheck4_operator_r2.md`
- `trading/results/recheck_attack.md`
- `trading/results/recheck_operator.md`
- `trading/results/replay_2026Q4.md`
- `trading/results/replay_bot_patches_v1.diff`
- `trading/results/replay_crowd.csv`
- `trading/results/replay_crowd_asof_1207.json`
- `trading/results/replay_crowd_equity.csv`
- `trading/results/replay_crowd_frozen.csv`
- `trading/results/replay_crowd_frozen_equity.csv`
- `trading/results/replay_crowd_xcheck.csv`
- `trading/results/replay_markets_bingx.json`
- `trading/results/replay_min_size.csv`
- `trading/results/replay_summary.json`
- `trading/results/replay_tsmom_all20.csv`
- `trading/results/replay_tsmom_all20_equity.csv`
- `trading/results/replay_tsmom_all20_paper.csv`
- `trading/results/replay_tsmom_all20_paper_equity.csv`
- `trading/results/replay_tsmom_btc_eth.csv`
- `trading/results/replay_tsmom_btc_eth_equity.csv`
- `trading/results/replay_tsmom_btc_eth_paper.csv`
- `trading/results/replay_tsmom_btc_eth_paper_equity.csv`
- `trading/results/replay_tsmom_events.csv`
- `trading/results/replay_tsmom_start_sensitivity.csv`
- `trading/results/replay_tsmom_xcheck.csv`
- `trading/results/review_live_tools.md`
- `trading/results/session_time.md`
- `trading/results/session_time_a_break_15m.json`
- `trading/results/session_time_a_break_1h.json`
- `trading/results/session_time_a_sweep_15m.json`
- `trading/results/session_time_b_orb_15m.json`
- `trading/results/session_time_b_orb_5m.json`
- `trading/results/session_time_c_post_1h.json`
- `trading/results/session_time_c_pre_1h.json`
- `trading/results/session_time_control_dcont1h_all.json`
- `trading/results/session_time_d_cmefill_1h.json`
- `trading/results/session_time_d_cmego_1h.json`
- `trading/results/session_time_d_wkbreak_1h.json`
- `trading/results/session_time_decay.json`
- `trading/results/session_time_e_afade_5m.json`
- `trading/results/session_time_e_dcont_15m.json`
- `trading/results/session_time_e_dcont_1h.json`
- `trading/results/session_time_e_dcont_5m.json`
- `trading/results/session_time_explore_IS.json`
- `trading/results/session_time_f_close_long_15m.json`
- `trading/results/session_time_f_open_short_15m.json`
- `trading/results/session_time_holdout.json`
- `trading/results/session_time_summary.json`
- `trading/results/smc_priceaction.md`
- `trading/results/smc_priceaction_a_choch_15m.json`
- `trading/results/smc_priceaction_a_choch_5m.json`
- `trading/results/smc_priceaction_b_ob_15m.json`
- `trading/results/smc_priceaction_b_ob_5m.json`
- `trading/results/smc_priceaction_c_fvg_15m.json`
- `trading/results/smc_priceaction_c_fvg_5m.json`
- `trading/results/smc_priceaction_diagnostics.json`
- `trading/results/smc_priceaction_ref_15m.json`
- `trading/results/smc_priceaction_ref_5m.json`
- `trading/results/smc_priceaction_summary.json`
- `trading/results/treasury_flows.md`
- `trading/results/treasury_flows_backtest.json`
- `trading/results/treasury_flows_backtest_table.csv`
- `trading/results/treasury_flows_eventstudy.json`
- `trading/results/treasury_flows_granger.json`
- `trading/results/treasury_flows_h5_h2b.json`
- `trading/results/treasury_flows_leadlag.json`
- `trading/results/treasury_flows_monthly_btc.csv`
- `trading/results/treasury_flows_monthly_eth.csv`
- `trading/results/trend_momentum.md`
- `trading/results/trend_momentum_a_donchian_1d.json`
- `trading/results/trend_momentum_a_donchian_1h.json`
- `trading/results/trend_momentum_a_donchian_4h.json`
- `trading/results/trend_momentum_b_emapb_1h.json`
- `trading/results/trend_momentum_b_emapb_4h.json`
- `trading/results/trend_momentum_c_tsmom_1d.json`
- `trading/results/trend_momentum_c_tsmom_1h.json`
- `trading/results/trend_momentum_c_tsmom_4h.json`
- `trading/results/trend_momentum_d_mtf_15m.json`
- `trading/results/trend_momentum_d_mtf_1h.json`
- `trading/results/trend_momentum_delay.json`
- `trading/results/trend_momentum_diagnostics.json`
- `trading/results/trend_momentum_e_regime_1h.json`
- `trading/results/trend_momentum_e_regime_4h.json`
- `trading/results/trend_momentum_early.json`
- `trading/results/trend_momentum_early_grids.json`
- `trading/results/trend_momentum_holdout.json`
- `trading/results/trend_momentum_holdout_grids.json`
- `trading/results/trend_momentum_mtm.json`
- `trading/results/trend_momentum_pooled20.json`
- `trading/results/verify_cloud_reader.md`
- `trading/results/verify_cloud_reader_tests.txt`
- `trading/results/verify_crossasset.md`
- `trading/results/verify_crossasset_compare.json`
- `trading/results/verify_crossasset_data.json`
- `trading/results/verify_crossasset_extra2.json`
- `trading/results/verify_crossasset_paxg.json`
- `trading/results/verify_crossasset_stats.json`
- `trading/results/verify_forward.md`
- `trading/results/verify_forward_extra.json`
- `trading/results/verify_forward_placebo.json`
- `trading/results/verify_forward_recompute_P1.json`
- `trading/results/verify_forward_recompute_P2.json`
- `trading/results/verify_forward_recompute_P3.json`
- `trading/results/verify_forward_registry.json`
- `trading/results/verify_forward_replay.json`
- `trading/results/verify_forward_spot.json`
- `trading/results/verify_forward_stats_P1.json`
- `trading/results/verify_forward_stats_P2.json`
- `trading/results/verify_forward_stats_P3.json`
- `trading/results/verify_forward_tail.json`
- `trading/results/verify_funding_positioning.json`
- `trading/results/verify_funding_positioning.md`
- `trading/results/verify_funding_positioning_alt.json`
- `trading/results/verify_funding_positioning_diag.json`
- `trading/results/verify_funding_positioning_extra.json`
- `trading/results/verify_funding_positioning_holdout.json`
- `trading/results/verify_funding_positioning_runner_C_level_4h.json`
- `trading/results/verify_loggers_amend.md`
- `trading/results/verify_loggers_amend2_daily.jsonl`
- `trading/results/verify_loggers_amend2_daily_plant.jsonl`
- `trading/results/verify_loggers_amend2_e2e.csv`
- `trading/results/verify_loggers_amend2_g2fix.csv`
- `trading/results/verify_loggers_amend2_null_g14.csv`
- `trading/results/verify_loggers_amend2_null_g23.csv`
- `trading/results/verify_loggers_amend2_null_l.csv`
- `trading/results/verify_loggers_amend2_null_w.csv`
- `trading/results/verify_loggers_amend2_power.csv`
- `trading/results/verify_loggers_amend2_trunc.json`
- `trading/results/verify_loggers_amend2_trunc_e2e.json`
- `trading/results/verify_loggers_amend_gwnull.csv`
- `trading/results/verify_loggers_amend_liqnull.csv`
- `trading/results/verify_loggers_amend_pipeline.csv`
- `trading/results/verify_loggers_amend_trunc.json`
- `trading/results/verify_ml_combo.json`
- `trading/results/verify_ml_combo.md`
- `trading/results/verify_ml_combo_extra.json`
- `trading/results/verify_ml_combo_replicate.json`
- `trading/results/verify_oi_flow.json`
- `trading/results/verify_oi_flow.md`
- `trading/results/verify_oi_flow_extra.json`
- `trading/results/verify_oi_flow_runner_1h.json`
- `trading/results/verify_pump_anatomy.md`
- `trading/results/verify_pump_anatomy_altsplit.csv`
- `trading/results/verify_pump_anatomy_altsplit.json`
- `trading/results/verify_pump_anatomy_announce_placebo.csv`
- `trading/results/verify_pump_anatomy_exclusions.csv`
- `trading/results/verify_pump_anatomy_fundconc.json`
- `trading/results/verify_pump_anatomy_main.json`
- `trading/results/verify_pump_anatomy_placebo.json`
- `trading/results/verify_pump_anatomy_placebo_circ_noleak.json`
- `trading/results/verify_pump_anatomy_variants.csv`
- `trading/results/verify_session_time.md`
- `trading/results/verify_session_time_altsplit.json`
- `trading/results/verify_session_time_e_dcont_1h.json`
- `trading/results/verify_session_time_null2.json`
- `trading/results/verify_smc_priceaction.json`
- `trading/results/verify_smc_priceaction.md`
- `trading/results/verify_smc_priceaction_null.json`
- `trading/results/verify_smc_priceaction_null_altsplit.json`
- `trading/results/verify_trend_momentum.json`
- `trading/results/verify_trend_momentum.md`
- `trading/results/verify_trend_momentum_extra.json`
- `trading/results/volume_absorption.md`
- `trading/results/volume_absorption_a_fade_15m.json`
- `trading/results/volume_absorption_a_fade_5m.json`
- `trading/results/volume_absorption_a_fade_lim_15m.json`
- `trading/results/volume_absorption_a_fade_lim_5m.json`
- `trading/results/volume_absorption_a_follow_15m.json`
- `trading/results/volume_absorption_a_follow_5m.json`
- `trading/results/volume_absorption_b_oi_15m.json`
- `trading/results/volume_absorption_b_oi_5m.json`
- `trading/results/volume_absorption_b_sweep_15m.json`
- `trading/results/volume_absorption_b_sweep_5m.json`
- `trading/results/volume_absorption_b_swing_15m.json`
- `trading/results/volume_absorption_b_swing_5m.json`
- `trading/results/volume_absorption_b_swing_lim_15m.json`
- `trading/results/volume_absorption_b_swing_lim_5m.json`
- `trading/results/volume_absorption_b_vwap_15m.json`
- `trading/results/volume_absorption_b_vwap_5m.json`
- `trading/results/volume_absorption_c_fade_15m.json`
- `trading/results/volume_absorption_c_fade_5m.json`
- `trading/results/volume_absorption_c_fade_lim_15m.json`
- `trading/results/volume_absorption_c_fade_lim_5m.json`
- `trading/results/volume_absorption_d_cont_15m.json`
- `trading/results/volume_absorption_d_cont_5m.json`
- `trading/results/volume_absorption_d_cont_lim_15m.json`
- `trading/results/volume_absorption_d_cont_lim_5m.json`
- `trading/results/volume_absorption_diagnostics.json`
- `trading/results/volume_absorption_e_cvd_15m.json`
- `trading/results/volume_absorption_e_cvd_5m.json`
- `trading/results/volume_absorption_e_cvd_lim_15m.json`
- `trading/results/volume_absorption_e_cvd_lim_5m.json`
- `trading/results/whale_monitor_run.json`
- `trading/results/whale_monitor_sample_dashboard.html`
