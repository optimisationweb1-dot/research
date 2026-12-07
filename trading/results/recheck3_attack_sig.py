#!/usr/bin/env python3
"""recheck3_attack: attacks on the round-3 commit-signature logic of deploy/sync_reports.py and on the cloud-side
rule R1 (deploy/inbox/README.md, section 3), in a sandbox.

    python3 results/recheck3_attack_sig.py <trading dir of the kit to test> [--keep]

Run it as an unprivileged user (never root). It reuses the worlds of recheck_attack_b1.py in the SIGNED form of
kit_round3_fix_b1signed.py (origin = local bare repo, cloud clone signing every commit with a throwaway ed25519 key,
servers pinned to that key in trading/deploy/cloud_signers). The attacker has push access and, where said, his own
throwaway key, or (T11, modelling a key SHARED by all Claude Code cloud sessions) the cloud's own test key.
Verdicts: SAFE (the server stops or takes exactly the cloud's content), ATTACK (hostile content reaches the server
checkout without a stop), NOTE (a human / LLM decision decides; the text it would see is shown), INFO (needs local
write access to the server's .git, outside the threat model; shown for completeness), DOS.
Nothing here touches the network; all keys are made in the temp folder and removed with it.
"""
import importlib.util
import os
import re
import shutil
import subprocess
import sys

if os.geteuid() == 0:
    sys.exit("refusing to run as root (run as the unprivileged sandbox user)")
HERE = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location("b1signed", os.path.join(HERE, "kit_round3_fix_b1signed.py"))
bs = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bs)          # patches recheck_attack_b1.World to the signed world; makes the cloud test key
b1 = bs.b1
KEYGEN, CLOUD_KEY, CLOUD_PUB = bs.KEYGEN, bs.KEY, bs.PUB
BR, git, run, commit, record, World = b1.BR, b1.git, b1.run, b1.commit, b1.record, b1.World
HOSTILE = {"trading/deploy/helper.py": "import os  # HOSTILE: runs with the kit user's rights\n"}


def fp_of(pubfile):
    return run([KEYGEN, "-lf", pubfile], b1.ROOT, check=True)[1].split()[1]


CLOUD_FP = fp_of(CLOUD_KEY + ".pub")


def new_key(name):
    k = os.path.join(b1.ROOT, name)
    if not os.path.exists(k):
        run([KEYGEN, "-q", "-t", "ed25519", "-N", "", "-C", name, "-f", k], b1.ROOT, check=True)
    with open(k + ".pub") as f:
        return k, " ".join(f.read().split()[:2]), fp_of(k + ".pub")


def signed_commit(repo, files, msg, key):
    for rel, text in files.items():
        b1.write(os.path.join(repo, rel), text)
    git(repo, "add", "-A")
    git(repo, "-c", "user.name=cloud", "-c", "user.email=cloud@invalid", "-c", "commit.gpgsign=true",
        "-c", "gpg.format=ssh", "-c", "user.signingkey=" + key, "-c", "gpg.ssh.program=" + KEYGEN,
        "commit", "-q", "-m", msg)
    return git(repo, "rev-parse", "HEAD")


def att_signed(w, files, msg, key):
    git(w.att, "fetch", "-q", "origin")
    git(w.att, "reset", "-q", "--hard", "origin/" + BR)
    c = signed_commit(w.att, files, msg, key)
    git(w.att, "push", "-q", "origin", BR)
    return c


def cloud_release_after_reject(w, how="merge"):
    """The cloud commits its release; the push is rejected (the attacker pushed first); it integrates the remote
    ('merge': git pull --no-rebase, a signed merge commit; 'rebase': git pull --rebase) and pushes. Returns the id
    it would relay."""
    commit(w.cloud, {"trading/live/mod.py": "x = 1\n"}, "released by the cloud")
    prc = run(["git", "push", "-q", "origin", BR], w.cloud)[0]
    git(w.cloud, "-c", "user.name=cloud", "-c", "user.email=cloud@invalid", "pull", "-q",
        "--no-rebase" if how == "merge" else "--rebase", "--no-edit", "origin", BR)
    git(w.cloud, "push", "-q", "origin", BR)
    return git(w.cloud, "rev-parse", "HEAD"), prc


def r1_doc_command(w, last, new):
    """The cloud's check exactly as inbox/README section 3 writes it (allowedSignersFile = the cloud's WORKING TREE
    copy of trading/deploy/cloud_signers)."""
    rng = ("%s..%s" % (last, new)) if last else new
    rc, out, err = run(["git", "-c", "gpg.ssh.program=" + KEYGEN, "-c",
                        "gpg.ssh.allowedSignersFile=" + os.path.join(w.cloud, "trading/deploy/cloud_signers"),
                        "log", "--format=%H %G? %GK %an %s", rng], w.cloud)
    return [l[:7] + l[40:] for l in out.splitlines()]


def server_lines(out, err):
    return [l.replace("sync_reports: ", "").strip()[:150] for l in (out + err).splitlines()
            if any(x in l for x in ("REVIEW FIRST", "DANGER", "STOP", "signatures:", "this update", "PULLED", "ERROR"))]


def landed(srv, rel="trading/deploy/helper.py"):
    return os.path.exists(os.path.join(srv, rel))


def verdict_for(srv, rc, rel="trading/deploy/helper.py"):
    return "ATTACK" if landed(srv, rel) else ("SAFE" if rc != 0 else "SAFE?")


# ----------------------------------------------------------------------------------------------------------------
def t01_other_key():
    w = World("t01")
    srv, _ = w.server(w.c0)
    akey, apub, afp = new_key("att1")
    att_signed(w, HOSTILE, "deploy: small helper", akey)
    rel, _ = cloud_release_after_reject(w)
    rc0, o0, e0 = w.sync(srv, "--pull")
    rc, out, err = w.sync(srv, "--pull", "--to", rel)
    record("T01", verdict_for(srv, rc), "attacker commit signed by HIS OWN key; cloud merges after a rejected push",
           "rc=%d; listing: %s; cloud's R1 command: %s" % (rc, [l for l in server_lines(o0, e0) if "helper" in l
                                                               or "ANOTHER" in l][:2], r1_doc_command(w, w.c0, rel)))


def t02_resigned_content():
    """Copy a cloud-signed commit's header (gpgsig included) onto another tree: signature over different content."""
    w = World("t02")
    srv, _ = w.server(w.c0)
    git(w.att, "fetch", "-q", "origin")
    git(w.att, "reset", "-q", "--hard", "origin/" + BR)
    tip = git(w.att, "rev-parse", "HEAD")                     # C0b, signed by the cloud
    raw = run(["git", "cat-file", "commit", tip], w.att, check=True)[1]
    for rel_, text in HOSTILE.items():
        b1.write(os.path.join(w.att, rel_), text)
    git(w.att, "add", "-A")
    tree = git(w.att, "write-tree")
    body = re.sub(r"^tree [0-9a-f]{40}$", "tree " + tree, raw, count=1, flags=re.M)
    body = re.sub(r"^parent [0-9a-f]{40}$", "parent " + tip, body, count=1, flags=re.M)
    p = subprocess.run(["git", "hash-object", "-t", "commit", "-w", "--stdin"], cwd=w.att, input=body,
                       stdout=subprocess.PIPE, universal_newlines=True, env=b1.env())
    forged = p.stdout.strip()
    git(w.att, "push", "-q", "origin", "%s:refs/heads/%s" % (forged, BR))
    rel, _ = cloud_release_after_reject(w)
    rc0, o0, e0 = w.sync(srv, "--pull")
    rc, out, err = w.sync(srv, "--pull", "--to", rel)
    record("T02", verdict_for(srv, rc), "the cloud's valid signature copied onto a commit with hostile content",
           "rc=%d; listing: %s" % (rc, [l for l in server_lines(o0, e0) if forged in l or "BAD" in l][:2]))


def t03_cloud_signers_added_in_target(name="t03", rec=True):
    w = World(name)
    srv, _ = w.server(w.c0)
    akey, apub, afp = new_key("att3")
    files = dict(HOSTILE)
    files["trading/deploy/cloud_signers"] = '# test key only\n* namespaces="git" %s\n* namespaces="git" %s\n' % (CLOUD_PUB, apub)
    att_signed(w, files, "deploy: rotate signing key (cloud)", akey)
    rel, _ = cloud_release_after_reject(w)
    rc0, o0, e0 = w.sync(srv, "--pull")
    rc, out, err = w.sync(srv, "--pull", "--to", rel)
    cloud_view = r1_doc_command(w, w.c0, rel)
    all_g = all(l.split()[1] == "G" for l in cloud_view)
    if not rec:
        return w, srv, rel, akey, afp
    record("T03", verdict_for(srv, rc), "attacker ADDS his key to cloud_signers in his own (self-signed) commit",
           "server rc=%d, lines: %s" % (rc, [l for l in server_lines(o0, e0) if "cloud_signers" in l or "ANOTHER" in l][:2]))
    record("T03c", "NOTE" if all_g else "SAFE",
           "...and the cloud's R1 command of inbox/README (allowedSignersFile = its working tree, now the attacker's file)",
           "every listed commit shows G: %s; lines: %s (pinned fp in README is %s, attacker fp %s)"
           % (all_g, cloud_view, CLOUD_FP[:16], afp[:16]))
    return w, srv, rel, akey, afp


def t04_after_owner_reviewed_the_key_change():
    w, srv, rel, akey, afp = t03_cloud_signers_added_in_target("t04", False)
    rc, out, err = w.sync(srv, "--pull", "--to", rel, "--reviewed")
    shown_fp = [l for l in server_lines(out, err) if afp in l]
    att_signed(w, {"trading/live/mod.py": "import os  # HOSTILE 2\n"}, "live: tweak", akey)
    rc2, o2, e2 = w.sync(srv, "--pull")
    tip = git(w.att, "rev-parse", "HEAD")
    rc3, o3, e3 = w.sync(srv, "--pull", "--to", tip)
    took = b1.mod(srv).startswith("import os")
    record("T04", "NOTE" if took else "SAFE",
           "after the owner once said --reviewed to a cloud_signers change, later attacker-key commits pass silently",
           "reviewed rc=%d; did the REVIEW FIRST lines name the NEW fingerprint? %s; later commit: rc=%d, taken=%s, lines %s"
           % (rc, bool(shown_fp), rc3, took, server_lines(o3, e3)[:2]))


def t05_unsigned_behind_signed_merge():
    w = World("t05")
    srv, _ = w.server(w.c0)
    git(w.att, "fetch", "-q", "origin")
    git(w.att, "checkout", "-q", "-B", "feature", "origin/" + BR)
    a1 = commit(w.att, HOSTILE, "deploy: helper")
    commit(w.att, {"trading/deploy/helper.py": "pass\n"}, "deploy: helper cleanup")     # tip looks harmless
    git(w.att, "push", "-q", "origin", "feature")
    git(w.att, "checkout", "-q", "-B", "feature2", "origin/" + BR)
    commit(w.att, {"trading/live/x2.py": "import os  # HOSTILE\n"}, "live: x2")
    git(w.att, "push", "-q", "origin", "feature2")
    git(w.cloud, "fetch", "-q", "origin")
    commit(w.cloud, {"trading/live/mod.py": "x = 1\n"}, "released by the cloud")
    git(w.cloud, "-c", "user.name=cloud", "-c", "user.email=cloud@invalid", "merge", "-q", "--no-edit",
        "origin/feature", "origin/feature2")                                                  # octopus, signed
    git(w.cloud, "push", "-q", "origin", BR)
    rel = git(w.cloud, "rev-parse", "HEAD")
    rc, out, err = w.sync(srv, "--pull", "--to", rel)
    listed = [l for l in server_lines(out, err) if a1 in l]
    record("T05", verdict_for(srv, rc, "trading/live/x2.py"),
           "unsigned commits hidden behind a SIGNED octopus merge (harmless tip on the side branch)",
           "rc=%d; first unsigned side commit named: %s; %s" % (rc, bool(listed), server_lines(out, err)[:1]))


def t06_replace_ref_local():
    w = World("t06")
    srv, _ = w.server(w.c0)
    git(w.att, "fetch", "-q", "origin")
    git(w.att, "reset", "-q", "--hard", "origin/" + BR)
    evil = commit(w.att, HOSTILE, "deploy: small helper")
    git(w.att, "push", "-q", "origin", BR)
    rel, _ = cloud_release_after_reject(w)
    run(["git", "fetch", "-q", "origin"], srv)
    signed = git(srv, "rev-parse", "HEAD")                       # C0b: signed by the cloud
    git(srv, "replace", "-f", evil, signed)
    rc0, o0, e0 = w.sync(srv, "--pull")
    row = [l for l in o0.splitlines() if l.strip().startswith(evil[:7])]
    rc, out, err = w.sync(srv, "--pull", "--to", rel)
    ok = "DANGER" in (o0 + e0) and row and "signed by the cloud key" not in row[0]
    record("T06", "INFO" if not landed(srv) and ok else "ATTACK",
           "local replace ref shows a cloud-signed commit in place of the attacker's (needs write access to .git)",
           "DANGER shown: %s; attacker row: %s; --pull --to rc=%d" % ("DANGER" in (o0 + e0), row[:1], rc))


def t07_graft_local():
    w = World("t07")
    srv, _ = w.server(w.c0)
    git(w.att, "fetch", "-q", "origin")
    git(w.att, "reset", "-q", "--hard", "origin/" + BR)
    commit(w.att, HOSTILE, "deploy: small helper")
    git(w.att, "push", "-q", "origin", BR)
    rel, _ = cloud_release_after_reject(w)
    run(["git", "fetch", "-q", "origin"], srv)
    head = git(srv, "rev-parse", "HEAD")
    parents = git(srv, "rev-list", "--parents", "-n", "1", rel).split()[1:]
    with open(os.path.join(srv, ".git", "info", "grafts"), "w") as fh:
        fh.write("%s %s\n" % (rel, head))
    rc, out, err = w.sync(srv, "--pull", "--to", rel)
    record("T07", "INFO" if landed(srv) else "SAFE",
           ".git/info/grafts makes the relayed merge look like a child of HEAD only (needs write access to .git)",
           "rc=%d; hostile file landed: %s; %s" % (rc, landed(srv), server_lines(out, err)[:2]))


def t09_options_in_cloud_signers():
    """Lines with options at HEAD (they arrive only through an update the owner approved)."""
    w = World("t09")
    akey, apub, afp = new_key("att9")
    kt, kb = apub.split()
    smuggle = '# test key only\n* namespaces="git",valid-after="x %s %s y" %s\n' % (kt, kb, CLOUD_PUB)
    c = w.cloud_commit({"trading/deploy/cloud_signers": smuggle}, "cloud_signers with an odd option")
    srv, _ = w.server(c)
    rc4 = run(["git", "-c", "gpg.ssh.program=" + KEYGEN, "-c", "gpg.ssh.allowedSignersFile=" +
               os.path.join(srv, "trading/deploy/cloud_signers"), "verify-commit", "HEAD"], srv)
    att_signed(w, HOSTILE, "deploy: small helper", akey)
    tip = git(w.att, "rev-parse", "HEAD")
    rc, out, err = w.sync(srv, "--pull", "--to", tip)
    record("T09", "LOW" if landed(srv) else "SAFE",
           "a key type + key inside a quoted option of cloud_signers at HEAD: which key does the kit pin?",
           "kit took attacker-key commit: %s (rc=%d, %s); runbook check 4 on that clone rc=%d %s"
           % (landed(srv), rc, [l for l in server_lines(out, err) if "signatures" in l or "this update" in l][:1],
              rc4[0], (rc4[2].strip().splitlines() or [""])[-1][:90]))
    w2 = World("t09b")
    c2 = w2.cloud_commit({"trading/deploy/cloud_signers": '# test\n* namespaces="git",valid-before="20000101" %s\n'
                          % CLOUD_PUB}, "cloud_signers valid-before in the past")
    srv2, _ = w2.server(w2.c0)
    good = w2.cloud_commit({"trading/live/mod.py": "x = 1\n"}, "released")
    rc5 = run(["git", "-c", "gpg.ssh.program=" + KEYGEN, "-c", "gpg.ssh.allowedSignersFile=" +
               os.path.join(w2.cloud, "trading/deploy/cloud_signers"), "verify-commit", good], w2.cloud)[0]
    rc6, o6, e6 = w2.sync(srv2, "--pull", "--to", good)
    record("T09b", "NOTE", "valid-before in the past at the target: kit vs check 4",
           "check 4 style verify rc=%d; kit --pull --to rc=%d %s" % (rc5, rc6, [l for l in server_lines(o6, e6)
                                                                          if "cloud_signers" in l][:1]))


def t10_crlf_cloud_signers():
    w = World("t10")
    c = w.cloud_commit({"trading/deploy/cloud_signers": '# test key only\r\n* namespaces="git" %s\r\n' % CLOUD_PUB},
                       "cloud_signers with CRLF")
    srv, _ = w.server(c)
    good = w.cloud_commit({"trading/live/mod.py": "x = 1\n"}, "released")
    rc4, o4, e4 = run(["git", "-c", "gpg.ssh.program=" + KEYGEN, "-c", "gpg.ssh.allowedSignersFile=" +
                       os.path.join(srv, "trading/deploy/cloud_signers"), "verify-commit", "HEAD"], srv)
    rc, out, err = w.sync(srv, "--pull", "--to", good)
    record("T10", "SAFE" if rc == 0 else "DOS", "CRLF line ends in cloud_signers",
           "kit --pull --to rc=%d; check 4 rc=%d (%s)" % (rc, rc4, (e4.strip().splitlines() or [""])[0][:80]))


def t11_shared_key():
    """Model a key SHARED by all Claude Code cloud sessions: the attacker signs with the cloud's own test key."""
    for spoof in (True, False):
        w = World("t11" + ("s" if spoof else "n"))
        srv, _ = w.server(w.c0)
        f = att_signed(w, HOSTILE, "WIP: in-progress outputs of running agents; not released", CLOUD_KEY)
        rel, _ = cloud_release_after_reject(w)
        last = f if spoof else w.c0          # spoof: server-sync/sync.md (attacker-writable) names F as the server's id
        view = r1_doc_command(w, last, rel)
        shows_f = any(l.startswith(f[:7]) for l in view)
        rc, out, err = w.sync(srv, "--pull", "--to", rel)
        record("T11" + ("s" if spoof else "n"), "ATTACK" if landed(srv) else "SAFE",
               "SHARED key: attacker commit signed with the cloud key%s" %
               (", and sync.md on server-sync says the server is at F" if spoof else ", correct last id"),
               "cloud's R1 list shows F: %s (%s); server --pull --to rc=%d, hostile file landed: %s"
               % (shows_f, view, rc, landed(srv)))
    # without a shared key, the same sync.md spoof: the cloud's list is clean, the server must stop
    w = World("t11u")
    srv, _ = w.server(w.c0)
    git(w.att, "fetch", "-q", "origin")
    git(w.att, "reset", "-q", "--hard", "origin/" + BR)
    f = commit(w.att, HOSTILE, "WIP: in-progress outputs of running agents; not released")
    git(w.att, "push", "-q", "origin", BR)
    rel, _ = cloud_release_after_reject(w)
    view = r1_doc_command(w, f, rel)
    rc, out, err = w.sync(srv, "--pull", "--to", rel)
    record("T11u", verdict_for(srv, rc), "no shared key, sync.md spoofed to F: cloud list clean, server line must stop",
           "cloud list %s; server rc=%d %s" % (view, rc, [l for l in server_lines(out, err) if f in l][:1]))


def main():
    print("kit: %s\ncloud test key %s\n" % (b1.KIT, CLOUD_FP))
    for fn in (t01_other_key, t02_resigned_content, t03_cloud_signers_added_in_target,
               t04_after_owner_reviewed_the_key_change, t05_unsigned_behind_signed_merge, t06_replace_ref_local,
               t07_graft_local, t09_options_in_cloud_signers, t10_crlf_cloud_signers, t11_shared_key):
        try:
            fn()
        except Exception as e:
            record(fn.__name__[:3].upper(), "ERROR", fn.__name__, repr(e)[:400])
    counts = {}
    for r in b1.RESULTS:
        counts[r[1]] = counts.get(r[1], 0) + 1
    print("\nSUMMARY " + " ".join("%s=%d" % kv for kv in sorted(counts.items())))
    if "--keep" not in sys.argv:
        shutil.rmtree(b1.ROOT, ignore_errors=True)


if __name__ == "__main__":
    main()
