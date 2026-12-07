# Replay и сверка ботов: как запускать на сервере

Два инструмента, оба только читают данные. Ключи не нужны и не читаются, ордера не отправляются, Telegram не используется.

| Файл | Что делает |
|---|---|
| `live/replay.py` | Проигрывает ботов день за днём (TSMOM) и свеча за свечой (crowd) на истории. Вызывает настоящие `live.tsmom_bot.run()` и `live.crowd_bot.run()`; подменены только биржа, часы, Telegram и папка состояния. |
| `live/reconcile.py` | Сравнивает журнал и состояние бота на сервере с replay: лишние и пропущенные сделки, проскальзывание в б.п., комиссии, разница в R. |
| `live/test_replay.py` | Тесты replay и тесты найденных ошибок (падают на текущих ботах, проходят на копии с патчем). |

Результаты replay за 01.10–07.12.2026 и разбор ошибок ботов: `results/replay_2026Q4.md`.

## 1. Подготовка (один раз)

```bash
cd ~/research/trading
python3 -m pip install ccxt pandas numpy pyarrow        # если ещё не стоят
python3 -m live.test_replay                             # ~1–2 мин, сети не нужно; в конце должно быть ALL OK
python3 -m live.replay fetch                            # свечи BingX и лимиты рынков -> data/bingx/ (в git не попадает)
```

`fetch` качает через ccxt дневные свечи 20 монет (last и mark) и 4h-свечи 10 монет. BingX иногда отвечает `100410` (перегрузка) — скрипт сам повторяет запрос.

## 2. Сверка: что бот сделал и что должен был сделать

Запускать из `~/research/trading`, вывод можно целиком вставить в чат.

```bash
# TSMOM, реальные деньги
python3 -m live.reconcile --trades live/state/trades_live.csv --state live/state/state_live.json --refresh
# TSMOM, бумага
python3 -m live.reconcile --trades live/state/trades_paper.csv --state live/state/state_paper.json
# crowd, бумага
python3 -m live.reconcile --trades live/state/trades_crowd_paper.csv --state live/state/state_crowd_paper.json
```

Что скрипт определяет сам и как это поправить:

| Что | Откуда берётся | Опция |
|---|---|---|
| Режим | имя файла (`trades_live` / `trades_paper` / `trades_crowd_paper`) | `--mode` |
| Список монет и их порядок | ключи `last_bar` в файле состояния | `--symbols BTC ETH` |
| Дата запуска | первая строка `[live] equity ...` в `live/state/bot.log`; если лога нет — самая ранняя сделка | `--start 2026-10-01` |
| Стартовый капитал | та же строка лога; если лога нет — 1000 | `--equity 1000` |
| Риск, лимит, стоп по просадке | 0,25 / 3 / 15 (значения из `.env.example`) | `--risk`, `--max-open-risk`, `--dd-halt` |

- Если дата запуска взята «по самой ранней сделке», а бот в первый день сигналов не нашёл, replay начнётся позже, чем бот. Тогда задайте `--start` вручную.
- `--csv файл.csv` сохраняет таблицу сделка-к-сделке.
- `--patched` проигрывает ботов с применённым патчем. Нужно после того, как патч установлен на сервере.

Как читать вывод:

- `matched / missing in journal / extra in journal` — сколько сделок совпало, каких нет в журнале бота и каких нет в replay.
- `entry slippage ... bps (+ = worse)` — насколько реальная цена входа хуже цены replay. Replay входит по цене открытия дневной свечи; бот — по рынку около 00:07 UTC. Разница в единицы-десятки б.п. нормальна.
- `R as the bot writes it` — сравнение R в том виде, как его пишет сам бот (без комиссий).
- `wallet: state ... vs replay ...` — разница баланса с разбивкой: цены, пропущенные сделки, остальное (комиссии, funding, пополнения).
- `NOTE the replayed bot CRASHED` — в replay бот упал с исключением. Ту же ошибку ищите в `live/state/cron.log`.

## 3. Replay без сверки

```bash
python3 -m live.replay tsmom --start 2026-10-01 --equity 1000 --risk 0.25 --symbols BTC ETH
python3 -m live.replay tsmom --start 2026-10-01 --mode paper                # 20 монет, бумага
python3 -m live.replay tsmom --start 2026-10-01 --out results/my_tsmom      # + CSV журнала и кривой капитала
python3 -m live.replay tsmom --start 2026-10-01 --skip-days 2026-10-28 2026-10-29   # «сервер лежал»
python3 -m live.replay crowd --start 2026-10-01
python3 -m live.replay crowd --start 2026-10-01 --ratio api                 # бот сам ходит в эмуляцию Binance API
python3 -m live.replay sweep --from 2026-10-01 --to 2026-10-14 --symbols BTC ETH   # зависимость от дня запуска
python3 -m live.replay xcheck --start 2026-10-01                            # сверка с движком бэктеста (нужен кэш bt.data)
python3 -m live.replay ratio-check                                          # архив Binance против API (нужен fapi)
python3 -m live.replay all                                                  # всё, что лежит в results/replay_*
```

- `--mode live` (по умолчанию) — бот в боевом режиме против имитации биржи: рыночные ордера, стоп-ордера на бирже, баланс.
- `--mode paper` — бумажный режим бота как есть.
- `--state-out ПАПКА` — сохранить файлы, которые бот написал бы сам: `state_<mode>.json`, `trades_<mode>.csv`, `bot.log`.
- `--patched` — боты с применённым `results/replay_bot_patches.diff` (во временной копии; файлы ботов не меняются).
- Для crowd нужен архив long/short ratio Binance. Если `data/metrics/` нет, replay сам скачает нужные дни с data.binance.vision в `data/bingx/metrics/`. Архив отстаёт на 1–2 дня, поэтому crowd-replay заканчивается раньше TSMOM.

### Что стоит один раз проверить на сервере

Из тестовой среды это проверить нельзя: `fapi.binance.com` там закрыт (HTTP 451).

```bash
python3 -m live.replay ratio-check        # сравнивает архив и fapi за последние 30 дней
```

В выводе должно быть: значения совпадают (доля ≥ 0,99) и сдвиг меток `+0 min` для последних недель. 07.12.2026 то же самое проверено через `www.binance.com/futures/data/...` (тот же путь, другой хост).

## 4. Что replay упрощает

1. Цена на момент запуска = цена открытия свечи, которая формируется в этот момент. Реальный бот берёт последнюю цену около 00:07 UTC.
2. Рыночные ордера исполняются по этой цене ± 2 б.п., комиссия 0,05% (ставки BingX VIP0).
3. Боевой стоп срабатывает, если дневная свеча **mark price** BingX коснулась стопа; исполнение по цене стопа ∓ 2 б.п. Если свеча открылась за стопом — по цене открытия. Время срабатывания внутри дня неизвестно.
4. Бумажный стоп — как в самом боте: раз в сутки по high/low закрытой свечи.
5. Funding не учитывается (боты его тоже не учитывают). Оценка порядка величины — в отчёте.
6. Лимиты и шаги лота BingX — на дату скачивания, а не на каждый день истории.
7. Повторный запуск cron в 00:37 не проигрывается: после успешного запуска он ничего не делает.
8. Long/short ratio берётся из архива Binance и приводится к виду REST API: сдвиг меток времени и округление долей до 4 знаков.
9. Имитация биржи принимает любой корректный ордер. Отказы, частичные исполнения и недоступность биржи есть только в тестах.

## 5. Патч ботов

`results/replay_bot_patches.diff` — предлагаемые исправления `tsmom_bot.py` и `crowd_bot.py`. К файлам ботов он **не применён**. Порядок:

```bash
cd ~/research
patch -p1 --dry-run < trading/results/replay_bot_patches.diff    # проверка, что накладывается
patch -p1 < trading/results/replay_bot_patches.diff
cd trading && python3 -m live.test_replay                        # должно быть ALL OK
python3 -m live.tsmom_bot --check                                # только чтение
```

После патча первый боевой запуск — снова на 1–2 монетах. Убедитесь в интерфейсе BingX, что стоп-ордер стоит: новые ветки кода (повтор стопа, аварийное закрытие, сверка по `fetch_order`) на реальной бирже не проверялись.
