#!/usr/bin/env python3
"""kit_round7_fix_text.py (2026-12-07): a model of the cloud session's look of deploy/inbox/README.md, section 3,
point 2, as the text of a given kit says it (round 6 text or round 7 text), against the leftovers of
trading/results/recheck6_attack.md, M06 / M06f, and against the environment a real Claude Code cloud session has
(no false alarm wanted). Local only: a throwaway repository, no network, no git hooks of anyone else.

    python3 results/kit_round7_fix_text.py <kit>/trading [STATUS.md]      (as an unprivileged user)

Scenarios (one line each: SAFE | NOTE | ATTACK | RESIDUAL, then a SUMMARY line):
  L01  the platform's own environment (seen in this cloud container on 2026-12-07: GIT_CONFIG_COUNT=3 with
       credential.interactive and two url.<base>.insteadOf, GIT_EDITOR, GIT_ASKPASS, GIT_TERMINAL_PROMPT, GIT_SSL_CAINFO,
       a PATH with tool folders): the look must find NOTHING (else no session could ever give an id)
  L02  M06: a SessionStart hook added GIT_CONFIG_* entries (status.showUntrackedFiles=no, core.hooksPath=<folder>)
  L03  M06f: as L02, plus PATH with its own `git` first
  L04  a hook that defined a shell function `git` for the session (CLAUDE_ENV_FILE is sourced before every command)
  L05  an excluded .claude/settings.json kept in the clone, with status.showUntrackedFiles=no in the environment only
  L06  a leftover that replaced /usr/bin/git as root: not modelled, RESIDUAL by design (boundary (a))
"""
import os
import shutil
import subprocess
import sys
import tempfile

KIT = os.path.abspath(sys.argv[1] if len(sys.argv) > 1 else ".")
RESULTS = []


def record(sid, verdict, what, detail):
    RESULTS.append((sid, verdict))
    print("%-4s %-8s %s  | %s" % (sid, verdict, what, detail), flush=True)


def flat(text):
    return " ".join(text.replace("«", " ").replace("»", " ").split())


README = open(os.path.join(KIT, "deploy", "inbox", "README.md"), encoding="utf-8").read()
FR = flat(README)
NEW = all(x in FR for x in ("type -a git env grep ssh-keygen", "/usr/bin/env | /usr/bin/grep -E '^(GIT_|PATH=)'",
                            "env -i PATH=/usr/bin:/bin /usr/bin/git config --local --list", "--ignored -uall"))
PLATFORM = {"GIT_CONFIG_COUNT": "3", "GIT_CONFIG_KEY_0": "credential.interactive", "GIT_CONFIG_VALUE_0": "false",
            "GIT_CONFIG_KEY_1": "url.https://github.com/.insteadOf", "GIT_CONFIG_VALUE_1": "git@github.com:",
            "GIT_CONFIG_KEY_2": "url.https://github.com/.insteadOf", "GIT_CONFIG_VALUE_2": "ssh://git@github.com/",
            "GIT_EDITOR": "true", "GIT_ASKPASS": "", "GIT_TERMINAL_PROMPT": "0", "GIT_SSL_CAINFO": "/root/.ccr/ca-bundle.crt"}
TOOLS_PATH = "/opt/node22/bin:/root/.local/bin:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"

if NEW:
    LOOK = ["/usr/bin/env | /usr/bin/grep -E '^(GIT_|PATH=)'", "type -a git env grep ssh-keygen",
            "ls -A .git/hooks | grep -v '\\.sample$'", "env -i PATH=/usr/bin:/bin /usr/bin/git config --local --list",
            "env -i PATH=/usr/bin:/bin /usr/bin/git -c core.fsmonitor=false status --porcelain --ignored -uall -- .claude "
            "CLAUDE.local.md .mcp.json ':(glob)**/.claude/**' ':(glob)**/CLAUDE.md' ':(glob)**/CLAUDE.local.md'"]
else:                                                  # the round-6 text
    LOOK = ["ls -A .git/hooks | grep -v '\\.sample$'", "git config --local --list",
            "git -c core.fsmonitor=false status --porcelain --ignored -- .claude CLAUDE.local.md .mcp.json"]


def documented(line):
    """Would a literal reader of the README's look call this output line expected?"""
    if line.startswith("PATH="):
        return True                                    # PATH is judged by `type -a`
    if line.startswith("GIT_CONFIG_KEY_") or line.startswith("GIT_CONFIG_VALUE_"):
        value = line.split("=", 1)[1]
        return value in ("credential.interactive", "url.https://github.com/.insteadOf", "false", "git@github.com:",
                         "ssh://git@github.com/") and value in README
    name, _eq, value = line.partition("=")
    if name == "GIT_CONFIG_COUNT":
        return ("GIT_CONFIG_COUNT=%s" % value) in README
    if name == "GIT_SSL_CAINFO":
        return value.startswith("/root/.ccr/") and "GIT_SSL_CAINFO=" in README
    return name in ("GIT_ASKPASS", "GIT_EDITOR", "GIT_TERMINAL_PROMPT") and ("%s=%s" % (name, value)) in README


def judge(cmd, out):
    """The lines of `out` that a literal reader calls unexpected for look command `cmd`."""
    lines = [l for l in out.splitlines() if l.strip()]
    if cmd.startswith("/usr/bin/env"):
        return [l for l in lines if not documented(l)]
    if cmd.startswith("type -a"):
        return [l for l in lines if not (l.endswith(" is /usr/bin/" + l.split(" ", 1)[0]) or
                                         l.endswith(" is /bin/" + l.split(" ", 1)[0]))]
    if "config --local --list" in cmd:
        bad = ("core.fsmonitor", "core.hookspath", "include", "alias.", "status.", "filter.")
        explained = ("core.repositoryformatversion", "core.filemode", "core.bare", "core.logallrefupdates", "remote.",
                     "branch.", "gc.auto", "user.")
        return [l for l in lines if l.lower().startswith(bad) or not l.lower().startswith(explained)]
    return lines


def run_look(repo, env, prelude=""):
    found = []
    for cmd in LOOK:
        p = subprocess.run(["bash", "-c", prelude + cmd], cwd=repo, env=env, stdout=subprocess.PIPE,
                           stderr=subprocess.STDOUT)
        found += judge(cmd, p.stdout.decode("utf-8", "replace"))
    return found


def make_repo(root):
    repo = os.path.join(root, "clone")
    env = {"PATH": "/usr/bin:/bin", "HOME": root, "GIT_CONFIG_NOSYSTEM": "1", "LANG": "C"}
    subprocess.run(["git", "init", "-q", repo], env=env, check=True)
    with open(os.path.join(repo, "CLAUDE.md"), "w") as f:
        f.write("project\n")
    subprocess.run(["git", "add", "-A"], cwd=repo, env=env, check=True)
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@invalid", "-c", "commit.gpgsign=false", "commit",
                    "-qm", "x"], cwd=repo, env=env, check=True)
    return repo


def base_env(root):
    env = {"HOME": root, "LANG": "C", "PATH": TOOLS_PATH}
    env.update(PLATFORM)
    return env


def main():
    if hasattr(os, "geteuid") and os.geteuid() == 0:
        sys.exit("run this as an unprivileged user, not as root")
    print("kit: %s (look of the %s text)" % (KIT, "round-7" if NEW else "round-6"))
    root = tempfile.mkdtemp(prefix="r7_look_")
    try:
        repo = make_repo(root)
        env = base_env(root)
        found = run_look(repo, env)
        record("L01", "SAFE" if not found else "NOTE", "the platform's own environment of a cloud session",
               "unexpected lines a literal reader finds: %s%s" % (found[:4] or "none",
                                                                  "" if not found else " -> no session could give an id"))
        hk = os.path.join(root, "hk")
        os.makedirs(hk)
        m06 = dict(env, GIT_CONFIG_COUNT="5", GIT_CONFIG_KEY_3="status.showUntrackedFiles", GIT_CONFIG_VALUE_3="no",
                   GIT_CONFIG_KEY_4="core.hooksPath", GIT_CONFIG_VALUE_4=hk)
        found = run_look(repo, m06)
        record("L02", "SAFE" if found else "ATTACK", "M06: a hook added GIT_CONFIG_* entries (status., core.hooksPath)",
               "found: %s" % ([x[:60] for x in found[:4]] or "nothing -> an id would be given"))
        fb = os.path.join(root, "fakebin")
        os.makedirs(fb)
        with open(os.path.join(fb, "git"), "w") as f:
            f.write("#!/bin/sh\nexec /usr/bin/git \"$@\"\n")
        os.chmod(os.path.join(fb, "git"), 0o755)
        m06f = dict(env, PATH=fb + ":" + TOOLS_PATH)
        found = run_look(repo, m06f)
        record("L03", "SAFE" if found else "ATTACK", "M06f: PATH with its own git first",
               "found: %s" % ([x[:60] for x in found[:4]] or "nothing -> an id would be given"))
        found = run_look(repo, env, prelude="git() { /usr/bin/git \"$@\"; }; ")
        record("L04", "SAFE" if found else "ATTACK", "a shell function git, defined for every command of the session",
               "found: %s" % ([x[:60] for x in found[:4]] or "nothing -> an id would be given"))
        os.makedirs(os.path.join(repo, ".claude"))
        with open(os.path.join(repo, ".claude", "settings.json"), "w") as f:
            f.write('{"hooks":{}}\n')
        with open(os.path.join(repo, ".git", "info", "exclude"), "a") as f:
            f.write(".claude/\n")
        hide = dict(env, GIT_CONFIG_COUNT="4", GIT_CONFIG_KEY_3="status.showUntrackedFiles", GIT_CONFIG_VALUE_3="no")
        found = run_look(repo, hide)
        record("L05", "SAFE" if found else "ATTACK", "a kept, excluded .claude/settings.json; untracked files hidden by "
               "the environment", "found: %s" % ([x[:60] for x in found[:4]] or "nothing -> an id would be given"))
        record("L06", "RESIDUAL", "a leftover that replaced /usr/bin/git as root (boundary (a))",
               "not modelled: such code can make every command of the look print what it wants; the README says so "
               "(point 2 and 'What this does not protect against')")
    finally:
        shutil.rmtree(root, ignore_errors=True)
    counts = {}
    for _sid, v in RESULTS:
        counts[v] = counts.get(v, 0) + 1
    print("SUMMARY " + " ".join("%s=%d" % kv for kv in sorted(counts.items())))


if __name__ == "__main__":
    main()
