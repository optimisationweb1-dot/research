#!/usr/bin/env bash
# trading/deploy/install.sh - set up the KEYLESS trading stack for the current user.
#
# Never uses sudo, never runs apt, never reads live/.env, never prints a secret.
# Safe to run again at any time, from any directory, also when the path contains spaces.

set -u
set -o pipefail
# No Python started by this script loads the user's own site-packages (~/.local): a usercustomize.py planted there by
# foreign code would otherwise run in every check, the set-up and the uninstall (recheck5_operator S7).
export PYTHONNOUSERSITE=1

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)" || exit 1
TRADING="$(dirname -- "$SCRIPT_DIR")"
VENV="$TRADING/.venv"
VENV_PY="$VENV/bin/python"
STATE="$TRADING/live/state"
TICK_DIR="$STATE/tick"
LOGS_DIR="$STATE/logs"
TICK="$SCRIPT_DIR/tick.py"
MARK_BEGIN="# >>> trading-tick (managed by trading/deploy/install.sh - do not edit this block) >>>"
MARK_END="# <<< trading-tick <<<"
APT_HINT="sudo apt-get update && sudo apt-get install -y python3 python3-venv python3-pip"

usage() {
    cat <<'EOF'
Usage: deploy/install.sh [ACTION] [OPTIONS]

Actions (one at a time):
  (none)        Set up: check python3 >= 3.8, create trading/.venv, install deploy/requirements.txt,
                create live/state/ and live/.env (from live/.env.example, chmod 600, LIVE_CONFIRM=NO;
                an existing live/.env is never opened or changed), run the self-tests.
  --cron        Install or refresh the ONE managed crontab block that runs deploy/tick.py every minute.
                All other crontab lines are kept as they are. Shows what changes.
  --uninstall   Remove that crontab block and stop everything the scheduler started.
                Data (live/state), live/.env and the venv are left alone.
  --status      Show what is installed and the job table. Changes nothing.
  -h, --help    This text.

Options for the set-up action:
  --research    Also install deploy/requirements-research.txt (backtest / ML extras).
  --skip-deps   Do not run pip (the packages are already installed).
  --skip-tests  Do not run the self-tests and the connectivity probe.

Environment:
  PYTHON=/path/to/python3   Use this interpreter instead of the first python3 on PATH.

Exit codes: 0 ok, 1 failed, 2 wrong usage, 3 the owner must do something first (the command is printed).

This script never needs root, and the set-up and --cron refuse to run as root (server prompt, rule 11:
deploy/SERVER_RUNBOOK.md, section 0.1). If the venv module is missing it prints the one apt command
the owner has to run; it does not run it.
EOF
}

say()  { printf '%s\n' "$*"; }
step() { printf '\n== %s\n' "$*"; }
warn() { printf 'WARNING: %s\n' "$*" >&2; }
fail() { printf 'ERROR: %s\n' "$*" >&2; }

ACTION="setup"
RESEARCH=0
SKIP_DEPS=0
SKIP_TESTS=0
ACTIONS_SEEN=0
for arg in "$@"; do
    case "$arg" in
        --cron)       ACTION="cron";      ACTIONS_SEEN=$((ACTIONS_SEEN + 1)) ;;
        --uninstall)  ACTION="uninstall"; ACTIONS_SEEN=$((ACTIONS_SEEN + 1)) ;;
        --status)     ACTION="status";    ACTIONS_SEEN=$((ACTIONS_SEEN + 1)) ;;
        --research)   RESEARCH=1 ;;
        --skip-deps)  SKIP_DEPS=1 ;;
        --skip-tests) SKIP_TESTS=1 ;;
        -h|--help)    usage; exit 0 ;;
        *)            fail "unknown argument: $arg"; usage >&2; exit 2 ;;
    esac
done
if [ "$ACTIONS_SEEN" -gt 1 ]; then
    fail "give only one of --cron, --uninstall, --status"
    exit 2
fi

case "$TRADING" in
    *$'\n'*) fail "the path of this repository contains a line break; move it to a normal path first"; exit 1 ;;
esac
cd -- "$TRADING" || { fail "cannot enter $TRADING"; exit 1; }

TMP_DIR=""
cleanup() { [ -n "$TMP_DIR" ] && rm -rf -- "$TMP_DIR"; }
trap cleanup EXIT
make_tmp() {
    if [ -z "$TMP_DIR" ]; then
        TMP_DIR="$(mktemp -d "${TMPDIR:-/tmp}/trading-install.XXXXXX")" || { fail "cannot create a temporary directory"; exit 1; }
    fi
}

# ------------------------------------------------------------------------------------------ python

SYS_PY=""
find_python() {
    # Sets SYS_PY to an absolute path of a python >= 3.8, or returns 1 after explaining what to do.
    local cand="${PYTHON:-python3}"
    local path
    path="$(command -v -- "$cand" 2>/dev/null)" || path=""
    if [ -z "$path" ]; then
        fail "python3 was not found."
        say  "  Ask the owner to run this once:   $APT_HINT"
        return 1
    fi
    if ! "$path" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 8) else 1)' 2>/dev/null; then
        fail "$path is $("$path" -V 2>&1); Python 3.8 or newer is needed."
        say  "  If a newer python is installed, name it:   PYTHON=/usr/bin/python3.11 deploy/install.sh"
        return 1
    fi
    case "$path" in
        /*) SYS_PY="$path" ;;
        *)  SYS_PY="$PWD/$path" ;;
    esac
    return 0
}

ROOT_LINE="the kit never runs as root (server prompt, rule 11): it runs only as a dedicated unprivileged user that the owner agreed to, in that user's own clone (git clone --no-tags, at the full 40-character commit id) - deploy/SERVER_RUNBOOK.md, section 0.1 (clone: section 0.2)."
# set-up and --cron: refused as root. --status and --uninstall (read, or stop) only say it.
refuse_root() {
    [ "$(id -u)" -eq 0 ] || return 0
    fail "refusing to run as root: $ROOT_LINE"
    return 1
}
root_warning() {
    [ "$(id -u)" -eq 0 ] || return 0
    warn "you are root: $ROOT_LINE"
}

# ------------------------------------------------------------------------------------------ set-up

ensure_state_dirs() {
    mkdir -p -- "$TICK_DIR" "$LOGS_DIR" || { fail "cannot create $STATE"; return 1; }
    chmod 700 -- "$TICK_DIR" "$LOGS_DIR" 2>/dev/null || true
}

ensure_env_file() {
    local env_file="$TRADING/live/.env" example="$TRADING/live/.env.example" mode
    if [ -e "$env_file" ]; then
        mode="$(stat -c '%a' -- "$env_file" 2>/dev/null || echo '?')"
        if [ "$mode" != "600" ] && [ "$mode" != "400" ]; then
            if chmod 600 -- "$env_file" 2>/dev/null; then
                say "live/.env exists - content not touched; permissions tightened from $mode to 600"
            else
                warn "live/.env exists with permissions $mode and they could not be changed; run: chmod 600 live/.env"
            fi
        else
            say "live/.env exists - not opened, not changed (permissions $mode)"
        fi
        return 0
    fi
    (
        umask 077
        if [ -f "$example" ]; then
            # The example holds no secrets. Two changes while copying it:
            #  - "NAME=value   # comment" becomes a comment line followed by "NAME=value": the bots' .env
            #    loader keeps everything after "=" as the value, so a trailing comment would break them;
            #  - the real-money switch is forced to NO whatever the example says.
            awk '
                /^[[:space:]]*(export[[:space:]]+)?LIVE_CONFIRM[[:space:]]*=/ { next }
                /^[A-Za-z_][A-Za-z0-9_]*=/ {
                    i = index($0, " #")
                    if (i > 0) {
                        value = substr($0, 1, i - 1); sub(/[ \t]+$/, "", value)
                        print substr($0, i + 1); print value; next
                    }
                }
                { print }
            ' "$example" > "$env_file" || exit 1
        else
            : > "$env_file" || exit 1
        fi
        printf '%s\n' "# real-money switch: only the owner sets YES, by hand, and only for the live bot" "LIVE_CONFIRM=NO" >> "$env_file"
    ) || { fail "cannot create live/.env"; return 1; }
    chmod 600 -- "$env_file"
    say "live/.env created from live/.env.example (permissions 600, LIVE_CONFIRM=NO, no keys in it)"
}

ensure_venv() {
    if [ -x "$VENV_PY" ] && "$VENV_PY" -c 'import sys' 2>/dev/null; then
        say "venv: $VENV ($("$VENV_PY" -V 2>&1)) - already there"
        return 0
    fi
    if ! "$SYS_PY" -c 'import venv, ensurepip' 2>/dev/null; then
        fail "this python cannot create virtual environments (the venv/ensurepip module is missing)."
        say  "  Ask the owner to run this once, then run deploy/install.sh again:"
        say  "      $APT_HINT"
        return 3
    fi
    local existed=0
    [ -e "$VENV" ] && existed=1
    make_tmp
    if ! "$SYS_PY" -m venv -- "$VENV" > "$TMP_DIR/venv.log" 2>&1; then
        fail "python3 -m venv failed:"
        tail -n 5 -- "$TMP_DIR/venv.log" >&2
        [ "$existed" -eq 0 ] && rm -rf -- "$VENV"      # remove only what this run created
        say  "  Usually the fix is (ask the owner):   $APT_HINT"
        return 3
    fi
    say "venv: created $VENV ($("$VENV_PY" -V 2>&1))"
}

install_deps() {
    local req log="$TICK_DIR/install-pip.log"
    : > "$log"
    say "pip output goes to live/state/tick/install-pip.log"
    "$VENV_PY" -m pip install --disable-pip-version-check --no-input --quiet --upgrade pip >> "$log" 2>&1 \
        || warn "could not upgrade pip itself (continuing with the bundled one)"
    local reqs=("$SCRIPT_DIR/requirements.txt")
    [ "$RESEARCH" -eq 1 ] && reqs+=("$SCRIPT_DIR/requirements-research.txt")
    for req in "${reqs[@]}"; do
        if [ ! -f "$req" ]; then
            fail "missing $req"
            return 1
        fi
        say "installing $(basename -- "$req") ..."
        if ! "$VENV_PY" -m pip install --disable-pip-version-check --no-input --quiet -r "$req" >> "$log" 2>&1; then
            fail "pip install -r $(basename -- "$req") failed. Last lines of the log:"
            tail -n 15 -- "$log" >&2
            return 1
        fi
    done
    "$VENV_PY" -m pip freeze --disable-pip-version-check > "$TICK_DIR/pip-freeze.txt" 2>/dev/null || true
    say "packages installed ($(wc -l < "$TICK_DIR/pip-freeze.txt" 2>/dev/null || echo '?') in the venv; list: live/state/tick/pip-freeze.txt)"
}

RESULTS=()
record() { RESULTS+=("$1"); }

run_selftests() {
    local rc
    step "Self-test 1/4: job configuration"
    if "$SYS_PY" "$TICK" --check-config; then record "ok    config (deploy/jobs.conf)"; else record "FAIL  config (deploy/jobs.conf) - see above"; SETUP_RC=1; fi

    step "Self-test 2/4: backtest engine (no network)"
    if [ -f "$TRADING/bt/test_engine.py" ]; then
        if "$VENV_PY" -m bt.test_engine; then record "ok    bt.test_engine"; else record "FAIL  bt.test_engine"; SETUP_RC=1; fi
    else
        say "bt/test_engine.py is not in this checkout - skipped"
        record "skip  bt.test_engine (file not present)"
    fi

    step "Self-test 3/4: every active job can be imported (no network)"
    if "$SYS_PY" "$TICK" --check-imports; then record "ok    imports of active jobs"; else record "FAIL  imports of active jobs - see above"; SETUP_RC=1; fi

    step "Self-test 4/4: connectivity probe (public BingX data, WITHOUT keys; a failure is not fatal)"
    # A clean environment with EMPTY key variables: the bot's .env loader never overrides variables that
    # are already set, so this probe cannot use the keys from live/.env and prints no account data.
    # Proxy / CA settings of the calling shell are passed on (they matter only on proxied machines;
    # for scheduled jobs the same settings would go to deploy/server.env).
    local probe=(env -i "PATH=/usr/local/bin:/usr/bin:/bin" "HOME=${HOME:-/}" LANG=C.UTF-8 TZ=UTC PYTHONUNBUFFERED=1
                 BINGX_API_KEY= BINGX_SECRET= LIVE_CONFIRM=NO)
    local name
    for name in HTTPS_PROXY https_proxy NO_PROXY no_proxy SSL_CERT_FILE REQUESTS_CA_BUNDLE CA_BUNDLE; do
        [ -n "${!name:-}" ] && probe+=("$name=${!name}")
    done
    command -v timeout >/dev/null 2>&1 && probe+=(timeout 120)
    make_tmp
    "${probe[@]}" "$VENV_PY" -m live.tsmom_bot --check > "$TMP_DIR/probe.log" 2>&1
    rc=$?
    if [ "$rc" -eq 0 ]; then
        tail -n 6 -- "$TMP_DIR/probe.log"
    else                                # only the error itself, not the whole Python traceback
        grep -v '^[[:space:]]' -- "$TMP_DIR/probe.log" | tail -n 3 | cut -c1-300
    fi
    if [ "$rc" -eq 0 ]; then
        record "ok    connectivity probe (BingX public data reachable)"
    else
        record "WARN  connectivity probe failed (exit $rc) - not fatal; the paper bots need BingX to be reachable"
        if grep -q 'could not convert string' -- "$TMP_DIR/probe.log"; then
            warn "live/.env seems to have a comment after a value on the same line (NAME=value   # text)."
            say  "  The bots read everything after '=' as the value. Move such comments to lines of their own."
            record "WARN  live/.env: a value is followed by a '# comment' on the same line - move the comment to its own line"
        fi
    fi
}

SETUP_RC=0
do_setup() {
    refuse_root || return 1
    step "Python"
    find_python || return 1
    say "system python: $SYS_PY ($("$SYS_PY" -V 2>&1))"

    step "State folders and live/.env"
    ensure_state_dirs || return 1
    ensure_env_file || return 1

    step "Virtual environment"
    ensure_venv || return $?

    if [ "$SKIP_DEPS" -eq 1 ]; then
        say "--skip-deps: pip was not run"
    else
        step "Python packages"
        install_deps || return 1
    fi

    if [ "$SKIP_TESTS" -eq 1 ]; then
        say "--skip-tests: self-tests were not run"
    else
        run_selftests
    fi

    step "Summary"
    local r
    for r in ${RESULTS[@]+"${RESULTS[@]}"}; do say "  $r"; done
    say "  trading dir : $TRADING"
    say "  venv python : $VENV_PY"
    say "  live/.env   : present (never read by this script)"
    if cron_block_present; then
        say "  cron        : the scheduler line is installed"
    else
        say "  cron        : NOT installed yet"
    fi
    say ""
    if [ "$SETUP_RC" -ne 0 ]; then
        say "RESULT: set-up finished WITH FAILED self-tests (see FAIL above). Fix them before --cron."
    else
        say "RESULT: set-up OK."
    fi
    say "Next steps:"
    say "  1. Telegram (optional): the owner fills in the existing empty lines TELEGRAM_BOT_TOKEN= and"
    say "     TELEGRAM_CHAT_ID= of live/.env himself (a second line with the same name is ignored). Do not put"
    say "     exchange keys there for the paper bots and loggers - they need none."
    say "  2. Look at the job table:        python3 deploy/tick.py --list"
    say "  3. Try one job by hand:          python3 deploy/tick.py --run gex"
    say "  4. Start the automation:         deploy/install.sh --cron"
    say "  5. Scheduler's own tests (optional, about a minute, never as root):   python3 deploy/test_tick.py"
    return "$SETUP_RC"
}

# ------------------------------------------------------------------------------------------ crontab

CRON_OLD=""       # file with the current crontab ("" lines when there is none)
read_crontab() {
    # Fills $CRON_OLD. Returns 1 when crontab cannot be used at all.
    if ! command -v crontab >/dev/null 2>&1; then
        fail "the 'crontab' command was not found: cron is not installed."
        say  "  Ask the owner to run this once:   sudo apt-get update && sudo apt-get install -y cron"
        return 1
    fi
    make_tmp
    CRON_OLD="$TMP_DIR/crontab.old"
    if ! crontab -l > "$CRON_OLD" 2> "$TMP_DIR/crontab.err"; then
        if grep -qi 'no crontab' -- "$TMP_DIR/crontab.err" || [ ! -s "$TMP_DIR/crontab.err" ]; then
            : > "$CRON_OLD"                      # the user simply has no crontab yet
        else
            fail "cannot read the crontab of $(id -un): $(head -n 1 -- "$TMP_DIR/crontab.err")"
            return 1
        fi
    fi
    return 0
}

cron_block_present() {
    command -v crontab >/dev/null 2>&1 || return 1
    crontab -l 2>/dev/null | grep -qxF -- "$MARK_BEGIN"
}

markers_sane() {
    # Every begin marker must be closed by an end marker before the next begin. Otherwise refuse to edit.
    awk -v b="$MARK_BEGIN" -v e="$MARK_END" '
        $0 == b { if (open) bad = 1; open = 1; next }
        $0 == e { if (!open) bad = 1; open = 0; next }
        END { exit (bad || open) ? 1 : 0 }
    ' "$1"
}

strip_block() {
    awk -v b="$MARK_BEGIN" -v e="$MARK_END" '
        $0 == b { skip = 1; next }
        $0 == e && skip { skip = 0; next }
        !skip { print }
    ' "$1"
}

sh_quote() {     # single-quote a string for /bin/sh
    printf "'%s'" "$(printf '%s' "$1" | sed "s/'/'\\\\''/g")"
}

cron_line() {
    # cd fails quietly if the repository was moved; nothing is ever written to cron's own output, so cron
    # never sends mail. The error output of cd and mkdir is CLOSED (2>&-), not sent to /dev/null: the line must
    # also work on a server where /dev/null is broken for this user (seen in the install rehearsal: with
    # "2>/dev/null" the shell then refused the whole line and no job ran). % is special in crontab and must be
    # escaped. "-s": the scheduler itself never loads the user's own site-packages (~/.local): a usercustomize.py that
    # foreign code planted there would otherwise run every minute inside tick.py (recheck5_operator S7; the jobs get
    # PYTHONNOUSERSITE=1 from tick.py since round 5).
    local line
    line="* * * * * cd $(sh_quote "$TRADING") 2>&- && mkdir -p live/state/logs 2>&- && $(sh_quote "$SYS_PY") -s deploy/tick.py >> live/state/logs/cron.out 2>&1"
    printf '%s\n' "${line//%/\\%}"
}

show_diff() {    # old new  - only the changed lines, never the rest of the user's crontab
    if command -v diff >/dev/null 2>&1; then
        diff -U0 --label "crontab (before)" --label "crontab (after)" -- "$1" "$2" 2>/dev/null
        [ $? -le 1 ] || diff -U0 -- "$1" "$2" || true      # a diff without --label (busybox)
    else
        say "(diff is not installed; the managed block is now:)"
        awk -v b="$MARK_BEGIN" -v e="$MARK_END" '$0 == b { p = 1 } p { print } $0 == e { p = 0 }' "$2"
    fi
}

apply_crontab() {   # new-file
    local stamp backup
    ensure_state_dirs || return 1
    if [ -s "$CRON_OLD" ]; then
        stamp="$(date -u +%Y%m%dT%H%M%SZ)"
        backup="$TICK_DIR/crontab.backup.$stamp"
        ( umask 077; cp -- "$CRON_OLD" "$backup" ) && say "previous crontab saved to live/state/tick/crontab.backup.$stamp"
    fi
    if ! crontab "$1" 2> "$TMP_DIR/crontab.err"; then
        fail "crontab refused the new table: $(head -n 2 -- "$TMP_DIR/crontab.err")"
        return 1
    fi
    return 0
}

do_cron() {
    refuse_root || return 1
    step "Scheduler line in crontab"
    find_python || return 1
    if ! "$SYS_PY" "$TICK" --check-config > /dev/null 2>&1; then
        fail "deploy/jobs.conf has errors; fix them first:"
        "$SYS_PY" "$TICK" --check-config >&2
        return 1
    fi
    if [ ! -x "$VENV_PY" ]; then
        warn "there is no venv yet ($VENV_PY); jobs stay dormant until you run deploy/install.sh"
    fi
    read_crontab || return 1
    if ! markers_sane "$CRON_OLD"; then
        fail "the crontab contains a damaged trading-tick block (a begin or end marker line is missing)."
        say  "  Nothing was changed. Open 'crontab -e', delete the lines between and including the markers"
        say  "  that mention trading-tick, save, and run this command again."
        return 1
    fi
    local new="$TMP_DIR/crontab.new"
    {
        strip_block "$CRON_OLD"
        printf '%s\n' "$MARK_BEGIN"
        cron_line
        printf '%s\n' "$MARK_END"
    } > "$new"
    ensure_state_dirs || return 1
    if cmp -s -- "$CRON_OLD" "$new"; then
        say "crontab: already up to date - nothing changed"
    else
        say "crontab change (all other lines are kept as they are):"
        show_diff "$CRON_OLD" "$new"
        apply_crontab "$new" || return 1
        if ! crontab -l 2>/dev/null | grep -qxF -- "$MARK_BEGIN"; then
            fail "the block is not in the crontab after installing it - something is wrong with cron"
            return 1
        fi
        say "crontab: installed"
    fi
    say ""
    say "The scheduler now runs every minute as user $(id -un). Within 1-2 minutes:"
    say "    python3 deploy/tick.py --list              # job table"
    say "    tail -n 30 live/state/logs/tick.log        # what the scheduler did"
    say "    ls live/state/logs/                        # one log per job"
    say "A daemon shown as HELD was stopped by hand earlier; release it with:  python3 deploy/tick.py --start-all"
    say "To stop the automation:  deploy/install.sh --uninstall"
    if command -v pgrep >/dev/null 2>&1 && ! pgrep -x cron >/dev/null 2>&1 && ! pgrep -x crond >/dev/null 2>&1; then
        warn "no running cron daemon was found. If nothing happens in 2 minutes ask the owner:  sudo systemctl enable --now cron"
    fi
    return 0
}

do_uninstall() {
    local rc=0
    step "Removing the scheduler line from crontab"
    if command -v crontab >/dev/null 2>&1; then
        if read_crontab; then
            if ! markers_sane "$CRON_OLD"; then
                fail "the crontab contains a damaged trading-tick block; it was NOT changed."
                say  "  Remove the trading-tick lines by hand with 'crontab -e'."
                rc=1
            elif grep -qxF -- "$MARK_BEGIN" "$CRON_OLD"; then
                local new="$TMP_DIR/crontab.new"
                strip_block "$CRON_OLD" > "$new"
                say "crontab change (all other lines are kept as they are):"
                show_diff "$CRON_OLD" "$new"
                apply_crontab "$new" || rc=1
                [ "$rc" -eq 0 ] && say "crontab: block removed"
            else
                say "crontab: no trading-tick block - nothing to remove"
            fi
        else
            rc=1
        fi
    else
        say "crontab is not installed - nothing to remove"
    fi

    step "Stopping the jobs the scheduler started"
    if find_python; then
        sleep 2          # let a tick that has just started finish spawning
        "$SYS_PY" "$TICK" --stop-all --no-hold || rc=1
        sleep 1
        "$SYS_PY" "$TICK" --stop-all --no-hold > /dev/null 2>&1 || rc=1
        say "all jobs stopped"
        if ! cron_block_present; then
            say "The crontab block is gone, so no scheduler tick will start them again."
            say "For about three minutes 'python3 deploy/tick.py --list' still says 'scheduler: alive': it only"
            say "knows the time of the last tick. Proof that it is stopped: 'crontab -l' and 'deploy/install.sh --status'."
        fi
    else
        rc=1
    fi
    say ""
    say "Left in place: live/state (data and logs), live/.env, the venv ($VENV)."
    say "To start again: deploy/install.sh --cron"
    return "$rc"
}

do_status() {
    step "Installation status (nothing is changed)"
    say "trading dir : $TRADING"
    say "user        : $(id -un) (uid $(id -u))"
    if find_python 2>/dev/null; then
        say "python      : $SYS_PY ($("$SYS_PY" -V 2>&1))"
    else
        say "python      : NOT USABLE (need python3 >= 3.8)"
    fi
    if [ -x "$VENV_PY" ] && "$VENV_PY" -c 'import sys' 2>/dev/null; then
        say "venv        : $VENV ($("$VENV_PY" -V 2>&1))"
    else
        say "venv        : missing - run deploy/install.sh"
    fi
    if [ -e "$TRADING/live/.env" ]; then
        say "live/.env   : present, permissions $(stat -c '%a' -- "$TRADING/live/.env" 2>/dev/null || echo '?') (content never shown)"
    else
        say "live/.env   : missing - run deploy/install.sh"
    fi
    [ -f "$SCRIPT_DIR/server.env" ] && say "server.env  : present (deploy/server.env)"
    [ -f "$SCRIPT_DIR/jobs.local.conf" ] && say "overrides   : present (deploy/jobs.local.conf)"
    if ! command -v crontab >/dev/null 2>&1; then
        say "cron        : the crontab command is missing (cron is not installed)"
    elif cron_block_present; then
        if [ -n "$SYS_PY" ] && crontab -l 2>/dev/null | grep -qxF -- "$(cron_line)"; then
            say "cron        : installed, runs deploy/tick.py every minute from this directory"
        else
            say "cron        : installed, but NOT the line this checkout would install (another directory or python)"
            say "              - run deploy/install.sh --cron to refresh it"
        fi
    else
        say "cron        : not installed - run deploy/install.sh --cron"
    fi
    root_warning
    if [ -n "$SYS_PY" ]; then
        say ""
        "$SYS_PY" "$TICK" --list
    fi
    return 0
}

case "$ACTION" in
    setup)     do_setup;     exit $? ;;
    cron)      do_cron;      exit $? ;;
    uninstall) do_uninstall; exit $? ;;
    status)    do_status;    exit $? ;;
esac
