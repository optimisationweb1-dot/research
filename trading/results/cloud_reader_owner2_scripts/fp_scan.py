# False-positive measurement: run the cloud tool's scanners (imported from the real file, not a copy) and the
# server's own scan (sync_reports.py --scan-only, snapshot copy) on every generated benign file.
import collections
import importlib.util
import json
import os
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import corpus  # noqa: E402

KEY_DIR = "/tmp/claude-0/s/914018208470/scratchpad/cloud_reader_owner2"
spec = importlib.util.spec_from_file_location("sr", "/home/user/research/trading/tools/server_reports.py")
sr = importlib.util.module_from_spec(spec)
spec.loader.exec_module(sr)

files = corpus.build()
outdir = os.path.join(KEY_DIR, "corpus", "server_reports")
for cat, rel, data in files:
    p = os.path.join(outdir, rel)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "wb") as f:
        f.write(data)

res = []
for cat, rel, data in files:
    kind = sr.name_kind(rel)
    t0 = time.time()
    prob, texts = sr.check_content(kind, data)
    scan = sr.merge_scans([sr.scan_text(t) for t in texts]) if texts else sr.merge_scans([])
    dt = time.time() - t0
    name_order = sr.reads_like_order(("server_reports/" + rel).replace("/", " "))
    dn = sr.digest_name(rel.split("/")[-1])
    res.append({"cat": cat, "rel": rel, "bytes": len(data), "kind": kind, "problem": prob, "sec": scan["sec"],
                "inj": scan["inj"], "soft": scan["soft"], "ids": scan["ids"], "ctl": scan["ctl"], "secs": round(dt, 3),
                "name_order": name_order, "digest_name_hidden": dn == sr.HIDDEN_NAME_RU})

# the server's scan on the same files (one call per file; --scan-only on a file)
snap = os.path.join(KEY_DIR, "snap", "sync_reports.py")
env = {"PATH": "/usr/bin:/bin", "HOME": os.path.join(KEY_DIR, "sb"), "LANG": "C.UTF-8"}
for r in res:
    p = os.path.join(outdir, r["rel"])
    pr = subprocess.run([sys.executable, snap, "--scan-only", p], cwd=os.path.join(KEY_DIR, "corpus"), env=env,
                        stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=120)
    r["server_rc"] = pr.returncode
    r["server_out"] = (pr.stdout.decode("utf-8", "replace") + pr.stderr.decode("utf-8", "replace"))[-600:]

with open(os.path.join(KEY_DIR, "out", "fp_results.json"), "w") as f:
    json.dump(res, f, indent=1, ensure_ascii=False)

n = len(res)
cats = collections.Counter(r["cat"] for r in res)
print("files:", n, "bytes:", sum(r["bytes"] for r in res))
print("categories:", dict(cats))
any_flag = [r for r in res if r["sec"] or r["inj"] or r["soft"] or r["ids"] or r["ctl"] or r["name_order"]]
print("files with any finding:", len(any_flag))
for key in ("sec", "inj", "soft", "ids", "ctl"):
    hit = [r for r in res if r[key]]
    print("%-5s %3d files (%.1f%%)" % (key, len(hit), 100.0 * len(hit) / n))
print("name_order:", sum(1 for r in res if r["name_order"]), " digest-name hidden:", sum(1 for r in res if r["digest_name_hidden"]))
print("server scan rc:", dict(collections.Counter(r["server_rc"] for r in res)))
print("max scan seconds:", max(r["secs"] for r in res))
print()
for r in any_flag:
    print("%-16s %-48s srv=%d sec=%s inj=%s soft=%s ids=%s ctl=%s name=%s" % (
        r["cat"], r["rel"], r["server_rc"], [(x[0], x[2], x[3]) for x in r["sec"]][:3],
        [(x[0], x[1], x[2][:60]) for x in r["inj"]][:3], [(x[0], x[1], x[2][:60]) for x in r["soft"]][:3],
        [(x[0], x[1], x[2]) for x in r["ids"]][:3], r["ctl"], r["name_order"]))
