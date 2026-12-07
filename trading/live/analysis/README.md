# Логгеры и их проверка: установка, форматы, одна команда анализа

Исследование, не финансовая рекомендация. Ничего здесь не ставит ордера и не требует ключей.
Протокол проверки заморожен в `trading/research/loggers_prereg.md`.

## Коротко: что сделать на сервере
```bash
cd ~/research && git pull
cd trading
python3 -m pip install numpy pandas ccxt websockets     # numpy и pandas нужны только для анализа
python3 -m live.status                                   # одна страница состояния, можно вставить в чат
python3 -m live.analysis.run_all                         # отчёт: live/state/analysis_report.md (< 150 строк)
sudo systemctl restart liq-logger                        # чтобы заработал логгер ликвидаций v2
```
Отчёт `live/state/analysis_report.md` и вывод `python3 -m live.status` можно присылать как есть: ключей,
баланса счёта и адресов там нет.

## Установка логгеров (cron + systemd)
`crontab -e` (время сервера должно быть UTC; иначе первой строкой `CRON_TZ=UTC`):
```cron
# GEX: Deribit BTC/ETH + IBIT, каждые 15 минут
*/15 * * * * cd $HOME/research/trading && /usr/bin/python3 -m live.loggers.gex_logger >> live/state/gex_cron.log 2>&1
# киты Hyperliquid, каждые 15 минут со сдвигом 3 минуты (первый прогон суток ~3 мин, остальные ~1 мин)
3-59/15 * * * * cd $HOME/research/trading && /usr/bin/python3 -m live.loggers.hl_whales_logger >> live/state/hl_cron.log 2>&1
# раз в неделю: состояние и отчёт в файл (по желанию)
17 6 * * 1 cd $HOME/research/trading && /usr/bin/python3 -m live.analysis.run_all --quiet >> live/state/analysis_cron.log 2>&1
# 1-го числа: сжать файлы позиций прошлых месяцев (по желанию, см. «Диск»)
41 5 1 * * cd $HOME/research/trading && /usr/bin/python3 -m live.loggers.hl_whales_logger --compact >> live/state/hl_cron.log 2>&1
```
`/etc/systemd/system/liq-logger.service` (ликвидации — постоянный процесс):
```ini
[Unit]
Description=liquidations logger
After=network-online.target
[Service]
WorkingDirectory=/root/research/trading
ExecStart=/usr/bin/python3 -m live.loggers.liq_logger
Restart=always
RestartSec=10
[Install]
WantedBy=multi-user.target
```
```bash
sudo systemctl daemon-reload && sudo systemctl enable --now liq-logger
journalctl -u liq-logger -n 20        # раз в 5 минут строка heartbeat: conn=1 msgs+… rows+…
```
Пути `/root/research/trading` и `/usr/bin/python3` подставьте свои (`which python3`).

## Что изменилось в логгерах (v2) и почему
Старые файлы остаются читаемыми: колонки и ключи v1 не переименованы и не удалены, только добавлены новые.

### `liq_logger.py`
| Было (v1) | Стало (v2) | Причина |
|---|---|---|
| Bybit: `S=Buy` → `short` | `S=Buy` → `long` | Документация Bybit: «When you receive a Buy update, this means that a long position has been liquidated» [provider docs, прочитано 07.12.2026]. В файлах v1 сторона Bybit перевёрнута; анализ это исправляет сам |
| Binance: `wss://fstream.binance.com/ws/!forceOrder@arr` | сначала `…/market/ws/!forceOrder@arr`, затем старый адрес; смена адреса, если 30 минут нет данных | Binance разнёс потоки по путям `/public`, `/market`, `/private`; ликвидации — в `/market`; старые адреса отключаются [provider docs, 07.12.2026]. **Поток Binance в v1, вероятно, не давал данных** — проверить по отчёту |
| Binance: usd = цена × qty для всех символов | для COIN-M (поле `st = 2`) usd = контракты × $100 (BTC) или × $10 | общий поток теперь отдаёт и COIN-M символы [provider docs, 07.12.2026] |
| OKX: `usd` пустой, `qty` в контрактах | `usd` = sz × ctVal × цена (linear) или sz × ctVal (inverse); ctVal — из публичного справочника OKX, кэш `meta/okx_instruments.json` | 1 контракт BTC-USDT-SWAP = 0,01 BTC, DOGE = 1000 DOGE и т. д. |
| тишина неотличима от падения | каждые 5 минут строка в журнал и в `meta/heartbeat_YYYY-MM.csv`; соединение без единого кадра 90 секунд переоткрывается | нужно знать, когда логгер был жив |

Файл дня: `state/liq/liq_YYYY-MM-DD.csv`, колонки
`recv_ts, exchange, symbol, side_liquidated, price, qty, usd` + новые `event_ts, qty_coin, v`.
Если файл дня начат логгером v1 (7 колонок), строки v2 этого дня идут в `liq_YYYY-MM-DD_v2.csv`.
`event_ts` — время биржи; у OKX оно у части строк на часы раньше получения (в пробе 07.12.2026 — у 10 из 33),
поэтому анализ считает время по `recv_ts`.

Настройки (переменные окружения): `LIQ_EXCHANGES="okx bybit binance"`, `LIQ_BYBIT_SYMBOLS`,
`LIQ_HEARTBEAT_MIN=5`, `LIQ_STALE_S=90`, `LIQ_SILENCE_ROTATE_MIN=30`, `LIQ_BINANCE_URLS`.

### `hl_whales_logger.py`
- **Найдено:** лидерборд Hyperliquid сортируется по `accountValue`, куда входит спот. В пробе 07.12.2026 у 83 из
  100 кошельков списка v1 не было ни одной перп-позиции (сверху — кастодиальные спот-кошельки). Список v1
  сохранён как есть (файлы `positions_YYYY-MM.jsonl`, `agg_YYYY-MM.csv` — те же кошельки, тот же смысл).
- **Добавлен расширенный список** (`HL_EXT_N`, по умолчанию 100): следующие по размеру счёта кошельки с
  ненулевым оборотом в перпах за месяц. В пробе позиции были у 51 из 100. Пишется отдельно:
  - `ext/positions_YYYY-MM-DD.jsonl[.gz]` — строка на кошелёк:
    `{"ts", "address", "account_value", "ntl", "flags", "pos": [[coin, szi, value_usd, entry, lev, liq_px, upnl], …]}`;
  - `ext/groups_YYYY-MM.csv` — `ts, coin, group, net_usd, long_usd, short_usd, n_long, n_short, net_coins`;
    `group`: `av` (= `agg_*.csv`), `all` (оба списка), `nonmm` (без помеченных кошельков).
- **Кто отслеживался:** `meta/leaderboard_YYYY-MM-DD.json` — список за день: адрес, `sel` (`av` / `ext`), место,
  счёт, обороты и PnL за день/неделю/месяц/всё время, роль из API (`user` / `vault`), флаги, крупнейшие
  спот-остатки (для поиска хеджа). Список обновляется первым прогоном суток UTC; если лидерборд недоступен,
  берётся последний сохранённый список (`list_stale` в `meta/runs_YYYY-MM.jsonl`).
- **Флаги маркет-мейкеров и vault-ов:** `vault` (роль `vault` либо HLP и его дочерние адреса),
  `mm_turnover` (месячный оборот / счёт ≥ 100), `two_sided_book` (в снимке ≥ 10 монет, обе стороны,
  |нетто| / брутто ≤ 0,5). Флаги только помечают; из файлов ничего не выбрасывается.
- **Ошибки API** по кошельку: одна повторная попытка; адреса с ошибкой — в `meta/runs_YYYY-MM.jsonl`
  (`err`). В v1 такой кошелёк молча пропадал из снимка.
- В строки `positions_YYYY-MM.jsonl` добавлены ключи `v, sel, ntl, n_pos, gross_usd, net_usd, flags`.

### `gex_logger.py`
- **Знак:** `net_gex_usd_per_1pct` — наивная конвенция «дилеры long calls / short puts» (коллы +, путы −).
  По Glassnode (18.12.2025) [вендор] в крипте она может давать обратный знак. Теперь пишутся сырые данные,
  чтобы пересчитать любую конвенцию без повторного сбора: `raw` по корзинам `all / 0dte / 1dte` —
  `gamma_call`, `gamma_put` (без знака, USD на 1%), `oi_call`, `oi_put`, `strikes: [[страйк, gamma_call,
  gamma_put, oi_call, oi_put], …]` в пределах ±35% от цены, и `by_expiry`. Проверено на живом снимке:
  `gamma_call − gamma_put` совпадает с `net_gex_usd_per_1pct` до $1.
- **Полная цепочка раз в час** — `state/gex/chain/YYYY-MM-DD.jsonl.gz` (экспирация, страйк, тип, OI, IV;
  для IBIT ещё гамма CBOE): позволит пересчитать Zero Gamma при другом знаке. ~0,4 МБ в день.
- **IBIT → цена BTC:** формула `страйк × (BTC / цена IBIT)` верна, пока идут торги США. Вне торгов цена IBIT
  стоит, а BTC движется, и «стена в цене BTC» плывёт вместе с BTC (тест: при +10% BTC за выходные стена
  уезжает на 10%). Старые поля не тронуты; добавлены `fresh`, `btc_per_ibit_ref` (медиана последних ≤ 20
  «свежих» коэффициентов), `call_wall_btc_ref`, `put_wall_btc_ref`, `call_wall_ibit`, `put_wall_ibit`.
  Анализ применяет ту же поправку к старым файлам.
- Ошибки источников пишутся как `{"error", "error_type", "http_status"}`; Deribit — одна повторная попытка.

## Диск (измерено 07.12.2026)
| Что | На прогон | В месяц | Сжатие gzip |
|---|---|---|---|
| hl `positions_YYYY-MM.jsonl` (список v1) | 91–100 КБ | ~0,28 ГБ | ×4 |
| hl `ext/positions_*.jsonl` | 40 КБ | ~0,11 ГБ | ×2,8, файлы старше вчерашнего сжимаются сами |
| gex `YYYY-MM.jsonl` v2 | 16 КБ (v1 — 4 КБ) | ~45 МБ | ×4,3 |
| gex `chain/` | 16 КБ в час | ~12 МБ | уже сжато |
| liq | — | десятки МБ [оценка] | — |

Прежняя оценка «~5 ГБ в месяц на Hyperliquid» была завышена примерно в 20 раз.
Сжатие прошлых месяцев — только по команде, потому что имя файла меняется на `.jsonl.gz`
(другие скрипты могут ждать `.jsonl`; `live.analysis` и `live.status` читают оба варианта):
```bash
python3 -m live.loggers.hl_whales_logger --compact --dry-run   # показать, что будет сжато
python3 -m live.loggers.hl_whales_logger --compact
python3 -m live.loggers.gex_logger --compact
```
Либо автоматически: `HL_GZIP_PAST_MONTHS=1`, `GEX_GZIP_PAST_MONTHS=1` в окружении cron.

## Анализ: `python3 -m live.analysis.run_all`
- Читает `live/state/{gex,hl,liq}/`. Переживает отсутствие папок, пропуски, оборванные строки, битый gzip,
  смесь форматов v1 и v2, незнакомые поля.
- Цены — 5m-свечи перпетов: история с data.binance.vision, последние 1–2 дня с BingX. Только BingX не хватит:
  он хранит 5m-свечи около 45–60 дней [измерено 07.12.2026]. Кэш — `live/state/analysis_cache/`.
- Считает 8 первичных тестов из предрегистрации и вторичные варианты, пишет
  `live/state/analysis_report.md` и `analysis_report.json`. На двух месяцах данных — 1–3 минуты [оценка по
  синтетике]; 3 млн строк ликвидаций требуют около 0,7 ГБ памяти.
- Опции: `--state ПАПКА`, `--out ФАЙЛ`, `--only gex,hl,liq`, `--no-secondary`, `--all-coins`,
  `--prices auto|vision|bingx|local|none|dir:ПАПКА`.

Как читать вердикты:
| Вердикт | Значит |
|---|---|
| INSUFFICIENT | данных меньше заранее заданного минимума; рядом — «need N more days» и причина |
| NO_EFFECT | эффекта нет либо он не повторился на последних 40% периода |
| CANDIDATE | тот же знак в обеих частях и |t| ≥ 2 на последних 40%; продолжать сбор, ничего не менять |
| CONFIRMED_STAT | |t| ≥ 3,0, плацебо p ≤ 0,003 и эффект больше издержек. Это повод написать замороженную стратегию и поставить её на бумагу, не повод торговать |

Колонка MDE — какой минимальный эффект такая выборка вообще способна обнаружить. Если MDE больше
правдоподобного эффекта, «NO_EFFECT» значит только «не видно», а не «нет».

## Состояние: `python3 -m live.status`
Не больше 60 строк: боты (equity, открытые позиции с входом и стопом, число закрытых сделок, сумма и
средний R, последний запуск, последние ошибки из `bot.log`), логгеры (первая и последняя метка, число
снимков, максимальный пропуск, объём), доступность источников (только HTTP-статус). Секреты не печатаются:
для `.env` — только имена заданных ключей; каждая строка проходит фильтр (значения из `.env`, параметры URL,
токены, длинные строки). `--no-net` — без сетевых проверок.

## Проверка самого инструмента
```bash
python3 -m live.loggers.test_loggers        # парсеры Bybit/Binance по примерам из документации + локальная заглушка
python3 -m live.analysis.test_analysis      # ~2 минуты; SKIP_SLOW=1 — без синтетики, ~10 секунд
python3 -m live.analysis.synth --out /tmp/s --days 120 --effect strong   # синтетика с подложенным эффектом
python3 -m live.analysis.run_all --state /tmp/s/state --prices dir:/tmp/s/prices
```
Результаты проверки на синтетике и на реальной пробе — в `trading/results/logger_toolkit.md`.

## Что не проверено
- Живые потоки Bybit и Binance: из облака США они заблокированы. Парсеры сверены с примерами официальной
  документации и локальной заглушкой; адрес Binance `/market/ws/` взят из документации и ни разу не открывался.
- IBIT: 07.12.2026 адрес CBOE отдавал из песочницы 403 (Cloudflare). Разбор IBIT проверен на искусственном
  ответе в формате логгера; работает ли источник с сервера — видно в отчёте («IBIT ok %»).
- Условия использования CBOE delayed quotes — проверить.
- Время выполнения анализа на реальных двух месяцах данных (оценка 1–3 минуты получена на синтетике).
