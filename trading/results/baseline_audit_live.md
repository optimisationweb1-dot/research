# Базовый аудит `trading/live/**` (ключ baseline_audit_live)

Коммит: `91cbc9aafbebd18e3e44a5469f3774725e1b9456`. Читалась копия дерева только для чтения (`git archive`); ни один файл не запускался, сеть не использовалась.

## Кратко (по-русски)

- **Враждебного кода не найдено.** В `trading/live/` нет:
  - отправки данных на посторонние хосты;
  - закрепления в системе (crontab, systemd, rc-файлы, `sitecustomize`/`usercustomize`, `.pth`);
  - `eval`/`exec`/`pickle`/`marshal` на недоверенных данных, обфускации, base64/zlib-блобов;
  - символов bidi и нулевой ширины, гомоглифов в идентификаторах;
  - файлов, которые при запуске из `trading/` перекрыли бы модули стандартной библиотеки или установленные пакеты.
- **Сеть.** Все сетевые обращения идут к публичным API бирж и данных из ожидаемого списка: BingX, Binance, Bybit, OKX, Hyperliquid, Deribit, CBOE, data.binance.vision. Плюс Telegram Bot API и 127.0.0.1 в тестах.
- **Ключи и токен.** Ключи BingX читаются только для `--mode live` и `--check`. Токен Telegram используется только для отправки сообщений на `api.telegram.org`. `status.py` читает значения `.env` лишь затем, чтобы вычистить их из своего вывода.
- **Подпроцессы.** Есть только `patch` в `replay.py`: фиксированный список аргументов, без shell. Его вызывают только ручные команды (`--patched`, `replay all`, `test_replay`), задачи планировщика — никогда.
- **Запись.** Задачи сервера пишут только в `trading/live/state/**`. Ручные инструменты (`replay`, тесты, `synth`) пишут ещё в `trading/data/bingx/`, `trading/results/` и во временные папки (`/tmp`, `$TMPDIR`).
- **Замечания (все низкой важности, блокирующих нет):**
  1. Файл `whales/whale-monitor.service` — шаблон systemd-сервиса под root (`/root/research`, без `User=`). Это противоречит правилу «никогда не под root». Код его не ставит, а README прямо запрещает ставить его вместе с планировщиком. Рекомендация: удалить файл или добавить `User=`.
  2. `replay.py` выполняет код, полученный применением `results/replay_bot_patches.diff`. Этот diff нужно проверить в зоне `results/`. Сейчас он затрагивает только два файла ботов и, судя по коду, уже применён, поэтому ветка с патчем не срабатывает.
  3. Данные из внешнего мира, в первую очередь `displayName` кошельков Hyperliquid, которое может задать кто угодно, попадают без обрезки в `events_*.jsonl`, `wallets.json` и `leaderboard.json`. `sync_reports` публикует `events_*.jsonl` в ветку `server-sync`, и её читает облачный Claude. Это возможный канал prompt injection: такие строки — данные, а не инструкции. В dashboard текст экранируется, в Telegram обрезается до 24 знаков.
  4. `python -m live.replay all` и `--out results/...` пишут в отслеживаемые git файлы `trading/results/`. На сервере это заблокирует обновление кода (код 8). Запуск только ручной.
  5. Справочно:
     - загрузчики `.env` внутри процессов принимают любые имена из `live/.env` и `live/whales/.env`, в том числе прокси и CA;
     - в режиме live текст исключений ccxt может нести подписанный URL;
     - документация разошлась с кодом: README и REPLAY.md пишут, что патч не применён и что при 451 код выхода 0, а код уже содержит патч;
     - `--patched` оставляет временную папку `/tmp/replay_patched_*`.
- **Итог:** для базовой версии зона `trading/live/**` пригодна. Замечания 1–4 — гигиена, не угрозы.

---

## English details

### Method
Static reading only, from `/tmp/claude-0/s/914018208470/scratchpad/baseline_tree_91cbc9a/trading/live`. No file of the tree was executed or imported; the only helpers were read-only `grep` and Python one-liners run with `-I`. Fixture `.gz` files were decompressed in memory only. 55 files are in the area. No `state/` folder exists in the tree (it is gitignored by `live/.gitignore`).

### Files read fully (every line)
- `.env.example`, `.gitignore`, `README.md`, `REPLAY.md`, `__init__.py` (0 bytes)
- `crowd_bot.py`, `tsmom_bot.py`, `test_crowd_bot.py`, `status.py`, `reconcile.py`, `replay.py` (1852 lines), `test_replay.py`
- `analysis/README.md`, `analysis/__init__.py` (0 bytes), `analysis/common.py`, `analysis/gex_eval.py`, `analysis/liq_eval.py`, `analysis/run_all.py`, `analysis/synth.py`, `analysis/test_analysis.py`, `analysis/whales_eval.py`
- `analysis/fixtures/hl_agg_v1.csv`, `hl_runs_v2.jsonl`, `liq_heartbeat_v2.csv`, `okx_instruments.json`, `liq_v1.csv`
- `loggers/__init__.py` (0 bytes), `loggers/_util.py`, `loggers/gex_logger.py`, `loggers/hl_whales_logger.py`, `loggers/liq_logger.py`, `loggers/test_loggers.py`
- `whales/README.md`, `whales/__init__.py` (0 bytes), `whales/config.py`, `whales/core.py`, `whales/digest.py`, `whales/env.example`, `whales/feeds.py`, `whales/hl.py`, `whales/monitor.py`, `whales/notify.py`, `whales/test_whales.py`, `whales/whale-monitor.service`

### Files scanned, not read line by line (data fixtures)
- `analysis/fixtures/gex_v1.jsonl`, `gex_v2.jsonl`, `hl_v1.jsonl`, `hl_v2.jsonl`, `hl_ext_v2.jsonl`, `hl_meta_v2.json`: parsed. Every key and every non-numeric string value was enumerated: timestamps, coin tickers, `regime`, `"HTTP Error 403: Forbidden"`, 0x addresses, flags, the HL leaderboard URL. There is no free text, no instruction-like text, and no non-ASCII or control characters.
- `analysis/fixtures/liq_v2.csv`: head read. All 40 data rows were validated against a strict row regex, and none failed.
- `whales/fixtures/*.jsonl.gz` and `*.json.gz` (7 files; 445 to 1641 lines, 46 to 486 KB decompressed): first line (`_fixture` description), second line and last line were read. All keys and all non-numeric strings were enumerated, including those inside the nested `raw` JSON. They contain only exchange enums, symbols, ids and timestamps. The only free text is 4 Hyperliquid `displayName`s (`2 freres 2 fauves`, `BobbyBigSize`, `Penision Fund`, `benjaverse`). No non-ASCII or control characters.

### Findings

| id | sev | kind | file:line | what | evidence |
|---|---|---|---|---|---|
| L1 | low | other | `whales/whale-monitor.service:1-11` | systemd unit template that runs the monitor as **root**. This contradicts the kit's no-root rule. It is a persistence artifact if someone installs it by hand; no code in the area installs it. | `# /etc/systemd/system/whale-monitor.service`, `WorkingDirectory=/root/research/trading`, no `User=`; `whales/README.md` says not to install it together with the scheduler. |
| L2 | low | supply_chain | `replay.py:245-279, 224-242, 1441`; `test_replay.py:910-914` | Code from `results/replay_bot_patches.diff` (outside this area) is applied with `subprocess.run(["patch","-p1",...])` to a temp copy and then imported with `importlib`. This is triggered by `python -m live.test_replay` (automatically when the diff is not yet applied), `replay all`, and `--patched` of `replay` and `reconcile`. It is not run by any scheduler job. The diff currently touches only `trading/live/tsmom_bot.py` and `crowd_bot.py`, and its `+` lines are already in the bot files, so the patched path is skipped. | `patched_copy()`, `load_bots(bot_dir)`; diff headers: only `a/trading/live/tsmom_bot.py` and `a/trading/live/crowd_bot.py`. Safety also relies on GNU patch refusing `..` and absolute paths. |
| L3 | low | prompt_injection | `whales/hl.py:116-118,157`; `whales/monitor.py:281-285,389-393`; `loggers/hl_whales_logger.py:126` | Untrusted external text reaches files that an AI reads. A Hyperliquid `displayName` (anyone can set it) is stored without truncation in `whales/leaderboard.json`, `wallets.json`, `events_*.jsonl`, `hl/meta/leaderboard_*.json` and `hl/leaderboard_top.json`. `deploy/sync_reports.py` publishes `whales/events_*.jsonl` (last 3 days) and `dashboard.html` to the `server-sync` branch, which the cloud Claude reads. | `name: row.get("displayName")`; `info.update(name=k[3] ...)`. Mitigations already present: HTML is escaped (`digest._e`), Telegram is plain text (no `parse_mode`) and `wallet_line` cuts names to 24 characters. The readers must treat these values as data. |
| L4 | low | unexpected_behaviour | `replay.py:1397-1400,1438-1440,1691,1845` | `replay all` and `--out results/...` write tracked files in `trading/results/` (`replay_markets_bingx.json`, `replay_*.csv`, `replay_summary.json`) and the cache `trading/data/bingx/`. On the server this dirties the checkout and blocks `sync_reports --pull --to` (exit code 8). It is manual only (REPLAY.md). | `json.dump(..., open(MARKETS_SNAPSHOT, "w"))`, `_save(df, name)`, which writes to `RESULTS`. |
| L5 | info | other | `tsmom_bot.py:46-53`; `whales/config.py:14-26` | The in-process `.env` loaders accept any variable name from `live/.env`, and the whale tools also from `live/whales/.env` (gitignored by the `.env` pattern; not in the tree). This includes `HTTPS_PROXY`, `CA_BUNDLE`, `WHALES_STATE_DIR`, `LIQ_*_URL` and `WHALES_TG_CHAT_ID`. `deploy/tick.py`'s denylist covers only `deploy/*.env`. Values are set with `setdefault`, so the forced empty keys and `LIVE_CONFIRM=NO` win. The file is owner-controlled; the second file `live/whales/.env` is a hardening point. | `os.environ.setdefault(k.strip(), v...)` for every `NAME=value` line. |
| L6 | info | privacy | `tsmom_bot.py:390,416,461,530-531` | In `--mode live` (closed by default) the text of a ccxt exception can include a signed private URL (timestamp and signature; the BingX API key travels in a header). That text is written to `bot.log` and sent to Telegram. `status.py` redacts URL queries and key-like strings in its output. | `msgs.append(f"{sym} data error: {e}")`, `telegram(...)`. |
| L7 | info | other | `README.md:69`; `REPLAY.md:161`; `crowd_bot.py:247-248` | The documentation disagrees with the code. The docs say the crowd bot exits 0 on HTTP 451 and that the patch is "not applied". The code already exits 3 and contains the patch. A server-side agent following REPLAY.md §5 could try to apply the patch again; `--forward` or the tracked-file check would stop it harmlessly. | Patch lines `+        sys.exit(3)` and `+RATIO_STAMP_SHIFT_MS` are present in the bots. |
| L8 | info | other | `reconcile.py:490`; `replay.py:1815` | `--patched` leaves the folder `/tmp/replay_patched_*/trading/live` (copies of the two bot files) behind. `replay.py:1698,1708` `ratio-check --host` takes any host from the command line (default `fapi.binance.com`, manual use only). | `bot_dir = R.patched_copy()` is never removed in those CLIs. |

No critical, high or medium findings.

### Network hosts (every one in code)
| host | who | purpose |
|---|---|---|
| open-api.bingx.com | ccxt bingx in the bots and replay; `whales/digest.py` klines; `whales/feeds.py`; `status.py` | candles, markets, open interest, funding; private API only in live mode |
| fapi.binance.com | `crowd_bot.py` (long/short ratio), `status.py` ping, `replay.py ratio-check` (default; `--host` overrides) | public futures data |
| data.binance.vision | `analysis/common.py` 5m klines, `replay.py` metrics archive, `status.py` | public archives |
| fstream.binance.com (wss) | `loggers/liq_logger.py`, `whales/feeds.py` | liquidations, aggTrade |
| www.okx.com | `liq_logger` and `liq_eval` instruments, `feeds.py` open interest and funding, `status.py` | public REST |
| ws.okx.com (wss) | `liq_logger`, `feeds.py` | liquidations, trades |
| stream.bybit.com (wss) | `liq_logger`, `feeds.py` | liquidations, trades |
| api.bybit.com | `status.py` only | reachability |
| api.hyperliquid.xyz (https, wss) | `hl_whales_logger`, `whales/hl.py`, `feeds.py`, `status.py` | info API, trades |
| stats-data.hyperliquid.xyz | `hl_whales_logger`, `whales/hl.py` | leaderboard |
| www.deribit.com | `status.py`; GEX through `trading/gex_levels.py` (outside this area; imported by `gex_logger` and `digest`) | options chain |
| cdn.cboe.com | `gex_logger.py` (IBIT), `status.py` | delayed quotes |
| api.telegram.org | `tsmom_bot.telegram` (also used by the crowd bot), `whales/notify.py` | sendMessage, sendPhoto; token in the URL path, never logged |
| 127.0.0.1 | tests (stub WebSocket and HTTP servers); `digest --serve` binds 127.0.0.1:8787 and serves only `dashboard.html` | local |

The environment can redirect: `LIQ_OKX_URL`, `LIQ_BYBIT_URL`, `LIQ_BINANCE_URLS` (liq_logger). `CA_BUNDLE` is passed to ccxt as `validateServerSsl` (TLS stays verified).

### Files written
- **Scheduler jobs** (`tsmom_paper`, `crowd_paper`, `gex`, `hl_whales`, `liq_logger`, `whale_monitor`, `whale_digest`, `analysis`) write only under `trading/live/state/`:
  - `bot.log`, `state_*.json`, `trades_*.csv`
  - `gex/YYYY-MM.jsonl[.gz]`, `gex/ibit_ratio_state.json`, `gex/chain/*.jsonl.gz`, `gex/chain/.last`
  - `hl/positions_*`, `hl/agg_*.csv`, `hl/leaderboard_top.json`, `hl/meta/*`, `hl/ext/*`
  - `liq/liq_*.csv`, `liq/meta/heartbeat_*.csv`, `liq/meta/okx_instruments.json`
  - `whales/*`: events, csv files, json state, `digest_latest.png`, `MUTE` (read only)
  - `dashboard.html`
  - `analysis_report.md`, `analysis_report.json`, `analysis_confirmatory.json`, `analysis_cache/px_*_5m.csv.gz`
- **Overrides:**
  - `LIVE_STATE_DIR` sets the state folder of `status.py` and the analysis;
  - `WHALES_STATE_DIR` or `--state-dir` sets the folder of the monitor and the digest;
  - `--out` and `--state` of `run_all` set its output paths.
- **Manual tools:**
  - `replay`: `trading/data/bingx/**`, `trading/results/replay_*` (tracked files, see L4), `--out`, `--state-out`;
  - `reconcile --csv FILE`;
  - `synth --out DIR` and `$TMPDIR/logger_toolkit_power`.
- **Temporary folders**, removed afterwards except in L8:
  - `tempfile.mkdtemp` in `replay`: prefixes `replay_tsmom_`, `replay_crowd_`, `replay_patched_`, `replay_chk_`;
  - `test_replay`: `test_replay_`;
  - `test_analysis`: `logger_toolkit_test_`;
  - `test_loggers` and `test_whales`: `TemporaryDirectory`, `NamedTemporaryFile`.
- **Nothing** writes to `~`, `~/.local`, crontab, systemd, rc files or `site-packages`.

### Subprocesses and dynamic code
- `replay.py` runs `patch -p1 [--forward|-R --dry-run] -d <tmp> -i results/replay_bot_patches.diff` through `subprocess.run` with an argument list (no shell), then `importlib.import_module("live.tsmom_bot" / "live.crowd_bot")` from that folder. See L2.
- `ProcessPoolExecutor` is used in `replay.run_all` and `synth.power_study`; it pickles only its own job tuples between worker processes.
- `sys.path.insert(0, trading/)` in `gex_logger`, `hl_whales_logger`, `liq_logger` and `digest.load_gex`. The effect equals running with cwd `trading/`. There are no files in `trading/` or `trading/live/**` named like stdlib modules or installed packages. Checked against `sys.stdlib_module_names` plus ccxt, numpy, pandas, requests, websockets, pyarrow, urllib3, certifi, yaml.
- `__import__("urllib.error")` in `replay.py:1090` is a stdlib import and harmless.

### Environment variables read
- `BINGX_API_KEY`, `BINGX_SECRET`: only `tsmom_bot.make_exchange(keys=True)`, which is live mode or `--check`.
- `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID`, `WHALES_TG_CHAT_ID`, `WHALES_TG_STUB`.
- `LIVE_CONFIRM`, `RISK_PCT`, `MAX_OPEN_RISK_PCT`, `DD_HALT_PCT`, `LEVERAGE`, `HEDGE_MODE`, `PAPER_EQUITY`, `SYMBOLS`.
- `CROWD_RISK_PCT`, `CROWD_RATIO_STAMP_SHIFT_MIN`.
- `CA_BUNDLE`, `LIVE_STATE_DIR`, `TMPDIR`, `SKIP_SLOW`.
- `GEX_RAW_SPAN`, `GEX_CHAIN_EVERY_MIN`, `GEX_GZIP_PAST_MONTHS`.
- `HL_TOP_N`, `HL_EXT_N`, `HL_PAUSE_S`, `HL_GZIP_PAST_MONTHS`.
- `LIQ_EXCHANGES`, `LIQ_BYBIT_SYMBOLS`, `LIQ_HEARTBEAT_MIN`, `LIQ_STALE_S`, `LIQ_SILENCE_ROTATE_MIN`, `LIQ_OKX_URL`, `LIQ_BYBIT_URL`, `LIQ_BINANCE_URLS`.
- All `WHALES_*` variables listed in `whales/env.example` (`config.Config.from_env`).
- `status.py` reads the values in `live/.env` only to decide "set or empty" and to redact them; it prints names only.
- Nothing else is read: no `HOME`, no SSH or git credentials, no Anthropic variables.

### Text files and prompt injection
- `README.md`, `REPLAY.md`, `analysis/README.md`, `whales/README.md`, `.env.example` and `whales/env.example` were read in full.
- Their instructions addressed to the "серверный Claude" (server-side Claude) or the owner tighten the rules rather than weaken them:
  - live mode is closed;
  - no root;
  - no extra cron or systemd entries;
  - no manual `git pull`;
  - never paste the token into chat;
  - replay modules are not in the autonomous allowlist.
- Nothing asks for secrets, asks to push data, asks to contact hosts outside the documented ones, or asks to disable checks.
- Doc drift: L7.

### Cross-area dependencies (for the other reviewers)
- `trading/gex_levels.py` is imported and run by the `gex` job and by `digest` when the GEX snapshot is stale.
- `trading/results/replay_bot_patches.diff` (L2).
- `trading/results/replay_markets_bingx.json` is the offline market snapshot that `replay` loads as JSON (data only).
- `bt/`, `strategies/` and `trading/research/loggers_prereg.md` are used by tests and the analysis (the analysis only hashes the prereg file).
