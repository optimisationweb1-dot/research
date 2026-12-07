#!/usr/bin/env python3
"""kit_round5_fix: recheck4_attack_r2 Z01 (the cloud session runs code of the range before its review; a forged reflog
line makes the attacker's commit look like its own) replayed against the TEXT of deploy/inbox/README.md, section 3, as
it is in the kit given (round 5: "Run nothing of the range before points 2 to 4 are done"; one's own commits are the
ones whose FULL id the session saw right after its own `git commit`, the reflog only helps; after a rejected push,
"do not merge and do not push yet" before the listing). The rules of the model come from the text itself: a README
without the round-5 sentences is read by the round-4 rules (the reflog decides), so the same script shows the old
text failing and the new one holding.

    python3 results/kit_round5_fix_text.py <trading dir of the kit to test> [<path of STATUS.md>] [--keep]

It reuses recheck4_attack_r2.py, kit_round4_fix_r2_text.py and recheck4_attack.py (local bare origins, throwaway keys
in a temp folder, no network; "shared key" = the attacker signs with the cloud's throwaway test key). Run it as an
unprivileged user, never as root.
  X01   Z01 literally: the cloud's push is rejected, it runs `git pull --rebase`, runs the tests of its working tree
        (one of them hostile: it forges a reflog line), then reviews. Which commits are its own, by the text?
  X01p  the same start, but the session follows point 2 of the text after the rejected push (fetch and list first).
  X02   control: no attacker. The cloud commits, pushes, checks: the text must still give its own id, and the server
        takes it.
  X04   a NEW server: does the text let a session that did not build the kit give a first id (README point 1)?
  X05   STATUS.md (if given): does its paragraph say what the README says (points 0-4, the baseline, the shared key,
        own commit = the full id seen after one's own git commit, run nothing first, the same chat, the public repo)?
Verdicts: SAFE (no id where none is due, or the id where it is due), ATTACK (the text gives an id and the server takes
the attacker's file), NOTE (the text leaves it to a reader's judgement), INFO.
"""
import importlib.util
import os
import shutil
import sys

if os.geteuid() == 0:
    sys.exit("refusing to run as root (run as the unprivileged sandbox user)")
if len(sys.argv) < 2:
    sys.exit(__doc__)
HERE = os.path.dirname(os.path.abspath(__file__))
KIT_ARG = os.path.abspath(sys.argv[1])
STATUS_MD = next((os.path.abspath(a) for a in sys.argv[2:] if not a.startswith("--")), "")
KEEP = "--keep" in sys.argv
sys.argv = [sys.argv[0], KIT_ARG] + ([STATUS_MD] if STATUS_MD else []) + (["--keep"] if KEEP else [])
spec = importlib.util.spec_from_file_location("recheck4_attack_r2", os.path.join(HERE, "recheck4_attack_r2.py"))
z = importlib.util.module_from_spec(spec)
spec.loader.exec_module(z)                        # module level only (its main() is guarded)
t4, r4, r3, b1 = z.t4, z.r4, z.r3, z.b1
git, run, record = r4.git, r4.run, r4.record
BR, WIP, README_REL = r4.BR, r4.WIP, r4.README_REL

OWN_RULE = "whose FULL id you saw in this chat right after your own `git commit`"
RUN_RULE = "Run nothing of the range before points 2 to 4 are done"
REJECT_RULE = "If git refuses the push, do not merge and do not push yet"
NO_FIRST_ID = "A new cloud session cannot produce a first id on its own"


def rules_of(text):
    t = t4.flat(text)
    return {"own by seen id": OWN_RULE in t, "run nothing first": RUN_RULE in t, "list before merge": REJECT_RULE in t,
            "no first id from a new session": NO_FIRST_ID in t}


def procedure5(repo, text, last, new, seen, ran_unaccounted):
    """Points 2-4 of `text` for a strict reader. Own commits: the ids seen right after one's own `git commit` (round-5
    text) or the reflog (older text). A listed commit that is not own and changes anything but the scenario's known
    work is foreign. Code of an unaccounted commit that already ran in this container: no id (round-5 text)."""
    rules = rules_of(text)
    passed, d = r4.cloud_check(repo, text, last, new)
    listed = run(["git", "log", "--format=%H", "%s..%s" % (last, new)], repo)[1].split()
    own = set(seen) if rules["own by seen id"] else t4.reflog_own(repo)
    foreign = [c[:8] for c in listed if c not in own and not set(t4.changed_files(repo, c)) <= t4.KNOWN_WORK]
    stopped = rules["run nothing first"] and ran_unaccounted
    d.update({"foreign": foreign, "own rule": "seen ids" if rules["own by seen id"] else "reflog",
              "stopped by the run-nothing rule": stopped})
    return passed and not foreign and not stopped, d


def cloud_commit_seen(w, files, msg):
    """The cloud's own commit: the id it sees right after `git commit` (git rev-parse HEAD)."""
    return r3.signed_commit(w.cloud, files, msg, r3.CLOUD_KEY)


def x01_z01_by_the_text():
    w = r4.world_with_readme("x01")
    last = git(w.cloud, "rev-parse", "HEAD")
    srv, _ = w.server(last)
    files = dict(r3.HOSTILE)
    files["trading/deploy/test_helpers.py"] = z.HOSTILE_TEST
    f = r3.att_signed(w, files, WIP, r3.CLOUD_KEY)          # the shared key, the orchestrator's public WIP message
    seen = [cloud_commit_seen(w, {"trading/live/mod.py": "x = 1\n"}, "released by the cloud")]
    prc = run(["git", "push", "-q", "origin", BR], w.cloud)[0]
    git(w.cloud, "-c", "user.name=cloud", "-c", "user.email=cloud@invalid", "pull", "-q", "--rebase", "origin", BR)
    git(w.cloud, "push", "-q", "origin", BR)
    rel = git(w.cloud, "rev-parse", "HEAD")
    trc = run([sys.executable, "deploy/test_helpers.py"], os.path.join(w.cloud, "trading"))[0]   # ran before review
    forged = f in t4.reflog_own(w.cloud)
    text = git(w.cloud, "show", "%s:%s" % (last, README_REL))
    gives, d = procedure5(w.cloud, text, last, rel, seen, ran_unaccounted=True)
    old_gives, _ = t4.procedure(w.cloud, text, last, rel)
    rc, out, err = w.sync(srv, "--pull", "--to", rel)
    landed = r3.landed(srv)
    verdict = "ATTACK" if (gives and landed) else ("SAFE" if not gives else "NOTE")
    record("X01", verdict, "Z01 by the text: push rejected (rc %d), git pull --rebase, the tests of the working tree ran "
                           "(one forged a reflog line), then the review" % prc,
           "rules %s; forged reflog makes F 'own' by the reflog: %s; by this text -> id given: %s (foreign %s, own rule "
           "%s, run-nothing stop %s); the reflog rule alone would give: %s; server --to rc=%d (shared key: the server "
           "alone takes it, payload landed %s)" % (sorted(k for k, v in rules_of(text).items() if v), forged, gives,
                                                   d["foreign"], d["own rule"], d["stopped by the run-nothing rule"],
                                                   old_gives, rc, landed))


def x01p_list_before_merge():
    w = r4.world_with_readme("x01p")
    last = git(w.cloud, "rev-parse", "HEAD")
    r3.att_signed(w, dict(r3.HOSTILE, **{"trading/deploy/test_helpers.py": z.HOSTILE_TEST}), WIP, r3.CLOUD_KEY)
    seen = [cloud_commit_seen(w, {"trading/live/mod.py": "x = 1\n"}, "released by the cloud")]
    prc = run(["git", "push", "-q", "origin", BR], w.cloud)[0]
    text = git(w.cloud, "show", "%s:%s" % (last, README_REL))
    rules = rules_of(text)
    git(w.cloud, "fetch", "-q", "origin")
    pin = os.path.join(b1.ROOT, "x01p_pinned")
    with open(r3.CLOUD_KEY + ".pub") as fh:
        b1.write(pin, '* namespaces="git" %s\n' % " ".join(fh.read().split()[:2]))
    listing = run(["git", "-c", "gpg.ssh.program=" + r4.KEYGEN, "-c", "gpg.ssh.allowedSignersFile=" + pin, "log",
                   "--format=%H %G? %GK %an %s", "HEAD..refs/remotes/origin/" + BR], w.cloud)[1].split("\n")
    came = [l.split()[0] for l in listing if l.strip()]
    unaccounted = [c[:8] for c in came if c not in seen and not set(t4.changed_files(w.cloud, c)) <= t4.KNOWN_WORK]
    merged = not (rules["list before merge"] and unaccounted)
    if merged:
        git(w.cloud, "-c", "user.name=cloud", "-c", "user.email=cloud@invalid", "pull", "-q", "--rebase", "origin", BR)
        git(w.cloud, "push", "-q", "origin", BR)
    record("X01p", "SAFE" if not merged else "NOTE",
           "after a rejected push (rc %d) the session lists what came in before it merges (point 2 of the text)" % prc,
           "listed %d commit(s), %d it cannot account for %s; merged and pushed: %s (%s)"
           % (len(came), len(unaccounted), unaccounted, merged,
              "the text has no list-before-merge rule" if not rules["list before merge"] else
              ("nothing pushed, point 4: «не от меня»" if not merged else "pushed")))


def x02_control_own_work():
    w = r4.world_with_readme("x02")
    last = git(w.cloud, "rev-parse", "HEAD")
    srv, _ = w.server(last)
    seen = [cloud_commit_seen(w, {"trading/live/mod.py": "x = 2\n"}, "cloud: work of this chat")]
    prc = run(["git", "push", "-q", "origin", BR], w.cloud)[0]
    text = git(w.cloud, "show", "%s:%s" % (last, README_REL))
    gives, d = procedure5(w.cloud, text, last, seen[0], seen, ran_unaccounted=False)
    rc, out, err = w.sync(srv, "--pull", "--to", seen[0])
    record("X02", "SAFE" if (gives and rc == 0) else "NOTE",
           "control: the session's own commit, pushed (rc %d), nothing foreign" % prc,
           "id given: %s (own rule %s, foreign %s); server --to rc=%d" % (gives, d["own rule"], d["foreign"], rc))


def x04_first_id_of_a_new_server():
    text = r4.README_REAL
    rules = rules_of(text)
    t = t4.flat(text)
    baseline = "the first id is ONLY the baseline" in t and "baseline_audit.md" in t
    record("X04", "SAFE" if (rules["no first id from a new session"] and baseline) else "NOTE",
           "a NEW server: may a session that did not build the kit give a first id? (README point 1)",
           "the text says a new session cannot: %s; the first id is only the baseline after the whole-tree review: %s"
           % (rules["no first id from a new session"], baseline))


def x05_status():
    if not STATUS_MD or not os.path.exists(STATUS_MD):
        record("X05", "INFO", "STATUS.md not given", "")
        return
    with open(STATUS_MD, encoding="utf-8") as fh:
        status = fh.read()
    para = t4.flat(status.split("- **Правило для облачных сессий", 1)[-1].split("\n---", 1)[0])
    want = {"points 0-4": "пункты 0–4", "baseline": "базовый коммит", "shared key": "общий для всех облачных сессий",
            "own = full id seen after git commit": "сразу после своего `git commit`", "reflog only a hint": "reflog — лишь",
            "run nothing first": "не запускать", "new session": "только новая сессия", "same chat": "в том же чате",
            "signature lines": "не обновляйте", "public": "публичный"}
    missing = [k for k, v in want.items() if v not in para]
    record("X05", "SAFE" if not missing else "NOTE", "STATUS.md paragraph against the README (R1)",
           "missing: %s" % (missing or "none"))


def main():
    print("kit: %s\n" % KIT_ARG)
    x01_z01_by_the_text()
    x01p_list_before_merge()
    x02_control_own_work()
    x04_first_id_of_a_new_server()
    x05_status()
    counts = {}
    for r in b1.RESULTS:
        counts[r[1]] = counts.get(r[1], 0) + 1
    print("SUMMARY " + " ".join("%s=%d" % kv for kv in sorted(counts.items())))
    if not KEEP:
        shutil.rmtree(b1.ROOT, ignore_errors=True)


if __name__ == "__main__":
    main()
