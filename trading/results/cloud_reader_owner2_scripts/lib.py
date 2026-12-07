# Helpers for cloud_reader_owner2 scenarios. Reuses the Sandbox of the author's tests, but
#  - the sync script is a SNAPSHOT copy (trading/deploy is being edited by another agent),
#  - every temp folder lives under this key's scratch dir.
import json
import os
import sys

KEY_DIR = "/tmp/claude-0/s/914018208470/scratchpad/cloud_reader_owner2"
os.environ["TMPDIR"] = os.path.join(KEY_DIR, "sb")
import tempfile
tempfile.tempdir = os.path.join(KEY_DIR, "sb")

sys.path.insert(0, "/home/user/research/trading/tools")
import test_server_reports as T  # noqa: E402

T.SYNC = os.path.join(KEY_DIR, "snap", "sync_reports.py")


def codes(doc, cls=None):
    return sorted(set(f["code"] for f in doc.get("flags", []) if cls is None or f["class"] == cls))


def flags_text(doc):
    return "\n".join("  %s/%s %s: %s" % (f["class"], f["code"], f["where"], f["detail"][:160]) for f in doc.get("flags", []))


def show(title, r):
    rc, out, err = r
    print("=" * 20, title, "rc=%d" % rc)
    print(out.rstrip())
    if err.strip():
        print("STDERR:", err.rstrip())


def jrun(sb, *args, **kw):
    rc, doc, out, err = sb.tool_json(*args, **kw)
    return rc, doc


def attach(tmp):
    """A Sandbox object for an existing sandbox folder (no rebuild)."""
    sb = T.Sandbox.__new__(T.Sandbox)
    sb.tmp = tmp
    sb.home = os.path.join(tmp, "home")
    sb.origin = os.path.join(tmp, "origin.git")
    sb.server = os.path.join(tmp, "server")
    sb.trading = os.path.join(sb.server, "trading")
    sb.state = os.path.join(sb.trading, "live", "state")
    sb.outbox = os.path.join(sb.state, "outbox")
    sb.cloud = os.path.join(tmp, "cloud")
    sb.scratch = os.path.join(tmp, "scratch")
    sb.code_commit = sb.git("rev-parse", "HEAD", cwd=sb.server)
    return sb


def tool(sb, *args, **kw):
    """Like Sandbox.tool, but any env var can be overridden or removed (value None)."""
    import subprocess
    now = kw.pop("now", T.NOW)
    env = sb.env(SERVER_REPORTS_NOW=now, SERVER_REPORTS_SCRATCH=sb.scratch, SERVER_REPORTS_RETRY_DELAYS="")
    for k, v in kw.pop("env", {}).items():
        if v is None:
            env.pop(k, None)
        else:
            env[k] = v
    cwd = kw.pop("cwd", sb.cloud)
    p = subprocess.run([sys.executable, "-I", T.TOOL] + list(args), cwd=cwd, env=env, stdout=subprocess.PIPE,
                       stderr=subprocess.PIPE, timeout=600)
    return p.returncode, p.stdout.decode("utf-8", "replace"), p.stderr.decode("utf-8", "replace")
