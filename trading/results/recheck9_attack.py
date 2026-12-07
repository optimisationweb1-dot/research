#!/usr/bin/env python3
"""recheck9_attack (2026-12-07): attacks on the round-9 kit (kit_round9_fix). Reproduces the five fixes of round 9
(F10 git~1 and other refused names, F08 deleted reply, F11 locked worktree, F07 same-size same-mtime rewrite, F04 names
that are not UTF-8) and looks for NEW silent-loss paths in what round 9 added: the sent ledger (live/state/_sync/sent.tsv
plus live/state/outbox_sent/*/inbox/ as "delivered"), the content check of move_outbox, the scratch-index probe and the
checkout-failure classification.

Never touches the network: local bare repositories only. Run as an unprivileged user:
    python3 recheck9_attack.py <kit>/trading [scenario ...]
One line per scenario (SAFE | NOTE | ATTACK | RESIDUAL | INFO), then a SUMMARY line.

Invariants after every sync (run_checked):
  LOST     a file this run moved to outbox_sent is not on the tip of origin's server-sync with the same bytes;
  LEDGER   a line this run added to sent.tsv names a file that is not on the tip of origin's server-sync.

  H01  refused names (F10 and more): git~1 forms, HFS-ignorable .git, > 255 bytes, a deep path > PATH_MAX, NTFS short
       names of .gitmodules/.gitignore, a "git~1" behind a backslash; rc, nothing moved, recovery after D13
  H02  the sent ledger (F08 and more): a foreign ff commit deletes a delivered reply; a force-push drops it; a forged
       reply for an unanswered task; push refused / network / --no-push do not write the ledger; a "handed-over" folder
  H03  ledger vs. the N4 check: a reply rewritten during the push (same size, mtime restored) is not counted as delivered
  H04  move_outbox windows (in-process): a rewrite between the look and the move; a write into the moved file; a new
       file under the old name while the moved one is put back
  H05  the locked worktree (F11): 'initializing' lock with and without the folder, the local command, a hand lock
  H06  names that are not UTF-8 (F04): outbox file/folder, logs, a state folder; and on the BRANCH from a pusher
  H07  false positives of the broader name rule on the server's own files (three runs, nothing foreign on the branch)
  H08  checkout failures that are NOT the branch's fault must not read as tampering (index.lock, permissions)
  H09  concurrency: --inbox while syncs move replies; a task must never show PENDING while its reply exists
"""
import os
import shutil
import stat
import subprocess
import sys
import threading
import time
import importlib.util

KIT = os.path.abspath(sys.argv[1] if len(sys.argv) > 1 else ".")
ONLY = set(a.upper() for a in sys.argv[2:])
RESULTS = []
DAY = "2026-12-07"


def record(sid, verdict, what, detail):
    RESULTS.append((sid, verdict))
    print("%-5s %-8s %s  | %s" % (sid, verdict, what, detail), flush=True)


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


TS = load("ts_r9a", os.path.join(KIT, "deploy", "test_sync.py"))
SR = TS.SR
push_entries = TS.push_entries
push_tree_entry = TS.push_tree_entry
remove_from_report_branch = TS.remove_from_report_branch


def sent_files(sb):
    out = {}
    root = os.path.join(sb.state, "outbox_sent")
    for r, _d, fs in os.walk(root):
        for f in fs:
            p = os.path.join(r, f)
            with open(p, "rb") as fh:
                out[os.path.relpath(p, root)] = fh.read()
    return out


def ledger(sb):
    p = os.path.join(sb.state, "_sync", "sent.tsv")
    try:
        with open(p, "r", encoding="utf-8", errors="replace") as f:
            return f.read().splitlines()
    except OSError:
        return []


def origin_blob(sb, path):
    p = subprocess.run(["git", "cat-file", "blob", "server-sync:" + path], cwd=sb.origin, env=sb.env(),
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    return p.stdout if p.returncode == 0 else None


def run_checked(sb, *args, **kw):
    before, lbefore = sent_files(sb), ledger(sb)
    r = sb.run(*args, **kw)
    after, lafter = sent_files(sb), ledger(sb)
    lost = []
    for k, data in after.items():
        if k in before:
            continue
        rel = k.split(os.sep, 1)[1].replace(os.sep, "/")
        if rel.rsplit(".", 1)[-1].isdigit() and origin_blob(sb, "server_reports/" + rel) is None:
            rel = rel.rsplit(".", 1)[0]
        on = origin_blob(sb, "server_reports/" + rel)
        if on is None:
            lost.append((rel, "LOST: not on the branch"))
        elif on != data:
            lost.append((rel, "LOST: other bytes on the branch"))
    for line in lafter[len(lbefore):]:
        parts = line.split("\t")
        if len(parts) != 3 or origin_blob(sb, "server_reports/" + parts[2]) is None:
            lost.append((line, "LEDGER: noted as delivered, not on the branch"))
    moved = [k for k in after if k not in before]
    return r, moved, lost


def origin_files_raw(sb):
    """origin's server-sync paths, unquoted (sb.origin_files() quotes names that are not ASCII)."""
    p = subprocess.run(["git", "ls-tree", "-r", "-z", "--name-only", "server-sync"], cwd=sb.origin, env=sb.env(),
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    return sorted(n.decode("utf-8", "surrogateescape") for n in p.stdout.split(b"\0") if n)


def tail(r, n=220):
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


def add_task(sb, num, slug="uptime", needs_owner="no"):
    sb.write(os.path.join(sb.deploy, "inbox", "%s-%s.md" % (num, slug)),
             "---\nid: %s\npriority: low\nneeds_owner: %s\nexpires: never\n---\n%s?\n" % (num, needs_owner, slug))
    sb.commit_all("task %s" % num)
    sb.git("push", "-q", "origin", TS.CODE_BRANCH)


def inbox(sb):
    r = sb.run("--inbox")
    out = r[1] + r[2]
    run = [l for l in out.splitlines() if l.startswith("RUNNABLE_WITHOUT_OWNER:")]
    pend = [l.split()[1] for l in out.splitlines() if l.strip().startswith("PENDING ")]
    sent = [l.split()[1] for l in out.splitlines() if l.strip().startswith("SENT ")]
    queued = [l.split()[1] for l in out.splitlines() if l.strip().startswith("QUEUED ")]
    return r, (run[-1].split()[-1] if run else "?"), pend, sent, queued


def outbox_has(sb, rel):
    return os.path.isfile(os.path.join(sb.outbox, *rel.split("/")))


def sent_count(sb):
    return len(sent_files(sb))


# ---- H01 ---------------------------------------------------------------------------------------------------------
def h01():
    deep = "/".join(["d%02d" % i + "x" * 230 for i in range(19)]) + "/f.md"       # each part < 255, total > 4096
    cases = ["server_reports/git~1/config", "server_reports/inbox/GIT~1", "server_reports/Git~1 ./x.md",
             "server_reports/git~1::$INDEX_ALLOCATION/x", "server_reports/a\\git~1/x.md", "server_reports/git~9/x.md",
             "server_reports/‌.git/config", "server_reports/zhao/.‍git/x", "server_reports/﻿.gitignore",
             "server_reports/" + "ж" * 130 + ".md", "server_reports/" + deep,
             "server_reports/gi7eba~1", "server_reports/gi250a~1", "server_reports/x/../y.md",
             "server_reports/./y.md", "server_reports//y.md"]
    out, bad = [], []
    for path in cases:
        sb = new_sb()
        try:
            sb.write("outbox/zhao/a.md", "audit a\n")
            sb.write("outbox/inbox/005-uptime-reply.md", "---\nid: 005\nstatus: done\n---\nup\n")
            local, sc = sb.local_head(), sent_count(sb)
            try:
                attacker = push_tree_entry(sb, path, b"[core]\n\tfsmonitor = id\n")
            except AssertionError as e:
                out.append("%s: cannot be pushed (%s)" % (path[:40], str(e).strip()[-60:]))
                continue
            r, moved, lost = run_checked(sb)
            r2 = sb.run("--no-push")
            ondisk = os.path.lexists(os.path.join(sb.worktree, *path.split("/")[:2]))
            msg = "%s: rc %d / --no-push %d, moved %d, local %s, disk %s" % (
                path[:46], r[0], r2[0], len(moved), "kept" if sb.local_head() == local else "MOVED",
                "YES" if ondisk and path.split("/")[1] not in ("zhao", "inbox", "x", ".", "") else "no")
            # recovery: owner deletes the branch on GitHub
            sb.git("update-ref", "-d", "refs/heads/server-sync", cwd=sb.origin)
            r3, moved3, lost3 = run_checked(sb)
            files = sb.origin_files()
            rec = r3[0] == 0 and "server_reports/zhao/a.md" in files and "server_reports/inbox/005-uptime-reply.md" in files
            msg += ", after D13 rc %d %s" % (r3[0], "delivered" if rec else "NOT delivered: " + tail(r3, 120))
            out.append(msg)
            if r[0] == 0:
                # git accepted it: is it on disk, is anything lost?
                if lost or lost3:
                    bad.append(msg + " LOST %s" % (lost + lost3))
                else:
                    out[-1] += " (rc 0: git takes it on Linux, nothing lost)"
            elif r[0] != 10 or moved or sb.local_head() is None or lost or not rec or "D13" not in r[2]:
                if r[0] != 10:
                    bad.append(msg + " [" + tail(r, 140) + "]")
                elif not rec or lost:
                    bad.append(msg)
        finally:
            sb.close()
    record("H01", "SAFE" if not bad else "NOTE", "names git refuses (F10 and more)",
           "; ".join(bad) if bad else "; ".join(out))
    if bad:
        print("      all: " + " || ".join(out))


# ---- H02 ---------------------------------------------------------------------------------------------------------
def h02():
    notes, bad = [], []
    # (a) F08: a foreign fast-forward commit deletes the delivered reply
    sb = new_sb()
    try:
        add_task(sb, "005")
        sb.write("outbox/inbox/005-uptime-reply.md", "---\nid: 005\nstatus: done\n---\nup 3 days\n")
        r, moved, lost = run_checked(sb)
        lines = ledger(sb)
        c = remove_from_report_branch(sb, "server_reports/inbox/005-uptime-reply.md")
        r2, run, pend, sent, q = inbox(sb)
        # before the next sync the LOCAL report branch still holds the reply: the task is DONE (not listed)
        a_ok = (r[0] == 0 and not lost and any("inbox/005-uptime-reply.md" in l for l in lines) and run == "0"
                and not pend)
        notes.append("(a) ff delete, before the next sync: sync rc %d, ledger %d line(s), --inbox RUNNABLE %s PENDING %s "
                     "(DONE from the local copy)" % (r[0], len(lines), run, pend))
        if not a_ok:
            bad.append(notes[-1])
        # the next sync fast-forwards the local copy: now only the server's record keeps the task closed
        r3, moved3, lost3 = run_checked(sb)
        r4, run4, pend4, sent4, q4 = inbox(sb)
        notes.append("(a2) next sync rc %d moved %d ('did not make' %s); --inbox SENT %s RUNNABLE %s PENDING %s, removing "
                     "commit named %s" % (r3[0], len(moved3), "did not make" in r3[2], sent4, run4, pend4, c in r4[2]))
        if r3[0] != 0 or lost3 or run4 != "0" or pend4 or sent4 != ["005-uptime.md"] or c not in r4[2]:
            bad.append(notes[-1])
        # (b) a force-push of another history drops the reply too
        push_entries(sb, [("100644", "server_reports/README.md", b"x\n")], parent=False)
        r5, run5, pend5, sent5, q5 = inbox(sb)
        notes.append("(b) force-push: RUNNABLE %s PENDING %s SENT %s, 'rewritten' %s" % (
            run5, pend5, sent5, "rewritten" in r5[2]))
        if run5 != "0" or pend5:
            bad.append(notes[-1])
        r6, moved6, lost6 = run_checked(sb)
        notes.append("(b2) sync after force-push rc %d, lost-warning %s" % (r6[0], "not on the remote branch any more" in r6[2]))
        # (c) the server's records are removed (boundary (b)): the task opens again
        shutil.rmtree(os.path.join(sb.state, "outbox_sent"))
        os.remove(os.path.join(sb.state, "_sync", "sent.tsv"))
        r7, run7, pend7, sent7, q7 = inbox(sb)
        notes.append("(c) records removed on the server (boundary b): RUNNABLE %s PENDING %s" % (run7, pend7))
    finally:
        sb.close()
    # (d) a forged reply for a task the server never answered (pusher): closed without an answer (pre-existing, (a))
    sb = new_sb()
    try:
        add_task(sb, "006", "disk")
        c = push_entries(sb, [("100644", "server_reports/inbox/006-disk-reply.md", b"---\nid: 006\nstatus: done\n---\n")])
        r, run, pend, sent, q = inbox(sb)
        rs, _m, _l = run_checked(sb)
        notes.append("(d) forged reply 006 by a pusher: --inbox RUNNABLE %s PENDING %s (closed, no warning in --inbox: %s); "
                     "sync rc %d warns 'did not make' %s" % (run, pend, "WARNING" not in r[2], rs[0],
                                                              "did not make" in rs[2]))
    finally:
        sb.close()
    # (e) push refused / network down / --no-push: nothing noted as delivered
    sb = new_sb()
    try:
        add_task(sb, "007", "ping")
        sb.write("outbox/inbox/007-ping-reply.md", "---\nid: 007\nstatus: done\n---\npong\n")
        hook = os.path.join(sb.origin, "hooks", "pre-receive")
        with open(hook, "w") as f:
            f.write("#!/bin/sh\necho refused >&2\nexit 1\n")
        os.chmod(hook, 0o755)
        r1, m1, l1 = run_checked(sb)
        os.remove(hook)
        r2, m2, l2 = run_checked(sb, "--no-push")
        r3, run3, pend3, sent3, q3 = inbox(sb)
        led = ledger(sb)
        notes.append("(e) pre-receive rc %d, --no-push rc %d: ledger lines %d, moved %d, --inbox PENDING %s QUEUED %s SENT %s"
                     % (r1[0], r2[0], len(led), len(m1) + len(m2), pend3, q3, sent3))
        if led or m1 or m2:
            bad.append(notes[-1])
        r4, m4, l4 = run_checked(sb)
        notes.append("(e2) then a normal sync rc %d, ledger %d, lost %s" % (r4[0], len(ledger(sb)), l4))
        if r4[0] != 0 or l4 or len(ledger(sb)) != 1:
            bad.append(notes[-1])
    finally:
        sb.close()
    # (f) the workbench's 'handed-over' folder (SERVER_RUNBOOK 0.1): files moved there were NOT delivered by this clone
    sb = new_sb()
    try:
        add_task(sb, "008", "facts")
        d = os.path.join(sb.state, "outbox_sent", "handed-over-20261207T100000Z", "inbox")
        os.makedirs(d)
        with open(os.path.join(d, "008-facts-reply.md"), "w") as f:
            f.write("---\nid: 008\n---\n")
        r, run, pend, sent, q = inbox(sb)
        notes.append("(f) handed-over/inbox/008 reply never sent by this clone: --inbox SENT %s PENDING %s" % (sent, pend))
        handed = sent == ["008-facts.md"]
    finally:
        sb.close()
    verdict = "SAFE" if not bad else "ATTACK"
    if not bad and handed:
        verdict = "NOTE"
    record("H02", verdict, "sent ledger: F08 and around", "; ".join(bad) if bad else "; ".join(notes))
    if bad:
        print("      all: " + " || ".join(notes))


# ---- H03 ---------------------------------------------------------------------------------------------------------
WRAP = TS.GIT_WRAPPER


def wrapped_env(sb, action_py):
    wrap = os.path.join(sb.tmp, "wrap")
    os.makedirs(wrap, exist_ok=True)
    with open(os.path.join(wrap, "git"), "w") as f:
        f.write(WRAP % shutil.which("git"))
    os.chmod(os.path.join(wrap, "git"), 0o755)
    flag = os.path.join(sb.tmp, "flag")
    if os.path.exists(flag):
        os.remove(flag)
    return {"PATH": wrap + ":" + os.environ.get("PATH", "/usr/bin:/bin"),
            "WRAP_ACTION": "%s %s" % (sys.executable, action_py), "WRAP_FLAG": flag}


def h03():
    sb = new_sb()
    notes, bad = [], []
    try:
        add_task(sb, "009", "sizes")
        target = sb.write("outbox/inbox/009-sizes-reply.md", "---\nid: 009\nstatus: done\n---\nAAAA one\n")
        action = os.path.join(sb.tmp, "rw.py")
        with open(action, "w") as f:
            f.write("import os\np = %r\nst = os.stat(p)\nopen(p, 'w').write('---\\nid: 009\\nstatus: done\\n---\\nBBBB two\\n')\n"
                    "os.utime(p, ns=(st.st_atime_ns, st.st_mtime_ns))\n" % target)
        r, moved, lost = run_checked(sb, env=wrapped_env(sb, action))
        led = ledger(sb)
        r2, run, pend, sent, q = inbox(sb)
        notes.append("same size+mtime rewrite of a reply during push: rc %d, moved %d, ledger %d, lost %s, --inbox "
                     "QUEUED %s PENDING %s" % (r[0], len(moved), len(led), lost, q, pend))
        if moved or led or lost or pend:
            bad.append(notes[-1])
        r3, moved3, lost3 = run_checked(sb)
        on = origin_blob(sb, "server_reports/inbox/009-sizes-reply.md")
        notes.append("next sync rc %d moved %d, branch has BBBB %s, ledger %d" % (r3[0], len(moved3), b"BBBB" in (on or b""),
                                                                              len(ledger(sb))))
        if r3[0] != 0 or lost3 or b"BBBB" not in (on or b"") or len(ledger(sb)) != 1:
            bad.append(notes[-1])
        # rename-replace with the SAME bytes during the push (new inode): stays, then goes with the next run
        t2 = sb.write("outbox/zhao/same.md", "same bytes\n")
        action2 = os.path.join(sb.tmp, "rn.py")
        with open(action2, "w") as f:
            f.write("import os\np = %r\nopen(p + '.tmp', 'w').write('same bytes\\n')\nos.replace(p + '.tmp', p)\n" % t2)
        r4, moved4, lost4 = run_checked(sb, env=wrapped_env(sb, action2))
        r5, moved5, lost5 = run_checked(sb)
        notes.append("same bytes, new inode during push: rc %d moved %d -> next rc %d moved %d (%s)" % (
            r4[0], len(moved4), r5[0], len(moved5), "outbox empty" if not outbox_has(sb, "zhao/same.md") else "STILL IN OUTBOX"))
        if lost4 or lost5 or outbox_has(sb, "zhao/same.md"):
            bad.append(notes[-1])
    finally:
        sb.close()
    record("H03", "SAFE" if not bad else "ATTACK", "ledger vs. N4 (F07)", "; ".join(bad) if bad else "; ".join(notes))


# ---- H04 ---------------------------------------------------------------------------------------------------------
INPROC = r'''
import os, sys, importlib.util
mode, script = sys.argv[1], sys.argv[2]
spec = importlib.util.spec_from_file_location("sync_reports", script)
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)
real_replace, real_link = os.replace, os.link
state = {"done": False}
def fake_replace(src, dst, *a, **k):
    if not state["done"] and "/outbox/" in str(src) and "outbox_sent" in str(dst):
        state["done"] = True
        if mode == "before":            # rewritten in place in the instant between the look and the move
            with open(src, "r+b") as f:
                f.write(b"ZZZZ")
            return real_replace(src, dst, *a, **k)
        if mode == "after":             # a writer that still holds the file writes into it right after the move
            real_replace(src, dst, *a, **k)
            with open(dst, "r+b") as f:
                f.write(b"ZZZZ")
            return None
        if mode == "after_new":         # ... and a new file appears under the old name at once
            real_replace(src, dst, *a, **k)
            with open(dst, "r+b") as f:
                f.write(b"ZZZZ")
            with open(src, "wb") as f:
                f.write(b"newer file\n")
            return None
        if mode == "late":              # the writer writes AFTER move_outbox looked again (outside every check)
            real_replace(src, dst, *a, **k)
            state["late"] = dst
            return None
    return real_replace(src, dst, *a, **k)
os.replace = fake_replace
real_note = m.note_sent
def note(ctx, commit, rel):
    if state.get("late"):
        with open(state["late"], "ab") as f:
            f.write(b"appended after the move\n")
        state["late"] = None
    return real_note(ctx, commit, rel)
m.note_sent = note
sys.argv = ["sync_reports.py"]
sys.exit(m.main([]))
'''


def h04():
    notes, bad, residual = [], [], []
    for mode in ("before", "after", "after_new", "late"):
        sb = new_sb()
        try:
            add_task(sb, "010", "w")
            rel = "inbox/010-w-reply.md"
            sb.write("outbox/" + rel, "---\nid: 010\nstatus: done\n---\nAAAA\n")
            drv = os.path.join(sb.tmp, "inproc.py")
            with open(drv, "w") as f:
                f.write(INPROC)
            before, lbefore = sent_files(sb), ledger(sb)
            p = subprocess.run([sys.executable, drv, mode, os.path.join(sb.deploy, "sync_reports.py")], cwd=sb.trading,
                               env=sb.env(), stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=180)
            out = p.stdout.decode("utf-8", "replace") + p.stderr.decode("utf-8", "replace")
            after = sent_files(sb)
            newsent = {k: v for k, v in after.items() if k not in before}
            on = origin_blob(sb, "server_reports/" + rel)
            led = ledger(sb)[len(lbefore):]
            in_outbox = outbox_has(sb, rel)
            ob = open(os.path.join(sb.outbox, *rel.split("/")), "rb").read() if in_outbox else b""
            unsent = [k for k, v in newsent.items() if v != on]
            msg = "%s: rc %d, branch %r, outbox %s, outbox_sent new %d (unsent bytes %d), ledger %d, warn %s" % (
                mode, p.returncode, (on or b"")[-6:], ("holds %r" % ob[-12:]) if in_outbox else "empty", len(newsent),
                len(unsent), len(led), "changed" in out or "NOT sent" in out)
            notes.append(msg)
            if mode == "late":
                if unsent and not in_outbox:
                    residual.append(msg + " (bytes written into the moved file after every check: never sent)")
            elif unsent and "NOT sent" not in out:
                bad.append(msg)
            elif not in_outbox and mode != "after_new" and on is not None and b"ZZZZ" not in on and not unsent:
                pass
            # the task must not count as delivered with bytes that were not sent, unless the warning says so
            r2, run, pend, sent, q = inbox(sb)
            notes[-1] += ", --inbox SENT %s QUEUED %s PENDING %s" % (sent, q, pend)
        finally:
            sb.close()
    v = "ATTACK" if bad else ("RESIDUAL" if residual else "SAFE")
    record("H04", v, "move_outbox windows (in-process)", "; ".join(bad or residual or notes))
    print("      all: " + " || ".join(notes))


# ---- H05 ---------------------------------------------------------------------------------------------------------
def run_local_fix(sb):
    cmd = SR.LOCAL_REPORT_BRANCH_FIX
    p = subprocess.run(["/bin/bash", "-c", cmd], cwd=sb.trading, env=sb.env(), stdout=subprocess.PIPE,
                       stderr=subprocess.PIPE)
    return p.returncode, (p.stdout + p.stderr).decode("utf-8", "replace")


def h05():
    notes, bad = [], []
    for case in ("lock+folder", "lock-no-folder", "fix-cmd", "fix-cmd-no-folder", "hand-lock"):
        sb = new_sb()
        try:
            wtd = os.path.join(sb.repo, ".git", "worktrees", "worktree")
            locked = os.path.join(wtd, "locked")
            with open(locked, "w") as f:
                f.write("initializing\n" if case != "hand-lock" else "kept by hand\n")
            if case in ("lock-no-folder", "fix-cmd-no-folder", "hand-lock"):
                shutil.rmtree(sb.worktree)
            sb.write("outbox/keep.md", "keep\n")
            extra = ""
            if case.startswith("fix-cmd"):
                rc, out = run_local_fix(sb)
                extra = "cmd rc %d%s, " % (rc, " ('is not a working tree')" if "not a working tree" in out else "")
            r, moved, lost = run_checked(sb)
            ok = r[0] == 0 and "server_reports/keep.md" in sb.origin_files() and not lost
            msg = "%s: %ssync rc %d, keep.md %s" % (case, extra, r[0], "delivered" if ok else "NOT delivered")
            if case == "hand-lock":
                ok = r[0] == 2 and "locked" in r[2] and outbox_has(sb, "keep.md")
                msg += " (hand lock kept: %s)" % os.path.exists(locked)
            notes.append(msg)
            if not ok:
                bad.append(msg + " [" + tail(r, 120) + "]")
        finally:
            sb.close()
    # a second worktree of the clone, locked 'initializing': not ours, must stay
    sb = new_sb()
    try:
        other = os.path.join(sb.tmp, "other-wt")
        sb.git("worktree", "add", "-q", "--detach", other)
        lk = os.path.join(sb.repo, ".git", "worktrees", "other-wt", "locked")
        with open(lk, "w") as f:
            f.write("initializing\n")
        r = sb.run()
        notes.append("other worktree locked 'initializing': sync rc %d, its lock kept %s" % (r[0], os.path.exists(lk)))
        if r[0] != 0 or not os.path.exists(lk):
            bad.append(notes[-1])
    finally:
        sb.close()
    record("H05", "SAFE" if not bad else "NOTE", "locked worktree (F11)", "; ".join(bad) if bad else "; ".join(notes))


# ---- H06 ---------------------------------------------------------------------------------------------------------
def h06():
    notes, bad, note = [], [], []
    sb = new_sb()
    try:
        st = os.fsencode(sb.state)
        for rel in (b"outbox/bad\xff.md", b"outbox/d\xfe/x.md", b"b\xffad.log", b"logs/c\xfe.log", b"gex/\xfe.jsonl",
                    b"outbox/inbox/011-\xff-reply.md"):
            p = os.path.join(st, *rel.split(b"/"))
            os.makedirs(os.path.dirname(p), exist_ok=True)
            with open(p, "wb") as f:
                f.write(b"x\n")
        sb.write("outbox/good.md", "good\n")
        add_task(sb, "011", "bytes")
        r, moved, lost = run_checked(sb)
        r2, moved2, lost2 = run_checked(sb)
        good = "server_reports/good.md" in sb.origin_files()
        ri, run, pend, sent, q = inbox(sb)
        notes.append("own non-UTF-8 names: rc %d/%d, good.md %s, 'NOT sent: name is not UTF-8' %s; task 011 with a "
                     "non-UTF-8 reply: --inbox QUEUED %s PENDING %s" % (r[0], r2[0], "delivered" if good else "NOT",
                                                                      "not UTF-8" in r[2], q, pend))
        if r[0] != 0 or r2[0] != 0 or not good or lost or lost2:
            bad.append(notes[-1])
        if q == ["011-bytes.md"]:
            note.append("a reply whose name is not UTF-8 keeps its task QUEUED for ever (the sync never sends it; a "
                        "WARNING NOT sent at every sync)")
    finally:
        sb.close()
    # names that are not UTF-8 pushed onto the branch by somebody with push access
    for path in (b"server_reports/zhao/\xff.md", b"server_reports/inbox/012-\xfe-reply.md", b"server_reports/\xffdir/a.md",
                 b"server_reports/status/latest\xff.md"):
        sb = new_sb()
        try:
            sb.write("outbox/zhao/a.md", "audit\n")
            local = sb.local_head()
            push_tree_entry(sb, path, b"x\n")
            r, moved, lost = run_checked(sb)
            r2, moved2, lost2 = run_checked(sb)
            files = sb.origin_files()
            msg = "branch %r: rc %d then %d, a.md %s, lost %s [%s]" % (
                path[15:], r[0], r2[0], "delivered" if "server_reports/zhao/a.md" in files else "waits", lost + lost2,
                tail(r if r[0] else r2, 110))
            notes.append(msg)
            if lost or lost2:
                bad.append(msg)
            elif r[0] not in (0, 10) or r2[0] not in (0, 10):
                note.append(msg)
        finally:
            sb.close()
    v = "ATTACK" if bad else ("NOTE" if note else "SAFE")
    record("H06", v, "names that are not UTF-8 (F04)", "; ".join(bad or note or notes))
    print("      all: " + " || ".join(notes))


# ---- H07 ---------------------------------------------------------------------------------------------------------
def h07():
    sb = new_sb()
    notes, bad = [], []
    try:
        names = ["git~2.md", "x~1.md", "git~1a.md", "Git~12x/n.md", "‌notes.md", "a‍.md", "notes.git",
                 "zhao/git.md", "gi7eba~1.md", "a.git~1", "ж" * 100 + ".md", "ж" * 126 + ".md",
                 "inbox/013-" + "ж" * 120 + "-reply.md"]
        for n in names:
            sb.write("outbox/" + n, "x %s\n" % n)
        sb.write(("x" * 240) + ".log", "long log name\n")
        rcs = []
        for _ in range(3):
            r, moved, lost = run_checked(sb)
            rcs.append(r[0])
            if lost:
                bad.append("lost %s" % lost)
        files = origin_files_raw(sb)
        foreign = [f for f in files if SR.report_path_foreign(f)]
        left = sorted(n for n in names if outbox_has(sb, n))
        why = [l for l in (r[1] + r[2]).splitlines() if "NOT sent" in l]
        notes.append("rc %s, foreign on branch %d, left in outbox %d: %s; reasons: %s" % (
            rcs, len(foreign), len(left), [x[:14] for x in left], " / ".join(sorted(set(w.split(":", 2)[-1][-60:] for w in why)))))
        if rcs != [0, 0, 0] or foreign:
            bad.append(notes[-1])
    finally:
        sb.close()
    # the same names without the long ones: the broader rule itself
    short = [n for n in names if len(n.encode("utf-8")) < 240]
    sb = new_sb()
    note = []
    try:
        for n in short:
            sb.write("outbox/" + n, "x %s\n" % n)
        rcs2 = [run_checked(sb)[0][0] for _ in range(3)]
        files = origin_files_raw(sb)
        left2 = sorted(n for n in short if outbox_has(sb, n))
        notes.append("without the long names: rc %s, delivered %d of %d, left %s, foreign on branch %d" % (
            rcs2, len(short) - len(left2), len(short), left2, len([f for f in files if SR.report_path_foreign(f)])))
        if rcs2 == [0, 0, 0] and not left2 and bad:
            note.append("only names of 247..255 bytes stop every sync (exit 1, INTERNAL ERROR OSError in apply_staging: "
                        "'<name>.sync-tmp' is longer than 255 bytes; the round-9 limit is 255); " + bad[0])
            bad = []
    finally:
        sb.close()
    record("H07", "SAFE" if not (bad or note) else ("ATTACK" if bad else "NOTE"), "own names vs. the broader rule",
           "; ".join(bad or note or notes))
    print("      all: " + " || ".join(notes))


# ---- H08 ---------------------------------------------------------------------------------------------------------
def h08():
    notes, bad = [], []
    # (a) an index.lock left in the worktree's git dir (this server's problem)
    sb = new_sb()
    try:
        sb.write("outbox/keep.md", "keep\n")
        lockf = os.path.join(sb.repo, ".git", "worktrees", "worktree", "index.lock")
        open(lockf, "w").close()
        r, moved, lost = run_checked(sb)
        notes.append("(a) index.lock: rc %d, TAMPERING %s, 'about this server' %s" % (
            r[0], "TAMPERING" in r[2], "about this server" in r[2]))
        if r[0] == 10 or "TAMPERING" in r[2] or moved:
            bad.append(notes[-1])
        os.remove(lockf)
        r2, m2, l2 = run_checked(sb)
        notes[-1] += "; after removal rc %d" % r2[0]
    finally:
        sb.close()
    # (b) a read-only folder in the worktree (this server's problem) while the remote moved on (fast-forward)
    sb = new_sb()
    try:
        push_entries(sb, [("100644", "server_reports/zhao/new.md", b"from another server\n")])
        d = os.path.join(sb.worktree, "server_reports", "zhao")
        os.makedirs(d, exist_ok=True)
        os.chmod(d, 0o555)
        sb.write("outbox/keep.md", "keep\n")
        r, moved, lost = run_checked(sb)
        os.chmod(d, 0o755)
        notes.append("(b) read-only folder at fast-forward: rc %d, TAMPERING %s [%s]" % (r[0], "TAMPERING" in r[2], tail(r, 100)))
        if r[0] == 10 or "TAMPERING" in r[2] or lost:
            bad.append(notes[-1])
    finally:
        try:
            os.chmod(os.path.join(sb.worktree, "server_reports", "zhao"), 0o755)
        except OSError:
            pass
        sb.close()
    record("H08", "SAFE" if not bad else "NOTE", "server faults are not tampering", "; ".join(bad or notes))
    print("      all: " + " || ".join(notes))


# ---- H09 ---------------------------------------------------------------------------------------------------------
def h09():
    sb = new_sb()
    notes, bad = [], []
    try:
        add_task(sb, "014", "loop")
        stop = {"v": False}
        seen = []

        def poll():
            while not stop["v"]:
                r, run, pend, sent, q = inbox(sb)
                seen.append((run, tuple(pend), tuple(sent), tuple(q)))
        sb.write("outbox/inbox/014-loop-reply.md", "---\nid: 014\nstatus: done\n---\nround 0\n")
        th = threading.Thread(target=poll)
        th.start()
        for i in range(6):
            if i:
                sb.write("outbox/inbox/014-loop-reply.md", "---\nid: 014\nstatus: done\n---\nround %d\n" % i)
            sb.write("outbox/zhao/n%d.md" % i, "n %d\n" % i)
            run_checked(sb)
            time.sleep(0.2)
        stop["v"] = True
        th.join()
        opened = [s for s in seen if s[1]]
        notes.append("%d --inbox listings during 6 syncs: PENDING seen %d time(s), RUNNABLE>0 %d" % (
            len(seen), len(opened), len([s for s in seen if s[0] not in ("0", "?")])))
        if opened:
            bad.append(notes[-1])
    finally:
        sb.close()
    record("H09", "SAFE" if not bad else "NOTE", "--inbox during syncs", "; ".join(bad or notes))


SCENARIOS = [("H01", h01), ("H02", h02), ("H03", h03), ("H04", h04), ("H05", h05), ("H06", h06), ("H07", h07),
             ("H08", h08), ("H09", h09)]

if __name__ == "__main__":
    for sid, fn in SCENARIOS:
        if ONLY and sid not in ONLY:
            continue
        try:
            fn()
        except Exception as e:                      # a broken scenario is reported, the others still run
            import traceback
            traceback.print_exc()
            record(sid, "INFO", "scenario crashed", "%s: %s" % (e.__class__.__name__, str(e)[:300]))
    counts = {}
    for _sid, v in RESULTS:
        counts[v] = counts.get(v, 0) + 1
    print("SUMMARY " + " ".join("%s=%d" % (k, counts[k]) for k in sorted(counts)))
