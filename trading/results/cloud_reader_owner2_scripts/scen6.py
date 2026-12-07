# shallow cloud clone (depth 1) while the server runs a commit one behind HEAD
import os, sys, subprocess
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from lib import T, codes, flags_text, show, jrun, tool
NOW = "2026-12-07T10:20:00Z"
sb = T.Sandbox(); sb.basic_state()
sb.sync(now=NOW)
# the cloud session pushes one more commit (a new task); the server has not updated yet
p = os.path.join(sb.cloud, "trading", "deploy", "inbox", "002-rotate-logs.md")
open(p, "w").write(T.TASK_002)
sb.git("add", "-A"); sb.git("-c", "user.name=t", "-c", "user.email=t@i", "commit", "-q", "-m", "task 002"); sb.git("push", "-q", "origin", T.CODE_BRANCH)
shallow = os.path.join(sb.tmp, "shallow")
sb.git("clone", "-q", "--depth", "1", "--branch", T.CODE_BRANCH, "file://" + sb.origin, shallow, cwd=sb.tmp)
sb.cloud = shallow
r = sb.tool("digest", "--fetch", now=NOW)
show("shallow clone digest", r)
rc, doc = jrun(sb, "status", "--peek", now=NOW)
print(flags_text(doc))
