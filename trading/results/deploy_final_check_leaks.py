#!/usr/bin/env python3
"""Final check, part 5: leak check of a rehearsal.

    python3 deploy_final_check_leaks.py SECRETS_JSON BARE_REPO BRANCH --needle WORD ... -- PATH ...

SECRETS_JSON: {"NAME": "fake value", ...} (the planted fake keys). Every commit of BRANCH in BARE_REPO (every
blob of every tree, gzip members unpacked, commit messages and identities) and every file under the PATHs is
searched for each fake value as is, lower case, base64 (all three alignments), hex, URL-encoded and reversed,
for IPv4/IPv6 addresses and for each --needle (user name, clone path ...). Only counts and file names are
printed, never a value.
"""
import base64
import gzip
import ipaddress
import json
import os
import re
import subprocess
import sys
from urllib.parse import quote

args = sys.argv[1:]
cut = args.index("--") if "--" in args else len(args)
head, paths = args[:cut], args[cut + 1:]
secrets_file, repo, branch = head[0], head[1], head[2]
needles = [head[i + 1] for i, a in enumerate(head) if a == "--needle"]
SECRETS = json.load(open(secrets_file))

FORMS = []
for name, v in SECRETS.items():
    v = str(v)
    b = v.encode()
    forms = {"raw": v, "lower": v.lower(), "hex": b.hex(), "url": quote(v, safe=""), "reversed": v[::-1]}
    for pad in range(3):              # base64 of the value at each alignment inside a longer text
        enc = base64.b64encode(b"x" * pad + b).decode()
        forms["base64/%d" % pad] = enc[4 if pad else 0:-4]      # only the characters that the value alone decides
    for kind, f in forms.items():
        if len(f) >= 8:
            FORMS.append((name, kind, f.lower()))

IPV4 = re.compile(r"(?<![\d.])(?:(?:25[0-5]|2[0-4]\d|1?\d?\d)\.){3}(?:25[0-5]|2[0-4]\d|1?\d?\d)(?![\d.])")
IPV6 = re.compile(r"(?<![0-9A-Fa-f:])(?:[0-9A-Fa-f]{1,4}:){2,7}[0-9A-Fa-f]{1,4}(?![0-9A-Fa-f:])")
KEEP = {"127.0.0.1", "0.0.0.0"}
hits = {}


def scan(label, data):
    if isinstance(data, bytes):
        if data[:2] == b"\x1f\x8b":
            try:
                data = gzip.decompress(data)
            except Exception:
                pass
        text = data.decode("utf-8", "replace")
    else:
        text = data
    low = text.lower()
    for name, kind, f in FORMS:
        if f in low:
            hits.setdefault(label, set()).add("KEY %s as %s" % (name, kind))
    for m in IPV4.findall(text):
        if m not in KEEP:
            hits.setdefault(label, set()).add("IPv4")
    for m in IPV6.findall(text):
        try:
            ipaddress.IPv6Address(m)
            hits.setdefault(label, set()).add("IPv6")
        except ValueError:
            pass
    for n in needles:
        if n.lower() in low:
            hits.setdefault(label, set()).add("NEEDLE %s" % n)


def git(*a):
    return subprocess.run(["git", "-c", "safe.directory=*", "-C", repo] + list(a), stdout=subprocess.PIPE,
                          check=True).stdout


commits = git("rev-list", branch).decode().split()
seen = set()
for c in commits:
    scan("commit %s (message+identity)" % c[:10], git("cat-file", "commit", c))
    for line in git("ls-tree", "-r", c).decode("utf-8", "replace").splitlines():
        meta, path = line.split("\t", 1)
        sha = meta.split()[2]
        if sha in seen:
            continue
        seen.add(sha)
        scan("%s:%s" % (branch, path), git("cat-file", "-p", sha))
nfiles = 0
for p in paths:
    for root, dirs, files in (os.walk(p) if os.path.isdir(p) else [(os.path.dirname(p), [], [os.path.basename(p)])]):
        dirs[:] = [d for d in dirs if d not in (".git", ".venv", "__pycache__")]
        for fn in files:
            fp = os.path.join(root, fn)
            try:
                if os.path.getsize(fp) > 20 << 20 or os.path.islink(fp):
                    continue
                with open(fp, "rb") as f:
                    scan(fp, f.read())
                nfiles += 1
            except OSError:
                pass
print("commits on %s: %d, distinct blobs: %d, local files: %d, fake values: %d, forms: %d"
      % (branch, len(commits), len(seen), nfiles, len(SECRETS), len(FORMS)))
branch_hits = {k: v for k, v in hits.items() if k.startswith(branch + ":") or k.startswith("commit ")}
print("BRANCH HITS: %d" % len(branch_hits))
for k in sorted(branch_hits):
    print("  %s: %s" % (k, ", ".join(sorted(branch_hits[k]))))
other = {k: v for k, v in hits.items() if k not in branch_hits}
print("LOCAL FILE HITS: %d" % len(other))
for k in sorted(other):
    print("  %s: %s" % (k, ", ".join(sorted(other[k]))))
