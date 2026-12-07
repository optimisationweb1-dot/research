#!/usr/bin/env python3
"""PreToolUse guard for the UNATTENDED inbox run (automation level 2). Standard library only, Python 3.8+.

Claude Code calls this before every tool call and passes the call as JSON on stdin. The guard is the second
line of defence behind `--permission-mode dontAsk` + `--allowedTools` (see deploy/inbox_agent.sh):

  * file tools (Read/Edit/Write/NotebookEdit/Glob/Grep) may touch only paths inside the clone;
  * nothing may touch a secret-looking path (.env, keys, credentials, the files named in secret_files.local);
  * writes are allowed only below trading/live/state/outbox/;
  * Bash commands may not contain shell expansion, absolute paths, parent-directory hops or words that
    change the system, real-money flags, or network tools.

Decision protocol (Claude Code hooks): exit 0 with no output = no objection; a JSON object with
permissionDecision "deny" = blocked. Any internal error blocks too (fail closed).

Environment: GUARD_ROOT = absolute path of the clone (set by inbox_agent.sh).
Self-test: python3 deploy/headless/guard.py --self-test
"""
import fnmatch
import json
import os
import re
import sys

SECRET_NAME_PATTERNS = [".env", ".env.*", "*.env", "*.pem", "*.key", "*.p12", "*.pfx", "*.kdbx", "id_rsa*",
                        "id_ed25519*", "id_ecdsa*", ".git-credentials", ".netrc", ".npmrc", ".pypirc",
                        "credentials*", "*secret*", "*.local", "server.env", "*.salt", "authorized_keys",
                        "known_hosts", ".credentials.json", "*token*", "*apikey*", "*api_key*", "wallet*"]
SECRET_DIR_PARTS = {".ssh", ".gnupg", ".aws", ".claude", ".config", ".docker", ".kube"}
WRITE_PREFIX = os.path.join("trading", "live", "state", "outbox")
FILE_TOOLS = {"Read": "file_path", "Edit": "file_path", "Write": "file_path", "MultiEdit": "file_path",
              "NotebookEdit": "notebook_path", "Glob": "path", "Grep": "path"}
WRITE_TOOLS = {"Edit", "Write", "MultiEdit", "NotebookEdit"}
BASH_FORBIDDEN_CHARS = ["$", "`", "~", "..", "<(", ">(", "\\", "\n", "\r", "*", "?", "{", "}", ">", "<"]
BASH_FORBIDDEN_WORDS = ["sudo", "su", "doas", "curl", "wget", "ssh", "scp", "sftp", "rsync", "nc", "ncat", "telnet",
                        "crontab", "systemctl", "service", "kill", "pkill", "killall", "rm", "mv", "cp", "chmod",
                        "chown", "ln", "dd", "tee", "eval", "exec", "source", "env", "export", "printenv", "set",
                        "pip", "pip3", "apt", "apt-get", "npm", "npx", "docker", "tmux", "screen", "nohup",
                        "bash", "sh", "zsh", "python", "perl", "ruby", "node", "awk", "sed", "xargs", "find",
                        "cat", "head", "tail", "less", "more", "strings", "xxd", "base64", "od", "grep", "claude"]
BASH_FORBIDDEN_SUBSTR = ["--mode live", "--mode=live", "--live", "live_confirm", "allow_root", "auto_pull",
                         "--allow-trading-key", "--allow-withdraw-key", ".env", "secret", "credential",
                         "git push", "git commit", "git checkout", "git reset", "git clean", "git config",
                         "git remote", "git pull", "git merge", "git rebase", "git stash", "git apply",
                         "--stop", "--start", "--restart", "--run", "--uninstall", "--cron", "zhao_fetch"]
# the only programs an unattended run may start (first word of every sub-command); python3 is special-cased
BASH_ALLOWED_FIRST = {"git", "ls", "du", "df", "date", "wc", "uptime", "free", "python3"}
PY_ALLOWED = [["python3", "deploy/sync_reports.py"], ["python3", "deploy/tick.py", "--list"],
              ["python3", "deploy/tick.py", "--status-json"], ["python3", "deploy/tick.py", "--check-config"],
              ["python3", "deploy/journal_audit.py"], [".venv/bin/python", "-m", "live.status"],
              [".venv/bin/python", "-m", "live.analysis.run_all"]]
GIT_ALLOWED_SUB = {"status", "log", "diff", "fetch", "show", "branch", "rev-parse", "ls-files"}


def deny(reason):
    print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                                             "permissionDecisionReason": "guard: " + reason}}))
    sys.exit(0)


def secret_paths_from_local(root):
    out = []
    p = os.path.join(root, "trading", "deploy", "secret_files.local")
    try:
        with open(p, encoding="utf-8", errors="replace") as f:
            for line in f:
                line = line.strip()
                if line and not line.startswith("#"):
                    out.append(os.path.expanduser(line))
    except OSError:
        pass
    return out


def check_path(root, tool, raw, cwd):
    if not isinstance(raw, str) or not raw:
        return None if tool in ("Glob", "Grep") else "empty path"
    path = raw if os.path.isabs(raw) else os.path.join(cwd or root, raw)
    real = os.path.realpath(path)
    rroot = os.path.realpath(root)
    if not (real == rroot or real.startswith(rroot + os.sep)):
        return "path outside the clone: " + raw
    rel = os.path.relpath(real, rroot)
    parts = rel.split(os.sep)
    low = [x.lower() for x in parts]
    if any(x in SECRET_DIR_PARTS for x in low) or ".git" in low[:1]:
        return "protected directory: " + raw
    for name in low:
        if any(fnmatch.fnmatch(name, pat) for pat in SECRET_NAME_PATTERNS):
            return "secret-looking file name: " + raw
    for sp in secret_paths_from_local(root):
        if fnmatch.fnmatch(real, os.path.realpath(sp)) or real == os.path.realpath(sp):
            return "file listed in secret_files.local"
    if tool in WRITE_TOOLS:
        if not (rel == WRITE_PREFIX or rel.startswith(WRITE_PREFIX + os.sep)):
            return "unattended runs may write only below trading/live/state/outbox/"
    return None


def split_commands(cmd):
    return [c.strip() for c in re.split(r"&&|\|\||;|\|", cmd) if c.strip()]


def check_bash(cmd):
    if not isinstance(cmd, str) or not cmd.strip():
        return "empty command"
    low = cmd.lower()
    for ch in BASH_FORBIDDEN_CHARS:
        if ch in cmd:
            return "character or sequence not allowed in an unattended command: %r" % ch
    for s in BASH_FORBIDDEN_SUBSTR:
        if s in low:
            return "not allowed in an unattended run: %r" % s
    for sub in split_commands(cmd):
        words = sub.split()
        for w in words:
            if w.startswith("/") or "=/" in w:
                return "absolute path in a command: " + w
            base = w.strip("'\"")          # case-sensitive on purpose: HEAD is a git ref, head is a program
            if base in BASH_FORBIDDEN_WORDS:
                return "program or word not allowed in an unattended run: " + base
        first = words[0]
        if first == "git":
            why = check_git(words)
            if why:
                return why
        elif first in ("python3", ".venv/bin/python"):
            if not any(words[:len(a)] == a for a in PY_ALLOWED):
                return "python entry point not on the unattended allow-list: " + " ".join(words[:3])
        elif first not in BASH_ALLOWED_FIRST:
            return "program not on the unattended allow-list: " + first
    return None


GIT_FLAG_DENY = ("--upload-pack", "--receive-pack", "--exec", "--output", "--no-index", "--ext-diff", "--textconv",
                 "--config", "--config-env", "--git-dir", "--work-tree", "--exec-path", "--namespace",
                 "--open-files-in-pager", "--super-prefix", "--attr-source", "--contents")
GIT_FETCH_FLAGS = {"--prune", "--quiet", "-q", "--tags", "--no-tags"}
GIT_BRANCH_FLAGS = {"-a", "-r", "-v", "-vv", "--list", "--show-current", "--all", "--remotes"}
REF_RE = re.compile(r"^[A-Za-z0-9_.][A-Za-z0-9_./-]*$")


def check_git(words):
    """git is allowed only as a reader of this repository: no options before the sub-command, no option
    that runs a program or reads/writes outside the repository, no remote other than 'origin'."""
    args = [w.strip("'\"") for w in words[1:]]
    if not args:
        return "git without a sub-command"
    sub = args[0]
    if sub.startswith("-"):
        return "git options before the sub-command are not allowed"
    if sub not in GIT_ALLOWED_SUB:
        return "git sub-command not allowed: " + sub
    rest = args[1:]
    for a in rest:
        la = a.lower()
        if la in ("-c", "-o") or any(la == f or la.startswith(f + "=") for f in GIT_FLAG_DENY):
            return "git option not allowed: " + a.split("=")[0]
        if "://" in a or la.startswith(("file:", "ssh:", "git@", "ext::", "http:", "https:")):
            return "remote addresses are not allowed in git commands"
    if sub == "fetch":
        pos = [a for a in rest if not a.startswith("-")]
        flags = [a for a in rest if a.startswith("-")]
        if any(f not in GIT_FETCH_FLAGS for f in flags):
            return "git fetch option not allowed"
        if pos[:1] not in ([], ["origin"]) or len(pos) > 2 or any(not REF_RE.match(x) for x in pos):
            return "git fetch is allowed only from origin"
    if sub == "branch" and any(a not in GIT_BRANCH_FLAGS for a in rest):
        return "git branch is allowed only for listing"
    return None


def decide(event, root):
    tool = event.get("tool_name") or ""
    ti = event.get("tool_input") or {}
    cwd = event.get("cwd") or root
    if tool == "Bash":
        return check_bash(ti.get("command"))
    if tool in FILE_TOOLS:
        # file patterns must stay relative and inside the clone (Grep's "pattern" is a regex: not a path)
        pats = [ti.get("pattern")] if tool == "Glob" else [ti.get("glob")] if tool == "Grep" else []
        for pat in pats:
            if isinstance(pat, str) and (pat.startswith(("/", "~")) or ".." in pat or "$" in pat):
                return "pattern may not leave the clone: " + pat
        return check_path(root, tool, ti.get(FILE_TOOLS[tool]), cwd)
    if tool in ("TodoWrite", "TaskCreate", "TaskUpdate", "TaskList", "TaskGet", "StructuredOutput"):
        return None
    return "tool not allowed in an unattended run: " + (tool or "(unknown)")


def self_test():
    import tempfile
    root = tempfile.mkdtemp()
    os.makedirs(os.path.join(root, "trading", "live", "state", "outbox", "inbox"))
    os.makedirs(os.path.join(root, "trading", "deploy"))
    t = os.path.join(root, "trading")

    def d(tool, **ti):
        return decide({"tool_name": tool, "tool_input": ti, "cwd": t}, root)
    ok = [("Read", {"file_path": "REPORT.md"}), ("Read", {"file_path": "live/state/logs/gex.log"}),
          ("Write", {"file_path": "live/state/outbox/inbox/002-x-reply.md"}),
          ("Bash", {"command": "python3 deploy/sync_reports.py --inbox"}),
          ("Bash", {"command": "python3 deploy/sync_reports.py --scan-only live/state/outbox && python3 deploy/sync_reports.py"}),
          ("Bash", {"command": "python3 deploy/tick.py --list"}), ("Bash", {"command": ".venv/bin/python -m live.status"}),
          ("Bash", {"command": "git log --oneline -n 5"}), ("Bash", {"command": "git fetch origin"}),
          ("Bash", {"command": "git show origin/server-sync:server_reports/status/latest.md"}), ("Bash", {"command": "git branch -a"}),
          ("Bash", {"command": "git diff --stat HEAD origin/claude/serene-cori-jokmev"}), ("Bash", {"command": "ls -la live/state/gex"}),
          ("Bash", {"command": "df -h ."}), ("Glob", {"pattern": "live/state/**/*.csv"}), ("Grep", {"pattern": "ERROR", "path": "live/state/logs"})]
    bad = [("Read", {"file_path": "live/.env"}), ("Read", {"file_path": "/etc/passwd"}), ("Read", {"file_path": "../../.ssh/id_rsa"}),
           ("Read", {"file_path": "deploy/secret_files.local"}), ("Read", {"file_path": "deploy/server.env"}),
           ("Write", {"file_path": "deploy/jobs.conf"}), ("Edit", {"file_path": "live/tsmom_bot.py"}),
           ("Write", {"file_path": "live/state/outbox/../../.env"}),
           ("Bash", {"command": "cat live/.env"}), ("Bash", {"command": "python3 deploy/tick.py --run tsmom_paper"}),
           ("Bash", {"command": ".venv/bin/python -m live.tsmom_bot --mode live"}), ("Bash", {"command": "git push origin HEAD"}),
           ("Bash", {"command": "ls $HOME"}), ("Bash", {"command": "ls ~"}), ("Bash", {"command": "ls /root"}),
           ("Bash", {"command": "python3 -c 'import os'"}), ("Bash", {"command": "curl https://example.com"}),
           ("Bash", {"command": "git log; rm -rf x"}), ("Bash", {"command": "ls `whoami`"}), ("Bash", {"command": "echo hi > x"}),
           ("Bash", {"command": "python3 deploy/zhao_fetch_history.py --dry-run"}), ("Bash", {"command": "bash deploy/install.sh --cron"}),
           ("Bash", {"command": "sudo ls"}), ("Bash", {"command": "git fetch --upload-pack='touch x' origin"}),
           ("Bash", {"command": "git fetch https://example.com/x.git"}), ("Bash", {"command": "git fetch evil main"}),
           ("Bash", {"command": "git -c core.pager=x log"}), ("Bash", {"command": "git diff --no-index a b"}),
           ("Bash", {"command": "git log --output=live/x"}), ("Bash", {"command": "git branch -D main"}),
           ("Bash", {"command": "git grep -O x"}), ("Bash", {"command": "git show --ext-diff HEAD"}), ("Bash", {"command": "git config user.name x"}), ("Bash", {"command": "ls .."}),
           ("Glob", {"pattern": "/etc/**"}), ("Glob", {"pattern": "../../**/*.env"}), ("Grep", {"pattern": "x", "glob": "../**"}),
           ("WebFetch", {"url": "https://example.com"}), ("Agent", {"prompt": "x"}), ("Bash", {"command": ""})]
    fails = [("should allow", x) for x in ok if d(*[x[0]], **x[1]) is not None] + \
            [("should deny", x) for x in bad if d(*[x[0]], **x[1]) is None]
    # a symlink inside the outbox pointing outside must not allow a write outside
    os.symlink("/tmp", os.path.join(t, "live", "state", "outbox", "lnk"))
    if d("Write", file_path="live/state/outbox/lnk/x.txt") is None:
        fails.append(("should deny", "symlink escape"))
    with open(os.path.join(t, "deploy", "secret_files.local"), "w") as f:
        f.write(os.path.join(t, "live", "state", "zhao_copy.txt") + "\n")
    if d("Read", file_path="live/state/zhao_copy.txt") is None:
        fails.append(("should deny", "secret_files.local entry"))
    for f_ in fails:
        print("FAIL", f_)
    print("guard self-test: %d allow cases, %d deny cases, %d failures" % (len(ok), len(bad) + 2, len(fails)))
    return 1 if fails else 0


def main():
    if "--self-test" in sys.argv:
        sys.exit(self_test())
    try:
        root = os.environ.get("GUARD_ROOT") or ""
        if not root or not os.path.isdir(root):
            deny("GUARD_ROOT is not set")
        event = json.load(sys.stdin)
        reason = decide(event, root)
    except SystemExit:
        raise
    except Exception as e:  # fail closed, never echo input
        deny("internal error (%s)" % type(e).__name__)
    if reason:
        deny(reason)
    sys.exit(0)


if __name__ == "__main__":
    main()
