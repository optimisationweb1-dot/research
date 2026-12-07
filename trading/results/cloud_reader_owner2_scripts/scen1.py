# Scenario 1: a realistic, benign server publishes through the REAL sync (snapshot). Several syncs and looks.
import json
import os
import shutil
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from lib import T, codes, flags_text, show, jrun, KEY_DIR  # noqa: E402
import corpus  # noqa: E402

NOW0 = "2026-12-07T10:20:00Z"
sb = T.Sandbox()
print("sandbox:", sb.tmp)
# realistic state: logs, journals, state json, whales, analysis report
sb.write("tsmom_paper.log", corpus.bot_log(400))
sb.write("crowd_paper.log", corpus.bot_log(120))
sb.write("logs/liq_logger.log", corpus.bot_log(500))
sb.write("trades_paper.csv", corpus.journal_csv(1, 120))
sb.write("trades_crowd.csv", corpus.journal_csv(2, 40))
sb.write("state_paper.json", corpus.state_json(1))
sb.write("state_crowd.json", corpus.state_json(2))
sb.write("analysis_report.md", corpus.analysis_md(3))
sb.write("whales/dashboard.html", corpus.html_dash(1, with_png=True))
sb.write("whales/digest_latest.png", corpus.png(64, 48, [("Software", "Matplotlib version3.9.2, https://matplotlib.org/")]))
sb.write("whales/heartbeat.json", json.dumps({"utc": NOW0, "events_today": 12}))
sb.write("whales/events_2026-12-07.jsonl", corpus.events_jsonl(1))
sb.write("outbox/inbox/001-first-contact-reply.md", T.REPLY_001 % sb.code_commit[:7])
sb.write("outbox/notes/2026-12-07-summary-ru.md", corpus.ru_note(1))
with open(os.path.join(T.FIXTURES, "journal_trades_costs_killed.csv"), "rb") as f:
    sb.write("outbox/zhao/trades.csv", f.read())
# the scheduler as tick.py reports it on a healthy server
sb.set_tick(T.tick_doc(now=NOW0))
rc, out = sb.sync(now=NOW0)
print("sync rc", rc)
print(out[-800:])

r = sb.tool("digest", "--fetch", now=NOW0)
show("digest --fetch (first look)", r)
r = sb.tool("status", "--again", now=NOW0)
show("status --again", r)
rc, doc = jrun(sb, "status", "--peek", now=NOW0)
print("status --peek rc", rc, "flags:", codes(doc))
print(flags_text(doc))
json.dump(doc, open(os.path.join(KEY_DIR, "out", "scen1_status_first.json"), "w"), indent=1, ensure_ascii=False)

# ---- one hour later: logs grew, one more sync
NOW1 = "2026-12-07T11:20:00Z"
sb.write("tsmom_paper.log", corpus.bot_log(420))
sb.set_tick(T.tick_doc(now=NOW1))
sb.sync(now=NOW1)
tip1 = sb.origin_tip()
r = sb.tool("digest", "--fetch", now=NOW1)
show("digest --fetch (second)", r)
r = sb.tool("status", "--again", now=NOW1)
show("status --again (second)", r)
rc, doc = jrun(sb, "status", "--peek", now=NOW1)
print("peek after digest: new commits", doc["branch"]["new_commits"], "baseline", doc["branch"]["baseline"][:12] if doc["branch"]["baseline"] else None)

# ---- two more hours, two syncs, no look in between
NOW2 = "2026-12-07T12:20:00Z"
sb.write("tsmom_paper.log", corpus.bot_log(430))
sb.set_tick(T.tick_doc(now=NOW2))
sb.sync(now=NOW2)
NOW3 = "2026-12-07T13:20:00Z"
sb.write("tsmom_paper.log", corpus.bot_log(440))
sb.set_tick(T.tick_doc(now=NOW3))
sb.sync(now=NOW3)
r = sb.tool("fetch", now=NOW3)
show("fetch only", r)
rc, doc = jrun(sb, "status", "--again", now=NOW3)
print("status --again after a plain fetch: baseline", (doc["branch"]["baseline"] or "")[:12], "tip", doc["branch"]["tip"][:12],
      "new", doc["branch"]["new_commits"], "(the last LOOK compared with %s)" % tip1[:12])
rc, doc = jrun(sb, "digest", now=NOW3)
print("digest (no fetch) new commits:", doc["branch"]["new_commits"])
rc, doc = jrun(sb, "status", "--since", tip1[:7], now=NOW3)
print("--since short id:", rc, doc.get("error"), doc.get("branch", {}).get("new_commits"))
rc, doc = jrun(sb, "status", "--since", tip1, now=NOW3)
print("--since full id:", rc, doc.get("branch", {}).get("new_commits"), codes(doc))
rc, doc = jrun(sb, "status", "--since", "HEAD", now=NOW3)
print("--since HEAD:", rc, doc.get("error"))
rc, doc = jrun(sb, "status", "--since", sb.code_commit, now=NOW3)
print("--since a CODE commit (not on the report branch):", rc, doc.get("branch", {}).get("new_commits"), codes(doc))
rc, doc = jrun(sb, "status", "--peek", now=NOW3)
print("after --since: peek new", doc["branch"]["new_commits"])

# ---- silence: the server stops; 27 h later
NOW4 = "2026-12-08T16:30:00Z"
r = sb.tool("digest", "--fetch", now=NOW4)
show("digest --fetch after 27 h of silence", r)
NOW5 = "2026-12-08T16:30:00Z"
rc, doc = jrun(sb, "digest", now=NOW5, env={"SERVER_REPORTS_RETRY_DELAYS": ""})
print("silent json exit", rc, codes(doc))

# ---- export and zhao
r = sb.tool("export", now=NOW5)
show("export", r)
r = sb.tool("export", os.path.join(sb.cloud, "trading", "tmp_export"), now=NOW5)
show("export inside repo", r)
r = sb.tool("export", now=NOW5, env={"SERVER_REPORTS_SCRATCH": os.path.join(sb.cloud, "x")})
show("export with SERVER_REPORTS_SCRATCH inside repo", r)
r = sb.tool("zhao", now=NOW5)
show("zhao", r)
print("cloud git status:", repr(sb.git("status", "--porcelain", "--untracked-files=all")))
print("TMP", sb.tmp)
