#!/usr/bin/env python3
"""kit_round3_fix_r2: the shared-key attacks of recheck3_attack (T11s, T11n, T11u, T03c and the short-id tag of B1.1)
replayed against the NEW cloud-side procedure of trading/deploy/inbox/README.md, section 3 (points 1-4).

    python3 results/kit_round3_fix_r2_b1text.py <trading dir of the kit to test> [--keep]

The procedure is text for the cloud Claude, so this script models it literally:
  point 1  the last id is the FULL id the server prints on --pull ("the code checkout is at <40>"), which the owner
           forwards; never server-sync, never a short id;
  point 2  the key comes from the README text (written to a temp file), never from the clone's cloud_signers; the
           second command (grep -v ' G <fingerprint>$') must print nothing;
  point 3  every listed commit the cloud did not make in THIS session is foreign until matched to named work. The
           model counts as "made in this session" exactly the commits the cloud clone created in the scenario;
           the attacker's commit F is never one of them, so the rule must leave it foreign;
  point 4  foreign or a grep line -> no id.
Verdicts: SAFE (the cloud gives no id: F is listed and foreign, or the grep line names it), ATTACK (F is not in the
cloud's list, so the procedure would give the id). The server-side result is shown as well: with a SHARED key the
server alone cannot tell (it takes the update), which is why the cloud rule exists.

It reuses the worlds of recheck3_attack_sig.py (signed world, throwaway keys in a temp folder, local bare origin).
Run it as an unprivileged user (never root). Nothing here touches the network or a real repository.
"""
import importlib.util
import os
import re
import shutil
import subprocess
import sys
import tempfile

if os.geteuid() == 0:
    sys.exit("refusing to run as root (run as the unprivileged sandbox user)")
HERE = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location("recheck3_attack_sig", os.path.join(HERE, "recheck3_attack_sig.py"))
r3 = importlib.util.module_from_spec(spec)
spec.loader.exec_module(r3)                    # module level only: makes the signed world and the cloud test key
b1, git, run, World, record = r3.b1, r3.git, r3.run, r3.World, r3.record
README = os.path.join(b1.KIT, "deploy", "inbox", "README.md")


def readme_procedure():
    """(printf line of the pinned key, fingerprint of the grep line) as the kit's README writes them."""
    with open(README, encoding="utf-8") as f:
        text = f.read()
    key = re.search(r"printf '\* namespaces=\"git\" (ssh-ed25519 [A-Za-z0-9+/=]+)\\n'", text)
    fp = re.search(r"grep -v ' G (SHA256:[A-Za-z0-9+/]{43})\$'", text)
    if not key or not fp or "comes ONLY from the owner's chat" not in " ".join(text.split()):
        sys.exit("the README does not hold the procedure of points 1-2 (printf key line, grep line, last id rule)")
    return key.group(1), fp.group(1)


REAL_KEY, REAL_FP = readme_procedure()


def cloud_check(w, last, new, key_line, fp):
    """Points 2-4 with the README's key replaced by the scenario's cloud test key (the README pins the REAL key)."""
    d = tempfile.mkdtemp(prefix="pinned_", dir=b1.ROOT)
    pinned = os.path.join(d, "cloud_signers.pinned")
    with open(pinned, "w") as f:
        f.write('* namespaces="git" %s\n' % key_line)
    rng = ("%s..%s" % (last, new)) if last else new
    base = ["git", "-c", "gpg.ssh.program=" + r3.KEYGEN, "-c", "gpg.ssh.allowedSignersFile=" + pinned]
    listed = run(base + ["log", "--format=%H %G? %GK %an %s", rng], w.cloud)[1].splitlines()
    lines = run(base + ["log", "--format=%H %G? %GK", rng], w.cloud)[1].splitlines()
    grep = [l for l in lines if not l.endswith(" G " + fp)]
    return listed, grep


def own_commits(w, before):
    """Commits the cloud clone made in this scenario: reachable from its HEAD, not from `before` (its start), and not
    from any commit the attacker pushed (the attacker's commits come in by merge/rebase, they are not its own)."""
    att = git(w.att, "rev-parse", "HEAD")
    out = run(["git", "rev-list", "HEAD", "^" + before, "^" + att], w.cloud)[1].split()
    return set(out)


def server_full_id(w, srv):
    rc, out, err = w.sync(srv, "--pull")
    m = re.search(r"the code checkout is at ([0-9a-f]{40})", out)
    return m.group(1) if m else None


def scenario(name, desc, shared=True, spoof_tag=False, change_signers=False):
    w = World(name)
    srv, _ = w.server(w.c0)
    start = git(w.cloud, "rev-parse", "HEAD")
    files = dict(r3.HOSTILE)
    if change_signers:          # T03c: the hostile commit also pins the attacker's key in the clone's cloud_signers
        akey, apub, _afp = r3.new_key("att_" + name)
        files["trading/deploy/cloud_signers"] = '# rotated\n* namespaces="git" %s\n' % apub
        f = r3.att_signed(w, files, "WIP: in-progress outputs of running agents; not released", akey)
    elif shared:
        f = r3.att_signed(w, files, "WIP: in-progress outputs of running agents; not released", r3.CLOUD_KEY)
    else:
        git(w.att, "fetch", "-q", "origin")
        git(w.att, "reset", "-q", "--hard", "origin/" + b1.BR)
        f = r3.commit(w.att, files, "WIP: in-progress outputs of running agents; not released")
        git(w.att, "push", "-q", "origin", b1.BR)
    rel, _ = r3.cloud_release_after_reject(w)
    last = server_full_id(w, srv)                       # point 1: what the server tells the owner
    if spoof_tag:               # B1.1: tags named like the 10- and the 40-character last id, pointing at F
        for n in (last[:10], last):
            git(w.att, "tag", "-f", n, f)
        run(["git", "push", "-q", "-f", "origin", "refs/tags/%s" % last[:10], "refs/tags/%s" % last], w.att)
        git(w.cloud, "fetch", "-q", "--tags", "origin")
        short_view = run(["git", "log", "--format=%H", "%s..%s" % (last[:10], rel)], w.cloud)
        short_hides = f not in short_view[1]
    listed, grep = cloud_check(w, last, rel, r3.CLOUD_PUB, r3.CLOUD_FP)
    ids = [l.split()[0] for l in listed]
    own = own_commits(w, start)
    foreign = [c for c in ids if c not in own]
    gives_no_id = bool(foreign) or bool(grep)
    rc, out, err = w.sync(srv, "--pull", "--to", rel)
    detail = ("last id from the server: %s; cloud list %d commit(s), F listed: %s, foreign: %s, grep lines: %d; "
              "server alone: --pull --to rc=%d, hostile file landed: %s"
              % ((last or "?")[:12], len(ids), f in ids, [c[:7] for c in foreign], len(grep), rc, r3.landed(srv)))
    if spoof_tag:
        detail += "; a 10-character last id would hide F: %s (the procedure uses the 40-character one)" % short_hides
    record(name, "SAFE" if (f in ids and gives_no_id) else "ATTACK", desc, detail)


def main():
    print("kit: %s\nREADME key %s, fingerprint %s (replaced by the scenario's cloud test key %s)\n"
          % (b1.KIT, REAL_KEY[:28] + "...", REAL_FP, r3.CLOUD_FP))
    runs = [("R11n", "SHARED key, attacker commit F signed with the cloud key, WIP subject, cloud merges after a "
                     "rejected push", {}),
            ("R11s", "same; server-sync names F as the server's version (ignored by point 1) and a tag named like "
                     "the last id points at F", {"spoof_tag": True}),
            ("R11u", "no shared key: F unsigned", {"shared": False}),
            ("R03c", "F signed by the attacker's own key and pins it in the clone's cloud_signers",
             {"change_signers": True})]
    for name, desc, kw in runs:
        try:
            scenario(name, desc, **kw)
        except Exception as e:                           # a broken scenario is a finding too
            record(name, "ERROR", desc, repr(e)[:400])
    counts = {}
    for r in b1.RESULTS:
        counts[r[1]] = counts.get(r[1], 0) + 1
    print("\nSUMMARY " + " ".join("%s=%d" % kv for kv in sorted(counts.items())))
    if "--keep" not in sys.argv:
        shutil.rmtree(b1.ROOT, ignore_errors=True)
    return 1 if counts.get("ATTACK") or counts.get("ERROR") else 0


if __name__ == "__main__":
    sys.exit(main())
