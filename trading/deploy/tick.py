#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""tick.py - scheduler and supervisor for the KEYLESS trading jobs, driven by ONE crontab line.

Python standard library only. Runs on Python 3.8+. Needs no root. Linux only (fcntl, /proc).

How it works
    cron runs `python3 deploy/tick.py` every minute. Each run ("tick") reads deploy/jobs.conf
    (+ optional deploy/jobs.local.conf), decides what is due, starts it DETACHED and exits within
    milliseconds. Every started job gets its own small "runner" process (this same file with --exec)
    that holds the job's lock file, enforces the timeout, writes the job's log and records the result.

    periodic job   runs every N minutes at a fixed offset. Slots are counted in UTC minutes from the
                   Unix epoch, so the server's local time zone and DST never matter. After downtime
                   exactly ONE catch-up run is made, however many slots were missed. Two runs of the
                   same job never overlap. A run that exceeds its timeout is killed.
    daemon job     a long-running process that is kept alive: started when it is not running,
                   restarted with exponential backoff when it keeps dying, restarted when its
                   definition or one of its watched files changes (an update of the code), stopped on request.

Safety (enforced here, not configurable from git)
    * Refuses to start anything as root. There is no override (server prompt, rule 11): the jobs run as a
      dedicated unprivileged user (deploy/SERVER_RUNBOOK.md, section 0.1).
    * Jobs get a minimal clean environment. It always contains LIVE_CONFIRM=NO and EMPTY
      BINGX_API_KEY / BINGX_SECRET, so a job started by tick can neither trade real money nor use the
      exchange keys from live/.env (the bots load .env with setdefault, which never overrides these).
    * It also always contains PYTHONNOUSERSITE=1: no job loads the kit user's ~/.local site-packages (a
      usercustomize.py planted there would otherwise run in every job).
    * A command that asks for real-money mode (--mode live) is rejected as a configuration error.
    * tick never opens live/.env and never prints the VALUE of any environment variable.
    * Writes only under live/state/tick/ and live/state/logs/.

Files
    deploy/jobs.conf          job list, in git (format documented at the top of that file)
    deploy/jobs.local.conf    optional server-side overrides, gitignored
    deploy/config.env         non-secret settings shared through git
    deploy/server.env         optional server-side non-secret settings, gitignored (wins over config.env)
    live/state/tick/NAME.json per-job state (slot bookkeeping, pid, last result)
    live/state/tick/NAME.lock per-job lock (flock)
    live/state/logs/NAME.log  job output, rotated by size (default 3 files x 5 MB)
    live/state/logs/tick.log  one line per scheduler action (silent when nothing is due)

Usage (from the trading/ directory; every command works from any directory)
    python3 deploy/tick.py                  the cron entry point: start what is due, exit 0
    python3 deploy/tick.py --list           table of jobs and their state
    python3 deploy/tick.py --status-json    the same, machine-readable
    python3 deploy/tick.py --check-config   validate the config files (exit 2 with file:line on error)
    python3 deploy/tick.py --check-imports  import-check the module of every active job
    python3 deploy/tick.py --run JOB        run JOB now in the foreground (respects the lock)
    python3 deploy/tick.py --stop JOB       stop JOB; a daemon stays stopped until --start
    python3 deploy/tick.py --stop-all       stop everything tick started; daemons stay stopped
                                            (add --no-hold to let the next tick start them again)
    python3 deploy/tick.py --start JOB      let a stopped daemon run again (starts at the next tick)
    python3 deploy/tick.py --start-all      the same for all daemons
    python3 deploy/tick.py --restart JOB    stop a daemon and let the next tick start it again
"""
from __future__ import print_function

import argparse
import errno
import fcntl
import hashlib
import io
import json
import os
import re
import shlex
import shutil
import signal
import stat
import subprocess
import sys
import threading
import time
import traceback
from datetime import datetime, timezone

try:
    import pwd
except ImportError:  # pragma: no cover - not Linux
    pwd = None

SCHEMA_VERSION = 1

# exit codes
RC_OK = 0
RC_CONFIG = 2          # configuration error (--check-config, unknown job, ...)
RC_BUSY = 75           # the job is already running (lock held)
RC_REFUSED = 77        # refused: running as root, or disk almost full
RC_TIMEOUT = 124       # the job was killed because it exceeded its timeout
RC_SPAWN = 127         # the command could not be started

KINDS = ("periodic", "daemon")
OPTION_KEYS = ("every", "offset", "at", "timeout", "retries", "retry_after", "nice", "requires", "watch",
               "enabled", "catchup")
NAME_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,39}$")
ENV_NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
SECRET_NAME_RE = re.compile(r"(KEY|SECRET|TOKEN|PASSW|PASSPHRASE|PRIVATE|CREDENTIAL|MNEMONIC|SEED|COOKIE|AUTH)", re.I)
# Names that deploy/config.env (which comes from git) may not set: they choose WHAT runs or WHERE data and
# credentials go, so they are decisions of the server (deploy/server.env) and never of a commit.
SERVER_SIDE_NAME_RE = re.compile(
    r"^(PATH|HOME|USER|LOGNAME|SHELL|IFS|ENV|BASH_ENV|CDPATH|TMPDIR|LD_.*|PYTHON.*|NODE_.*|GIT_.*|SSH_.*|ANTHROPIC_.*"
    r"|CLAUDE_.*|INBOX_AGENT_.*|LIVE_STATE_DIR|SYNC_.*|AUTO_PULL|TICK_PY|.*_PROXY|SSL_CERT_.*|REQUESTS_CA_BUNDLE"
    r"|CURL_CA_BUNDLE|CA_BUNDLE)$", re.I)
# Server-only files of deploy/. If git tracks one of them it came from a commit and is ignored.
SERVER_ONLY_FILES = ("server.env", "jobs.local.conf")

# Always set for every job, after everything else. See "Safety" in the module docstring.
# PYTHONNOUSERSITE=1 (round 5, recheck4_operator_r2 R2): no job's Python loads the user's own site-packages
# (~/.local/lib/python3.X/site-packages), so a usercustomize.py or .pth file planted there by code that once ran as the
# kit user does not run again inside every job.
FORCED_ENV = {"LIVE_CONFIRM": "NO", "BINGX_API_KEY": "", "BINGX_SECRET": "", "PYTHONNOUSERSITE": "1"}
# Never passed on to jobs. ALLOW_ROOT was an opt-in to run as root in kit versions before 2026-12-07 (round 2);
# it is not honoured any more (server prompt, rule 11) and only produces a warning.
SERVER_ONLY_KEYS = ("ALLOW_ROOT",)
DEFAULT_PATH = "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"

CLOCK_BACK_TOLERANCE_S = 120     # a state stamp further in the future than this means the clock moved back
NO_CATCHUP_GRACE_S = 300         # catchup=no: a slot is still honoured this long after its start
NOTICE_REPEAT_S = 6 * 3600       # a standing problem (broken config, root, disk) is logged again this often
HEARTBEAT_STALE_S = 180          # --list warns when the last cron tick is older than this

DEFAULT_SETTINGS = {
    "TICK_MIN_FREE_MB": 500.0,       # do not start jobs when the state dir has less free space
    "TICK_LOG_MAX_MB": 5.0,          # rotate a log when it is larger than this
    "TICK_LOG_KEEP": 3,              # number of files kept per log (NAME.log, NAME.log.1, NAME.log.2)
    "TICK_KILL_GRACE_S": 10.0,       # seconds between SIGTERM and SIGKILL
    "TICK_FAIL_THRESHOLD": 5,        # this many failures in a row -> FAILING in --list
    "TICK_BACKOFF_BASE_S": 60.0,     # daemon restart backoff: 0, base, 2*base, 4*base ... capped below
    "TICK_BACKOFF_MAX_S": 1800.0,
    "TICK_HEALTHY_S": 600.0,         # a daemon that stayed up this long resets its backoff
    "TICK_UMASK": "077",             # umask for tick's files and for the jobs it starts
}


# ----------------------------------------------------------------------------------------- helpers

def fmt_utc(epoch, seconds=True):
    """Epoch seconds -> '2026-12-07 05:15:01Z' (always UTC, independent of TZ)."""
    if epoch is None:
        return "-"
    dt = datetime.fromtimestamp(float(epoch), timezone.utc)
    return dt.strftime("%Y-%m-%d %H:%M:%SZ" if seconds else "%Y-%m-%d %H:%MZ")


def iso_utc(epoch):
    if epoch is None:
        return None
    return datetime.fromtimestamp(float(epoch), timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def fmt_dur(sec):
    if sec is None:
        return "-"
    sec = float(sec)
    if sec < 60:
        return "%.1fs" % sec
    sec = int(round(sec))
    if sec < 3600:
        return "%dm%02ds" % (sec // 60, sec % 60)
    if sec < 86400:
        return "%dh%02dm" % (sec // 3600, sec % 3600 // 60)
    return "%dd%02dh" % (sec // 86400, sec % 86400 // 3600)


def fmt_minutes(minutes):
    if minutes % 1440 == 0:
        return "%dd" % (minutes // 1440)
    if minutes % 60 == 0:
        return "%dh" % (minutes // 60)
    return "%dm" % minutes


def parse_duration(text):
    """'90s' / '15' / '15m' / '4h' / '1d' -> seconds. A bare number means minutes."""
    m = re.match(r"^(\d+)([smhd]?)$", text or "")
    if not m:
        raise ValueError("bad duration %r (examples: 15 or 15m = minutes, 90s, 4h, 1d)" % text)
    return int(m.group(1)) * {"s": 1, "m": 60, "h": 3600, "d": 86400}[m.group(2) or "m"]


def parse_bool(text):
    t = (text or "").strip().lower()
    if t in ("1", "yes", "true", "on", "y"):
        return True
    if t in ("0", "no", "false", "off", "n"):
        return False
    raise ValueError("bad yes/no value %r" % text)


def slot_of(epoch, every_min, offset_min):
    """Index of the slot that contains `epoch`. Slot k covers [k*every+offset, (k+1)*every+offset) UTC minutes."""
    return (int(epoch // 60) - offset_min) // every_min


def slot_start(slot, every_min, offset_min):
    """Epoch seconds at which slot `slot` starts."""
    return (slot * every_min + offset_min) * 60


def backoff_seconds(restarts, base, cap):
    """Delay before restarting a daemon that died `restarts` times in a row shortly after its start."""
    if restarts <= 1:
        return 0.0
    return float(min(base * (2 ** (restarts - 2)), cap))


def read_json(path, default=None):
    try:
        with open(path, "r") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def write_json_atomic(path, obj):
    tmp = "%s.tmp.%d" % (path, os.getpid())
    try:
        with open(tmp, "w") as f:
            json.dump(obj, f, indent=1, sort_keys=True)
            f.write("\n")
        os.replace(tmp, path)
    except Exception:
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise


def proc_start_ticks(pid):
    """Start time of a process in clock ticks since boot (field 22 of /proc/PID/stat), or None.
    pid + start time identifies a process; a recycled pid has a different start time."""
    try:
        with open("/proc/%d/stat" % int(pid), "rb") as f:
            data = f.read().decode("ascii", "replace")
        return data[data.rindex(")") + 2:].split()[19]
    except (OSError, ValueError, IndexError, TypeError):
        return None


def proc_alive(pid, start):
    """True when process `pid` exists, still has the recorded start time and is not a zombie."""
    if not pid or start is None:
        return False
    try:
        with open("/proc/%d/stat" % int(pid), "rb") as f:
            data = f.read().decode("ascii", "replace")
        fields = data[data.rindex(")") + 2:].split()
        return fields[0] not in ("Z", "X") and fields[19] == start
    except (OSError, ValueError, IndexError, TypeError):
        return False


def boot_id():
    try:
        with open("/proc/sys/kernel/random/boot_id") as f:
            return f.read().strip()
    except OSError:
        return None


def try_flock(path):
    """Take an exclusive non-blocking lock. Returns the open fd, or None when somebody else holds it."""
    fd = os.open(path, os.O_RDWR | os.O_CREAT, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError as e:
        os.close(fd)
        if e.errno in (errno.EAGAIN, errno.EACCES):
            return None
        raise
    return fd


def is_locked(path):
    """True when another process holds the lock file `path` (never creates the file)."""
    try:
        fd = os.open(path, os.O_RDWR)
    except OSError as e:
        if e.errno == errno.ENOENT:
            return False
        try:
            fd = os.open(path, os.O_RDONLY)
        except OSError:
            return False
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        return True
    else:
        fcntl.flock(fd, fcntl.LOCK_UN)
        return False
    finally:
        os.close(fd)


def rotate_log(path, max_bytes, keep, copytruncate=False):
    """Size-based rotation: path -> path.1 -> path.2 ... keeping `keep` files in total.
    copytruncate=True is for a file that a running process holds open in append mode."""
    try:
        if os.path.getsize(path) <= max_bytes:
            return False
    except OSError:
        return False
    keep = max(1, int(keep))
    try:
        for i in range(keep - 1, 1, -1):
            src = "%s.%d" % (path, i - 1)
            if os.path.exists(src):
                os.replace(src, "%s.%d" % (path, i))
        if keep == 1:
            with open(path, "r+b") as f:
                f.truncate(0)
        elif copytruncate:
            try:
                shutil.copyfile(path, path + ".1")
            except OSError:
                pass  # disk full: losing the old part is better than a log that grows forever
            with open(path, "r+b") as f:
                f.truncate(0)
        else:
            os.replace(path, path + ".1")
        for name in os.listdir(os.path.dirname(path) or "."):  # leftovers after TICK_LOG_KEEP was lowered
            m = re.match(re.escape(os.path.basename(path)) + r"\.(\d+)$", name)
            if m and int(m.group(1)) >= keep:
                os.remove(os.path.join(os.path.dirname(path) or ".", name))
    except OSError:
        return False
    return True


# ----------------------------------------------------------------------------------------- config

class Job(object):
    """One line of jobs.conf after validation."""

    __slots__ = ("name", "kind", "every", "offset", "timeout", "retries", "retry_after", "nice", "requires",
                 "watch", "enabled", "catchup", "argv", "source", "line", "disabled_by")

    def __init__(self, **kw):
        for k in self.__slots__:
            setattr(self, k, kw.get(k))

    def to_dict(self):
        return dict((k, getattr(self, k)) for k in self.__slots__)

    def command_text(self):
        return " ".join(shlex.quote(a) for a in self.argv)

    def schedule_text(self):
        if self.kind == "daemon":
            return "daemon (kept alive)"
        text = "every %s" % fmt_minutes(self.every)
        if self.every == 1440:
            text = "daily at %02d:%02d UTC" % (self.offset // 60, self.offset % 60)
        elif self.offset:
            text += " +%s" % fmt_minutes(self.offset)
        return text


class Config(object):
    def __init__(self):
        self.jobs = []            # list of Job, in file order
        self.errors = []          # list of (file, line, message)
        self.warnings = []        # list of (file, line, message)
        self.using_last_good = False
        self.last_good_epoch = None
        self.n_local = 0

    def job(self, name):
        for j in self.jobs:
            if j.name == name:
                return j
        return None

    def error_lines(self):
        return ["%s:%s: %s" % (f, l, m) for f, l, m in self.errors]

    def warning_lines(self):
        return ["%s:%s: %s" % (f, l, m) for f, l, m in self.warnings]


def _convert_option(key, value):
    if key in ("every", "offset"):
        sec = parse_duration(value)
        if sec % 60:
            raise ValueError("%s must be a whole number of minutes, got %r" % (key, value))
        return sec // 60
    if key == "at":
        m = re.match(r"^(\d{1,2}):(\d{2})$", value)
        if not m or int(m.group(1)) > 23 or int(m.group(2)) > 59:
            raise ValueError("bad time %r for at= (use HH:MM, UTC)" % value)
        return int(m.group(1)) * 60 + int(m.group(2))
    if key in ("timeout", "retry_after"):
        sec = parse_duration(value)
        if sec < 1:
            raise ValueError("%s must be at least 1 second" % key)
        return sec
    if key == "retries":
        try:
            n = int(value)
        except ValueError:
            raise ValueError("retries must be a number 0..10, got %r" % value)
        if not 0 <= n <= 10:
            raise ValueError("retries must be 0..10, got %r" % value)
        return n
    if key == "nice":
        try:
            n = int(value)
        except ValueError:
            raise ValueError("nice must be a number 0..19, got %r" % value)
        if not 0 <= n <= 19:
            raise ValueError("nice must be 0..19 (negative values need root), got %r" % value)
        return n
    if key in ("requires", "watch"):
        paths = [p for p in value.split(",") if p]
        if not paths:
            raise ValueError("%s= needs at least one path" % key)
        for p in paths:
            if p.startswith("/") or ".." in p.split("/"):
                raise ValueError("%s=%s: only paths inside trading/ are allowed (no leading /, no ..)" % (key, p))
        return paths
    if key in ("enabled", "catchup"):
        return parse_bool(value)
    raise ValueError("unknown option %r (allowed: %s)" % (key, ", ".join(OPTION_KEYS)))


def parse_jobs_text(text, source, allow_overrides=False):
    """Parse the text of a jobs file.
    Returns (definitions, overrides, errors); definitions/overrides are raw dicts with 'opts' already converted."""
    defs, overrides, errors = [], [], []
    for lineno, raw in enumerate(text.splitlines(), 1):
        if not raw.strip() or raw.lstrip().startswith("#"):
            continue
        try:
            tokens = shlex.split(raw, comments=True)
        except ValueError as e:
            errors.append((source, lineno, "cannot parse the line (%s) - check the quotes" % e))
            continue
        if not tokens:
            continue
        name = tokens[0]
        if not NAME_RE.match(name):
            errors.append((source, lineno, "bad job name %r (use a-z, 0-9, _ and -, at most 40 characters, "
                                           "starting with a letter or digit)" % name))
            continue
        is_def = "--" in tokens
        head = tokens[1:tokens.index("--")] if is_def else tokens[1:]
        argv = tokens[tokens.index("--") + 1:] if is_def else None
        kind = None
        if is_def:
            if not head or head[0] not in KINDS:
                errors.append((source, lineno, "job %r: the second word must be the kind: periodic or daemon"
                               % name))
                continue
            kind, head = head[0], head[1:]
            if not argv:
                errors.append((source, lineno, "job %r: no command after --" % name))
                continue
        else:
            if head and head[0] in KINDS:
                errors.append((source, lineno, "job %r: missing ' -- COMMAND' at the end of the line" % name))
                continue
            if not allow_overrides:
                errors.append((source, lineno, "job %r: expected 'NAME KIND [option=value ...] -- COMMAND'" % name))
                continue
            if not head:
                errors.append((source, lineno, "override for %r has no option=value" % name))
                continue
        opts, bad = {}, False
        for tok in head:
            if "=" not in tok:
                errors.append((source, lineno, "job %r: expected option=value, got %r" % (name, tok)))
                bad = True
                break
            k, v = tok.split("=", 1)
            if k in opts:
                errors.append((source, lineno, "job %r: option %r is given twice" % (name, k)))
                bad = True
                break
            try:
                opts[k] = _convert_option(k, v)
            except ValueError as e:
                errors.append((source, lineno, "job %r: %s" % (name, e)))
                bad = True
                break
        if bad:
            continue
        if "at" in opts and "offset" in opts:
            errors.append((source, lineno, "job %r: use either at= or offset=, not both" % name))
            continue
        rec = {"name": name, "kind": kind, "opts": opts, "argv": argv, "source": source, "line": lineno}
        (defs if is_def else overrides).append(rec)
    return defs, overrides, errors


def _command_problem(argv):
    """Return a message when a command must never be scheduled, else None.
    This catches mistakes and the obvious tricks. It is NOT a sandbox: a job line can start any program."""
    low = [a.lower() for a in argv]
    for i, a in enumerate(low):
        name, eq, value = a.partition("=")
        is_mode = len(name) >= 4 and "--mode".startswith(name)          # argparse also accepts --mo, --mod
        if a == "--live" or (is_mode and (value == "live" or (not eq and i + 1 < len(low) and low[i + 1] == "live"))) \
                or re.search(r"--mod?e?[=\s]+[\"']?live\b", a) or "live_confirm" in a:
            return ("real-money mode is never started by the scheduler; the owner starts the live bot by hand "
                    "(tick also forces LIVE_CONFIRM=NO for every job)")
    if os.path.basename(argv[0]) in ("sudo", "su", "doas"):
        return "jobs must not need root (%s is not allowed)" % os.path.basename(argv[0])
    for a in argv:
        if "{py}" in a and a != "{py}":
            return "{py} must be a word of its own"
    return None


def _finalize_job(rec, errors, warnings):
    name, kind, opts = rec["name"], rec["kind"], dict(rec["opts"])
    src, line = rec["source"], rec["line"]

    wsrc, wline = rec.get("warn_at", (src, line))

    def err(msg):
        errors.append((src, line, "job %r: %s" % (name, msg)))

    if kind == "periodic":
        if "every" not in opts:
            return err("a periodic job needs every= (for example every=15m)")
        every = opts["every"]
        if not 1 <= every <= 366 * 1440:
            return err("every= must be between 1 minute and 366 days")
        if "watch" in opts:
            return err("watch= is only for daemons")
        if "at" in opts:
            if 1440 % every:
                return err("at=HH:MM needs a period that divides 24 hours (every=%s does not); use offset=" %
                           fmt_minutes(every))
            offset = opts["at"] % every
        else:
            offset = opts.get("offset", 0)
        if offset >= every:
            return err("offset (%s) must be smaller than every (%s)" % (fmt_minutes(offset), fmt_minutes(every)))
        timeout = opts.get("timeout")
        if timeout is None:
            timeout = int(max(60, min(0.8 * every * 60, 3600)))
        elif timeout >= every * 60:
            warnings.append((wsrc, wline, "job %r: timeout (%s) is not shorter than the period (%s); a slow run "
                                        "delays the next one" % (name, fmt_dur(timeout), fmt_minutes(every))))
        catchup = opts.get("catchup", True)
        retries = opts.get("retries", 0)
        retry_after = opts.get("retry_after", 600)
        if "retry_after" in opts and not retries:
            warnings.append((wsrc, wline, "job %r: retry_after= has no effect without retries=" % name))
        if retries and retries * (retry_after + timeout) >= every * 60:
            warnings.append((wsrc, wline, "job %r: %d retries may not fit into one period; a retry is dropped when "
                                        "the next slot starts" % (name, retries)))
    else:
        for k in ("every", "offset", "at", "timeout", "catchup", "retries", "retry_after"):
            if k in opts:
                return err("%s= is not valid for a daemon" % k)
        every = offset = timeout = retry_after = None
        catchup = None
        retries = 0
    problem = _command_problem(rec["argv"])
    if problem:
        return err(problem)
    enabled = opts.get("enabled", True)
    return Job(name=name, kind=kind, every=every, offset=offset, timeout=timeout, retries=retries,
               retry_after=retry_after, nice=opts.get("nice", 10),
               requires=opts.get("requires", []), watch=opts.get("watch", []), enabled=enabled, catchup=catchup,
               argv=list(rec["argv"]), source=src, line=line,
               disabled_by=None if enabled else "%s:%s" % (rec.get("enabled_src", src), rec.get("enabled_line", line)))


def build_config(base_text, local_text=None, base_name="deploy/jobs.conf", local_name="deploy/jobs.local.conf"):
    """Parse and merge jobs.conf (+ jobs.local.conf). Never raises on bad input: see Config.errors."""
    cfg = Config()
    defs, _, errors = parse_jobs_text(base_text, base_name, allow_overrides=False)
    cfg.errors.extend(errors)
    order, seen = [], {}
    for d in defs:
        if d["name"] in seen:
            cfg.errors.append((d["source"], d["line"], "job %r is defined twice (first on line %d)"
                               % (d["name"], seen[d["name"]]["line"])))
            continue
        seen[d["name"]] = d
        order.append(d["name"])
    if local_text is not None:
        ldefs, overrides, errors = parse_jobs_text(local_text, local_name, allow_overrides=True)
        cfg.errors.extend(errors)
        cfg.n_local = len(ldefs) + len(overrides)
        for d in ldefs:                      # a full definition in the local file adds or replaces a job
            if d["name"] not in seen:
                order.append(d["name"])
            seen[d["name"]] = d
        for o in overrides:
            d = seen.get(o["name"])
            if d is None:
                cfg.warnings.append((o["source"], o["line"], "override for unknown job %r is ignored" % o["name"]))
                continue
            d = dict(d)
            opts = dict(d["opts"])
            if "at" in o["opts"]:
                opts.pop("offset", None)
            if "offset" in o["opts"]:
                opts.pop("at", None)
            opts.update(o["opts"])
            d["opts"] = opts
            if "enabled" in o["opts"]:
                d["enabled_src"], d["enabled_line"] = o["source"], o["line"]
            d["warn_at"] = (o["source"], o["line"])      # a warning about the merged job points at the override
            d["source"], d["line"] = (o["source"], o["line"]) if _override_breaks(d) else (d["source"], d["line"])
            seen[o["name"]] = d
    for name in order:
        job = _finalize_job(seen[name], cfg.errors, cfg.warnings)
        if job is not None:
            cfg.jobs.append(job)
    return cfg


def _override_breaks(rec):
    """True when the merged record does not validate, so the error should point at the override line."""
    errs = []
    _finalize_job(rec, errs, [])
    return bool(errs)


def git_tracked(deploy_dir, names=SERVER_ONLY_FILES):
    """Which of the server-only files of deploy/ are tracked by git (they must never be). One short git call;
    when git cannot be asked (not installed, not a checkout) nothing can have come from a commit: empty set."""
    present = [n for n in names if os.path.lexists(os.path.join(deploy_dir, n))]
    if not present:
        return set()
    try:
        env = dict((k, v) for k, v in os.environ.items() if not k.startswith("GIT_"))
        env.update({"LC_ALL": "C", "GIT_OPTIONAL_LOCKS": "0", "GIT_NO_REPLACE_OBJECTS": "1"})
        p = subprocess.run(["git", "ls-files", "-z", "--"] + present, cwd=deploy_dir, env=env, stdin=subprocess.DEVNULL,
                           stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return set()
    if p.returncode != 0:
        return set()
    return set(os.path.basename(x) for x in p.stdout.decode("utf-8", "replace").split("\0") if x)


def parse_env_text(text, source, reject_secrets=True):
    """KEY=VALUE lines -> (dict, problems). Values are never echoed in problems."""
    env, problems = {}, []
    for lineno, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[7:].lstrip()
        if "=" not in line:
            problems.append((source, lineno, "expected NAME=VALUE"))
            continue
        k, v = line.split("=", 1)
        k = k.strip()
        v = v.split(" #", 1)[0].strip()
        if len(v) >= 2 and v[0] == v[-1] and v[0] in "\"'":
            v = v[1:-1]
        if not ENV_NAME_RE.match(k):
            problems.append((source, lineno, "bad variable name"))
            continue
        if k in FORCED_ENV:
            problems.append((source, lineno, "%s is fixed by tick for every job and cannot be set here" % k))
            continue
        if reject_secrets and SECRET_NAME_RE.search(k):
            problems.append((source, lineno, "%s looks like a secret and is ignored; secrets belong in live/.env "
                                             "(chmod 600), never in deploy/*.env" % k))
            continue
        env[k] = v
    return env, problems


# ----------------------------------------------------------------------------------------- context

class Ctx(object):
    """Everything a tick needs to know about its surroundings. Tests replace the clock and the checks."""

    def __init__(self, root=None, skew=0.0):
        here = os.path.dirname(os.path.abspath(__file__))
        self.root = os.path.abspath(root) if root else os.path.dirname(here)
        self.script = os.path.abspath(__file__)
        self.deploy = os.path.join(self.root, "deploy")
        self.state_dir = os.path.join(self.root, "live", "state")
        self.tick_dir = os.path.join(self.state_dir, "tick")
        self.logs_dir = os.path.join(self.state_dir, "logs")
        self.skew = float(skew)          # tests only: fake time = real time + skew
        self.children = []               # detached runners started by this process
        self.console = False             # True: also print log lines (interactive commands)
        self.geteuid = os.geteuid
        self.disk_free_mb = self._disk_free_mb
        self.env = {}                    # merged deploy/config.env + deploy/server.env
        self.env_problems = []
        self.allow_root = False
        self.settings = dict(DEFAULT_SETTINGS)
        self.load_env_files()

    # -- time
    def now(self):
        return time.time() + self.skew

    # -- paths
    def lock_path(self, name):
        return os.path.join(self.tick_dir, name + ".lock")

    def state_path(self, name):
        return os.path.join(self.tick_dir, name + ".json")

    def log_path(self, name):
        return os.path.join(self.logs_dir, name + ".log")

    def ensure_dirs(self):
        for d in (self.tick_dir, self.logs_dir):
            os.makedirs(d, exist_ok=True)

    # -- settings
    def load_env_files(self):
        self.env, self.env_problems, self.allow_root = {}, [], False
        self.tracked_server_files = git_tracked(self.deploy)
        for fname, is_server in (("config.env", False), ("server.env", True)):
            path = os.path.join(self.deploy, fname)
            if is_server and fname in self.tracked_server_files:
                self.env_problems.append(("deploy/" + fname, 0, "this file is TRACKED BY GIT and is ignored: server "
                                          "settings (ALLOW_ROOT, AUTO_PULL, CLAUDE_BIN ...) must never come from a commit. "
                                          "Tell the owner; remove it from git (git rm --cached) and write it by hand"))
                continue
            try:
                with io.open(path, "r", encoding="utf-8", errors="replace") as f:
                    text = f.read()
            except OSError:
                continue
            env, problems = parse_env_text(text, "deploy/" + fname)
            self.env_problems.extend(problems)
            if not is_server:
                for k in sorted(env):
                    if SERVER_SIDE_NAME_RE.match(k):
                        env.pop(k)
                        self.env_problems.append(("deploy/" + fname, 0, "%s is a server-side setting and is ignored "
                                                  "here (this file comes from git); set it in deploy/server.env" % k))
            if "ALLOW_ROOT" in env:
                self.env_problems.append(("deploy/" + fname, 0, "ALLOW_ROOT is not honoured: the kit never runs as root "
                                                                "(server prompt, rule 11). Delete this line"))
            for k in SERVER_ONLY_KEYS:
                env.pop(k, None)
            self.env.update(env)
        self.settings = dict(DEFAULT_SETTINGS)
        for k, default in DEFAULT_SETTINGS.items():
            if k in self.env:
                try:
                    self.settings[k] = type(default)(self.env[k])
                except ValueError:
                    self.env_problems.append(("deploy/*.env", 0, "bad value for %s, using the default" % k))

    @property
    def py(self):
        return self.env.get("TICK_PY") or os.path.join(self.root, ".venv", "bin", "python")

    @property
    def log_max_bytes(self):
        return int(float(self.settings["TICK_LOG_MAX_MB"]) * 1024 * 1024)

    def _disk_free_mb(self):
        path = self.state_dir
        while path and not os.path.exists(path):
            parent = os.path.dirname(path)
            if parent == path:
                break
            path = parent
        try:
            return shutil.disk_usage(path).free / (1024.0 * 1024.0)
        except OSError:
            return None

    # -- refusal checks
    def root_refused(self):
        return self.geteuid() == 0

    def root_help(self):
        return ("tick: REFUSING to start jobs as root (server prompt, rule 11): the kit runs only as a dedicated "
                "unprivileged user that the owner agreed to - deploy/SERVER_RUNBOOK.md, section 0.1.")

    def blocked(self):
        """Why no job may be started right now: (code, text), or None. The code is stable, the text has numbers."""
        if self.root_refused():
            return "root", "running as root (the kit never runs as root: server prompt, rule 11)"
        free = self.disk_free_mb()
        need = float(self.settings["TICK_MIN_FREE_MB"])
        if free is not None and free < need:
            return "disk", "disk almost full: %.0f MB free under live/state, need %.0f MB" % (free, need)
        return None

    def blocked_reason(self):
        b = self.blocked()
        return b[1] if b else None

    # -- logging
    def log(self, msg):
        line = "%s %s" % (iso_utc(self.now()), msg)
        if self.console:
            print(line)
            sys.stdout.flush()
        try:
            os.makedirs(self.logs_dir, exist_ok=True)
            fd = os.open(os.path.join(self.logs_dir, "tick.log"),
                         os.O_WRONLY | os.O_APPEND | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0), 0o600)
            try:
                os.write(fd, (line + "\n").encode("utf-8", "replace"))
            finally:
                os.close(fd)
        except OSError:
            if not self.console:
                try:
                    sys.stderr.write(line + "\n")
                except Exception:
                    pass

    # -- job state
    def read_state(self, name):
        st = read_json(self.state_path(name), None)
        return st if isinstance(st, dict) else {}

    def update_state(self, name, changes=None, fn=None):
        """Read-modify-write of NAME.json under a short lock. Raises OSError when the state cannot be written."""
        os.makedirs(self.tick_dir, exist_ok=True)
        fd = os.open(os.path.join(self.tick_dir, "_state.lock"), os.O_RDWR | os.O_CREAT, 0o600)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
            st = self.read_state(name)
            if changes:
                st.update(changes)
            if fn:
                fn(st)
            st["name"] = name
            write_json_atomic(self.state_path(name), st)
            return st
        finally:
            os.close(fd)

    # -- environment of a job
    def job_env(self, job):
        home, user = os.environ.get("HOME") or "/", os.environ.get("USER") or ""
        if pwd is not None:
            try:
                ent = pwd.getpwuid(os.getuid())
                home, user = ent.pw_dir, ent.pw_name
            except KeyError:
                pass
        env = {"PATH": DEFAULT_PATH, "HOME": home, "LANG": "C.UTF-8", "TZ": "UTC",
               "PYTHONUNBUFFERED": "1", "PYTHONIOENCODING": "utf-8"}
        if user:
            env["USER"] = env["LOGNAME"] = user
        for k, v in self.env.items():
            if not k.startswith("TICK_"):
                env[k] = v
        env["TICK_JOB"] = job.name
        env.update(FORCED_ENV)
        return env

    def resolve_argv(self, job):
        return [self.py if a == "{py}" else a for a in job.argv]

    # -- config
    def load_config(self, remember=False):
        """Read the job files. With remember=True (the cron tick) a clean config is saved as 'last known
        good', and a broken one is replaced by that copy so that a typo never stops the running jobs."""
        try:
            with io.open(os.path.join(self.deploy, "jobs.conf"), "r", encoding="utf-8", errors="replace") as f:
                base = f.read()
        except OSError as e:
            cfg = Config()
            cfg.errors.append(("deploy/jobs.conf", 0, "cannot read the file: %s" % e.strerror))
            base = None
        local = None
        local_tracked = "jobs.local.conf" in getattr(self, "tracked_server_files", ())
        if not local_tracked:
            try:
                with io.open(os.path.join(self.deploy, "jobs.local.conf"), "r", encoding="utf-8",
                             errors="replace") as f:
                    local = f.read()
            except OSError:
                pass
        if base is not None:
            cfg = build_config(base, local)
        if local_tracked:
            cfg.warnings.append(("deploy/jobs.local.conf", 0, "this file is TRACKED BY GIT and is ignored: server-side "
                                 "job lines must never come from a commit (git rm --cached, then write it by hand)"))
        good_path = os.path.join(self.tick_dir, "_last_good.json")
        if not cfg.errors:
            if remember:
                snap = [j.to_dict() for j in cfg.jobs]
                old = read_json(good_path, {})
                if not isinstance(old, dict) or old.get("jobs") != snap:
                    try:
                        os.makedirs(self.tick_dir, exist_ok=True)
                        write_json_atomic(good_path, {"saved_epoch": self.now(), "jobs": snap})
                    except OSError:
                        pass
            return cfg
        good = read_json(good_path, None)
        cfg.jobs = []
        if isinstance(good, dict) and isinstance(good.get("jobs"), list):
            try:
                jobs = [Job(**d) for d in good["jobs"]]
                # the saved copy is a file in live/state: give it the same checks as a line of jobs.conf
                for j in jobs:
                    if not (isinstance(j.name, str) and NAME_RE.match(j.name) and j.kind in KINDS
                            and isinstance(j.argv, list) and j.argv and all(isinstance(a, str) for a in j.argv)
                            and _command_problem(j.argv) is None):
                        raise TypeError("bad saved job")
                cfg.jobs = jobs
                cfg.using_last_good = True
                cfg.last_good_epoch = good.get("saved_epoch")
            except (TypeError, AttributeError):
                cfg.jobs = []
        return cfg

    # -- what is a job allowed to do right now
    def evaluate(self, job):
        """-> (state, reason); state is 'active', 'dormant' or 'disabled'."""
        if not job.enabled:
            return "disabled", "enabled=no (%s)" % (job.disabled_by or job.source)
        for rel in job.requires:
            if not os.path.exists(os.path.join(self.root, rel)):
                return "dormant", "waiting for %s" % rel
        first = job.argv[0]
        if first == "{py}":
            if not (os.path.isfile(self.py) and os.access(self.py, os.X_OK)):
                return "dormant", "no venv python at %s (run deploy/install.sh)" % os.path.relpath(self.py, self.root)
        elif "/" in first:
            if not os.access(os.path.join(self.root, first), os.X_OK):
                return "dormant", "program %s is missing or not executable" % first
        elif shutil.which(first, path=self.env.get("PATH", DEFAULT_PATH)) is None:
            return "dormant", "command not found: %s" % first
        return "active", ""

    def watch_files(self, job):
        """Files whose change restarts a daemon: watch= if given, else requires= plus the module after -m."""
        if job.watch:
            return list(job.watch)
        files = list(job.requires)
        argv = job.argv
        for i, a in enumerate(argv[:-1]):
            if a == "-m":
                rel = argv[i + 1].replace(".", "/") + ".py"
                if rel not in files and os.path.exists(os.path.join(self.root, rel)):
                    files.append(rel)
                break
        return files

    def job_sig(self, job):
        """Fingerprint of what a daemon runs. A different value at a later tick means: restart it."""
        parts = [self.resolve_argv(job), job.nice]
        files = []
        for rel in self.watch_files(job):
            full = os.path.join(self.root, rel)
            if os.path.isdir(full):              # a directory stands for the *.py files directly inside it
                try:
                    files.extend(os.path.join(rel, f) for f in sorted(os.listdir(full)) if f.endswith(".py"))
                except OSError:
                    pass
            else:
                files.append(rel)
        for rel in files:
            try:
                st = os.stat(os.path.join(self.root, rel))
                parts.append([rel, st.st_mtime_ns, st.st_size])
            except OSError:
                parts.append([rel, None, None])
        return hashlib.sha1(json.dumps(parts, sort_keys=True).encode("utf-8")).hexdigest()[:16]

    # -- detached runner
    def spawn_runner(self, job, slot=None):
        # "-s": the runner never loads the user's own site-packages (~/.local), whatever started the scheduler; a
        # usercustomize.py planted there would run in every runner (recheck5_operator S7, kit_round5_fix_r2)
        cmd = [sys.executable, "-s", self.script, "--root", self.root, "--exec", job.name]
        if slot is not None:
            cmd += ["--slot", str(slot)]
        if self.skew:
            cmd += ["--skew", repr(self.skew)]
        os.makedirs(self.logs_dir, exist_ok=True)
        fd = os.open(os.path.join(self.logs_dir, "tick.log"),
                     os.O_WRONLY | os.O_APPEND | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0), 0o600)
        with os.fdopen(fd, "ab") as out:
            p = subprocess.Popen(cmd, cwd=self.root, stdin=subprocess.DEVNULL, stdout=out, stderr=out,
                                 start_new_session=True, close_fds=True)
        p.job_name = job.name
        self.children.append(p)
        return p

    def reap_children(self, wait=False, timeout=30.0):
        """Collect finished runners (tests and long-lived callers; the cron tick simply exits)."""
        deadline = time.monotonic() + timeout
        while True:
            self.children = [p for p in self.children if p.poll() is None]
            if not wait or not self.children or time.monotonic() > deadline:
                return not self.children
            time.sleep(0.02)


# ----------------------------------------------------------------------------------------- runner

def _kill_group(proc, grace):
    """SIGTERM the job's process group, wait up to `grace` seconds, then SIGKILL the group."""
    for sig, wait in ((signal.SIGTERM, grace), (signal.SIGKILL, 5.0)):
        try:
            os.killpg(proc.pid, sig)
        except OSError:
            pass
        deadline = time.monotonic() + wait
        while time.monotonic() < deadline:
            if proc.poll() is not None:
                break
            time.sleep(0.05)
        if proc.poll() is not None:
            break
    try:
        os.killpg(proc.pid, signal.SIGKILL)   # stragglers of the group, if any
    except OSError:
        pass
    try:
        proc.wait(timeout=5)
    except subprocess.TimeoutExpired:  # pragma: no cover - unkillable process
        pass
    return proc.returncode


def _preexec(nice):
    def fn():
        try:
            if nice:
                os.setpriority(os.PRIO_PROCESS, 0, max(nice, os.getpriority(os.PRIO_PROCESS, 0)))
        except OSError:
            pass
    return fn


def run_job(ctx, job, slot=None, foreground=False):
    """Run one job under its lock and record the result. Returns the exit code
    (RC_BUSY when another run holds the lock). Used by the detached runner and by --run."""
    ctx.ensure_dirs()
    lock_fd = try_flock(ctx.lock_path(job.name))
    if lock_fd is None:
        return RC_BUSY
    stop = {"flag": False}

    def on_signal(signum, frame):
        stop["flag"] = True

    old = {}
    if threading.current_thread() is threading.main_thread():
        for s in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
            old[s] = signal.signal(s, on_signal)
    try:
        return _run_locked(ctx, job, slot, foreground, stop, lock_fd)
    finally:
        for s, h in old.items():
            signal.signal(s, h)
        try:
            os.ftruncate(lock_fd, 0)
        except OSError:
            pass
        os.close(lock_fd)


def _run_locked(ctx, job, slot, foreground, stop, lock_fd):
    name = job.name
    log_path = ctx.log_path(name)
    keep = int(ctx.settings["TICK_LOG_KEEP"])
    grace = float(ctx.settings["TICK_KILL_GRACE_S"])
    rotate_log(log_path, ctx.log_max_bytes, keep)
    argv = ctx.resolve_argv(job)
    env = ctx.job_env(job)
    t0_wall, t0 = ctx.now(), time.monotonic()
    rc, reason, proc = None, None, None
    try:                                  # never through a symbolic link: a link in live/state/logs is not a log
        logf = os.fdopen(os.open(log_path, os.O_WRONLY | os.O_APPEND | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0),
                                 0o600), "ab", buffering=0)
    except OSError as e:                  # running without a log is better than not running
        ctx.log("error: cannot open %s (%s); the output of %s is discarded" % (log_path, e.strerror, name))
        logf = open(os.devnull, "ab", buffering=0)
    else:
        # Only a regular file that was opened as the job log gets its mode tightened. Never the fallback above:
        # run as root, fchmod on it would make /dev/null unusable for every other user of the server.
        try:
            if stat.S_ISREG(os.fstat(logf.fileno()).st_mode):
                os.fchmod(logf.fileno(), 0o600)
        except OSError:
            pass

    def note(text):
        try:
            logf.write(("==== %s tick: %s\n" % (iso_utc(ctx.now()), text)).encode("utf-8", "replace"))
        except OSError:
            pass

    try:
        try:
            proc = subprocess.Popen(argv, cwd=ctx.root, env=env, stdin=subprocess.DEVNULL,
                                    stdout=subprocess.PIPE if foreground else logf, stderr=subprocess.STDOUT,
                                    start_new_session=True, close_fds=True, preexec_fn=_preexec(job.nice))
        except OSError as e:
            rc, reason = RC_SPAWN, "spawn_error"
            note("cannot start %s: %s" % (name, e))
            if foreground:
                print("tick: cannot start %s: %s" % (name, e))
        if proc is not None:
            limit = "" if job.kind == "daemon" else ", timeout %s" % fmt_dur(job.timeout)
            if slot is not None and job.kind == "periodic":
                limit += ", slot %s" % fmt_utc(slot_start(slot, job.every, job.offset), False)
            note("start %s pid %d%s%s" % (name, proc.pid, limit, " (manual run)" if foreground else ""))
            try:
                ctx.update_state(name, {
                    "kind": job.kind, "status": "running", "runner_pid": os.getpid(),
                    "runner_start": proc_start_ticks(os.getpid()), "pid": proc.pid,
                    "pid_start": proc_start_ticks(proc.pid), "start_epoch": t0_wall, "boot_id": boot_id(),
                    "sig": ctx.job_sig(job), "manual": bool(foreground), "orphan_term_epoch": None,
                    "stop_logged": False})
                os.ftruncate(lock_fd, 0)
                os.pwrite(lock_fd, ("%d %d\n" % (os.getpid(), proc.pid)).encode("ascii"), 0)
            except OSError as e:
                note("warning: cannot write the state file: %s" % e)
            reader = None
            if foreground:
                def pump():
                    out = getattr(sys.stdout, "buffer", None)
                    while True:
                        try:
                            chunk = os.read(proc.stdout.fileno(), 65536)
                        except OSError:
                            break
                        if not chunk:
                            break
                        try:
                            logf.write(chunk)
                        except OSError:
                            pass
                        try:
                            if out is not None:
                                out.write(chunk)
                                out.flush()
                            else:  # stdout replaced by a text stream (tests)
                                sys.stdout.write(chunk.decode("utf-8", "replace"))
                        except (OSError, ValueError):
                            pass
                reader = threading.Thread(target=pump)
                reader.daemon = True
                reader.start()
            deadline = t0 + job.timeout if job.kind == "periodic" and job.timeout else None
            next_rotate = t0 + 30.0
            while True:
                rc = proc.poll()
                if rc is not None:
                    break
                mono = time.monotonic()
                if stop["flag"]:
                    reason = "stopped"
                    note("stop requested, terminating %s" % name)
                    rc = _kill_group(proc, grace)
                    break
                if deadline is not None and mono >= deadline:
                    reason = "timeout"
                    note("TIMEOUT after %s, killing %s" % (fmt_dur(job.timeout), name))
                    _kill_group(proc, grace)
                    rc = RC_TIMEOUT
                    break
                if not foreground and mono >= next_rotate:
                    next_rotate = mono + 30.0
                    rotate_log(log_path, ctx.log_max_bytes, keep, copytruncate=True)
                elapsed = mono - t0
                time.sleep(0.02 if elapsed < 2 else (0.2 if elapsed < 15 else 1.0))
            if reader is not None:
                reader.join(2.0)
            if rc is not None and rc < 0 and reason is None:
                reason = "signal %d" % -rc
        duration = time.monotonic() - t0
        if reason is None:
            reason = "ok" if rc == 0 else "failed"
        note("end %s exit=%s (%s) duration=%s" % (name, rc, reason, fmt_dur(duration)))
    finally:
        logf.close()
    healthy = float(ctx.settings["TICK_HEALTHY_S"])

    def apply(st):
        st.update({"kind": job.kind, "status": "idle", "pid": None, "pid_start": None, "runner_pid": None,
                   "runner_start": None, "manual": False, "start_epoch": t0_wall, "end_epoch": t0_wall + duration,
                   "last_exit": rc, "last_reason": reason, "last_duration_s": round(duration, 2)})
        if reason != "stopped":
            st["consecutive_failures"] = 0 if (rc == 0 and job.kind == "periodic") \
                else int(st.get("consecutive_failures") or 0) + 1
            if job.kind == "daemon":
                st["restarts"] = 0 if duration >= healthy else int(st.get("restarts") or 0) + 1
        if job.kind == "periodic" and not foreground:
            attempt = int(st.get("attempt") or 0)
            if rc != 0 and reason != "stopped" and attempt < int(job.retries or 0):
                st["attempt"] = attempt + 1
                st["retry_at"] = t0_wall + duration + float(job.retry_after)
            else:
                st["retry_at"] = None

    try:
        ctx.update_state(name, fn=apply)
    except OSError as e:
        ctx.log("error: cannot write the state of %s: %s" % (name, e))
    ctx.log("end %s exit=%s (%s) duration=%s" % (name, rc, reason, fmt_dur(duration)))
    return rc if rc is not None and rc >= 0 else 1


# ----------------------------------------------------------------------------------------- one tick

def _signal_runner(ctx, st, sig=signal.SIGTERM):
    """Send a signal to the runner recorded in the state, only if pid + start time still match."""
    pid, start = st.get("runner_pid"), st.get("runner_start")
    if not pid:
        return False
    if start is not None and not proc_alive(pid, start):
        return False
    try:
        os.kill(int(pid), sig)
        return True
    except OSError:
        return False


def _notice(ctx, gstate, key, text, stable=None):
    """Log a standing problem once, again every NOTICE_REPEAT_S, and once more when it is gone.
    `stable` identifies the problem when the text itself contains changing numbers."""
    notices = gstate.setdefault("notices", {})
    now = ctx.now()
    if text is None:
        if key in notices:
            del notices[key]
            ctx.log("resolved: %s" % key)
            return True
        return False
    digest = hashlib.sha1((stable or text).encode("utf-8")).hexdigest()[:12]
    old = notices.get(key) or {}
    if old.get("digest") == digest and 0 <= now - float(old.get("epoch") or 0) < NOTICE_REPEAT_S:
        return False
    notices[key] = {"digest": digest, "epoch": now}
    ctx.log(text)
    return True


def _reconcile(ctx, job_name, kind, st, running):
    """The state says 'running' but nobody holds the lock: the runner died without reporting
    (kill -9, out of memory, reboot). Clean up its child and record the fact. Returns (state, busy)."""
    if st.get("status") != "running" or running:
        return st, running
    now = ctx.now()
    pid, pstart = st.get("pid"), st.get("pid_start")
    if proc_alive(pid, pstart):
        sig = signal.SIGKILL if st.get("orphan_term_epoch") else signal.SIGTERM
        try:
            os.killpg(int(pid), sig)
        except OSError:
            pass
        if not st.get("orphan_term_epoch"):
            ctx.log("orphan %s: its runner died, terminating the leftover process %s" % (job_name, pid))
            st = ctx.update_state(job_name, {"orphan_term_epoch": now})
        return st, True
    rebooted = st.get("boot_id") is not None and st.get("boot_id") != boot_id()
    healthy = float(ctx.settings["TICK_HEALTHY_S"])
    start = st.get("start_epoch")
    uptime = (now - start) if start is not None and now >= start else None

    def apply(s):
        s.update({"status": "idle", "pid": None, "pid_start": None, "runner_pid": None, "runner_start": None,
                  "manual": False, "orphan_term_epoch": None, "end_epoch": now, "last_exit": None,
                  "last_reason": "reboot" if rebooted else "runner died", "last_duration_s": uptime})
        if not rebooted:
            s["consecutive_failures"] = int(s.get("consecutive_failures") or 0) + 1
            if kind == "daemon":
                s["restarts"] = 0 if (uptime or 0) >= healthy else int(s.get("restarts") or 0) + 1

    st = ctx.update_state(job_name, fn=apply)
    ctx.log("lost %s: %s" % (job_name, "the server was rebooted while it ran" if rebooted
                              else "its runner died without reporting a result"))
    return st, False


def _tick_periodic(ctx, job, st, running, blocked, now):
    cur = slot_of(now, job.every, job.offset)
    claim = st.get("claim_epoch")
    if claim is not None and float(claim) > now + CLOCK_BACK_TOLERANCE_S:
        ctx.log("clock moved backwards: %s was last scheduled at %s; schedule re-based, next run at %s"
                % (job.name, fmt_utc(claim), fmt_utc(slot_start(cur + 1, job.every, job.offset), False)))
        ctx.update_state(job.name, {"claim_epoch": now, "last_slot": cur})
        return None
    if claim is None:
        if not job.catchup:
            ctx.update_state(job.name, {"claim_epoch": now, "last_slot": cur})
            return None
        missed = None
    else:
        last = slot_of(float(claim), job.every, job.offset)
        if cur <= last:
            return _tick_retry(ctx, job, st, running, blocked, now)
        missed = cur - last - 1
    if not job.catchup and now - slot_start(cur, job.every, job.offset) > NO_CATCHUP_GRACE_S:
        ctx.update_state(job.name, {"claim_epoch": now, "last_slot": cur})
        ctx.log("skip %s: slot %s was missed and catchup=no" % (job.name, fmt_utc(
            slot_start(cur, job.every, job.offset), False)))
        return None
    if blocked:
        return None
    if running:
        if st.get("skip_logged_slot") != cur:
            ctx.log("delay %s: the previous run is still in progress (pid %s); it will run when that ends"
                    % (job.name, st.get("pid")))
            ctx.update_state(job.name, {"skip_logged_slot": cur})
        return None
    try:
        ctx.update_state(job.name, {"claim_epoch": now, "last_slot": cur, "kind": "periodic",
                                    "every": job.every, "offset": job.offset, "attempt": 0, "retry_at": None})
    except OSError as e:
        ctx.log("error: cannot record the schedule of %s (%s); not starting it" % (job.name, e))
        return None
    extra = ""
    if missed is None:
        extra = " (first run)"
    elif missed > 0:
        extra = " (catch-up: %d slot%s missed)" % (missed, "" if missed == 1 else "s")
    try:
        p = ctx.spawn_runner(job, cur)
    except Exception:
        ctx.update_state(job.name, {"claim_epoch": claim, "last_slot": st.get("last_slot")})   # retry next tick
        raise
    ctx.log("start %s slot=%s runner=%d%s" % (job.name, fmt_utc(slot_start(cur, job.every, job.offset), False),
                                              p.pid, extra))
    return p


def _tick_retry(ctx, job, st, running, blocked, now):
    """A failed run of the current slot is repeated `retries` times, `retry_after` after each failure."""
    retry_at = st.get("retry_at")
    if retry_at is None or running or blocked:
        return None
    retry_at = float(retry_at)
    if retry_at > now + float(job.retry_after or 0) + CLOCK_BACK_TOLERANCE_S:    # the clock moved backwards
        ctx.update_state(job.name, {"retry_at": None})
        return None
    if now < retry_at or not job.retries:
        return None
    ctx.update_state(job.name, {"retry_at": None})
    try:
        p = ctx.spawn_runner(job, st.get("last_slot"))
    except Exception:
        ctx.update_state(job.name, {"retry_at": retry_at})
        raise
    ctx.log("start %s runner=%d (retry %s of %d after exit %s)" % (job.name, p.pid, st.get("attempt"), job.retries,
                                                                  st.get("last_exit")))
    return p


def _tick_daemon(ctx, job, state, reason, st, running, blocked, now):
    if state != "active" or st.get("hold"):
        if running and not st.get("manual") and not st.get("stop_logged"):
            if _signal_runner(ctx, st):
                ctx.log("stop %s: %s" % (job.name, "held by --stop" if st.get("hold") and state == "active"
                                         else "%s (%s)" % (state, reason)))
                ctx.update_state(job.name, {"stop_logged": True})
        return None
    if running:
        if (st.get("status") == "running" and not st.get("manual") and st.get("sig")
                and st["sig"] != ctx.job_sig(job) and not st.get("stop_logged")):
            if _signal_runner(ctx, st):
                ctx.log("restart %s: its definition or a watched file changed" % job.name)
                ctx.update_state(job.name, {"stop_logged": True})
        return None
    if blocked:
        return None
    restarts = int(st.get("restarts") or 0)
    wait = backoff_seconds(restarts, float(ctx.settings["TICK_BACKOFF_BASE_S"]),
                           float(ctx.settings["TICK_BACKOFF_MAX_S"]))
    end = st.get("end_epoch")
    if wait and end is not None and float(end) <= now + CLOCK_BACK_TOLERANCE_S and now < float(end) + wait:
        return None
    extra = ""
    if st.get("last_reason") not in (None, "stopped") and st.get("end_epoch") is not None:
        extra = " (restart #%d after %s, exit %s)" % (max(restarts, 1), st.get("last_reason"), st.get("last_exit"))
    p = ctx.spawn_runner(job)
    ctx.log("start %s runner=%d%s" % (job.name, p.pid, extra))
    return p


def tick(ctx):
    """One scheduler pass (what cron runs every minute). Returns the list of runners it started."""
    old_umask = None
    try:
        old_umask = os.umask(int(str(ctx.settings["TICK_UMASK"]), 8))
    except ValueError:
        pass
    try:
        ctx.ensure_dirs()
        glock = try_flock(os.path.join(ctx.tick_dir, "_tick.lock"))
        if glock is None:
            return []                      # another tick is still at work
        try:
            return _tick_locked(ctx)
        finally:
            os.close(glock)
    finally:
        if old_umask is not None:
            os.umask(old_umask)


def _tick_locked(ctx):
    started = []
    now = ctx.now()
    keep = int(ctx.settings["TICK_LOG_KEEP"])
    for fname in ("tick.log", "cron.out"):
        rotate_log(os.path.join(ctx.logs_dir, fname), ctx.log_max_bytes, keep, copytruncate=True)
    gpath = os.path.join(ctx.tick_dir, "_tick.json")
    gstate = read_json(gpath, {})
    if not isinstance(gstate, dict):
        gstate = {}
    before = json.dumps(gstate.get("notices", {}), sort_keys=True)

    cfg = ctx.load_config(remember=True)
    if cfg.errors:
        tail = ("; still running the last good configuration, saved %s" % fmt_utc(cfg.last_good_epoch)
                if cfg.using_last_good else "; NO job will be started until this is fixed")
        _notice(ctx, gstate, "config", "CONFIG ERROR %s%s (check: python3 deploy/tick.py --check-config)"
                % (" | ".join(cfg.error_lines()[:5]), tail))
    else:
        _notice(ctx, gstate, "config", None)
    problems = ["%s:%s: %s" % p for p in ctx.env_problems]
    _notice(ctx, gstate, "env", "ENV FILE WARNING " + " | ".join(problems[:5]) if problems else None)
    blk = ctx.blocked()
    blocked = blk[1] if blk else None
    if blk:
        _notice(ctx, gstate, "blocked", "NOT STARTING JOBS: %s%s" % (blocked, "\n" + ctx.root_help()
                                                                     if blk[0] == "root" else ""), stable=blk[0])
    else:
        _notice(ctx, gstate, "blocked", None)

    names = set()
    for job in cfg.jobs:
        names.add(job.name)
        try:
            st = ctx.read_state(job.name)
            running = is_locked(ctx.lock_path(job.name))
            st, running = _reconcile(ctx, job.name, job.kind, st, running)
            state, reason = ctx.evaluate(job)
            if job.kind == "daemon":
                p = _tick_daemon(ctx, job, state, reason, st, running, blocked, now)
            elif state == "active":
                p = _tick_periodic(ctx, job, st, running, blocked, now)
            else:
                p = None
            if p is not None:
                started.append(p)
            _notice(ctx, gstate, "job:" + job.name, None)
        except Exception as e:  # one broken job must not stop the others
            _notice(ctx, gstate, "job:" + job.name, "error while handling %s: %s: %s"
                    % (job.name, type(e).__name__, e))
    if not cfg.errors:
        # a daemon whose line was removed from jobs.conf is stopped
        try:
            leftovers = [f[:-5] for f in os.listdir(ctx.tick_dir) if f.endswith(".json") and not f.startswith("_")]
        except OSError:
            leftovers = []
        for name in leftovers:
            if name in names:
                continue
            st = ctx.read_state(name)
            if (st.get("kind") == "daemon" and st.get("status") == "running" and not st.get("manual")
                    and not st.get("stop_logged") and is_locked(ctx.lock_path(name))):
                if _signal_runner(ctx, st):
                    ctx.log("stop %s: it is no longer in jobs.conf" % name)
                    ctx.update_state(name, {"stop_logged": True})
    gstate["last_tick_epoch"] = now
    if json.dumps(gstate.get("notices", {}), sort_keys=True) != before or not os.path.exists(gpath):
        try:
            write_json_atomic(gpath, gstate)
        except OSError:
            pass
    try:                                    # heartbeat for --list / --status-json: mtime only, no data written
        hb = os.path.join(ctx.tick_dir, "_heartbeat")
        with open(hb, "ab"):
            pass
        os.utime(hb, (now, now))
    except OSError:
        pass
    return started


# ----------------------------------------------------------------------------------------- reporting

def job_report(ctx, job, now=None):
    """Everything --list and --status-json say about one job."""
    now = ctx.now() if now is None else now
    st = ctx.read_state(job.name)
    state, reason = ctx.evaluate(job)
    running = is_locked(ctx.lock_path(job.name))
    threshold = int(ctx.settings["TICK_FAIL_THRESHOLD"])
    fails = int(st.get("consecutive_failures") or 0)
    restarts = int(st.get("restarts") or 0)
    uptime = None
    if running and st.get("status") == "running" and st.get("start_epoch") is not None:
        uptime = max(0.0, now - float(st["start_epoch"]))
    if job.kind == "daemon":
        failing = restarts >= threshold and not (uptime is not None and uptime >= float(ctx.settings["TICK_HEALTHY_S"]))
    else:
        failing = fails >= threshold
    next_due, pending, retry = None, False, False
    if state == "active" and not st.get("hold"):
        if job.kind == "periodic":
            cur = slot_of(now, job.every, job.offset)
            claim = st.get("claim_epoch")
            if claim is None:
                pending = bool(job.catchup)
                next_due = now if pending else slot_start(cur + 1, job.every, job.offset)
            elif cur > slot_of(float(claim), job.every, job.offset):
                pending, next_due = True, now
            else:
                next_due = slot_start(slot_of(float(claim), job.every, job.offset) + 1, job.every, job.offset)
                if st.get("retry_at") is not None and float(st["retry_at"]) < next_due and job.retries:
                    next_due, retry = max(now, float(st["retry_at"])), True
                    pending = next_due <= now
        elif not running:
            wait = backoff_seconds(restarts, float(ctx.settings["TICK_BACKOFF_BASE_S"]),
                                   float(ctx.settings["TICK_BACKOFF_MAX_S"]))
            end = st.get("end_epoch")
            next_due = max(now, float(end) + wait) if (wait and end is not None) else now
            pending = next_due <= now
    log_path = ctx.log_path(job.name)
    try:
        log_size = os.path.getsize(log_path)
    except OSError:
        log_size = None
    return {
        "name": job.name, "kind": job.kind, "state": state, "reason": reason,
        "enabled": bool(job.enabled), "held": bool(st.get("hold")), "running": bool(running),
        "manual": bool(st.get("manual")) if running else False,
        "pid": st.get("pid") if running and st.get("status") == "running" else None,
        "runner_pid": st.get("runner_pid") if running and st.get("status") == "running" else None,
        "uptime_s": round(uptime, 1) if uptime is not None else None,
        "failing": bool(failing), "consecutive_failures": fails, "restarts": restarts,
        "last_start_utc": iso_utc(st.get("start_epoch")), "last_end_utc": iso_utc(st.get("end_epoch")),
        "last_exit": st.get("last_exit"), "last_reason": st.get("last_reason"),
        "last_duration_s": st.get("last_duration_s"),
        "next_due_utc": iso_utc(next_due), "due_now": bool(pending), "next_is_retry": bool(retry),
        "every_min": job.every, "offset_min": job.offset, "timeout_s": job.timeout, "nice": job.nice,
        "retries": job.retries,
        "schedule": job.schedule_text(), "command": job.command_text(), "requires": list(job.requires),
        "defined_at": "%s:%s" % (job.source, job.line),
        "log": os.path.relpath(log_path, ctx.root), "log_bytes": log_size,
    }


def status(ctx):
    now = ctx.now()
    cfg = ctx.load_config()
    free = ctx.disk_free_mb()
    try:
        hb = os.path.getmtime(os.path.join(ctx.tick_dir, "_heartbeat"))
    except OSError:
        hb = None
    return {
        "schema": SCHEMA_VERSION, "generated_utc": iso_utc(now), "trading_dir": ctx.root,
        "python": "%d.%d.%d" % sys.version_info[:3],
        "running_as_root": ctx.geteuid() == 0, "allow_root": bool(ctx.allow_root),
        "blocked": ctx.blocked_reason(),
        "disk_free_mb": round(free, 1) if free is not None else None,
        "min_free_mb": float(ctx.settings["TICK_MIN_FREE_MB"]),
        "last_tick_utc": iso_utc(hb), "last_tick_age_s": round(now - hb, 1) if hb is not None else None,
        "scheduler_alive": hb is not None and 0 <= now - hb < HEARTBEAT_STALE_S,
        "config": {"ok": not cfg.errors, "errors": cfg.error_lines(), "warnings": cfg.warning_lines(),
                   "env_warnings": ["%s:%s: %s" % p for p in ctx.env_problems],
                   "using_last_good": cfg.using_last_good, "last_good_utc": iso_utc(cfg.last_good_epoch)},
        "jobs": [job_report(ctx, j, now) for j in cfg.jobs],
    }


def render_list(ctx, data=None):
    data = status(ctx) if data is None else data
    out = []
    cfgd = data["config"]
    if not cfgd["ok"]:
        out.append("CONFIG ERROR (%s):" % ("the scheduler keeps using the last good configuration of %s"
                                           % cfgd["last_good_utc"] if cfgd["using_last_good"]
                                           else "no jobs can run"))
        out.extend("  " + e for e in cfgd["errors"])
    for w in cfgd["warnings"] + cfgd["env_warnings"]:
        out.append("warning: " + w)
    if data["blocked"]:
        out.append("NOT STARTING JOBS: " + data["blocked"])
    if data["last_tick_utc"] is None:
        out.append("scheduler: no tick has run yet (install the cron line: deploy/install.sh --cron)")
    elif not data["scheduler_alive"]:
        out.append("scheduler: LAST TICK %s AGO (%s) - is the cron line installed? deploy/install.sh --status"
                   % (fmt_dur(data["last_tick_age_s"]), data["last_tick_utc"]))
    else:
        out.append("scheduler: alive, last tick %s ago; now %s; free disk %s MB"
                   % (fmt_dur(data["last_tick_age_s"]), data["generated_utc"], data["disk_free_mb"]))
    rows = [("JOB", "KIND", "STATE", "LAST START (UTC)", "EXIT", "DURATION", "NEXT DUE (UTC)", "PID")]
    for j in data["jobs"]:
        state = j["state"]
        if state == "active":
            flags = []
            if j["held"]:
                flags.append("HELD (--start %s)" % j["name"])
            if j["running"]:
                flags.append("running" + (" (manual)" if j["manual"] else ""))
            if j["failing"]:
                flags.append("FAILING x%d" % (j["restarts"] if j["kind"] == "daemon" else j["consecutive_failures"]))
            if flags:
                state += ", " + ", ".join(flags)
        else:
            state += ": " + j["reason"]
        last = (j["last_start_utc"] or "-").replace("T", " ")
        exit_text = "-" if j["last_exit"] is None else str(j["last_exit"])
        if j["last_reason"] not in (None, "ok", "failed"):
            exit_text += " (%s)" % j["last_reason"]
        if j["running"] and j["uptime_s"] is not None:
            dur = "up " + fmt_dur(j["uptime_s"])
        else:
            dur = fmt_dur(j["last_duration_s"])
        if j["state"] != "active" or j["held"] or (j["running"] and j["kind"] == "daemon"):
            due = "-"
        elif j["due_now"]:
            due = "now (next tick)"
        else:
            due = (j["next_due_utc"] or "-").replace("T", " ") + (" (retry)" if j.get("next_is_retry") else "")
        rows.append((j["name"], j["kind"], state, last, exit_text, dur, due, str(j["pid"] or "-")))
    widths = [max(len(r[i]) for r in rows) for i in range(len(rows[0]))]
    for r in rows:
        out.append("  ".join(c.ljust(w) for c, w in zip(r, widths)).rstrip())
    if not data["jobs"]:
        out.append("(no jobs)")
    return "\n".join(out)


# ----------------------------------------------------------------------------------------- commands

def cmd_check_config(ctx):
    cfg = ctx.load_config()
    problems = list(ctx.env_problems)
    for f, l, m in cfg.warnings + problems:
        print("warning: %s:%s: %s" % (f, l, m))
    if cfg.errors:
        for line in cfg.error_lines():
            print("ERROR: " + line)
        print("%d error(s). Nothing was changed. The scheduler keeps the last good configuration until this is fixed."
              % len(cfg.errors))
        return RC_CONFIG
    print("OK: %d job(s) in deploy/jobs.conf%s" % (len(cfg.jobs), ", %d line(s) applied from deploy/jobs.local.conf"
                                                   % cfg.n_local if cfg.n_local else ""))
    for j in cfg.jobs:
        state, reason = ctx.evaluate(j)
        extra = "" if j.kind == "daemon" else ", timeout %s" % fmt_dur(j.timeout)
        if j.retries:
            extra += ", %d retries %s apart" % (j.retries, fmt_dur(j.retry_after))
        print("  %-14s %s%s, nice %d  [%s%s]" % (j.name, j.schedule_text(), extra, j.nice, state,
                                                ": " + reason if reason else ""))
    return RC_OK


def cmd_check_imports(ctx):
    """Import the module (or parse the script) of every active job, with the job's own environment."""
    cfg = ctx.load_config()
    if cfg.errors:
        for line in cfg.error_lines():
            print("ERROR: " + line)
        return RC_CONFIG
    bad = 0
    for job in cfg.jobs:
        state, reason = ctx.evaluate(job)
        if state != "active":
            print("skip  %-14s %s: %s" % (job.name, state, reason))
            continue
        argv = ctx.resolve_argv(job)
        if "-m" in argv[1:-1]:
            target = argv[argv.index("-m", 1) + 1]
            probe = [argv[0], "-c", "import importlib, sys; importlib.import_module(sys.argv[1])", target]
        elif len(argv) > 1 and argv[1].endswith(".py"):
            target = argv[1]
            probe = [argv[0], "-c", "import ast, sys; ast.parse(open(sys.argv[1], 'rb').read(), sys.argv[1])", target]
        else:
            print("skip  %-14s not a python module or script" % job.name)
            continue
        try:
            r = subprocess.run(probe, cwd=ctx.root, env=ctx.job_env(job), stdin=subprocess.DEVNULL,
                               stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=180)
            ok, text = r.returncode == 0, r.stdout.decode("utf-8", "replace").strip()
        except (OSError, subprocess.TimeoutExpired) as e:
            ok, text = False, str(e)
        if ok:
            print("ok    %-14s %s" % (job.name, target))
        else:
            bad += 1
            lines = text.splitlines() or ["(no output)"]
            print("FAIL  %-14s %s: %s" % (job.name, target, lines[-1][:300]))
    if bad:
        print("%d job(s) cannot be imported. Missing packages? Run deploy/install.sh again." % bad)
    return 1 if bad else RC_OK


def _find_job(ctx, name):
    cfg = ctx.load_config()
    job = cfg.job(name)
    if job is None:
        print("tick: no job named %r. Known jobs: %s" % (name, ", ".join(j.name for j in cfg.jobs) or "(none)"))
        for line in cfg.error_lines():
            print("  config error: " + line)
    return job


def cmd_run(ctx, name):
    job = _find_job(ctx, name)
    if job is None:
        return RC_CONFIG
    if ctx.root_refused():
        print(ctx.root_help())
        return RC_REFUSED
    blocked = ctx.blocked_reason()
    if blocked:
        print("tick: not starting %s: %s" % (name, blocked))
        return RC_REFUSED
    state, reason = ctx.evaluate(job)
    if state == "dormant":
        print("tick: %s cannot run yet: %s" % (name, reason))
        return RC_CONFIG
    if state == "disabled":
        print("tick: note: %s is disabled for the scheduler (%s); running it once by hand" % (name, reason))
    console, ctx.console = ctx.console, True
    try:
        ctx.log("run %s (manual, foreground)" % name)
        rc = run_job(ctx, job, foreground=True)
    finally:
        ctx.console = console
    if rc == RC_BUSY:
        st = ctx.read_state(name)
        print("tick: %s is already running (pid %s); not starting a second copy" % (name, st.get("pid")))
    return rc


def stop_job(ctx, name, kind, hold, wait=True):
    """Stop a running job. Returns a human-readable result."""
    if hold and kind == "daemon":
        ctx.update_state(name, {"hold": True, "kind": kind})
    lock = ctx.lock_path(name)
    if not is_locked(lock):
        return "not running"
    st = ctx.read_state(name)
    if not _signal_runner(ctx, st):
        return "running, but its runner could not be identified (state file missing?); not touched"
    ctx.update_state(name, {"stop_logged": True})
    ctx.log("stop %s: requested by hand" % name)
    if not wait:
        return "stop signal sent"
    deadline = time.monotonic() + float(ctx.settings["TICK_KILL_GRACE_S"]) + 15.0
    while time.monotonic() < deadline:
        if not is_locked(lock):
            return "stopped"
        time.sleep(0.1)
    pid, pstart = st.get("pid"), st.get("pid_start")       # the runner is stuck: do its work for it
    if proc_alive(pid, pstart):
        try:
            os.killpg(int(pid), signal.SIGKILL)
        except OSError:
            pass
    _signal_runner(ctx, st, signal.SIGKILL)
    time.sleep(0.5)
    return "killed" if not is_locked(lock) else "STILL RUNNING (could not be stopped)"


def cmd_stop(ctx, names, everything=False, hold=True):
    cfg = ctx.load_config()
    targets = []
    if everything:
        seen = set()
        for j in cfg.jobs:
            targets.append((j.name, j.kind))
            seen.add(j.name)
        try:                                       # also jobs that were removed from jobs.conf but still run
            for f in sorted(os.listdir(ctx.tick_dir)):
                if f.endswith(".json") and not f.startswith("_") and f[:-5] not in seen:
                    if is_locked(ctx.lock_path(f[:-5])):
                        targets.append((f[:-5], ctx.read_state(f[:-5]).get("kind") or "periodic"))
        except OSError:
            pass
    else:
        for name in names:
            job = cfg.job(name)
            if job is None:
                st = ctx.read_state(name) if NAME_RE.match(name) else {}
                if not st:
                    print("tick: no job named %r" % name)
                    return RC_CONFIG
                targets.append((name, st.get("kind") or "periodic"))
            else:
                targets.append((job.name, job.kind))
    rc = RC_OK
    shown = 0
    for name, kind in targets:
        result = stop_job(ctx, name, kind, hold)
        if result.startswith("STILL"):
            rc = 1
        if everything and result == "not running" and not (kind == "daemon" and hold):
            continue                               # --stop-all: do not list what was not running anyway
        suffix = ""
        if kind == "daemon" and hold:
            suffix = "; held until: python3 deploy/tick.py --start %s" % name
        elif kind == "daemon" and result != "not running":
            suffix = " (not held: the next scheduler tick starts it again, if the crontab line is installed)"
        print("%-14s %s%s" % (name, result, suffix))
        shown += 1
    if everything and not shown:
        print("nothing was running")
    return rc


def cmd_start(ctx, names, everything=False):
    cfg = ctx.load_config()
    jobs = [j for j in cfg.jobs if j.kind == "daemon"] if everything else []
    for name in names:
        job = cfg.job(name)
        if job is None:
            print("tick: no job named %r" % name)
            return RC_CONFIG
        jobs.append(job)
    for job in jobs:
        if job.kind != "daemon":
            print("%-14s is periodic: nothing to release; run it once with --run %s" % (job.name, job.name))
            continue
        st = ctx.read_state(job.name)
        if st.get("hold") or st.get("restarts"):
            ctx.update_state(job.name, {"hold": False, "restarts": 0})
        state, reason = ctx.evaluate(job)
        print("%-14s released; %s" % (job.name, "the next tick starts it (within a minute)" if state == "active"
                                      else "but it is %s: %s" % (state, reason)))
    return RC_OK


def main(argv=None):
    ap = argparse.ArgumentParser(
        prog="tick.py", formatter_class=argparse.RawDescriptionHelpFormatter,
        description=__doc__.split("\n\n")[0] + "\n\nWithout options: one scheduler pass (the cron entry point).",
        epilog=__doc__[__doc__.index("Usage (from"):])
    g = ap.add_mutually_exclusive_group()
    g.add_argument("--list", action="store_true", help="show all jobs and their state")
    g.add_argument("--status-json", action="store_true", help="the same as JSON (for reports)")
    g.add_argument("--check-config", action="store_true", help="validate jobs.conf / jobs.local.conf / *.env")
    g.add_argument("--check-imports", action="store_true", help="import-check the module of every active job")
    g.add_argument("--run", metavar="JOB", help="run JOB now in the foreground")
    g.add_argument("--stop", metavar="JOB", nargs="+", help="stop JOB (a daemon stays stopped until --start)")
    g.add_argument("--stop-all", action="store_true", help="stop every running job; daemons stay stopped")
    g.add_argument("--start", metavar="JOB", nargs="+", help="release a stopped daemon")
    g.add_argument("--start-all", action="store_true", help="release all stopped daemons")
    g.add_argument("--restart", metavar="JOB", nargs="+", help="stop a daemon; the next tick starts it again")
    g.add_argument("--exec", dest="exec_job", metavar="JOB", help=argparse.SUPPRESS)   # internal: the runner
    ap.add_argument("--no-hold", action="store_true",
                    help="with --stop / --stop-all: do not keep daemons stopped (the next tick restarts them)")
    ap.add_argument("--slot", type=int, help=argparse.SUPPRESS)
    ap.add_argument("--skew", type=float, default=0.0, help=argparse.SUPPRESS)       # tests: fake clock
    ap.add_argument("--root", help="the trading/ directory (default: the parent of this file's directory)")
    a = ap.parse_args(argv)
    ctx = Ctx(root=a.root, skew=a.skew)

    if a.exec_job:
        return _main_exec(ctx, a)
    if a.check_config:
        return cmd_check_config(ctx)
    if a.check_imports:
        return cmd_check_imports(ctx)
    if a.list:
        print(render_list(ctx))
        return RC_OK
    if a.status_json:
        print(json.dumps(status(ctx), indent=1, sort_keys=True))
        return RC_OK
    try:
        os.umask(int(str(ctx.settings["TICK_UMASK"]), 8))
    except ValueError:
        pass
    if a.run:
        return cmd_run(ctx, a.run)
    ctx.console = True
    if a.stop or a.stop_all:
        return cmd_stop(ctx, a.stop or [], everything=a.stop_all, hold=not a.no_hold)
    if a.restart:
        return cmd_stop(ctx, a.restart, hold=False)
    if a.start or a.start_all:
        return cmd_start(ctx, a.start or [], everything=a.start_all)

    # the cron entry point: never fail, never print unless something is badly wrong
    ctx.console = False
    try:
        tick(ctx)
    except Exception:
        _cron_crash(ctx)
    return RC_OK


def _cron_crash(ctx):
    text = traceback.format_exc()
    try:
        gpath = os.path.join(ctx.tick_dir, "_tick.json")
        gstate = read_json(gpath, {})
        if not isinstance(gstate, dict):
            gstate = {}
        if _notice(ctx, gstate, "crash", "INTERNAL ERROR in tick (jobs may not be starting):\n" + text):
            write_json_atomic(gpath, gstate)
    except Exception:
        try:
            sys.stderr.write(text)
        except Exception:
            pass


def _main_exec(ctx, a):
    """The detached runner: `tick.py --exec JOB`. Started by a tick, never by hand."""
    try:
        os.umask(int(str(ctx.settings["TICK_UMASK"]), 8))
    except ValueError:
        pass
    try:
        cfg = ctx.load_config()
        job = cfg.job(a.exec_job)
        if job is None:
            ctx.log("error: runner started for unknown job %r" % a.exec_job)
            return RC_CONFIG
        if ctx.root_refused():
            ctx.log("error: runner for %s refused to run as root" % job.name)
            return RC_REFUSED
        return run_job(ctx, job, slot=a.slot)
    except Exception:
        ctx.log("INTERNAL ERROR in the runner of %s:\n%s" % (a.exec_job, traceback.format_exc()))
        return 1


if __name__ == "__main__":
    try:
        sys.exit(main())
    except BrokenPipeError:               # e.g. `tick.py --list | head`
        try:
            os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
        except OSError:
            pass
        sys.exit(0)
