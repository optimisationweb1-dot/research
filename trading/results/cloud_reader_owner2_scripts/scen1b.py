import os, sys, json
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from lib import T, codes, flags_text, show, jrun, attach, KEY_DIR, tool
sb = attach(sys.argv[1])
NOW5 = "2026-12-08T16:30:00Z"
rc, doc = jrun(sb, "status", "--since", sb.code_commit, now=NOW5)
print("--since CODE commit:", rc, [(f["code"], f["where"], f["detail"][:120]) for f in doc["flags"]])
r = sb.tool("export", now=NOW5)
show("export", r)
print(sorted(os.listdir(sb.scratch)))
r = sb.tool("export", os.path.join(sb.cloud, "trading", "tmp_export"), now=NOW5)
show("export inside repo", r)
r = tool(sb, "export", now=NOW5, env={"SERVER_REPORTS_SCRATCH": os.path.join(sb.cloud, "x")})
show("export with SERVER_REPORTS_SCRATCH inside repo", r)
r = sb.tool("export", os.path.join(sb.cloud, ".git", "exp"), now=NOW5)
show("export into .git", r)
r = sb.tool("zhao", now=NOW5)
show("zhao", r)
r = sb.tool("zhao", "--", "--equity-usd", "500", now=NOW5)
show("zhao -- --equity-usd 500", r)
r = sb.tool("zhao", "--", "--tz", "Europe/Chisinau", now=NOW5)
show("zhao -- --tz Europe/Chisinau", r)
r = sb.tool("zhao", "--", "--help", now=NOW5)
show("zhao -- --help", (r[0], r[1][:600], r[2][:300]))
print("cloud git status:", repr(sb.git("status", "--porcelain", "--untracked-files=all")))
for d, _, names in os.walk(sb.scratch):
    for n in names:
        p = os.path.join(d, n)
        print(oct(os.stat(p).st_mode & 0o777), os.path.relpath(p, sb.scratch))
