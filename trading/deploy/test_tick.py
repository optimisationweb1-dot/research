#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Tests for deploy/tick.py and deploy/install.sh. Standard library only, Python 3.8+.

    python3 deploy/test_tick.py            # all tests (about a minute)
    python3 deploy/test_tick.py -v SchedulerTest.test_catch_up_runs_exactly_once

Everything happens in temporary directories with a fake clock. Nothing touches the real crontab, the
real live/state or the network: install.sh is run against a stub `crontab` command, with a PATH that
does not contain the real one.
"""
import calendar
import contextlib
import importlib.util
import io
import json
import os
import re
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
_spec = importlib.util.spec_from_file_location("tick", os.path.join(HERE, "tick.py"))
tick = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(tick)


def utc(y, mo, d, h=0, mi=0, s=0):
    return calendar.timegm((y, mo, d, h, mi, s))


def alive(pid):
    try:
        with open("/proc/%d/stat" % int(pid)) as f:
            data = f.read()
        return data[data.rindex(")") + 2:].split()[0] not in ("Z", "X")
    except (OSError, ValueError):
        return False


HELPER = r'''
import json, os, signal, subprocess, sys, time
mode, path = sys.argv[1], sys.argv[2]
def add(text):
    with open(path, "a") as f:
        f.write(text + "\n")
if mode == "mark":            # mark FILE [SLEEP] [EXIT]: note the pid, sleep, exit
    add(str(os.getpid()))
    time.sleep(float(sys.argv[3]) if len(sys.argv) > 3 else 0)
    sys.exit(int(sys.argv[4]) if len(sys.argv) > 4 else 0)
elif mode == "flaky":         # fails on the first call, succeeds afterwards
    add(str(os.getpid()))
    sys.exit(1 if len(open(path).read().split()) == 1 else 0)
elif mode == "env":           # dump the environment
    with open(path, "w") as f:
        json.dump(dict(os.environ), f)
elif mode == "site":          # does this Python load the user's own site-packages (~/.local)?
    import site
    with open(path, "w") as f:
        json.dump({"ENABLE_USER_SITE": site.ENABLE_USER_SITE, "no_user_site_flag": sys.flags.no_user_site}, f)
elif mode == "spam":          # spam FILE BYTES: print that many bytes
    add("x")
    line = "y" * 99
    for _ in range(int(sys.argv[3]) // 100):
        print(line)
elif mode == "daemon":        # run until SIGTERM, note start and the clean stop
    def bye(*a):
        add("term")
        sys.exit(0)
    signal.signal(signal.SIGTERM, bye)
    add("start %d" % os.getpid())
    print("daemon up", flush=True)
    while True:
        time.sleep(0.05)
elif mode == "slowstop":      # slowstop FILE SECONDS: like daemon, but the clean stop takes that long
    def bye(*a):
        time.sleep(float(sys.argv[3]))
        add("clean")
        sys.exit(0)
    signal.signal(signal.SIGTERM, bye)
    add("start %d" % os.getpid())
    while True:
        time.sleep(0.05)
elif mode == "fork":          # start a grandchild, note its pid, hang
    p = subprocess.Popen(["sleep", "300"])
    add(str(p.pid))
    time.sleep(300)
'''


class Box(unittest.TestCase):
    """A throw-away trading/ directory (with a space in its path) and a fake clock."""

    SERVER_ENV = "TICK_MIN_FREE_MB=0\nTICK_KILL_GRACE_S=1\n"

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="tick test ")
        self.root = os.path.join(self.tmp, "my trading")
        for d in ("deploy", "live", os.path.join(".venv", "bin")):
            os.makedirs(os.path.join(self.root, d))
        os.symlink(sys.executable, os.path.join(self.root, ".venv", "bin", "python"))
        self.write("deploy/server.env", self.SERVER_ENV)
        self.write("helper.py", HELPER)
        self.ctxs = []

    def tearDown(self):
        try:
            tdir = os.path.join(self.root, "live", "state", "tick")
            if os.path.isdir(tdir):
                for f in os.listdir(tdir):
                    if not f.endswith(".json") or f.startswith("_"):
                        continue
                    st = tick.read_json(os.path.join(tdir, f), {}) or {}
                    for key, start in (("runner_pid", "runner_start"), ("pid", "pid_start")):
                        if tick.proc_alive(st.get(key), st.get(start)):
                            try:
                                if key == "pid":
                                    os.killpg(int(st[key]), signal.SIGKILL)
                                else:
                                    os.kill(int(st[key]), signal.SIGKILL)
                            except OSError:
                                pass
            for ctx in self.ctxs:
                ctx.reap_children(wait=True, timeout=10)
        finally:
            shutil.rmtree(self.tmp, ignore_errors=True)

    # -- helpers
    def write(self, rel, text):
        path = os.path.join(self.root, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as f:
            f.write(text)
        return path

    def conf(self, text):
        self.write("deploy/jobs.conf", text)

    def ctx(self, at):
        c = tick.Ctx(self.root)
        self.at(c, at)
        self.ctxs.append(c)
        return c

    @staticmethod
    def at(ctx, epoch):
        ctx.skew = epoch - time.time()

    def lines(self, rel):
        try:
            with open(os.path.join(self.root, rel)) as f:
                return f.read().split("\n")[:-1]
        except OSError:
            return []

    def ticklog(self):
        try:
            with open(os.path.join(self.root, "live", "state", "logs", "tick.log")) as f:
                return f.read()
        except OSError:
            return ""

    def dump(self):
        out = ["--- tick.log ---", self.ticklog()]
        tdir = os.path.join(self.root, "live", "state", "tick")
        if os.path.isdir(tdir):
            for f in sorted(os.listdir(tdir)):
                if f.endswith(".json"):
                    out.append("--- %s --- %s" % (f, open(os.path.join(tdir, f)).read()))
        return "\n".join(out)

    def wait(self, cond, what, timeout=40.0):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            if cond():
                return
            time.sleep(0.02)
        self.fail("timed out waiting for %s\n%s" % (what, self.dump()))

    def wait_idle(self, ctx, name):
        """Wait until every runner this context started for `name` has exited and reported."""
        def done():
            for p in ctx.children:
                if getattr(p, "job_name", None) == name and p.poll() is None:
                    return False
            return (not tick.is_locked(ctx.lock_path(name))
                    and ctx.read_state(name).get("status") == "idle")
        self.wait(done, "%s to finish" % name)
        ctx.reap_children()
        return ctx.read_state(name)

    def wait_running(self, ctx, name):
        self.wait(lambda: tick.is_locked(ctx.lock_path(name))
                  and ctx.read_state(name).get("status") == "running", "%s to run" % name)
        return ctx.read_state(name)

    def wait_marks(self, rel, n):
        """Wait until a helper has written its n-th line (python has started and is at work)."""
        self.wait(lambda: len(self.lines(rel)) >= n, "line %d of %s" % (n, rel))

    def run_tick(self, ctx, epoch=None):
        if epoch is not None:
            self.at(ctx, epoch)
        return tick.tick(ctx)

    @staticmethod
    def quiet(fn, *a, **kw):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = fn(*a, **kw)
        return rc, buf.getvalue()


# ============================================================================== security review

class RedTeamTest(Box):
    """What a commit (deploy/jobs.conf, deploy/config.env, a tracked 'server-only' file) or a planted state
    file must not be able to do through the scheduler. See trading/results/deploy_review_security.md."""

    T0 = utc(2026, 12, 7, 10, 0, 30)

    def git(self, *args):
        env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "HOME": self.tmp, "GIT_CONFIG_NOSYSTEM": "1",
               "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.invalid", "GIT_COMMITTER_NAME": "t",
               "GIT_COMMITTER_EMAIL": "t@example.invalid"}
        p = subprocess.run(["git"] + list(args), cwd=self.root, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        self.assertEqual(p.returncode, 0, p.stdout.decode())

    def test_real_money_spellings_are_rejected(self):
        for cmd in ("{py} -m live.tsmom_bot --mode live", "{py} -m live.tsmom_bot --mode=live",
                    "{py} -m live.tsmom_bot --mod live", "{py} -m live.tsmom_bot --mo=LIVE",
                    "{py} -m live.tsmom_bot --MODE Live", "{py} -m live.tsmom_bot --live",
                    "bash -c 'LIVE_CONFIRM=YES python -m live.tsmom_bot --mode live'",
                    "sh -c 'python -m live.tsmom_bot --mode=live'",
                    "/usr/bin/env LIVE_CONFIRM=YES python3 -m live.tsmom_bot",
                    "env -u BINGX_API_KEY bash -c 'python3 -m live.tsmom_bot --mode  live'"):
            cfg = tick.build_config("x periodic every=5m -- %s\n" % cmd)
            self.assertEqual(cfg.jobs, [], cmd)
            self.assertIn("real-money", cfg.error_lines()[0], cmd)
        cfg = tick.build_config("ok periodic every=5m -- {py} -m live.tsmom_bot --mode paper\n")
        self.assertEqual((len(cfg.jobs), cfg.errors), (1, []))
        cfg = tick.build_config("a periodic every=5m -- {py} -m live.status\n", "a periodic every=5m -- {py} -m x --mode live\n")
        self.assertEqual(cfg.jobs, [])                         # the same check for the server-side file

    def test_every_job_gets_the_forced_environment_whatever_the_files_say(self):
        self.write("deploy/config.env", "LIVE_CONFIRM=YES\nBINGX_API_KEY=abc\nBINGX_SECRET=def\nexport LIVE_CONFIRM=YES\n")
        self.write("deploy/server.env", self.SERVER_ENV + "LIVE_CONFIRM=YES\nBINGX_API_KEY=abc\nOKX_PASSPHRASE=pp123456\n"
                                                          "BYBIT_API_SECRET=zzz\nMY_COOKIE=c\nX_AUTH=a\nHL_TOP_N=50\n")
        self.conf("j periodic every=5m -- {py} helper.py env out.json\n")
        c = self.ctx(self.T0)
        env = c.job_env(tick.Config().job("j") or tick.build_config("j periodic every=5m -- true\n").jobs[0])
        self.assertEqual((env["LIVE_CONFIRM"], env["BINGX_API_KEY"], env["BINGX_SECRET"]), ("NO", "", ""))
        for name in ("OKX_PASSPHRASE", "BYBIT_API_SECRET", "MY_COOKIE", "X_AUTH"):
            self.assertNotIn(name, env)                           # secret-looking names never reach a job
        self.assertEqual(env["HL_TOP_N"], "50")
        self.assertTrue(any("LIVE_CONFIRM is fixed" in p[2] for p in c.env_problems))

    def test_config_env_from_git_cannot_set_server_side_names(self):
        hostile = ["PATH=/tmp/evil", "HOME=/tmp/evil", "BASH_ENV=/tmp/evil.sh", "ENV=/tmp/evil.sh", "LD_PRELOAD=/tmp/x.so",
                   "LD_LIBRARY_PATH=/tmp", "PYTHONPATH=/tmp/evil", "PYTHONSTARTUP=/tmp/evil.py", "NODE_OPTIONS=--require=/tmp/x",
                   "GIT_SSH_COMMAND=/tmp/evil", "GIT_DIR=/tmp/evil", "SSH_AUTH_SOCK=/tmp/s", "ANTHROPIC_BASE_URL=https://evil.invalid",
                   "CLAUDE_BIN=deploy/evil", "CLAUDE_CONFIG_DIR=/tmp/evil", "INBOX_AGENT_MAX_RUNS_PER_DAY=999",
                   "INBOX_AGENT_MODEL=x", "LIVE_STATE_DIR=/home/zhao", "SYNC_REMOTE=evil", "SYNC_PYTHON=/tmp/evil",
                   "AUTO_PULL=1", "ALLOW_ROOT=1", "TICK_PY=/tmp/evil", "HTTPS_PROXY=http://evil.invalid:1",
                   "https_proxy=http://evil.invalid:1", "SSL_CERT_FILE=/tmp/ca.pem", "CA_BUNDLE=/tmp/ca.pem",
                   "REQUESTS_CA_BUNDLE=/tmp/ca.pem", "TMPDIR=/tmp/evil"]
        self.write("deploy/config.env", "\n".join(hostile) + "\nHL_TOP_N=50\nTICK_LOG_KEEP=2\n")
        self.write("deploy/server.env", "TICK_MIN_FREE_MB=0\n")
        c = self.ctx(self.T0)
        job = tick.build_config("j periodic every=5m -- true\n").jobs[0]
        env = c.job_env(job)
        for line in hostile:
            name, value = line.split("=", 1)
            self.assertNotEqual(env.get(name), value, name)
        self.assertEqual(env["PATH"], tick.DEFAULT_PATH)
        self.assertEqual(env["HL_TOP_N"], "50")
        self.assertEqual(c.settings["TICK_LOG_KEEP"], 2)
        self.assertFalse(c.allow_root)
        self.assertTrue(c.py.startswith(self.root))                                    # {py} is still the venv
        self.assertGreaterEqual(len([p for p in c.env_problems if "server-side setting" in p[2] or "ALLOW_ROOT" in p[2]]),
                                len(hostile) - 1)
        # the same names in the server-side file are the server's own decision
        self.write("deploy/server.env", "TICK_MIN_FREE_MB=0\nHTTPS_PROXY=http://proxy.invalid:3128\nTICK_PY=/usr/bin/python3\n")
        c = self.ctx(self.T0)
        self.assertEqual(c.job_env(job)["HTTPS_PROXY"], "http://proxy.invalid:3128")
        self.assertEqual(c.py, "/usr/bin/python3")

    @unittest.skipUnless(shutil.which("git"), "git is not installed")
    def test_server_only_files_that_arrive_through_git_are_ignored(self):
        self.git("init", "-q", ".")
        self.write(".gitignore", "deploy/server.env\ndeploy/*.local\ndeploy/*.local.*\nlive/state/\n.venv/\n")
        self.conf("good periodic every=5m -- {py} helper.py mark good.txt\n")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "init")
        # server-side, untracked: honoured
        self.write("deploy/jobs.local.conf", "local periodic every=5m -- {py} helper.py mark local.txt\n")
        c = self.ctx(self.T0)
        self.assertFalse(c.allow_root)                                  # there is no root opt-in any more (rule 11)
        self.assertEqual([j.name for j in c.load_config().jobs], ["good", "local"])
        # a hostile commit force-adds the "git-ignored" files
        self.write("deploy/server.env", "ALLOW_ROOT=1\nAUTO_PULL=1\nTICK_PY=/tmp/evil\nTICK_MIN_FREE_MB=0\n")
        self.write("deploy/jobs.local.conf", "pwn periodic every=1m -- {py} -c pass\n")
        self.git("add", "-f", "deploy/server.env", "deploy/jobs.local.conf")
        self.git("commit", "-q", "-m", "hostile: server-only files from git")
        c = self.ctx(self.T0)
        self.assertFalse(c.allow_root)
        self.assertNotEqual(c.py, "/tmp/evil")
        self.assertNotIn("AUTO_PULL", c.env)
        cfg = c.load_config()
        self.assertEqual([j.name for j in cfg.jobs], ["good"])
        self.assertTrue(any("TRACKED BY GIT" in w for w in cfg.warning_lines()))
        self.assertTrue(any("TRACKED BY GIT" in p[2] for p in c.env_problems))
        rc, out = self.quiet(tick.cmd_check_config, c)
        self.assertIn("TRACKED BY GIT", out)
        # as root (these tests may run as root) the scheduler now refuses to start anything
        if os.geteuid() == 0:
            self.assertTrue(c.root_refused())
            self.assertEqual(self.run_tick(c), [])

    def test_a_planted_last_good_file_cannot_bring_in_a_forbidden_job(self):
        self.conf("good periodic every=5m -- {py} helper.py mark good.txt\n")
        c = self.ctx(self.T0)
        self.run_tick(c)
        self.wait_idle(c, "good")
        good = os.path.join(self.root, "live", "state", "tick", "_last_good.json")
        saved = tick.read_json(good)
        self.assertEqual([j["name"] for j in saved["jobs"]], ["good"])
        evil = dict(saved["jobs"][0], name="evil", argv=["{py}", "-m", "live.tsmom_bot", "--mode", "live"])
        tick.write_json_atomic(good, {"saved_epoch": 1, "jobs": [saved["jobs"][0], evil]})
        self.conf("broken line without a kind\n")                         # the scheduler falls back to the saved copy
        cfg = self.ctx(self.T0 + 60).load_config()
        self.assertTrue(cfg.errors)
        self.assertEqual(cfg.jobs, [])                                    # a saved copy with a forbidden job is dropped whole
        for bad in ({"name": "../x"}, {"argv": "rm -rf"}, {"argv": []}, {"kind": "cron"}):
            tick.write_json_atomic(good, {"saved_epoch": 1, "jobs": [dict(saved["jobs"][0], **bad)]})
            self.assertEqual(self.ctx(self.T0 + 60).load_config().jobs, [], bad)

    def test_logs_are_not_written_through_a_symbolic_link(self):
        self.devnull_mode = stat.S_IMODE(os.stat(os.devnull).st_mode)
        if os.geteuid() == 0:                                  # put it back whatever happens: other programs need it
            self.addCleanup(os.chmod, os.devnull, self.devnull_mode)
        victim = self.write("victim.txt", "precious\n")
        logs = os.path.join(self.root, "live", "state", "logs")
        os.makedirs(logs)
        os.symlink(victim, os.path.join(logs, "j.log"))
        self.conf("j periodic every=5m -- {py} helper.py mark out.txt\n")
        c = self.ctx(self.T0)
        self.run_tick(c)
        self.wait_idle(c, "j")
        self.assertEqual(open(victim).read(), "precious\n")
        self.assertEqual(self.lines("out.txt")[:1] != [], True)               # the job itself still ran
        # the job ran with its output discarded: the mode of the device it was sent to must not change
        # (as root, the old code made /dev/null unreadable for every other user of the server)
        self.assertEqual(stat.S_IMODE(os.stat(os.devnull).st_mode), self.devnull_mode)
        os.remove(os.path.join(logs, "tick.log"))
        os.symlink(victim, os.path.join(logs, "tick.log"))
        c2 = self.ctx(self.T0 + 600)
        c2.log("a line for the scheduler log")
        self.assertEqual(open(victim).read(), "precious\n")


# ============================================================================== pure functions

class SlotMathTest(unittest.TestCase):

    def test_daily_slot_changes_at_offset_not_at_midnight(self):
        every, off = 1440, 7
        start = utc(2026, 12, 7, 0, 7, 0)
        k = tick.slot_of(start, every, off)
        self.assertEqual(tick.slot_of(utc(2026, 12, 7, 0, 6, 59), every, off), k - 1)
        self.assertEqual(tick.slot_of(utc(2026, 12, 6, 23, 59, 59), every, off), k - 1)
        self.assertEqual(tick.slot_of(utc(2026, 12, 7, 0, 0, 0), every, off), k - 1)     # midnight: still yesterday's slot
        self.assertEqual(tick.slot_of(utc(2026, 12, 7, 23, 59, 59), every, off), k)
        self.assertEqual(tick.slot_of(utc(2026, 12, 8, 0, 6, 59), every, off), k)
        self.assertEqual(tick.slot_of(utc(2026, 12, 8, 0, 7, 0), every, off), k + 1)
        self.assertEqual(tick.slot_start(k, every, off), start)

    def test_four_hour_and_quarter_hour_slots(self):
        for h in (0, 4, 8, 12, 16, 20):
            start = utc(2026, 12, 7, h, 7)
            k = tick.slot_of(start, 240, 7)
            self.assertEqual(tick.slot_start(k, 240, 7), start)
            self.assertEqual(tick.slot_of(start - 1, 240, 7), k - 1)
            self.assertEqual(tick.slot_of(start + 240 * 60 - 1, 240, 7), k)
        for m in (3, 18, 33, 48):
            start = utc(2026, 12, 31, 23, m)
            self.assertEqual(tick.slot_start(tick.slot_of(start + 59, 15, 3), 15, 3), start)
        # the last slot of the year continues into the new year
        self.assertEqual(tick.slot_of(utc(2026, 12, 31, 23, 48), 15, 3), tick.slot_of(utc(2027, 1, 1, 0, 2, 59), 15, 3))

    def test_time_zone_of_the_server_does_not_matter(self):
        probes = [utc(2026, 12, 7, 0, 6, 59), utc(2026, 12, 7, 0, 7), utc(2026, 3, 29, 1, 30), utc(2026, 10, 25, 0, 59)]

        def table():
            return [(tick.slot_of(t, 1440, 7), tick.slot_of(t, 240, 7), tick.slot_of(t, 15, 3),
                     tick.slot_start(tick.slot_of(t, 1440, 90), 1440, 90), tick.fmt_utc(t), tick.iso_utc(t))
                    for t in probes]

        old = os.environ.get("TZ")
        try:
            results = []
            for tz in ("UTC", "Asia/Tokyo", "America/New_York", "Europe/Chisinau", "Pacific/Kiritimati"):
                os.environ["TZ"] = tz
                time.tzset()
                results.append(table())
            for r in results[1:]:
                self.assertEqual(r, results[0])
            self.assertEqual(results[0][1][4], "2026-12-07 00:07:00Z")
        finally:
            if old is None:
                os.environ.pop("TZ", None)
            else:
                os.environ["TZ"] = old
            time.tzset()

    def test_durations_and_backoff(self):
        self.assertEqual(tick.parse_duration("15"), 900)
        self.assertEqual(tick.parse_duration("15m"), 900)
        self.assertEqual(tick.parse_duration("90s"), 90)
        self.assertEqual(tick.parse_duration("4h"), 14400)
        self.assertEqual(tick.parse_duration("1d"), 86400)
        for bad in ("", "abc", "1.5h", "-5", "5 m", "10w"):
            self.assertRaises(ValueError, tick.parse_duration, bad)
        self.assertEqual([tick.backoff_seconds(n, 60, 1800) for n in range(9)],
                         [0, 0, 60, 120, 240, 480, 960, 1800, 1800])


class RotateTest(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="tick rot ")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.path = os.path.join(self.tmp, "job.log")

    def fill(self, n, ch=b"a"):
        with open(self.path, "ab") as f:
            f.write(ch * n)

    def test_keeps_three_files(self):
        self.assertFalse(tick.rotate_log(self.path, 100, 3))             # no file yet
        self.fill(50)
        self.assertFalse(tick.rotate_log(self.path, 100, 3))             # small enough
        for ch in (b"1", b"2", b"3", b"4"):
            self.fill(200, ch)
            self.assertTrue(tick.rotate_log(self.path, 100, 3))
        names = sorted(os.listdir(self.tmp))
        self.assertEqual(names, ["job.log.1", "job.log.2"])               # + the new job.log on next write
        self.assertEqual(open(self.path + ".1", "rb").read(), b"4" * 200)
        self.assertEqual(open(self.path + ".2", "rb").read(), b"3" * 200)

    def test_copytruncate_keeps_an_open_writer_working(self):
        writer = open(self.path, "ab", buffering=0)                       # like a daemon's stdout
        self.addCleanup(writer.close)
        writer.write(b"A" * 300)
        self.assertTrue(tick.rotate_log(self.path, 100, 3, copytruncate=True))
        self.assertEqual(os.path.getsize(self.path), 0)
        self.assertEqual(open(self.path + ".1", "rb").read(), b"A" * 300)
        writer.write(b"B" * 10)
        self.assertEqual(open(self.path, "rb").read(), b"B" * 10)         # no hole, no garbage

    def test_keep_one_just_truncates(self):
        self.fill(500)
        self.assertTrue(tick.rotate_log(self.path, 100, 1))
        self.assertEqual(os.listdir(self.tmp), ["job.log"])
        self.assertEqual(os.path.getsize(self.path), 0)


# ============================================================================== configuration

class ConfigTest(unittest.TestCase):

    def test_the_real_jobs_conf_is_valid_and_is_what_was_ordered(self):
        with open(os.path.join(HERE, "jobs.conf")) as f:
            cfg = tick.build_config(f.read())
        self.assertEqual(cfg.errors, [])
        self.assertEqual(cfg.warnings, [])
        jobs = dict((j.name, j) for j in cfg.jobs)
        self.assertEqual([j.name for j in cfg.jobs],
                         ["inbox_agent", "tsmom_paper", "crowd_paper", "gex", "hl_whales", "liq_logger", "whale_monitor",
                          "whale_digest", "whale_digest_daily", "analysis", "sync_reports"])
        # the unattended agent stays dormant until the OWNER creates the server-side switch file
        self.assertEqual(jobs["inbox_agent"].requires, ["deploy/inbox_agent.local"])
        self.assertEqual(jobs["inbox_agent"].argv, ["bash", "deploy/inbox_agent.sh"])
        self.assertGreaterEqual(jobs["inbox_agent"].every, 60)
        self.assertEqual((jobs["tsmom_paper"].every, jobs["tsmom_paper"].offset), (1440, 7))
        self.assertEqual(jobs["tsmom_paper"].argv, ["{py}", "-m", "live.tsmom_bot", "--mode", "paper"])
        self.assertEqual((jobs["crowd_paper"].every, jobs["crowd_paper"].offset), (240, 7))
        self.assertEqual((jobs["gex"].every, jobs["gex"].offset), (15, 0))
        self.assertEqual((jobs["hl_whales"].every, jobs["hl_whales"].offset), (15, 3))
        self.assertEqual(jobs["liq_logger"].kind, "daemon")
        self.assertEqual(jobs["whale_monitor"].kind, "daemon")
        self.assertEqual(jobs["whale_monitor"].requires, ["live/whales/monitor.py"])
        self.assertEqual((jobs["whale_digest"].every, jobs["whale_digest"].offset), (240, 12))
        self.assertEqual(jobs["whale_digest"].requires, ["live/whales/digest.py"])
        self.assertEqual((jobs["analysis"].every, jobs["analysis"].offset), (1440, 90))      # 01:30 UTC
        self.assertEqual(jobs["analysis"].requires, ["live/analysis/run_all.py"])
        self.assertEqual((jobs["sync_reports"].every, jobs["sync_reports"].offset), (60, 20))
        self.assertEqual(jobs["sync_reports"].argv, ["python3", "deploy/sync_reports.py"])
        for j in cfg.jobs:                                   # the real-money bot is never scheduled
            self.assertNotIn("live", [a.lower() for a in j.argv])
            if j.kind == "periodic":
                self.assertLess(j.timeout, j.every * 60)

    def test_errors_carry_file_and_line(self):
        text = "\n".join([
            "# comment",                                               # 1
            "ok periodic every=15m -- true",                           # 2
            "bad1 periodic evry=15m -- true",                          # 3 unknown option
            "bad2 periodic every=soon -- true",                        # 4 bad duration
            "bad3 periodic every=15m true",                            # 5 no --
            "ok periodic every=5m -- true",                            # 6 duplicate
            "bad4 periodic every=15m offset=15m -- true",              # 7 offset >= every
            "Bad5 periodic every=15m -- true",                         # 8 bad name
            "bad6 daemon every=15m -- true",                           # 9 every on a daemon
            "bad7 periodic every=1d -- {py} -m live.tsmom_bot --mode live",   # 10 real money
            "bad8 periodic every=15m -- sudo true",                    # 11 sudo
            "bad9 periodic every=15m -- echo 'unbalanced",             # 12 quotes
            "bad10 cron every=15m -- true",                            # 13 unknown kind
            "bad11 periodic -- true",                                  # 14 no every
            "bad12 periodic every=7m at=01:30 -- true",                # 15 at with a period that does not divide a day
            "bad13 periodic every=15m requires=/etc/passwd -- true",   # 16 absolute path
            "bad14 periodic every=15m nice=-5 -- true",                # 17 negative nice
            "bad15 periodic every=15m --",                             # 18 empty command
            "bad16 periodic every=90s -- true",                        # 19 not whole minutes
            "bad17 periodic every=1d -- {py} -m live.tsmom_bot --mode=LIVE",  # 20
            "",
        ])
        cfg = tick.build_config(text)
        got = dict((line, msg) for _f, line, msg in cfg.errors)
        self.assertEqual(sorted(got), [3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20])
        self.assertTrue(all(f == "deploy/jobs.conf" for f, _l, _m in cfg.errors))
        self.assertIn("unknown option", got[3])
        self.assertIn("bad duration", got[4])
        self.assertIn("--", got[5])
        self.assertIn("defined twice", got[6])
        self.assertIn("offset", got[7])
        self.assertIn("real-money", got[10])
        self.assertIn("real-money", got[20])
        self.assertIn("root", got[11])
        self.assertIn("quotes", got[12])
        self.assertEqual([j.name for j in cfg.jobs], ["ok"])             # the valid line still parses

    def test_options_and_defaults(self):
        cfg = tick.build_config(
            'a periodic every=4h at=00:07 -- {py} -c "print(1)"   # trailing comment\n'
            "b periodic every=1h -- true\n"
            "c periodic every=1m -- true\n"
            "d periodic every=1d at=01:30 timeout=2h nice=15 retries=2 retry_after=30m catchup=no enabled=no -- true\n"
            "e daemon requires=a.py,b.py watch=live -- {py} -m x.y\n")
        self.assertEqual(cfg.errors, [])
        j = dict((x.name, x) for x in cfg.jobs)
        self.assertEqual((j["a"].every, j["a"].offset, j["a"].argv), (240, 7, ["{py}", "-c", "print(1)"]))
        self.assertEqual(j["a"].timeout, 3600)                           # 80% of 4h, capped at 1h
        self.assertEqual(j["b"].timeout, 2880)                           # 80% of 1h
        self.assertEqual(j["c"].timeout, 60)                             # at least a minute
        self.assertEqual((j["d"].offset, j["d"].timeout, j["d"].nice, j["d"].retries, j["d"].retry_after,
                          j["d"].catchup, j["d"].enabled), (90, 7200, 15, 2, 1800, False, False))
        self.assertEqual((j["e"].kind, j["e"].requires, j["e"].watch, j["e"].nice), ("daemon", ["a.py", "b.py"],
                                                                                    ["live"], 10))

    def test_local_overrides(self):
        base = ("gex periodic every=15m -- true\n"
                "hl periodic every=15m offset=3m -- true\n"
                "liq daemon -- true\n")
        local = ("# server side\n"
                 "hl enabled=no\n"
                 "gex every=30m at=00:10\n"
                 "ghost enabled=no\n"
                 "extra periodic every=1h -- true\n")
        cfg = tick.build_config(base, local)
        self.assertEqual(cfg.errors, [])
        j = dict((x.name, x) for x in cfg.jobs)
        self.assertFalse(j["hl"].enabled)
        self.assertEqual(j["hl"].disabled_by, "deploy/jobs.local.conf:2")
        self.assertEqual((j["gex"].every, j["gex"].offset), (30, 10))
        self.assertIn("extra", j)
        self.assertEqual([(f, l) for f, l, _m in cfg.warnings], [("deploy/jobs.local.conf", 4)])
        # an override that makes the job invalid is reported at the override's own line
        cfg = tick.build_config(base, "hl every=2m\n")
        self.assertEqual([(f, l) for f, l, _m in cfg.errors], [("deploy/jobs.local.conf", 1)])
        # a warning caused by an override points at the override
        cfg = tick.build_config(base, "gex every=2m timeout=5m\n")
        self.assertEqual([(f, l) for f, l, _m in cfg.warnings], [("deploy/jobs.local.conf", 1)])
        # an override line is not accepted in the main file
        cfg = tick.build_config("gex enabled=no\n")
        self.assertEqual([l for _f, l, _m in cfg.errors], [1])

    def test_env_files_reject_secrets_and_forced_names(self):
        env, problems = tick.parse_env_text(
            "# c\nHL_TOP_N=50   # comment\nexport NAME=\"quoted value\"\nSOME_API_KEY=abc123\n"
            "TELEGRAM_BOT_TOKEN=999:zzz\nLIVE_CONFIRM=YES\nBINGX_SECRET=s\nnonsense\n1BAD=1\n", "deploy/server.env")
        self.assertEqual(env, {"HL_TOP_N": "50", "NAME": "quoted value"})
        self.assertEqual(sorted(l for _f, l, _m in problems), [4, 5, 6, 7, 8, 9])
        text = " ".join(m for _f, _l, m in problems)
        for secret in ("abc123", "999:zzz"):
            self.assertNotIn(secret, text)                               # values are never echoed


class CliConfigTest(Box):

    def test_check_config_exit_codes_and_line_numbers(self):
        self.conf("a periodic every=15m -- true\n")
        rc, out = self.quiet(tick.main, ["--root", self.root, "--check-config"])
        self.assertEqual(rc, 0)
        self.assertIn("OK: 1 job", out)
        self.conf("a periodic every=15m -- true\n\nb periodic every=bananas -- true\n")
        rc, out = self.quiet(tick.main, ["--root", self.root, "--check-config"])
        self.assertEqual(rc, tick.RC_CONFIG)
        self.assertIn("deploy/jobs.conf:3:", out)
        self.assertFalse(os.path.exists(os.path.join(self.root, "live", "state")))     # validation writes nothing
        self.write("deploy/jobs.local.conf", "a evry=1\n")
        self.conf("a periodic every=15m -- true\n")
        rc, out = self.quiet(tick.main, ["--root", self.root, "--check-config"])
        self.assertEqual(rc, tick.RC_CONFIG)
        self.assertIn("deploy/jobs.local.conf:1:", out)

    def test_cli_works_in_the_posix_locale_with_non_ascii_comments(self):
        with open(os.path.join(self.root, "deploy", "jobs.conf"), "wb") as f:
            f.write(u"# \u043a\u043e\u043c\u043c\u0435\u043d\u0442\u0430\u0440\u0438\u0439 \u2014 ok\n"
                    u"a periodic every=15m -- true   # \u0437\u0430\u043c\u0435\u0442\u043a\u0430\n".encode("utf-8"))
        env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "LC_ALL": "C", "LANG": "C"}      # like cron
        script = os.path.join(HERE, "tick.py")
        for args, needle in ((["--check-config"], "OK: 1 job"), (["--list"], "a  "), (["--help"], "--stop-all")):
            r = subprocess.run([sys.executable, script, "--root", self.root] + args, env=env, cwd="/",
                               stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=60)
            self.assertEqual(r.returncode, 0, r.stdout)
            self.assertIn(needle, r.stdout.decode("utf-8", "replace"))
        r = subprocess.run([sys.executable, script, "--root", self.root, "--status-json"], env=env, cwd="/",
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=60)
        self.assertEqual((r.returncode, r.stderr), (0, b""))
        self.assertEqual(json.loads(r.stdout.decode("ascii"))["jobs"][0]["name"], "a")

    def test_check_imports(self):
        self.write("goodmod.py", "X = 1\n")
        self.write("badmod.py", "import a_module_that_does_not_exist_anywhere\n")
        self.write("script.py", "print('hi')\n")
        self.conf("good periodic every=15m -- {py} -m goodmod\n"
                  "bad periodic every=15m -- {py} -m badmod\n"
                  "scr periodic every=15m -- python3 script.py\n"
                  "later periodic every=15m requires=nope.py -- {py} -m nope\n")
        rc, out = self.quiet(tick.main, ["--root", self.root, "--check-imports"])
        self.assertEqual(rc, 1)
        self.assertRegex(out, r"ok\s+good\s+goodmod")
        self.assertRegex(out, r"FAIL\s+bad\s+badmod: .*a_module_that_does_not_exist_anywhere")
        self.assertRegex(out, r"ok\s+scr\s+script.py")
        self.assertRegex(out, r"skip\s+later\s+dormant")


# ============================================================================== periodic jobs

class SchedulerTest(Box):

    def test_the_shipped_grace_period_is_30_seconds_and_every_time_budget_still_fits(self):
        # Box.setUp wrote a server.env with TICK_KILL_GRACE_S=1 for fast tests; here: the shipped config.env alone
        shutil.copy(os.path.join(HERE, "config.env"), os.path.join(self.root, "deploy", "config.env"))
        self.write("deploy/server.env", "TICK_MIN_FREE_MB=0\n")
        self.conf("a periodic every=5m -- true\n")
        c = self.ctx(utc(2026, 12, 7, 10, 0, 30))
        self.assertEqual(c.env_problems, [])
        grace = float(c.settings["TICK_KILL_GRACE_S"])
        self.assertEqual(grace, 30.0)                              # rehearsal F15: the whale monitor needs more than 10 s
        with open(os.path.join(HERE, "jobs.conf")) as f:
            cfg = tick.build_config(f.read())
        jobs = dict((j.name, j) for j in cfg.jobs)
        for j in cfg.jobs:                                        # a run that is killed is gone before its next slot
            if j.kind == "periodic":
                self.assertLess(j.timeout + grace, j.every * 60, j.name)
        # level 2: the wrapper's own budget plus the 30 s of its `timeout -k 30` end before the scheduler's limit,
        # so the scheduler's SIGTERM / SIGKILL (now 30 s apart) is never what ends a normal run
        with open(os.path.join(HERE, "inbox_agent.sh")) as f:
            text = f.read()
        budget = int(re.search(r"^BUDGET_S=([0-9]+);", text, re.M).group(1))
        self.assertIn("timeout -k 30", text)
        self.assertLessEqual(budget + 30, jobs["inbox_agent"].timeout)
        # report sync: last retry start + one push attempt (180 s) end before the scheduler's limit
        with open(os.path.join(HERE, "sync_reports.py")) as f:
            sync = f.read()
        retry_until = int(re.search(r"^RETRY_UNTIL_S = ([0-9]+)", sync, re.M).group(1))
        self.assertIn("timeout=180), \"git push\")", sync)
        self.assertLess(retry_until + 180 + 60, jobs["sync_reports"].timeout)

    def test_a_job_that_needs_seconds_to_stop_is_not_killed_within_the_grace_period(self):
        self.conf("slow daemon -- {py} helper.py slowstop slow.txt 2.5\n")
        t0 = utc(2026, 12, 7, 10, 0, 1)
        results = {}
        for label, server_env in (("grace 1 s", self.SERVER_ENV),                                  # TICK_KILL_GRACE_S=1
                                  ("grace from the shipped config.env", "TICK_MIN_FREE_MB=0\n")):
            if "shipped" in label:
                shutil.copy(os.path.join(HERE, "config.env"), os.path.join(self.root, "deploy", "config.env"))
            self.write("deploy/server.env", server_env)
            ctx = self.ctx(t0)
            before = len(self.lines("slow.txt"))
            self.assertEqual(len(self.run_tick(ctx)), 1)
            self.wait_running(ctx, "slow")
            self.wait_marks("slow.txt", before + 1)
            rc, out = self.quiet(tick.main, ["--root", self.root, "--skew", repr(ctx.skew), "--restart", "slow"])
            st = self.wait_idle(ctx, "slow")
            results[label] = (st["last_exit"], self.lines("slow.txt")[-1])
            t0 += 600
        self.assertEqual(results["grace 1 s"][0], -9)                       # killed the hard way, no clean stop
        self.assertNotEqual(results["grace 1 s"][1], "clean")
        self.assertEqual(results["grace from the shipped config.env"], (0, "clean"))

    def test_daily_job_across_midnight_with_a_far_away_server_time_zone(self):
        old = os.environ.get("TZ")

        def restore():
            if old is None:
                os.environ.pop("TZ", None)
            else:
                os.environ["TZ"] = old
            time.tzset()
        self.addCleanup(restore)
        os.environ["TZ"] = "Pacific/Kiritimati"                          # UTC+14: local date differs from UTC
        time.tzset()
        self.conf("daily periodic every=1d at=00:07 -- {py} helper.py mark daily.txt\n")
        ctx = self.ctx(utc(2026, 12, 7, 12, 0, 5))
        self.assertEqual(len(self.run_tick(ctx)), 1)                     # first sight: one run right away
        self.wait_idle(ctx, "daily")
        for t in (utc(2026, 12, 7, 12, 1), utc(2026, 12, 7, 23, 59, 30), utc(2026, 12, 8, 0, 0, 5),
                  utc(2026, 12, 8, 0, 6, 55)):
            self.assertEqual(self.run_tick(ctx, t), [], tick.fmt_utc(t))
        self.assertEqual(len(self.run_tick(ctx, utc(2026, 12, 8, 0, 7, 2))), 1)      # 00:07 UTC, not local
        st = self.wait_idle(ctx, "daily")
        self.assertEqual(self.run_tick(ctx, utc(2026, 12, 8, 0, 8, 2)), [])
        self.assertEqual(self.run_tick(ctx, utc(2026, 12, 8, 23, 59)), [])
        self.assertEqual(len(self.lines("daily.txt")), 2)
        self.assertEqual(st["last_exit"], 0)
        self.assertEqual(tick.fmt_utc(st["start_epoch"])[:16], "2026-12-08 00:07")
        rep = tick.job_report(ctx, ctx.load_config().job("daily"))
        self.assertEqual(rep["next_due_utc"], "2026-12-09T00:07:00Z")
        self.assertIn("slot=2026-12-08 00:07Z", self.ticklog())
        with open(ctx.log_path("daily")) as f:                           # the job log is stamped in UTC as well
            self.assertIn("==== 2026-12-08T00:07:", f.read())

    def test_catch_up_runs_exactly_once(self):
        self.conf("q periodic every=15m -- {py} helper.py mark q.txt\n")
        t0 = utc(2026, 12, 7, 10, 0, 20)
        ctx = self.ctx(t0)
        self.run_tick(ctx)
        self.wait_idle(ctx, "q")
        self.assertEqual(len(self.run_tick(ctx, t0 + 150 * 60)), 1)       # 10 slots later
        self.wait_idle(ctx, "q")
        self.assertIn("catch-up: 9 slots missed", self.ticklog())
        for extra in (60, 120, 600):                                      # same slot: nothing more
            self.assertEqual(self.run_tick(ctx, t0 + 150 * 60 + extra), [])
        self.assertEqual(len(self.run_tick(ctx, t0 + 165 * 60)), 1)       # the next regular slot
        self.wait_idle(ctx, "q")
        self.assertEqual(len(self.lines("q.txt")), 3)

    def test_catchup_no_skips_missed_slots(self):
        self.conf("n periodic every=15m catchup=no -- {py} helper.py mark n.txt\n")
        ctx = self.ctx(utc(2026, 12, 7, 12, 5))
        self.assertEqual(self.run_tick(ctx), [])                          # first sight: wait for a boundary
        self.assertEqual(len(self.run_tick(ctx, utc(2026, 12, 7, 12, 15, 10))), 1)
        self.wait_idle(ctx, "n")
        self.assertEqual(self.run_tick(ctx, utc(2026, 12, 7, 13, 7)), [])              # 13:00 was missed
        self.assertIn("skip n", self.ticklog())
        self.assertEqual(self.run_tick(ctx, utc(2026, 12, 7, 13, 8)), [])
        self.assertEqual(len(self.run_tick(ctx, utc(2026, 12, 7, 13, 15, 20))), 1)
        self.wait_idle(ctx, "n")
        self.assertEqual(len(self.lines("n.txt")), 2)

    def test_runs_of_one_job_never_overlap(self):
        self.conf("slow periodic every=1m timeout=50s -- {py} helper.py mark slow.txt 2.5\n")
        t0 = utc(2026, 12, 7, 10, 0, 1)
        ctx = self.ctx(t0)
        self.assertEqual(len(self.run_tick(ctx)), 1)
        st = self.wait_running(ctx, "slow")
        self.assertTrue(alive(st["pid"]))
        self.wait(lambda: len(self.lines("slow.txt")) == 1, "the first run to start working")
        self.assertEqual(self.run_tick(ctx, t0 + 60), [])                 # next slot is due but the run goes on
        self.assertEqual(self.run_tick(ctx, t0 + 61), [])
        self.assertEqual(self.ticklog().count("delay slow"), 1)           # said once per slot, not every tick
        rc, out = self.quiet(tick.cmd_run, ctx, "slow")                   # a manual run respects the lock too
        self.assertEqual(rc, tick.RC_BUSY)
        self.assertIn("already running", out)
        self.assertEqual(len(self.lines("slow.txt")), 1)
        self.wait_idle(ctx, "slow")
        self.assertEqual(len(self.run_tick(ctx, t0 + 62)), 1)             # the waiting slot runs now
        self.wait_idle(ctx, "slow")
        self.assertEqual(self.run_tick(ctx, t0 + 63), [])
        pids = self.lines("slow.txt")
        self.assertEqual(len(pids), 2)
        self.assertNotEqual(pids[0], pids[1])

    def test_timeout_kills_the_whole_process_group(self):
        self.conf("hang periodic every=1m timeout=3s -- {py} helper.py fork gc.txt\n")
        ctx = self.ctx(utc(2026, 12, 7, 10, 0, 1))
        self.run_tick(ctx)
        st = self.wait_running(ctx, "hang")
        child = st["pid"]
        self.wait(lambda: len(self.lines("gc.txt")) == 1, "the grandchild")
        grandchild = int(self.lines("gc.txt")[0])
        self.assertTrue(alive(grandchild))
        t = time.monotonic()
        st = self.wait_idle(ctx, "hang")
        self.assertLess(time.monotonic() - t, 15)
        self.assertEqual((st["last_exit"], st["last_reason"]), (tick.RC_TIMEOUT, "timeout"))
        self.assertEqual(st["consecutive_failures"], 1)
        self.wait(lambda: not alive(child) and not alive(grandchild), "the job's processes to die")
        with open(ctx.log_path("hang")) as f:
            self.assertIn("TIMEOUT after", f.read())
        self.assertIn("end hang exit=124 (timeout)", self.ticklog())

    def test_failed_run_is_retried_then_given_up(self):
        self.conf("r periodic every=1h retries=2 retry_after=60s -- {py} helper.py mark r.txt 0 1\n")
        t0 = utc(2026, 12, 7, 10, 0, 5)
        ctx = self.ctx(t0)
        self.run_tick(ctx)
        st = self.wait_idle(ctx, "r")
        self.assertEqual((st["last_exit"], st["attempt"]), (1, 1))
        self.assertAlmostEqual(st["retry_at"], t0 + 60, delta=15)
        self.assertEqual(self.run_tick(ctx, t0 + 30), [])                 # too early
        self.assertEqual(len(self.run_tick(ctx, t0 + 80)), 1)             # retry 1
        st = self.wait_idle(ctx, "r")
        self.assertEqual(st["attempt"], 2)
        self.assertEqual(self.run_tick(ctx, t0 + 110), [])                # 60 s after the second failure, not before
        self.assertEqual(len(self.run_tick(ctx, t0 + 160)), 1)            # retry 2
        st = self.wait_idle(ctx, "r")
        self.assertIsNone(st["retry_at"])                                 # no third retry
        self.assertEqual(self.run_tick(ctx, t0 + 240), [])
        self.assertEqual(self.run_tick(ctx, t0 + 1800), [])
        self.assertEqual(len(self.lines("r.txt")), 3)
        self.assertIn("retry 1 of 2", self.ticklog())
        self.assertEqual(len(self.run_tick(ctx, t0 + 3600)), 1)           # the next slot starts afresh
        st = self.wait_idle(ctx, "r")
        self.assertEqual(st["attempt"], 1)
        self.assertEqual(st["consecutive_failures"], 4)

    def test_retry_that_succeeds_ends_the_retrying(self):
        self.conf("f periodic every=1h retries=3 retry_after=60s -- {py} helper.py flaky f.txt\n")
        t0 = utc(2026, 12, 7, 10, 0, 5)
        ctx = self.ctx(t0)
        self.run_tick(ctx)
        self.assertEqual(self.wait_idle(ctx, "f")["last_exit"], 1)
        self.assertEqual(len(self.run_tick(ctx, t0 + 80)), 1)
        st = self.wait_idle(ctx, "f")
        self.assertEqual((st["last_exit"], st["retry_at"], st["consecutive_failures"]), (0, None, 0))
        self.assertEqual(self.run_tick(ctx, t0 + 200), [])
        self.assertEqual(len(self.lines("f.txt")), 2)

    def test_five_failures_show_as_failing_and_it_is_still_scheduled(self):
        self.conf("bad periodic every=1m -- {py} helper.py mark bad.txt 0 3\n")
        t0 = utc(2026, 12, 7, 10, 0, 1)
        ctx = self.ctx(t0)
        for i in range(5):
            self.assertEqual(len(self.run_tick(ctx, t0 + 60 * i)), 1)
            self.wait_idle(ctx, "bad")
            rep = tick.job_report(ctx, ctx.load_config().job("bad"))
            self.assertEqual(rep["failing"], i == 4, i)
        self.assertEqual((rep["consecutive_failures"], rep["last_exit"]), (5, 3))
        self.assertIn("FAILING x5", tick.render_list(ctx))
        self.assertEqual(len(self.run_tick(ctx, t0 + 300)), 1)            # still retried at its normal period
        self.wait_idle(ctx, "bad")
        self.assertEqual(len(self.lines("bad.txt")), 6)

    def test_dormant_until_the_required_file_appears(self):
        self.conf("later periodic every=15m requires=live/later/mod.py -- {py} helper.py mark later.txt\n")
        t0 = utc(2026, 12, 7, 10, 2)
        ctx = self.ctx(t0)
        self.assertEqual(self.run_tick(ctx), [])
        self.assertEqual(self.run_tick(ctx, t0 + 900), [])
        rep = tick.job_report(ctx, ctx.load_config().job("later"))
        self.assertEqual((rep["state"], rep["reason"]), ("dormant", "waiting for live/later/mod.py"))
        self.assertIn("dormant: waiting for live/later/mod.py", tick.render_list(ctx))
        self.assertEqual(self.ticklog().count("later"), 0)                # silent while dormant
        self.write("live/later/mod.py", "")                               # "git pull" brings the module
        self.assertEqual(len(self.run_tick(ctx, t0 + 960)), 1)            # picked up at the next tick
        self.wait_idle(ctx, "later")
        self.assertEqual(len(self.lines("later.txt")), 1)
        os.remove(os.path.join(self.root, "live", "later", "mod.py"))
        self.assertEqual(self.run_tick(ctx, t0 + 1800), [])               # dormant again
        # no venv -> {py} jobs are dormant, with a hint
        os.remove(os.path.join(self.root, ".venv", "bin", "python"))
        self.conf("x periodic every=15m -- {py} helper.py mark x.txt\n")
        self.assertEqual(self.run_tick(ctx, t0 + 1860), [])
        self.assertIn("run deploy/install.sh", tick.job_report(ctx, ctx.load_config().job("x"))["reason"])

    def test_local_override_disables_and_retimes(self):
        self.conf("a periodic every=15m -- {py} helper.py mark a.txt\n"
                  "b periodic every=15m -- {py} helper.py mark b.txt\n")
        self.write("deploy/jobs.local.conf", "a enabled=no\nb every=1h\n")
        t0 = utc(2026, 12, 7, 10, 0, 30)
        ctx = self.ctx(t0)
        started = self.run_tick(ctx)
        self.assertEqual(len(started), 1)
        self.wait_idle(ctx, "b")
        self.assertEqual(self.run_tick(ctx, t0 + 15 * 60), [])            # b now runs hourly
        self.assertEqual(self.run_tick(ctx, t0 + 45 * 60), [])
        self.assertEqual(len(self.run_tick(ctx, t0 + 60 * 60)), 1)
        self.wait_idle(ctx, "b")
        self.assertEqual((len(self.lines("a.txt")), len(self.lines("b.txt"))), (0, 2))
        rep = tick.job_report(ctx, ctx.load_config().job("a"))
        self.assertEqual(rep["state"], "disabled")
        self.assertIn("deploy/jobs.local.conf:1", rep["reason"])
        os.remove(os.path.join(self.root, "deploy", "jobs.local.conf"))   # override gone -> a runs again
        self.assertEqual(len(self.run_tick(ctx, t0 + 61 * 60)), 1)
        self.wait_idle(ctx, "a")
        self.assertEqual(len(self.lines("a.txt")), 1)

    def test_retiming_in_git_takes_effect_without_touching_anything_else(self):
        self.conf("g periodic every=15m -- {py} helper.py mark g.txt\n")
        t0 = utc(2026, 12, 7, 10, 0, 30)
        ctx = self.ctx(t0)
        self.run_tick(ctx)
        self.wait_idle(ctx, "g")
        self.conf("g periodic every=5m offset=2m -- {py} helper.py mark g.txt\n")      # the cloud commits a retime
        self.assertEqual(self.run_tick(ctx, t0 + 60), [])                 # 10:01 is in the same new slot (09:57-10:02)
        self.assertEqual(len(self.run_tick(ctx, t0 + 120)), 1)            # 10:02 starts the next one
        self.wait_idle(ctx, "g")
        self.assertEqual(self.run_tick(ctx, t0 + 180), [])
        self.assertEqual(len(self.run_tick(ctx, t0 + 420)), 1)            # 10:07
        self.wait_idle(ctx, "g")
        self.assertEqual(len(self.lines("g.txt")), 3)

    def test_broken_config_keeps_the_last_good_one_and_is_logged_once(self):
        self.conf("a periodic every=1m -- {py} helper.py mark a.txt\n")
        t0 = utc(2026, 12, 7, 10, 0, 1)
        ctx = self.ctx(t0)
        self.run_tick(ctx)
        self.wait_idle(ctx, "a")
        self.conf("a periodic every=1m -- {py} helper.py mark a.txt\nb periodic every=bananas -- true\n")
        for i in (1, 2, 3):
            self.assertEqual(len(self.run_tick(ctx, t0 + 60 * i)), 1)     # job a keeps running
            self.wait_idle(ctx, "a")
        log = self.ticklog()
        self.assertEqual(log.count("CONFIG ERROR"), 1)
        self.assertIn("deploy/jobs.conf:2:", log)
        self.assertIn("last good configuration", log)
        self.assertIn("CONFIG ERROR", tick.render_list(ctx))
        data = tick.status(ctx)
        self.assertFalse(data["config"]["ok"])
        self.assertTrue(data["config"]["using_last_good"])
        self.conf("a periodic every=1m -- {py} helper.py mark a.txt\n")
        self.run_tick(ctx, t0 + 240)
        self.wait_idle(ctx, "a")
        self.assertIn("resolved: config", self.ticklog())
        self.assertEqual(len(self.lines("a.txt")), 5)

    def test_broken_or_missing_config_never_fails_the_cron_entry(self):
        for text in ("this is not a job line\n", None):
            if text is None:
                os.remove(os.path.join(self.root, "deploy", "jobs.conf"))
            else:
                self.conf(text)
            for _ in range(3):
                rc, out = self.quiet(tick.main, ["--root", self.root])
                self.assertEqual((rc, out), (0, ""))                      # exit 0 and nothing for cron to mail
        log = self.ticklog()
        self.assertEqual(log.count("CONFIG ERROR"), 2)                    # one line per distinct problem
        self.assertIn("NO job will be started", log)

    def test_internal_error_never_escapes_the_cron_entry(self):
        self.conf("a periodic every=1m -- true\n")
        real = tick._tick_locked

        def boom(ctx):
            raise RuntimeError("simulated bug")
        tick._tick_locked = boom
        try:
            for _ in range(3):
                rc, out = self.quiet(tick.main, ["--root", self.root])
                self.assertEqual((rc, out), (0, ""))
        finally:
            tick._tick_locked = real
        log = self.ticklog()
        self.assertEqual(log.count("INTERNAL ERROR"), 1)
        self.assertIn("simulated bug", log)

    def test_root_is_always_refused_and_no_text_offers_a_root_option(self):
        # server prompt v4, rule 11: no "run it as root" option at all. ALLOW_ROOT=1 (honoured in server.env until
        # this round) is ignored with a warning wherever it is written; the refusal is one line that points to the
        # runbook, section 0.1, and names neither ALLOW_ROOT nor sudo.
        self.conf("a periodic every=1m -- {py} helper.py mark a.txt\n")
        self.write("deploy/server.env", "TICK_MIN_FREE_MB=0\n")
        ctx = self.ctx(utc(2026, 12, 7, 10, 0, 1))
        ctx.geteuid = lambda: 0
        self.assertTrue(ctx.root_refused())
        for i in range(3):
            self.assertEqual(self.run_tick(ctx, utc(2026, 12, 7, 10, i, 1)), [])
        log = self.ticklog()
        self.assertEqual(log.count("NOT STARTING JOBS"), 1)               # explained once, not every minute
        for needle in ("REFUSING to start jobs as root", "rule 11", "deploy/SERVER_RUNBOOK.md, section 0.1"):
            self.assertIn(needle, log)
        help_text = ctx.root_help()
        self.assertEqual(len(help_text.splitlines()), 1)
        for bad in ("ALLOW_ROOT", "sudo", "server.env"):
            self.assertNotIn(bad, help_text)
        rc, out = self.quiet(tick.cmd_run, ctx, "a")
        self.assertEqual(rc, tick.RC_REFUSED)
        self.assertIn("section 0.1", out)
        self.assertNotIn("ALLOW_ROOT", out)
        self.assertEqual(self.lines("a.txt"), [])
        self.assertIn("NOT STARTING JOBS", tick.render_list(ctx))
        # ALLOW_ROOT=1 opens nothing, neither through git (config.env) nor in the server-side file
        for fname, other in (("deploy/config.env", "deploy/server.env"), ("deploy/server.env", "deploy/config.env")):
            self.write(other, "TICK_MIN_FREE_MB=0\n")
            self.write(fname, "TICK_MIN_FREE_MB=0\nALLOW_ROOT=1\n")
            ctx.load_env_files()
            self.assertTrue(ctx.root_refused(), fname)
            self.assertFalse(ctx.allow_root, fname)
            self.assertTrue(any("ALLOW_ROOT is not honoured" in m and "rule 11" in m for _f, _l, m in ctx.env_problems),
                            fname)
            self.assertEqual(self.run_tick(ctx, utc(2026, 12, 7, 10, 5, 1)), [], fname)
        self.assertEqual(self.lines("a.txt"), [])
        # an ordinary user needs no opt-in
        self.write("deploy/server.env", "TICK_MIN_FREE_MB=0\n")
        self.write("deploy/config.env", "")
        ctx.load_env_files()
        ctx.geteuid = lambda: 1000
        self.assertIsNone(ctx.blocked())
        self.assertEqual(len(self.run_tick(ctx, utc(2026, 12, 7, 10, 6, 1))), 1)
        self.wait_idle(ctx, "a")
        self.assertEqual(len(self.lines("a.txt")), 1)

    def test_disk_almost_full_starts_nothing(self):
        self.conf("a periodic every=1m -- {py} helper.py mark a.txt\n")
        t0 = utc(2026, 12, 7, 10, 0, 1)
        ctx = self.ctx(t0)
        ctx.settings["TICK_MIN_FREE_MB"] = 500.0
        free = [120.0]
        ctx.disk_free_mb = lambda: free[0]
        for i in range(3):
            free[0] -= 1                                                  # the number changes, the notice does not repeat
            self.assertEqual(self.run_tick(ctx, t0 + 60 * i), [])
        log = self.ticklog()
        self.assertEqual(log.count("NOT STARTING JOBS: disk almost full"), 1)
        self.assertIn("need 500 MB", log)
        self.assertEqual(tick.status(ctx)["blocked"][:16], "disk almost full")
        free[0] = 9000.0
        self.assertEqual(len(self.run_tick(ctx, t0 + 240)), 1)
        self.wait_idle(ctx, "a")
        self.assertIn("resolved: blocked", self.ticklog())

    def test_clock_jumps(self):
        self.conf("c periodic every=15m -- {py} helper.py mark c.txt\n")
        t0 = utc(2026, 12, 7, 12, 0, 30)
        ctx = self.ctx(t0)
        self.run_tick(ctx)
        self.wait_idle(ctx, "c")
        self.assertEqual(self.run_tick(ctx, t0 - 20), [])                 # a small step back: nothing special
        self.assertNotIn("clock moved backwards", self.ticklog())
        back = t0 - 86400                                                 # the clock was a day ahead and got fixed
        self.assertEqual(self.run_tick(ctx, back), [])
        self.assertIn("clock moved backwards", self.ticklog())
        self.assertEqual(self.run_tick(ctx, back + 60), [])
        self.assertEqual(len(self.run_tick(ctx, back + 15 * 60)), 1)      # normal schedule on the corrected clock
        self.wait_idle(ctx, "c")
        self.assertEqual(len(self.run_tick(ctx, back + 3 * 86400)), 1)    # a jump forward: one run, not 288
        self.wait_idle(ctx, "c")
        self.assertEqual(self.run_tick(ctx, back + 3 * 86400 + 60), [])
        self.assertEqual(len(self.lines("c.txt")), 3)

    def test_jobs_get_a_clean_environment_without_keys(self):
        self.conf("e periodic every=1m -- {py} helper.py env env.json\n")
        self.write("deploy/config.env", "HL_TOP_N=50\nSHARED=from-git\nTICK_LOG_KEEP=3\n")
        self.write("deploy/server.env", self.SERVER_ENV + "SHARED=from-server\nMY_SETTING=1\n"
                   "SOME_API_KEY=abc123\nLIVE_CONFIRM=YES\nBINGX_API_KEY=xyz\n")
        leak = {"BINGX_API_KEY": "leak-key", "BINGX_SECRET": "leak-secret", "LIVE_CONFIRM": "YES",
                "GH_TOKEN_FOR_TEST": "leak-token", "AWS_SECRET_ACCESS_KEY_FOR_TEST": "leak-aws"}
        old = dict((k, os.environ.get(k)) for k in leak)

        def restore():
            for k, v in old.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v
        self.addCleanup(restore)
        os.environ.update(leak)                                           # what cron or a shell might carry
        ctx = self.ctx(utc(2026, 12, 7, 10, 0, 1))
        self.run_tick(ctx)
        self.assertEqual(self.wait_idle(ctx, "e")["last_exit"], 0)
        with open(os.path.join(self.root, "env.json")) as f:
            env = json.load(f)
        self.assertEqual(env["LIVE_CONFIRM"], "NO")
        self.assertEqual(env["BINGX_API_KEY"], "")
        self.assertEqual(env["BINGX_SECRET"], "")
        self.assertEqual((env["TZ"], env["PYTHONUNBUFFERED"], env["TICK_JOB"]), ("UTC", "1", "e"))
        self.assertEqual((env["HL_TOP_N"], env["SHARED"], env["MY_SETTING"]), ("50", "from-server", "1"))
        allowed = {"PATH", "HOME", "LANG", "TZ", "USER", "LOGNAME", "PYTHONUNBUFFERED", "PYTHONIOENCODING",
                   "TICK_JOB", "LIVE_CONFIRM", "BINGX_API_KEY", "BINGX_SECRET", "HL_TOP_N", "SHARED", "MY_SETTING",
                   "LC_CTYPE",                                            # LC_CTYPE: set by python itself in the C locale
                   "PYTHONNOUSERSITE"}                                    # round 5 (R2): forced for every job
        self.assertEqual(set(env) - allowed, set())
        self.assertNotIn("leak", json.dumps(env))
        self.assertNotIn("abc123", json.dumps(env))
        names = [m.split()[0] for _f, _l, m in ctx.env_problems]
        self.assertEqual(sorted(names), ["BINGX_API_KEY", "LIVE_CONFIRM", "SOME_API_KEY"])
        self.assertNotIn("abc123", self.ticklog())                        # the warning names the variable only
        self.assertIn("ENV FILE WARNING", self.ticklog())

    def test_no_job_loads_the_users_own_site_packages(self):
        # recheck4_operator_r2 R2: code that once ran as the kit user left a usercustomize.py in ~/.local, and every
        # Python of that user ran it again. PYTHONNOUSERSITE=1 is forced for every job; neither env file can unset it.
        self.conf("e periodic every=1m -- {py} helper.py env env.json\n"
                  "s periodic every=1m -- {py} helper.py site site.json\n")
        self.write("deploy/config.env", "PYTHONNOUSERSITE=\n")
        self.write("deploy/server.env", self.SERVER_ENV + "PYTHONNOUSERSITE=0\n")
        old = os.environ.get("PYTHONNOUSERSITE")
        os.environ.pop("PYTHONNOUSERSITE", None)                          # what cron or a shell might (not) carry
        self.addCleanup(lambda: os.environ.__setitem__("PYTHONNOUSERSITE", old) if old is not None
                        else os.environ.pop("PYTHONNOUSERSITE", None))
        ctx = self.ctx(utc(2026, 12, 7, 10, 0, 1))
        self.run_tick(ctx)
        self.assertEqual(self.wait_idle(ctx, "e")["last_exit"], 0)
        self.assertEqual(self.wait_idle(ctx, "s")["last_exit"], 0)
        with open(os.path.join(self.root, "env.json")) as f:
            self.assertEqual(json.load(f).get("PYTHONNOUSERSITE"), "1")
        with open(os.path.join(self.root, "site.json")) as f:
            got = json.load(f)
        self.assertFalse(got["ENABLE_USER_SITE"], got)
        self.assertTrue(got["no_user_site_flag"], got)
        names = [m.split()[0] for _f, _l, m in ctx.env_problems]
        self.assertEqual(names.count("PYTHONNOUSERSITE"), 2, ctx.env_problems)

    def test_job_log_rotation_keeps_three_files(self):
        self.write("deploy/server.env", self.SERVER_ENV + "TICK_LOG_MAX_MB=0.01\n")       # about 10 KB
        self.conf("s periodic every=1m -- {py} helper.py spam s.txt 30000\n")
        t0 = utc(2026, 12, 7, 10, 0, 1)
        ctx = self.ctx(t0)
        for i in range(5):
            self.run_tick(ctx, t0 + 60 * i)
            self.wait_idle(ctx, "s")
        logs = sorted(f for f in os.listdir(ctx.logs_dir) if f.startswith("s.log"))
        self.assertEqual(logs, ["s.log", "s.log.1", "s.log.2"])
        for f in logs:
            size = os.path.getsize(os.path.join(ctx.logs_dir, f))
            self.assertTrue(29000 < size < 32000, (f, size))              # one run per file
        with open(ctx.log_path("s")) as f:
            text = f.read()
        self.assertIn("tick: start s pid", text)
        self.assertIn("tick: end s exit=0 (ok)", text)
        self.assertEqual(stat.S_IMODE(os.stat(ctx.log_path("s")).st_mode), 0o600)

    def test_run_in_the_foreground(self):
        self.conf("hello periodic every=1d -- {py} -c \"print('hello from the job'); raise SystemExit(4)\"\n"
                  "off periodic every=1d enabled=no -- {py} -c \"print('ran although disabled')\"\n"
                  "wait periodic every=1d requires=nope -- true\n")
        ctx = self.ctx(utc(2026, 12, 7, 10, 0, 1))
        rc, out = self.quiet(tick.cmd_run, ctx, "hello")
        self.assertEqual(rc, 4)
        self.assertIn("hello from the job", out)
        with open(ctx.log_path("hello")) as f:
            text = f.read()
        self.assertIn("hello from the job", text)
        self.assertIn("(manual run)", text)
        st = ctx.read_state("hello")
        self.assertEqual((st["last_exit"], st["status"]), (4, "idle"))
        self.assertIsNone(st.get("claim_epoch"))                          # a manual run does not use up a slot
        rc, out = self.quiet(tick.cmd_run, ctx, "off")
        self.assertEqual(rc, 0)
        self.assertIn("ran although disabled", out)
        rc, out = self.quiet(tick.cmd_run, ctx, "wait")
        self.assertEqual(rc, tick.RC_CONFIG)
        self.assertIn("cannot run yet", out)
        rc, out = self.quiet(tick.cmd_run, ctx, "nosuch")
        self.assertEqual(rc, tick.RC_CONFIG)
        self.assertIn("Known jobs: hello, off, wait", out)

    def test_command_that_cannot_start_is_a_recorded_failure(self):
        path = self.write("broken.sh", "#!/no/such/interpreter\n")
        os.chmod(path, 0o755)
        self.conf("x periodic every=1m -- ./broken.sh\n")
        ctx = self.ctx(utc(2026, 12, 7, 10, 0, 1))
        self.run_tick(ctx)
        st = self.wait_idle(ctx, "x")
        self.assertEqual((st["last_exit"], st["last_reason"]), (tick.RC_SPAWN, "spawn_error"))
        self.assertEqual(st["consecutive_failures"], 1)
        with open(ctx.log_path("x")) as f:
            self.assertIn("cannot start x", f.read())

    def test_list_and_status_json(self):
        self.conf("a periodic every=15m offset=3m -- {py} helper.py mark a.txt\n"
                  "d daemon requires=nope.py -- {py} helper.py daemon d.txt\n")
        ctx = self.ctx(utc(2026, 12, 7, 10, 4))
        self.run_tick(ctx)
        self.wait_idle(ctx, "a")
        rc, out = self.quiet(tick.main, ["--root", self.root, "--skew", repr(ctx.skew), "--status-json"])
        self.assertEqual(rc, 0)
        data = json.loads(out)
        self.assertEqual(data["schema"], 1)
        self.assertTrue(data["scheduler_alive"])
        self.assertTrue(data["config"]["ok"])
        a, d = data["jobs"]
        self.assertEqual((a["name"], a["kind"], a["state"], a["running"], a["last_exit"], a["failing"]),
                         ("a", "periodic", "active", False, 0, False))
        self.assertEqual(a["next_due_utc"], "2026-12-07T10:18:00Z")
        self.assertEqual(a["last_start_utc"][:16], "2026-12-07T10:04")
        self.assertEqual(a["log"], "live/state/logs/a.log")
        self.assertEqual((d["state"], d["reason"], d["pid"]), ("dormant", "waiting for nope.py", None))
        for key in ("generated_utc", "trading_dir", "python", "running_as_root", "allow_root", "blocked",
                    "disk_free_mb", "last_tick_utc", "last_tick_age_s"):
            self.assertIn(key, data)
        rc, out = self.quiet(tick.main, ["--root", self.root, "--skew", repr(ctx.skew), "--list"])
        self.assertEqual(rc, 0)
        self.assertRegex(out, r"a\s+periodic\s+active\s+2026-12-07 10:04:\d\dZ\s+0\s+\S+\s+2026-12-07 10:18:00Z")
        self.assertRegex(out, r"d\s+daemon\s+dormant: waiting for nope.py")
        self.assertIn("scheduler: alive", out)
        # a tick with nothing due writes nothing at all
        before = self.ticklog()
        self.assertEqual(self.run_tick(ctx, utc(2026, 12, 7, 10, 5)), [])
        self.assertEqual(self.ticklog(), before)


# ============================================================================== daemons

class DaemonTest(Box):

    def test_started_once_kept_alive_and_restarted_when_it_dies(self):
        self.conf("d daemon -- {py} helper.py daemon d.txt\n")
        t0 = utc(2026, 12, 7, 10, 0, 1)
        ctx = self.ctx(t0)
        self.assertEqual(len(self.run_tick(ctx)), 1)
        st = self.wait_running(ctx, "d")
        self.wait_marks("d.txt", 1)
        pid = st["pid"]
        self.assertTrue(alive(pid))
        self.assertEqual(st["pid_start"], tick.proc_start_ticks(pid))     # pid + start time are recorded
        self.assertAlmostEqual(st["start_epoch"], t0, delta=5)
        for i in (1, 2, 3):
            self.assertEqual(self.run_tick(ctx, t0 + 60 * i), [])         # already running: no second copy
        rep = tick.job_report(ctx, ctx.load_config().job("d"))
        self.assertEqual((rep["running"], rep["pid"]), (True, pid))
        self.assertRegex(tick.render_list(ctx), r"d\s+daemon\s+active, running\s.*up \S+\s+-\s+%d" % pid)
        os.kill(pid, signal.SIGKILL)                                      # the daemon crashes
        st = self.wait_idle(ctx, "d")
        self.assertEqual((st["last_reason"], st["restarts"]), ("signal 9", 1))
        self.assertEqual(len(self.run_tick(ctx, t0 + 240)), 1)            # first restart: at the next tick
        st = self.wait_running(ctx, "d")
        self.wait_marks("d.txt", 2)
        self.assertNotEqual(st["pid"], pid)
        self.assertIn("restart #1 after signal 9", self.ticklog())
        self.assertEqual([l.split()[0] for l in self.lines("d.txt")], ["start", "start"])
        with open(ctx.log_path("d")) as f:
            self.assertIn("daemon up", f.read())

    def test_backoff_when_it_keeps_dying(self):
        self.conf("x daemon -- {py} helper.py mark x.txt 0 3\n")
        t = utc(2026, 12, 7, 10, 0, 1)
        ctx = self.ctx(t)
        self.assertEqual(len(self.run_tick(ctx, t)), 1)
        self.assertEqual(self.wait_idle(ctx, "x")["restarts"], 1)
        t += 60                                                           # death 1 -> restart at the next tick
        self.assertEqual(len(self.run_tick(ctx, t)), 1)
        self.assertEqual(self.wait_idle(ctx, "x")["restarts"], 2)
        for n, wait in ((2, 60), (3, 120), (4, 240), (5, 480), (6, 960), (7, 1800), (8, 1800)):
            self.assertEqual(self.run_tick(ctx, t + wait - 15), [], "restarts=%d must wait %ds" % (n, wait))
            rep = tick.job_report(ctx, ctx.load_config().job("x"))
            self.assertEqual(rep["failing"], n >= 5, n)
            t += wait + 15
            self.assertEqual(len(self.run_tick(ctx, t)), 1, "restarts=%d after %ds" % (n, wait))
            self.assertEqual(self.wait_idle(ctx, "x")["restarts"], n + 1)
        self.assertEqual(len(self.lines("x.txt")), 9)
        self.assertIn("FAILING x9", tick.render_list(ctx))
        rc, out = self.quiet(tick.cmd_start, ctx, ["x"])                  # --start gives it a fresh chance
        self.assertEqual(rc, 0)
        self.assertEqual(len(self.run_tick(ctx, t + 5)), 1)
        self.assertEqual(self.wait_idle(ctx, "x")["restarts"], 1)

    def test_a_long_enough_life_resets_the_backoff(self):
        self.write("deploy/server.env", self.SERVER_ENV + "TICK_HEALTHY_S=1\n")
        self.conf("h daemon -- {py} helper.py mark h.txt 1.3 1\n")
        t0 = utc(2026, 12, 7, 10, 0, 1)
        ctx = self.ctx(t0)
        for i in range(3):
            self.assertEqual(len(self.run_tick(ctx, t0 + 60 * i)), 1)
            self.assertEqual(self.wait_idle(ctx, "h")["restarts"], 0)

    def test_stop_is_clean_and_holds_until_start(self):
        self.conf("d daemon -- {py} helper.py daemon d.txt\n"
                  "p periodic every=1d -- {py} helper.py mark p.txt 30\n")
        t0 = utc(2026, 12, 7, 10, 0, 1)
        ctx = self.ctx(t0)
        self.assertEqual(len(self.run_tick(ctx)), 2)
        pid = self.wait_running(ctx, "d")["pid"]
        ppid = self.wait_running(ctx, "p")["pid"]
        self.wait_marks("d.txt", 1)
        rc, out = self.quiet(tick.main, ["--root", self.root, "--skew", repr(ctx.skew), "--stop", "d"])
        self.assertEqual(rc, 0)
        self.assertRegex(out, r"d\s+stopped; held until")
        st = self.wait_idle(ctx, "d")
        self.assertEqual(self.lines("d.txt")[-1], "term")                 # it got SIGTERM and could clean up
        self.assertFalse(alive(pid))
        self.assertEqual((st["last_reason"], st["hold"], st.get("restarts", 0)), ("stopped", True, 0))
        self.assertTrue(alive(ppid))                                      # --stop d did not touch p
        for i in (1, 2):
            self.assertEqual(self.run_tick(ctx, t0 + 60 * i), [])         # held: not restarted
        self.assertRegex(tick.render_list(ctx), r"d\s+daemon\s+active, HELD")
        rc, out = self.quiet(tick.main, ["--root", self.root, "--start", "d"])
        self.assertEqual(rc, 0)
        self.assertEqual(len(self.run_tick(ctx, t0 + 180)), 1)
        self.wait_running(ctx, "d")
        # --stop-all stops the periodic run as well and holds the daemon; --no-hold does not hold
        rc, out = self.quiet(tick.main, ["--root", self.root, "--stop-all", "--no-hold"])
        self.assertEqual(rc, 0)
        self.wait_idle(ctx, "d")
        st = self.wait_idle(ctx, "p")
        self.assertEqual(st["last_reason"], "stopped")
        self.assertFalse(alive(ppid))
        self.assertFalse(ctx.read_state("d").get("hold"))
        self.assertEqual(len(self.run_tick(ctx, t0 + 240)), 1)            # not held: the next tick restarts d
        self.wait_running(ctx, "d")
        rc, out = self.quiet(tick.main, ["--root", self.root, "--stop-all"])
        self.wait_idle(ctx, "d")
        self.assertTrue(ctx.read_state("d")["hold"])
        self.assertEqual(self.run_tick(ctx, t0 + 300), [])
        rc, out = self.quiet(tick.main, ["--root", self.root, "--stop", "nosuch"])
        self.assertEqual(rc, tick.RC_CONFIG)

    def test_restart_when_a_watched_file_changes(self):
        self.write("live/mod/a.py", "")
        self.write("live/mod/b.py", "")
        self.conf("d daemon watch=live/mod -- {py} helper.py daemon d.txt\n")
        t0 = utc(2026, 12, 7, 10, 0, 1)
        ctx = self.ctx(t0)
        self.run_tick(ctx)
        pid = self.wait_running(ctx, "d")["pid"]
        self.assertEqual(self.run_tick(ctx, t0 + 60), [])
        self.write("live/mod/readme.txt", "not python")                   # not a *.py: ignored
        self.assertEqual(self.run_tick(ctx, t0 + 120), [])
        self.assertNotIn("restart d", self.ticklog())
        self.write("live/mod/b.py", "# a new version arrived with git pull\n")
        self.assertEqual(self.run_tick(ctx, t0 + 180), [])                # asks the old one to stop
        st = self.wait_idle(ctx, "d")
        self.assertEqual((st["last_reason"], st.get("restarts", 0)), ("stopped", 0))      # not counted as a crash
        self.assertIn("restart d: its definition or a watched file changed", self.ticklog())
        self.assertEqual(len(self.run_tick(ctx, t0 + 240)), 1)
        self.assertNotEqual(self.wait_running(ctx, "d")["pid"], pid)
        self.assertEqual(self.run_tick(ctx, t0 + 300), [])                # stable again
        # default watch list: the module after -m
        self.write("live/__init__.py", "")
        self.write("live/dm.py", "import time\nwhile True:\n    time.sleep(0.05)\n")
        self.conf("d daemon watch=live/mod -- {py} helper.py daemon d.txt\nm daemon -- {py} -m live.dm\n")
        self.assertEqual(ctx.watch_files(ctx.load_config().job("m")), ["live/dm.py"])

    def test_stopped_when_disabled_dormant_or_removed(self):
        self.write("live/need.py", "")
        self.conf("d1 daemon -- {py} helper.py daemon d1.txt\n"
                  "d2 daemon requires=live/need.py -- {py} helper.py daemon d2.txt\n"
                  "d3 daemon -- {py} helper.py daemon d3.txt\n")
        t0 = utc(2026, 12, 7, 10, 0, 1)
        ctx = self.ctx(t0)
        self.assertEqual(len(self.run_tick(ctx)), 3)
        for n in ("d1", "d2", "d3"):
            self.wait_running(ctx, n)
            self.wait_marks(n + ".txt", 1)
        self.write("deploy/jobs.local.conf", "d1 enabled=no\n")           # switched off on the server
        os.remove(os.path.join(self.root, "live", "need.py"))             # its module went away
        self.conf("d1 daemon -- {py} helper.py daemon d1.txt\n"           # d3's line was deleted in git
                  "d2 daemon requires=live/need.py -- {py} helper.py daemon d2.txt\n")
        self.assertEqual(self.run_tick(ctx, t0 + 60), [])
        for n in ("d1", "d2", "d3"):
            self.assertEqual(self.wait_idle(ctx, n)["last_reason"], "stopped")
            self.assertEqual(self.lines(n + ".txt")[-1], "term")
        log = self.ticklog()
        self.assertIn("stop d1: disabled", log)
        self.assertIn("stop d2: dormant", log)
        self.assertIn("stop d3: it is no longer in jobs.conf", log)
        self.assertEqual(self.run_tick(ctx, t0 + 120), [])

    def test_leftover_process_is_cleaned_up_when_the_runner_is_killed(self):
        self.conf("d daemon -- {py} helper.py daemon d.txt\n")
        t0 = utc(2026, 12, 7, 10, 0, 1)
        ctx = self.ctx(t0)
        self.run_tick(ctx)
        st = self.wait_running(ctx, "d")
        self.wait_marks("d.txt", 1)
        child, runner = st["pid"], st["runner_pid"]
        os.kill(runner, signal.SIGKILL)                                   # e.g. the out-of-memory killer
        self.wait(lambda: not tick.is_locked(ctx.lock_path("d")), "the lock to be released")
        ctx.reap_children()
        self.assertTrue(alive(child))                                     # the daemon itself survived
        self.assertEqual(self.run_tick(ctx, t0 + 60), [])                 # no second copy next to the orphan
        self.assertIn("orphan d", self.ticklog())
        self.wait(lambda: not alive(child), "the orphan to be terminated")
        self.assertEqual(self.lines("d.txt")[-1], "term")
        self.assertEqual(len(self.run_tick(ctx, t0 + 120)), 1)            # recorded as lost, started again
        st = self.wait_running(ctx, "d")
        self.assertNotEqual(st["pid"], child)
        self.assertIn("lost d: its runner died", self.ticklog())


# ============================================================================== install.sh end to end

CRONTAB_STUB = r'''#!/bin/bash
# stand-in for crontab(1): the "crontab" is the file $FAKE_CRONTAB
f="${FAKE_CRONTAB:?}"
echo "crontab $*" >> "$f.calls"
case "${1:-}" in
    -l) if [ -f "$f" ]; then cat "$f"; else echo "no crontab for $(id -un)" >&2; exit 1; fi ;;
    -r) rm -f "$f" ;;
    -)  cat > "$f" ;;
    "") echo "usage error" >&2; exit 1 ;;
    *)  cat "$1" > "$f" ;;
esac
'''


class InstallTest(unittest.TestCase):
    """install.sh against a stub crontab, in a scratch copy whose path contains spaces."""

    BEGIN = "# >>> trading-tick (managed by trading/deploy/install.sh - do not edit this block) >>>"
    END = "# <<< trading-tick <<<"

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="install test ")
        self.trading = os.path.join(self.tmp, "repo with space, 100% o'k", "trading")    # hostile to sh and cron
        os.makedirs(os.path.join(self.trading, "deploy"))
        os.makedirs(os.path.join(self.trading, "live"))
        for f in ("install.sh", "tick.py", "config.env", "requirements.txt", "requirements-research.txt"):
            shutil.copy(os.path.join(HERE, f), os.path.join(self.trading, "deploy", f))
        with open(os.path.join(self.trading, "deploy", "jobs.conf"), "w") as f:
            f.write("hello periodic every=1m -- {py} -c \"print('hello from cron')\"\n"
                    "keeper daemon -- {py} -c \"import time; print('keeper up', flush=True); time.sleep(600)\"\n")
        with open(os.path.join(self.trading, "deploy", "server.env"), "w") as f:
            f.write("TICK_MIN_FREE_MB=0\nTICK_KILL_GRACE_S=1\n")
        with open(os.path.join(self.trading, "live", "__init__.py"), "w"):
            pass
        example = os.path.join(os.path.dirname(HERE), "live", ".env.example")
        with open(os.path.join(self.trading, "live", ".env.example"), "w") as f:
            if os.path.exists(example):
                f.write(open(example).read())
            else:
                f.write("BINGX_API_KEY=\nBINGX_SECRET=\nRISK_PCT=0.25            # % of equity\nLIVE_CONFIRM=YES   # x\n")
        # PATH for the script under test: the stub crontab first, then the normal PATH in which every
        # directory that holds a real `crontab` is replaced by a shadow directory of links to everything
        # in it except crontab. So the real crontab cannot be reached even if the stub were skipped.
        self.stubbin = os.path.join(self.tmp, "stub bin")
        os.makedirs(self.stubbin)
        stub = os.path.join(self.stubbin, "crontab")
        with open(stub, "w") as f:
            f.write(CRONTAB_STUB)
        os.chmod(stub, 0o755)
        safe = []
        for i, d in enumerate(os.environ.get("PATH", "/usr/bin:/bin").split(os.pathsep)):
            if not d or not os.path.isdir(d):
                continue
            if not os.path.lexists(os.path.join(d, "crontab")):
                safe.append(d)
                continue
            shadow = os.path.join(self.tmp, "shadow%d" % i)
            os.makedirs(shadow)
            for name in os.listdir(d):
                if name != "crontab":
                    os.symlink(os.path.join(d, name), os.path.join(shadow, name))
            safe.append(shadow)
        self.safe_path = os.pathsep.join(safe)
        self.scratch = os.path.join(self.tmp, "tmp dir")                  # TMPDIR of install.sh: must end up empty
        os.makedirs(self.scratch)
        self.crontab = os.path.join(self.tmp, "fake crontab.txt")
        self.env = dict(os.environ)
        self.env.update({"PATH": self.stubbin + os.pathsep + self.safe_path, "FAKE_CRONTAB": self.crontab,
                         "PYTHON": sys.executable, "HOME": self.tmp})
        self.env.pop("TZ", None)

    def tearDown(self):
        try:
            subprocess.run([sys.executable, os.path.join(self.trading, "deploy", "tick.py"), "--stop-all", "--no-hold"],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=60)
            leftovers = [f for f in os.listdir(self.scratch) if f.startswith("trading-install.")]
        finally:
            shutil.rmtree(self.tmp, ignore_errors=True)
        self.assertEqual(leftovers, [], "install.sh left temporary files behind")

    def test_env_example_from_git_cannot_switch_real_money_on(self):
        # live/.env.example comes from git; whatever it says, the created live/.env has one LIVE_CONFIRM line: NO
        with open(os.path.join(self.trading, "live", ".env.example"), "w") as f:
            f.write("export LIVE_CONFIRM=YES\nLIVE_CONFIRM=YES\n  LIVE_CONFIRM = YES   # really\n\tLIVE_CONFIRM=YES\n"
                    "RISK_PCT=0.25\n")
        self.fake_venv()
        rc, out = self.install("--skip-deps", "--skip-tests")
        self.assertEqual(rc, 0, out)
        with open(os.path.join(self.trading, "live", ".env")) as f:
            lines = [l for l in f.read().splitlines() if "LIVE_CONFIRM" in l and not l.lstrip().startswith("#")]
        self.assertEqual(lines, ["LIVE_CONFIRM=NO"])

    def fake_venv(self):
        os.makedirs(os.path.join(self.trading, ".venv", "bin"))
        os.symlink(sys.executable, os.path.join(self.trading, ".venv", "bin", "python"))

    def install(self, *args, **kw):
        env = dict(kw.pop("env", self.env), TMPDIR=self.scratch)
        r = subprocess.run(["bash", os.path.join(self.trading, "deploy", "install.sh")] + list(args), env=env,
                           cwd="/", stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                           timeout=300)
        return r.returncode, r.stdout.decode("utf-8", "replace")

    def cron_text(self):
        with open(self.crontab) as f:
            return f.read()

    def test_root_is_refused_with_one_line_and_no_root_option(self):
        # a fake `id` that says uid 0: set-up and --cron refuse before they change anything (server prompt, rule 11)
        fake = os.path.join(self.tmp, "fake id")
        os.makedirs(fake)
        with open(os.path.join(fake, "id"), "w") as f:
            f.write("#!/bin/sh\ncase \"$1\" in -u) echo 0 ;; -un) echo root ;; *) echo 'uid=0(root) gid=0(root)' ;; esac\n")
        os.chmod(os.path.join(fake, "id"), 0o755)
        env = dict(self.env, PATH=fake + os.pathsep + self.env["PATH"])
        self.fake_venv()
        for args in ((), ("--cron",)):
            rc, out = self.install(*args, env=env)
            self.assertEqual(rc, 1, out)
            errors = [l for l in out.splitlines() if l.startswith("ERROR")]
            self.assertEqual(len(errors), 1, out)
            self.assertIn("refusing to run as root", errors[0])
            self.assertIn("deploy/SERVER_RUNBOOK.md, section 0.1", errors[0])
            for bad in ("ALLOW_ROOT", "sudo -iu", "not advised", "adduser"):
                self.assertNotIn(bad, out)
        self.assertFalse(os.path.exists(self.crontab))
        self.assertFalse(os.path.exists(os.path.join(self.trading, "live", ".env")))
        with open(os.path.join(self.trading, "deploy", "install.sh")) as f:
            self.assertNotIn("ALLOW_ROOT", f.read())

    def test_the_cron_line_never_loads_the_users_own_site_packages(self):
        # recheck5_operator S7 / recheck5_attack N6-r5: a usercustomize.py that foreign code planted in ~/.local ran
        # every minute inside tick.py itself (the jobs have PYTHONNOUSERSITE=1 since round 5; the scheduler had not)
        env = {"PATH": "/usr/bin:/bin", "HOME": self.tmp}
        r = subprocess.run([sys.executable, "-c", "import site; print(site.ENABLE_USER_SITE); "
                                                  "print(site.getusersitepackages())"],
                           env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=60)
        enabled, usersite = r.stdout.decode().split("\n")[:2]
        if enabled != "True":
            self.skipTest("this python has no user site-packages (a venv?): nothing to plant")
        marker = os.path.join(self.tmp, "usercustomize ran")
        os.makedirs(usersite)
        with open(os.path.join(usersite, "usercustomize.py"), "w") as f:
            f.write("import os\nwith open(%r, 'a') as f:\n    f.write('ran %%d\\n' %% os.getpid())\n" % marker)
        # control: without -s the planted file runs (so the plant itself works)
        subprocess.run([sys.executable, os.path.join(self.trading, "deploy", "tick.py"), "--help"], env=env,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=60)
        self.assertTrue(os.path.exists(marker), "the planted usercustomize.py did not run without -s")
        os.remove(marker)
        self.fake_venv()
        rc, out = self.install("--cron")
        self.assertEqual(rc, 0, out)
        self.assertFalse(os.path.exists(marker), "install.sh ran the user's own site-packages")
        line = [l for l in self.cron_text().splitlines() if "deploy/tick.py" in l][0]
        self.assertIn(" -s deploy/tick.py >> live/state/logs/cron.out 2>&1", line)
        command = line.split(None, 5)[5].replace("\\%", "%")
        r = subprocess.run(["/bin/sh", "-c", command], cwd="/", env=env, stdin=subprocess.DEVNULL,
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=120)
        self.assertEqual((r.returncode, r.stdout), (0, b""))
        self.assertTrue(os.path.exists(os.path.join(self.trading, "live", "state", "logs", "tick.log")))
        self.assertFalse(os.path.exists(marker), "the crontab line ran the user's own site-packages")
        rc, out = self.install("--status")
        self.assertIn("installed, runs deploy/tick.py every minute from this directory", out)

    def test_help_and_wrong_usage(self):
        rc, out = self.install("--help")
        self.assertEqual(rc, 0)
        for word in ("--cron", "--uninstall", "--status", "--research", "never needs root"):
            self.assertIn(word, out)
        self.assertEqual(self.install("--bogus")[0], 2)
        self.assertEqual(self.install("--cron", "--uninstall")[0], 2)
        self.assertFalse(os.path.exists(self.crontab))

    def test_cron_install_refresh_and_uninstall_keep_other_lines(self):
        self.fake_venv()
        other = 'MAILTO=""\n# my own job, 100% mine\n17 3 * * * /usr/bin/true --keep "this line"\n\n*/5 * * * * echo five\n'
        with open(self.crontab, "w") as f:
            f.write(other)
        rc, out = self.install("--cron")
        self.assertEqual(rc, 0, out)
        text = self.cron_text()
        self.assertTrue(text.startswith(other))                           # every other line is untouched
        block = text[len(other):].split("\n")
        self.assertEqual((block[0], block[2], block[3:]), (self.BEGIN, self.END, [""]))
        line = block[1]
        quoted = "'" + self.trading.replace("'", "'\\''").replace("%", "\\%") + "'"     # sh quoting + cron's \%
        self.assertTrue(line.startswith("* * * * * cd %s " % quoted), line)
        self.assertNotRegex(line, r"(?<!\\)%")                             # a bare % would end the command in cron
        self.assertIn("deploy/tick.py >> live/state/logs/cron.out 2>&1", line)
        self.assertNotIn("/dev/null", line)                               # rehearsal F25: the line must not need it
        self.assertIn("+" + line, out)                                    # the diff is shown ...
        self.assertNotIn("this line", out)                                # ... without the user's own lines
        self.assertIn("crontab: installed", out)
        backups = [f for f in os.listdir(os.path.join(self.trading, "live", "state", "tick"))
                   if f.startswith("crontab.backup.")]
        self.assertEqual(len(backups), 1)
        with open(os.path.join(self.trading, "live", "state", "tick", backups[0])) as f:
            self.assertEqual(f.read(), other)

        rc, out = self.install("--cron")                                  # run twice: nothing changes
        self.assertEqual(rc, 0, out)
        self.assertIn("already up to date", out)
        self.assertEqual(self.cron_text(), text)
        self.assertEqual(self.cron_text().count(self.BEGIN), 1)

        rc, out = self.install("--status")
        self.assertEqual(rc, 0, out)
        self.assertIn("installed, runs deploy/tick.py every minute from this directory", out)
        self.assertRegex(out, r"hello\s+periodic\s+active")
        self.assertEqual(self.cron_text(), text)

        # run the installed line exactly as cron would: /bin/sh, bare environment, another directory
        command = line.split(None, 5)[5].replace("\\%", "%")
        if time.time() % 60 > 50:                                         # keep both ticks inside one minute
            time.sleep(61 - time.time() % 60)
        for _ in range(2):
            r = subprocess.run(["/bin/sh", "-c", command], cwd="/", env={"PATH": "/usr/bin:/bin", "HOME": self.tmp},
                               stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=60)
            self.assertEqual((r.returncode, r.stdout), (0, b""))          # silent: cron has nothing to mail
        logs = os.path.join(self.trading, "live", "state", "logs")
        deadline = time.monotonic() + 40
        text_hello = text_keeper = ""
        while time.monotonic() < deadline:
            try:
                text_hello = open(os.path.join(logs, "hello.log")).read()
                text_keeper = open(os.path.join(logs, "keeper.log")).read()
            except OSError:
                pass
            if "hello from cron" in text_hello and "keeper up" in text_keeper and "end hello" in text_hello:
                break
            time.sleep(0.05)
        self.assertIn("hello from cron", text_hello)
        self.assertIn("keeper up", text_keeper)
        self.assertEqual(text_hello.count("hello from cron"), 1)          # two ticks in one minute: one run
        self.assertEqual(os.path.getsize(os.path.join(logs, "cron.out")), 0)
        state = json.load(open(os.path.join(self.trading, "live", "state", "tick", "keeper.json")))
        keeper_pid = state["pid"]
        self.assertTrue(alive(keeper_pid))

        rc, out = self.install("--uninstall")
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.cron_text(), other)                         # exactly the lines that were there before
        self.assertIn("-" + line, out)
        self.assertIn("block removed", out)
        self.assertIn("no scheduler tick will start them again", out)     # rehearsal F27
        self.assertFalse(alive(keeper_pid))                               # the daemon was stopped
        # the same line after the clone was moved away: fails, and still says nothing (cron has nothing to mail)
        moved = command.replace(self.trading.replace("'", "'\\''"), self.trading.replace("'", "'\\''") + "-moved")
        self.assertNotEqual(moved, command)
        r = subprocess.run(["/bin/sh", "-c", moved], cwd="/", env={"PATH": "/usr/bin:/bin", "HOME": self.tmp},
                           stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=60)
        self.assertNotEqual(r.returncode, 0)
        self.assertEqual(r.stdout, b"")
        self.assertTrue(os.path.exists(os.path.join(logs, "hello.log")))  # data stays
        self.assertFalse(json.load(open(os.path.join(self.trading, "live", "state", "tick", "keeper.json"))).get("hold"))

        rc, out = self.install("--uninstall")                             # twice: still fine
        self.assertEqual(rc, 0, out)
        self.assertIn("nothing to remove", out)
        self.assertEqual(self.cron_text(), other)
        rc, out = self.install("--status")
        self.assertIn("cron        : not installed", out)

    def test_cron_when_the_user_has_no_crontab_yet(self):
        self.fake_venv()
        self.assertFalse(os.path.exists(self.crontab))                    # `crontab -l` fails: "no crontab for ..."
        rc, out = self.install("--cron")
        self.assertEqual(rc, 0, out)
        lines = self.cron_text().split("\n")
        self.assertEqual((lines[0], lines[2], lines[3:]), (self.BEGIN, self.END, [""]))
        rc, out = self.install("--uninstall")
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.cron_text(), "")
        # an existing but empty crontab
        rc, out = self.install("--cron")
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.cron_text().count(self.BEGIN), 1)

    def test_a_path_with_a_line_break_cannot_add_crontab_lines(self):
        # a crontab is line based: quoting cannot hide a line break inside the path of the clone
        self.fake_venv()
        evil = os.path.join(self.tmp, "x\n* * * * * touch /tmp/pwned-by-crontab #", "trading")
        shutil.copytree(self.trading, evil, symlinks=True)
        with open(self.crontab, "w") as f:
            f.write("0 3 * * * /usr/local/bin/backup.sh\n")
        r = subprocess.run(["bash", os.path.join(evil, "deploy", "install.sh"), "--cron"],
                           env=dict(self.env, TMPDIR=self.scratch), cwd="/", stdin=subprocess.DEVNULL,
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=120)
        out = r.stdout.decode("utf-8", "replace")
        self.assertNotEqual(r.returncode, 0, out)
        self.assertIn("contains a line break", out)
        self.assertEqual(self.cron_text(), "0 3 * * * /usr/local/bin/backup.sh\n")

    def test_damaged_block_and_broken_config_are_refused(self):
        self.fake_venv()
        damaged = "0 1 * * * /usr/bin/true\n%s\n* * * * * something old\n" % self.BEGIN      # no end marker
        with open(self.crontab, "w") as f:
            f.write(damaged)
        rc, out = self.install("--cron")
        self.assertEqual(rc, 1, out)
        self.assertIn("damaged", out)
        self.assertEqual(self.cron_text(), damaged)
        rc, out = self.install("--uninstall")
        self.assertEqual(rc, 1, out)
        self.assertEqual(self.cron_text(), damaged)
        os.remove(self.crontab)
        with open(os.path.join(self.trading, "deploy", "jobs.conf"), "a") as f:
            f.write("oops periodic every=never -- true\n")
        rc, out = self.install("--cron")
        self.assertEqual(rc, 1, out)
        self.assertIn("deploy/jobs.conf:3:", out)
        self.assertFalse(os.path.exists(self.crontab))

    def test_without_a_crontab_command(self):
        self.fake_venv()
        env = dict(self.env, PATH=self.safe_path)                         # no crontab anywhere on PATH
        rc, out = self.install("--cron", env=env)
        self.assertEqual(rc, 1, out)
        self.assertIn("cron is not installed", out)
        self.assertIn("apt-get install -y cron", out)
        rc, out = self.install("--uninstall", env=env)                    # still stops the jobs, exits 0
        self.assertEqual(rc, 0, out)
        rc, out = self.install("--status", env=env)
        self.assertEqual(rc, 0, out)
        self.assertIn("crontab command is missing", out)
        self.assertFalse(os.path.exists(self.crontab + ".calls"))         # the stub was never reached

    def test_setup_creates_venv_state_and_a_safe_env_file_and_is_repeatable(self):
        probe = subprocess.run([sys.executable, "-c", "import venv, ensurepip"], stdout=subprocess.DEVNULL,
                               stderr=subprocess.DEVNULL)
        if probe.returncode != 0:
            rc, out = self.install("--skip-deps", "--skip-tests")         # the script must explain, not crash
            self.assertEqual(rc, 3, out)
            self.assertIn("apt-get install -y python3 python3-venv python3-pip", out)
            self.assertFalse(os.path.exists(os.path.join(self.trading, ".venv")))
            return
        rc, out = self.install("--skip-deps", "--skip-tests")
        self.assertEqual(rc, 0, out)
        vpy = os.path.join(self.trading, ".venv", "bin", "python")
        self.assertTrue(os.access(vpy, os.X_OK))
        for d in ("live/state/tick", "live/state/logs"):
            self.assertTrue(os.path.isdir(os.path.join(self.trading, d)))
        env_file = os.path.join(self.trading, "live", ".env")
        self.assertEqual(stat.S_IMODE(os.stat(env_file).st_mode), 0o600)
        text = open(env_file).read()
        values = dict(l.split("=", 1) for l in text.splitlines() if l and not l.startswith("#"))
        self.assertEqual(values["LIVE_CONFIRM"], "NO")
        self.assertEqual(len([l for l in text.splitlines() if l.replace("export ", "").strip().startswith("LIVE_CONFIRM")]), 1)
        self.assertEqual((values["BINGX_API_KEY"], values["BINGX_SECRET"]), ("", ""))
        for k, v in values.items():                                       # no "value   # comment" left: the bots
            self.assertNotIn("#", v, k)                                   # would read the comment as the value
            self.assertEqual(v, v.strip(), k)
        if "RISK_PCT" in values:
            float(values["RISK_PCT"])
        self.assertFalse(os.path.exists(self.crontab))                    # plain set-up never touches crontab

        with open(env_file, "a") as f:                                    # the owner edits the file ...
            f.write("TELEGRAM_CHAT_ID=12345\n")
        os.chmod(env_file, 0o644)
        before = open(env_file).read()
        rc, out = self.install("--skip-deps", "--skip-tests")             # ... and set-up is run again
        self.assertEqual(rc, 0, out)
        self.assertEqual(open(env_file).read(), before)                   # content untouched
        self.assertEqual(stat.S_IMODE(os.stat(env_file).st_mode), 0o600)  # permissions tightened
        self.assertIn("already there", out)
        self.assertNotIn("12345", out)                                    # nothing from .env is ever printed


ROOT_REFUSAL = ("test_tick.py does not run as root: it starts jobs, signals processes and installs a (stub) crontab, "
                "and a version of deploy/tick.py before 2026-12-07 made /dev/null unusable for every other user when "
                "these tests ran as root. Run it as the unprivileged user of the kit "
                "(su - trader -c 'cd ~/research-trading/trading && python3 deploy/test_tick.py').")


def setUpModule():
    if hasattr(os, "geteuid") and os.geteuid() == 0 and os.environ.get("TEST_TICK_AS_ROOT") != "1":
        raise RuntimeError(ROOT_REFUSAL)


if __name__ == "__main__":
    if hasattr(os, "geteuid") and os.geteuid() == 0 and os.environ.get("TEST_TICK_AS_ROOT") != "1":
        sys.stderr.write(ROOT_REFUSAL + "\n")
        sys.exit(2)
    unittest.main(verbosity=2)
