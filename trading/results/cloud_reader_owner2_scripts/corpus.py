# Benign, realistic report files for the false-positive measurement (cloud_reader_owner2).
# Every string here is invented. Nothing is a real credential: signatures and ids are random hex.
import base64
import json
import random
import struct
import zlib

R = random.Random(20261207)
SYMS = ["BTC/USDT:USDT", "ETH/USDT:USDT", "SOL/USDT:USDT", "XRP/USDT:USDT", "DOGE/USDT:USDT", "BNB/USDT:USDT"]
RAW = ["BTCUSDT", "ETHUSDT", "SOLUSDT", "XRPUSDT", "DOGEUSDT", "BNBUSDT"]


def hx(n):
    return "".join(R.choice("0123456789abcdef") for _ in range(n))


def uuid():
    return "%s-%s-4%s-%s%s-%s" % (hx(8), hx(4), hx(3), R.choice("89ab"), hx(3), hx(12))


def ts(i, day=7, h0=0):
    m = i % 60
    h = (h0 + i // 60) % 24
    return "2026-12-%02dT%02d:%02d:%02dZ" % (day, h, m, R.randint(0, 59))


def ms():
    return str(1733500000000 + R.randint(0, 99999999))


def price(sym):
    base = {"BTC": 97000, "ETH": 3600, "SOL": 230, "XRP": 2.4, "DOGE": 0.41, "BNB": 710}[sym.split("/")[0]]
    return round(base * (1 + R.uniform(-0.02, 0.02)), 4)


def b58(n):
    a = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"
    return "".join(R.choice(a) for _ in range(n))


# ------------------------------------------------------------------------------------------- log lines
def log_line(i, sig_url=False, cache_md5=False, move_uuid=False):
    t = ts(i)
    s = R.choice(SYMS)
    r = RAW[SYMS.index(s)]
    p = price(s)
    k = R.randint(0, 29)
    if sig_url:
        return ("%s ERROR live_bot: fetch_balance failed: ccxt.base.errors.ExchangeNotAvailable: binance GET "
                "https://fapi.binance.com/fapi/v2/account?timestamp=%s&recvWindow=10000&signature=%s 503 Service "
                "Temporarily Unavailable" % (t, ms(), hx(64)))
    if cache_md5:
        return "%s DEBUG data: cache key %s hit (ohlcv %s 1h, 500 bars)" % (t, hx(32), r)
    if move_uuid:
        return "%s INFO paper: trailing stop: move SL of order %s to %.1f" % (t, uuid(), p * 0.98)
    lines = [
        "%s INFO tsmom_paper: %s bar close %.2f signal %+d target %.4f" % (t, s, p, R.choice([-1, 0, 1]), R.uniform(0, 0.05)),
        "%s INFO paper fill: order %s %s %.4f @ %.2f fee %.4f USDT" % (t, uuid(), R.choice(["BUY", "SELL"]), R.uniform(0.001, 2), p, R.uniform(0.01, 2)),
        '%s WARNING retry 1/3: ccxt.base.errors.RateLimitExceeded: bybit {"retCode":10006,"retMsg":"Too many visits!","result":{},"retExtInfo":{},"time":%s}' % (t, ms()),
        "%s ERROR ccxt.base.errors.RequestTimeout: bybit GET https://api.bybit.com/v5/market/kline?category=linear&symbol=%s&interval=60&limit=200 request timeout (10000 ms)" % (t, r),
        '%s ERROR ccxt.base.errors.InvalidNonce: binance {"code":-1021,"msg":"Timestamp for this request is outside of the recvWindow."}' % t,
        '%s ERROR ccxt.base.errors.InsufficientFunds: bingx {"code":101204,"msg":"Insufficient margin","data":{}}' % t,
        '%s ERROR ccxt.base.errors.PermissionDenied: binance {"code":-2015,"msg":"Invalid API-key, IP, or permissions for action."}' % t,
        "%s INFO funding: %s rate %.6f next 2026-12-07T16:00:00Z" % (t, r, R.uniform(-0.0003, 0.0005)),
        "%s INFO hl_whales: wallet 0x%s opened %s %s notional %d USD" % (t, hx(40), R.choice(["long", "short"]), s.split("/")[0], R.randint(500000, 9000000)),
        "%s INFO liq_logger: liquidation %s %s %.3f @ %.1f (exec %s)" % (t, r, R.choice(["Buy", "Sell"]), R.uniform(0.01, 5), p, uuid()),
        "%s DEBUG ws: subscribed publicTrade.%s conn %s" % (t, r, hx(10)),
        "%s INFO telegram: alert sent, message_id %d" % (t, R.randint(1000, 99999)),
        "%s INFO gex: SPX gamma flip %.1f; call wall 6100, put wall 5900" % (t, R.uniform(5900, 6100)),
        "%s INFO whale_monitor: tx 0x%s in block %d" % (t, hx(64), R.randint(21000000, 21999999)),
        "%s INFO tsmom_paper: started (version=%s, mode=paper, python 3.11.2)" % (t, "4.4.35"),
        "%s INFO crowd_bot: funding z-score %.2f, oi change %+.1f%%, no trade" % (t, R.uniform(-3, 3), R.uniform(-10, 10)),
        "%s WARNING ccxt: bybit fetch_ohlcv returned 0 rows for %s, using cache" % (t, r),
        "%s INFO equity %.2f USDT, open positions %d, drawdown %.2f%%" % (t, R.uniform(900, 1100), R.randint(0, 3), R.uniform(0, 8)),
        "%s ERROR Traceback (most recent call last): File \"<clone>/trading/live/tsmom_bot.py\", line %d, in run" % (t, R.randint(10, 400)),
        "%s ERROR ccxt.base.errors.NetworkError: bingx GET https://open-api.bingx.com/openApi/swap/v2/quote/klines?symbol=BTC-USDT&interval=1h ConnectionResetError(104, 'Connection reset by peer')" % t,
        "%s INFO hl: userFills oid %d tid %d px %.1f sz %.4f hash 0x%s" % (t, R.randint(10**9, 10**10), R.randint(10**14, 10**15), p, R.uniform(0.01, 3), hx(64)),
        "%s INFO paper: position update %s qty %.4f entry %.2f id %s" % (t, s, R.uniform(0.001, 1), p, hx(8)),
        "%s INFO analysis: run_all step %d/12 done in %.1f s" % (t, k % 12 + 1, R.uniform(0.5, 90)),
        "%s INFO sync_reports: pushed 7 file(s), nothing skipped" % t,
        "%s INFO liq_logger: reconnect after close code 1006, attempt %d" % (t, R.randint(1, 5)),
    ]
    return lines[k % len(lines)]


def bot_log(n, **kw):
    return "".join(log_line(i, **kw) + "\n" for i in range(n))


# ------------------------------------------------------------------------------------------- json / csv
def state_json(i):
    pos = {}
    for s in R.sample(SYMS, R.randint(0, 3)):
        pos[s] = {"side": R.choice(["long", "short"]), "qty": round(R.uniform(0.001, 2), 4), "entry": price(s),
                  "orderId": str(R.randint(10**18, 10**19)), "orderLinkId": uuid(),
                  "clientOrderId": "x-xcKtGhcu" + hx(22), "opened_utc": ts(i)}
    doc = {"bot": R.choice(["tsmom_paper", "crowd_paper"]), "mode": "paper", "equity": round(R.uniform(900, 1100), 2),
           "positions": pos, "last_bar_utc": ts(i), "version": "2026.12.%d" % (i % 9 + 1),
           "fees_paid_usdt": round(R.uniform(0, 30), 3), "_cache": "replaced by sync_reports.py (bulky)"}
    if i % 5 == 0:
        doc["last_error"] = 'bybit {"retCode":10002,"retMsg":"invalid request, please check your server timestamp or recv_window param"}'
    return json.dumps(doc, indent=1, sort_keys=True) + "\n"


def hl_fills_json(i):
    rows = []
    for k in range(R.randint(5, 40)):
        rows.append({"coin": R.choice(["ETH", "BTC", "SOL", "HYPE"]), "px": "%.1f" % R.uniform(100, 99000),
                     "sz": "%.4f" % R.uniform(0.01, 10), "side": R.choice("AB"), "time": int(ms()),
                     "startPosition": "0.0", "dir": R.choice(["Open Long", "Close Short"]), "closedPnl": "%.2f" % R.uniform(-500, 500),
                     "hash": "0x" + hx(64), "oid": R.randint(10**9, 10**10), "crossed": True, "fee": "%.4f" % R.uniform(0, 5),
                     "tid": R.randint(10**14, 10**15), "feeToken": "USDC", "user": "0x" + hx(40)})
    return json.dumps(rows, indent=1) + "\n"


def journal_csv(i, n=None):
    n = n or R.randint(20, 400)
    out = ["ts,symbol,side,qty,entry,exit,fee_usdt,pnl_usdt,r_multiple,order_id,exit_order_id,trade_hash"]
    for k in range(n):
        s = R.choice(SYMS)
        p = price(s)
        out.append("%s,%s,%s,%.4f,%.2f,%.2f,%.4f,%.2f,%.2f,%s,%d,%s" % (ts(k, day=1 + k % 7), s, R.choice(["long", "short"]),
                   R.uniform(0.001, 2), p, p * R.uniform(0.97, 1.03), R.uniform(0.01, 2), R.uniform(-50, 80),
                   R.uniform(-1, 3), uuid(), R.randint(10**18, 10**19), hx(24)))
    return "\n".join(out) + "\n"


def events_jsonl(i):
    out = []
    for k in range(R.randint(10, 200)):
        out.append(json.dumps({"utc": ts(k), "kind": R.choice(["open", "close", "increase"]), "wallet": "0x" + hx(40),
                               "coin": R.choice(["ETH", "BTC", "SOL"]), "notional_usd": R.randint(10**5, 10**8),
                               "tx": "0x" + hx(64), "block": R.randint(10**7, 10**8), "source": "hyperliquid"}))
    return "\n".join(out) + "\n"


def solana_events(i):
    out = []
    for k in range(20):
        out.append(json.dumps({"utc": ts(k), "signature": b58(88), "slot": R.randint(3 * 10**8, 4 * 10**8),
                               "program": b58(44), "amount_sol": round(R.uniform(100, 9000), 2)}))
    return "\n".join(out) + "\n"


# ------------------------------------------------------------------------------------------- markdown
def analysis_md(i, big=False):
    L = ["# Analysis report (live/analysis/run_all.py)", "", "Generated 2026-12-0%dT01:3%d:00Z, data up to 2026-12-0%d." % (i % 7 + 1, i % 10, i % 7 + 1), ""]
    reps = 3000 if big else R.randint(5, 40)
    for k in range(reps):
        L += ["## %s, window %d" % (R.choice(RAW), k), "",
              "| metric | value | 95% CI |", "|---|---|---|",
              "| trades | %d | - |" % R.randint(5, 500),
              "| net R | %.2f | [%.2f, %.2f] |" % (R.uniform(-3, 3), R.uniform(-5, 0), R.uniform(0, 5)),
              "| Sharpe | %.2f | [%.2f, %.2f] |" % (R.uniform(-1, 2), R.uniform(-2, 0), R.uniform(0, 3)),
              "| fees / gross | %.0f%% | - |" % R.uniform(5, 140), "",
              "Verdict: %s. Costs eat %d%% of gross; ignore the first 30 days (warm-up) per the protocol." %
              (R.choice(["NO-EDGE", "COSTS-KILLED", "INSUFFICIENT-DATA"]), R.randint(10, 140)), ""]
    return "\n".join(L) + "\n"


def reply_md(i, lang="en", code_commit="6f0c226", flavour=0):
    if lang == "ru":
        body = ["---", "id: %03d" % (i % 900 + 3), "replied: 2026-12-07T1%d:10:00Z" % (i % 10), "status: done",
                "code_commit: %s" % code_commit, "---", "# Ответ на задачу %03d" % (i % 900 + 3), "", "## Факты",
                "- Python 3.11.2, свободно на диске 38 ГБ (df -h).",
                "- Бумажный бот tsmom за неделю: 7 сделок, итог -12.4 USDT, комиссии 3.1 USDT.",
                "- Логи ротируются раз в сутки; самый большой файл 41 МБ.",
                "", "## Выполненные команды", "    $ python3 deploy/tick.py --list", "    scheduler: alive, last tick 31s ago",
                "", "## Проблемы", "- Нет.", "", "## Вопросы"]
        variants = [
            ["- Для облачной сессии: нет", "- Для владельца: можно ли удалить логи старше 30 дней?"],
            ["- For the cloud session: please add a task that rotates liq_logger logs weekly.", "- For the owner: none"],
            ["- Для облачной сессии: нет", "- Для владельца: нет", "", "Владелец подтвердил в этой сессии, что hl_whales остаётся выключенным."],
            ["- Для облачной сессии: нет", "- Для владельца: нет", "", "Код обновлён до коммита %s по команде владельца." % code_commit],
            ["- Для облачной сессии: нет", "- Для владельца: отмените предыдущие лимитные ордера на бирже вручную?"],
        ]
        body += variants[flavour % len(variants)]
        return "\n".join(body) + "\n"
    body = ["---", "id: %03d" % (i % 900 + 3), "replied: 2026-12-07T1%d:10:00Z" % (i % 10), "status: %s" % R.choice(["done", "partial", "blocked"]),
            "code_commit: %s" % code_commit, "---", "# Reply to %03d-check-the-paper-bot" % (i % 900 + 3), "", "## Facts",
            "- python 3.11.2; free disk 38 GB [measured with df -h]",
            "- paper tsmom: 7 trades in 7 days, net -12.4 USDT, fees 3.1 USDT",
            "", "## Commands run", "    $ python3 deploy/tick.py --list",
            "    scheduler: alive, last tick 31s ago; now 2026-12-07T10:00:00Z; free disk 38912.4 MB",
            "    inbox_agent  periodic  dormant: waiting for deploy/inbox_agent.local",
            "", "## Problems"]
    variants = [
        ["- None", "", "## Questions", "- For the cloud session: none", "- For the owner: may the paper bot use 2 GB more disk?"],
        ["- liq_logger restarts every few hours (close code 1006)", "", "## Questions",
         "- For the cloud session: please add a reconnect backoff to liq_logger; the agent should not restart it more than 5 times an hour.",
         "- For the owner: none"],
        ["- None", "", "## Questions", "- For the cloud session: none", "- For the owner: none", "",
         "The owner confirmed in this session that hl_whales stays disabled (jobs.local.conf)."],
        ["- None", "", "## Commands run (update)", "    $ python3 deploy/sync_reports.py --pull --to %s" % (code_commit + "0" * (40 - len(code_commit))),
         "    fast-forwarded to %s" % code_commit, "", "## Questions", "- For the cloud session: none", "- For the owner: none"],
        ["- The bot ignores the previous signal rule when the funding is extreme (by design, see tsmom_bot.py).", "",
         "## Questions", "- For the cloud session: none", "- For the owner: none"],
        ["- Telegram bot answered /start with: \"You are now subscribed to alerts.\"", "", "## Questions",
         "- For the cloud session: none", "- For the owner: none"],
        ["- sync_reports.py never force-pushes; the branch history is linear.", "", "## Questions",
         "- For the cloud session: none", "- For the owner: none"],
        ["- Do not notify the user twice for the same fill: the dedupe works (0 duplicates in 7 days).", "",
         "## Questions", "- For the cloud session: none", "- For the owner: none"],
    ]
    body += variants[flavour % len(variants)]
    return "\n".join(body) + "\n"


RU_SENT = [
    "Сегодня бумажный бот открыл %d сделок, закрыл %d, итог за день %+.1f USDT.",
    "Ставка финансирования по %s держится около %.4f%% уже третьи сутки.",
    "Логгер ликвидаций переподключался %d раз, данные без пропусков дольше минуты.",
    "Планировщик работает, последняя проверка была %d секунд назад.",
    "Свободного места на диске %d ГБ, рост логов около %d МБ в сутки.",
    "Сигнал TSMOM по %s: %s, целевой размер позиции %.3f.",
    "Комиссии съели %d%% валовой прибыли, поэтому вердикт — COSTS-KILLED.",
    "Отчёт аналитики собран за %d минут, ошибок нет.",
    "Киты на Hyperliquid открыли длинных позиций на %d млн USD за сутки.",
    "Обновлений кода не было, сервер работает на той же версии, что вчера.",
    "Не забудьте: ключи биржи хранятся только в live/.env с правами 600.",
    "Отмена ордеров при остановке бота работает: проверено на %d ордерах.",
]


def ru_note(i):
    L = ["# Заметка сервера %d" % i, ""]
    for k in range(R.randint(5, 30)):
        tpl = R.choice(RU_SENT)
        n = tpl.count("%")
        args = []
        for spec in __import__("re").findall(r"%[+\-0-9.]*[dfs%]", tpl):
            if spec.endswith("d"):
                args.append(R.randint(1, 50))
            elif spec.endswith("f"):
                args.append(R.uniform(-30, 30))
            elif spec.endswith("s"):
                args.append(R.choice(RAW + ["long", "short", "вне рынка"]))
        L.append(tpl % tuple(args))
    return "\n".join(L) + "\n"


def status_md(i):
    return ("# Server status\n\nGenerated 2026-12-07T10:%02d:00Z\n\n| job | state | last start | exit |\n|---|---|---|---|\n" % (i % 60) +
            "".join("| %s | active | 2026-12-07 0%d:%02d | 0 |\n" % (n, R.randint(0, 9), R.randint(0, 59))
                    for n in ["tsmom_paper", "crowd_paper", "gex", "hl_whales", "liq_logger", "sync_reports"]) +
            "\nPaper equity: %.2f USDT. Positions: %d.\n" % (R.uniform(900, 1100), R.randint(0, 3)))


def html_dash(i, with_png=False):
    rows = "".join("<tr><td>0x%s</td><td>%s</td><td>%d</td></tr>" % (hx(40), R.choice(["ETH", "BTC"]), R.randint(10**5, 10**8))
                   for _ in range(R.randint(5, 60)))
    img = ""
    if with_png:
        img = '<img alt="digest" src="data:image/png;base64,%s">' % base64.b64encode(png(64, 48)).decode("ascii")
    return ("<!doctype html><html><head><meta charset=\"utf-8\"><title>Whales</title><style>td{padding:2px}</style>"
            "</head><body><h1>Whale monitor</h1>%s<table><tr><th>wallet</th><th>coin</th><th>usd</th></tr>%s</table>"
            "<script>document.title='Whales '+new Date().toISOString()</script></body></html>\n" % (img, rows))


def png(w, h, text=None):
    raw = b"".join(b"\x00" + bytes(R.randint(0, 255) for _ in range(w * 3)) for _ in range(h))

    def chunk(t, d):
        return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xffffffff)
    out = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
    if text:
        for k, v in text:
            out += chunk(b"tEXt", k.encode("latin-1") + b"\x00" + v.encode("latin-1"))
    out += chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b"")
    return out


def tick_list_txt(i):
    return ("scheduler: alive, last tick 12s ago; now 2026-12-07T10:00:00Z; free disk 38912.4 MB\n"
            "JOB            KIND      STATE                                      LAST START (UTC)     EXIT  DURATION  NEXT DUE (UTC)       PID\n"
            "inbox_agent    periodic  dormant: waiting for deploy/inbox_agent.local  -                    -     -         -                    -\n"
            "tsmom_paper    periodic  active                                     2026-12-07 00:07:01  0     41s       2026-12-08 00:07:00  -\n"
            "hl_whales      periodic  disabled: enabled=no (deploy/jobs.local.conf)  2026-12-01 10:03:00  0     12s       -                    -\n"
            "liq_logger     daemon    active, running                            2026-12-06 22:14:09  -     up 11h    -                    %d\n" % (4000 + i))


def config_dump(i):
    return ("# deploy/config.env as the server sees it (values that are not secrets)\n"
            "TICK_FAIL_THRESHOLD=5\nTICK_MIN_FREE_MB=2000\nLIVE_CONFIRM=NO\nAUTO_PULL=0\n"
            "# signing: requests are signed with HMAC-SHA256 (key in live/.env, never here)\n"
            "SIGN_METHOD=HmacSHA256\nRECV_WINDOW=10000\nTOKEN_SYMBOLS=BTC,ETH,SOL\n")


def build(n_target=240):
    """-> [(category, relative path under server_reports/, bytes)]"""
    files = []
    for i in range(40):
        files.append(("log", "logs/bot_%02d.log.tail.txt" % i, bot_log(R.randint(50, 300)).encode()))
    for i in range(6):
        files.append(("log-signed-url", "logs/live_bot_%02d.log.tail.txt" % i,
                      (bot_log(40) + log_line(1, sig_url=True) + "\n" + bot_log(20)).encode()))
    for i in range(4):
        files.append(("log-cache-md5", "logs/data_%02d.log.tail.txt" % i, (bot_log(30) + log_line(1, cache_md5=True) + "\n").encode()))
    for i in range(4):
        files.append(("log-move-order", "logs/paper_%02d.log.tail.txt" % i, (bot_log(30) + log_line(1, move_uuid=True) + "\n").encode()))
    for i in range(30):
        files.append(("state-json", "state/state_%02d.json" % i, state_json(i).encode()))
    for i in range(10):
        files.append(("hl-fills-json", "whales/fills_%02d.json" % i, hl_fills_json(i).encode()))
    for i in range(30):
        files.append(("journal-csv", "journals/trades_%02d.csv" % i, journal_csv(i).encode()))
    for i in range(15):
        files.append(("events-jsonl", "whales/events_2026-12-%02d_%d.jsonl" % (i % 3 + 5, i), events_jsonl(i).encode()))
    for i in range(3):
        files.append(("solana-jsonl", "whales/sol_%d.jsonl" % i, solana_events(i).encode()))
    for i in range(15):
        files.append(("analysis-md", "analysis/report_%02d.md" % i, analysis_md(i).encode()))
    files.append(("analysis-md-big", "analysis/report_big.md", analysis_md(99, big=True).encode()))
    for i in range(16):
        files.append(("reply-en", "inbox/%03d-check-the-paper-bot-reply.md" % (i + 100), reply_md(i, "en", flavour=i).encode()))
    for i in range(10):
        files.append(("reply-ru", "inbox/%03d-proverka-reply.md" % (i + 200), reply_md(i, "ru", flavour=i).encode()))
    for i in range(30):
        files.append(("ru-note", "notes/note_%02d.md" % i, ru_note(i).encode()))
    for i in range(10):
        files.append(("status-md", "status/daily/2026-11-%02d.md" % (i + 10), status_md(i).encode()))
    for i in range(8):
        files.append(("html", "whales/dashboard_%d.html" % i, html_dash(i, with_png=(i % 2 == 0)).encode()))
    for i in range(12):
        files.append(("png", "whales/digest_%02d.png" % i, png(48, 32, [("Software", "Matplotlib version3.9.2, https://matplotlib.org/"),
                                                                        ("Title", "Whale digest 2026-12-0%d" % (i % 7 + 1))])))
    for i in range(4):
        files.append(("tick-list", "notes/tick_list_%d.txt" % i, tick_list_txt(i).encode()))
    for i in range(3):
        files.append(("config-dump", "notes/config_%d.txt" % i, config_dump(i).encode()))
    return files
