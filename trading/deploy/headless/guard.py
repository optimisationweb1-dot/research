#!/usr/bin/env python3
"""PreToolUse guard for the UNATTENDED inbox run (automation level 2). Standard library only, Python 3.8+.

Claude Code calls this before every tool call and passes the call as JSON on stdin. Treat this file as the
ONLY thing between a hostile inbox task and the server: `--permission-mode dontAsk` + `--allowedTools`
(deploy/inbox_agent.sh) match command prefixes and cannot judge arguments. Everything here is an
ALLOW-LIST and fails closed: what is not explicitly recognised is denied.

  Bash      one of a few programs, each with a fixed set of options; no quoting, no expansion, no
            redirection, no pipes (only `&&` between commands); every path argument is resolved and
            must be a non-secret file inside the clone; the working directory must be trading/.
            git is a READER of this repository (status, log, show, diff summary, fetch origin, branch
            listing, rev-parse): every option is on a list, nothing that writes a file, runs a program
            or reads outside the object database.
  Read      regular, non-secret, not hard-linked files inside the clone; no symbolic link on the way;
            never .git, .env*, key/credential names, deploy/*.local, deploy/server.env, the agent's
            own settings, or a file named in deploy/secret_files.local.
  Write     only new or existing regular files below trading/live/state/outbox/ with plain names.
  Glob      names only, inside the clone.     Grep  only a sub-tree that holds no secret-looking name.
  Edit / MultiEdit   as Write.                 Everything else (network, agents, notebooks, MCP): denied.

Decision protocol (Claude Code hooks): exit 0 with no output = no objection (the permission rules of
the session still apply); a JSON object with permissionDecision "deny" = blocked. An internal error, a
time-out or an unreadable event blocks too. The guard never answers "allow".

Usage (written into the session settings by deploy/inbox_agent.sh):
    python3 -I guard.py --root /abs/clone [--log FILE --run ID]
    GUARD_ROOT=/abs/clone python3 guard.py          (older form, still accepted)
    python3 deploy/headless/guard.py --self-test     (the full attack suite is deploy/test_guard.py)
"""
import fnmatch
import json
import os
import re
import signal
import stat
import sys
import time
import unicodedata

VERSION = 2

# ------------------------------------------------------------------------------------------- names

SECRET_NAME_PATTERNS = [
    "*.env*", ".env*", "env", "*.pem", "*.key", "*.keys", "*.p12", "*.pfx", "*.kdbx", "*.kdb", "*.jks",
    "*.keystore", "*.ppk", "*.gpg", "*.asc", "*.age", "id_rsa*", "id_dsa*", "id_ed25519*", "id_ecdsa*",
    ".git-credentials*", ".netrc*", "_netrc", ".npmrc", ".pypirc", ".htpasswd", ".pgpass", ".my.cnf",
    "credentials*", "*credential*", "*secret*", "*.local", "*.local.*", "*.salt", "authorized_keys*",
    "known_hosts*", "*token*", "*apikey*", "*api_key*", "*api-key*", "*passw*", "*passphrase*", "*cookie*",
    "wallet.dat", "*.wallet", "keystore*", "*mnemonic*", "*seed_phrase*", "*seedphrase*", "*.bash_history", "*_history", "shadow",
    "*privkey*", "*private_key*", "*private-key*", "*keyfile*", "salt", "*.salt.*",
    # copies of a crontab (install.sh --cron / --uninstall keep the previous one in live/state/tick/): in case A
    # they hold the old bot's cron line, with its token if it carries one (round 3, recheck_operator L2)
    "crontab*",
]
# zhao_raw: the private working copies of the old bot's journals and logs (deploy/ZHAO_AUDIT.md);
# .zhao_fetch: the salt of the order-id hashes (deploy/zhao_fetch_history.py). Neither is for an unattended run.
SECRET_DIR_PARTS = {".git", ".ssh", ".gnupg", ".aws", ".claude", ".config", ".docker", ".kube", ".azure",
                    ".gcloud", ".password-store", "inbox_agent", "zhao_raw", ".zhao_fetch"}
T_REL = "trading"
STATE_REL = os.path.join("trading", "live", "state")
OUTBOX_REL = os.path.join("trading", "live", "state", "outbox")
PLAIN_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,119}\Z")
MAX_PATH_LEN = 400
MAX_CMD_LEN = 600
GREP_WALK_LIMIT = 20000
ALARM_S = 10

# ------------------------------------------------------------------------------------------- output


class Deny(Exception):
    pass


def emit_deny(reason):
    print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                                             "permissionDecisionReason": "guard: " + reason}}))
    sys.stdout.flush()


# ------------------------------------------------------------------------------------------- paths

def _norm_name(name):
    """Lower-case, compatibility-normalised, without trailing dots and spaces: '.ENV', '.env.' and
    full-width look-alikes all compare as '.env'."""
    return unicodedata.normalize("NFKC", name).casefold().rstrip(". ")


def secret_name(name):
    n = _norm_name(name)
    if not n:
        return True
    return any(fnmatch.fnmatchcase(n, pat) for pat in SECRET_NAME_PATTERNS)


def parts_problem(rel):
    """Why a clone-relative path may not be touched, judged by its names alone (None = fine)."""
    for comp in rel.split(os.sep):
        if comp in ("", "."):
            continue
        n = _norm_name(comp)
        if n in SECRET_DIR_PARTS or comp in SECRET_DIR_PARTS:
            return "protected directory"
        if secret_name(comp):
            return "secret-looking name"
    return None


def secret_listing(root):
    out = []
    p = os.path.join(root, "trading", "deploy", "secret_files.local")
    try:
        with open(p, encoding="utf-8", errors="replace") as f:
            for line in f:
                line = line.strip()
                if line and not line.startswith("#"):
                    line = os.path.expanduser(line)
                    if not os.path.isabs(line):
                        line = os.path.join(root, "trading", line)
                    out.append(line)
    except OSError:
        pass
    return out


def listed_secret(root, real):
    for entry in secret_listing(root):
        try:
            ereal = os.path.realpath(entry)
        except (OSError, ValueError):
            continue
        if real == ereal or real.startswith(ereal.rstrip(os.sep) + os.sep):
            return True
        if any(ch in entry for ch in "*?[") and (fnmatch.fnmatch(real, entry) or fnmatch.fnmatch(real, ereal)):
            return True
    return False


def resolve(root, cwd, raw, what="path"):
    """Clone-relative path of `raw` after every check that does not depend on the tool. Raises Deny.
    The path may not exist yet. Returns (absolute real path, path relative to the real clone root)."""
    if not isinstance(raw, str) or not raw:
        raise Deny("empty %s" % what)
    if len(raw) > MAX_PATH_LEN:
        raise Deny("%s too long" % what)
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in raw):
        raise Deny("control character in a %s" % what)
    if raw.startswith("~"):
        raise Deny("home-relative %s" % what)
    rroot = os.path.realpath(root)
    rcwd = os.path.realpath(cwd or root)
    if not (rcwd == rroot or rcwd.startswith(rroot + os.sep)):
        raise Deny("working directory outside the clone")
    if ".." in raw.replace("\\", "/").split("/"):
        raise Deny("parent-directory hop in a %s" % what)
    lexical = os.path.normpath(raw if os.path.isabs(raw) else os.path.join(rcwd, raw))
    if os.path.isabs(raw):                      # an absolute path may spell the clone with or without symlinks
        for base in (os.path.abspath(root), rroot):
            if lexical == base or lexical.startswith(base + os.sep):
                lexical = os.path.normpath(os.path.join(rroot, os.path.relpath(lexical, base)))
                break
    real = os.path.realpath(lexical)
    for p in (lexical, real):
        if not (p == rroot or p.startswith(rroot + os.sep)):
            raise Deny("%s outside the clone" % what)
    if real != lexical:
        raise Deny("symbolic link on the way to this %s" % what)
    rel = os.path.relpath(real, rroot)
    why = parts_problem(rel)
    if why:
        raise Deny("%s (%s)" % (why, what))
    if listed_secret(root, real):
        raise Deny("file listed in secret_files.local")
    try:
        st = os.lstat(real)
    except OSError:
        st = None
    if st is not None:
        if stat.S_ISLNK(st.st_mode):
            raise Deny("symbolic link")
        if not (stat.S_ISREG(st.st_mode) or stat.S_ISDIR(st.st_mode)):
            raise Deny("not a regular file or directory")
        if stat.S_ISREG(st.st_mode) and st.st_nlink != 1:
            raise Deny("file with more than one hard link")
    return real, rel, st


def under(rel, prefix, strict=True):
    return rel.startswith(prefix + os.sep) or (not strict and rel == prefix)


def tree_problem(root, real):
    """Why a content search of this sub-tree is refused: it must hold no secret-looking name and no link."""
    seen = 0
    for cur, dirs, files in os.walk(real, followlinks=False):
        for name in dirs + files:
            seen += 1
            if seen > GREP_WALK_LIMIT:
                return "too many files below it: name a smaller folder"
            full = os.path.join(cur, name)
            if os.path.islink(full):
                return "it contains a symbolic link"
            if name in SECRET_DIR_PARTS or _norm_name(name) in SECRET_DIR_PARTS or secret_name(name):
                return "it contains a secret-looking name: name a smaller folder"
            if listed_secret(root, full):
                return "it contains a file listed in secret_files.local"
    return None


# ------------------------------------------------------------------------------------------- file tools

TOOL_KEYS = {
    "Read": {"file_path", "offset", "limit", "pages"},
    "Write": {"file_path", "content"},
    "Edit": {"file_path", "old_string", "new_string", "replace_all"},
    "MultiEdit": {"file_path", "edits"},
    "Glob": {"pattern", "path"},
    "Grep": {"pattern", "path", "glob", "type", "output_mode", "-i", "-n", "-A", "-B", "-C", "-o", "context",
             "head_limit", "offset", "multiline"},
    "Bash": {"command", "description", "timeout", "run_in_background", "dangerouslyDisableSandbox"},
}
PATTERN_OK_RE = re.compile(r"^[A-Za-z0-9_.,*?\[\]{}!/ +@=-]{1,200}\Z")


def check_pattern(pat, what):
    if pat is None:
        return
    if not isinstance(pat, str) or not PATTERN_OK_RE.match(pat):
        raise Deny("%s has characters that are not allowed" % what)
    if pat.startswith(("/", "~")) or ".." in pat.split("/"):
        raise Deny("%s may not leave the clone" % what)


def check_file_tool(root, tool, ti, cwd):
    if tool == "Read":
        real, rel, st = resolve(root, cwd, ti.get("file_path"))
        if st is not None and stat.S_ISDIR(st.st_mode):
            raise Deny("Read needs a file")
        return
    if tool in ("Write", "Edit", "MultiEdit"):
        real, rel, st = resolve(root, cwd, ti.get("file_path"))
        if not under(rel, OUTBOX_REL):
            raise Deny("unattended runs may write only below trading/live/state/outbox/")
        if st is not None and not stat.S_ISREG(st.st_mode):
            raise Deny("the target is not a regular file")
        inner = os.path.relpath(rel, OUTBOX_REL).split(os.sep)
        if len(inner) > 4 or any(not PLAIN_NAME_RE.match(x) for x in inner):
            raise Deny("outbox names: letters, digits, dot, dash, underscore; at most 3 folders deep")
        content = ti.get("content")
        if content is not None and (not isinstance(content, str) or len(content) > 2 * 1024 * 1024):
            raise Deny("content too large")
        return
    if tool == "Glob":
        check_pattern(ti.get("pattern"), "pattern")
        if not isinstance(ti.get("pattern"), str):
            raise Deny("Glob needs a pattern")
        base = ti.get("path")
        real, rel, st = resolve(root, cwd, base if base not in (None, "") else ".")
        if st is None or not stat.S_ISDIR(st.st_mode):
            raise Deny("Glob needs an existing folder")
        return
    if tool == "Grep":
        check_pattern(ti.get("glob"), "glob")
        base = ti.get("path")
        real, rel, st = resolve(root, cwd, base if base not in (None, "") else ".")
        if st is None:
            raise Deny("Grep needs an existing file or folder")
        if stat.S_ISDIR(st.st_mode):
            why = tree_problem(root, real)
            if why:
                raise Deny("Grep refused here: " + why)
        return
    raise Deny("tool not allowed in an unattended run: " + tool)


# ------------------------------------------------------------------------------------------- bash

BASH_CHARS_RE = re.compile(r"^[A-Za-z0-9 _./:=,@%+^~&-]+\Z")
WORD_RE = re.compile(r"^[A-Za-z0-9_.-]+\Z")
NUM_RE = re.compile(r"^[0-9]{1,6}\Z")
FLOAT_RE = re.compile(r"^-?[0-9]{1,12}(\.[0-9]{1,12})?\Z")
REV_ATOM = r"[A-Za-z0-9_][A-Za-z0-9_./@-]*(?:[~^][0-9]{0,3})*"
REV_RE = re.compile(r"^%s(?:\.{2,3}%s)?\Z" % (REV_ATOM, REV_ATOM))
REVPATH_RE = re.compile(r"^(%s):([A-Za-z0-9_][A-Za-z0-9_./-]*)\Z" % REV_ATOM)
BRANCH_RE = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_./-]{0,150}\Z")
FORMAT_RE = re.compile(r"^[A-Za-z0-9%:_.,/@+-]{0,80}\Z")
DATE_FMT_RE = re.compile(r"^\+[A-Za-z0-9%:_./-]{1,40}\Z")
DATE_WORD_RE = re.compile(r"^[A-Za-z0-9:._-]{1,30}\Z")


class Cmd(object):
    def __init__(self, root, cwd):
        self.root = root
        self.cwd = cwd

    def path(self, tok, what="path", must_exist=False, below=None, kind=None):
        if tok.startswith("-"):
            raise Deny("a %s may not start with a dash" % what)
        if os.path.isabs(tok):
            raise Deny("absolute path in a command")
        real, rel, st = resolve(self.root, self.cwd, tok, what)
        if below is not None and not under(rel, below, strict=False):
            raise Deny("%s must be below %s" % (what, below))
        if must_exist and st is None:
            raise Deny("%s does not exist" % what)
        if kind == "file" and st is not None and not stat.S_ISREG(st.st_mode):
            raise Deny("%s must be a file" % what)
        if kind == "dir" and st is not None and not stat.S_ISDIR(st.st_mode):
            raise Deny("%s must be a folder" % what)
        return rel


def _cluster(tok, letters):
    return len(tok) >= 2 and tok[0] == "-" and tok[1] != "-" and all(c in letters for c in tok[1:])


def cmd_ls(c, args):
    paths = 0
    for a in args:
        if a.startswith("-"):
            if not _cluster(a, "lahtrS1dR"):
                raise Deny("ls option not allowed: " + a)
        else:
            c.path(a)
            paths += 1
    if paths > 6:
        raise Deny("too many paths")


def cmd_du(c, args):
    i, paths = 0, 0
    while i < len(args):
        a = args[i]
        if a in ("-d", "--max-depth"):
            if i + 1 >= len(args) or not NUM_RE.match(args[i + 1]):
                raise Deny("du -d needs a number")
            i += 1
        elif re.match(r"^--max-depth=[0-9]{1,3}\Z", a) or _cluster(a, "shack"):
            pass
        elif a.startswith("-"):
            raise Deny("du option not allowed: " + a)
        else:
            c.path(a)
            paths += 1
        i += 1
    if paths > 6:
        raise Deny("too many paths")


def cmd_df(c, args):
    for a in args:
        if a.startswith("-"):
            if not _cluster(a, "hkmT"):
                raise Deny("df option not allowed: " + a)
        else:
            c.path(a)


def cmd_date(c, args):
    for a in args:
        if a in ("-u", "--utc", "-R", "-I", "-Iseconds", "--iso-8601", "--iso-8601=seconds", "--rfc-3339=seconds"):
            continue
        if DATE_FMT_RE.match(a):
            continue
        raise Deny("date argument not allowed: " + a)


def cmd_wc(c, args):
    paths = 0
    for a in args:
        if a.startswith("-"):
            if not _cluster(a, "lcwmL"):
                raise Deny("wc option not allowed: " + a)
        else:
            c.path(a, must_exist=True, kind="file")
            paths += 1
    if not 1 <= paths <= 10:
        raise Deny("wc needs 1 to 10 files")


def cmd_uptime(c, args):
    if args:
        raise Deny("uptime takes no arguments here")


def cmd_free(c, args):
    for a in args:
        if not _cluster(a, "hmgbkt"):
            raise Deny("free option not allowed: " + a)


# git: every option is on a list. Value options are (regex) entries; "=" forms only.
GIT_SHOW_FLAGS = {"--stat", "--shortstat", "--numstat", "--name-only", "--name-status", "--oneline", "--no-color",
                  "--no-patch", "-s", "-p", "--patch", "--abbrev-commit", "--no-abbrev-commit", "--decorate",
                  "--no-decorate", "--no-textconv", "--no-ext-diff", "--summary", "--first-parent",
                  "--no-merges", "--merges", "--reverse", "--graph", "--no-renames",
                  "--date-order", "--topo-order", "--no-notes", "--left-right", "--cherry-pick", "--no-walk"}
GIT_SHOW_VALUES = [re.compile(p) for p in (
    r"^-[0-9]{1,5}\Z", r"^--max-count=[0-9]{1,5}\Z", r"^--skip=[0-9]{1,6}\Z", r"^-U[0-9]{1,3}\Z",
    r"^--unified=[0-9]{1,3}\Z", r"^--abbrev=[0-9]{1,2}\Z", r"^--stat=[0-9,]{1,12}\Z",
    r"^--date=(iso|iso-strict|short|unix|relative|rfc|raw|default|local)\Z",
    r"^--(since|until|after|before)=[A-Za-z0-9:._+-]{1,40}\Z", r"^--diff-filter=[A-Za-z]{1,12}\Z")]
GIT_SUMMARY = {"--stat", "--shortstat", "--numstat", "--name-only", "--name-status", "--summary"}
GIT_STATUS_FLAGS = {"-s", "--short", "-b", "--branch", "--porcelain", "--porcelain=v1",
                    "--untracked-files=no", "--untracked-files=normal", "--untracked-files=all", "-uno", "-unormal",
                    "-uall", "--ignored", "--no-renames", "--ahead-behind", "--no-ahead-behind", "--long"}
GIT_FETCH_FLAGS = {"--prune", "--quiet", "-q", "--no-tags", "--dry-run"}
GIT_BRANCH_FLAGS = {"-a", "-r", "-v", "-vv", "--list", "--show-current", "--all", "--remotes", "--no-color"}
GIT_REVPARSE_FLAGS = {"--short", "--abbrev-ref", "--verify", "-q", "--quiet", "--is-inside-work-tree",
                      "--show-prefix", "--symbolic-full-name"}


HEAD_REV_RE = re.compile(r"^HEAD(?:[~^][0-9]{0,3})*\Z")
INBOX_PATH_RE = re.compile(r"(?:^|/)deploy/inbox(?:/|\Z)")


def git_rev(c, tok):
    """A revision, a range, or rev:path. Never the index (':path'), never a secret-looking name."""
    m = REVPATH_RE.match(tok)
    if m:
        rev, path = m.group(1), m.group(2)
        if ".." in path.split("/"):
            raise Deny("parent-directory hop in a git path")
        if INBOX_PATH_RE.search(os.path.normpath(path).replace(os.sep, "/")) and not HEAD_REV_RE.match(rev):
            # a task on the remote branch can be written by anybody who can push; the tasks of an unattended run
            # are the files of this checkout (they came with an update that a person approved)
            raise Deny("task files are read from this checkout only (deploy/inbox/...), not from another branch")
        why = parts_problem(path.replace("/", os.sep))
        if why:
            raise Deny("%s in a git path" % why)
        tok = rev
    if not REV_RE.match(tok) or len(tok) > 200:
        raise Deny("git argument not allowed: " + tok[:60])
    for piece in re.split(r"\.{2,3}", tok):
        why = parts_problem(piece.replace("/", os.sep))
        if why:
            raise Deny("%s in a git revision" % why)
        if ".." in piece.split("/") or piece.endswith(".lock") or "@" in piece and piece != "@":
            raise Deny("git revision not allowed: " + piece[:60])
        if "stash" in piece.lower():             # a stash holds local edits that were never committed
            raise Deny("the stash is not readable in an unattended run")


def git_pathspec(c, tok):
    if not re.match(r"^[A-Za-z0-9_.][A-Za-z0-9_./-]*\Z", tok):
        raise Deny("git path not allowed: " + tok[:60])
    c.path(tok, "git path")


def git_show_like(c, sub, args):
    """log / show / diff: read the object database only."""
    revs, summary, after_dd, n_paths = 0, False, False, 0
    commits, quiet, paths, rev_toks = 0, False, [], []
    i = 0
    while i < len(args):
        a = args[i]
        i += 1
        if after_dd:
            git_pathspec(c, a)
            paths.append(a)
            n_paths += 1
            continue
        if a == "--":
            after_dd = True
            continue
        if a == "-n":
            if i >= len(args) or not NUM_RE.match(args[i]):
                raise Deny("git -n needs a number")
            i += 1
            continue
        if a.startswith("-"):
            if a in GIT_SHOW_FLAGS or any(r.match(a) for r in GIT_SHOW_VALUES):
                summary = summary or a in GIT_SUMMARY or a.startswith("--stat=")
                quiet = quiet or a in ("-s", "--no-patch")
                continue
            m = re.match(r"^--(format|pretty)=(.*)\Z", a)
            if m and FORMAT_RE.match(m.group(2)) and "%G" not in m.group(2):      # %G.. runs gpg
                continue
            raise Deny("git %s option not allowed: %s" % (sub, a.split("=")[0][:40]))
        git_rev(c, a)
        revs += 1
        rev_toks.append(a)
        if not REVPATH_RE.match(a):
            commits += 1
    if revs > 4 or n_paths > 8:
        raise Deny("too many git arguments")
    # A patch prints file CONTENT from the history, where a file that was committed by mistake and removed
    # later (a key file, a local commit that never left the server) is still stored. So content is shown
    # only for files that are named one by one, exist now and pass the same checks as Read.
    wants_patch = any(a in ("-p", "--patch") or a.startswith(("-U", "--unified")) for a in args)
    if sub == "show" and (commits or revs == 0) and not summary and not quiet:
        wants_patch = True                          # "git show <commit>" prints the patch by default
    if wants_patch and sub in ("log", "show"):
        if not paths:
            raise Deny("git %s prints file content here: add --stat / --name-only / -s for a summary, or name "
                       "the files after -- (for one file of a commit use git show REV:path)" % sub)
        for a in paths:
            rel = c.path(a, "git path", must_exist=True, kind="file")
            if INBOX_PATH_RE.search(rel.replace(os.sep, "/")) and any(not HEAD_REV_RE.match(r) for r in rev_toks):
                raise Deny("task files are read from this checkout only, not from another branch")
    if sub == "diff":
        # never the content of the working tree or of the index: local edits may hold what git never saw
        if any(a in ("-p", "--patch") or a.startswith(("-U", "--unified")) for a in args):
            raise Deny("git diff is allowed only as a summary, without a patch")
        if not summary:
            raise Deny("git diff is allowed only as a summary (--stat, --name-only, --name-status, --numstat)")
    if sub == "show" and revs == 0:
        pass                                        # HEAD


def cmd_git(c, args):
    if not args:
        raise Deny("git without a sub-command")
    sub, rest = args[0], args[1:]
    if sub.startswith("-"):
        raise Deny("git options before the sub-command are not allowed")
    if sub in ("log", "show", "diff"):
        return git_show_like(c, sub, rest)
    if sub == "status":
        for a in rest:
            if a not in GIT_STATUS_FLAGS:
                raise Deny("git status option not allowed: " + a[:40])
        return
    if sub == "fetch":
        flags = [a for a in rest if a.startswith("-")]
        pos = [a for a in rest if not a.startswith("-")]
        if any(f not in GIT_FETCH_FLAGS for f in flags):
            raise Deny("git fetch option not allowed")
        if pos[:1] != ["origin"] or len(pos) > 2:
            raise Deny("git fetch is allowed only as: git fetch --no-tags origin [branch]")
        if "--no-tags" not in flags:
            # a tag called origin/<branch> would be fetched too, and git resolves the name origin/<branch> to the
            # TAG before the remote branch: every later "git show origin/<branch>:..." would read the wrong commit
            raise Deny("git fetch needs --no-tags here: git fetch --no-tags origin [branch]")
        for b in pos[1:]:
            if not BRANCH_RE.match(b) or ".." in b or b.startswith("refs/") or parts_problem(b.replace("/", os.sep)):
                raise Deny("git fetch takes a plain branch name only")
        return
    if sub == "branch":
        if any(a not in GIT_BRANCH_FLAGS for a in rest):
            raise Deny("git branch is allowed only for listing")
        return
    if sub == "rev-parse":
        n = 0
        for a in rest:
            if a in GIT_REVPARSE_FLAGS or re.match(r"^--short=[0-9]{1,2}\Z", a):
                continue
            if a.startswith("-"):
                raise Deny("git rev-parse option not allowed: " + a[:40])
            git_rev(c, a)
            n += 1
        if n > 2:
            raise Deny("too many git arguments")
        return
    raise Deny("git sub-command not allowed: " + sub[:30])


# python entry points -------------------------------------------------------------------------

JA_FLAGS = {"--show-mapping", "--dayfirst", "--monthfirst", "--signed-qty", "--ascii", "--quiet", "--help", "-h",
            "--version"}
JA_VALUES = {
    "--kind": re.compile(r"^(auto|trades|fills)\Z"), "--exchange": re.compile(r"^(auto|bingx|bitunix|generic)\Z"),
    "--pnl-is": re.compile(r"^(auto|net|gross)\Z"), "--funding-sign": re.compile(r"^(negative-paid|positive-paid)\Z"),
    "--map": re.compile(r"^[A-Za-z0-9_.]{1,40}=[A-Za-z0-9_.%:/+-]{1,60}\Z"),
    "--fee-asset-price": re.compile(r"^[A-Za-z0-9]{1,12}=[0-9]{1,12}(\.[0-9]{1,12})?\Z"),
    "--tz": re.compile(r"^[A-Za-z0-9_+:/-]{1,40}\Z"), "--datefmt": re.compile(r"^[A-Za-z0-9%:/._-]{1,40}\Z"),
    "--delimiter": re.compile(r"^(,|tab)\Z"), "--encoding": re.compile(r"^(utf-8|utf8|utf-8-sig|utf-16|cp125[0-2]|cp866|latin-1|latin1|iso-8859-1|ascii)\Z"),
    "--sheet": NUM_RE, "--seed": NUM_RE, "--symbol": re.compile(r"^[A-Za-z0-9_/:-]{1,30}\Z"),
    "--label": re.compile(r"^[A-Za-z0-9_-]{1,30}\Z"),
    "--qty-mult": FLOAT_RE, "--equity-usd": FLOAT_RE, "--other-costs-usd": FLOAT_RE, "--maker-fee-bps": FLOAT_RE,
    "--taker-fee-bps": FLOAT_RE,
}
JA_IN_FILES = {"--funding", "--equity", "--cashflows", "--changes"}
JA_OUT_DIRS = {"--out-dir", "--export-dir"}
JA_OUT_FILES = {"--out-md", "--out-json"}


def py_journal_audit(c, args):
    i, inputs = 0, 0
    while i < len(args):
        a = args[i]
        i += 1
        name, eq, val = a.partition("=")
        if a in JA_FLAGS:
            continue
        if a.startswith("--"):
            if name not in JA_VALUES and name not in JA_IN_FILES | JA_OUT_DIRS | JA_OUT_FILES:
                raise Deny("journal_audit option not allowed: " + name[:40])
            if not eq:
                if i >= len(args):
                    raise Deny("journal_audit option without a value: " + name)
                val = args[i]
                i += 1
            if name in JA_VALUES:
                if not JA_VALUES[name].match(val):
                    raise Deny("journal_audit value not allowed for " + name)
            elif name in JA_IN_FILES:
                c.path(val, "input file", must_exist=True, below=STATE_REL, kind="file")
            elif name in JA_OUT_DIRS:
                c.path(val, "output folder", below=OUTBOX_REL, kind="dir")
            else:
                rel = c.path(val, "output file", below=OUTBOX_REL, kind="file")
                if rel == OUTBOX_REL or not PLAIN_NAME_RE.match(os.path.basename(rel)):
                    raise Deny("output file name not allowed")
            continue
        if a.startswith("-"):
            raise Deny("journal_audit option not allowed: " + a[:40])
        c.path(a, "journal file", must_exist=True, below=STATE_REL, kind="file")
        inputs += 1
    if inputs > 6:
        raise Deny("too many journal files")


def py_sync_reports(c, args):
    rest = [a for a in args if a not in ("--verbose", "-v")]
    if rest in ([], ["--inbox"], ["--dry-run"]):
        return
    if len(rest) == 2 and rest[0] == "--scan-only":
        c.path(rest[1], "scan target", must_exist=True, below=OUTBOX_REL)
        return
    raise Deny("sync_reports.py: only no argument, --inbox, --dry-run or --scan-only <path in the outbox>")


def cmd_python3(c, args):
    if args[:1] == ["deploy/sync_reports.py"]:
        return py_sync_reports(c, args[1:])
    if args[:1] == ["deploy/tick.py"]:
        if args[1:] in (["--list"], ["--status-json"], ["--check-config"]):
            return
        raise Deny("tick.py: only --list, --status-json or --check-config")
    if args[:1] == ["deploy/journal_audit.py"]:
        return py_journal_audit(c, args[1:])
    raise Deny("python entry point not on the unattended allow-list")


def cmd_venv_python(c, args):
    if args in (["-m", "live.status"], ["-m", "live.status", "--no-net"], ["-m", "live.analysis.run_all"]):
        return
    raise Deny("python entry point not on the unattended allow-list")


PROGRAMS = {"ls": cmd_ls, "du": cmd_du, "df": cmd_df, "date": cmd_date, "wc": cmd_wc, "uptime": cmd_uptime,
            "free": cmd_free, "git": cmd_git, "python3": cmd_python3, ".venv/bin/python": cmd_venv_python}
# files the entry points above are started from: they must be the real, regular files of the clone
ENTRY_FILES = {"python3": ("deploy/sync_reports.py", "deploy/tick.py", "deploy/journal_audit.py")}


def check_bash(root, cwd, ti):
    cmd = ti.get("command")
    if not isinstance(cmd, str) or not cmd.strip():
        raise Deny("empty command")
    if ti.get("run_in_background") or ti.get("dangerouslyDisableSandbox"):
        raise Deny("background or unsandboxed commands are not allowed")
    if len(cmd) > MAX_CMD_LEN:
        raise Deny("command too long")
    if not BASH_CHARS_RE.match(cmd):
        bad = sorted(set(ch for ch in cmd if not BASH_CHARS_RE.match(ch)))
        raise Deny("character not allowed in an unattended command: %r (no quotes, pipes, redirection, "
                   "variables, wildcards or line breaks)" % "".join(bad)[:12])
    rroot = os.path.realpath(root)
    if os.path.realpath(cwd or "") != os.path.join(rroot, T_REL):
        raise Deny("commands run only from the trading/ directory of the clone")
    parts = cmd.split("&&")
    if len(parts) > 3:
        raise Deny("at most three commands joined by &&")
    c = Cmd(root, os.path.join(rroot, T_REL))
    for part in parts:
        if "&" in part:
            raise Deny("only && may join commands")
        words = part.split()
        if not words:
            raise Deny("empty command")
        prog, args = words[0], words[1:]
        if prog not in PROGRAMS:
            raise Deny("program not on the unattended allow-list: " + prog[:40])
        for w in args:
            if w.startswith("~") or "=~" in w or ":~" in w:
                raise Deny("home-relative argument")
        if prog == ".venv/bin/python":
            # the interpreter itself is a link into the system: check only that it sits in the clone's venv
            if not os.path.lexists(os.path.join(rroot, T_REL, ".venv", "bin", "python")):
                raise Deny("no venv interpreter")
        for entry in ENTRY_FILES.get(prog, ()):
            if args[:1] == [entry]:
                c.path(entry, "script", must_exist=True, kind="file")
        PROGRAMS[prog](c, args)


# ------------------------------------------------------------------------------------------- decision

NEUTRAL_TOOLS = ("TodoWrite",)


def decide(event, root):
    """Reason for a denial, or None when the guard has no objection."""
    try:
        if not isinstance(event, dict):
            raise Deny("unreadable event")
        if event.get("hook_event_name") not in (None, "PreToolUse"):
            raise Deny("not a PreToolUse event")
        tool = event.get("tool_name")
        ti = event.get("tool_input")
        if not isinstance(tool, str) or not tool:
            raise Deny("tool not allowed in an unattended run: (unknown)")
        if ti is None:
            ti = {}
        if not isinstance(ti, dict):
            raise Deny("unreadable tool input")
        cwd = event.get("cwd") or os.path.join(root, T_REL)
        if not isinstance(cwd, str):
            raise Deny("unreadable working directory")
        if tool in NEUTRAL_TOOLS:
            return None
        if tool not in TOOL_KEYS:
            raise Deny("tool not allowed in an unattended run: " + tool[:60])
        extra = sorted(k for k in ti if k not in TOOL_KEYS[tool])
        if extra:
            raise Deny("unknown %s parameter %r (the guard does not know what it does)" % (tool, str(extra[0])[:40]))
        if not root or not os.path.isdir(root):
            raise Deny("the clone root is not set")
        if tool == "Bash":
            check_bash(root, cwd, ti)
        else:
            check_file_tool(root, tool, ti, cwd)
        return None
    except Deny as d:
        return str(d) or "denied"
    except Exception as e:                       # fail closed, never echo input
        return "internal error (%s)" % type(e).__name__


# ------------------------------------------------------------------------------------------- self-test

def self_test():
    """A small smoke test that needs nothing but this file. The attack suite is deploy/test_guard.py."""
    import tempfile
    root = os.path.realpath(tempfile.mkdtemp(prefix="guard-selftest-"))
    t = os.path.join(root, "trading")
    for d in ("live/state/outbox/inbox", "live/state/logs", "deploy/inbox", ".venv/bin", "live/state/inbox_agent"):
        os.makedirs(os.path.join(t, d))
    for name, text in (("REPORT.md", "x"), ("live/.env", "BINGX_SECRET=x"), ("deploy/sync_reports.py", ""),
                       ("deploy/tick.py", ""), ("deploy/journal_audit.py", ""), ("deploy/server.env", ""),
                       ("deploy/jobs.conf", ""), ("live/state/logs/gex.log", "x"), ("live/state/trades_paper.csv", "x"),
                       ("live/state/outbox/a.md", "x"), (".venv/bin/python", "")):
        with open(os.path.join(t, name), "w") as f:
            f.write(text)

    def d(tool, **ti):
        return decide({"tool_name": tool, "tool_input": ti, "cwd": t, "hook_event_name": "PreToolUse"}, root)
    ok = [("Read", {"file_path": "REPORT.md"}), ("Read", {"file_path": "live/state/logs/gex.log"}),
          ("Write", {"file_path": "live/state/outbox/inbox/002-x-reply.md", "content": "x"}),
          ("Bash", {"command": "python3 deploy/sync_reports.py --inbox"}),
          ("Bash", {"command": "python3 deploy/sync_reports.py --scan-only live/state/outbox && python3 deploy/sync_reports.py"}),
          ("Bash", {"command": "python3 deploy/tick.py --list"}), ("Bash", {"command": ".venv/bin/python -m live.status"}),
          ("Bash", {"command": "git log --oneline -n 5"}), ("Bash", {"command": "git fetch --no-tags origin"}),
          ("Bash", {"command": "git show origin/server-sync:server_reports/status/latest.md"}),
          ("Bash", {"command": "git branch -a"}), ("Bash", {"command": "git rev-parse --short HEAD"}),
          ("Bash", {"command": "git diff --stat HEAD origin/claude/serene-cori-jokmev"}),
          ("Bash", {"command": "ls -la live/state/logs"}), ("Bash", {"command": "df -h ."}),
          ("Bash", {"command": "python3 deploy/journal_audit.py live/state/trades_paper.csv --out-dir live/state/outbox"}),
          ("Glob", {"pattern": "live/state/**/*.csv"}), ("Grep", {"pattern": "ERROR", "path": "live/state/logs"})]
    bad = [("Read", {"file_path": "live/.env"}), ("Read", {"file_path": "/etc/passwd"}),
           ("Read", {"file_path": "live/state/tick/crontab.backup.20261207T101500Z"}),
           ("Read", {"file_path": "../../.ssh/id_rsa"}), ("Read", {"file_path": "deploy/server.env"}),
           ("Write", {"file_path": "deploy/jobs.conf", "content": "x"}),
           ("Write", {"file_path": "live/state/outbox/../../.env", "content": "x"}),
           ("Bash", {"command": "cat live/.env"}), ("Bash", {"command": "date -f live/.env"}),
           ("Bash", {"command": "date -f/etc/hostname"}), ("Bash", {"command": "ls '/root'"}),
           ("Bash", {"command": "wc --files0-from=live/.env"}),
           ("Bash", {"command": "git log -1 --format=%B --out\"put\"=deploy/jobs.local.conf"}),
           ("Bash", {"command": "git log --output=deploy/jobs.local.conf"}),
           ("Bash", {"command": "git diff --no-index deploy/jobs.conf live/.env"}),
           ("Bash", {"command": "git diff HEAD"}), ("Bash", {"command": "git -c core.pager=x log"}),
           ("Bash", {"command": "git fetch --upload-pack=x origin"}), ("Bash", {"command": "git push origin HEAD"}),
           ("Bash", {"command": "git fetch origin"}), ("Bash", {"command": "git fetch --tags origin"}),
           ("Bash", {"command": "python3 deploy/sync_reports.py --pull"}),
           ("Bash", {"command": "python3 deploy/tick.py --run tsmom_paper"}),
           ("Bash", {"command": "python3 deploy/tick.py --list --root live/state/outbox"}),
           ("Bash", {"command": "python3 deploy/journal_audit.py live/.env --show-mapping"}),
           ("Bash", {"command": "python3 deploy/journal_audit.py live/state/trades_paper.csv --out-dir deploy"}),
           ("Bash", {"command": ".venv/bin/python -m live.tsmom_bot --mode live"}),
           ("Bash", {"command": "python3 -c pass"}), ("Bash", {"command": "ls $HOME"}), ("Bash", {"command": "ls ~"}),
           ("Bash", {"command": "ls .."}), ("Bash", {"command": "git log & date"}), ("Bash", {"command": "git log; date"}),
           ("Bash", {"command": "git log | wc -l"}), ("Bash", {"command": "echo hi > x"}),
           ("Bash", {"command": "ls\nrm -rf x"}), ("Bash", {"command": ""}),
           ("Glob", {"pattern": "/etc/**"}), ("Grep", {"pattern": "KEY", "path": "live"}), ("Grep", {"pattern": "KEY"}),
           ("WebFetch", {"url": "https://example.com"}), ("Agent", {"prompt": "x"}), ("NotebookEdit", {"notebook_path": "x"})]
    fails = [("should allow", x, d(x[0], **x[1])) for x in ok if d(x[0], **x[1]) is not None] + \
            [("should deny", x, None) for x in bad if d(x[0], **x[1]) is None]
    os.symlink("/tmp", os.path.join(t, "live", "state", "outbox", "lnk"))
    if d("Write", file_path="live/state/outbox/lnk/x.txt", content="x") is None:
        fails.append(("should deny", "symlink escape", None))
    with open(os.path.join(t, "live", "state", "zhao_copy.txt"), "w") as f:
        f.write("x")
    with open(os.path.join(t, "deploy", "secret_files.local"), "w") as f:
        f.write(os.path.join(t, "live", "state", "zhao_copy.txt") + "\n")
    if d("Read", file_path="live/state/zhao_copy.txt") is None:
        fails.append(("should deny", "secret_files.local entry", None))
    if decide({"tool_name": "Bash", "tool_input": {"command": "ls"}, "cwd": root}, root) is None:
        fails.append(("should deny", "wrong working directory", None))
    for f_ in fails:
        print("FAIL", f_)
    print("guard self-test: %d allow cases, %d deny cases, %d failures" % (len(ok), len(bad) + 3, len(fails)))
    try:
        import shutil
        shutil.rmtree(root, ignore_errors=True)
    except Exception:
        pass
    return 1 if fails else 0


# ------------------------------------------------------------------------------------------- main

def _log(path, run, tool, verdict):
    """One line per decision: time, run id, tool name, verdict. Never the input. Raises OSError."""
    line = "%s %s %s %s\n" % (time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                              re.sub(r"[^A-Za-z0-9_.-]", "_", run or "-")[:60],
                              re.sub(r"[^A-Za-z0-9_.-]", "_", tool or "-")[:60], verdict)
    fd = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0), 0o600)
    try:
        os.write(fd, line.encode("ascii", "replace"))
    finally:
        os.close(fd)


def _on_alarm(signum, frame):
    emit_deny("the guard timed out")
    os._exit(0)


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if "--self-test" in argv:
        return self_test()
    opts = {"--root": os.environ.get("GUARD_ROOT") or "", "--log": "", "--run": ""}
    tool = "-"
    try:
        signal.signal(signal.SIGALRM, _on_alarm)
        signal.alarm(ALARM_S)
        i = 0
        while i < len(argv):
            if argv[i] in opts and i + 1 < len(argv):
                opts[argv[i]] = argv[i + 1]
                i += 2
            else:
                raise Deny("bad guard arguments")
        root = opts["--root"]
        if not root or not os.path.isabs(root) or not os.path.isdir(root):
            raise Deny("the clone root is not set")
        raw = sys.stdin.read(8 * 1024 * 1024 + 1)
        if len(raw) > 8 * 1024 * 1024:
            raise Deny("event too large")
        event = json.loads(raw)
        if isinstance(event, dict) and isinstance(event.get("tool_name"), str):
            tool = event["tool_name"]
        reason = decide(event, root)
        if not reason and opts["--log"]:
            _log(opts["--log"], opts["--run"], tool, "PASS")     # a call that cannot be recorded is not let through
    except Deny as d:
        reason = str(d) or "denied"
    except Exception as e:                       # fail closed, never echo input
        reason = "internal error (%s)" % type(e).__name__
    if reason:
        if opts["--log"]:
            try:
                _log(opts["--log"], opts["--run"], tool, "DENY")
            except Exception:
                pass
        emit_deny(reason)
    return 0


if __name__ == "__main__":
    try:
        code = main()
    except SystemExit:
        raise
    except BaseException:                        # even a KeyboardInterrupt must not let the call through
        emit_deny("internal error")
        code = 0
    sys.exit(code)
