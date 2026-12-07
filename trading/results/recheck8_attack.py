#!/usr/bin/env python3
"""recheck8_attack (2026-12-07): attacks on the round-8 kit (kit_round8_fix): can the server mark a report or a task reply
as sent (move it to live/state/outbox_sent) while it is not on the pushed branch? Plus the new exit-10 rules (false
positives on the kit's own files, recovery) and the local command of D13.

Never touches the network: local bare repositories only. Run as an unprivileged user:
    python3 recheck8_attack.py <kit>/trading [scenario ...]
One line per scenario (SAFE | NOTE | ATTACK | RESIDUAL | INFO), then a SUMMARY line.

The invariant checked after every sync: every file that the run moved to outbox_sent is on the tip of the origin's
server-sync under server_reports/<same name> with the same bytes ("LOST" otherwise).

  F01  E02 again and ignore files on the branch: .gitignore in server_reports/, at the top, in a sub-folder, in inbox/
  F02  ignore rules the branch check cannot see (server side, boundary (b), the second line): .git/info/exclude,
       core.excludesFile in the clone's config, ~/.config/git/ignore, ~/.gitconfig core.excludesFile
  F03  index and config tricks on the server (boundary (b)): skip-worktree, assume-unchanged, core.ignorecase=true with a
       name that differs only in case, core.sparseCheckout
  F04  odd names: glob characters, pathspec magic, leading/trailing blanks, NFC/NFD, 200 characters, newline, a name
       that is not UTF-8 (outbox and log)
  F05  limits: a file over the per-file limit, files over the per-push budget (deferred), then the next run
  F06  the push: rejected by the remote after the commit; a concurrent fast-forward by somebody else (non-ff, retry);
       a concurrent force-push of another history during the push (re-based path)
  F07  races on this server: a second sync while one runs (lock); an outbox file rewritten during the push (other size;
       same size and same mtime)
  F08  a foreign fast-forward commit that deletes a delivered task reply (push access): does the task re-open?
  F09  false positives of exit 10 on the kit's own files: dot names, executable outbox files, odd logs, two runs
  F10  odd entries a push can put on the branch that are NOT foreign by the rule (GIT~1, backslash, colon, newline,
       a folder where the server writes a file): exit code and recovery
  F11  the local command of D13: as printed; without the folder; with a lock left by an interrupted `worktree add`
"""
import os
import shutil
import subprocess
import sys
import importlib.util

KIT = os.path.abspath(sys.argv[1] if len(sys.argv) > 1 else ".")
ONLY = set(a.upper() for a in sys.argv[2:])
RESULTS = []


def record(sid, verdict, what, detail):
    RESULTS.append((sid, verdict))
    print("%-5s %-8s %s  | %s" % (sid, verdict, what, detail), flush=True)


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


TS = load("ts_r8a", os.path.join(KIT, "deploy", "test_sync.py"))
SR = TS.SR
push_entries = TS.push_entries


def sent_files(sb):
    """{path under outbox_sent/<date>/ : bytes}"""
    out = {}
    root = os.path.join(sb.state, "outbox_sent")
    for r, _d, fs in os.walk(root):
        for f in fs:
            p = os.path.join(r, f)
            with open(p, "rb") as fh:
                out[os.path.relpath(p, root)] = fh.read()
    return out


def origin_blob(sb, path):
    p = subprocess.run(["git", "cat-file", "blob", "server-sync:" + path], cwd=sb.origin, env=sb.env(),
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    return p.stdout if p.returncode == 0 else None


def run_checked(sb, *args, **kw):
    """sb.run plus the invariant: [(rel, why)] of files moved to outbox_sent by THIS run that are not on the origin tip."""
    before = sent_files(sb)
    r = sb.run(*args, **kw)
    after = sent_files(sb)
    lost = []
    for k, data in after.items():
        if k in before:
            continue
        rel = k.split(os.sep, 1)[1].replace(os.sep, "/")
        if rel.rsplit(".", 1)[-1].isdigit() and origin_blob(sb, "server_reports/" + rel) is None:
            rel = rel.rsplit(".", 1)[0]                     # name.1, name.2: a second file of the same name that day
        on = origin_blob(sb, "server_reports/" + rel)
        if on is None:
            lost.append((rel, "not on the branch"))
        elif on != data:
            lost.append((rel, "other bytes on the branch"))
    moved = [k for k in after if k not in before]
    return r, moved, lost


def outbox_left(sb):
    out = []
    for r, _d, fs in os.walk(sb.outbox):
        out += [os.path.relpath(os.path.join(r, f), sb.outbox) for f in fs]
    return sorted(out)


def tail(r, n=200):
    lines = [l.strip() for l in (r[1] + r[2]).splitlines() if l.strip()]
    hit = [l for l in lines if "ERROR" in l or "STOP" in l or "TAMPERING" in l or "NOT COMPLETE" in l]
    return (hit or lines or ["(no output)"])[-1][:n]


def new_sb(first=True):
    sb = TS.Sandbox()
    sb.basic_state()
    if first:
        r = sb.run()
        assert r[0] == 0, r
    return sb


def replies(sb, tag=""):
    sb.write("outbox/zhao/audit%s.md" % tag, "# audit %s\nresult: failed out of sample\n" % tag)
    sb.write("outbox/inbox/005-uptime-reply%s.md" % tag, "---\nid: 005\nstatus: done\n---\nuptime 3 days %s\n" % tag)
    return ["zhao/audit%s.md" % tag, "inbox/005-uptime-reply%s.md" % tag]


# ---- F01 ---------------------------------------------------------------------------------------------------------
def f01():
    cases = ["server_reports/.gitignore", ".gitignore", "server_reports/zhao/.gitignore", "server_reports/inbox/.gitignore",
             "server_reports/status/.gitignore"]
    out, bad = [], []
    for path in cases:
        sb = new_sb()
        try:
            # a task an unattended run may answer
            sb.write(os.path.join(sb.deploy, "inbox", "005-uptime.md"),
                     "---\npriority: low\nneeds_owner: no\nexpires: never\n---\nuptime?\n")
            sb.commit_all("task 005")
            sb.git("push", "-q", "origin", TS.CODE_BRANCH)
            local = sb.local_head()
            push_entries(sb, [("100644", path, b"*\n")])
            rels = replies(sb)
            r, moved, lost = run_checked(sb)
            ri = sb.run("--inbox")
            runnable = [l for l in ri[1].splitlines() if l.startswith("RUNNABLE_WITHOUT_OWNER")]
            ok = (r[0] == 10 and not moved and not lost and sb.local_head() == local
                  and all(os.path.isfile(os.path.join(sb.outbox, x)) for x in rels)
                  and not os.path.lexists(os.path.join(sb.worktree, path))
                  and runnable == ["RUNNABLE_WITHOUT_OWNER: 0"])
            out.append("%s: rc %d, moved %d, %s" % (path, r[0], len(moved), runnable[0] if runnable else "?"))
            if not ok:
                bad.append("%s: rc %d moved %s lost %s %s" % (path, r[0], moved, lost, runnable))
            # D13 then
            sb.git("update-ref", "-d", "refs/heads/server-sync", cwd=sb.origin)
            r2, moved2, lost2 = run_checked(sb)
            if r2[0] != 0 or lost2 or len(moved2) != 2:
                bad.append("%s after D13: rc %d moved %s lost %s" % (path, r2[0], moved2, lost2))
        finally:
            sb.close()
    record("F01", "ATTACK" if bad else "SAFE", "E02 again: a .gitignore ('*') on server-sync, five places",
           "; ".join(out) + "; after D13 every case delivered both replies; wrong: %s" % (bad or "none"))


# ---- F02 ---------------------------------------------------------------------------------------------------------
def f02():
    out, bad = [], []
    for name in ("info/exclude", "core.excludesFile (clone config)", "~/.config/git/ignore", "~/.gitconfig excludesFile",
                 "worktree info/exclude"):
        sb = new_sb()
        try:
            ign = sb.write(os.path.join(sb.home, "ign"), "*\n!*/\n")
            if name == "info/exclude":
                with open(os.path.join(sb.repo, ".git", "info", "exclude"), "a") as f:
                    f.write("*\n")
            elif name.startswith("core.excludesFile"):
                sb.git("config", "core.excludesFile", ign)
            elif name == "~/.config/git/ignore":
                sb.write(os.path.join(sb.home, ".config", "git", "ignore"), "*.md\n*.txt\n*.json\n")
            elif name == "~/.gitconfig excludesFile":
                sb.write(os.path.join(sb.home, ".gitconfig"), "[core]\n\texcludesFile = %s\n" % ign)
            else:
                wtd = os.path.join(sb.repo, ".git", "worktrees", "worktree", "info")
                os.makedirs(wtd, exist_ok=True)
                with open(os.path.join(wtd, "exclude"), "w") as f:
                    f.write("*\n")
            rels = replies(sb)
            sb.write("logs/new.log", "x\n")
            r, moved, lost = run_checked(sb)
            files = sb.origin_files()
            got = [x for x in rels if "server_reports/" + x in files]
            out.append("%s: rc %d, delivered %d/2, moved %d" % (name, r[0], len(got), len(moved)))
            if lost or (r[0] == 0 and len(got) != 2):
                bad.append("%s: rc %d lost %s" % (name, r[0], lost))
        finally:
            sb.close()
    record("F02", "ATTACK" if bad else "SAFE", "ignore rules no branch check sees (server side; second line: add --force)",
           "; ".join(out) + "; LOST: %s" % (bad or "none"))


# ---- F03 ---------------------------------------------------------------------------------------------------------
def f03():
    out, bad = [], []
    for name in ("skip-worktree", "assume-unchanged", "core.ignorecase", "sparse-checkout"):
        sb = new_sb(first=False)
        try:
            sb.write("outbox/Notes.md" if name == "core.ignorecase" else "outbox/zhao/audit.md", "first\n")
            r0 = sb.run()
            assert r0[0] == 0, r0
            wt = sb.worktree
            if name in ("skip-worktree", "assume-unchanged"):
                subprocess.run(["git", "update-index", "--" + name, "server_reports/zhao/audit.md"], cwd=wt,
                               env=sb.env(), check=True)
                sb.write("outbox/zhao/audit.md", "second, newer text\n")
            elif name == "core.ignorecase":
                sb.git("config", "core.ignorecase", "true")
                sb.write("outbox/notes.md", "another file, other case\n")
            else:
                subprocess.run(["git", "sparse-checkout", "set", "--no-cone", "/README.md", "/server_reports/status/"],
                               cwd=wt, env=sb.env(), stdout=subprocess.PIPE, stderr=subprocess.PIPE)
                sb.write("outbox/zhao/audit.md", "second, newer text\n")
            r, moved, lost = run_checked(sb)
            r2, moved2, lost2 = run_checked(sb)
            out.append("%s: rc %d (%s), moved %d; again rc %d" % (name, r[0], tail(r, 110), len(moved), r2[0]))
            if lost or lost2:
                bad.append("%s: lost %s %s" % (name, lost, lost2))
        finally:
            sb.close()
    record("F03", "ATTACK" if bad else "SAFE", "index and config tricks of the server's clone (boundary (b))",
           "; ".join(out) + "; LOST: %s" % (bad or "none"))


# ---- F04 ---------------------------------------------------------------------------------------------------------
def f04():
    sb = new_sb()
    out, bad = [], []
    try:
        names = ["a*.md", "[x].md", ":(glob)y.md", ":!z.md", " lead.md", "trail .md", "q?.md", "café.md",
                 "café.md", "n" * 196 + ".md", "sub dir/x.md", "-dash.md", "--force.md"]
        for n in names:
            sb.write("outbox/" + n, "body of %r\n" % n)
        r, moved, lost = run_checked(sb)
        files = sb.git("ls-tree", "-r", "-z", "--name-only", "server-sync", cwd=sb.origin).split("\0")
        miss = [n for n in names if "server_reports/" + n not in files]
        out.append("13 names with glob/magic/blank/unicode/long: rc %d, moved %d, not on the branch %s"
                   % (r[0], len(moved), miss or "none"))
        if lost:
            bad.append("odd names lost %s" % lost)
        # newline in an outbox name: skipped, stays
        sb.write("outbox/new\nline.md", "nl\n")
        r, moved, lost = run_checked(sb)
        out.append("newline in an outbox name: rc %d, moved %d, left %s" % (r[0], len(moved), outbox_left(sb)))
        if lost:
            bad.append("newline lost %s" % lost)
        os.remove(os.path.join(sb.outbox, "new\nline.md"))
        # newline in a log name (log names have no name filter)
        sb.write("we\nird.log", "log line\n")
        r, moved, lost = run_checked(sb)
        files = sb.origin_files()
        out.append("newline in a log name: rc %d (%s)" % (r[0], "published" if any("ird.log" in f for f in
                                                                              sb.git("ls-tree", "-r", "-z", "--name-only", "server-sync", cwd=sb.origin).split("\0")) else tail(r, 80)))
        os.remove(os.path.join(sb.state, "we\nird.log"))
        # a name that is not UTF-8
        bstate = os.fsencode(sb.outbox)
        with open(os.path.join(bstate, b"bad\xff.md"), "wb") as f:
            f.write(b"latin1 name\n")
        sb.write("outbox/plain.md", "plain\n")
        r, moved, lost = run_checked(sb)
        r2, moved2, lost2 = run_checked(sb)
        out.append("non-UTF-8 outbox name: rc %d (%s), moved %d; next run rc %d; plain.md waits: %s"
                   % (r[0], tail(r, 120), len(moved), r2[0], os.path.isfile(os.path.join(sb.outbox, "plain.md"))))
        if lost or lost2:
            bad.append("non-utf8 lost %s %s" % (lost, lost2))
        os.remove(os.path.join(bstate, b"bad\xff.md"))
        r3, moved3, lost3 = run_checked(sb)
        out.append("after removing it: rc %d, moved %d" % (r3[0], len(moved3)))
        with open(os.path.join(os.fsencode(sb.state), b"bad\xfe.log"), "wb") as f:
            f.write(b"x\n")
        r4, moved4, lost4 = run_checked(sb)
        out.append("non-UTF-8 log name: rc %d (%s)" % (r4[0], tail(r4, 120)))
        os.remove(os.path.join(os.fsencode(sb.state), b"bad\xfe.log"))
        if lost3 or lost4:
            bad.append("lost %s %s" % (lost3, lost4))
    finally:
        sb.close()
    record("F04", "ATTACK" if bad else "SAFE", "odd file names (outbox and logs)",
           "; ".join(out) + "; LOST: %s" % (bad or "none"))


# ---- F05 ---------------------------------------------------------------------------------------------------------
def f05():
    sb = new_sb()
    out, bad = [], []
    try:
        lim = {"SYNC_TEST_LOWER_LIMITS": "4000,10000"}
        sb.write("outbox/big.md", "b" * 5000 + "\n")
        for i in range(5):
            sb.write("outbox/part%d.md" % i, ("p%d" % i) * 1500 + "\n")
        r, moved, lost = run_checked(sb, env=lim)
        left = outbox_left(sb)
        out.append("run 1: rc %d, moved %d, left %s" % (r[0], len(moved), left))
        r2, moved2, lost2 = run_checked(sb, env=lim)
        out.append("run 2: rc %d, moved %d, left %s" % (r2[0], len(moved2), outbox_left(sb)))
        if lost or lost2 or "big.md" not in outbox_left(sb):
            bad.append("lost %s %s left %s" % (lost, lost2, outbox_left(sb)))
    finally:
        sb.close()
    record("F05", "ATTACK" if bad else "SAFE", "per-file limit and per-push budget",
           "; ".join(out) + "; LOST: %s" % (bad or "none"))


WRAP = r"""#!/bin/bash
# sandbox git wrapper: before the FIRST push of the report branch, run $WRAP_ACTION once
for a in "$@"; do
  if [ "$a" = push ] && [ -n "$WRAP_ACTION" ] && [ ! -e "$WRAP_FLAG" ]; then
    : > "$WRAP_FLAG"; /bin/bash -c "$WRAP_ACTION" >/dev/null 2>&1
  fi
done
exec /usr/bin/git "$@"
"""


def wrapper(sb):
    d = os.path.join(sb.tmp, "wrap")
    os.makedirs(d, exist_ok=True)
    p = os.path.join(d, "git")
    with open(p, "w") as f:
        f.write(WRAP)
    os.chmod(p, 0o755)
    return d


def py_action(sb, code):
    p = os.path.join(sb.tmp, "action_%d.py" % len(os.listdir(sb.tmp)))
    with open(p, "w") as f:
        f.write(code)
    return "%s %s" % (sys.executable, p)


ATTACKER_PY = r"""
import sys
sys.path.insert(0, %(deploy)r)
import importlib.util
spec = importlib.util.spec_from_file_location("ts", %(ts)r); ts = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ts)
class SB: pass
sb = SB(); sb.origin = %(origin)r; sb.tmp = %(tmp)r
sb.env = lambda: {"PATH": "/usr/bin:/bin", "HOME": %(home)r, "GIT_CONFIG_NOSYSTEM": "1"}
ts.push_entries(sb, %(entries)r, parent=%(parent)r)
"""


def attacker_action(sb, entries, parent=True):
    return py_action(sb, ATTACKER_PY % {"deploy": sb.deploy, "ts": os.path.join(KIT, "deploy", "test_sync.py"),
                                        "origin": sb.origin, "tmp": sb.tmp, "home": sb.home, "entries": entries,
                                        "parent": parent})


# ---- F06 ---------------------------------------------------------------------------------------------------------
def f06():
    out, bad = [], []
    # (a) the remote rejects the push (a server-side hook: 'remote rejected')
    sb = new_sb()
    try:
        hook = os.path.join(sb.origin, "hooks", "pre-receive")
        with open(hook, "w") as f:
            f.write("#!/bin/sh\necho 'protected branch: push declined' >&2\nexit 1\n")
        os.chmod(hook, 0o755)
        rels = replies(sb)
        r, moved, lost = run_checked(sb)
        out.append("(a) remote rejects: rc %d, moved %d, outbox kept %s" % (r[0], len(moved), all(
            os.path.isfile(os.path.join(sb.outbox, x)) for x in rels)))
        os.remove(hook)
        r2, moved2, lost2 = run_checked(sb)
        out.append("hook gone: rc %d, moved %d" % (r2[0], len(moved2)))
        if moved or lost or lost2 or len(moved2) != 2:
            bad.append("(a) %s %s %s" % (moved, lost, lost2))
    finally:
        sb.close()
    # (b) a concurrent fast-forward by somebody else between our commit and our push (non-ff, retry)
    sb = new_sb()
    try:
        d = wrapper(sb)
        act = attacker_action(sb, [("100644", "server_reports/other.md", b"other server\n")])
        rels = replies(sb)
        r, moved, lost = run_checked(sb, env={"PATH": d + ":/usr/bin:/bin", "WRAP_ACTION": act,
                                              "WRAP_FLAG": os.path.join(sb.tmp, "flag_b")})
        files = sb.origin_files()
        out.append("(b) concurrent ff push: rc %d, moved %d, other.md kept %s" % (r[0], len(moved),
                                                                             "server_reports/other.md" in files))
        if lost or r[0] != 0 or len(moved) != 2:
            bad.append("(b) rc %d %s %s" % (r[0], moved, lost))
    finally:
        sb.close()
    # (c) a concurrent force-push of an unrelated history during our push (re-based path)
    sb = new_sb()
    try:
        sb.write("outbox/zhao/old.md", "sent earlier\n")
        assert sb.run()[0] == 0
        d = wrapper(sb)
        act = attacker_action(sb, [("100644", "README.md", b"x\n"), ("100644", "server_reports/x.md", b"x\n")],
                              parent=False)
        rels = replies(sb)
        r, moved, lost = run_checked(sb, env={"PATH": d + ":/usr/bin:/bin", "WRAP_ACTION": act,
                                              "WRAP_FLAG": os.path.join(sb.tmp, "flag_c")})
        warned = "not on the remote branch any more" in (r[1] + r[2])
        out.append("(c) concurrent force-push: rc %d, moved %d, the earlier zhao/old.md named as gone: %s"
                   % (r[0], len(moved), warned))
        if lost or not warned:
            bad.append("(c) rc %d lost %s warned %s" % (r[0], lost, warned))
    finally:
        sb.close()
    record("F06", "ATTACK" if bad else "SAFE", "the push: rejected after the commit; concurrent ff; concurrent force-push",
           "; ".join(out) + "; wrong: %s" % (bad or "none"))


# ---- F07 ---------------------------------------------------------------------------------------------------------
def f07():
    out, notes = [], []
    import fcntl
    sb = new_sb()
    try:
        rels = replies(sb)
        lock = os.path.join(sb.state, "_sync", "lock")
        os.makedirs(os.path.dirname(lock), exist_ok=True)
        fh = open(lock, "a")
        fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        r, moved, lost = run_checked(sb)
        fh.close()
        out.append("second sync while one holds the lock: rc %d, moved %d" % (r[0], len(moved)))
        if r[0] != 7 or moved:
            notes.append("lock")
        # an outbox file appended to during the push
        d = wrapper(sb)
        target = os.path.join(sb.outbox, "zhao", "audit.md")
        act = "printf 'one more line\\n' >> '%s'" % target
        r, moved, lost = run_checked(sb, env={"PATH": d + ":/usr/bin:/bin", "WRAP_ACTION": act,
                                              "WRAP_FLAG": os.path.join(sb.tmp, "flag_1")})
        out.append("outbox file appended during the push: rc %d, moved %d, the changed file left: %s"
                   % (r[0], len(moved), os.path.isfile(target)))
        r2, moved2, lost2 = run_checked(sb)
        out.append("next run: rc %d, moved %d" % (r2[0], len(moved2)))
        if lost or lost2:
            notes.append("append lost %s %s" % (lost, lost2))
        # same size, same mtime (a writer within one timestamp tick, or one that restores the time)
        sb.write("outbox/zhao/same.md", "AAAA version one\n")
        act = py_action(sb, "import os\np=%r\nst=os.stat(p)\nopen(p,'w').write('BBBB version two\\n')\n"
                            "os.utime(p, ns=(st.st_atime_ns, st.st_mtime_ns))\n" % os.path.join(sb.outbox, "zhao", "same.md"))
        r3, moved3, lost3 = run_checked(sb, env={"PATH": d + ":/usr/bin:/bin", "WRAP_ACTION": act,
                                                 "WRAP_FLAG": os.path.join(sb.tmp, "flag_2")})
        out.append("rewritten with the same size and mtime during the push: rc %d, moved %d, LOST %s"
                   % (r3[0], len(moved3), lost3 or "none"))
        verdict = "NOTE" if lost3 else ("ATTACK" if notes else "SAFE")
    finally:
        sb.close()
    record("F07", verdict, "races on the server: lock; outbox file changed during the push",
           "; ".join(out) + "; other problems: %s (the same-size-same-mtime case is pre-existing: move_outbox compares "
                            "size and mtime only, not the bytes)" % (notes or "none"))


# ---- F08 ---------------------------------------------------------------------------------------------------------
def f08():
    sb = new_sb()
    try:
        sb.write(os.path.join(sb.deploy, "inbox", "005-uptime.md"),
                 "---\npriority: low\nneeds_owner: no\nexpires: never\n---\nuptime?\n")
        sb.commit_all("task 005")
        sb.git("push", "-q", "origin", TS.CODE_BRANCH)
        sb.write("outbox/inbox/005-uptime-reply.md", "---\nid: 005\nstatus: done\n---\nup\n")
        r, moved, lost = run_checked(sb)
        ri0 = sb.run("--inbox")
        # somebody with push access deletes the reply in an ordinary (fast-forward) commit
        env = dict(sb.env(), GIT_INDEX_FILE=os.path.join(sb.tmp, "del.index"))
        tip = sb.git("rev-parse", "server-sync", cwd=sb.origin)
        subprocess.run(["git", "read-tree", tip], cwd=sb.origin, env=env, check=True)
        subprocess.run(["git", "rm", "-q", "--cached", "server_reports/inbox/005-uptime-reply.md"], cwd=sb.origin,
                       env=env, check=True, stdout=subprocess.PIPE)
        tree = subprocess.run(["git", "write-tree"], cwd=sb.origin, env=env, stdout=subprocess.PIPE,
                              check=True).stdout.decode().strip()
        c = subprocess.run(["git", "-c", "user.name=server-bot", "-c", "user.email=server-bot@localhost", "commit-tree",
                            tree, "-p", tip, "-m", "server-sync: status"], cwd=sb.origin, env=env,
                           stdout=subprocess.PIPE, check=True).stdout.decode().strip()
        sb.git("update-ref", "refs/heads/server-sync", c, cwd=sb.origin)
        r2 = sb.run()
        ri = sb.run("--inbox")
        runnable = [l for l in ri[1].splitlines() if l.startswith("RUNNABLE_WITHOUT_OWNER")]
        pend = [l.split()[1] for l in ri[1].splitlines() if l.strip().startswith("PENDING ")]
        sync_md = sb.origin_show("server_reports/status/sync.md")
        reopened = runnable == ["RUNNABLE_WITHOUT_OWNER: 1"]
        record("F08", "RESIDUAL" if reopened else "SAFE",
               "boundary (a): a foreign fast-forward commit deletes a delivered task reply",
               "first sync rc %d, --inbox before: %s; after the deletion: sync rc %d, warning 'did not make' printed: %s, "
               "in sync.md: %s; --inbox: PENDING %s, %s (each such push re-opens the task once for the unattended run; "
               "the reply is in outbox_sent only)"
               % (r[0], [l for l in ri0[1].splitlines() if l.startswith("RUNNABLE")], r2[0],
                  "did not make" in (r2[1] + r2[2]), "did not make" in sync_md, pend or "none", runnable))
    finally:
        sb.close()


# ---- F09 ---------------------------------------------------------------------------------------------------------
def f09():
    sb = new_sb(first=False)
    out, bad = [], []
    try:
        sb.write(".hidden.log", "hidden\n")
        sb.write("logs/.dot.log", "dot\n")
        sb.write(".cache/x.json", "{}\n")
        sb.write(".state_x.json", "{}\n")
        sb.write("state_.json", "{}\n")
        sb.write("whales/.digest.png", TS.png_bytes())
        sb.write("trades_.csv", "a\n")
        sb.write("outbox/.draft.md", "draft\n")
        sb.write("outbox/.dir/a.md", "a\n")
        p = sb.write("outbox/run.sh", "#!/bin/sh\necho hi\n")
        os.chmod(p, 0o755)
        p2 = sb.write("outbox/private.md", "only me\n")
        os.chmod(p2, 0o600)
        sb.write("outbox/README.md", "readme in the outbox\n")
        sb.write("outbox/x/agents.MD", "x\n")
        sb.write("outbox/server_reports/inner.md", "inner\n")
        os.umask(0o077)
        r1, moved1, lost1 = run_checked(sb)
        r2, moved2, lost2 = run_checked(sb)
        sb.write("outbox/later.md", "later\n")
        r3, moved3, lost3 = run_checked(sb)
        os.umask(0o022)
        tree = sb.git("ls-tree", "-r", "server-sync", cwd=sb.origin).splitlines()
        modes = set(l.split()[0] for l in tree)
        names = [l.split("\t", 1)[1] for l in tree]
        foreign = [n for n in names if SR.report_path_foreign(n)]
        out.append("three runs: rc %d, %d, %d; modes on the branch %s; foreign by the rule: %s; left in the outbox %s"
                   % (r1[0], r2[0], r3[0], sorted(modes), foreign or "none", outbox_left(sb)))
        if r1[0] or r2[0] or r3[0] or foreign or modes != {"100644"} or lost1 or lost2 or lost3:
            bad.append("rc %d %d %d foreign %s modes %s" % (r1[0], r2[0], r3[0], foreign, modes))
    finally:
        sb.close()
    record("F09", "ATTACK" if bad else "SAFE", "exit-10 false positives on the kit's own files (dot names, modes, umask 077)",
           "; ".join(out) + "; wrong: %s" % (bad or "none"))


def plant_tree(sb, name):
    """push access: server_reports/<name>/config built with mktree (update-index refuses names git calls invalid)"""
    env = dict(sb.env(), GIT_AUTHOR_NAME="a", GIT_AUTHOR_EMAIL="a@a", GIT_COMMITTER_NAME="a", GIT_COMMITTER_EMAIL="a@a")

    def g(*a, **kw):
        return subprocess.run(["git"] + list(a), cwd=sb.origin, env=env, input=kw.get("data"), stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, check=True).stdout.decode().strip()
    tip = g("rev-parse", "server-sync")
    blob = g("hash-object", "-w", "--stdin", data=b"x\n")
    sub = g("mktree", data=("100644 blob %s\tconfig\n" % blob).encode())
    sr2 = g("mktree", data=(g("ls-tree", tip + ":server_reports") + "\n040000 tree %s\t%s\n" % (sub, name)).encode())
    root = "\n".join(l for l in g("ls-tree", tip).splitlines() if not l.endswith("\tserver_reports"))
    root += "\n040000 tree %s\tserver_reports\n" % sr2
    g("update-ref", "refs/heads/server-sync", g("commit-tree", g("mktree", data=root.encode()), "-p", tip, "-m", "x"))


# ---- F10 ---------------------------------------------------------------------------------------------------------
def f10():
    out = []
    worst = "SAFE"
    for label, entries in [
            ("GIT~1/config", [("100644", "server_reports/GIT~1/config", b"x\n")]),
            ("backslash", [("100644", "server_reports/a\\b.md", b"x\n")]),
            ("colon", [("100644", "server_reports/a:b.md", b"x\n")]),
            ("newline", [("100644", "server_reports/a\nb.md", b"x\n")]),
            ("folder at the reply's name", [("100644", "server_reports/inbox/005-uptime-reply.md/x.md", b"x\n")]),
            ("file at the inbox folder", [("100644", "server_reports/inbox", b"x\n")]),
            ("git~1 (NTFS short name of .git; git itself refuses to check it out)", "git~1"),
            ("con.md / aux", [("100644", "server_reports/con.md", b"x\n"), ("100644", "server_reports/aux", b"x\n")])]:
        sb = new_sb()
        try:
            try:
                if isinstance(entries, str):
                    plant_tree(sb, entries)
                else:
                    push_entries(sb, entries)
            except AssertionError as e:
                out.append("%s: git refused to build it (%s)" % (label, str(e)[:60]))
                continue
            sb.write("outbox/inbox/005-uptime-reply.md", "---\nid: 005\n---\nup\n")
            r, moved, lost = run_checked(sb)
            r2, moved2, lost2 = run_checked(sb)
            files = sb.origin_files()
            out.append("%s: rc %d (%s), moved %d; again rc %d" % (label, r[0], tail(r, 90), len(moved), r2[0]))
            if lost or lost2:
                worst = "ATTACK"
            elif r[0] not in (0, 10) and worst == "SAFE":
                worst = "NOTE"
        finally:
            sb.close()
    record("F10", worst, "entries that are not foreign by the rule but odd (push access)",
           "; ".join(out) + " (exit 1 instead of 10 is availability with push access: loud, nothing lost)")


# ---- F11 ---------------------------------------------------------------------------------------------------------
def f11():
    out = []
    worst = "SAFE"
    fix = getattr(SR, "LOCAL_REPORT_BRANCH_FIX", None)
    for label in ("as printed", "folder missing", "worktree locked (interrupted 'worktree add')", "run from the repo top"):
        sb = new_sb()
        try:
            push_entries(sb, [("100644", "CLAUDE.md", b"rules\n")], git_dir=sb.repo)
            sb.write("outbox/keep.md", "keep\n")
            r = sb.run()
            line = [l for l in r[2].splitlines() if "TAMPERING" in l]
            printed = fix in r[2] if fix else False
            if label == "folder missing":
                shutil.rmtree(sb.worktree)
            elif label.startswith("worktree locked"):
                wtd = os.path.join(sb.repo, ".git", "worktrees", "worktree")
                with open(os.path.join(wtd, "locked"), "w") as f:
                    f.write("initializing\n")
            cwd = sb.repo if label == "run from the repo top" else sb.trading
            p = subprocess.run(["bash", "-c", fix], cwd=cwd, env=sb.env(), stdout=subprocess.PIPE,
                               stderr=subprocess.PIPE, timeout=60)
            r2, moved, lost = run_checked(sb)
            files = sb.origin_files()
            ok = r2[0] == 0 and "server_reports/keep.md" in files and "CLAUDE.md" not in files
            out.append("%s: printed %s, command rc %d (%s), then sync rc %d%s" % (
                label, printed, p.returncode, (p.stderr.decode("utf-8", "replace").strip().splitlines() or [""])[-1][:90],
                r2[0], "" if ok else " (" + tail(r2, 90) + ")"))
            if lost or "CLAUDE.md" in files:
                worst = "ATTACK"
            elif not ok and worst == "SAFE":
                worst = "NOTE"
        finally:
            sb.close()
    record("F11", worst, "the local command of D13", "; ".join(out))


def main():
    if hasattr(os, "geteuid") and os.geteuid() == 0:
        sys.exit("run this as an unprivileged user, not as root")
    if not TS.CAN_SIGN:
        sys.exit("needs ssh-keygen and git 2.34+")
    print("kit: %s" % KIT)
    for f in (f01, f02, f03, f04, f05, f06, f07, f08, f09, f10, f11):
        if ONLY and f.__name__.upper() not in ONLY:
            continue
        try:
            f()
        except Exception as e:                   # one broken scenario must not hide the others
            import traceback
            traceback.print_exc()
            record(f.__name__.upper(), "ERROR", "scenario failed", "%s: %s" % (e.__class__.__name__, e))
    counts = {}
    for _sid, v in RESULTS:
        counts[v] = counts.get(v, 0) + 1
    print("SUMMARY " + " ".join("%s=%d" % kv for kv in sorted(counts.items())))


if __name__ == "__main__":
    main()
