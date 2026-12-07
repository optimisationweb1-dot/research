# Реальная проба 07.12.2026: вывод python3 -m live.analysis.run_all

Два прогона на данных, собранных в песочнице 07.12.2026 (04:58–05:57 UTC). Выборка крошечная: это проверка разбора реальных форматов, а не результатов. IBIT в пробе нет: адрес CBOE отдавал из песочницы 403.

## A. Формат v1 (логгеры в том виде, в каком они переданы 01.10.2026)

### 1. Данные
| логгер | файлов | снимков / строк | первый | последний | дней | покрытие | макс. пропуск, ч | МБ |
|---|---|---|---|---|---|---|---|---|
| gex | 1 | 4 | 2026-12-07 04:58 | 2026-12-07 05:15 | 0.01 | 100% | 0.15 | 0.0 |
| hl | 1 | 4 | 2026-12-07 05:00 | 2026-12-07 05:15 | 0.01 | 100% | 0.12 | 0.4 |
| liq | 1 | 173 | 2026-12-07 05:04 | 2026-12-07 05:14 | 0.01 | 100% | 0.01 | 0.0 |
- gex: формат v1 4 / v2 0 снимков; без ошибок: Deribit BTC 100%, ETH 100%, IBIT 0%; дней с покрытием ≥ 80%: 0; битых строк 0
- hl: кошельков 100 (список v1 100, расширенный 0); с позициями (медиана на снимок) 17; классы {'vault': 1, 'mm_like': 1, 'basket': 5, 'directional': 11, 'inactive': 82}; дней с покрытием ≥ 80%: 0; битых строк 0
- liq: строк по биржам {'okx': 173}; формат v1 173 / v2 0; покрытие по биржам {'okx': 1.0}; строк без USD 0; битых строк 0
- цены 5m: BTC: cache+bingx, ETH: cache+bingx, SOL: cache+bingx

### 2. Первичные тесты (8, параметры заморожены)
| id | n | оценка (всё) | t_day | t_week | EXP | CONF | t CONF | p CONF | MDE | вердикт |
|---|---|---|---|---|---|---|---|---|---|---|
| G1 | 0 | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | **INSUFFICIENT** |
| G4 | 0 | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | **INSUFFICIENT** |
| G2 | 0 | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | **INSUFFICIENT** |
| G3 | 0 | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | **INSUFFICIENT** |
| W1 | 0 | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | **INSUFFICIENT** |
| W2 | 0 | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | **INSUFFICIENT** |
| L1 | 0 | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | **INSUFFICIENT** |
| L2 | 0 | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | **INSUFFICIENT** |
- G1: GEX walls (Deribit BTC, all+0dte+1dte) as S/R: 1h bounce vs placebo levels. INSUFFICIENT: insufficient data: need 90 more days (real touches 0 (EXP 0, CONF 0), need 100 / 60 / 40; CONF days with touches 0, need 15)
- G4: Zero gamma (Deribit BTC) as S/R: 1h bounce vs placebo levels. INSUFFICIENT: insufficient data: no level touches found
- G2: Negative gamma -> log RV next 4h (controls: past RV, time of day). INSUFFICIENT: insufficient data: no usable snapshots on the price grid
- G3: Negative gamma -> 1h return autocorrelation (interaction). INSUFFICIENT: insufficient data: no usable snapshots on the price grid
- W1: Whale flow (24h change of net position, non-MM wallets) -> next 24h return, BTC+ETH+SOL. INSUFFICIENT: insufficient data: need 90 more days (0 good days, need 90; signal needs >= 5 days of history)
- W2: Whale level (net / gross of non-MM wallets) -> next 24h return, BTC+ETH+SOL. INSUFFICIENT: insufficient data: need 90 more days (0 good days, need 90; signal needs >= 5 days of history)
- L1: Liquidation cascade -> 1h signed return (>0 reversal) vs matched-volatility bars, BTC+ETH+SOL. INSUFFICIENT: insufficient data: no cascade events (z-score needs >= 2 days of covered history)
- L2: Liquidation cascade -> 4h signed return (>0 reversal) vs matched-volatility bars, BTC+ETH+SOL. INSUFFICIENT: insufficient data: no cascade events (z-score needs >= 2 days of covered history)
Единицы: G1, G4, L1, L2 — разница доходности «событие минус плацебо» (>0 = отскок/разворот); G2 — коэффициент при «гамма < 0» в ln RV; G3 — добавка к автокорреляции при гамма < 0; W1, W2 — доходность за 24 ч на 1σ сигнала. MDE — минимальный эффект, который такая выборка способна обнаружить (|t| ≥ 3, мощность 80%).

### 3. Описательно (без вердикта)
- GEX, касания реальных уровней по (корзина/тип): {'0dte/call_wall': 1}; плацебо-касаний 2
- GEX стены: «разворот первым» — реальные n/a, плацебо n/a; средняя 1h-доходность реальных касаний против нуля n/a (t_day n/a)
- GEX: доля снимков с отрицательной гаммой all/0dte/1dte: 1.00 / 0.00 / 0.00; медианное расстояние уровней all от цены (call/put/zero): 0.471 / 0.054 / 0.093
- Киты: активных кошельков первичной популяции (медиана) 16, всех 17; доля списка v1 без единой перп-позиции 0.83; событий ≥ $5 млн: 0
- Киты сейчас, нетто/брутто $ млн (первичная популяция): BTC -241.0/241.0; ETH -135.8/135.8; SOL -52.7/52.8
- Ликвидации: каскадов 0 {}; с подобранным плацебо n/a
- Проверка сторон (доля USD, где сторона согласуется с движением цены; норма ≥ 0,65): okx/v1 0.98 (n 64)
- OKX usd computed for 173 rows without usd (ctVal from OKX public endpoint); 0 rows of unknown instruments left without usd

### 4. Вторичные варианты: посчитано 43, ни у одного нет достаточной выборки (см. JSON)

### 5. Предупреждения о данных
- gex: IBIT data present in only 0% of snapshots (CBOE endpoint errors) - IBIT tests are weak or impossible
- hl: 83% of the v1 top-list wallets never held a perp position (leaderboard accountValue includes spot) - the v1 list is mostly not perp whales
- liq: no rows from bybit at all - that stream never delivered data on the server
- liq: no rows from binance at all - that stream never delivered data on the server

### 6. Отклонения от предрегистрации
- цены: история с data.binance.vision, последние дни с BingX (BingX хранит 5m-свечи ~45–60 дней)
- вторичный вариант «вход после конца каскада» не реализован
- вторичные варианты с альтернативным знаком гаммы ждут данных логгера v2

### 7. Что не удалось проверить
- Причинность: все тесты — статистическая связь на одном рыночном режиме периода сбора.
- Полноту ликвидаций: Binance отдаёт не больше одной ликвидации на символ в секунду, Bybit — только монеты из списка логгера.
- Знак позиции дилеров: GEX посчитан в наивной конвенции (коллы +, путы −).
- Кошельки с хеджем вне Hyperliquid: фильтр видит только позиции на самой бирже.

_Сформировано `python3 -m live.analysis.run_all` за 5 с; state: live/state; подробности: analysis_report.json._

## B. Формат v2 (логгеры после доработки)

### 1. Данные
| логгер | файлов | снимков / строк | первый | последний | дней | покрытие | макс. пропуск, ч | МБ |
|---|---|---|---|---|---|---|---|---|
| gex | 1 | 7 | 2026-12-07 05:12 | 2026-12-07 05:51 | 0.03 | 84% | 0.31 | 0.1 |
| hl | 1+1 | 7 | 2026-12-07 05:13 | 2026-12-07 05:51 | 0.03 | 86% | 0.3 | 1.2 |
| liq | 1 | 452 | 2026-12-07 05:16 | 2026-12-07 05:57 | 0.03 | 100% | 0.2 | 0.1 |
- gex: формат v1 0 / v2 7 снимков; без ошибок: Deribit BTC 100%, ETH 100%, IBIT 0%; дней с покрытием ≥ 80%: 0; битых строк 0
- hl: кошельков 200 (список v1 100, расширенный 100); с позициями (медиана на снимок) 68; классы {'vault': 3, 'mm_like': 17, 'basket': 8, 'directional': 52, 'inactive': 120}; дней с покрытием ≥ 80%: 0; битых строк 0
- liq: строк по биржам {'okx': 452}; формат v1 0 / v2 452; покрытие по биржам {'okx': 1.0}; строк без USD 0; битых строк 0
- цены 5m: BTC: cache, ETH: cache, SOL: cache

### 2. Первичные тесты (8, параметры заморожены)
| id | n | оценка (всё) | t_day | t_week | EXP | CONF | t CONF | p CONF | MDE | вердикт |
|---|---|---|---|---|---|---|---|---|---|---|
| G1 | 0 | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | **INSUFFICIENT** |
| G4 | 0 | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | **INSUFFICIENT** |
| G2 | 0 | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | **INSUFFICIENT** |
| G3 | 0 | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | **INSUFFICIENT** |
| W1 | 0 | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | **INSUFFICIENT** |
| W2 | 0 | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | **INSUFFICIENT** |
| L1 | 0 | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | **INSUFFICIENT** |
| L2 | 0 | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | **INSUFFICIENT** |
- G1: GEX walls (Deribit BTC, all+0dte+1dte) as S/R: 1h bounce vs placebo levels. INSUFFICIENT: insufficient data: need 90 more days (real touches 0 (EXP 0, CONF 0), need 100 / 60 / 40; CONF days with touches 0, need 15)
- G4: Zero gamma (Deribit BTC) as S/R: 1h bounce vs placebo levels. INSUFFICIENT: insufficient data: no level touches found
- G2: Negative gamma -> log RV next 4h (controls: past RV, time of day). INSUFFICIENT: insufficient data: no usable snapshots on the price grid
- G3: Negative gamma -> 1h return autocorrelation (interaction). INSUFFICIENT: insufficient data: no usable snapshots on the price grid
- W1: Whale flow (24h change of net position, non-MM wallets) -> next 24h return, BTC+ETH+SOL. INSUFFICIENT: insufficient data: need 90 more days (0 good days, need 90; signal needs >= 5 days of history)
- W2: Whale level (net / gross of non-MM wallets) -> next 24h return, BTC+ETH+SOL. INSUFFICIENT: insufficient data: need 90 more days (0 good days, need 90; signal needs >= 5 days of history)
- L1: Liquidation cascade -> 1h signed return (>0 reversal) vs matched-volatility bars, BTC+ETH+SOL. INSUFFICIENT: insufficient data: no cascade events (z-score needs >= 2 days of covered history)
- L2: Liquidation cascade -> 4h signed return (>0 reversal) vs matched-volatility bars, BTC+ETH+SOL. INSUFFICIENT: insufficient data: no cascade events (z-score needs >= 2 days of covered history)
Единицы: G1, G4, L1, L2 — разница доходности «событие минус плацебо» (>0 = отскок/разворот); G2 — коэффициент при «гамма < 0» в ln RV; G3 — добавка к автокорреляции при гамма < 0; W1, W2 — доходность за 24 ч на 1σ сигнала. MDE — минимальный эффект, который такая выборка способна обнаружить (|t| ≥ 3, мощность 80%).

### 3. Описательно (без вердикта)
- GEX, касания реальных уровней по (корзина/тип): {'0dte/call_wall': 1}; плацебо-касаний 2
- GEX стены: «разворот первым» — реальные n/a, плацебо n/a; средняя 1h-доходность реальных касаний против нуля n/a (t_day n/a)
- GEX: доля снимков с отрицательной гаммой all/0dte/1dte: 1.00 / 0.00 / 0.00; медианное расстояние уровней all от цены (call/put/zero): 0.470 / 0.055 / 0.092
- Киты: активных кошельков первичной популяции (медиана) 60, всех 68; доля списка v1 без единой перп-позиции 0.83; событий ≥ $5 млн: 1
- Киты сейчас, нетто/брутто $ млн (первичная популяция): BTC -190.5/553.4; ETH -106.5/251.3; SOL -15.8/75.4
- Ликвидации: каскадов 0 {}; с подобранным плацебо n/a
- Проверка сторон (доля USD, где сторона согласуется с движением цены; норма ≥ 0,65): okx/v2 0.92 (n 135)
- OKX usd computed for 13 rows without usd (ctVal from meta file); 0 rows of unknown instruments left without usd

### 4. Вторичные варианты: посчитано 43, ни у одного нет достаточной выборки (см. JSON)

### 5. Предупреждения о данных
- gex: IBIT data present in only 0% of snapshots (CBOE endpoint errors) - IBIT tests are weak or impossible
- hl: 83% of the v1 top-list wallets never held a perp position (leaderboard accountValue includes spot) - the v1 list is mostly not perp whales
- liq: no rows from bybit at all - that stream never delivered data on the server
- liq: no rows from binance at all - that stream never delivered data on the server

### 6. Отклонения от предрегистрации
- цены: история с data.binance.vision, последние дни с BingX (BingX хранит 5m-свечи ~45–60 дней)
- вторичный вариант «вход после конца каскада» не реализован
- вторичные варианты с альтернативным знаком гаммы ждут данных логгера v2

### 7. Что не удалось проверить
- Причинность: все тесты — статистическая связь на одном рыночном режиме периода сбора.
- Полноту ликвидаций: Binance отдаёт не больше одной ликвидации на символ в секунду, Bybit — только монеты из списка логгера.
- Знак позиции дилеров: GEX посчитан в наивной конвенции (коллы +, путы −).
- Кошельки с хеджем вне Hyperliquid: фильтр видит только позиции на самой бирже.

_Сформировано `python3 -m live.analysis.run_all` за 0 с; state: live/state; подробности: analysis_report.json._
