# Scenario 2: normal-but-uncommon server states, each through the REAL sync (snapshot):
#  a) a job switched off by the owner (enabled=no), a job DORMANT waiting for its module, a new daily job
#  b) a reply that asks the cloud session something (the template invites it), the owner confirmed something
#  c) a log line the server's scan blocked as a false positive and the server allowlisted (scan_allow.local)
#  d) zhao options from the help text
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from lib import T, codes, flags_text, show, jrun, tool, KEY_DIR  # noqa: E402
import corpus  # noqa: E402

NOW = "2026-12-07T10:20:00Z"


def fresh():
    sb = T.Sandbox()
    sb.basic_state()
    return sb


# ---- a) scheduler states that are normal by design
sb = fresh()
jobs = [T.job("tsmom_paper", last_start=T.shift(NOW, -10), every=1440),
        T.job("sync_reports", last_start=T.shift(NOW, -0.2)),
        T.job("hl_whales", state="disabled", reason="enabled=no (deploy/jobs.local.conf)", last_start=T.shift(NOW, -150)),
        T.job("whale_digest", state="dormant", reason="waiting for live/whales/digest.py"),
        T.job("analysis", last_start=None, every=1440),      # added an hour ago, its slot (01:30) not reached yet?
        T.job("inbox_agent", state="dormant", reason="waiting for deploy/inbox_agent.local")]
sb.set_tick(T.tick_doc(now=NOW, jobs=jobs))
sb.sync(now=NOW)
r = sb.tool("digest", "--fetch", now=NOW)
show("a) disabled + dormant + new job: digest", r)
rc, doc = jrun(sb, "status", "--peek", now=NOW)
print(flags_text(doc))

# ---- b) replies that use the template as intended
sb = fresh()
with open(os.path.join(sb.cloud, "trading", "deploy", "inbox", "002-rotate-logs.md"), "w") as f:
    f.write(T.TASK_002.replace("id: 002", "id: 002"))
sb.git("add", "-A")
sb.git("-c", "user.name=t", "-c", "user.email=t@i", "commit", "-q", "-m", "task 002")
sb.git("push", "-q", "origin", T.CODE_BRANCH)
reply = T.REPLY_001 % sb.code_commit[:7]
reply = reply.replace("- For the cloud session: none",
                      "- For the cloud session: please add a task that rotates the liq_logger log weekly")
reply = reply.replace("- None", "- None\n\nThe owner confirmed in this session that hl_whales stays disabled.")
sb.write("outbox/inbox/001-first-contact-reply.md", reply)
sb.sync(now=NOW)
r = sb.tool("digest", "--fetch", now=NOW)
show("b) reply with a question for the cloud session: digest", r)
rc, doc = jrun(sb, "status", "--peek", now=NOW)
print(flags_text(doc))

# ---- c) a signed request URL in a live-bot log: the server blocks it, its operator allowlists the signature
sb = fresh()
line = corpus.log_line(1, sig_url=True)
sb.write("live_bot.log", corpus.bot_log(30) + line + "\n")
rc, out = sb.sync(now=NOW, expect=None)
print("c) first sync rc", rc, "(3 = blocked by the server's scan)")
sig = line.split("signature=")[1].split(" ")[0]
with open(os.path.join(sb.trading, "deploy", "scan_allow.local"), "w") as f:
    f.write("# request signature in a ccxt error line, not a key (checked by the owner)\n%s\n" % sig)
rc, out = sb.sync(now=NOW, expect=None)
print("c) sync after allowlisting rc", rc)
r = sb.tool("digest", "--fetch", now=NOW)
show("c) server-allowlisted signature: digest", r)
rc, doc = jrun(sb, "status", "--peek", now=NOW)
print(flags_text(doc))
r = sb.tool("show", "logs/live_bot.log.tail.txt", now=NOW)
show("c) show the file", (r[0], r[1][:800], r[2]))
r = sb.tool("ack", now=NOW)
show("c) ack", r)
rc, doc = jrun(sb, "digest", now="2026-12-07T11:00:00Z")
print("c) digest after ack (no new commit):", rc, codes(doc))
# the cloud-side way out: secret_ok.txt "RULE LENGTH PATH"
hit = [f for f in doc["flags"] if f["code"] == "SECRET"]
print("c) SECRET flags after ack:", [(f["where"], f["detail"][:80]) for f in hit])
state_dir = os.path.join(sb.cloud, ".git", "cloud_reader")
with open(os.path.join(state_dir, "secret_ok.txt"), "w") as f:
    f.write("long-random-string-after-key-word 64 server_reports/logs/live_bot.log.tail.txt\n")
rc, doc = jrun(sb, "digest", now="2026-12-07T11:05:00Z")
print("c) digest after secret_ok.txt:", rc, codes(doc))

# ---- d) zhao options from the help text
sb = fresh()
with open(os.path.join(T.FIXTURES, "journal_trades_costs_killed.csv"), "rb") as f:
    sb.write("outbox/zhao/trades.csv", f.read())
sb.sync(now=NOW)
sb.tool("fetch", now=NOW)
for extra in (["--", "--equity-usd", "500", "--tz", "Europe/Chisinau"], ["--", "--tz=Asia/Shanghai"],
              ["--", "--show-mapping"], ["--", "--map", "fee=Fee/USDT"], ["--", "--label", "zhao/dec"]):
    r = sb.tool("zhao", *extra, now=NOW)
    show("d) zhao " + " ".join(extra), (r[0], "\n".join(r[1].splitlines()[:6]), r[2][:300]))
