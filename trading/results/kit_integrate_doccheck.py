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

Since round 2 (trading/results/kit_round2_fix.md) it also checks the documents against SERVER_PROMPT.md v4: no
root option, no short commit id, every clone with --no-tags, every update with the full id, the three checks
after every pin in the runbook, systemctl show/cat only as a prohibition, --reviewed only as the owner's
decision, the runbook's first line still DRAFT.  `--control` plants one mistake of every kind and must find all.

Since round 3 (trading/results/kit_round3_fix.md, prompt v5) also: the fingerprint of the cloud signing key is the
same in deploy/cloud_signers (computed from the key itself and written in its comment), the prompt, the runbook and
every other document that names one; check 4 (verify-commit HEAD with deploy/cloud_signers) follows every pin of the
clone in the runbook and in the prompt; the cloud session's rule R1 (an id only for commits it can account for, the
exact Russian sentence for the owner) is in deploy/inbox/README.md, its owner sentence in OWNER_GUIDE.md, and the
prompt says the cloud promises it.

Since round 3, second pass (trading/results/kit_round3_fix_r2.md, prompt v6) also: the cloud's check in
deploy/inbox/README.md takes the last id only from the owner's chat and the key from its own text (the key of
deploy/cloud_signers written out, never the clone's file), and its grep line names the fingerprint; D9 starts with
"Сервер сейчас на версии" and no document asks for the first 10 characters; prompt rule 10 names the full id of the
update message; OWNER_GUIDE tells the owner to forward the server's full id; a failed check 4 runs nothing from the
clone (prompt and runbook) and D11 exists in the runbook and OWNER_GUIDE; PROMPT_FINGERPRINT in
deploy/sync_reports.py is the key of deploy/cloud_signers.
"""
from __future__ import print_function

import base64
import hashlib
import os
import re
import struct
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
    --porcelain --show-toplevel --count --api-key --end-of-options --exclude-dir --force-with-lease""".split())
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


# ---- consistency with SERVER_PROMPT.md v4 (added by kit_round2_fix, 2026-12-07; trading/results/kit_round2_fix.md)
# Each rule: (name, regex that must NOT occur in the documents other than the prompt, outside the runbook's changelog).
FORBIDDEN = [
    ("root option (prompt rule 11)", r"ALLOW_ROOT|sudo -iu|sudo -u trader|case B2|B2:|запускать всё под root|Под root — проще"),
    ("short commit id (prompt rule 10)", r"first 10 characters|its first 10|10 или больше|must start with the id|"
                                         r"starts with the id|<first 10|первые 10 знаков|первых 10 знаков"),
    ("update without the full id (prompt section 8)", r"--pull --to <(?!full|полн)"),
    ("user name command in the inventory (prompt phase 0)", r"`id -un`"),
]


def changelog_span(doc, lines):
    """(first, last) line numbers of the runbook's changelog: history, not instructions."""
    if not doc.endswith("SERVER_RUNBOOK.md"):
        return (0, -1)
    start = next((i for i, l in enumerate(lines, 1) if l.startswith("## 10. Changelog")), 0)
    end = next((i for i, l in enumerate(lines, 1) if i > start and l.startswith("## 11.")), len(lines))
    return (start, end) if start else (0, -1)


def consistency_problems(doc, text):
    out = []
    lines = text.splitlines()
    lo, hi = changelog_span(doc, lines)
    if doc.endswith("SERVER_PROMPT.md"):
        return out
    for n, line in enumerate(lines, 1):
        if lo <= n <= hi:
            continue
        for name, rx in FORBIDDEN:
            if re.search(rx, line):
                out.append((doc, n, "%s: %s" % (name, line.strip()[:110])))
        # every clone of the repository is made without tags (prompt section 5, step 2)
        if re.search(r"git clone(?! --no-tags)[^`]*(?:research\.git|origin)", line) and "--no-tags" not in line:
            out.append((doc, n, "git clone without --no-tags: %s" % line.strip()[:110]))
        # systemctl show / cat only inside a prohibition (prompt phase 0, B3)
        if re.search(r"systemctl (?:show|cat)", line) and not re.search(r"(?i)\bnever\b|\bnot\b|forbid|нельзя|\bне\b",
                                                                         " ".join(lines[max(0, n - 4):n])):
            out.append((doc, n, "systemctl show/cat outside a prohibition: %s" % line.strip()[:110]))
        # --reviewed is the owner's decision: say so next to every mention
        if "--reviewed" in line:
            near = " ".join(lines[max(0, n - 3):n + 2])
            if not re.search(r"(?i)\bowner|владел|\bhis\b|\bhe\b|\bвы\b|\bвас\b", near):
                out.append((doc, n, "--reviewed without the owner's decision nearby: %s" % line.strip()[:110]))
    if doc.endswith("SERVER_RUNBOOK.md"):
        if not lines or not lines[0].startswith("DRAFT"):
            out.append((doc, 1, "the first line must still start with DRAFT"))
        # every pin of the clone is followed by the three checks of prompt section 5, step 3, and check 4 (round 3)
        for n, line in enumerate(lines, 1):
            if "git checkout -B claude/serene-cori-jokmev <" in line and not (lo <= n <= hi):
                block = "\n".join(lines[n:n + 4])
                for check in ("git rev-parse HEAD", "git tag -l",
                              "git merge-base --is-ancestor HEAD refs/remotes/origin/claude/serene-cori-jokmev"):
                    if check not in block:
                        out.append((doc, n, "the pin is not followed by the check: %s" % check))
                if not CHECK4_RE.search("\n".join(lines[n:n + 5])):
                    out.append((doc, n, "the pin is not followed by check 4: verify-commit HEAD with deploy/cloud_signers"))
                if "full commit id" not in line:
                    out.append((doc, n, "the pin does not name the full commit id"))
    return out


# ---- round 3 (trading/results/kit_round3_fix.md): signatures and the cloud's rule R1, across documents ----------
FP_RE = re.compile(r"SHA256:[A-Za-z0-9+/]{43}(?![A-Za-z0-9+/=])")
CHECK4_RE = re.compile(r'git -c gpg\.ssh\.program=ssh-keygen -c gpg\.ssh\.allowedSignersFile="\$PWD/trading/deploy/'
                       r'cloud_signers" verify-commit HEAD')
R1_SENTENCE = "В ветку кода кто-то добавил коммиты не от меня. Сервер не обновляйте, пока мы не разберёмся."
R1_OWNER = "Номер защищает, только пока облачный Claude не принял в ветку чужие коммиты"
SIGNERS = "deploy/cloud_signers"
CODE = "deploy/sync_reports.py"
# round 3, second pass (recheck3_attack B1, recheck3_operator M1/L4)
R1_LAST_ID = "comes ONLY from the owner's chat"
CLONE_KEY_FILE = 'allowedSignersFile="$PWD/trading/deploy/cloud_signers"'
D9_VERSION = "Сервер сейчас на версии"
PROMPT_FULL_ID = "the full id you tell the owner in every update message"
OWNER_FORWARD = "полный номер, на котором сейчас сервер"
CHECK4_FAIL = "run nothing from the clone"


def key_blobs(text):
    """The base64 texts of the public keys of an allowed-signers text."""
    out = []
    for line in text.splitlines():
        toks = line.split()
        if toks and not toks[0].startswith("#"):
            out += [toks[i + 1] for i, t in enumerate(toks[:-1]) if t.startswith(("ssh-", "ecdsa-", "sk-"))][:1]
    return out


def check4_paragraphs(text):
    """(line number, the 12 lines from a 'Check 4, the signature' line on)."""
    lines = text.splitlines()
    return [(n, "\n".join(lines[n - 1:n + 11])) for n, l in enumerate(lines, 1) if "Check 4, the signature" in l]


def key_fingerprints(text):
    """SHA256 fingerprints of the public keys of an allowed-signers text, computed from the keys themselves."""
    out = []
    for line in text.splitlines():
        toks = line.split()
        if not toks or toks[0].startswith("#"):
            continue
        for i, t in enumerate(toks[:-1]):
            if t.startswith(("ssh-", "ecdsa-", "sk-")):
                try:
                    blob = base64.b64decode(toks[i + 1], validate=True)
                    n = struct.unpack(">I", blob[:4])[0]
                    if blob[4:4 + n].decode("ascii") != t:
                        break
                except (ValueError, struct.error, UnicodeError):
                    break
                out.append("SHA256:" + base64.b64encode(hashlib.sha256(blob).digest()).decode().rstrip("="))
                break
    return out


def flat(text):
    return " ".join(text.replace("«", " ").replace("»", " ").split())


def cross_problems(texts):
    """texts: {path relative to trading/: text}. Rules that need more than one document."""
    out = []
    signers = texts.get(SIGNERS)
    if signers is None:
        return [(SIGNERS, 0, "the file of the pinned cloud key is missing")]
    keys = key_fingerprints(signers)
    if len(keys) != 1:
        out.append((SIGNERS, 0, "deploy/cloud_signers must pin exactly one key (found %d)" % len(keys)))
    fp = keys[0] if keys else None
    for doc, text in sorted(texts.items()):
        for n, line in enumerate(text.splitlines(), 1):
            for m in FP_RE.finditer(line):
                if fp and m.group(0) != fp:
                    out.append((doc, n, "fingerprint %s... differs from the key in deploy/cloud_signers" % m.group(0)[:16]))
    for doc in (SIGNERS, "deploy/SERVER_PROMPT.md", "deploy/SERVER_RUNBOOK.md", "deploy/inbox/README.md",
                "deploy/OWNER_GUIDE.md"):
        if fp and fp not in texts.get(doc, ""):
            out.append((doc, 0, "the fingerprint of the pinned cloud key is not written here"))
    prompt = texts.get("deploy/SERVER_PROMPT.md", "")
    plines = prompt.splitlines()
    pins = [n for n, l in enumerate(plines, 1) if "git checkout -B claude/serene-cori-jokmev <" in l]
    if not pins:
        out.append(("deploy/SERVER_PROMPT.md", 0, "the prompt has no pin of the clone"))
    for n in pins:
        if not CHECK4_RE.search("\n".join(plines[n:n + 12])):
            out.append(("deploy/SERVER_PROMPT.md", n, "the pin is not followed by check 4: verify-commit HEAD with deploy/cloud_signers"))
    if R1_SENTENCE not in flat(texts.get("deploy/inbox/README.md", "")):
        out.append(("deploy/inbox/README.md", 0, "the cloud rule R1 (its exact sentence for the owner) is missing"))
    if "%G?" not in texts.get("deploy/inbox/README.md", "") or "cloud_signers" not in texts.get("deploy/inbox/README.md", ""):
        out.append(("deploy/inbox/README.md", 0, "the cloud rule R1 does not list the commits with their signatures"))
    if R1_OWNER not in flat(texts.get("deploy/OWNER_GUIDE.md", "")):
        out.append(("deploy/OWNER_GUIDE.md", 0, "the owner sentence of R1 is missing (section 8, risk 1)"))
    if R1_SENTENCE not in flat(prompt) or "inbox/README.md`," not in prompt:
        out.append(("deploy/SERVER_PROMPT.md", 0, "the prompt does not tell the server Claude what the cloud promises (R1)"))
    # round 3, second pass: B1 (the cloud's check holds with a shared key), M1/L4 (a failed check 4 runs nothing)
    inbox = texts.get("deploy/inbox/README.md", "")
    if CLONE_KEY_FILE in inbox:
        out.append(("deploy/inbox/README.md", 0, "the cloud's check reads the key from the clone's file (a merged commit "
                                                 "can change it)"))
    blobs = key_blobs(signers)
    if not blobs or blobs[0] not in inbox:
        out.append(("deploy/inbox/README.md", 0, "the cloud's check does not write out the pinned key of deploy/cloud_signers"))
    if fp and ("grep -v ' G %s$'" % fp) not in inbox:
        out.append(("deploy/inbox/README.md", 0, "the cloud's check has no grep line with the pinned fingerprint"))
    if R1_LAST_ID not in flat(inbox):
        out.append(("deploy/inbox/README.md", 0, "the cloud's check does not take the last id only from the owner's chat"))
    runbook = texts.get("deploy/SERVER_RUNBOOK.md", "")
    d9 = [l for l in runbook.splitlines() if l.startswith("| D9 |")]
    if not d9 or D9_VERSION not in d9[0]:
        out.append(("deploy/SERVER_RUNBOOK.md", 0, "D9 does not tell the owner the server's full version (%s)" % D9_VERSION))
    for doc in ("deploy/SERVER_RUNBOOK.md", "deploy/OWNER_GUIDE.md"):
        if not any(l.startswith("| D11 |") for l in texts.get(doc, "").splitlines()):
            out.append((doc, 0, "D11 (a failed check 4) is missing"))
    if PROMPT_FULL_ID not in flat(prompt):
        out.append(("deploy/SERVER_PROMPT.md", 0, "rule 10 does not name the full id of the update message"))
    if OWNER_FORWARD not in flat(texts.get("deploy/OWNER_GUIDE.md", "")):
        out.append(("deploy/OWNER_GUIDE.md", 0, "the owner is not told to forward the server's full id to the cloud"))
    for doc in ("deploy/SERVER_PROMPT.md", "deploy/SERVER_RUNBOOK.md"):
        paras = check4_paragraphs(texts.get(doc, ""))
        if not paras:
            out.append((doc, 0, "no 'Check 4, the signature' paragraph"))
        for n, para in paras:
            if CHECK4_FAIL not in flat(para) or "phases 0 and 1 only" in flat(para):
                out.append((doc, n, "a failed check 4 must run nothing from the clone (not phases 0 and 1)"))
    code = texts.get(CODE, "")
    m = re.search(r'^PROMPT_FINGERPRINT = "([^"]*)"', code, re.M)
    if fp and (not m or m.group(1) != fp):
        out.append((CODE, 0, "PROMPT_FINGERPRINT is not the key of deploy/cloud_signers"))
    return out


CONTROL = """DRAFT x
echo "ALLOW_ROOT=1" >> deploy/server.env
«Обновил до `<первые 10 знаков>…`»
`python3 deploy/sync_reports.py --pull --to <commit id>`
the id (full id or its first 10 characters)
`git clone https://github.com/optimisationweb1-dot/research.git ~/research-trading`
- for `crontab -l` and `systemctl show`: the same mask
`python3 deploy/sync_reports.py --pull --to <full commit id> --reviewed`
Run `id -un`.
git checkout -B claude/serene-cori-jokmev <commit id>
git rev-parse HEAD
"""


def read_texts():
    texts = {}
    for doc in DOCS + [SIGNERS, CODE]:
        path = os.path.join(TRADING, doc)
        if os.path.exists(path):
            with open(path, encoding="utf-8") as f:
                texts[doc] = f.read()
    return texts


def control():
    """Plant one mistake of every kind in a fake runbook (and, for the round-3 rules, in copies of the real documents
    held in memory): each must be found."""
    found = consistency_problems("deploy/SERVER_RUNBOOK.md", "\n\n\n" + CONTROL)
    kinds = ["root option", "update without the full id", "short commit id", "git clone without --no-tags",
             "systemctl show/cat outside", "--reviewed without", "user name command", "the first line must",
             "not followed by the check: git tag -l", "does not name the full commit id",
             "not followed by check 4"]
    real = read_texts()
    other_fp = "SHA256:" + "Q" * 43

    def planted(doc, change):
        texts = dict(real)
        texts[doc] = change(texts.get(doc, ""))
        return cross_problems(texts)
    plants = [
        ("fingerprint", "differs from the key", planted("deploy/SERVER_RUNBOOK.md", lambda t: t + "\nkey " + other_fp + "\n")),
        ("fingerprint", "not written here", planted("deploy/SERVER_PROMPT.md", lambda t: FP_RE.sub("SHA256:(removed)", t))),
        ("pinned key", "must pin exactly one key", planted(SIGNERS, lambda t: "\n".join(l for l in t.splitlines()
                                                                                         if l.startswith("#")))),
        ("prompt check 4", "not followed by check 4", planted("deploy/SERVER_PROMPT.md",
                                                              lambda t: t.replace("verify-commit HEAD", "log -1"))),
        ("R1 inbox", "cloud rule R1 (its exact sentence", planted("deploy/inbox/README.md",
                                                                  lambda t: t.replace("не от меня", "не мои"))),
        ("R1 owner", "owner sentence of R1", planted("deploy/OWNER_GUIDE.md",
                                                     lambda t: t.replace("Номер защищает, только", "Номер защищает"))),
        ("R1 prompt", "what the cloud promises", planted("deploy/SERVER_PROMPT.md",
                                                         lambda t: re.sub(r"Сервер\s+не\s+обновляйте", "Не обновляйте", t))),
        ("B1 clone key", "reads the key from the clone's file", planted(
            "deploy/inbox/README.md", lambda t: t.replace("allowedSignersFile=/tmp/cloud_signers.pinned", CLONE_KEY_FILE))),
        ("B1 key text", "does not write out the pinned key", planted(
            "deploy/inbox/README.md", lambda t: t.replace("AAAAC3NzaC1lZDI1NTE5", "AAAAC3NzaC1lZDI1NTE6"))),
        ("B1 grep", "no grep line with the pinned fingerprint", planted(
            "deploy/inbox/README.md", lambda t: t.replace("grep -v ' G SHA256:", "grep -v ' SHA256:"))),
        ("B1 last id", "last id only from the owner", planted(
            "deploy/inbox/README.md", lambda t: t.replace(R1_LAST_ID, "comes from the report branch"))),
        ("B1 D9", "D9 does not tell the owner", planted(
            "deploy/SERVER_RUNBOOK.md", lambda t: t.replace(D9_VERSION, "Версия"))),
        ("B1 prompt", "rule 10 does not name the full id", planted(
            "deploy/SERVER_PROMPT.md", lambda t: t.replace(PROMPT_FULL_ID, "the id"))),
        ("B1 owner", "forward the server's full id", planted(
            "deploy/OWNER_GUIDE.md", lambda t: t.replace(OWNER_FORWARD, "номер"))),
        ("M1 check 4", "must run nothing from the clone", planted(
            "deploy/SERVER_PROMPT.md", lambda t: t.replace(CHECK4_FAIL, "do phases 0 and 1 only, then stop", 1))),
        ("L4 D11", "D11 (a failed check 4) is missing", planted(
            "deploy/OWNER_GUIDE.md", lambda t: t.replace("| D11 |", "| D12 |"))),
        ("D9 short id", "short commit id", consistency_problems("deploy/OWNER_GUIDE.md",
                                                               "x\n«Обновил до `<первые 10 знаков>…`»\n")),
        ("code fingerprint", "PROMPT_FINGERPRINT is not the key", planted(
            CODE, lambda t: re.sub(r'^PROMPT_FINGERPRINT = "[^"]*"', 'PROMPT_FINGERPRINT = "%s"' % other_fp, t, flags=re.M))),
    ]
    for _name, kind, problems in plants:
        kinds.append(kind)
        found += [p for p in problems if kind in p[2]]
    missed = [k for k in kinds if not any(k in what for _d, _n, what in found)]
    print("control: %d of %d planted mistakes found%s" % (len(kinds) - len(missed), len(kinds),
                                                         ("; MISSED: " + ", ".join(missed)) if missed else ""))
    return 1 if missed else 0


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
        cons = consistency_problems(doc, text)
        checked += 1
        problems.extend(cons)
    problems.extend(cross_problems(read_texts()))
    checked += 1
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
    if "--control" in sys.argv[1:]:
        sys.exit(control())
    sys.exit(main())
