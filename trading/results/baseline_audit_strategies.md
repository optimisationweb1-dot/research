# Базовый аудит: strategies/, bt/, pine/ и файлы в корне trading/ (коммит 91cbc9a)

Ключ: `baseline_audit_strategies`. Дерево: `git archive` коммита `91cbc9aafbebd18e3e44a5469f3774725e1b9456`, только для чтения. Проверка статическая: ни один файл не запускался и не импортировался, сеть не использовалась.

## Итог (по-русски)

- **Враждебного кода нет.** Полностью прочитаны все 108 файлов зоны. Не найдено:
  - eval, exec, compile, marshal, `__import__` на внешних данных;
  - pickle из внешних источников;
  - base64/hex/zlib-блобов: zlib используется только как `crc32` для seed;
  - bidi- и невидимых символов, юникод-идентификаторов (Trojan Source);
  - закрепления в системе: crontab, systemd, rc-файлы, `.pth`, `sitecustomize`, `usercustomize`;
  - чтения ключей и токенов;
  - обращений к неожиданным хостам;
  - записи в домашние папки или в git remote.
- **Prompt injection нет.** В `README.md`, `REPORT.md` и `bt/README.md` нет указаний для ИИ или оператора. Это отчёты об исследовании.
- **Затенения модулей нет.** Ни один `trading/*.py`, файл из `strategies/` или `bt/` не совпадает по имени с модулем stdlib (сверено с `sys.stdlib_module_names`) или с пакетами из requirements.
- **Requirements без тайпосквоттинга.** Пакеты: ccxt, websockets, numpy, pandas, pyarrow, scipy, matplotlib, scikit-learn, lightgbm. Версии заданы только нижней границей, хешей нет — это осознанный риск цепочки поставок, не атака.
- **Что из зоны работает на сервере.** Серверные задачи импортируют отсюда только:
  - `gex_levels.py` — только Deribit public API;
  - `bt/*`;
  - `strategies.trend_momentum`, `strategies.funding_positioning`, `strategies.forward_metrics_harmonize` — их импортируют `live/replay.py` и `live/test_crowd_bot.py`.

  Все три модуля чистые: при импорте нет сети и нет записи. Единственный побочный эффект — замена `bt.data._asof` и `merge_metrics` на исправленную версию. Это задокументировано в коде.
- **Мелкие замечания** (подробно ниже, severity low/info):
  1. **Личный e-mail владельца** зашит в User-Agent запросов к SEC EDGAR (`strategies/treasury_flows_edgar.py:19`). Он уходит на sec.gov при ручном запуске и лежит в исходниках репозитория.
  2. **Запись вне репозитория.** `strategies/ml_combo.py` по умолчанию кэширует данные в `/tmp/claude-0/.../scratchpad/ml_combo` (путь облачной сессии). Только для исследования, нужен lightgbm.
  3. **Динамический импорт** модуля по имени из `results/forward_registry.json` и из аргумента CLI. Сейчас там только `strategies.*`.
  4. `pd.read_pickle` читает локально созданные файлы в `data/ext/crossasset/run/`.
  5. В `requirements-research.txt` нет `xlrd`. Это мелочь, не безопасность.

**Вывод для этой зоны: можно утверждать как базовую версию.** Блокирующих находок нет.

---

## English details

### Scope and method

- Area: `trading/strategies/**`, `trading/bt/**`, `trading/pine/**`, every file directly in `trading/`, plus `trading/deploy/requirements*.txt` (the requirements files the task asked about). `trading/data/` does not exist in the tree; it is gitignored.
- Static reading only, from the read-only copy. No file from the tree was executed or imported. The helper one-liners used `python3 -I` with `ast.parse` and `unicodedata`, and only read text.
- Mechanical scans over the whole area:
  - regex for dangerous calls (subprocess, os.system, exec, eval, compile, pickle, marshal, importlib, ctypes, socket, env reads, expanduser, base64, zlib, crontab, systemd, rc files, `.pth`, sitecustomize, usercustomize);
  - every URL literal;
  - Unicode category scan for Cf, Cc, Co and Cn characters (none found, no CR line endings);
  - AST scan for non-ASCII identifiers (none);
  - long base64-like or `\x..` runs (none);
  - every import name, checked against `sys.stdlib_module_names`;
  - grep for e-mail addresses and AI- or agent-addressed text.
- Cross-check: a grep of `live/`, `deploy/` and `tools/` (outside this area, grep only) for imports of this area, to find which modules the server jobs actually load.

### Files read fully (108)

`trading/.gitignore`, `trading/README.md`, `trading/REPORT.md`, `trading/gex_levels.py`, `trading/volume_anomaly.py`, `trading/smc_backtest.py`, `trading/pine/smc_volume_gex.pine`, `trading/bt/README.md`, `trading/bt/__init__.py` (empty), `trading/bt/data.py`, `trading/bt/engine.py`, `trading/bt/features.py`, `trading/bt/runner.py`, `trading/bt/test_engine.py`, `trading/deploy/requirements.txt`, `trading/deploy/requirements-research.txt`, and all 92 `trading/strategies/*.py`:

- `__init__` (empty);
- audit_*: assumptions, bt, data, dl, donchian, misc, quick, replicate, smc, universe, venue;
- coinbase_premium, coinbase_premium_*: analysis, backtest, data, extra, feat;
- crossasset_*: data, diag, indep_check, perps, power, report, run, selftest, venues;
- evidence_h1_h3_*: common, stage1, stage2, strats, tables, verify;
- forward_*: analysis, common, metrics_harmonize, metrics_headers, power, registry, run;
- funding_positioning, funding_positioning_*: analysis, explore;
- macro_events_*: calendar, political, strats, study;
- mean_reversion, mean_reversion_*: analysis, events_ext;
- ml_combo, ml_combo_*: report, run;
- oi_flow, oi_flow_analysis;
- options_expiry_*: backtest, calendar, gex_logger, maxpain, settlements, strats, study;
- pump_anatomy_*: analysis, announce, bt, catalysts, data, events, features, oi, panel, robust;
- session_time, session_time_*: analysis, explore;
- smc, smc_priceaction, smc_priceaction_*: analysis, diag;
- treasury_flows, treasury_flows_*: analysis, backtest, edgar, etf, events, parse, prices, stats;
- trend_momentum, trend_momentum_analysis;
- volume_absorption, volume_absorption_runner.

### Files only scanned

- `trading/results/forward_registry.json` (153 KB, outside this area): I extracted only the `(module, fn)` pairs that `forward_run.py` passes to `importlib.import_module`. All of them are `strategies.{funding_positioning, mean_reversion, oi_flow, session_time, smc, smc_priceaction, trend_momentum, volume_absorption}`.
- `trading/live/**`, `trading/deploy/**`, `trading/tools/**`: grep for imports of this area only. Those folders are reviewed by other auditors.

### Findings

| ID | Severity | Kind | File:line | What | Evidence |
|---|---|---|---|---|---|
| S1 | low | privacy | `strategies/treasury_flows_edgar.py:19` | The owner's personal Gmail address is hard-coded in the HTTP User-Agent that is sent to `data.sec.gov` and `www.sec.gov` (SEC fair-access policy asks for a contact address). It is committed in source, so anyone who reads the repository sees it. It is sent only when this script is run by hand; no server job imports it. | `UA = {"User-Agent": "research-project i…n@gmail.com"}` (masked here). Suggestion: read it from an env var such as `SEC_UA_CONTACT`. |
| S2 | low | unexpected_behaviour (writes outside repo) | `strategies/ml_combo.py:36-37`; `strategies/ml_combo_run.py:33-37,58-59,237-238` | If `ML_COMBO_CACHE` is unset, the panel cache, predictions and the frozen LightGBM model are written to the hard-coded path `/tmp/claude-0/-home-user-research/<session-uuid>/scratchpad/ml_combo` (`os.makedirs`, then `to_parquet` and `save_model`). The path belongs to a cloud session. On a server it creates that folder under `/tmp`. Research-only: it needs lightgbm, which the default install leaves out. | `SCRATCH = os.environ.get("ML_COMBO_CACHE", "/tmp/claude-0/.../scratchpad/ml_combo")` |
| S3 | info | unexpected_behaviour | `strategies/session_time_analysis.py:137-139` | Hard-coded `/tmp/claude-0/.../scratchpad/fp_hdata{,2}` as data roots for the `holdout` sub-command. Read only. On another machine it simply fails. | `SCR = "/tmp/claude-0/-home-user-research/…/scratchpad"` |
| S4 | info | other (dynamic import) | `strategies/forward_common.py:74`, `strategies/forward_run.py:38-57,114`, `bt/runner.py:33,76`, `strategies/forward_registry.py:59-75` | The module name and function name come from data, not code:<br>• `results/forward_registry.json`, built from every `results/*.json` that has `module`/`fn` keys;<br>• the `bt.runner` CLI argument.<br>The code then calls `getattr(mod, fn)(df, **params)`. A tampered results JSON could import any importable module. The call signature `(DataFrame, **params)` limits the damage. Today every entry is `strategies.*`. These are research commands; no server job runs them. | `mod = importlib.import_module(module)`; `subprocess.run([sys.executable, "-m", "strategies.forward_run", "--job", json.dumps(j)], cwd=HERE)` (list argv, no shell) |
| S5 | info | other (pickle) | `strategies/crossasset_report.py:104,125`, `crossasset_diag.py:127`, `crossasset_perps.py:221`, `crossasset_venues.py:83`, `crossasset_indep_check.py:46` | `pd.read_pickle` reads `data/ext/crossasset/run/{trades,mop}.pkl`, which `crossasset_run.cmd_main` writes in the gitignored `data/`. Not untrusted network data. Anyone able to write there already has code execution. | `tr = pd.read_pickle(os.path.join(X.RUN, "trades.pkl"))` |
| S6 | info | unexpected_behaviour | `strategies/funding_positioning.py:73-74`, `oi_flow.py:58-59`, `ml_combo.py:73-74`, `mean_reversion.py:61`, `trend_momentum.py:57`, `session_time.py:58`, `volume_absorption_runner.py:33` | Importing these modules monkey-patches `bt.data._asof` and `bt.data.merge_metrics` for the whole process (a pandas-3 fix, plus a 6-minute metrics lag). `live/replay.py` imports `strategies.trend_momentum` and `strategies.funding_positioning`, so the patch also applies on the server. It is documented in the docstrings and does no I/O. This is a correctness note, not a security one. | `_D._asof = _asof_fixed` |
| S7 | info | supply_chain | `deploy/requirements.txt:10-20`, `deploy/requirements-research.txt:5-7` | Requirements give only lower bounds, with no hashes or upper bounds, so pip takes the newest release. Package names are correct; no typosquats. `strategies/crossasset_data.py:115` imports `xlrd`, which is in neither file. Research-only; the script fails cleanly without it. | `ccxt>=4.5.64`, `websockets>=10.4`, `numpy>=1.22`, `pandas>=2.0`, `pyarrow>=12`, `scipy>=1.10`, `matplotlib>=3.7`, `scikit-learn>=1.3`, `lightgbm>=4.0` |
| S8 | info | other | `strategies/audit_quick.py` (whole file), `strategies/crossasset_indep_check.py:45-56` | Script bodies run at module level, with no `__main__` guard. Nothing imports them (verified by grep). They run only when invoked explicitly. `audit_quick.py:65` writes the relative path `results/audit_quick.json`, which lands under the current working directory. | `json.dump(out, open("results/audit_quick.json", "w"), …)` |
| S9 | info | shadowing | `trading/` top level | No collisions with the stdlib or with requirements packages. With cwd `trading/`, the local packages `bt` and `tools` would shadow PyPI packages of the same name, but neither is in requirements, so this is intended. `strategies/treasury_flows_*.py` put `strategies/` on `sys.path[0]` and import siblings by bare name (`treasury_flows`, `treasury_flows_parse`, `treasury_flows_prices`, `treasury_flows_stats`); none of these are stdlib names. | `sys.path.insert(0, HERE)` |

No hostile_code, no prompt_injection, no critical, high or medium findings.

### Other observations (no finding)

- **subprocess calls.** `crossasset_data.py:53`, `crossasset_perps.py:55` and `crossasset_venues.py:41` run `curl` with a list argv (no shell), fixed host lists, and output into `data/ext/crossasset/`. File names from the S3 listing go through `os.path.basename`. `forward_run.py:114` and `forward_analysis.py:823` re-invoke `sys.executable -m strategies.<self>`.
- **Environment variables read.** Only optional data-root or tuning variables are read, and no credentials:
  - `OI_FLOW_HOLDOUT_ROOT`
  - `FP_HOLDOUT_ROOT`, `FP_HOLDOUT2_ROOT`
  - `TM_HOLDOUT_ROOT`, `TM_EARLY_ROOT`
  - `AUDIT_HOLDOUT_ROOT`
  - `ML_COMBO_CACHE`
  - `MACRO_PLACEBO`

  When the operator sets the `*_ROOT` variables, downloads go into that folder.
- **`options_expiry_gex_logger.py` docstring** says "(cron: hourly)". This is documentation only; nothing installs a cron job. It writes only under `trading/data/ext/options_expiry/` and uses `fcntl` locks on a file there.
- **`forward_metrics_harmonize.py:83-86`** creates symlinks inside `trading/data/forward/harm_root/` that point to sibling folders in `trading/data/`. They stay inside the repository.
- **`bt/runner.py --out`** writes to a path the operator passes on the CLI. This is normal.
- **`macro_events_calendar.py`** keeps many URLs (whitehouse.gov, truthsocial.com, x.com and others) as citation strings. It never fetches them; it parses previously saved raw files under `data/ext/macro_events/raw/`. Likewise `treasury_flows_etf.py` (theblock.co, tftc.io) and `treasury_flows_events.py` (bitcointreasuries.net) only read local files.
- **Cyrillic text** appears only in comments and string literals (source-level labels such as `[офиц.]`, `проверить`). The AST check found no non-ASCII identifiers.

### Network hosts contacted by code in this area (all public, no keys)

- **Binance:**
  - `data.binance.vision`
  - `s3-ap-northeast-1.amazonaws.com` (bucket listing of data.binance.vision)
  - `fapi.binance.com` (`volume_anomaly.py --source live`)
  - `www.binance.com` (public CMS announcements)
- **Deribit:** `www.deribit.com`, `history.deribit.com`
- **Other exchanges:**
  - `api.exchange.coinbase.com`
  - `open-api.bingx.com`
  - `fapi.bitunix.com`
- **SEC:** `data.sec.gov`, `www.sec.gov`
- **Macro data (crossasset_data via curl):**
  - `fred.stlouisfed.org`
  - `www.eia.gov`
  - `bank.gov.ua`
  - `www.ecb.europa.eu`
  - `www.bankofengland.co.uk`
  - `www.stoxx.com`
  - `indexes.nikkei.co.jp`
  - `www.westmetall.com`
  - `api.nbp.pl`

On the server, through `gex_levels.py` imported by `live/loggers/gex_logger.py` and `live/whales/digest.py`, the only host is `www.deribit.com`.

### Writes

- **Inside the repository:**
  - `trading/data/**` (gitignored caches: `data/`, `data/ext/*`, `data/forward/*`, `data/evidence_h1_h3/`);
  - `trading/results/*.json|csv|csv.gz`;
  - `trading/research/*.csv` (macro_events_calendar, treasury_flows_etf, treasury_flows_events);
  - `trading/data/ext/crossasset/run/run_log.txt` (append).
- **Outside the repository:**
  - `/tmp/claude-0/-home-user-research/<session-uuid>/scratchpad/ml_combo/` (S2, default only);
  - any operator-supplied `*_ROOT` folder or `--out` path;
  - paths relative to the current working directory (`results/...`) in audit_quick, funding_positioning_explore and analysis, session_time_*, and mean_reversion_*, when run from a cwd other than `trading/`.
- **Never written:** home folders, rc files, crontab, systemd units, `~/.local`, site-packages, git config or remote.
