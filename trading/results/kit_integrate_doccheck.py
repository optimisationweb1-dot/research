#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""kit_integrate_doccheck.py - do the commands and flags named in the kit's documents exist?

Run from trading/ as the unprivileged kit user (never as root):

    python3 results/kit_integrate_doccheck.py            # uses .venv/bin/python for `-m live...` if it exists
    PY_MODULES=python3 python3 results/kit_integrate_doccheck.py

For every document it collects the `--flags` that stand next to a kit program (inside one code span or on
one line of a code block) and looks each of them up in the --help text of that program. A flag that stands
alone in a code span must exist in at least one kit program. It also checks that every `deploy/...` file and
every `-m live.x` module named in a document exists. Exit 0 = no mismatch. Prints nothing secret: help texts
and document text only. Written by the kit integration of 2026-12-07 (trading/results/kit_integrate.md).
"""
from __future__ import print_function

import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
TRADING = os.path.dirname(HERE)
DOCS = [
    "deploy/SERVER_PROMPT.md", "deploy/SERVER_RUNBOOK.md", "deploy/OWNER_GUIDE.md", "deploy/SECRETS_POLICY.md",
    "deploy/ZHAO_AUDIT.md", "deploy/READONLY_KEYS.md", "deploy/inbox/README.md", "deploy/inbox/001-first-contact.md",
    "deploy/headless/INBOX_MODE_PROMPT.md", "deploy/jobs.conf", "live/README.md", "live/analysis/README.md",
    "live/whales/README.md",
]
PY_MODULES = os.environ.get("PY_MODULES") or (
    ".venv/bin/python" if os.path.exists(os.path.join(TRADING, ".venv", "bin", "python")) else sys.executable)

# program key -> (pattern that recognises it in a document, command that prints its help)
PROGRAMS = [
    ("tick.py", r"deploy/tick\.py|(?<![\w/.])tick\.py", [sys.executable, "deploy/tick.py", "--help"]),
    ("sync_reports.py", r"sync_reports\.py", [sys.executable, "deploy/sync_reports.py", "--help"]),
    ("journal_audit.py", r"journal_audit\.py", [sys.executable, "deploy/journal_audit.py", "--help"]),
    ("zhao_fetch_history.py", r"zhao_fetch_history\.py", [sys.executable, "deploy/zhao_fetch_history.py", "--help"]),
    ("endpoint_check.py", r"endpoint_check\.py", [sys.executable, "deploy/endpoint_check.py", "--help"]),
    ("install.sh", r"install\.sh", ["bash", "deploy/install.sh", "--help"]),
    ("inbox_agent.sh", r"inbox_agent\.sh", ["bash", "deploy/inbox_agent.sh", "--help"]),
    ("guard.py", r"guard\.py", [sys.executable, "deploy/headless/guard.py", "--help"]),
    ("live.status", r"live\.status", [PY_MODULES, "-m", "live.status", "--help"]),
    ("live.whales.monitor", r"live\.whales\.monitor", [PY_MODULES, "-m", "live.whales.monitor", "--help"]),
    ("live.whales.digest", r"live\.whales\.digest", [PY_MODULES, "-m", "live.whales.digest", "--help"]),
    ("live.whales.test_whales", r"live\.whales\.test_whales", None),
    ("live.tsmom_bot", r"live\.tsmom_bot", [PY_MODULES, "-m", "live.tsmom_bot", "--help"]),
    ("live.crowd_bot", r"live\.crowd_bot", [PY_MODULES, "-m", "live.crowd_bot", "--help"]),
    ("live.analysis.run_all", r"live\.analysis\.run_all", [PY_MODULES, "-m", "live.analysis.run_all", "--help"]),
    ("live.analysis.synth", r"live\.analysis\.synth", [PY_MODULES, "-m", "live.analysis.synth", "--help"]),
    ("live.loggers", r"live\.loggers\.(?:gex_logger|hl_whales_logger|liq_logger)", None),
    ("claude remote-control", r"claude remote-control", ["claude", "remote-control", "--help"]),
]
# flags of other programs that the documents mention on purpose (not kit programs): never reported
FOREIGN = set("""--format --date --no-optional-locks --disabled-password --gecos --no-pager --type --all --user
    --is-ancestor --stat --name-only --no-tags --ff-only --short --verify --detach --version --no-index --output
    --files0-from --follow --sort --contains --since --until --no-verify --error-unmatch --cached --raw --hard
    --self-test --allow-unattended-tool-calls --permission-mode --name --continue --restricted --tools
    --allowedTools --settings --max-turns --model --strict-mcp-config --disable-slash-commands
    --no-session-persistence --output-format --keep --secret --label --generate-hashes --require-hashes
    --test-telegram --check --serve --daily --mode --live --compact --state --out --only --no-secondary --all-coins
    --prices --days --effect --no-net --upgrade --quiet --branch --calls_per_decision --max_position_size_usd
    --porcelain --show-toplevel --count""".split())
FLAG_RE = re.compile(r"(?<![\w-])--[A-Za-z][A-Za-z0-9-]*")


def help_text(key, cmd):
    if cmd is None:
        return None
    try:
        p = subprocess.run(cmd, cwd=TRADING, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                           timeout=120)
    except (OSError, subprocess.TimeoutExpired) as e:
        return "UNAVAILABLE: %s" % type(e).__name__
    text = p.stdout.decode("utf-8", "replace")
    if key == "inbox_agent.sh":                      # no --help: its usage line lists what it accepts
        with open(os.path.join(TRADING, "deploy", "inbox_agent.sh"), encoding="utf-8") as f:
            text += f.read()
    if key == "guard.py":
        with open(os.path.join(TRADING, "deploy", "headless", "guard.py"), encoding="utf-8") as f:
            text += f.read()
    return text


def spans(text):
    """(line number, piece of command text): inline code spans and the lines of fenced code blocks."""
    out, fence = [], False
    for n, line in enumerate(text.splitlines(), 1):
        if line.strip().startswith("```"):
            fence = not fence
            continue
        if fence:
            out.append((n, line))
        else:
            for m in re.finditer(r"`([^`]+)`", line):
                out.append((n, m.group(1)))
    return out


def main():
    helps = dict((key, help_text(key, cmd)) for key, _rx, cmd in PROGRAMS)
    all_help = "\n".join(h for h in helps.values() if h)
    problems, checked, per_doc = [], 0, {}
    for key, _rx, cmd in PROGRAMS:
        h = helps[key]
        if cmd is not None and (h is None or h.startswith("UNAVAILABLE") or "--" not in h):
            print("note: no help text for %s (%s): its flags are checked against the other programs only"
                  % (key, (h or "")[:60].replace("\n", " ")))
    for doc in DOCS:
        path = os.path.join(TRADING, doc)
        if not os.path.exists(path):
            problems.append((doc, 0, "the document itself is missing"))
            continue
        with open(path, encoding="utf-8") as f:
            text = f.read()
        n_doc = 0
        if doc.endswith("jobs.conf"):
            pieces = [(n, l.split("--", 1)[1] if " -- " in l and not l.lstrip().startswith("#") else l.lstrip("# "))
                      for n, l in enumerate(text.splitlines(), 1)]
        else:
            pieces = spans(text)
        for n, piece in pieces:
            # files and modules that are named must exist
            for m in re.finditer(r"(?<![\w/.<>-])((?:trading/)?(?:deploy|live)/[A-Za-z0-9_./-]+\.(?:py|sh|md|conf|env|txt))(?![\w/-])", piece):
                rel = m.group(1)[len("trading/"):] if m.group(1).startswith("trading/") else m.group(1)
                if re.search(r"\.local|server\.env|NNN|/state/|LIVE_READY|live/\.env|x/|<|mod\.py|evil|side\.py", rel):
                    continue                          # server-only files, placeholders, files that do not exist yet
                checked += 1
                if not os.path.exists(os.path.join(TRADING, rel)):
                    problems.append((doc, n, "file %s does not exist" % rel))
            for m in re.finditer(r"-m (live(?:\.[a-z_]+)+|bt\.[a-z_]+)", piece):
                mod = m.group(1)
                if mod.endswith("."):
                    continue
                checked += 1
                base = os.path.join(TRADING, *mod.split("."))
                if not (os.path.exists(base + ".py") or os.path.exists(os.path.join(base, "__main__.py"))):
                    problems.append((doc, n, "module %s does not exist" % mod))
            flags = FLAG_RE.findall(piece)
            if not flags:
                continue
            progs = [(m.start(), key) for key, rx, _c in PROGRAMS for m in re.finditer(rx, piece)]
            progs.sort()
            for fm in FLAG_RE.finditer(piece):
                flag = fm.group(0)
                before = [k for pos, k in progs if pos < fm.start()]
                key = before[-1] if before else None
                checked += 1
                n_doc += 1
                if key and helps.get(key) and not helps[key].startswith("UNAVAILABLE"):
                    if not re.search(r"(?<![\w-])%s(?![\w-])" % re.escape(flag), helps[key]):
                        problems.append((doc, n, "%s is not in the help of %s   <- %s" % (flag, key, piece.strip()[:110])))
                elif flag in FOREIGN:
                    continue
                elif not re.search(r"(?<![\w-])%s(?![\w-])" % re.escape(flag), all_help):
                    problems.append((doc, n, "%s is not a flag of any kit program   <- %s" % (flag, piece.strip()[:110])))
        per_doc[doc] = n_doc
    for doc in DOCS:
        print("%-40s %3d flag mention(s) checked" % (doc, per_doc.get(doc, 0)))
    print("%d mention(s) of flags, files and modules checked; %d problem(s)" % (checked, len(problems)))
    for doc, n, what in problems:
        print("PROBLEM %s:%d  %s" % (doc, n, what))
    return 1 if problems else 0


if __name__ == "__main__":
    if hasattr(os, "geteuid") and os.geteuid() == 0:
        print("run this as the unprivileged kit user, not as root")
        sys.exit(2)
    sys.exit(main())
