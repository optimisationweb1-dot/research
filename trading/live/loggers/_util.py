"""Small shared helpers for the loggers (stdlib only): HTTP JSON with retry, atomic JSON, gzip compaction."""
import gzip
import json
import os
import re
import shutil
import time
import urllib.error
import urllib.request


UA = "research-loggers/2 (python-urllib)"   # some public APIs (OKX REST) answer 403 to the default urllib agent


def http_json(url, payload=None, timeout=30, tries=2, headers=None, pause=1.0):
    """GET (payload None) or POST JSON. Returns parsed JSON. Raises the last error after `tries` attempts."""
    hdr = {"User-Agent": UA, "Accept": "application/json", **(headers or {})}
    data = None
    if payload is not None:
        data = json.dumps(payload).encode()
        hdr.setdefault("Content-Type", "application/json")
    last = None
    for k in range(tries):
        try:
            req = urllib.request.Request(url, data=data, headers=hdr)
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return json.load(r)
        except Exception as e:  # noqa: BLE001 - network code: retry everything, re-raise at the end
            last = e
            if k + 1 < tries:
                time.sleep(pause)
    raise last


def err_info(e):
    """Compact, schema-stable description of an exception for log records (never contains secrets)."""
    out = {"error": str(e)[:300], "error_type": type(e).__name__}
    if isinstance(e, urllib.error.HTTPError):
        out["http_status"] = e.code
    return out


def write_json_atomic(path, obj):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        json.dump(obj, f, default=str)
    os.replace(tmp, path)


def read_json(path, default=None):
    try:
        with open(path) as f:
            return json.load(f)
    except Exception:  # noqa: BLE001 - missing or corrupt cache file: start from the default
        return default


def append_line(path, line):
    """Append one text line with a single write call (so concurrent cron runs do not interleave bytes)."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "a") as f:
        f.write(line.rstrip("\n") + "\n")


def gzip_file(path):
    """Compress path -> path.gz (appending a new gzip member if path.gz already exists), verify the
    byte count, then delete the original. Returns (bytes_before, bytes_after) or None if nothing was done."""
    if not os.path.isfile(path) or path.endswith(".gz"):
        return None
    before = os.path.getsize(path)
    gz, tmp = path + ".gz", path + ".gz.tmp"
    with open(path, "rb") as src, gzip.open(tmp, "wb", compresslevel=6) as dst:
        shutil.copyfileobj(src, dst, 1 << 20)
    n = 0
    with gzip.open(tmp, "rb") as chk:
        for chunk in iter(lambda: chk.read(1 << 20), b""):
            n += len(chunk)
    if n != before:
        os.remove(tmp)
        raise IOError(f"gzip verification failed for {path}: {n} != {before}")
    if os.path.exists(gz):  # late appends after an earlier compaction: concatenated members are valid gzip
        with open(gz, "ab") as out, open(tmp, "rb") as part:
            shutil.copyfileobj(part, out, 1 << 20)
        os.remove(tmp)
    else:
        os.replace(tmp, gz)
    os.remove(path)
    return before, os.path.getsize(gz)


def compact_dir(folder, pattern, is_old, dry_run=False):
    """gzip every file in `folder` whose name fully matches regex `pattern` and for which
    is_old(match) is true. Returns a list of (name, bytes_before, bytes_after)."""
    done = []
    if not os.path.isdir(folder):
        return done
    rx = re.compile(pattern)
    for name in sorted(os.listdir(folder)):
        m = rx.fullmatch(name)
        if not m or not is_old(m):
            continue
        path = os.path.join(folder, name)
        if dry_run:
            done.append((name, os.path.getsize(path), None))
            continue
        try:
            res = gzip_file(path)
        except Exception as e:  # noqa: BLE001 - never let housekeeping kill a logger run
            print("compact error", name, repr(e)[:200], flush=True)
            continue
        if res:
            done.append((name, res[0], res[1]))
    return done
