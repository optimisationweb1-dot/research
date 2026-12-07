# zhao exit code when the audit fails AND an unrelated report has a flag; export/show exit codes
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from lib import T, codes, flags_text, show, jrun, tool
NOW = "2026-12-07T10:20:00Z"
sb = T.Sandbox(); sb.basic_state()
sb.write("outbox/zhao/trades.csv", "this,is,not\na,journal,file\n")
sb.write("outbox/notes/bot-chat.md", "Telegram bot answered /start with: \"You are now subscribed to alerts.\"\n")
sb.sync(now=NOW)
sb.tool("fetch", now=NOW)
r = sb.tool("zhao", now=NOW); show("zhao: broken journal + unrelated INJECTION elsewhere", (r[0], "\n".join(r[1].splitlines()[:8]), r[2][:200]))
r = sb.tool("export", now=NOW); show("export", (r[0], "\n".join(r[1].splitlines()[:3]), ""))
r = sb.tool("show", "status/latest.md", "--max-lines", "3", now=NOW); show("show a clean file", (r[0], "\n".join(r[1].splitlines()[:3]), ""))
r = sb.tool("show", now=NOW); show("show (list)", (r[0], "\n".join(r[1].splitlines()[:3]), ""))
