# Отдельный ключ «только чтение» для аудита бота «Чжао»

Для владельца. Инструкция, а не юридическая или финансовая консультация. Страницы бирж открыты 2026-12-07; меню
меняются: там, где подпись кнопки подтвердить не удалось, стоит «проверить».

## 1. Зачем отдельный ключ
- Самый надёжный источник для аудита — история самой биржи: сделки, комиссии, фандинг, переводы. Логи бота вторичны.
- Ключ бота умеет торговать. Ключ «только чтение» не может ни торговать, ни переводить, ни выводить: ни ошибка
  программы, ни утечка не потеряют деньги. Его можно удалить сразу после аудита, не трогая бота и его ключ.
- Скрипт `deploy/zhao_fetch_history.py` шлёт только запросы чтения (HTTP GET по жёсткому списку), сначала спрашивает
  у биржи права ключа и отказывается работать с ключом, который может торговать или выводить.

## 2. Общие правила (все три биржи)
- Права: только чтение (Read). Галочки торговли (Spot, Futures / Contract / Perpetual), перевода (Transfer) и вывода
  (Withdraw) не ставить. Ключ создаётся в том аккаунте или субаккаунте, где торгует бот.
- IP: привязать ключ к IPv4 сервера (он виден в панели Hetzner). С другого адреса такой ключ не сработает.
- Secret показывается один раз. Сразу вставьте его в файл на сервере (раздел 6) и больше никуда: не в чат,
  не в репозиторий, не в командную строку, не на скриншот.

## 3. Bybit
[офиц.] Help Center «How to Create Your API Key?», обновлено 2025-11-25:
https://www.bybit.com/en/help-center/article/How-to-create-your-API-key
1. Только на сайте (в приложении нельзя): https://www.bybit.com/app/user/api-management или значок человека справа
   вверху → API. Справа на странице API Management — кнопка «Create New Key».
2. Окно настроек. Подписи полей в статье только на картинках — проверить: тип «System-generated API Keys», назначение
   «API Transaction», имя `zhao-audit`, права «Read-Only», доступ только с IP сервера. Разделы (Unified Trading /
   Contract: Orders, Positions; Assets: Wallet; Exchange History) при «Read-Only» дают только чтение — отметьте их.
3. Код Google Authenticator → «Next Step».
- Ключ без привязки к IP перестаёт действовать через 90 дней [офиц., https://bybit-exchange.github.io/docs/faq].
- Скрипт проверяет ключ запросом `GET /v5/user/query-api`: поле `readOnly` должно быть 1.

## 4. BingX
[офиц.] Документация API, разделы «Create an API key» и «API key permissions»:
https://developers.bingx.com/api-docs/en (страница-приложение; текст прочитан из её кода)
1. Значок профиля справа вверху → «API Management» (прямая ссылка https://bingx.com/en/accounts/api) → синяя
   кнопка «Create API» справа вверху.
2. Имя до 25 символов (`zhao-audit`), права, IP сервера → «Confirm». Новый ключ по умолчанию только для чтения:
   оставьте «Read», НЕ включайте Spot trading, Perpetual futures, Universal transfer, Withdrawal, Sub-account.
- Скрипт проверяет ключ запросом `GET /openApi/v1/account/apiPermissions`: в ответе должно быть только «2 — чтение».

## 5. Bitunix
[офиц.] Help Center, статья о CoinTracking (обновлено 2026-05-18) и Academy «Bitunix API Guide» (2026-09-03):
https://www.bitunix.com/hub/helpcenter/article/bitunix-tax-guide-how-to-connect-cointracking-to-automatically-import-transaction-records?id=131
https://www.bitunix.com/hub/academy/operation-guide/bitunix-product-guide/bitunix-api-guide
1. Значок профиля справа вверху → «API Management» → кнопка «Create API».
2. Name `zhao-audit`; Purpose «Bind Third-Party App» — права «Read-only» выставляются автоматически.
3. IP: до 20 адресов через запятую — укажите IP сервера. Подтверждение кодом из e-mail.
- Проверить первым запуском: принимает ли фьючерсный API ключ с Purpose «Bind Third-Party App» (отказ выглядит как
  «403 This API key does not support this operation»). Годится и «Trading API», если там можно оставить только чтение.
- У Bitunix нет запроса «какие права у ключа» [офиц.: в документации API его нет]: скрипт требует флаг
  `--allow-unverified-key`. Разрешаете его только вы и только после того, как сами увидели в API Management, что
  ключ read-only.

## 6. Куда положить ключ на сервере
```bash
umask 077
nano ~/.zhao_audit.env     # через редактор: команда вида «echo КЛЮЧ > файл» осталась бы в истории shell
chmod 600 ~/.zhao_audit.env
```
В файле две строки: `ZHAO_AUDIT_KEY=...` и `ZHAO_AUDIT_SECRET=...`. Файл лежит вне репозитория. Добавьте строку
`~/.zhao_audit.env` в `trading/deploy/secret_files.local`: мост отчётов заблокирует любой исходящий файл с этим ключом.
Серверному Claude скажите только: «ключ в `~/.zhao_audit.env`, переменные те же, биржа такая-то».

## 7. Что запустит серверный Claude
```bash
cd ~/research-trading/trading          # если ccxt стоит только в venv: .venv/bin/python вместо python3
python3 deploy/zhao_fetch_history.py --exchange bingx --dry-run     # список запросов; сеть и ключ не трогает
python3 deploy/zhao_fetch_history.py --exchange bingx --env-file ~/.zhao_audit.env \
    --key-var ZHAO_AUDIT_KEY --secret-var ZHAO_AUDIT_SECRET --check-key      # только проверка прав ключа
python3 deploy/zhao_fetch_history.py --exchange bingx --env-file ~/.zhao_audit.env \
    --key-var ZHAO_AUDIT_KEY --secret-var ZHAO_AUDIT_SECRET                  # выгрузка за 180 дней
```
Вместо `bingx` — `bybit` или `bitunix` (для Bitunix добавить `--allow-unverified-key`, раздел 5). Результат — папка
`trading/live/state/outbox/zhao/`: сделки, фандинг, переводы, `fetch_report.md` с перечнем запросов и пробелов.

## 8. После аудита
- Удалить ключ на бирже. Bybit [офиц., обновлено 2025-11-25]: API Management → столбец Action → «Delete» → «Confirm»
  (https://www.bybit.com/en/help-center/article/How-to-Delete-Your-API-Key). BingX, Bitunix: там же (проверить).
- Удалить файл: `shred -u ~/.zhao_audit.env` — и убрать его строку из `deploy/secret_files.local`.
- Если ключ где-то засветился: сначала удалить его на бирже (`deploy/SECRETS_POLICY.md`, раздел 3).
