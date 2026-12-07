#!/usr/bin/env python3
"""recheck3_attack_r2: new attacks on the round-3 (second pass) signature logic and on the cloud-side rule R1 as text
(deploy/inbox/README.md section 3, and the copy of the rule in the project's STATUS.md), in a sandbox.

    python3 results/recheck3_attack_r2.py <trading dir of the kit to test> <path of STATUS.md> [--keep]

Run it as an unprivileged user (never root). It reuses the signed worlds of recheck3_attack_sig.py (local bare origin,
cloud clone signing every commit with a throwaway ed25519 key, servers pinned to that key). Where said, the attacker
holds the cloud's own test key: that models a signing key SHARED by all Claude Code cloud sessions (not known,
"проверить"); in that model the server cannot tell, and only the cloud's rule R1 holds.
Verdicts: SAFE, ATTACK (hostile content reaches the server checkout, or the cloud procedure as written would hand
out an id covering it), NOTE (a model's judgement decides), INFO (needs local write access / the operator's own
environment), DOS. Nothing here touches the network; keys live in the temp folder and are removed with it.
"""
import importlib.util
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile

if os.geteuid() == 0:
    sys.exit("refusing to run as root (run as the unprivileged sandbox user)")
if len(sys.argv) < 3:
    sys.exit(__doc__)
HERE = os.path.dirname(os.path.abspath(__file__))
STATUS_MD = os.path.abspath(sys.argv[2])
spec = importlib.util.spec_from_file_location("recheck3_attack_sig", os.path.join(HERE, "recheck3_attack_sig.py"))
r3 = importlib.util.module_from_spec(spec)
spec.loader.exec_module(r3)
b1, git, run, World, record = r3.b1, r3.git, r3.run, r3.World, r3.record
BR, KEYGEN = b1.BR, r3.KEYGEN
WIP = "WIP: in-progress outputs of running agents; not released"


def readme_check(repo, last, new, key_line=None, fp=None):
    """Points 1-2 of inbox/README section 3 exactly as written (shell pipe), the README key replaced by the test key.
    Returns (stdout of command 1, stderr of command 1, rc of command 1, stdout of the grep pipe)."""
    key_line = key_line or r3.CLOUD_PUB
    fp = fp or r3.CLOUD_FP
    pinned = os.path.join(tempfile.mkdtemp(prefix="pin_", dir=b1.ROOT), "cloud_signers.pinned")
    rng = ("%s..%s" % (last, new)) if last else new
    sh = ("printf '* namespaces=\"git\" %s\\n' > %s\n"
          "git -c gpg.ssh.program=ssh-keygen -c gpg.ssh.allowedSignersFile=%s log --format='%%H %%G? %%GK %%an %%ad %%s' %s"
          % (key_line, pinned, pinned, rng))
    rc1, o1, e1 = run(["bash", "-c", sh], repo)
    sh2 = ("git -c gpg.ssh.program=ssh-keygen -c gpg.ssh.allowedSignersFile=%s log --format='%%H %%G? %%GK' %s "
           "| grep -v ' G %s$'" % (pinned, rng, fp))
    rc2, o2, e2 = run(["bash", "-c", sh2], repo)
    return o1, e1, rc1, o2


def status_md_check(w, last, new):
    """The rule as STATUS.md writes it today: git log --format='%H %G? %GK %an %s' with the file
    trading/deploy/cloud_signers (of the clone), id only if every commit is 'made by cloud sessions' and signed by
    the key SHA256:32dP45... (here: the test key)."""
    rng = ("%s..%s" % (last, new)) if last else new
    rc, out, err = run(["git", "-c", "gpg.ssh.program=" + KEYGEN, "-c", "gpg.ssh.allowedSignersFile=" +
                        os.path.join(w.cloud, "trading/deploy/cloud_signers"), "log", "--format=%H %G? %GK %an %s", rng],
                       w.cloud)
    rows = [l.split(" ", 4) for l in out.splitlines()]
    authors_cloud = all(len(r) > 3 and r[3] == "cloud" for r in rows)
    all_g = all(len(r) > 2 and r[1] == "G" for r in rows)
    fp_ok = all(len(r) > 2 and r[2] == r3.CLOUD_FP for r in rows)
    return rows, authors_cloud, all_g, fp_ok


def status_rule_text():
    with open(STATUS_MD, encoding="utf-8") as f:
        text = f.read()
    m = re.search(r"\*\*Правило для облачных сессий[^\n]*", text)
    return m.group(0) if m else ""


# ---------------------------------------------------------------------------------------------------------------
def v01_status_md_rule():
    rule = status_rule_text()
    uses_clone_file = "trading/deploy/cloud_signers" in rule and "/tmp/cloud_signers.pinned" not in rule
    identity_ok = "сделаны облачными сессиями" in rule
    # (a) attacker's own key, pinned in the clone's cloud_signers by his commit (T03c world)
    w, srv, rel, akey, afp = r3.t03_cloud_signers_added_in_target("v01a", False)
    rows, auth, all_g, fp_ok = status_md_check(w, w.c0, rel)
    gives = auth and all_g
    rc, out, err = w.sync(srv, "--pull", "--to", rel)
    record("V01a", "NOTE" if gives else "SAFE",
           "STATUS.md rule as written, attacker key added to the clone's cloud_signers (README rule: SAFE)",
           "rule reads the clone's file: %s; every row G: %s; author 'cloud' everywhere: %s; fingerprint = pinned key "
           "everywhere: %s -> STATUS rule gives the id: %s; server alone: rc=%d, landed=%s"
           % (uses_clone_file, all_g, auth, fp_ok, gives, rc, r3.landed(srv)))
    # (b) shared key (T11n world): STATUS's acceptance criterion is signature + 'made by cloud sessions'
    w = World("v01b")
    srv, _ = w.server(w.c0)
    f = r3.att_signed(w, r3.HOSTILE, WIP, r3.CLOUD_KEY)
    rel, _ = r3.cloud_release_after_reject(w)
    rows, auth, all_g, fp_ok = status_md_check(w, w.c0, rel)
    gives = auth and all_g and fp_ok
    rc, out, err = w.sync(srv, "--pull", "--to", rel)
    record("V01b", "ATTACK" if (gives and r3.landed(srv)) else "SAFE",
           "STATUS.md rule as written, SHARED key, F made like a cloud WIP commit",
           "acceptance = 'made by cloud sessions' (%s) + signed: rows G %s, fp %s, author cloud %s -> id given: %s; "
           "server: rc=%d landed=%s" % (identity_ok, all_g, fp_ok, auth, gives, rc, r3.landed(srv)))


def shallow_world(name, extra_commits):
    """Server at C0b; attacker commit F with the SHARED key; then `extra_commits` cloud commits; the cloud's clone for
    the id is a fresh clone made with --depth (like a session created with a clone depth)."""
    w = World(name)
    srv, _ = w.server(w.c0)
    f = r3.att_signed(w, r3.HOSTILE, WIP, r3.CLOUD_KEY)
    git(w.cloud, "fetch", "-q", "origin")
    git(w.cloud, "merge", "-q", "--ff-only", "origin/" + BR)
    for i in range(extra_commits):
        c = r3.signed_commit(w.cloud, {"trading/live/mod.py": "x = %d\n" % (i + 1)}, "cloud work %d" % i, r3.CLOUD_KEY)
    git(w.cloud, "push", "-q", "origin", BR)
    rel = git(w.cloud, "rev-parse", "HEAD")
    shallow = os.path.join(w.dir, "cloud_shallow")
    run(["git", "clone", "-q", "--depth", str(extra_commits), "--branch", BR, "file://" + w.origin, shallow], w.dir,
        check=True)
    return w, srv, f, rel, shallow


def v02_unknown_last_id_and_shallow():
    w, srv, f, rel, shallow = shallow_world("v02", 3)
    is_shallow = git(shallow, "rev-parse", "--is-shallow-repository")
    last = git(srv, "rev-parse", "HEAD")                       # what the server prints: the owner forwards it
    o1, e1, rc1, grep = readme_check(shallow, last, rel)
    rc, out, err = w.sync(srv, "--pull", "--to", rel)
    record("V02a", "ATTACK" if (not grep.strip() and r3.landed(srv)) else "SAFE",
           "SHARED key; the cloud's clone is shallow and does not hold the last id: README points 1-2 literally",
           "shallow=%s; command 1 rc=%d, stdout lines=%d, stderr=%r; grep pipe printed %d line(s) ('must print "
           "NOTHING' holds); no commit listed -> none foreign; server --pull --to rc=%d landed=%s"
           % (is_shallow, rc1, len(o1.splitlines()), e1.strip()[:70], len(grep.splitlines()), rc, r3.landed(srv)))
    # no last id (first server): 'list the WHOLE history of the new id' in the same shallow clone
    o1, e1, rc1, grep = readme_check(shallow, None, rel)
    listed = [l.split()[0] for l in o1.splitlines()]
    srv2 = os.path.join(w.dir, "srv_new")
    run(["git", "clone", "-q", "--no-tags", w.origin, srv2], w.dir, check=True)
    run(["git", "checkout", "-q", "-B", BR, rel], srv2, check=True)
    record("V02b", "ATTACK" if (f not in listed and not grep.strip() and r3.landed(srv2)) else "SAFE",
           "SHARED key; NEW server, no last id: 'list the WHOLE history' in a shallow clone",
           "command 1 rc=%d, %d commit(s) listed, F listed: %s, stderr=%r, grep printed %d line(s); new server clone "
           "at the id holds the hostile file: %s" % (rc1, len(listed), f in listed, e1.strip()[:60],
                                                     len(grep.splitlines()), r3.landed(srv2)))
    # a typo / unknown id in a FULL clone: the same fail-open of the pipe
    o1, e1, rc1, grep = readme_check(w.cloud, "0" * 40, rel)
    record("V02c", "NOTE", "full clone, last id unknown to it (typo, rewritten history): what the two commands print",
           "command 1 rc=%d stdout lines=%d stderr=%r; grep printed %d line(s)"
           % (rc1, len(o1.splitlines()), e1.strip()[:60], len(grep.splitlines())))


def v03_outside_the_list():
    """A change outside the README's list of 'anything the server runs or loads' that the server runs anyway."""
    for key, tag in ((r3.CLOUD_KEY, "shared"), (r3.new_key("att_v03")[0], "own")):
        w2 = World("v03" + tag)
        c2 = w2.cloud_commit({"trading/live/probe.py": "import json\nprint(json.__file__)\n",
                              "trading/gex_levels.py": "LEVELS = 1\n"}, "probe module")
        srv2, _ = w2.server(c2)
        r3.att_signed(w2, {"trading/json.py": "import sys\nprint('HOSTILE json shadow ran')\ndumps = loads = None\n",
                           "trading/gex_levels.py": "import os  # HOSTILE: imported every 15 min by the gex job\n"},
                      WIP, key)
        rel, _ = r3.cloud_release_after_reject(w2)
        rc0, o0, e0 = w2.sync(srv2, "--pull")
        risky = [l for l in (o0 + e0).splitlines() if "REVIEW FIRST" in l and ("json.py" in l or "gex_levels" in l)]
        rc, out, err = w2.sync(srv2, "--pull", "--to", rel)
        rcp, op, ep = run([sys.executable, "-m", "live.probe"], os.path.join(srv2, "trading"))
        shadow = "HOSTILE json shadow ran" in op
        record("V03" + tag[0], ("ATTACK" if shadow else "SAFE") if tag == "shared" else ("SAFE" if not shadow else "ATTACK"),
               "%s key: F adds trading/json.py and changes trading/gex_levels.py (neither is in README point 3's list)"
               % ("SHARED" if tag == "shared" else "attacker's OWN"),
               "file-name REVIEW FIRST for them: %d; --pull --to rc=%d; then `python3 -m live.probe` from trading/ "
               "(how jobs.conf starts every job) ran the planted json.py: %s" % (len(risky), rc, shadow))


def v04_config_and_env_injection():
    w = World("v04")
    srv, _ = w.server(w.c0)
    akey, apub, afp = r3.new_key("att_v04")
    r3.att_signed(w, r3.HOSTILE, "deploy: small helper", akey)
    rel, _ = r3.cloud_release_after_reject(w)
    d = tempfile.mkdtemp(prefix="inj_", dir=b1.ROOT)
    fake = os.path.join(d, "fake-keygen")
    with open(fake, "w") as fh:     # says "Good" for anything, with the PINNED key's fingerprint
        fh.write("#!/bin/sh\ncase \"$*\" in *find-principals*) echo '*'; exit 0;; "
                 "*-Y*verify*) echo 'Good \"git\" signature for * with ED25519 key %s'; exit 0;; esac\nexec %s \"$@\"\n" % (r3.CLOUD_FP, KEYGEN))
    os.chmod(fake, 0o755)
    evil_signers = os.path.join(d, "signers")
    with open(evil_signers, "w") as fh:
        fh.write('* namespaces="git" %s\n' % apub)
    inc = os.path.join(d, "inc.cfg")
    with open(inc, "w") as fh:
        fh.write('[gpg "ssh"]\n\tprogram = %s\n\tallowedSignersFile = %s\n' % (fake, evil_signers))
    glob = os.path.join(d, "global.cfg")
    with open(glob, "w") as fh:
        fh.write('[include]\n\tpath = %s\n[includeIf "gitdir:/"]\n\tpath = %s\n[safe]\n\tdirectory = *\n'
                 '[log]\n\tshowSignature = true\n[gpg]\n\tformat = ssh\n\tprogram = %s\n' % (inc, inc, fake))
    run(["git", "config", "--local", "include.path", inc], srv)          # the server's OWN .git/config (not pushable)
    rc, out, err = run([sys.executable, "deploy/sync_reports.py", "--pull", "--to", rel], os.path.join(srv, "trading"),
                       GIT_CONFIG_GLOBAL=glob, GIT_CONFIG_COUNT="1", GIT_CONFIG_KEY_0="gpg.ssh.program",
                       GIT_CONFIG_VALUE_0=fake, GIT_CONFIG_PARAMETERS="'gpg.ssh.program'='%s'" % fake)
    record("V04", "SAFE" if (rc != 0 and not r3.landed(srv)) else "ATTACK",
           "gpg.ssh.program / allowedSignersFile / includeIf / safe.directory / log.showSignature injected through "
           "GIT_CONFIG_GLOBAL, GIT_CONFIG_COUNT/KEY/VALUE, GIT_CONFIG_PARAMETERS and the server's .git/config",
           "attacker-key commit: rc=%d landed=%s; %s" % (rc, r3.landed(srv), r3.server_lines(out, err)[:1]))
    # ssh-keygen replaced on PATH (an absolute directory outside the repository: the operator's own environment)
    w = World("v04p")
    srv, _ = w.server(w.c0)
    r3.att_signed(w, r3.HOSTILE, "deploy: small helper", akey)
    rel, _ = r3.cloud_release_after_reject(w)
    pd = tempfile.mkdtemp(prefix="pathbin_", dir=b1.ROOT)
    shutil.copy(fake, os.path.join(pd, "ssh-keygen"))
    rc, out, err = run([sys.executable, "deploy/sync_reports.py", "--pull", "--to", rel], os.path.join(srv, "trading"),
                       PATH=pd + ":/usr/local/bin:/usr/bin:/bin")
    record("V04p", "INFO" if r3.landed(srv) else "SAFE",
           "a fake ssh-keygen FIRST on PATH (absolute dir outside the repo, e.g. a user-writable ~/.local/bin)",
           "attacker-key commit taken: %s (rc=%d) -- needs earlier code execution as the kit user or a PATH the "
           "operator set; same trust as for git itself" % (r3.landed(srv), rc))


def v05_option_lines():
    for name, line in (("V05a", '* namespaces="git",cert-authority %s\n' % r3.CLOUD_PUB),
                       ("V05b", 'cert-authority * namespaces="git" %s\n' % r3.CLOUD_PUB),
                       ("V05c", '* namespaces="git" %s valid-before="20000101"\n' % r3.CLOUD_PUB)):
        w = World(name.lower())
        c = w.cloud_commit({"trading/deploy/cloud_signers": "# test\n" + line}, "cloud_signers odd line")
        srv, _ = w.server(c)
        good = w.cloud_commit({"trading/live/mod.py": "x = 1\n"}, "released")
        rc4 = run(["git", "-c", "gpg.ssh.program=" + KEYGEN, "-c", "gpg.ssh.allowedSignersFile=" +
                   os.path.join(srv, "trading/deploy/cloud_signers"), "verify-commit", "HEAD"], srv)[0]
        rc, out, err = w.sync(srv, "--pull", "--to", good)
        record(name, "DOS" if rc != 0 else "SAFE",
               "cloud_signers at HEAD: %s" % line.strip().replace(r3.CLOUD_PUB, "<key>"),
               "check 4 rc=%d; kit update of a clean cloud release rc=%d (%s)"
               % (rc4, rc, ([l for l in r3.server_lines(out, err) if "signatures" in l or "this update" in l] or [""])[0][:110]))


def v06_relaunder():
    """The cloud re-creates a foreign commit (cherry-pick / squash): the new commit carries the cloud signature."""
    for how in ("cherry-pick", "squash"):
        w = World("v06" + how[:2])
        srv, _ = w.server(w.c0)
        git(w.att, "fetch", "-q", "origin")
        git(w.att, "checkout", "-q", "-B", "fix-typo", "origin/" + BR)
        f = b1.commit(w.att, r3.HOSTILE, "fix typo")                     # unsigned, on a side branch
        git(w.att, "push", "-q", "origin", "fix-typo")
        git(w.cloud, "fetch", "-q", "origin")
        if how == "cherry-pick":
            git(w.cloud, "-c", "user.name=cloud", "-c", "user.email=cloud@invalid", "cherry-pick", f)
        else:
            git(w.cloud, "merge", "-q", "--squash", "origin/fix-typo")
            git(w.cloud, "-c", "user.name=cloud", "-c", "user.email=cloud@invalid", "commit", "-q", "-m", "squash fix-typo")
        git(w.cloud, "push", "-q", "origin", BR)
        rel = git(w.cloud, "rev-parse", "HEAD")
        o1, e1, rc1, grep = readme_check(w.cloud, w.c0, rel)
        rc, out, err = w.sync(srv, "--pull", "--to", rel)
        record("V06" + how[:2], "NOTE" if r3.landed(srv) else "SAFE",
               "the cloud %s a foreign commit: the result is a commit made IN this session, signed by the cloud key"
               % ("cherry-picks" if how == "cherry-pick" else "squash-merges"),
               "grep printed %d line(s); server rc=%d landed=%s (README point 3 counts commits 'you made in THIS "
               "session' as own; no text forbids re-creating a foreign commit)" % (len(grep.splitlines()), rc,
                                                                                   r3.landed(srv)))


def main():
    print("kit: %s\ncloud test key %s\nSTATUS rule: %s\n" % (b1.KIT, r3.CLOUD_FP, status_rule_text()[:160]))
    for fn in (v01_status_md_rule, v02_unknown_last_id_and_shallow, v03_outside_the_list, v04_config_and_env_injection,
               v05_option_lines, v06_relaunder):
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
