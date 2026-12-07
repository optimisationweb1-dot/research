# Scenario 4: the 238 benign corpus files that the server's own scan lets through, published by the REAL sync
# (as free-form outbox reports), then read by the cloud tool: which flags does a benign branch get?
import json, os, sys, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from lib import T, codes, flags_text, show, jrun, tool, KEY_DIR
res = json.load(open(os.path.join(KEY_DIR, "out", "fp_results.json")))
NOW = "2026-12-07T10:20:00Z"
sb = T.Sandbox()
sb.basic_state()
n = 0
for r in res:
    if r["server_rc"] != 0:
        continue
    with open(os.path.join(KEY_DIR, "corpus", "server_reports", r["rel"]), "rb") as f:
        sb.write("outbox/corpus/" + r["rel"].replace("inbox/", "inbox_copies/"), f.read())
    n += 1
print("files put into the outbox:", n)
rc, out = sb.sync(now=NOW, expect=None)
print("sync rc", rc, out[-400:])
t0 = time.time()
r = sb.tool("digest", "--fetch", now=NOW)
print("digest seconds %.1f" % (time.time() - t0))
show("digest of the benign corpus branch", r)
rc, doc = jrun(sb, "status", "--peek", now=NOW)
print("flags:", len(doc["flags"]))
print(flags_text(doc))
json.dump(doc["flags"], open(os.path.join(KEY_DIR, "out", "scen4_flags.json"), "w"), indent=1, ensure_ascii=False)
