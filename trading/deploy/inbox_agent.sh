#!/usr/bin/env bash
# Automation level 2 (OPTIONAL, off by default): an unattended, tightly restricted Claude Code run that
# answers inbox tasks which need no owner. Started by deploy/tick.py only when the server-side switch
# file deploy/inbox_agent.local exists (it is git-ignored: the cloud session cannot turn this on).
#
#   enable : touch trading/deploy/inbox_agent.local      (owner's decision; see SERVER_RUNBOOK.md, level 2)
#   disable: rm trading/deploy/inbox_agent.local
#   test   : bash trading/deploy/inbox_agent.sh --dry-run   (prints the claude command, calls nothing)
#
# Limits enforced here: runs only if a runnable task is pending; at most INBOX_AGENT_MAX_RUNS_PER_DAY
# (default 6) runs per UTC day; permission mode dontAsk with a closed allow-list; a PreToolUse guard
# (deploy/headless/guard.py) that fails closed; max turns; no session persistence; never as root;
# never with an API key in the environment. Settings come from deploy/server.env (non-secret):
#   CLAUDE_BIN=/path/to/claude   INBOX_AGENT_MODEL=<model id>   INBOX_AGENT_MAX_TURNS=40
set -u
DRY=0; [ "${1:-}" = "--dry-run" ] && DRY=1
here="$(cd "$(dirname "$0")" && pwd)" || exit 1
trading="$(dirname "$here")"; root="$(dirname "$trading")"
cd "$trading" || exit 1
say() { printf 'inbox_agent: %s\n' "$*"; }

if [ "$(id -u)" = "0" ]; then say "refusing to run as root"; exit 1; fi
if [ -n "${ANTHROPIC_API_KEY:-}" ] || [ -n "${ANTHROPIC_AUTH_TOKEN:-}" ]; then
  say "an Anthropic API key/token is set in the environment; refusing (this run must use the owner's normal login)"; exit 1
fi
[ -f deploy/headless/guard.py ] && [ -f deploy/headless/INBOX_MODE_PROMPT.md ] || { say "deploy/headless files missing"; exit 1; }
# an unattended run loads project hooks and MCP servers without a trust question: none may exist in the clone
for f in "$root/.claude/settings.json" "$root/.claude/settings.local.json" "$root/.mcp.json" \
         "$trading/.claude/settings.json" "$trading/.claude/settings.local.json" "$trading/.mcp.json"; do
  if [ -e "$f" ]; then say "found $f; refusing (project hooks or MCP servers would run unattended)"; exit 1; fi
done
python3 deploy/headless/guard.py --self-test >/dev/null 2>&1 || { say "guard self-test failed; not running"; exit 1; }

out="$(python3 deploy/sync_reports.py --inbox 2>&1)"; rc=$?
if [ $rc -ne 0 ]; then say "inbox check failed (exit $rc); will retry at the next slot"; printf '%s\n' "$out" | tail -n 5; exit 0; fi
n="$(printf '%s\n' "$out" | grep -c '^PENDING .*needs_owner=no')"
if [ "$n" -eq 0 ]; then say "no task that can run without the owner"; exit 0; fi

state="live/state/inbox_agent"; mkdir -p "$state" || exit 1
day="$(date -u +%Y-%m-%d)"; cnt_file="$state/runs_$day"
runs="$(cat "$cnt_file" 2>/dev/null || echo 0)"; max="${INBOX_AGENT_MAX_RUNS_PER_DAY:-6}"
if [ "$runs" -ge "$max" ]; then say "daily limit of $max runs reached"; exit 0; fi

CLAUDE="${CLAUDE_BIN:-claude}"
command -v "$CLAUDE" >/dev/null 2>&1 || { say "claude CLI not found; set CLAUDE_BIN=/full/path/claude in deploy/server.env"; exit 1; }
ver="$("$CLAUDE" --version 2>/dev/null | head -n 1 | grep -oE '[0-9]+\.[0-9]+\.[0-9]+' | head -n 1)"
need="2.1.302"   # first version where an unattended run denies unapproved tools by default
if [ -z "$ver" ] || [ "$(printf '%s\n%s\n' "$need" "$ver" | sort -V | head -n 1)" != "$need" ]; then
  say "claude version '$ver' is older than $need; update Claude Code before enabling level 2"; exit 1
fi

settings="$state/settings.json"
GUARD_PY="$here/headless/guard.py" python3 - "$settings" <<'PY' || { say "cannot write settings"; exit 1; }
import json, os, sys
guard = os.environ["GUARD_PY"]
json.dump({"hooks": {"PreToolUse": [{"matcher": "*", "hooks": [
    {"type": "command", "command": "python3", "args": [guard], "onFailure": "block", "timeout": 20}]}]},
    "permissions": {"deny": ["Read(./live/.env)", "Read(./live/.env.*)", "Read(./deploy/*.local)",
                             "Read(./deploy/server.env)", "WebFetch", "WebSearch", "Agent", "Task"]}},
          open(sys.argv[1], "w"), indent=1)
PY
allowed='Read,Glob,Grep,Write,Edit,Bash(python3 deploy/sync_reports.py *),Bash(python3 deploy/tick.py --list),Bash(python3 deploy/tick.py --status-json),Bash(python3 deploy/tick.py --check-config),Bash(python3 deploy/journal_audit.py *),Bash(.venv/bin/python -m live.status),Bash(.venv/bin/python -m live.analysis.run_all),Bash(git status *),Bash(git log *),Bash(git diff *),Bash(git fetch *),Bash(git show *),Bash(git branch *),Bash(ls *),Bash(du *),Bash(df *),Bash(date *),Bash(wc *),Bash(uptime),Bash(free *)'
set -- "$CLAUDE" -p "Unattended inbox run. Follow the instructions piped on stdin exactly, then stop." \
  --permission-mode dontAsk --allowedTools "$allowed" --settings "$settings" \
  --max-turns "${INBOX_AGENT_MAX_TURNS:-40}" --no-session-persistence --output-format json
[ -n "${INBOX_AGENT_MODEL:-}" ] && set -- "$@" --model "$INBOX_AGENT_MODEL"
if [ $DRY -eq 1 ]; then say "pending runnable tasks: $n; would run:"; printf ' %q' "$@"; printf ' < deploy/headless/INBOX_MODE_PROMPT.md\n'; exit 0; fi
echo $((runs + 1)) > "$cnt_file"
say "starting unattended run $((runs + 1))/$max for $n task(s) with claude $ver"
GUARD_ROOT="$root" "$@" < deploy/headless/INBOX_MODE_PROMPT.md > "$state/last_run.json" 2> "$state/last_run.err"; rc=$?
say "claude exited with $rc; result in $state/last_run.json"
python3 - "$state/last_run.json" <<'PY' 2>/dev/null || true
import json, sys
d = json.load(open(sys.argv[1]))
print("inbox_agent: turns=%s cost_usd=%s denials=%s" % (d.get("num_turns"), d.get("total_cost_usd"), len(d.get("permission_denials") or [])))
PY
exit 0
