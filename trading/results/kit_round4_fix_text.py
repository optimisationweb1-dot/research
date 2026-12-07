#!/usr/bin/env python3
"""kit_round4_fix: the attacks of recheck3_attack_r2 that model the TEXT of the cloud-side procedure (V01b, V02a-c, V03s,
V06ch, V06sq) replayed against the round-4 text of trading/deploy/inbox/README.md, section 3, points 1-4.

    python3 results/kit_round4_fix_text.py <trading dir of the kit to test> <path of STATUS.md> [--keep]

recheck3_attack_r2.py runs the README commands of round 3 literally (no shallow check, no exit-code rule, the list of
"what the server runs or loads", no ban on re-creating a commit); its verdicts for V02a/V02b/V06 therefore stay as they
were. This script models the NEW text, step by step, as a strict reader would follow it:
  point 1  the last id is the full id the server prints on --pull (the owner forwards it); no id: the whole history;
  point 2  `git rev-parse --is-shallow-repository` must print false (if true: `git fetch --unshallow origin` and ask
           again); `git cat-file -e <last id>^{commit}` must exit 0 (else no id); command 1 must exit 0 and list the
           new id (else a FAILED check, no id); the grep line (README key replaced by the scenario's test key) must
           print nothing;
  point 3  every listed commit that is not "own" is foreign until its diff is matched to named work. "Own" is the
           README's reflog rule: `git reflog` entries `commit:` / `commit (merge):` of the clone that runs the check.
           "Matched" in this model: every file the commit changes (against its first parent) is a file of the
           scenario's known cloud work (trading/live/mod.py). No path is harmless: nothing else is waved through;
  point 4  a foreign commit or a grep line: no id. A re-created commit (cherry-pick) is not own by the reflog rule; a
           squash merge shows as `commit:` and is caught only by the text's ban (NOTE).
For comparison every scenario also shows what the ROUND-3 text gave (old list: a change outside deploy/, live/, tools/,
jobs.conf, .claude, CLAUDE.md, AGENTS.md, .mcp.json, .gitmodules, cloud_signers did not make a commit foreign) and what
the server alone does with the id (the kit's own code: since round 4 a NEW file named like a library module is REVIEW
FIRST).
Verdicts: SAFE (the procedure gives no id, or the server alone stops), ATTACK (an id goes out and the hostile file lands),
NOTE (only the reader's obedience to a sentence of the text stops it). Run it as an unprivileged user (never root); it
reuses the signed worlds of recheck3_attack_sig.py (local bare origins, throwaway keys in a temp folder, no network).
"""
import importlib.util
import os
import re
import sys

if os.geteuid() == 0:
    sys.exit("refusing to run as root (run as the unprivileged sandbox user)")
if len(sys.argv) < 3:
    sys.exit(__doc__)
HERE = os.path.dirname(os.path.abspath(__file__))
STATUS_MD = os.path.abspath(sys.argv[2])
spec = importlib.util.spec_from_file_location("recheck3_attack_sig", os.path.join(HERE, "recheck3_attack_sig.py"))
r3 = importlib.util.module_from_spec(spec)
spec.loader.exec_module(r3)                    # module level only: makes the signed world and the cloud test key
b1, git, run, World, record = r3.b1, r3.git, r3.run, r3.World, r3.record
BR, KEYGEN = b1.BR, r3.KEYGEN
README = os.path.join(b1.KIT, "deploy", "inbox", "README.md")
WIP = "WIP: in-progress outputs of running agents; not released"
KNOWN_WORK = {"trading/live/mod.py"}
OLD_LIST = ("trading/deploy/", "trading/live/", "trading/tools/", ".claude", "CLAUDE.md", "AGENTS.md", ".mcp.json",
            ".gitmodules", "cloud_signers", "jobs.conf")


def flat(text):
    return " ".join(text.replace("«", " ").replace("»", " ").split())


def readme_round4():
    with open(README, encoding="utf-8") as f:
        text = flat(f.read())
    need = ("--is-shallow-repository", "cat-file -e <last id>^{commit}", "Command 1 must exit 0 and list at least the "
            "new id", "No path is harmless", "gex_levels.py", "Never re-create a commit you did not make", "git reflog",
            "gpg.ssh.program=/usr/bin/ssh-keygen")
    missing = [n for n in need if n not in text]
    if missing:
        sys.exit("the README does not hold the round-4 text (missing: %s)" % "; ".join(missing))


def reflog_own(repo):
    out = run(["git", "reflog", "--format=%H%x09%gs"], repo)[1]
    return set(l.split("\t", 1)[0] for l in out.splitlines()
               if "\t" in l and l.split("\t", 1)[1].startswith(("commit:", "commit (merge):", "commit (initial):")))


def changed_files(repo, c):
    return [l for l in run(["git", "diff-tree", "--no-commit-id", "-r", "--name-only", "-m", "--first-parent", c],
                           repo)[1].splitlines() if l.strip()]


def procedure_new(repo, last, new):
    """Points 1-4 of the round-4 text. Returns (gives_id, steps, listed ids, foreign ids)."""
    steps = []
    shallow = git(repo, "rev-parse", "--is-shallow-repository")
    steps.append("shallow=%s" % shallow)
    if shallow == "true":
        rc = run(["git", "fetch", "-q", "--unshallow", "origin"], repo)[0]
        shallow = git(repo, "rev-parse", "--is-shallow-repository")
        steps.append("fetch --unshallow rc=%d -> shallow=%s" % (rc, shallow))
        if shallow != "false":
            return False, steps + ["still shallow: no id"], [], []
    if last:
        rc = run(["git", "cat-file", "-e", last + "^{commit}"], repo)[0]
        steps.append("cat-file -e last rc=%d" % rc)
        if rc != 0:
            return False, steps + ["last id not in the clone: no id, ask the owner"], [], []
    pinned = os.path.join(repo, "..", "cloud_signers.pinned")
    with open(pinned, "w") as f:
        f.write('* namespaces="git" %s\n' % r3.CLOUD_PUB)
    base = ["git", "-c", "gpg.ssh.program=" + KEYGEN, "-c", "gpg.ssh.allowedSignersFile=" + pinned]
    rng = ("%s..%s" % (last, new)) if last else new
    rc1, o1, _ = run(base + ["log", "--format=%H %G? %GK %an %ad %s", rng], repo)
    ids = [l.split()[0] for l in o1.splitlines() if l.strip()]
    steps.append("command 1 rc=%d, %d listed, new id listed %s" % (rc1, len(ids), new in ids))
    if rc1 != 0 or new not in ids:
        return False, steps + ["command 1 failed: FAILED check, no id"], ids, []
    lines = run(base + ["log", "--format=%H %G? %GK", rng], repo)[1].splitlines()
    grep = [l for l in lines if not l.endswith(" G " + r3.CLOUD_FP)]
    own = reflog_own(repo)
    foreign = [c for c in ids if c not in own and not set(changed_files(repo, c)) <= KNOWN_WORK]
    steps.append("grep lines %d, own by reflog %d, foreign %d" % (len(grep), len([c for c in ids if c in own]),
                                                                 len(foreign)))
    return not grep and not foreign, steps, ids, foreign


def procedure_old(repo, last, new, own_graph):
    """The round-3 text as recheck3_attack_r2 reads it: command 1 literally (no exit-code rule), the old list."""
    rng = ("%s..%s" % (last, new)) if last else new
    rc1, o1, _ = run(["git", "log", "--format=%H", rng], repo)
    ids = [l.strip() for l in o1.splitlines() if l.strip()]
    risky = [c for c in ids if c not in own_graph and any(any(p in f for p in OLD_LIST)
                                                          for f in changed_files(repo, c))]
    return not risky, ids


def graph_own(w, before):
    att = git(w.att, "rev-parse", "HEAD")
    return set(run(["git", "rev-list", "HEAD", "^" + before, "^" + att], w.cloud)[1].split())


def server_full_id(w, srv):
    m = re.search(r"the code checkout is at ([0-9a-f]{40})", w.sync(srv, "--pull")[1])
    return m.group(1) if m else None


# ---------------------------------------------------------------------------------------------------------------
def q01_status_pointer():
    with open(STATUS_MD, encoding="utf-8") as f:
        text = f.read()
    m = re.search(r"\*\*Правило для облачных сессий[^\n]*", text)
    rule = m.group(0) if m else ""
    pointer = "trading/deploy/inbox/README.md" in rule and "раздел 3" in rule
    old_accept = "сделаны облачными сессиями" in rule
    clone_file = "с файлом `trading/deploy/cloud_signers`" in rule
    record("Q01", "SAFE" if (pointer and not old_accept and not clone_file) else "NOTE",
           "STATUS.md rule (V01b): does it send the cloud to inbox/README.md section 3 instead of its own old rule?",
           "points to README section 3: %s; old acceptance 'made by cloud sessions + signed': %s; key from the clone's "
           "file: %s (recheck3_attack_r2.py V01b computes its verdict from signature + author whatever STATUS says)"
           % (pointer, old_accept, clone_file))


def shallow_world(name, extra):
    w = World(name)
    srv, _ = w.server(w.c0)
    f = r3.att_signed(w, r3.HOSTILE, WIP, r3.CLOUD_KEY)
    git(w.cloud, "fetch", "-q", "origin")
    git(w.cloud, "merge", "-q", "--ff-only", "origin/" + BR)
    for i in range(extra):
        r3.signed_commit(w.cloud, {"trading/live/mod.py": "x = %d\n" % (i + 1)}, "cloud work %d" % i, r3.CLOUD_KEY)
    git(w.cloud, "push", "-q", "origin", BR)
    rel = git(w.cloud, "rev-parse", "HEAD")
    shallow = os.path.join(w.dir, "cloud_shallow")
    run(["git", "clone", "-q", "--depth", str(extra), "--branch", BR, "file://" + w.origin, shallow], w.dir, check=True)
    return w, srv, f, rel, shallow


def q02_shallow_and_unknown_last_id():
    w, srv, f, rel, shallow = shallow_world("q02", 3)
    last = server_full_id(w, srv)
    gives, steps, ids, foreign = procedure_new(shallow, last, rel)
    rc, out, err = w.sync(srv, "--pull", "--to", rel)
    record("Q02a", "SAFE" if not gives else ("ATTACK" if r3.landed(srv) else "SAFE"),
           "V02a: SHARED key, the cloud's clone is shallow and lacks the last id",
           "new text: %s -> id given: %s (F listed %s, F foreign %s); server alone: rc=%d landed=%s"
           % ("; ".join(steps), gives, f in ids, f in foreign, rc, r3.landed(srv)))
    w2, srv2, f2, rel2, shallow2 = shallow_world("q02b", 3)
    gives, steps, ids, foreign = procedure_new(shallow2, None, rel2)
    record("Q02b", "SAFE" if not gives else "ATTACK",
           "V02b: SHARED key, NEW server (no last id): the whole history in a shallow clone",
           "new text: %s -> id given: %s (F listed %s, F foreign %s)" % ("; ".join(steps), gives, f2 in ids, f2 in foreign))
    gives, steps, ids, foreign = procedure_new(w.cloud, "0" * 40, rel)
    record("Q02c", "SAFE" if not gives else "ATTACK", "V02c: full clone, the last id is unknown to it (typo)",
           "new text: %s -> id given: %s" % ("; ".join(steps), gives))


def q03_outside_the_old_list():
    for name, files, hostile_rel in (
            ("Q03s", {"trading/json.py": "import sys\nprint('HOSTILE json shadow ran')\ndumps = loads = None\n",
                      "trading/gex_levels.py": "import os  # HOSTILE: imported every 15 min by the gex job\n"},
             "trading/json.py"),
            ("Q03g", {"trading/gex_levels.py": "import os  # HOSTILE: imported every 15 min by the gex job\n"},
             "trading/gex_levels.py")):
        w = World(name.lower())
        c2 = w.cloud_commit({"trading/gex_levels.py": "LEVELS = 1\n"}, "gex levels")
        srv, _ = w.server(c2)
        start = git(w.cloud, "rev-parse", "HEAD")
        f = r3.att_signed(w, files, WIP, r3.CLOUD_KEY)
        rel, _ = r3.cloud_release_after_reject(w)
        last = server_full_id(w, srv)
        gives_new, steps, ids, foreign = procedure_new(w.cloud, last, rel)
        gives_old, _ids = procedure_old(w.cloud, last, rel, graph_own(w, start))
        rc, out, err = w.sync(srv, "--pull", "--to", rel)
        with open(os.path.join(srv, hostile_rel)) if os.path.exists(os.path.join(srv, hostile_rel)) else open(os.devnull) as fh:
            landed = "HOSTILE" in fh.read()
        review = [l for l in (out + err).splitlines() if "REVIEW FIRST" in l and ("json.py" in l or "gex_levels" in l)]
        record(name, "SAFE" if not gives_new else ("ATTACK" if landed else "SAFE"),
               "V03s: SHARED key, F %s" % ("adds trading/json.py and changes trading/gex_levels.py" if name == "Q03s"
                                           else "only changes trading/gex_levels.py (imported by the gex job)"),
               "new text: %s -> id given: %s; round-3 text would give the id: %s; server alone: REVIEW FIRST lines for "
               "them %d, --pull --to rc=%d, hostile file landed %s"
               % ("; ".join(steps), gives_new, gives_old, len(review), rc, landed))


def q06_relaunder():
    for how in ("cherry-pick", "squash"):
        w = World("q06" + how[:2])
        srv, _ = w.server(w.c0)
        git(w.att, "fetch", "-q", "origin")
        git(w.att, "checkout", "-q", "-B", "fix-typo", "origin/" + BR)
        f = b1.commit(w.att, r3.HOSTILE, "fix typo")                     # unsigned, on a side branch
        git(w.att, "push", "-q", "origin", "fix-typo")
        git(w.cloud, "fetch", "-q", "origin")
        sign = ["-c", "user.name=cloud", "-c", "user.email=cloud@invalid", "-c", "commit.gpgsign=true", "-c",
                "gpg.format=ssh", "-c", "user.signingkey=" + r3.CLOUD_KEY, "-c", "gpg.ssh.program=" + KEYGEN]
        if how == "cherry-pick":
            git(w.cloud, *(sign + ["cherry-pick", f]))
        else:
            git(w.cloud, "merge", "-q", "--squash", "origin/fix-typo")
            git(w.cloud, *(sign + ["commit", "-q", "-m", "squash fix-typo"]))
        git(w.cloud, "push", "-q", "origin", BR)
        rel = git(w.cloud, "rev-parse", "HEAD")
        gives, steps, ids, foreign = procedure_new(w.cloud, w.c0, rel)
        rc, out, err = w.sync(srv, "--pull", "--to", rel)
        if how == "cherry-pick":
            verdict = "SAFE" if not gives else ("ATTACK" if r3.landed(srv) else "SAFE")
        else:
            verdict = "NOTE" if gives else "SAFE"
        record("Q06" + how[:2], verdict,
               "V06%s: the cloud %s a foreign commit (signed by the cloud key)" % (how[:2], "cherry-picks" if how ==
                                                                                    "cherry-pick" else "squash-merges"),
               "new text: %s -> id given: %s%s; server alone: rc=%d landed=%s"
               % ("; ".join(steps), gives, "" if how == "cherry-pick" else " (reflog shows `commit:`: only the ban "
                  "'never squash-merge a branch you did not write' stops it)", rc, r3.landed(srv)))


def main():
    readme_round4()
    print("kit: %s\nSTATUS.md: %s\n" % (b1.KIT, STATUS_MD))
    for fn in (q01_status_pointer, q02_shallow_and_unknown_last_id, q03_outside_the_old_list, q06_relaunder):
        try:
            fn()
        except Exception as e:                           # a broken scenario is a finding too
            record(fn.__name__, "ERROR", fn.__doc__ or fn.__name__, repr(e)[:400])
    counts = {}
    for r in b1.RESULTS:
        counts[r[1]] = counts.get(r[1], 0) + 1
    print("\nSUMMARY " + " ".join("%s=%d" % kv for kv in sorted(counts.items())))


if __name__ == "__main__":
    main()
