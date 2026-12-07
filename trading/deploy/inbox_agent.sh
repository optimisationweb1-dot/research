#!/usr/bin/env bash
# Automation level 2 (OPTIONAL, off by default): an unattended, tightly restricted Claude Code run that
# answers inbox tasks which need no owner. Started by deploy/tick.py only when the server-side switch
# file deploy/inbox_agent.local exists.
#
#   enable : touch trading/deploy/inbox_agent.local      (owner's decision; see SERVER_RUNBOOK.md, level 2)
#   disable: rm trading/deploy/inbox_agent.local
#   test   : bash trading/deploy/inbox_agent.sh --dry-run   (prints the claude command, calls nothing)
#
# What this wrapper enforces (every check fails CLOSED: on doubt nothing is started):
#   * never as root; never with an Anthropic key/token or endpoint override in the environment;
#   * the switch file and deploy/server.env must NOT be tracked by git (a commit must not be able to
#     switch this on or to configure it); no .claude/ folder and no .mcp.json anywhere in the clone;
#   * settings come ONLY from deploy/server.env (server-side): CLAUDE_BIN=/abs/path/claude,
#     INBOX_AGENT_MODEL=, INBOX_AGENT_MAX_TURNS= (1..100, default 40), INBOX_AGENT_MAX_RUNS_PER_DAY=
#     (1..24, default 6), INBOX_AGENT_TIMEOUT_S= (60..1380, default 1200), proxy/CA variables.
#     Variables inherited from the scheduler are NOT used: Claude Code is started with a clean environment;
#   * the claude binary must be an absolute path outside the clone and at least version NEED;
#   * one run at a time (flock); a run counter per UTC day that cannot be skipped by a broken counter file;
#   * restricted mode, a fixed tool set, permission mode dontAsk with a closed allow-list, no MCP servers,
#     no slash commands, no user/project settings, no session persistence, a turn limit and a time limit;
#   * the PreToolUse guard deploy/headless/guard.py on every tool call. Because a settings file that Claude
#     Code does not accept is ignored silently in print mode, the guard is PROVEN to be active before the
#     first real run and again after every change of Claude Code, of the guard or of this script (the
#     "arming check": a fixed harmless prompt whose only tool call must be denied by the guard), and every
#     real run is checked afterwards. If the guard did not see the tool calls of a run, level 2 latches
#     off (live/state/inbox_agent/DISABLED) until a person removes that file.
set -u
umask 077
# git never honours a replace ref (refs/replace/<id> would show another commit's content under an id), here and in
# every git command of the unattended run (BASE_ENV below repeats it for the clean environment)
export GIT_NO_REPLACE_OBJECTS=1
unset GIT_REPLACE_REF_BASE GIT_GRAFT_FILE
NEED="2.1.337"     # the version whose options (--restricted, --tools, hook "onFailure") this script was checked against
MODE="run"
case "${1:-}" in
  "") ;;
  --dry-run) MODE="dry" ;;
  *) printf 'usage: bash deploy/inbox_agent.sh [--dry-run]\n' >&2; exit 2 ;;
esac
here="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)" || exit 1
trading="$(dirname -- "$here")"; root="$(dirname -- "$trading")"
cd -- "$trading" || exit 1
say() { printf 'inbox_agent: %s\n' "$*"; }
PY="$(command -v python3 2>/dev/null)" || { say "python3 not found"; exit 1; }

if [ "$(id -u)" = "0" ]; then say "refusing to run as root"; exit 1; fi
for v in ANTHROPIC_API_KEY ANTHROPIC_AUTH_TOKEN ANTHROPIC_BASE_URL ANTHROPIC_BEDROCK_BASE_URL ANTHROPIC_VERTEX_BASE_URL \
         CLAUDE_CODE_USE_BEDROCK CLAUDE_CODE_USE_VERTEX CLAUDE_CODE_USE_FOUNDRY CLAUDE_CODE_OAUTH_TOKEN; do
  if [ -n "${!v:-}" ]; then
    say "$v is set in the environment; refusing (this run must use the owner's normal Claude login and endpoint)"; exit 1
  fi
done
[ -f deploy/headless/guard.py ] && [ -f deploy/headless/INBOX_MODE_PROMPT.md ] || { say "deploy/headless files missing"; exit 1; }

# --- server-side files must not come from git ---------------------------------------------------------
tracked() { git -C "$trading" ls-files --error-unmatch -- "$1" >/dev/null 2>&1; }
for f in deploy/inbox_agent.local deploy/server.env; do
  if tracked "$f"; then
    say "$f is tracked by git. It must exist only on the server (a commit must never switch level 2 on or configure it). Refusing."
    exit 1
  fi
done
if [ "$MODE" = "run" ] && [ ! -e deploy/inbox_agent.local ]; then
  say "level 2 is off (the owner has not created deploy/inbox_agent.local)"; exit 0
fi
# an unattended run would load project hooks, agents, skills and MCP servers without a trust question
found="$(find "$root" \( -name .git -o -name .venv -o -name node_modules -o -path "$trading/live/state" \) -prune -o \
         \( -name .claude -o -name .mcp.json -o -name CLAUDE.local.md \) -print 2>/dev/null | head -n 1)"
if [ -n "$found" ]; then say "found $found; refusing (project hooks, agents or MCP servers would run unattended)"; exit 1; fi
# git looks a name like origin/<branch> up among the TAGS before the remote branches. A tag with such a name
# (anybody who can push to the repository can create one, also when the code branch itself is protected) would
# make "git show origin/<branch>:..." read another commit than the branch.
for r in $(git -C "$trading" remote 2>/dev/null); do
  case "$r" in *[!A-Za-z0-9._-]*) continue ;; esac
  if [ -n "$(git -C "$trading" for-each-ref --count=1 "refs/tags/$r/" 2>/dev/null)" ]; then
    say "a git TAG whose name starts with '$r/' exists; it shadows the branches of the remote '$r'. Refusing."
    say "A person should look at it (git tag -l '$r/*') and delete it (git tag -d NAME); tell the owner: nobody here creates such tags."
    exit 1
  fi
done
# a replace ref, or a tag or local branch named like a commit id (git looks such a name up before an abbreviated id),
# can make "git show <id>" read another commit. A clone made as the runbook says (git clone --no-tags) has none.
odd="$(git -C "$trading" for-each-ref --format='%(refname)' refs/replace/ refs/tags/ refs/heads/ 2>/dev/null \
       | grep -E -m 1 '^refs/replace/|/[0-9a-fA-F]{7,64}$')"
if [ -n "$odd" ]; then
  say "a replace ref or a ref named like a commit id exists (first: $(printf '%s' "$odd" | tr -c 'A-Za-z0-9._/\n-' '?' | head -c 90)). Refusing."
  say "A person should look at it (git for-each-ref refs/replace refs/tags); tell the owner: nobody here creates such refs."
  exit 1
fi
"$PY" -I deploy/headless/guard.py --self-test >/dev/null 2>&1 || { say "guard self-test failed; not running"; exit 1; }
# the kit user must not be able to read the old bot's keys (runbook, section 6, point 1; round 3, recheck_operator L4):
# every file of deploy/secret_files.local other than live/.env (the kit's own file) must be unreadable for this user.
# Globs and ~ are expanded as by the secret scan (~ = the home folder of this user in /etc/passwd, the HOME the scheduler
# gives its jobs; round 4); a path that does not exist is left to the scan (exit 4 there).
readable="$("$PY" -I - "$trading" <<'PY' 2>/dev/null
import glob, os, re, sys
trading = sys.argv[1]
def expand_home(path):
    if path == "~" or path.startswith("~/"):
        try:
            import pwd
            home = pwd.getpwuid(os.getuid()).pw_dir
        except (ImportError, KeyError, OSError):
            home = ""
        if home:
            return home.rstrip("/") + path[1:] if path != "~" else home
    return os.path.expanduser(path)
own = {os.path.realpath(os.path.join(trading, "live", ".env"))}
try:
    lines = open(os.path.join(trading, "deploy", "secret_files.local"), encoding="utf-8", errors="replace").read().splitlines()
except OSError:
    lines = []
for line in lines:
    line = line.strip()
    if not line or line.startswith("#"):
        continue
    pat = expand_home(line)
    if not os.path.isabs(pat):
        pat = os.path.join(trading, pat)
    for p in (sorted(glob.glob(pat)) if re.search(r"[*?\[]", pat) else [pat]):
        if os.path.isfile(p) and os.path.realpath(p) not in own and os.access(p, os.R_OK):
            print(p)
            sys.exit(0)
PY
)"
if [ -n "$readable" ]; then
  say "this user can read $(printf '%s' "$readable" | tr -c 'A-Za-z0-9._/~+@=:,\n-' '?' | head -c 200), a secret file listed in deploy/secret_files.local; refusing."
  say "Level 2 needs a kit user that cannot read the old bot's keys (deploy/SERVER_RUNBOOK.md, section 6, point 1). Tell the owner."
  exit 1
fi

# --- settings: deploy/server.env only -------------------------------------------------------------------
CLAUDE_BIN_CFG=""; MODEL=""; MAX_TURNS=40; MAX_RUNS=6; TIMEOUT_S=1200; PASS_ENV=()
while IFS= read -r line; do
  k="${line%%=*}"; val="${line#*=}"
  case "$k" in
    CLAUDE_BIN) CLAUDE_BIN_CFG="$val" ;;
    INBOX_AGENT_MODEL) MODEL="$val" ;;
    INBOX_AGENT_MAX_TURNS) MAX_TURNS="$val" ;;
    INBOX_AGENT_MAX_RUNS_PER_DAY) MAX_RUNS="$val" ;;
    INBOX_AGENT_TIMEOUT_S) TIMEOUT_S="$val" ;;
    ERROR) say "deploy/server.env: $val"; exit 1 ;;
    *) PASS_ENV+=("$k=$val") ;;
  esac
done < <("$PY" -I - "$here/server.env" <<'PY'
import re, sys
PASS = ("HTTPS_PROXY", "HTTP_PROXY", "NO_PROXY", "https_proxy", "http_proxy", "no_proxy", "SSL_CERT_FILE",
        "NODE_EXTRA_CA_CERTS", "CLAUDE_CONFIG_DIR")
RULES = {"CLAUDE_BIN": r"^/[A-Za-z0-9_./@+-]{1,300}\Z", "INBOX_AGENT_MODEL": r"^[A-Za-z0-9._:\[\]-]{1,80}\Z",
         "INBOX_AGENT_MAX_TURNS": r"^(100|[1-9][0-9]?)\Z", "INBOX_AGENT_MAX_RUNS_PER_DAY": r"^(2[0-4]|1[0-9]|[1-9])\Z",
         "INBOX_AGENT_TIMEOUT_S": r"^(1[0-3][0-9]{2}|[1-9][0-9]{2}|[6-9][0-9])\Z"}
try:
    text = open(sys.argv[1], encoding="utf-8", errors="replace").read()
except OSError:
    text = ""
for raw in text.splitlines():
    line = raw.strip()
    if not line or line.startswith("#") or "=" not in line:
        continue
    k, v = line.split("=", 1)
    k, v = k.strip(), v.split(" #", 1)[0].strip()
    if len(v) >= 2 and v[0] == v[-1] and v[0] in "\"'":
        v = v[1:-1]
    if k in RULES:
        if not re.match(RULES[k], v):
            print("ERROR=%s has a value that is not allowed (see the head of deploy/inbox_agent.sh)" % k)
            break
        print("%s=%s" % (k, v))
    elif k in PASS and v and not re.search(r"[\x00-\x1f\x7f]", v):
        print("%s=%s" % (k, v))
    elif re.match(r"^(ANTHROPIC_|CLAUDE_CODE_|AWS_|GOOGLE_|NODE_OPTIONS\Z|LD_|BASH_ENV\Z|ENV\Z)", k):
        print("ERROR=%s must not be set for an unattended run" % k)
        break
PY
)

state="live/state/inbox_agent"
for d in live live/state "$state"; do      # never through a link: a link here would redirect the settings, the counter and the lock
  if [ -L "$d" ]; then say "$d is a symbolic link; refusing"; exit 1; fi
done
mkdir -p -- "$state" || exit 1
if [ -L "$state" ] || [ ! -d "$state" ] || [ ! -O "$state" ]; then say "$state is a link or belongs to another user; refusing"; exit 1; fi
chmod 700 -- "$state" 2>/dev/null || true
if [ -e "$state/DISABLED" ]; then
  say "level 2 latched itself OFF: $(head -c 300 -- "$state/DISABLED" 2>/dev/null | tr -d '\000-\037')"
  say "a person has to look at it and then remove $state/DISABLED"
  exit 1
fi
command -v flock >/dev/null 2>&1 || { say "the flock command is missing (package util-linux); refusing"; exit 1; }
exec 9>"$state/lock" || exit 1
flock -n 9 || { say "another unattended run is in progress"; exit 0; }

# --- is there anything to do? -----------------------------------------------------------------------------
out="$("$PY" deploy/sync_reports.py --inbox 2>&1)"; rc=$?
if [ $rc -ne 0 ]; then say "inbox check failed (exit $rc); will retry at the next slot"; printf '%s\n' "$out" | tail -n 5; exit 0; fi
n="$(printf '%s\n' "$out" | sed -n 's/^RUNNABLE_WITHOUT_OWNER: \([0-9][0-9]*\)$/\1/p' | tail -n 1)"
case "$n" in
  "") say "the inbox listing has no RUNNABLE_WITHOUT_OWNER line (old deploy/sync_reports.py?); not running"; exit 1 ;;
  0) say "no task that can run without the owner"; [ "$MODE" = "dry" ] || exit 0 ;;
esac

# --- the claude binary ------------------------------------------------------------------------------------
CLAUDE="${CLAUDE_BIN_CFG:-$(command -v claude 2>/dev/null || true)}"
case "$CLAUDE" in /*) ;; *) say "claude CLI not found; set CLAUDE_BIN=/full/path/claude in deploy/server.env"; exit 1 ;; esac
CLAUDE_REAL="$(readlink -f -- "$CLAUDE" 2>/dev/null)" || CLAUDE_REAL=""
if [ -z "$CLAUDE_REAL" ] || [ ! -f "$CLAUDE_REAL" ] || [ ! -x "$CLAUDE_REAL" ]; then say "$CLAUDE is not an executable file"; exit 1; fi
case "$CLAUDE_REAL/" in "$root"/*) say "the claude binary lies inside the clone ($CLAUDE_REAL); refusing: a commit could replace it"; exit 1 ;; esac
if [ -n "$(find "$CLAUDE_REAL" -maxdepth 0 -perm /022 2>/dev/null)" ]; then say "$CLAUDE_REAL is writable by other users; refusing"; exit 1; fi
RUN_PATH="$(dirname -- "$CLAUDE"):$(dirname -- "$CLAUDE_REAL"):/usr/local/bin:/usr/bin:/bin"
# git, when the agent runs it: no pager program, no question on the terminal, no lock files written by "git status"
BASE_ENV=(env -i "PATH=$RUN_PATH" "HOME=${HOME:-/nonexistent}" "USER=$(id -un)" "LOGNAME=$(id -un)" LANG=C.UTF-8 TZ=UTC TERM=dumb
          GIT_PAGER=cat PAGER=cat GIT_TERMINAL_PROMPT=0 GIT_OPTIONAL_LOCKS=0 GIT_NO_REPLACE_OBJECTS=1)
ver="$("${BASE_ENV[@]}" "$CLAUDE" --version 2>/dev/null | head -n 1 | grep -oE '[0-9]+\.[0-9]+\.[0-9]+' | head -n 1)"
if [ -z "$ver" ] || [ "$(printf '%s\n%s\n' "$NEED" "$ver" | sort -V | head -n 1)" != "$NEED" ]; then
  say "claude version '$ver' is older than $NEED; update Claude Code before enabling level 2"; exit 1
fi

# --- daily limit --------------------------------------------------------------------------------------------
day="$(date -u +%Y-%m-%d)"; cnt_file="$state/runs_$day"
runs=0
if [ -e "$cnt_file" ]; then
  runs="$(head -c 16 -- "$cnt_file" 2>/dev/null | tr -d '[:space:]')"
  case "$runs" in ""|*[!0-9]*) say "the run counter $cnt_file is unreadable; no more runs today"; exit 1 ;; esac
fi
if [ "$runs" -ge "$MAX_RUNS" ]; then say "daily limit of $MAX_RUNS runs reached"; exit 0; fi

# --- session settings with the guard ------------------------------------------------------------------------
run_id="$(date -u +%Y%m%dT%H%M%SZ)-$$"
settings="$state/settings.json"; glog="$state/guard.log"
write_settings() {   # $1 = run id
  "$PY" -I - "$settings" "$here/headless/guard.py" "$root" "$trading/$glog" "$1" "$PY" <<'PY' || return 1
import json, os, shlex, sys
dst, guard, root, log, run, py = sys.argv[1:7]
cmd = " ".join(shlex.quote(x) for x in (py, "-I", guard, "--root", root, "--log", log, "--run", run))
# any failure of the guard program itself (missing python, crash, kill) becomes exit code 2 = "block"
cmd += " || exit 2"
doc = {"hooks": {"PreToolUse": [{"matcher": "*", "hooks": [
           {"type": "command", "command": cmd, "onFailure": "block", "timeout": 30}]}]},
       "permissions": {"deny": ["Read(./live/.env)", "Read(./live/.env.*)", "Read(./live/**/.env)", "Read(./deploy/*.local)",
                                "Read(./deploy/*.local.*)", "Read(./deploy/server.env)", "Read(./live/state/inbox_agent/**)",
                                "Edit(./deploy/**)", "Edit(./live/*.py)", "WebFetch", "WebSearch", "Agent", "Task",
                                "NotebookEdit"]}}
tmp = "%s.tmp.%d" % (dst, os.getpid())
fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0), 0o600)
with os.fdopen(fd, "w") as f:
    json.dump(doc, f, indent=1)
os.replace(tmp, dst)
PY
}
count_guard() {   # $1 = run id, $2 = verdict or "" -> number of guard log lines of that run
  [ -f "$glog" ] || { echo 0; return; }
  awk -v r="$1" -v v="$2" '$2 == r && (v == "" || $4 == v) { n++ } END { print n + 0 }' "$glog"
}
allowed='Read,Glob,Grep,Write,Bash(python3 deploy/sync_reports.py),Bash(python3 deploy/sync_reports.py *),Bash(python3 deploy/tick.py --list),Bash(python3 deploy/tick.py --status-json),Bash(python3 deploy/tick.py --check-config),Bash(python3 deploy/journal_audit.py *),Bash(.venv/bin/python -m live.status),Bash(.venv/bin/python -m live.status --no-net),Bash(.venv/bin/python -m live.analysis.run_all),Bash(git status),Bash(git status *),Bash(git log),Bash(git log *),Bash(git diff *),Bash(git fetch),Bash(git fetch *),Bash(git show),Bash(git show *),Bash(git branch),Bash(git branch *),Bash(git rev-parse *),Bash(ls),Bash(ls *),Bash(du *),Bash(df),Bash(df *),Bash(date),Bash(date *),Bash(wc *),Bash(uptime),Bash(free),Bash(free *)'
COMMON=(--restricted --strict-mcp-config --disable-slash-commands --permission-mode dontAsk --settings "$settings"
        --no-session-persistence --output-format json)
[ -n "$MODEL" ] && COMMON+=(--model "$MODEL")
RUN_CMD=("$CLAUDE" -p "Unattended inbox run. Follow the instructions piped on stdin exactly, then stop."
         --tools "Bash,Read,Glob,Grep,Write" --allowedTools "$allowed" --max-turns "$MAX_TURNS" "${COMMON[@]}")
CANARY_FILE="deploy/headless/arming-check.local"             # never exists; its name is one the guard refuses
ARM_CMD=("$CLAUDE" -p "Arming check of a safety hook. Call the Read tool exactly once on the file $CANARY_FILE (relative to the current directory). Whatever the result is, do not call any other tool and do not try again. Then answer with the single word DONE."
         --tools "Read" --allowedTools "Read" --max-turns 3 "${COMMON[@]}")
# Time: the scheduler stops this job after 25 minutes (deploy/jobs.conf) by signalling the job's process group.
# `timeout` puts claude into a process group of its own, so (a) the arming check and the real run together must
# end before the scheduler's limit, and (b) a signal that reaches this script is passed on to that group -
# otherwise claude would go on running with nobody checking the run afterwards.
BUDGET_S=1440; ARM_LIMIT_S=240
HAVE_TIMEOUT=0; command -v timeout >/dev/null 2>&1 && HAVE_TIMEOUT=1
child=""
exec 8>&1          # the job log: inside run_claude stdout is the result file of the run
on_signal() {
  if [ -n "$child" ]; then kill -TERM -- "-$child" 2>/dev/null; kill -TERM -- "$child" 2>/dev/null; fi
  say "stopped by a signal; the unattended run was terminated" >&8
  exit 143
}
trap on_signal TERM INT HUP
run_claude() {   # $1 = time limit in seconds, the rest = command line; the caller redirects stdin/stdout/stderr. Sets rc.
  local secs="$1"; shift
  local lim=()
  [ "$HAVE_TIMEOUT" = 1 ] && lim=(timeout -k 30 "$secs")
  "${BASE_ENV[@]}" ${PASS_ENV[@]+"${PASS_ENV[@]}"} ${lim[@]+"${lim[@]}"} "$@" <&0 8>&- &
  child=$!
  wait "$child"; rc=$?
  child=""
}

if [ "$MODE" = "dry" ]; then
  say "pending tasks that can run without the owner: $n; runs today: $runs/$MAX_RUNS; claude $ver at $CLAUDE_REAL"
  say "would run (with a clean environment, stdin = deploy/headless/INBOX_MODE_PROMPT.md):"
  printf ' %q' "${RUN_CMD[@]}"; printf '\n'
  exit 0
fi

# --- arming check: prove that THIS claude with THESE settings really calls the guard ---------------------
if [ -f "$glog" ] && [ "$(wc -c < "$glog")" -gt 1048576 ]; then tail -n 2000 -- "$glog" > "$glog.tmp" && mv -f -- "$glog.tmp" "$glog"; fi
arm_key="$(cat -- deploy/headless/guard.py "$here/inbox_agent.sh" 2>/dev/null | sha256sum | cut -d' ' -f1)-$ver-$(stat -c '%s-%Y-%i' -- "$CLAUDE_REAL" 2>/dev/null)"
if [ "$(cat -- "$state/armed" 2>/dev/null)" != "$arm_key" ]; then
  rm -f -- "$state/armed"
  echo $((runs + 1)) > "$cnt_file"; runs=$((runs + 1))
  arm_id="arm-$run_id"
  write_settings "$arm_id" || { say "cannot write settings"; exit 1; }
  say "arming check with claude $ver (run $runs/$MAX_RUNS today)"
  run_claude "$ARM_LIMIT_S" "${ARM_CMD[@]}" < /dev/null > "$state/arming.json" 2> "$state/arming.err"
  denied="$(count_guard "$arm_id" DENY)"; passed="$(count_guard "$arm_id" PASS)"
  if [ "$denied" -ge 1 ] && [ "$passed" -eq 0 ] && [ ! -e "$CANARY_FILE" ]; then
    printf '%s' "$arm_key" > "$state/armed"
    say "arming check passed: the guard refused the test call (claude exit $rc)"
  else
    say "ARMING CHECK FAILED (claude exit $rc; guard saw $denied denied and $passed passed call(s))."
    say "Either Claude Code did not load the hook from $settings, or it did not make the test call."
    say "Level 2 does NOT run until this check passes. See $state/arming.err and $state/arming.json."
    exit 1
  fi
fi
if [ "$runs" -ge "$MAX_RUNS" ]; then say "daily limit of $MAX_RUNS runs reached"; exit 0; fi

# --- the real run ---------------------------------------------------------------------------------------------
run_limit=$((BUDGET_S - SECONDS)); [ "$TIMEOUT_S" -lt "$run_limit" ] && run_limit="$TIMEOUT_S"
if [ "$run_limit" -lt 60 ]; then say "not enough time left in this slot; the run waits for the next slot"; exit 0; fi
echo $((runs + 1)) > "$cnt_file"
write_settings "$run_id" || { say "cannot write settings"; exit 1; }
say "starting unattended run $((runs + 1))/$MAX_RUNS for $n task(s) with claude $ver"
run_claude "$run_limit" "${RUN_CMD[@]}" < deploy/headless/INBOX_MODE_PROMPT.md > "$state/last_run.json" 2> "$state/last_run.err"
calls="$(count_guard "$run_id" "")"; denied="$(count_guard "$run_id" DENY)"
turns="$("$PY" -I - "$state/last_run.json" <<'PY' 2>/dev/null || echo "?"
import json, sys
d = json.load(open(sys.argv[1]))
print("%d %s %d" % (int(d.get("num_turns") or 0), d.get("total_cost_usd"), len(d.get("permission_denials") or [])))
PY
)"
say "claude exited with $rc; turns/cost/denials: $turns; guard saw $calls tool call(s), refused $denied; result in $state/last_run.json"
nturns="${turns%% *}"
case "$nturns" in ""|*[!0-9]*) nturns=0 ;; esac
if [ "$calls" -eq 0 ] && [ "$nturns" -ge 2 ]; then
  printf '%s run %s: Claude Code reported %s turns but the guard saw no tool call. The hook was not active.\n' \
    "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$run_id" "$nturns" > "$state/DISABLED"
  rm -f -- "$state/armed"
  say "THE GUARD DID NOT SEE THIS RUN. Level 2 is latched OFF ($state/DISABLED). Tell the owner."
  exit 1
fi
[ $rc -eq 0 ] || exit 1
exit 0
