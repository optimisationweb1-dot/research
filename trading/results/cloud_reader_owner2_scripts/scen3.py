# Scenario 3: a few weeks of normal use - 12 tasks, all answered over time; the newest reply arrives today.
# Also: plain `status` after a digest (the digest's own advice), and a cloud session on another branch.
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from lib import T, codes, flags_text, show, jrun, tool  # noqa: E402

NOW = "2026-12-20T10:20:00Z"
sb = T.Sandbox()
sb.basic_state()
inbox = os.path.join(sb.server, "trading", "deploy", "inbox")
for n in range(2, 13):
    task = T.TASK_001.replace("id: 001", "id: %03d" % n).replace("priority: high", "priority: normal")
    if n in (4, 7):
        task = task.replace("needs_owner: no", "needs_owner: yes")
    with open(os.path.join(inbox, "%03d-task-number-%d.md" % (n, n)), "w") as f:
        f.write(task)
sb.commit_all("tasks 002-012", cwd=sb.server)
sb.code_commit = sb.git("rev-parse", "HEAD", cwd=sb.server)
sb.git("push", "-q", "origin", T.CODE_BRANCH, cwd=sb.server)
sb.git("pull", "-q", "--ff-only", "origin", T.CODE_BRANCH)
# replies to 001..011 arrived on earlier days; each has one question for the owner (the template invites it)
for n in range(1, 12):
    rep = (T.REPLY_001 % sb.code_commit[:7]).replace("id: 001", "id: %03d" % n)
    if n in (3, 5):
        rep = rep.replace("status: done", "status: partial")
    name = "001-first-contact-reply.md" if n == 1 else "%03d-task-number-%d-reply.md" % (n, n)
    sb.write("outbox/inbox/" + name, rep)
sb.set_tick(T.tick_doc(now="2026-12-19T10:20:00Z"))
sb.sync(now="2026-12-19T10:20:00Z")
r = sb.tool("digest", "--fetch", now="2026-12-19T10:20:00Z")
print("day 1 digest rc", r[0], "lines", len(r[1].splitlines()))
# today: the reply to the newest task 012 (blocked, with a question for the owner)
rep = (T.REPLY_001 % sb.code_commit[:7]).replace("id: 001", "id: 012").replace("status: done", "status: blocked")
sb.write("outbox/inbox/012-task-number-12-reply.md", rep)
sb.set_tick(T.tick_doc(now=NOW))
sb.sync(now=NOW)
r = sb.tool("digest", "--fetch", now=NOW)
show("digest on the day the reply to 012 arrives", r)
print("mentions 012 in 'ЧТО СООБЩИЛ СЕРВЕР':", "задача 012" in r[1].split("ЧТО СЛОМАНО")[0])
# the digest says: details with `status`
r = sb.tool("status", now=NOW)
print("plain status after the digest:", [l for l in r[1].splitlines() if "since the last look" in l or "NEW COMMITS" in l or "012" in l])
r = sb.tool("status", "--again", now=NOW)
print("status --again:", [l for l in r[1].splitlines() if "since the last look" in l or "NEW COMMITS" in l or "012" in l])

# ---- a cloud session on another branch (made before tasks 002-012 were written)
first = sb.git("rev-list", "--max-parents=0", "HEAD")
sb.git("checkout", "-q", "-b", "claude/other-session", first)
rc, doc = jrun(sb, "digest", "--peek", now=NOW)
print("other branch: rc", rc, codes(doc))
print(flags_text(doc)[:1500])
r = sb.tool("digest", now=NOW)
show("other branch: digest (moves the mark, keeps INTEGRITY alerts)", r)
sb.git("checkout", "-q", T.CODE_BRANCH)
rc, doc = jrun(sb, "digest", now="2026-12-20T11:20:00Z")
print("back on the code branch, next hour: rc", rc, codes(doc), "(kept until ack)")
