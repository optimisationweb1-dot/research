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

Since round 4 (trading/results/kit_round4_fix.md, prompt v7, runbook v0.16) also: section 3 of deploy/inbox/README.md
says that no path is harmless (gex_levels.py, a new json.py) instead of listing "what the server runs or loads",
requires a full (not shallow) clone that holds the last id and a command 1 that exits 0 (N1), forbids re-creating a
foreign commit (N2), sells the fingerprint line only as an additional check (N3, also in OWNER_GUIDE, the prompt and
the runbook), calls the longer list cheap but not free (N5) and has the way back after --reviewed (F4); every
gpg.ssh.program in a document is /usr/bin/ssh-keygen (F1); the prompt and the runbook require the fingerprint line of
the first message (F2); 001 says what to do when checks 1-3 fail (F3); the venv check is read-only (F5); install.sh
names the existing empty Telegram lines (F6); the sender's limits for .csv.gz and PNG text are the cloud reader's;
the runbook's newest changelog entry names the prompt's version.

Since round 5 (trading/results/kit_round5_fix.md, prompt v9, runbook v0.18) also: section 3 of deploy/inbox/README.md
forbids running anything of the range before the check and defines one's own commits by the full id seen after one's
own `git commit`, not by the reflog (recheck4_attack_r2 B1-r2); no document calls the shared signing key unknown
(B2-r2); the public repository is named in README, OWNER_GUIDE, SECRETS_POLICY, the prompt and the runbook, D12
exists, and the sync refuses a public repository (exit 9); the first id of a NEW server is only the baseline (README
point 1, prompt, runbook 0.2, OWNER_GUIDE section 2); compiled code, more rule files and skipped outbox files are
handled by the code and named in the documents (N1-N4); the operator items R2-R13 and T1 of recheck4_operator_r2; the
STATUS.md paragraph (if ../STATUS.md exists) names points 0-4, the baseline and the public repository.

Since round 5, second pass (trading/results/kit_round5_fix_r2.md, prompt v10, runbook v0.19) also: section 3 of
deploy/inbox/README.md says that a session has run the hooks of the commit it started on, counts only a session that
started on the last id (known from outside the container) and forbids checking out unaccounted commits (recheck5_attack
B1-r5), OWNER_GUIDE opens the new session on the exact version; the count line «Коммитов: N, файлов: M» (N1-r5); clones
with --no-checkout and nothing read before the pin (N4-r5); the code of N2-r5, N3-r5, the Claude files inside the range,
the -s of the crontab line and of the scheduler's runners; and the operator items S1-S12 of recheck5_operator.

Since round 6 (trading/results/kit_round6_fix.md, prompt v11, runbook v0.20) also: the hooks run from the session's
working folder, which an environment can keep (recheck5_attack_r2 B1-r5r2: the separate environment, the residual
risks in README and OWNER_GUIDE section 8); the cloud's look at hooks and the local git config before the check (N3);
N equals the lines of command 1, no overclaim (N1); --expect N,M in the code and in the documents (N5, R6); the INSIDE
line is never the owner's decision (N2); .gitattributes and .lfsconfig (N4); one's own commits read with git show; the
operator items R1-R12 of recheck5_operator_r2; the probe's own process group; no stale counts.

Since round 7 (trading/results/kit_round7_fix.md, prompt v12, runbook v0.21) also: the INSIDE line is described as the
code works (added or changed inside the range and taken out again or changed back; a Claude Code file in the net change
is the owner's line only after a clean cloud session confirmed it: recheck6_attack N1-r6, recheck6_operator P1); the
report branch as a way in (git-lfs inert, no hooks, exit 10 and D13: N2-r6); the stronger, platform-aware look of point
2 with env -i and /usr/bin/git, -uall, status./filter. keys and type -a (N3-r6, P4); --expect once and checked first
(N4-r6, P8); the operator items P2-P9 of recheck6_operator; the STATUS.md paragraph of round 6.

Since round 8 (trading/results/kit_round8_fix.md, prompt v13, runbook v0.22) also: a .gitignore, any dot name, a link, an
executable or a sub-module on server-sync is exit 10, every report goes into the commit by name and the commit is checked
before the push (REPORT NOT COMPLETE, exit 1: recheck7_attack N1-r7 / E02, E04); the local report branch and its one
command (N2-r7, recheck7_operator P-7); every reading git command of the cloud check through env -i and /usr/bin/git, git
show --no-textconv --no-ext-diff, the global git config in the look with the platform's own lines, the platform's
GIT_CONFIG_KEY/VALUE_0..2, ls through type -a (N3-r7 / E08, P-5, P-8); --to once, only 0,0 at the id, --no-push after D13
(N4-r7); P-1, P-2, P-6, P-9; a rewritten report branch names what it lost; the STATUS.md paragraph of e2b954c.

Since round 9 (trading/results/kit_round9_fix.md, prompt v14, runbook v0.23) also: a name on server-sync that git refuses
(git~1, an HFS-ignorable .git, over 255 bytes), any path git's own check refuses, and a failed checkout of a report-branch
commit that git refuses are exit 10 with D13 (recheck8_attack N1-r8); a delivered reply keeps its task answered, with a
WARNING (N2-r8); the local command with --force --force, the stale 'initializing' lock, the expected 'is not a working
tree' (N3-r8, recheck8_operator P-3); outbox files move only with the bytes that were sent (N4-r8); names that are not
UTF-8 are skipped (N5-r8); fetch first and push only if the new id is not on origin (P-1), gc.auto=0 (P-4), exit 1 goes
to the owner (P-5), the order after the owner's removal (P-6); the STATUS.md paragraph and public-repo item of 8f052f3.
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
    --porcelain --show-toplevel --count --api-key --end-of-options --exclude-dir --force-with-lease --squash
    --unshallow --is-shallow-repository --diff-filter --no-checkout --no-renames --local --ignored --global --system
    --no-textconv --no-ext-diff --literal-pathspecs""".split())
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
CHECK4_RE = re.compile(r'git -c gpg\.ssh\.program=/usr/bin/ssh-keygen -c gpg\.ssh\.allowedSignersFile="\$PWD/trading/'
                       r'deploy/cloud_signers" verify-commit HEAD')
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
# round 4 (recheck3_attack_r2 B2, N1-N5; recheck3_operator_r2 F1-F6; the cloud reader's limits)
INSTALL = "deploy/install.sh"
READER = "tools/server_reports.py"
NO_PATH = "No path is harmless"
OLD_LIST = "anything the server runs or loads ("
SHALLOW = "--is-shallow-repository"
HAS_LAST = "cat-file -e <last id>^{commit}"
CMD1_EXIT = "Command 1 must exit 0 and list at least the new id"
NO_RECREATE = "Never re-create a commit you did not make"
LONGER_LIST = "point 3 would apply to every one of them"   # round 5: was "point 3 applies to every commit in it"
WAY_BACK = "rebuild from the last id BEFORE that commit"
ADDITIONAL = "It is an additional check"
OWNER_ADDITIONAL = "Отпечаток — дополнительная сверка"
OWNER_OVERSOLD = "а строку из чата облачного Claude — нет"
OVERSOLD = ("are what make it independent", "What makes it independent there is the owner's fingerprint line")
OWNER_PROMPT_CHAT = "Лучше всего попросите облачного Claude прислать этот текст в чат"
OWNER_NO_WAY_BACK = "назад не откатывается"
GPG_PROGRAM_RE = re.compile(r"gpg\.ssh\.program=(?!/usr/bin/ssh-keygen(?![\w/.-]))\S*")
KEYGEN_ABS = "never point `gpg.ssh.program` at a relative name"
FP_REQUIRED = {"deploy/SERVER_PROMPT.md": "but no line «Отпечаток ключа облака», ask him for it",
               "deploy/SERVER_RUNBOOK.md": "without that line: ask him for it"}
FP_OPTIONAL = ("if the owner's message carries a line", "if the owner's first message carries one")
D9_FP_ASK = "Пришлите, пожалуйста, ещё строку „Отпечаток ключа облака"
FIRST_CHECKS = "checks 1 to 3, stop and tell the owner which check failed"
VENV_CHECK = 'python3 -c "import venv, ensurepip"'
VENV_OLD = "is `python3 -m venv` usable"
TELEGRAM_LINES = "existing empty lines TELEGRAM_BOT_TOKEN= and"
# round 4, second pass (recheck4_attack B1, N1-N3; recheck4_operator G1-G8; trading/results/kit_round4_fix_r2.md)
B1_CODE = "STOP: --reviewed does not apply to the signature lines above"
B1_NEVER = "`--reviewed` never applies to a commit that is not signed by a pinned key"
B1_D9 = "это обновление невозможно, что бы ни ответил облачный Claude"
B1_D9_OLD = "Обновлять до `<номер>`, только если он подтвердит. Решаете вы."
B1_OWNER = "сервер такое обновление не примет вообще"
B1_ANCHOR = "git show --no-textconv --no-ext-diff <last id>:trading/deploy/inbox/README.md"   # round 8: E08
B1_ANSWER = "the answer is always не обновляйте : the server refuses such an update anyway"
B1_EVIDENCE = "at or before the last id"
B1_OLD_WIP = "the orchestrator's WIP commit of a named agent"
OWNER_ANCHOR = "Проверь по `trading/deploy/inbox/README.md` версии"
CHECK4B = "| sort | uniq -c"
CHECK4B_COUNT = "git rev-list --count HEAD"
NEW_TOP = "NEW top-level name in `trading/`"
RULES_NOTE = "NOTE: this update changes the server Claude's own rules"
REWRITTEN = "does not contain the version this checkout runs"
G1_RUNBOOK = ("NEW unprivileged user", "never as root", "revoke what that user could read")
G1_README = "installs again as a NEW user"
G1_OLD_README = "the owner starts a fresh clone at the new id"
G1_OLD_D9 = "новая папка по новому номеру"
G1_OWNER = "под новым пользователем по новому номеру"
G4_BASELINE = "the first id is ONLY the baseline"      # round 5: was "agree on a baseline commit" (G4 decided)
G5_FIRST = "If you have made no commit in this session, judge the range under point 3 first"   # round 5 r2 (S3)
G6_PUSHED = "merge-base --is-ancestor <new id>"
G7_WOULD_NOT = "WOULD NOT BE SENT"
G8_REPEATS = "until then every sync repeats the warning"
# round 5 (recheck4_attack_r2 B1-r2, B2-r2, N1-N7; recheck4_operator_r2 R1-R13, T1; the public repository; the baseline)
TICK = "deploy/tick.py"
STATUS = "../STATUS.md"
R5_RUN_NOTHING = "Run nothing of the range before points 2 to 4 are done"
R5_NEW_SESSION = "a NEW cloud session, started on the full last id"   # round 5 r2 (B1-r5): was "... in a fresh clone"
R5_OWN = "whose FULL id you saw in this chat right after your own `git commit`"
R5_OLD_OWN = ("shows as `commit:`", "`git reflog` of this clone shows as")
R5_KEY_FACT = {"deploy/inbox/README.md": "the key IS shared by all Claude Code cloud sessions",
               "deploy/OWNER_GUIDE.md": "Этот ключ общий для всех облачных сессий Claude Code",
               "deploy/SECRETS_POLICY.md": "этот ключ общий для всех облачных сессий Claude Code (проверено 07.12.2026)",
               "deploy/SERVER_PROMPT.md": "This key is shared by all Claude Code cloud sessions",
               "deploy/SERVER_RUNBOOK.md": "That key is shared by all Claude Code cloud sessions",
               "deploy/sync_reports.py": "(it is: checked 2026-12-07"}
R5_KEY_UNKNOWN_RE = re.compile(r"(?i)not known \(|is not known, so|(?-i:is NOT known)|не известно|key may be shared|if it is "
                               r"shared|если (?:он|ключ) общий|общий ли (?:этот )?ключ|With a signing key shared by all "
                               r"cloud sessions \(not known\)|Whether this key is used by")
R5_PUBLIC = {"deploy/inbox/README.md": "This repository is public",
             "deploy/OWNER_GUIDE.md": "Репозиторий сейчас публичный",
             "deploy/SECRETS_POLICY.md": "Репозиторий сейчас публичный",
             "deploy/SERVER_PROMPT.md": "The repository is PUBLIC",
             "deploy/SERVER_RUNBOOK.md": "The repository is public"}
R5_VISIBILITY = "Change visibility"
R5_OPT_IN = "ALLOW_PUBLIC_REPORTS=yes"
R5_CODE_PUBLIC = ("EXIT_PUBLIC = 9", 'PUBLIC_PROBE_BASE = "https://github.com/"', '"GIT_CONFIG_GLOBAL": os.devnull',
                  '"-c", "credential.helper="', "9   NOT SENT")
R5_LOCAL_ONLY = {"deploy/SERVER_PROMPT.md": "are then kept on this server only",
                 "deploy/SERVER_RUNBOOK.md": "keep the reports of phases 0 and 1 on this server"}
R5_EXIT9 = "9 NOT SENT"
R5_BASELINE = {"deploy/inbox/README.md": "the first id is ONLY the baseline",
               "deploy/SERVER_PROMPT.md": "a new cloud session cannot give a first id",
               "deploy/SERVER_RUNBOOK.md": "The first id of a NEW server is only the baseline",
               "deploy/OWNER_GUIDE.md": "первый номер — только «базовая версия»"}
R5_BASELINE_NO_SELF = "A new cloud session cannot produce a first id on its own"
R5_BASELINE_AUDIT = "baseline_audit.md"
R5_BASELINE_OLD = "проверить: the orchestrator decides the baseline"
R5_POINT0 = "which already holds this point 0"
R5_COMPILED = {"deploy/inbox/README.md": "every compiled file (`.pyc`, anything in `__pycache__/`, `.so`",
               "deploy/SERVER_PROMPT.md": "any compiled file (`.pyc`, `__pycache__/`, `.so`)",
               "deploy/SERVER_RUNBOOK.md": "adds or changes compiled Python code anywhere"}
R5_CODE_COMPILED = ("def compiled_code(", "compiled Python code (bytecode or an extension module)")
R5_RULE_FILES = ('"deploy/inbox/README.md", "deploy/ZHAO_AUDIT.md"', "own rules or procedures")
R5_SKIPPED = "skipped as files being written"
R5_SPLIT = "never by bytes or lines"
R5_RULESET = "Rulesets"
R5_D9 = ("PYTHONNOUSERSITE=1 bash deploy/install.sh --uninstall", "crontab through MASK-ALL",
         "Never advise `userdel` of a user that runs the old bot", "opens a NEW Claude session there",
         "Replies and reports the old installation sent after the foreign code ran are untrusted")
R5_D9_OLD = "then look at that user's `crontab -l` and its processes yourself"
R5_OWNER_D9 = "решайте с администратором"
R5_PUSH_MERGE = ("If git refuses the push, do not merge and do not push yet",
                 "never push a merge that brings a commit you cannot account for")
R5_RECOVERY = ("Treat every reply and report that the old installation sent", "supersedes: NNN",
               "The new installation is a NEW server for point 1")
R5_SAME_CHAT = {"deploy/OWNER_GUIDE.md": "Спрашивайте в том же чате, где облачный Claude делал эту работу",
                "deploy/inbox/README.md": "Спросите в том чате, где делалась эта работа"}
R5_CHECKS_4B = {"deploy/inbox/001-first-contact.md": "checks 1 to 4b of", "deploy/SERVER_RUNBOOK.md": "brought, checks 1 to 4b)"}
R5_FOUR_CHECKS = "the four checks"
R5_TICK = '"PYTHONNOUSERSITE": "1"'
R5_T1 = 'JSON_SEP = r"\\\\+/"'
R5_STATUS = ("пункты 0–4", "базовый коммит", "публичный")
# round 5, second pass (recheck5_attack B1-r5, N1-N6; recheck5_operator S1-S12; trading/results/kit_round5_fix_r2.md)
R6_HOOKS = ("the platform runs the SessionStart hooks of `.claude/settings.json` in the session's working folder",
            "So a session's check counts only if the session STARTED on a commit",
            "never check out, pull, merge, rebase or cherry-pick a commit you have not accounted for",
            "started on the full last id (not on a branch tip", "Know that commit from outside this container")
R6_HOOKS_OLD = "does points 0 to 4 in a fresh clone without running anything of the range"
R6_OWNER_NEW_SESSION = "на точной версии сервера"
R6_CODE = {"transient": ("def transient_risks(", "INSIDE this range"), "timeout": ("def descendants(", "http.lowSpeedTime"),
           "push urls": ("def push_urls(", '"get-url", "--push", "--all"'), "queued": ("unless the sync answers exit 9",)}
R6_INSIDE = "INSIDE the range"
R6_COUNT_LINE = "Коммитов: N, файлов: M"
R6_COUNT = {"deploy/inbox/README.md": ("rev-list --count <last id>..<new id>", R6_COUNT_LINE),
            "deploy/SERVER_PROMPT.md": ("git rev-list --count HEAD..<full commit id>", R6_COUNT_LINE),
            "deploy/SERVER_RUNBOOK.md": ("git rev-list --count HEAD..<full commit id>", R6_COUNT_LINE),
            "deploy/OWNER_GUIDE.md": (R6_COUNT_LINE,)}
R6_COUNT_D9 = "Коммитов: …, файлов: …"
R6_NO_CHECKOUT = "--no-checkout"
R6_READ_NOTHING = {"deploy/SERVER_PROMPT.md": "read nothing of the clone",
                   "deploy/SERVER_RUNBOOK.md": "you read nothing of the clone and run nothing from it"}
R6_READ_OLD = ("Reading files meanwhile is fine", "Until you have the full id you may read files")
R6_NET = "The list judges the NET change of the range"
R6_S1 = {"deploy/inbox/README.md": "If the chat where the kit was built can no longer be used",
         "deploy/OWNER_GUIDE.md": "не удаляйте чат, где делался набор"}
R6_S2 = {"deploy/SERVER_PROMPT.md": "while D12 is open the job `sync_reports` ends with exit 9",
         "deploy/SERVER_RUNBOOK.md": "after five runs FAILING x5"}
R6_S3 = ("never commit only to run this check", "if you have made none yet, make the commit")
R6_S4 = "For the baseline itself point 2 runs on the whole history"
R6_S5 = {"deploy/SERVER_RUNBOOK.md": "If an earlier (Б) wrote", "deploy/OWNER_GUIDE.md": "понадобится ключ доступа (D3)"}
R6_S6 = "it does not repeat the Zhao audit"
R6_S7 = {INSTALL: ("-s deploy/tick.py", "export PYTHONNOUSERSITE=1"), TICK: ('"-s", self.script',),
         "deploy/SERVER_RUNBOOK.md": ("start every kit command of the old user with `PYTHONNOUSERSITE=1`",)}
R6_S9 = {"deploy/inbox/README.md": "superseded by", "deploy/headless/INBOX_MODE_PROMPT.md": "superseded by"}
R6_S10 = "ask the owner for one export per month"
R6_S11 = "a git error, an SSH remote outside github.com"
R6_S12 = {"deploy/SERVER_PROMPT.md": "70 of 70", "deploy/SERVER_RUNBOOK.md": "70 of 70", "deploy/inbox/README.md": "381 588"}
# round 6 (recheck5_attack_r2 B1-r5r2, N1-N5; recheck5_operator_r2 R1-R12; trading/results/kit_round6_fix.md)
R7_HOOKS_OLD = "`.claude/settings.json` of the commit the session starts on"
R7_KEEP = ("a cloud environment can keep the checkout", "K02", "separate claude.ai environment")
# round 8 (P-8): the hooks listing runs /usr/bin/ls and /usr/bin/grep (was: ls -A .git/hooks | grep -v ...)
R7_LOOK = ("/usr/bin/ls -A .git/hooks | /usr/bin/grep -v '\\.sample$'", "git config --local --list", "`core.fsmonitor`",
           "`core.hooksPath`",
           # round 7 (N3-r6): the look now runs with env -i, /usr/bin/git and -uall
           "git -c core.fsmonitor=false status --porcelain --ignored -uall -- .claude CLAUDE.local.md .mcp.json")
R7_PRINTF_FIRST = "run the `printf` line of the block below first"
R7_N_LINES = "N must equal the number of lines command 1 printed"
R7_OVERCLAIM = "a commit or a file that was hidden from your git shows there"
R7_EXPECT = {"deploy/inbox/README.md": "--pull --to <full commit id> --expect N,M",
             "deploy/SERVER_PROMPT.md": "--pull --to <full commit id> --expect N,M",
             "deploy/SERVER_RUNBOOK.md": "--pull --to <full commit id> --expect N,M"}
R7_OWN_NUMBERS = {"deploy/SERVER_PROMPT.md": "never numbers you counted yourself",
                  "deploy/SERVER_RUNBOOK.md": "never numbers you counted yourself"}
R7_CODE = {"expect": ("def check_counts(", 'p.add_argument("--expect"', "STOP: the counts differ"),
           "inside": ("INSIDE_STOP", "raise SyncError(EXIT_PULL_REFUSED, INSIDE_STOP)",
                      "Do not update: the cloud session that gave this id may have run that file itself"),
           "lfs": ('".gitattributes":', '".lfsconfig":'),
           "group": ("own_group=True", "os.killpg(", "start_new_session=bool(own_group)")}
R7_CODE_OLD = "Ask the cloud session which commit that is and why"
R7_INSIDE_README = "and for «Число коммитов или файлов не совпадает с облаком»"
R7_INSIDE_OWNER = "Исключение: строка со словами «added or changed by a commit INSIDE this range»"
R7_INSIDE_D9 = "Не спрашивайте ту сессию"
R7_OWN_SHOW = "Read your own commits too"
R7_LFS_README = "`.gitmodules`, `.gitattributes`, `.lfsconfig` and"
R7_R1 = {"deploy/inbox/README.md": "A work session that the owner opened on a branch",
         "deploy/OWNER_GUIDE.md": "Сессия, открытая на ветке (обычный способ), номера не даст даже для своей работы"}
R7_R2 = "only this phrase, unless point 2 found code left in the clone"
R7_R3 = ("never a branch tip after the baseline", "is the one exception")
R7_R4 = {"deploy/inbox/README.md": "if the server already runs the foreign commit, on the last id before it",
         "deploy/OWNER_GUIDE.md": "если чужой код уже работал на сервере — на последней версии до него"}
R7_R5 = {"deploy/SERVER_RUNBOOK.md": "it is the last run of that code, not a clean stop",
         "deploy/OWNER_GUIDE.md": "эта остановка сама запускает программу из скомпрометированной папки"}
R7_R8 = ("# SHARED (checked 2026-12-07", "# NOT KNOWN")
R7_R9 = "and `--pull` with exit 5"
R7_R10 = {"deploy/SERVER_PROMPT.md": "holds the instructions of the owner's research project, not rules for this server",
          "deploy/SERVER_RUNBOOK.md": "holds the instructions of the owner's research project, not rules for this server",
          "deploy/headless/INBOX_MODE_PROMPT.md": "holds the instructions of the owner's research project"}
R7_R11 = "skip it, `tick.py` belongs to the kit user"
R7_RESIDUAL = {"deploy/inbox/README.md": ("What this does not protect against", "(a) somebody with push access",
                                          "(b) Somebody who is root or the kit user", "(c) The owner bringing",
                                          "(d) A stolen GitHub account", "two-factor login on GitHub",
                                          "deploy keys", "separate claude.ai environment", "keeping the chat where",
                                          "the baseline id saved"),
               "deploy/OWNER_GUIDE.md": ("От чего набор НЕ защищает", "(а) Кто-то с доступом на запись",
                                         "(б) Кто-то, у кого уже есть root", "(в) Вы сами приносите",
                                         "(г) Взлом вашего аккаунта GitHub", "двухфакторный вход в GitHub",
                                         "Deploy keys", "отдельная среда claude.ai", "не удалять чат",
                                         "сохранить у себя номер базовой версии")}
R7_OWNER_ENV = "в отдельной среде (environment) claude.ai, которая нужна только для таких проверок"
R7_STALE = {"deploy/SERVER_RUNBOOK.md": "70 G SHA256", SIGNERS: "(58)"}
R7_STATUS = ("Номер должна проверить новая сессия", "INSIDE this range", "Коммитов: N, файлов: M",
             "в отдельной среде")
# round 7 (recheck6_attack N1-r6..N4-r6; recheck6_operator P1-P9; trading/results/kit_round7_fix.md)
R8_OVERCLAIM_RE = re.compile(r"INSIDE the range added or changed(?!,? and a later one took out again)")
R8_CHANGED_BACK = {"deploy/SERVER_PROMPT.md": "took out again or changed back",
                   "deploy/SERVER_RUNBOOK.md": "took out again or changed back",
                   "deploy/inbox/README.md": "took out again or changed back",
                   CODE: "taken out again or changed back"}
R8_README_BLOCK = ("added and removed again INSIDE the range", "a Claude Code file INSIDE the range or other counts")
R8_NET = {"deploy/SERVER_PROMPT.md": "only after a cloud session opened on the full id this server runs (or the chat "
                                     "where the kit was built) confirmed exactly that change",
          "deploy/SERVER_RUNBOOK.md": "only after a cloud session opened on the full id this server runs (or the chat "
                                      "where the kit was built) confirmed exactly that change",
          "deploy/inbox/README.md": "confirm exactly that change to him only if this session can vouch for it under "
                                    "point 3",
          "deploy/OWNER_GUIDE.md": "подтвердил именно это изменение",
          CODE: "confirmed exactly that change"}
R8_CODE = {"lfs": ('env["GIT_LFS_SKIP_SMUDGE"] = "1"', 'env["GIT_LFS_SKIP_PUSH"] = "1"', '"filter.lfs.smudge="',
                   '"filter.lfs.process="', '"filter.lfs.required=false"', "list(GIT_INERT) + list(args)"),
           "hooks": ('"core.hooksPath=" + os.devnull',),
           "tamper": ("EXIT_TAMPERED = 10", "def foreign_report_paths(", "refuse_foreign_report_branch(ctx, remote,",
                      "def refuse_foreign_report_branch(ctx, remote, local):", "    10  TAMPERING?"),   # round 8: one call
           "outbox": ("is never sent; rename it",),
           "expect": ("def single_expect(", 'action="append"', "--expect was given", "parse_expect(expect)\n    ctx = Ctx()")}
R8_EXIT10 = {"deploy/SERVER_PROMPT.md": "If the sync ends with exit 10",
             "deploy/SERVER_RUNBOOK.md": "10 `TAMPERING?`",
             "deploy/inbox/README.md": "exit 10 = TAMPERING?",
             "deploy/OWNER_GUIDE.md": "код 10",
             "deploy/headless/INBOX_MODE_PROMPT.md": "If it exits 10"}
R8_N2_TEXT = {"deploy/inbox/README.md": "never checks out a commit of it that holds a file the server does not write itself",
              "deploy/OWNER_GUIDE.md": "Такой человек может и положить в `server-sync` свои файлы",
              "deploy/SERVER_RUNBOOK.md": "asked no LFS server"}
R8_LOOK = ("at the start of the session and again now, before the push",
           "the look finds a leftover, it does not keep it from running once",
           "/usr/bin/env | /usr/bin/grep -E '^(GIT_|PATH=)'", "type -a git env grep ls ssh-keygen",   # ls: round 8, P-8
           "env -i PATH=/usr/bin:/bin /usr/bin/git config --local --list", "`status.` or `filter.` line",
           "env -i PATH=/usr/bin:/bin /usr/bin/git -c core.fsmonitor=false status --porcelain --ignored -uall",
           "GIT_CONFIG_COUNT=3", "credential.interactive", "can hide from it and from `git show`")
R8_LOOK_OLD = ("catches a leftover that does not run as root", "before any other git command (`git status` already runs")
R8_COUNT_NO_LINE = "refuses the update without that line or on any difference"
R8_EXPECT_DOCS = {"deploy/SERVER_PROMPT.md": ("`--expect` only once", "also when your checkout is already at that id"),
                  "deploy/SERVER_RUNBOOK.md": ("`--expect` given twice", "also when your checkout is already at the id"),
                  "deploy/inbox/README.md": ("given once",)}
R8_P2 = {"deploy/OWNER_GUIDE.md": "Если прежний чат был открыт на ветке и сам отвечает «Номер должна проверить новая "
                                  "сессия», его работа на сервер не попадёт",
         "deploy/inbox/README.md": "if that chat was opened on the server's full id (or it is the chat where the kit was "
                                   "built)"}
R8_P3 = {"deploy/inbox/README.md": ("an id that another chat checked does not count",
                                    "an id that this same chat derived from the baseline"),
         "deploy/SERVER_RUNBOOK.md": ("The order: (a) the first id comes from the chat where the kit was built",),
         "deploy/OWNER_GUIDE.md": ("сначала первый номер от чата, где делался набор",)}
R8_P3_OLD = "(an id that itself descends from the baseline through such checks)"
R8_P5 = {"deploy/SERVER_RUNBOOK.md": "A minute after the uninstall, from your home folder (cd ~; your own shell and its "
                                     "commands are not leftovers",
         "deploy/OWNER_GUIDE.md": "примерно через минуту после неё"}
R8_P6 = "After `CLAUDE_BIN` is set in `deploy/server.env`"
R8_P7 = {"deploy/inbox/README.md": "A first id needs no line «Коммитов: N, файлов: M»",
         "deploy/SERVER_PROMPT.md": "A first id comes without the count line",
         "deploy/SERVER_RUNBOOK.md": "A first id comes without the count line",
         "deploy/OWNER_GUIDE.md": "для первого номера нет и не нужно"}
R8_P9 = ("update it only when `git rev-parse HEAD` there prints the same full id as in the kit",
         "and the same two commands (`--pull`, then `--pull --to <full commit id> --expect N,M`, the same numbers) in the "
         "workbench")
# round 8 (recheck7_attack N1-r7..N4-r7 / E02, E04, E05, E07, E08; recheck7_operator P-1..P-9; kit_round8_fix.md)
R9_LOCAL_CMD = ("git -c core.hooksPath=/dev/null worktree remove --force --force live/state/_sync/worktree; "   # round 9
                "git -c core.hooksPath=/dev/null worktree prune; git -c core.hooksPath=/dev/null branch -D server-sync")
R9_CODE = {"dot names": ('REPORT_FILE_MODE = "100644"', 'any(p.startswith(".") or git_refuses_name(p) for p in parts)',
                         'if name.startswith(".") or not name.endswith(".log")'),
           "add by name": ("def stage_report_paths(", '"--literal-pathspecs", "add", "--force"',
                           "stage_report_paths(wg, getattr(ctx, \"expected_blobs\", {}).keys())"),
           "commit check": ("def report_commit_gaps(", "check_report_commit(ctx, wg)", "REPORT NOT COMPLETE",
                            "ctx.expected_blobs = sent_blobs"),
           "local branch": ("LOCAL_REPORT_BRANCH_FIX = (", "removing the branch on GitHub does not clear the local report "
                            "branch", "a --no-push run asks GitHub nothing"),
           "to once": ("def single_to(", "--to was given", "if want != (0, 0):", 'p.add_argument("--to", metavar="COMMIT", '
                       'action="append",'),
           "rewritten": ("def lost_report_paths(", "not on the remote branch any more"),
           "links": ("a link of the branch never gets here",)}
R9_CODE_OLD = ("nothing is lost: the reports are rebuilt from the server state",
               "Symbolic links under\n# server_reports/ are removed after the checkout by purge_links()")
R9_EXIT10_DOTS = {"deploy/SERVER_PROMPT.md": "`.gitignore`, any other name that starts with a dot, a symbolic link",
                  "deploy/SERVER_RUNBOOK.md": "any name that starts with a dot anywhere, such as `.gitignore`",
                  "deploy/inbox/README.md": "also a .gitignore, any name that starts with a dot or a link",
                  "deploy/OWNER_GUIDE.md": "(в том числе `.gitignore`, любое имя с точкой, ссылка)",
                  CODE: "any name that starts with a dot anywhere (.gitignore,"}
R9_INCOMPLETE = {"deploy/SERVER_PROMPT.md": "exit 1 and `REPORT NOT COMPLETE`",
                 "deploy/SERVER_RUNBOOK.md": "`ERROR: REPORT NOT COMPLETE: the report commit ... lacks N file(s)",
                 "deploy/inbox/README.md": "exit 1 with REPORT NOT COMPLETE",
                 "deploy/headless/INBOX_MODE_PROMPT.md": "exits 1 (`REPORT NOT COMPLETE`",
                 CODE: "Also \"REPORT NOT COMPLETE\": the report commit lacks"}
R9_LOCAL_DOCS = {"deploy/SERVER_PROMPT.md": "When the line names the LOCAL report branch, removing the branch on GitHub "
                                            "does not clear it",
                 "deploy/OWNER_GUIDE.md": "удаление на GitHub её не исправит"}
R9_P7_OLD = "is the same case: tell the owner and wait for the cloud session"
R9_NOPUSH = {"deploy/SERVER_RUNBOOK.md": "a `--no-push` run asks GitHub nothing", CODE: "a --no-push run asks GitHub nothing"}
R9_TO = {"deploy/SERVER_PROMPT.md": "At that id only `--expect 0,0` is \"nothing to do\"",
         "deploy/SERVER_RUNBOOK.md": "`--to` given twice", "deploy/inbox/README.md": "--to once too",
         CODE: "only 0,0 is \"nothing to do\""}
R9_ENV_RULE = ("runs as `env -i PATH=/usr/bin:/bin /usr/bin/git …`, and `git show` always with `--no-textconv "
               "--no-ext-diff`", "Only `git fetch`, `git push` and your own `git commit` run in the session's own "
               "environment")
R9_LOOK = ("type -a git env grep ls ssh-keygen", "env -i PATH=/usr/bin:/bin HOME=/root /usr/bin/git config --global --list",
           "`push.negotiate=true`", "`safe.directory=*`", "`gpg.ssh.program` set to `/tmp/code-sign`",
           "/usr/bin/ls -A .git/hooks | /usr/bin/grep -v '\\.sample$'", "GIT_CONFIG_KEY_0=credential.interactive",
           "GIT_CONFIG_VALUE_2=ssh://git@github.com/", "GIT_CONFIG_COUNT above 3")
R9_LOOK_OLD = ("any other `GIT_*` variable or `GIT_CONFIG_KEY_*` is unexpected", "type -a git env grep ssh-keygen")
R9_SIGNERS_LINE = "gpg.ssh.allowedSignersFile="
R9_ENV_GIT = "env -i PATH=/usr/bin:/bin /usr/bin/git"
R9_P1 = {"deploy/inbox/README.md": ("does that work again from the owner's description",
                                    "never by copying the old chat's diff",
                                    "the password change of the recovery is not needed"),
         "deploy/OWNER_GUIDE.md": ("по вашему описанию задачи, а не копирует из старого чата",
                                   "Пароль GitHub в этом случае менять не нужно")}
R9_P1_OLD = "a session opened on the server's full id redoes it"
R9_P2 = "check whether the new id is already on the remote branch"      # round 9 (P-1): was "If the new id is already ..."
R9_P2b = "push nothing; commits on the remote branch after the new id are not in this range"
R9_P6 = "a session that started on the last id the server runs or an older id it ran"
R9_P6_OLD = "a new session is started on the last id the server runs"
R9_P9 = "With the id (not with the first id of a NEW server, point 1)"
R9_REWRITE_DOC = "replaced by a history that does not hold this clone's"
R9_STATUS = ("env -i PATH=/usr/bin:/bin HOME=/root /usr/bin/git config --global --list", "--no-textconv --no-ext-diff",
             "type -a git env grep ls ssh-keygen", "если есть — push не нужен",          # round 9: STATUS of 8f052f3
             "кроме первого номера нового сервера", "по описанию владельца, не копируя diff того чата", ".gitignore",
             "имя с точкой или ссылку")
R8_STATUS = ("env -i PATH=/usr/bin:/bin /usr/bin/git", "-uall", "--expect N,M", "если этот чат открыт на номере сервера",
             "на диск не раскрывает", "Свои коммиты сессия тоже читает")   # round 8: STATUS of e2b954c
# round 9 (recheck8_attack N1-r8..N6-r8; recheck8_operator P-1..P-8; STATUS 8f052f3; kit_round9_fix.md)
R10_CODE = {"names git refuses": ("def git_refuses_name(", 'NTFS_DOTGIT_RE = re.compile(r"(?i)^(?:\\.git|git~[0-9]+)[. ]*(?::|\\Z)")',
                                  "HFS_IGNORABLE_RE = re.compile(", "NAME_MAX_BYTES = 255"),
            "git's own check": ("def commit_git_refuses(", '"-c", "core.protectNTFS=true", "-c", "core.protectHFS=true", '
                                '"read-tree", rev', "line = commit_git_refuses(ctx, rev)"),
            "failed checkout": ("def checkout_failed(", 'raise checkout_failed(ctx, remote, remote, local, rc, err, '
                                'EXIT_INTERNAL, "git reset -q --hard")', 'raise checkout_failed(ctx, head_id, remote, '
                                'local, rc, err, EXIT_INTERNAL, "git reset -q --hard HEAD")',
                                'raise checkout_failed(ctx, local, remote, local, rc, err, EXIT_USAGE, "git worktree add"'),
            "stale lock": ("def unlock_stale_worktree(", "    unlock_stale_worktree(ctx)\n", '.strip() == "initializing"'),
            "delivered reply": ("def delivered_replies(", "def reply_removed_by(", "delivered = delivered_replies(ctx)",
                                "if num in delivered:", "note_sent(ctx, commit, it.rel)"),
            "outbox bytes": ("def outbox_bytes_digest(", "src_sig=hashlib.sha256(data).hexdigest()",
                             "outbox_bytes_digest(f) != it.src_sig", "moved, left = move_outbox(ctx, sent, local)"),
            "not utf-8": ('NOT_UTF8 = "name is not UTF-8"', "if not utf8_name(rel):", "report = text_bytes(report)",
                          '"NOT sent: %s: %s (rename it; the other reports go out)"'),
            "outbox names": ('if report_path_foreign(REPORT_ROOT + "/" + rel):', '"a name the report branch may not hold"')}
R10_CODE_OLD = ("(st.st_size, st.st_mtime_ns) != it.src_sig", "src_sig=(st.st_size, st.st_mtime_ns)",
                "Report this line to the cloud", "\"TAMPERING? %s holds %d file(s)", "does not hold this clone's (")
R10_EXIT10_GIT = {"deploy/SERVER_PROMPT.md": "a name that git refuses to check out such as `git~1`",
                  "deploy/SERVER_RUNBOOK.md": "a name that git refuses to check out such as `git~1`",
                  "deploy/inbox/README.md": "a name git refuses to check out such as `git~1`",
                  "deploy/OWNER_GUIDE.md": "имена, которые git отказывается раскрывать на диске (например `git~1`)",
                  CODE: "or a path that git refuses to check out on some system (git~1"}
R10_P3 = {"deploy/SERVER_PROMPT.md": "if that folder does not exist yet, its first part prints `fatal: ... is not a working "
                                     "tree`: expected, the other two parts still run",
          "deploy/SERVER_RUNBOOK.md": "If that folder does not exist yet, the first part prints `fatal: "
                                      "'live/state/_sync/worktree' is not a working tree`: expected, the other two parts "
                                      "still run",
          CODE: "If that folder never existed, its first part prints \"fatal: 'live/state/_sync/worktree' is not a"}
R10_D13_P3 = "if that folder does not exist yet, the first part prints `fatal: 'live/state/_sync/worktree' is not a working tree`"
R10_P5 = {"deploy/SERVER_PROMPT.md": "Tell the owner the line and ask him to forward it to the cloud session",
          "deploy/SERVER_RUNBOOK.md": "Tell the owner the line and ask him to forward it to the cloud session",
          "deploy/inbox/README.md": "nothing was sent, the outbox stays; tell the owner that line, he forwards",
          "deploy/OWNER_GUIDE.md": "перешлите её облачному Claude как есть",
          "deploy/headless/INBOX_MODE_PROMPT.md": "the next interactive session tells the owner the line",
          CODE: "Tell the owner the line and ask him to forward it"}
R10_P5_OLD = ("Report the line to the cloud session", "report that line to the cloud session",
              "report the line to the cloud session")
R10_P6 = ("After the owner says the branch on GitHub is gone, run", "When the line names both branches, his removal on "
          "GitHub comes first")
R10_P1 = ("First run `git fetch origin` and check whether the new id is already on the remote branch",
          "Otherwise push, run `git fetch origin` and the same command again: it must exit 0",
          "`git fetch origin` first, push only if the id is not on the remote branch yet")
R10_P1_OLD = ("Push first, and check that the new id is on the remote branch", "push first (nothing to push")
R10_P4 = "`gc.auto=0`, which is harmless"
R10_N2 = {"deploy/inbox/README.md": ("Such a person can also delete a reply that the server already delivered",
                                     "A reply this server delivered counts too"),
          "deploy/SERVER_RUNBOOK.md": ("The task stays answered (listed as `SENT`, not PENDING",
                                       "кто-то удалил ответ на задачу `<NNN>`, который сервер уже отправил"),
          "deploy/SERVER_PROMPT.md": ("the task stays answered (it is listed as `SENT`, not PENDING",),
          "deploy/OWNER_GUIDE.md": ("из ветки удалили ответ на задачу, который он уже отправил",),
          "deploy/headless/INBOX_MODE_PROMPT.md": ("lists as `SENT`",),
          CODE: ("a reply this server delivered counts, also if somebody removed",)}
R10_N4 = {"deploy/SERVER_RUNBOOK.md": "a file moves to `outbox_sent` only if it still holds exactly what was sent",
          CODE: "each only if it still holds exactly the bytes that were sent"}
R10_N5 = {"deploy/SERVER_RUNBOOK.md": "`WARNING: NOT sent: name is not UTF-8:", CODE: "\"NOT sent: name is not UTF-8\""}
R10_README_STATUS = ("HOME=/root /usr/bin/git config --global --list", "/usr/bin/ls -A .git/hooks",
                     "`--to` and `--expect` once each; at the server's own id only `0,0`",
                     "removed there by one local command, after the owner's yes", "`REPORT NOT COMPLETE`")
R10_STATUS = ("env -i PATH=/usr/bin:/bin HOME=/root /usr/bin/git config --global --list", "/usr/bin/ls -A .git/hooks",
              "Сначала `git fetch` и проверка, есть ли новый номер на `origin`: если есть — push не нужен",
              "На самом номере сервера подходит только `0,0`; `--to` и `--expect` — по одному разу",
              "копию такой ветки в клоне сервера убирает одна локальная команда D13", "REPORT NOT COMPLETE",
              "может и удалить из `server-sync` уже доставленный ответ")


def key_blobs(text):
    """The base64 texts of the public keys of an allowed-signers text."""
    out = []
    for line in text.splitlines():
        toks = line.split()
        if toks and not toks[0].startswith("#"):
            out += [toks[i + 1] for i, t in enumerate(toks[:-1]) if t.startswith(("ssh-", "ecdsa-", "sk-"))][:1]
    return out


def check4_paragraphs(text):
    """(line number, the 16 lines from a 'Check 4, the signature' line on)."""
    lines = text.splitlines()
    return [(n, "\n".join(lines[n - 1:n + 15])) for n, l in enumerate(lines, 1) if "Check 4, the signature" in l]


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


def ws_sub(text, phrase, repl):
    """Replace `phrase` in `text` also where a line break or several spaces stand between its words (for the
    control: the documents wrap their lines)."""
    return re.sub(r"\s+".join(re.escape(w) for w in phrase.split()), repl, text)


def section(text, start, stop):
    """The lines from the first line starting with `start` up to (not including) the next line starting with `stop`."""
    lines = text.splitlines()
    i = next((n for n, l in enumerate(lines) if l.startswith(start)), None)
    if i is None:
        return ""
    j = next((n for n, l in enumerate(lines) if n > i and l.startswith(stop)), len(lines))
    return "\n".join(lines[i:j])


def newest_changelog_entry(runbook):
    body = section(runbook, "## 10. Changelog", "## 11.")
    entries = re.split(r"\n- (?=v\d)", body)
    return entries[1] if len(entries) > 1 else ""


def reader_limit(text, name):
    m = re.search(r"^%s = (\d+(?: \* \d+)*)(?![\d*])" % name, text or "", re.M)
    if not m:
        return None
    n = 1
    for factor in m.group(1).split("*"):
        n *= int(factor)
    return n


def round4_problems(texts):
    """Round 4 rules (trading/results/kit_round4_fix.md)."""
    out = []
    inbox = texts.get("deploy/inbox/README.md", "")
    s3 = section(inbox, "## 3.", "## 4.")
    fs3 = flat(s3)
    if NO_PATH not in fs3 or "gex_levels.py" not in s3:
        out.append(("deploy/inbox/README.md", 0, "B2: section 3 does not say that no path is harmless (gex_levels.py)"))
    if OLD_LIST in fs3:
        out.append(("deploy/inbox/README.md", 0, "B2: section 3 still lists 'anything the server runs or loads'"))
    if SHALLOW not in s3 or HAS_LAST not in s3 or CMD1_EXIT not in fs3:
        out.append(("deploy/inbox/README.md", 0, "N1: section 3 lets the check pass on a shallow clone or a git error"))
    if NO_RECREATE not in fs3 or "git reflog" not in s3:
        out.append(("deploy/inbox/README.md", 0, "N2: section 3 does not forbid re-creating a foreign commit"))
    if LONGER_LIST not in fs3 or "costs nothing" in fs3:
        out.append(("deploy/inbox/README.md", 0, "N5: section 3 says the whole-history list costs nothing"))
    if WAY_BACK not in fs3:
        out.append(("deploy/inbox/README.md", 0, "F4: section 3 has no way back after a foreign commit taken with --reviewed"))
    if ADDITIONAL not in fs3:
        out.append(("deploy/inbox/README.md", 0, "N3: the fingerprint line is not called an additional check"))
    owner = flat(texts.get("deploy/OWNER_GUIDE.md", ""))
    if OWNER_ADDITIONAL not in owner or OWNER_OVERSOLD in owner:
        out.append(("deploy/OWNER_GUIDE.md", 0, "N3: the fingerprint line is oversold (section 2, step 3)"))
    if OWNER_PROMPT_CHAT not in owner:
        out.append(("deploy/OWNER_GUIDE.md", 0, "N4: the prompt text from the cloud chat is not the first choice"))
    if OWNER_NO_WAY_BACK not in owner:
        out.append(("deploy/OWNER_GUIDE.md", 0, "F4: D9 does not say that the server does not go back"))
    for doc in ("deploy/SERVER_PROMPT.md", "deploy/SERVER_RUNBOOK.md"):
        t = flat(texts.get(doc, ""))
        if any(x in t for x in OVERSOLD):
            out.append((doc, 0, "N3: the fingerprint line is sold as what makes check 4 independent"))
        if flat(FP_REQUIRED[doc]) not in t or any(x in t for x in FP_OPTIONAL):
            out.append((doc, 0, "F2: a full id without the fingerprint line is not asked for"))
        if KEYGEN_ABS not in t:
            out.append((doc, 0, "F1: check 4 does not say to use only /usr/bin/ssh-keygen"))
    for doc in DOCS:
        for n, line in enumerate(texts.get(doc, "").splitlines(), 1):
            m = GPG_PROGRAM_RE.search(line)
            if m:
                out.append((doc, n, "F1: gpg.ssh.program is not the absolute /usr/bin/ssh-keygen: %s" % m.group(0)[:60]))
    runbook = texts.get("deploy/SERVER_RUNBOOK.md", "")
    d9 = [l for l in runbook.splitlines() if l.startswith("| D9 |")]
    if not d9 or D9_FP_ASK not in d9[0]:
        out.append(("deploy/SERVER_RUNBOOK.md", 0, "F2: D9 has no wording to ask for the fingerprint line"))
    if FIRST_CHECKS not in flat(texts.get("deploy/inbox/001-first-contact.md", "")):
        out.append(("deploy/inbox/001-first-contact.md", 0, "F3: point 0 does not say what to do when checks 1 to 3 fail"))
    for doc in ("deploy/SERVER_PROMPT.md", "deploy/inbox/001-first-contact.md"):
        t = texts.get(doc, "")
        if VENV_CHECK not in t or VENV_OLD in t:
            out.append((doc, 0, "F5: the venv check is not the read-only import"))
    if TELEGRAM_LINES not in flat(texts.get(INSTALL, "")):
        out.append((INSTALL, 0, "F6: 'Next steps' does not name the existing empty Telegram lines"))
    code, reader = texts.get(CODE, ""), texts.get(READER)
    if reader is not None:
        for mine, theirs in (("CLOUD_GZ_EXPANDED", "MAX_GZ_EXPANDED"), ("CLOUD_PNG_TEXT", "MAX_PNG_TEXT")):
            a, b = reader_limit(code, mine), reader_limit(reader, theirs)
            if a is None or a != b:
                out.append((CODE, 0, "limit: %s (%s) is not the cloud reader's %s (%s)" % (mine, a, theirs, b)))
    m = re.search(r"^# SERVER PROMPT (v\d+)", texts.get("deploy/SERVER_PROMPT.md", ""), re.M)
    if not m or ("prompt %s." % m.group(1)) not in flat(newest_changelog_entry(runbook)):
        out.append(("deploy/SERVER_RUNBOOK.md", 0, "the newest changelog entry does not name the prompt's version (%s)"
                    % (m.group(1) if m else "?")))
    return out


def round4r2_problems(texts):
    """Round 4, second pass (trading/results/kit_round4_fix_r2.md)."""
    out = []
    code = texts.get(CODE, "")
    prompt, runbook = texts.get("deploy/SERVER_PROMPT.md", ""), texts.get("deploy/SERVER_RUNBOOK.md", "")
    owner, inbox = flat(texts.get("deploy/OWNER_GUIDE.md", "")), texts.get("deploy/inbox/README.md", "")
    s3 = section(inbox, "## 3.", "## 4.")
    fs3 = flat(s3)
    if B1_CODE not in code:
        out.append((CODE, 0, "B1: pull_to does not refuse a signature line with --reviewed"))
    for doc, text in (("deploy/SERVER_PROMPT.md", prompt), ("deploy/SERVER_RUNBOOK.md", runbook)):
        if B1_NEVER not in flat(text):
            out.append((doc, 0, "B1: no sentence that --reviewed never applies to an unsigned commit"))
        if NEW_TOP not in flat(text):
            out.append((doc, 0, "N2: a NEW top-level name in trading/ is not named as REVIEW FIRST"))
        if RULES_NOTE not in flat(text):
            out.append((doc, 0, "N3: the NOTE for a change of the server Claude's own rules is not explained"))
        if REWRITTEN not in flat(text):
            out.append((doc, 0, "G3: the line for a rewritten branch is not explained"))
    for what, phrase in (("N3", RULES_NOTE), ("G3", REWRITTEN)):
        if phrase not in code:
            out.append((CODE, 0, "%s: the code no longer prints the line the documents explain (%s)" % (what, phrase)))
    d9 = [l for l in runbook.splitlines() if l.startswith("| D9 |")]
    d9 = d9[0] if d9 else ""
    if B1_D9 not in d9 or B1_D9_OLD in d9:
        out.append(("deploy/SERVER_RUNBOOK.md", 0, "B1: D9 lets the cloud session's word decide on a signature line"))
    if OWNER_ANCHOR not in d9 or OWNER_ANCHOR not in owner:
        out.append(("deploy/OWNER_GUIDE.md" if OWNER_ANCHOR not in owner else "deploy/SERVER_RUNBOOK.md", 0,
                    "B1: the owner's question does not name the README version to check by"))
    if B1_OWNER not in owner:
        out.append(("deploy/OWNER_GUIDE.md", 0, "B1: section 1 does not say that an unsigned commit is never taken"))
    if B1_ANCHOR not in s3 or flat(B1_ANSWER) not in fs3 or B1_EVIDENCE not in fs3 or B1_OLD_WIP in fs3:
        out.append(("deploy/inbox/README.md", 0, "B1: section 3 is not anchored at the last id, or takes in-range "
                                                 "text as evidence, or has no answer to forwarded signature lines"))
    for doc, text, window in (("deploy/SERVER_PROMPT.md", prompt, 40), ("deploy/SERVER_RUNBOOK.md", runbook, 9)):
        lines = text.splitlines()
        lo, hi = changelog_span(doc, lines)
        pins = [n for n, l in enumerate(lines, 1) if "git checkout -B claude/serene-cori-jokmev <" in l
                and not (lo <= n <= hi)]
        for n in pins:
            block = "\n".join(lines[n:n + window])
            if CHECK4B not in block or CHECK4B_COUNT not in block or "--is-shallow-repository" not in block:
                out.append((doc, n, "N1: the pin is not followed by check 4b (the whole history)"))
    if not all(x in flat(d9) for x in G1_RUNBOOK) or G1_OLD_D9 in d9:
        out.append(("deploy/SERVER_RUNBOOK.md", 0, "G1: D9 recovery is not a new user with the old installation "
                                                   "stopped and the keys revoked"))
    if G1_README not in fs3 or G1_OLD_README in fs3:
        out.append(("deploy/inbox/README.md", 0, "G1: the recovery is a fresh clone of the same user"))
    if G1_OWNER not in owner:
        out.append(("deploy/OWNER_GUIDE.md", 0, "G1: D9 recovery is not a new user"))
    for what, phrase in (("G4", G4_BASELINE), ("G5", G5_FIRST), ("G6", G6_PUSHED)):
        if phrase not in fs3:
            out.append(("deploy/inbox/README.md", 0, "%s: section 3 lacks '%s'" % (what, phrase)))
    if G7_WOULD_NOT not in section(inbox, "## 2.", "## 3."):
        out.append(("deploy/inbox/README.md", 0, "G7: section 2 says exit 0 = clean without the WOULD NOT BE SENT case"))
    if G8_REPEATS not in flat(texts.get("deploy/inbox/001-first-contact.md", "")):
        out.append(("deploy/inbox/001-first-contact.md", 0, "G8: the big .csv.gz is not moved out of the outbox"))
    return out


def round5_problems(texts):
    """Round 5 (trading/results/kit_round5_fix.md)."""
    out = []
    code = texts.get(CODE, "")
    prompt, runbook = texts.get("deploy/SERVER_PROMPT.md", ""), texts.get("deploy/SERVER_RUNBOOK.md", "")
    owner, inbox = flat(texts.get("deploy/OWNER_GUIDE.md", "")), texts.get("deploy/inbox/README.md", "")
    s3 = section(inbox, "## 3.", "## 4.")
    fs3 = flat(s3)
    # B1-r2: run nothing of the range before the check; one's own commits by the full id, not by the reflog
    if R5_RUN_NOTHING not in fs3 or R5_NEW_SESSION not in fs3:
        out.append(("deploy/inbox/README.md", 0, "B1-r2: section 3 does not forbid running the range before the check "
                                                 "(or names no NEW cloud session)"))
    if flat(R5_OWN) not in fs3 or any(x in fs3 for x in R5_OLD_OWN):
        out.append(("deploy/inbox/README.md", 0, "B1-r2: one's own commits are still defined by the reflog"))
    # B2-r2: the shared key is a fact everywhere
    for doc, phrase in R5_KEY_FACT.items():
        text = texts.get(doc, "")
        if flat(phrase) not in flat(text):
            out.append((doc, 0, "B2-r2: the shared signing key is not stated as a fact"))
        for n, line in enumerate(text.splitlines(), 1):
            m = R5_KEY_UNKNOWN_RE.search(line)
            if m and not (doc.endswith("SERVER_RUNBOOK.md") and line.startswith("- v0.1")):
                out.append((doc, n, "B2-r2: the signing key is called unknown: %s" % m.group(0)[:60]))
    # the public repository: documents and code
    for doc, phrase in R5_PUBLIC.items():
        t = flat(texts.get(doc, ""))
        if phrase not in t or R5_VISIBILITY not in t:
            out.append((doc, 0, "public: the public repository and the owner's way to change it are not named"))
    for doc in ("deploy/OWNER_GUIDE.md", "deploy/SERVER_RUNBOOK.md", "deploy/inbox/README.md", "deploy/SERVER_PROMPT.md"):
        if R5_OPT_IN not in texts.get(doc, ""):
            out.append((doc, 0, "public: the owner's opt-in %s is not named" % R5_OPT_IN))
    for doc in ("deploy/SERVER_RUNBOOK.md", "deploy/OWNER_GUIDE.md"):
        if not any(l.startswith("| D12 |") for l in texts.get(doc, "").splitlines()):
            out.append((doc, 0, "public: D12 (the public repository) is missing"))
    for phrase in R5_CODE_PUBLIC:
        if phrase not in code:
            out.append((CODE, 0, "public: the sync does not refuse a public repository anonymously (%s)" % phrase[:40]))
    for doc, phrase in R5_LOCAL_ONLY.items():
        if flat(phrase) not in flat(texts.get(doc, "")):
            out.append((doc, 0, "public: phase 0-1 reports are not kept on the server while the repository is public"))
    if R5_EXIT9 not in flat(runbook):
        out.append(("deploy/SERVER_RUNBOOK.md", 0, "public: exit 9 of the sync is not listed"))
    # the baseline of a NEW server
    for doc, phrase in R5_BASELINE.items():
        if flat(phrase) not in flat(texts.get(doc, "")):
            out.append((doc, 0, "baseline: the first id of a NEW server is not only the baseline"))
    if R5_BASELINE_NO_SELF not in fs3 or R5_BASELINE_AUDIT not in fs3 or R5_BASELINE_OLD in fs3:
        out.append(("deploy/inbox/README.md", 0, "baseline: a new session could still give a first id by itself"))
    if R5_POINT0 not in fs3:
        out.append(("deploy/inbox/README.md", 0, "N6-r2: point 0 does not say that the baseline holds point 0"))
    # N1-N4, N7
    for doc, phrase in R5_COMPILED.items():
        if flat(phrase) not in flat(texts.get(doc, "")):
            out.append((doc, 0, "N1-r2: compiled code (.pyc, __pycache__, .so) is not named"))
    for phrase in R5_CODE_COMPILED:
        if phrase not in code:
            out.append((CODE, 0, "N1-r2: pull_risks does not stop compiled code"))
    if R5_RULE_FILES[0] not in code or R5_RULE_FILES[1] not in code or R5_RULE_FILES[1] not in flat(runbook):
        out.append((CODE, 0, "N2-r2: inbox/README.md and ZHAO_AUDIT.md are not rule files"))
    if R5_SKIPPED not in code:
        out.append((CODE, 0, "N3-r2: outbox files skipped as being written are not named"))
    for doc in ("deploy/inbox/001-first-contact.md", "deploy/ZHAO_AUDIT.md"):
        if R5_SPLIT not in flat(texts.get(doc, "")):
            out.append((doc, 0, "N4-r2: splitting a journal by bytes or lines is not forbidden"))
    if R5_RULESET not in owner:
        out.append(("deploy/OWNER_GUIDE.md", 0, "N7-r2: the branch ruleset (the owner's decision) is not named"))
    # the operator items
    d9 = [l for l in runbook.splitlines() if l.startswith("| D9 |")]
    d9 = flat(d9[0]) if d9 else ""
    for phrase in R5_D9:
        if flat(phrase) not in d9:
            out.append(("deploy/SERVER_RUNBOOK.md", 0, "R2/R3/R5/R6/R13: D9 lacks '%s'" % phrase[:50]))
    if R5_D9_OLD in d9:
        out.append(("deploy/SERVER_RUNBOOK.md", 0, "R5: D9 reads crontab -l without the mask"))
    if R5_OWNER_D9 not in owner:
        out.append(("deploy/OWNER_GUIDE.md", 0, "R3: D9 still says to delete the old user in every case"))
    for phrase in R5_PUSH_MERGE + R5_RECOVERY:
        if flat(phrase) not in fs3:
            out.append(("deploy/inbox/README.md", 0, "R4/R7/R13: section 3 lacks '%s'" % phrase[:50]))
    for doc, phrase in R5_SAME_CHAT.items():
        if flat(phrase) not in flat(texts.get(doc, "")):
            out.append((doc, 0, "R10: the owner is not told to ask in the same chat"))
    for doc, phrase in R5_CHECKS_4B.items():
        if phrase not in flat(texts.get(doc, "")):
            out.append((doc, 0, "R11/R12: check 4b is not named"))
    if R5_FOUR_CHECKS in runbook:
        out.append(("deploy/SERVER_RUNBOOK.md", 0, "R12: 'the four checks' without check 4b"))
    if R5_TICK not in texts.get(TICK, ""):
        out.append((TICK, 0, "R2: the jobs do not get PYTHONNOUSERSITE=1"))
    if R5_T1 not in code:
        out.append((CODE, 0, "T1: a path behind doubled JSON escapes is not masked"))
    status = texts.get(STATUS)
    if status is not None:
        para = flat(section(status, "- **Правило для облачных сессий", "---"))
        for phrase in R5_STATUS:
            if phrase not in para:
                out.append((STATUS, 0, "R1: the STATUS.md paragraph lacks '%s' (orchestrator's file)" % phrase))
    return out


def round5r2_problems(texts):
    """Round 5, second pass (trading/results/kit_round5_fix_r2.md)."""
    out = []
    code = texts.get(CODE, "")
    prompt, runbook = texts.get("deploy/SERVER_PROMPT.md", ""), texts.get("deploy/SERVER_RUNBOOK.md", "")
    owner, inbox = flat(texts.get("deploy/OWNER_GUIDE.md", "")), texts.get("deploy/inbox/README.md", "")
    fs3 = flat(section(inbox, "## 3.", "## 4."))
    # B1-r5: a session runs the hooks of the commit it starts on; only a session started on the last id counts
    for phrase in R6_HOOKS:
        if flat(phrase) not in fs3:
            out.append(("deploy/inbox/README.md", 0, "B1-r5: section 3 lacks '%s'" % phrase[:60]))
    if R6_HOOKS_OLD in fs3:
        out.append(("deploy/inbox/README.md", 0, "B1-r5: a NEW session in a fresh clone is still called clean"))
    if R6_OWNER_NEW_SESSION not in owner:
        out.append(("deploy/OWNER_GUIDE.md", 0, "B1-r5: the owner is not told to open the new session on the exact version"))
    for what, phrases in R6_CODE.items():
        for phrase in phrases:
            if phrase not in code:
                out.append((CODE, 0, "%s: the code lacks '%s'" % (what, phrase[:50])))
    for doc, text in (("deploy/SERVER_PROMPT.md", prompt), ("deploy/SERVER_RUNBOOK.md", runbook)):
        if R6_INSIDE not in flat(text):
            out.append((doc, 0, "B1-r5: a Claude Code file added and removed INSIDE the range is not explained"))
    # N1-r5: the count line
    for doc, phrases in R6_COUNT.items():
        t = flat(texts.get(doc, ""))
        for phrase in phrases:
            if flat(phrase) not in t:
                out.append((doc, 0, "N1-r5: the count cross-check lacks '%s'" % phrase[:50]))
    d9 = [l for l in runbook.splitlines() if l.startswith("| D9 |")]
    if not d9 or R6_COUNT_D9 not in d9[0]:
        out.append(("deploy/SERVER_RUNBOOK.md", 0, "N1-r5: D9 does not ask for the count line"))
    # N4-r5: a clone without a checkout, nothing read before the pin
    for doc, text in (("deploy/SERVER_PROMPT.md", prompt), ("deploy/SERVER_RUNBOOK.md", runbook)):
        lines = text.splitlines()
        lo, hi = changelog_span(doc, lines)
        for n, line in enumerate(lines, 1):
            if "git clone --no-tags" in line and R6_NO_CHECKOUT not in line and not (lo <= n <= hi):
                out.append((doc, n, "N4-r5: the clone is made with a checkout of the branch tip"))
        if flat(R6_READ_NOTHING[doc]) not in flat(text) or any(x in flat(text) for x in R6_READ_OLD):
            out.append((doc, 0, "N4-r5: files of the clone may be read before the checkout is at the owner's id"))
    if R6_NET not in flat(runbook):
        out.append(("deploy/SERVER_RUNBOOK.md", 0, "N5-r5: the listing's net-diff limit is not explained"))
    # the operator items
    for doc, phrase in R6_S1.items():
        if flat(phrase) not in flat(texts.get(doc, "")):
            out.append((doc, 0, "S1: no fallback if the kit chat is gone"))
    for doc, phrase in R6_S2.items():
        if flat(phrase) not in flat(texts.get(doc, "")):
            out.append((doc, 0, "S2: exit 9 of sync_reports while D12 is open is not called expected"))
    if R6_S3[0] not in fs3 or R6_S3[1] in fs3:
        out.append(("deploy/inbox/README.md", 0, "S3: the /dev/null check still asks for a commit made only for it"))
    if flat(R6_S4) not in fs3:
        out.append(("deploy/inbox/README.md", 0, "S4: the checks of point 2 for the baseline itself are not named"))
    d12 = [l for l in runbook.splitlines() if l.startswith("| D12 |")]
    d12 = d12[0] if d12 else ""
    if R6_S5["deploy/SERVER_RUNBOOK.md"] not in d12 or R6_S5["deploy/OWNER_GUIDE.md"] not in owner:
        out.append(("deploy/SERVER_RUNBOOK.md", 0, "S5: D12 (А) does not name the old opt-in or the deploy key"))
    if R6_S11 not in d12:
        out.append(("deploy/SERVER_RUNBOOK.md", 0, "S11: D12 has no wording for a check that failed for another reason"))
    if not d9 or R6_S6 not in d9[0]:
        out.append(("deploy/SERVER_RUNBOOK.md", 0, "S6: D9 (3) does not say what the new user's session repeats"))
    for doc, phrases in R6_S7.items():
        for phrase in phrases:
            if flat(phrase) not in flat(texts.get(doc, "")):
                out.append((doc, 0, "S7: '%s' is missing" % phrase[:50]))
    for doc, phrase in R6_S9.items():
        if phrase not in texts.get(doc, ""):
            out.append((doc, 0, "S9: supersedes: is not honoured"))
    for doc in ("deploy/inbox/001-first-contact.md", "deploy/ZHAO_AUDIT.md"):
        if R6_S10 not in flat(texts.get(doc, "")):
            out.append((doc, 0, "S10: no way for a too big owner's export"))
    for doc, stale in R6_S12.items():
        if stale in texts.get(doc, ""):
            out.append((doc, 0, "S12: a stale number '%s'" % stale))
    return out


def round6_problems(texts):
    """Round 6 (trading/results/kit_round6_fix.md)."""
    out = []
    code = texts.get(CODE, "")
    prompt, runbook = texts.get("deploy/SERVER_PROMPT.md", ""), texts.get("deploy/SERVER_RUNBOOK.md", "")
    owner, inbox = flat(texts.get("deploy/OWNER_GUIDE.md", "")), texts.get("deploy/inbox/README.md", "")
    fs3 = flat(section(inbox, "## 3.", "## 4."))
    # B1-r5r2: the working folder, a kept checkout, the separate environment
    if flat(R7_HOOKS_OLD) in fs3:
        out.append(("deploy/inbox/README.md", 0, "B1-r5r2: the hooks are still said to come from the commit the session "
                                                 "starts on, not from its working folder"))
    for phrase in R7_KEEP:
        if flat(phrase) not in fs3:
            out.append(("deploy/inbox/README.md", 0, "B1-r5r2: section 3 lacks '%s'" % phrase[:50]))
    if flat(R7_OWNER_ENV) not in owner:
        out.append(("deploy/OWNER_GUIDE.md", 0, "B1-r5r2: the separate environment for checks is not named"))
    # N3: the look at hooks and the local git config before the check
    for phrase in R7_LOOK:
        if flat(phrase) not in fs3:
            out.append(("deploy/inbox/README.md", 0, "N3-r5r2: the look before the check lacks '%s'" % phrase[:50]))
    if flat(R7_PRINTF_FIRST) not in fs3:
        out.append(("deploy/inbox/README.md", 0, "R7: the listing after a rejected push comes before the printf line"))
    # N1: N equals the lines of command 1; no overclaim
    if flat(R7_N_LINES) not in fs3:
        out.append(("deploy/inbox/README.md", 0, "N1-r5r2: N is not compared with the lines of command 1"))
    if flat(R7_OVERCLAIM) in fs3:
        out.append(("deploy/inbox/README.md", 0, "N1-r5r2: the overclaim about hidden commits and files is back"))
    # N5 / R6: --expect in the code and the documents
    for doc, phrase in R7_EXPECT.items():
        if flat(phrase) not in flat(texts.get(doc, "")):
            out.append((doc, 0, "N5-r5r2: the update is not run with the owner's counts (--expect N,M)"))
    for doc, phrase in R7_OWN_NUMBERS.items():
        if flat(phrase) not in flat(texts.get(doc, "")):
            out.append((doc, 0, "N5-r5r2: --expect is not said to take the owner's numbers only"))
    for what, phrases in R7_CODE.items():
        for phrase in phrases:
            if phrase not in code:
                out.append((CODE, 0, "round 6 %s: the code lacks '%s'" % (what, phrase[:50])))
    if R7_CODE_OLD in code:
        out.append((CODE, 0, "N2-r5r2: the INSIDE line still sends the owner to the session that gave the id"))
    # N2: the INSIDE line is never the owner's decision
    if flat(R7_INSIDE_README) not in flat(inbox):
        out.append(("deploy/inbox/README.md", 0, "N2-r5r2: point 4 does not answer the INSIDE line and different counts"))
    if flat(R7_INSIDE_OWNER) not in owner:
        out.append(("deploy/OWNER_GUIDE.md", 0, "N2-r5r2: the INSIDE line is not an exception for the owner"))
    d9 = [l for l in runbook.splitlines() if l.startswith("| D9 |")]
    d9 = d9[0] if d9 else ""
    if R7_INSIDE_D9 not in d9:
        out.append(("deploy/SERVER_RUNBOOK.md", 0, "N2-r5r2: D9 does not keep the owner from the session that gave the id"))
    if flat(R7_OWN_SHOW) not in fs3:
        out.append(("deploy/inbox/README.md", 0, "B1-r5r2 (c): one's own commits are not read with git show"))
    # N4: .gitattributes, .lfsconfig
    if flat(R7_LFS_README) not in fs3:
        out.append(("deploy/inbox/README.md", 0, "N4-r5r2: .gitattributes and .lfsconfig are not in the list"))
    # the operator items of recheck5_operator_r2
    for doc, phrase in R7_R1.items():
        if flat(phrase) not in flat(texts.get(doc, "")):
            out.append((doc, 0, "R1: a session opened on a branch is not said to give no id"))
    if flat(R7_R2) not in fs3:
        out.append(("deploy/inbox/README.md", 0, "R2: the session on a branch has no single phrase"))
    for phrase in R7_R3:
        if flat(phrase) not in fs3:
            out.append(("deploy/inbox/README.md", 0, "R3: the kit chat is not the exception to the branch-tip rule"))
    for doc, phrase in R7_R4.items():
        if flat(phrase) not in flat(texts.get(doc, "")):
            out.append((doc, 0, "R4: the recovery session is not opened on the last id before the foreign commit"))
    if flat(R7_R5["deploy/SERVER_RUNBOOK.md"]) not in flat(d9) or flat(R7_R5["deploy/OWNER_GUIDE.md"]) not in owner:
        out.append(("deploy/SERVER_RUNBOOK.md", 0, "R5: the uninstall of a compromised clone is called a clean stop"))
    signers = texts.get(SIGNERS, "")
    if R7_R8[0] not in signers or R7_R8[1] in signers:
        out.append((SIGNERS, 0, "R8: the comment does not state the shared key as a fact"))
    d12 = [l for l in runbook.splitlines() if l.startswith("| D12 |")]
    if not d12 or R7_R9 not in d12[0]:
        out.append(("deploy/SERVER_RUNBOOK.md", 0, "R9: D12 gives --pull exit 6 instead of exit 5"))
    for doc, phrase in R7_R10.items():
        if flat(phrase) not in flat(texts.get(doc, "")):
            out.append((doc, 0, "R10: the root CLAUDE.md is not called the research project's instructions"))
    if flat(R7_R11) not in flat(texts.get("deploy/inbox/001-first-contact.md", "")):
        out.append(("deploy/inbox/001-first-contact.md", 0, "R11: tick.py as root in the workbench is not excluded"))
    # residual risks and the owner's mitigations
    for doc, phrases in R7_RESIDUAL.items():
        t = flat(texts.get(doc, ""))
        for phrase in phrases:
            if flat(phrase) not in t:
                out.append((doc, 0, "residual: '%s' is missing" % phrase[:50]))
    for doc, stale in R7_STALE.items():
        if stale in texts.get(doc, ""):
            out.append((doc, 0, "S12: a stale number '%s'" % stale))
    status = texts.get(STATUS)
    if status is not None:
        para = flat(section(status, "- **Правило для облачных сессий", "---"))
        for phrase in R7_STATUS:
            if flat(phrase) not in para:
                out.append((STATUS, 0, "R12: the STATUS.md paragraph lacks '%s' (orchestrator's file)" % phrase))
    return out


def round7_problems(texts):
    """Round 7 (trading/results/kit_round7_fix.md)."""
    out = []
    code = texts.get(CODE, "")
    runbook = texts.get("deploy/SERVER_RUNBOOK.md", "")
    inbox = texts.get("deploy/inbox/README.md", "")
    fs2 = flat(section(inbox, "## 2.", "## 3."))
    fs3 = flat(section(inbox, "## 3.", "## 4."))
    # N1-r6 / P1: the INSIDE line as the code works; the net-change line only after a clean cloud check
    for doc in ("deploy/SERVER_PROMPT.md", "deploy/SERVER_RUNBOOK.md", "deploy/inbox/README.md", CODE):
        text = texts.get(doc, "")
        if doc == "deploy/SERVER_RUNBOOK.md":
            lines = text.splitlines()
            lo, hi = changelog_span(doc, lines)
            text = "\n".join(l for n, l in enumerate(lines, 1) if not (lo <= n <= hi))
        if doc == CODE:
            text = text.split('"""', 2)[1] if text.count('"""') >= 2 else text    # the usage text only
        m = R8_OVERCLAIM_RE.search(flat(text))
        if m:
            out.append((doc, 0, "N1-r6: says --reviewed never applies to any Claude Code file a commit INSIDE the range "
                                "added or changed (the code refuses only one taken out again or changed back)"))
    for doc, phrase in R8_CHANGED_BACK.items():
        if flat(phrase) not in flat(texts.get(doc, "")):
            out.append((doc, 0, "N1-r6: the INSIDE line is not described as 'took out again or changed back'"))
    if R8_README_BLOCK[0] not in fs2 or R8_README_BLOCK[1] in fs2:
        out.append(("deploy/inbox/README.md", 0, "P1: the command block of section 2 still says 'a Claude Code file INSIDE "
                                                 "the range'"))
    for doc, phrase in R8_NET.items():
        if flat(phrase) not in flat(texts.get(doc, "")):
            out.append((doc, 0, "N1-r6: a Claude Code file in the net change is not tied to a clean cloud check"))
    # N2-r6: the report branch as a way in
    for what, phrases in R8_CODE.items():
        for phrase in phrases:
            if phrase not in code:
                out.append((CODE, 0, "round 7 %s: the code lacks '%s'" % (what, phrase[:50])))
    for doc, phrase in R8_EXIT10.items():
        if flat(phrase) not in flat(texts.get(doc, "")):
            out.append((doc, 0, "N2-r6: exit 10 (a report branch with files the sync never writes) is not explained"))
    for doc in ("deploy/SERVER_RUNBOOK.md", "deploy/OWNER_GUIDE.md"):
        if not any(l.startswith("| D13 |") for l in texts.get(doc, "").splitlines()):
            out.append((doc, 0, "N2-r6: D13 (exit 10, TAMPERING?) is missing"))
    for doc, phrase in R8_N2_TEXT.items():
        if flat(phrase) not in flat(texts.get(doc, "")):
            out.append((doc, 0, "N2-r6: what the server does with files on server-sync is not said"))
    # N3-r6 / P4: the stronger, platform-aware look
    for phrase in R8_LOOK:
        if flat(phrase) not in fs3:
            out.append(("deploy/inbox/README.md", 0, "N3-r6: the look of point 2 lacks '%s'" % phrase[:50]))
    for phrase in R8_LOOK_OLD:
        if flat(phrase) in fs3:
            out.append(("deploy/inbox/README.md", 0, "N3-r6: the old claim about the look is back: '%s'" % phrase[:50]))
    if flat(R8_COUNT_NO_LINE) not in fs3:
        out.append(("deploy/inbox/README.md", 0, "STATUS: the update command is not said to refuse a missing count line"))
    # N4-r6 / P8: --expect once, checked first
    for doc, phrases in R8_EXPECT_DOCS.items():
        t = flat(texts.get(doc, ""))
        for phrase in phrases:
            if flat(phrase) not in t:
                out.append((doc, 0, "N4-r6/P8: '%s' is missing" % phrase[:50]))
    # the operator items P2-P9
    for doc, phrase in R8_P2.items():
        if flat(phrase) not in flat(texts.get(doc, "")):
            out.append((doc, 0, "P2: the way out of the same-chat loop is missing"))
    for doc, phrases in R8_P3.items():
        for phrase in phrases:
            if flat(phrase) not in flat(texts.get(doc, "")):
                out.append((doc, 0, "P3: who gives the ids after a recovery, in which order, is not said"))
    if R8_P3_OLD in fs3:
        out.append(("deploy/inbox/README.md", 0, "P3: the recovery's first id may still come from any chat's checks"))
    d9 = [l for l in runbook.splitlines() if l.startswith("| D9 |")]
    d9 = flat(d9[0]) if d9 else ""
    if flat(R8_P5["deploy/SERVER_RUNBOOK.md"]) not in d9 or flat(R8_P5["deploy/OWNER_GUIDE.md"]) not in flat(
            texts.get("deploy/OWNER_GUIDE.md", "")):
        out.append(("deploy/SERVER_RUNBOOK.md", 0, "P5: the leftover check is not a minute after the uninstall, from ~"))
    if flat(R8_P6) not in flat(section(runbook, "## 6.", "## 7.")):
        out.append(("deploy/SERVER_RUNBOOK.md", 0, "P6: the level-2 dry run comes before CLAUDE_BIN is set"))
    for doc, phrase in R8_P7.items():
        if flat(phrase) not in flat(texts.get(doc, "")):
            out.append((doc, 0, "P7: a first id is not said to come without a count line"))
    s5 = flat(section(runbook, "## 5.", "## 6."))
    if flat(R8_P9[0]) not in s5 or flat(R8_P9[1]) in s5:
        out.append(("deploy/SERVER_RUNBOOK.md", 0, "P9: the workbench of case B takes the kit's numbers whatever its version"))
    status = texts.get(STATUS)
    if status is not None:
        para = flat(section(status, "- **Правило для облачных сессий", "---"))
        for phrase in R8_STATUS:
            if flat(phrase) not in para:
                out.append((STATUS, 0, "round 7: the STATUS.md paragraph lacks '%s' (orchestrator's file)" % phrase))
    return out


def local_cmd_of_code(code):
    """The LOCAL_REPORT_BRANCH_FIX command as the code builds it (its string literals joined, SYNC_BRANCH resolved)."""
    m = re.search(r"^LOCAL_REPORT_BRANCH_FIX = \((.*?)\)\n", code, re.M | re.S)
    if not m:
        return None
    body = m.group(1)
    cmd = "".join(re.findall(r'"([^"]*)"', body))
    if "SYNC_BRANCH" in body:
        cmd += "server-sync"
    return cmd


def round8_problems(texts):
    """Round 8 (trading/results/kit_round8_fix.md)."""
    out = []
    code = texts.get(CODE, "")
    usage = code.split('"""', 2)[1] if code.count('"""') >= 2 else ""
    prompt, runbook = texts.get("deploy/SERVER_PROMPT.md", ""), texts.get("deploy/SERVER_RUNBOOK.md", "")
    inbox, owner = texts.get("deploy/inbox/README.md", ""), texts.get("deploy/OWNER_GUIDE.md", "")
    s3 = section(inbox, "## 3.", "## 4.")
    fs3 = flat(s3)
    # N1-r7 / E02, E04 and the code of N2-r7, N4-r7
    for what, phrases in R9_CODE.items():
        for phrase in phrases:
            if phrase not in code:
                out.append((CODE, 0, "round 8 %s: the code lacks '%s'" % (what, phrase[:50])))
    for phrase in R9_CODE_OLD:
        if phrase in code:
            out.append((CODE, 0, "round 8: the code still says '%s'" % phrase[:50]))
    for doc, phrase in R9_EXIT10_DOTS.items():
        if flat(phrase) not in flat(usage if doc == CODE else texts.get(doc, "")):
            out.append((doc, 0, "N1-r7: exit 10 does not name a .gitignore, the dot names and the links"))
    for doc, phrase in R9_INCOMPLETE.items():
        if flat(phrase) not in flat(usage if doc == CODE else texts.get(doc, "")):
            out.append((doc, 0, "N1-r7: REPORT NOT COMPLETE (exit 1, the commit check) is not explained"))
    # N2-r7 / P-7: the local report branch and its one command, the same everywhere
    cmd = local_cmd_of_code(code)
    if cmd != R9_LOCAL_CMD:
        out.append((CODE, 0, "N2-r7: LOCAL_REPORT_BRANCH_FIX is not the documented local command"))
    d13 = [l for l in runbook.splitlines() if l.startswith("| D13 |")]
    d13 = d13[0] if d13 else ""
    s5 = section(runbook, "## 5.", "## 6.")
    for doc, text in (("deploy/SERVER_RUNBOOK.md D13", d13), ("deploy/SERVER_RUNBOOK.md", s5), (CODE, usage)):
        if R9_LOCAL_CMD not in text:
            out.append((doc.split(" ")[0], 0, "N2-r7: the local command is missing or differs (%s)" % doc))
    for doc, phrase in R9_LOCAL_DOCS.items():
        if flat(phrase) not in flat(texts.get(doc, "")):
            out.append((doc, 0, "N2-r7: the local report branch is not explained (removing it on GitHub does not help)"))
    if flat(R9_P7_OLD) in flat(runbook):
        out.append(("deploy/SERVER_RUNBOOK.md", 0, "P-7: the local report branch still says 'wait for the cloud session'"))
    # N4-r7: --no-push after D13, --to once, 0,0 at the id
    for doc, phrase in R9_NOPUSH.items():
        if flat(phrase) not in flat(d13 if doc == "deploy/SERVER_RUNBOOK.md" else code):
            out.append((doc, 0, "N4-r7: after D13 a --no-push run is not said to see the old copy"))
    for doc, phrase in R9_TO.items():
        if flat(phrase) not in flat(usage if doc == CODE else texts.get(doc, "")):
            out.append((doc, 0, "N4-r7: --to once / only 0,0 at the id is not said"))
    if flat(R9_REWRITE_DOC) not in flat(s5):
        out.append(("deploy/SERVER_RUNBOOK.md", 0, "round 8: the warning about a rewritten report branch is not explained"))
    # N3-r7 / E08, P-5, P-8: the reading commands and the look
    for phrase in R9_ENV_RULE:
        if flat(phrase) not in flat(inbox):
            out.append(("deploy/inbox/README.md", 0, "N3-r7: the env -i rule for the reading commands lacks '%s'"
                        % phrase[:50]))
    for phrase in R9_LOOK:
        if flat(phrase) not in fs3:
            out.append(("deploy/inbox/README.md", 0, "N3-r7/P-5/P-8: the look lacks '%s'" % phrase[:50]))
    for phrase in R9_LOOK_OLD:
        if flat(phrase) in fs3:
            out.append(("deploy/inbox/README.md", 0, "N3-r7/P-5: the old wording is back: '%s'" % phrase[:50]))
    for n, line in enumerate(s3.splitlines(), 1):
        if R9_SIGNERS_LINE in line and R9_ENV_GIT not in line:
            out.append(("deploy/inbox/README.md", n, "N3-r7: a signature listing of section 3 without env -i /usr/bin/git"))
    for cnt in ("/usr/bin/git rev-list --count <last id>..<new id>", "/usr/bin/git diff --name-only --no-renames <last id> "
                "<new id> | /usr/bin/wc -l"):
        if R9_ENV_GIT + " " + cnt.split("/usr/bin/git ", 1)[1] not in fs3:
            out.append(("deploy/inbox/README.md", 0, "N3-r7: a count command without env -i: '%s'" % cnt[:40]))
    # P-1, P-2, P-6, P-9
    for doc, phrases in R9_P1.items():
        for phrase in phrases:
            if flat(phrase) not in flat(texts.get(doc, "")):
                out.append((doc, 0, "P-1: '%s' is missing" % phrase[:50]))
    if flat(R9_P1_OLD) in fs3:
        out.append(("deploy/inbox/README.md", 0, "P-1: the old 'redoes it' is back"))
    if flat(R9_P2) not in fs3 or flat(R9_P2b) not in fs3:
        out.append(("deploy/inbox/README.md", 0, "P-2: no push when the new id is already on the remote branch is not said"))
    if flat(R9_P6) not in fs3 or flat(R9_P6_OLD) in fs3:
        out.append(("deploy/inbox/README.md", 0, "P-6: the recovery session must be NEW on the server's id"))
    if flat(R9_P9) not in fs3:
        out.append(("deploy/inbox/README.md", 0, "P-9: the count line is not said to be missing for a new server's first id"))
    status = texts.get(STATUS)
    if status is not None:
        para = flat(section(status, "- **Правило для облачных сессий", "---"))
        for phrase in R9_STATUS:
            if flat(phrase) not in para:
                out.append((STATUS, 0, "round 8: the STATUS.md paragraph lacks '%s' (orchestrator's file)" % phrase))
    return out


def round9_problems(texts):
    """Round 9 (trading/results/kit_round9_fix.md)."""
    out = []
    code = texts.get(CODE, "")
    usage = code.split('"""', 2)[1] if code.count('"""') >= 2 else ""
    prompt, runbook = texts.get("deploy/SERVER_PROMPT.md", ""), texts.get("deploy/SERVER_RUNBOOK.md", "")
    inbox = texts.get("deploy/inbox/README.md", "")
    s3 = section(inbox, "## 3.", "## 4.")
    fs3 = flat(s3)
    s5 = section(runbook, "## 5.", "## 6.")
    d13 = [l for l in runbook.splitlines() if l.startswith("| D13 |")]
    d13 = d13[0] if d13 else ""

    def doc_text(doc):
        return usage if doc == CODE else texts.get(doc, "")
    # N1-r8..N5-r8: the code
    for what, phrases in R10_CODE.items():
        for phrase in phrases:
            if phrase not in code:
                out.append((CODE, 0, "round 9 %s: the code lacks '%s'" % (what, phrase[:50])))
    for phrase in R10_CODE_OLD:
        if phrase in code:
            out.append((CODE, 0, "round 9: the code still has '%s'" % phrase[:50]))
    # N1-r8: exit 10 names what git refuses
    for doc, phrase in R10_EXIT10_GIT.items():
        if flat(phrase) not in flat(doc_text(doc)):
            out.append((doc, 0, "N1-r8: exit 10 does not name a name that git refuses (git~1)"))
    # N3-r8 / P-3: the expected 'is not a working tree' of the local command
    for doc, phrase in R10_P3.items():
        if flat(phrase) not in flat(s5 if doc == "deploy/SERVER_RUNBOOK.md" else doc_text(doc)):
            out.append((doc, 0, "P-3: the local command's 'is not a working tree' is not called expected"))
    if flat(R10_D13_P3) not in flat(d13):
        out.append(("deploy/SERVER_RUNBOOK.md", 0, "P-3: D13 does not call 'is not a working tree' expected"))
    # P-5: exit 1 goes to the owner, never as an outbox note
    for doc, phrase in R10_P5.items():
        if flat(phrase) not in flat(doc_text(doc)):
            out.append((doc, 0, "P-5: exit 1 is not sent to the owner (the note cannot travel by the broken sync)"))
    for doc in ("deploy/SERVER_PROMPT.md", "deploy/SERVER_RUNBOOK.md", "deploy/inbox/README.md", CODE):
        for phrase in R10_P5_OLD:
            if flat(phrase) in flat(doc_text(doc)):
                out.append((doc, 0, "P-5: the old '%s' is back" % phrase))
    # P-6: the order after the owner's removal
    for phrase in R10_P6:
        if flat(phrase) not in flat(prompt):
            out.append(("deploy/SERVER_PROMPT.md", 0, "P-6: the prompt lacks '%s'" % phrase[:50]))
    # P-1, P-4: README point 2 as STATUS says it
    for phrase in R10_P1:
        if flat(phrase) not in fs3:
            out.append(("deploy/inbox/README.md", 0, "P-1: point 2 lacks '%s'" % phrase[:50]))
    for phrase in R10_P1_OLD:
        if flat(phrase) in fs3:
            out.append(("deploy/inbox/README.md", 0, "P-1: 'push first' is back: '%s'" % phrase[:50]))
    if flat(R10_P4) not in fs3:
        out.append(("deploy/inbox/README.md", 0, "P-4: gc.auto=0 is not named in the local config of point 2"))
    # N2-r8: a delivered reply keeps its task answered
    for doc, phrases in R10_N2.items():
        for phrase in phrases:
            if flat(phrase) not in flat(doc_text(doc)):
                out.append((doc, 0, "N2-r8: a removed delivered reply is not explained ('%s')" % phrase[:40]))
    for doc, phrase in R10_N4.items():
        if flat(phrase) not in flat(doc_text(doc)):
            out.append((doc, 0, "N4-r8: the outbox move by content is not explained"))
    for doc, phrase in R10_N5.items():
        if flat(phrase) not in flat(doc_text(doc)):
            out.append((doc, 0, "N5-r8: a name that is not UTF-8 is not explained"))
    for phrase in R10_README_STATUS:
        if flat(phrase) not in flat(inbox):
            out.append(("deploy/inbox/README.md", 0, "STATUS 8f052f3: README lacks '%s'" % phrase[:50]))
    # versions
    if not re.search(r"^# SERVER PROMPT v14 ", prompt, re.M):
        out.append(("deploy/SERVER_PROMPT.md", 0, "round 9: the prompt is not v14"))
    if not runbook.startswith("DRAFT v0.23 "):
        out.append(("deploy/SERVER_RUNBOOK.md", 1, "round 9: the first line is not DRAFT v0.23"))
    status = texts.get(STATUS)
    if status is not None:
        para = flat(section(status, "- **Правило для облачных сессий", "---"))
        for phrase in R10_STATUS:
            if flat(phrase) not in para:
                out.append((STATUS, 0, "round 9: STATUS.md lacks '%s' (orchestrator's file)" % phrase))
    return out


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
    return (out + round4_problems(texts) + round4r2_problems(texts) + round5_problems(texts) + round5r2_problems(texts)
            + round6_problems(texts) + round7_problems(texts) + round8_problems(texts) + round9_problems(texts))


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
    for doc in DOCS + [SIGNERS, CODE, INSTALL, READER, TICK, STATUS]:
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
        # round 4
        ("B2 no path", "B2: section 3 does not say that no path is harmless", planted(
            "deploy/inbox/README.md", lambda t: ws_sub(t, NO_PATH, "Some paths are harmless"))),
        ("B2 old list", "B2: section 3 still lists", planted(
            "deploy/inbox/README.md", lambda t: ws_sub(t, "One change you cannot match makes the commit foreign",
                                                          "A change you cannot match in anything the server runs or "
                                                          "loads (`trading/deploy/`) makes the commit foreign"))),
        ("N1 shallow", "N1: section 3 lets the check pass", planted(
            "deploy/inbox/README.md", lambda t: ws_sub(t, SHALLOW, "--is-bare-repository"))),
        ("N2 re-create", "N2: section 3 does not forbid", planted(
            "deploy/inbox/README.md", lambda t: ws_sub(t, NO_RECREATE, "You may re-create a commit"))),
        ("N5 longer list", "N5: section 3 says the whole-history list costs nothing", planted(
            "deploy/inbox/README.md", lambda t: ws_sub(t, LONGER_LIST, "so the longer list costs nothing"))),
        ("F4 way back", "F4: section 3 has no way back", planted(
            "deploy/inbox/README.md", lambda t: ws_sub(t, WAY_BACK, "rebuild from the last id"))),
        ("N3 README", "N3: the fingerprint line is not called an additional check", planted(
            "deploy/inbox/README.md", lambda t: ws_sub(t, ADDITIONAL, "It is the main check"))),
        ("N3 owner", "N3: the fingerprint line is oversold", planted(
            "deploy/OWNER_GUIDE.md", lambda t: ws_sub(t, OWNER_ADDITIONAL, "Отпечаток нужен потому, что подделавший "
                                                                          "версию мог подделать и отпечаток в промпте, "
                                                                          + OWNER_OVERSOLD))),
        ("N3 prompt", "N3: the fingerprint line is sold as", planted(
            "deploy/SERVER_PROMPT.md", lambda t: t + "\nthe owner's fingerprint line and the cloud check are what make it "
                                                     "independent\n")),
        ("N4 owner", "N4: the prompt text from the cloud chat", planted(
            "deploy/OWNER_GUIDE.md", lambda t: ws_sub(t, OWNER_PROMPT_CHAT, "Или попросите облачного Claude"))),
        ("F4 owner", "F4: D9 does not say that the server does not go back", planted(
            "deploy/OWNER_GUIDE.md", lambda t: ws_sub(t, OWNER_NO_WAY_BACK, "откатывается"))),
        ("F1 relative", "F1: gpg.ssh.program is not the absolute", planted(
            "deploy/inbox/README.md", lambda t: ws_sub(t, "gpg.ssh.program=/usr/bin/ssh-keygen", "gpg.ssh.program=ssh-keygen"))),
        ("F1 sentence", "F1: check 4 does not say", planted(
            "deploy/SERVER_RUNBOOK.md", lambda t: ws_sub(t, KEYGEN_ABS, "use any ssh-keygen"))),
        ("F2 optional", "F2: a full id without the fingerprint line", planted(
            "deploy/SERVER_PROMPT.md", lambda t: ws_sub(t, FP_REQUIRED["deploy/SERVER_PROMPT.md"], "and nothing else"))),
        ("F2 D9", "F2: D9 has no wording", planted(
            "deploy/SERVER_RUNBOOK.md", lambda t: ws_sub(t, D9_FP_ASK, "Пришлите номер"))),
        ("F3 001", "F3: point 0 does not say", planted(
            "deploy/inbox/001-first-contact.md", lambda t: ws_sub(t, "which check failed", "what failed"))),
        ("F5 venv", "F5: the venv check is not the read-only import", planted(
            "deploy/SERVER_PROMPT.md", lambda t: t + "\n" + VENV_OLD + "\n")),
        ("F6 install", "F6: 'Next steps' does not name", planted(
            INSTALL, lambda t: ws_sub(t, "existing empty lines", "lines"))),
        ("limit gz", "limit: CLOUD_GZ_EXPANDED", planted(
            CODE, lambda t: re.sub(r"^CLOUD_GZ_EXPANDED = .*$", "CLOUD_GZ_EXPANDED = 64 * 1024 * 1024", t, flags=re.M))),
        ("limit png", "limit: CLOUD_PNG_TEXT", planted(
            READER, lambda t: re.sub(r"^MAX_PNG_TEXT = \d+(?: \* \d+)*", "MAX_PNG_TEXT = 2 * 1024 * 1024", t, flags=re.M))),
        # round 4, second pass
        ("B1 code", "B1: pull_to does not refuse", planted(CODE, lambda t: t.replace(B1_CODE, "STOP: the lines above"))),
        ("B1 prompt", "B1: no sentence that --reviewed never applies", planted(
            "deploy/SERVER_PROMPT.md", lambda t: ws_sub(t, B1_NEVER, "`--reviewed` applies to every line"))),
        ("B1 D9", "B1: D9 lets the cloud session's word decide", planted(
            "deploy/SERVER_RUNBOOK.md", lambda t: ws_sub(t, B1_D9, "так решите"))),
        ("B1 owner anchor", "B1: the owner's question does not name the README version", planted(
            "deploy/OWNER_GUIDE.md", lambda t: ws_sub(t, OWNER_ANCHOR, "Проверь"))),
        ("B1 owner", "B1: section 1 does not say that an unsigned commit", planted(
            "deploy/OWNER_GUIDE.md", lambda t: ws_sub(t, B1_OWNER, "сервер решит сам"))),
        ("B1 README anchor", "B1: section 3 is not anchored", planted(
            "deploy/inbox/README.md", lambda t: t.replace(B1_ANCHOR, "git show HEAD:README.md"))),
        ("B1 README WIP", "B1: section 3 is not anchored", planted(
            "deploy/inbox/README.md", lambda t: ws_sub(t, B1_EVIDENCE, "anywhere, " + B1_OLD_WIP))),
        ("N1 4b", "N1: the pin is not followed by check 4b", planted(
            "deploy/SERVER_RUNBOOK.md", lambda t: t.replace(CHECK4B, "| head", 1))),
        ("N2 docs", "N2: a NEW top-level name in trading/ is not named", planted(
            "deploy/SERVER_PROMPT.md", lambda t: ws_sub(t, NEW_TOP, "new file"))),
        ("N3 code", "N3: the code no longer prints", planted(CODE, lambda t: t.replace(RULES_NOTE, "NOTE: rules"))),
        ("G3 runbook", "G3: the line for a rewritten branch", planted(
            "deploy/SERVER_RUNBOOK.md", lambda t: ws_sub(t, REWRITTEN, "is old"))),
        ("G1 D9", "G1: D9 recovery is not a new user", planted(
            "deploy/SERVER_RUNBOOK.md", lambda t: ws_sub(t, "NEW unprivileged user", "new folder"))),
        ("G1 README", "G1: the recovery is a fresh clone", planted(
            "deploy/inbox/README.md", lambda t: ws_sub(t, G1_README, G1_OLD_README))),
        ("G4 baseline", "G4: section 3 lacks", planted(
            "deploy/inbox/README.md", lambda t: ws_sub(t, G4_BASELINE, "pick a commit"))),
        ("G7 scan-only", "G7: section 2 says exit 0", planted(
            "deploy/inbox/README.md", lambda t: t.replace(G7_WOULD_NOT, "would not go", 1))),
        ("G8 outbox", "G8: the big .csv.gz", planted(
            "deploy/inbox/001-first-contact.md", lambda t: ws_sub(t, G8_REPEATS, "fine"))),
        # round 5
        ("B1-r2 run nothing", "B1-r2: section 3 does not forbid running", planted(
            "deploy/inbox/README.md", lambda t: ws_sub(t, R5_RUN_NOTHING, "Run the tests first"))),
        ("B1-r2 own by reflog", "B1-r2: one's own commits are still defined by the reflog", planted(
            "deploy/inbox/README.md", lambda t: ws_sub(t, R5_OWN, "that `git reflog` of this clone shows as `commit:`"))),
        ("B2-r2 README unknown", "B2-r2: the signing key is called unknown", planted(
            "deploy/inbox/README.md", lambda t: t + "\nthe key may be shared by all Claude Code cloud sessions (проверить)\n")),
        ("B2-r2 owner", "B2-r2: the shared signing key is not stated", planted(
            "deploy/OWNER_GUIDE.md", lambda t: ws_sub(t, R5_KEY_FACT["deploy/OWNER_GUIDE.md"], "Не известно, общий ли ключ"))),
        ("B2-r2 secrets", "B2-r2: the signing key is called unknown", planted(
            "deploy/SECRETS_POLICY.md", lambda t: t + "\nобщий ли этот ключ для всех облачных сессий — не известно\n")),
        ("B2-r2 code", "B2-r2: the shared signing key is not stated", planted(
            CODE, lambda t: t.replace("(it is: checked 2026-12-07", "(not known"))),
        ("public README", "public: the public repository and the owner's way", planted(
            "deploy/inbox/README.md", lambda t: ws_sub(t, R5_PUBLIC["deploy/inbox/README.md"], "This repository is shared"))),
        ("public opt-in", "public: the owner's opt-in", planted(
            "deploy/SERVER_PROMPT.md", lambda t: t.replace(R5_OPT_IN, "ALLOW=yes"))),
        ("public D12", "public: D12 (the public repository) is missing", planted(
            "deploy/SERVER_RUNBOOK.md", lambda t: t.replace("| D12 |", "| D13 |"))),
        ("public code", "public: the sync does not refuse", planted(CODE, lambda t: t.replace("EXIT_PUBLIC = 9", "EXIT_PUBLIC = 0"))),
        ("public anonymous", "public: the sync does not refuse", planted(
            CODE, lambda t: t.replace('"-c", "credential.helper="', '"-c", "credential.helper=store"'))),
        ("public local only", "public: phase 0-1 reports are not kept", planted(
            "deploy/SERVER_PROMPT.md", lambda t: ws_sub(t, R5_LOCAL_ONLY["deploy/SERVER_PROMPT.md"], "are then sent another way"))),
        ("public exit 9", "public: exit 9 of the sync is not listed", planted(
            "deploy/SERVER_RUNBOOK.md", lambda t: ws_sub(t, R5_EXIT9, "9 unused"))),
        ("baseline README", "baseline: the first id of a NEW server is not only", planted(
            "deploy/inbox/README.md", lambda t: ws_sub(t, R5_BASELINE["deploy/inbox/README.md"], "the first id is any commit"))),
        ("baseline self", "baseline: a new session could still give", planted(
            "deploy/inbox/README.md", lambda t: ws_sub(t, R5_BASELINE_NO_SELF, "A new cloud session lists the whole history"))),
        ("baseline owner", "baseline: the first id of a NEW server is not only", planted(
            "deploy/OWNER_GUIDE.md", lambda t: ws_sub(t, R5_BASELINE["deploy/OWNER_GUIDE.md"], "первый номер — любой"))),
        ("N6-r2 point 0", "N6-r2: point 0 does not say", planted(
            "deploy/inbox/README.md", lambda t: ws_sub(t, R5_POINT0, "which may be older"))),
        ("N1-r2 docs", "N1-r2: compiled code", planted(
            "deploy/SERVER_RUNBOOK.md", lambda t: ws_sub(t, R5_COMPILED["deploy/SERVER_RUNBOOK.md"], "adds a file"))),
        ("N1-r2 code", "N1-r2: pull_risks does not stop", planted(CODE, lambda t: t.replace("def compiled_code(", "def compiled_kode("))),
        ("N2-r2 code", "N2-r2: inbox/README.md and ZHAO_AUDIT.md", planted(
            CODE, lambda t: t.replace(R5_RULE_FILES[0], '"deploy/inbox/README.md"'))),
        ("N3-r2 code", "N3-r2: outbox files skipped", planted(CODE, lambda t: t.replace(R5_SKIPPED, "skipped"))),
        ("N4-r2 001", "N4-r2: splitting a journal", planted(
            "deploy/inbox/001-first-contact.md", lambda t: ws_sub(t, R5_SPLIT, "by bytes if you like"))),
        ("N7-r2 owner", "N7-r2: the branch ruleset", planted("deploy/OWNER_GUIDE.md", lambda t: t.replace(R5_RULESET, "Rules"))),
        ("R2 D9", "R2/R3/R5/R6/R13: D9 lacks", planted(
            "deploy/SERVER_RUNBOOK.md", lambda t: t.replace(R5_D9[0], "bash deploy/install.sh --uninstall"))),
        ("R5 D9 old", "R5: D9 reads crontab -l without the mask", planted(
            "deploy/SERVER_RUNBOOK.md", lambda t: t.replace("then look, on screen only, at that user's crontab through MASK-ALL",
                                                           R5_D9_OLD))),
        ("R3 owner", "R3: D9 still says", planted("deploy/OWNER_GUIDE.md", lambda t: ws_sub(t, R5_OWNER_D9, "удалите"))),
        ("R4 README", "R4/R7/R13: section 3 lacks", planted(
            "deploy/inbox/README.md", lambda t: ws_sub(t, R5_PUSH_MERGE[1], "push the merge"))),
        ("R13 README", "R4/R7/R13: section 3 lacks", planted(
            "deploy/inbox/README.md", lambda t: ws_sub(t, R5_RECOVERY[0], "Trust the replies"))),
        ("R10 owner", "R10: the owner is not told", planted(
            "deploy/OWNER_GUIDE.md", lambda t: ws_sub(t, R5_SAME_CHAT["deploy/OWNER_GUIDE.md"], "Спрашивайте в любом чате"))),
        ("R11 001", "R11/R12: check 4b is not named", planted(
            "deploy/inbox/001-first-contact.md", lambda t: t.replace("checks 1 to 4b of", "checks 1 to 4 of"))),
        ("R12 runbook", "R12: 'the four checks'", planted("deploy/SERVER_RUNBOOK.md", lambda t: t + "\nthe four checks\n")),
        ("R2 tick", "R2: the jobs do not get", planted(TICK, lambda t: t.replace(R5_TICK, ""))),
        ("T1 code", "T1: a path behind doubled", planted(CODE, lambda t: t.replace(R5_T1, 'JSON_SEP = r"\\\\/"'))),
        ("R1 STATUS", "R1: the STATUS.md paragraph lacks", planted(STATUS, lambda t: t.replace("пункты 0–4", "пункты 1–4"))),
        # round 5, second pass
        ("B1-r5 hooks", "B1-r5: section 3 lacks", planted(
            "deploy/inbox/README.md", lambda t: ws_sub(t, R6_HOOKS[1], "So a new session counts as clean"))),
        ("B1-r5 old", "B1-r5: a NEW session in a fresh clone is still called clean", planted(
            "deploy/inbox/README.md", lambda t: t.replace("## 4.", R6_HOOKS_OLD + "\n## 4.", 1))),
        ("B1-r5 owner", "B1-r5: the owner is not told to open the new session", planted(
            "deploy/OWNER_GUIDE.md", lambda t: ws_sub(t, R6_OWNER_NEW_SESSION, "где угодно"))),
        ("B1-r5 code", "transient: the code lacks", planted(CODE, lambda t: t.replace("def transient_risks(", "def transient_r("))),
        ("B1-r5 runbook", "B1-r5: a Claude Code file added and removed INSIDE", planted(
            "deploy/SERVER_RUNBOOK.md", lambda t: ws_sub(t, R6_INSIDE, "in the range"))),
        ("N1-r5 README", "N1-r5: the count cross-check lacks", planted(
            "deploy/inbox/README.md", lambda t: t.replace(R6_COUNT_LINE, "Коммитов: N"))),
        ("N1-r5 prompt", "N1-r5: the count cross-check lacks", planted(
            "deploy/SERVER_PROMPT.md", lambda t: ws_sub(t, R6_COUNT["deploy/SERVER_PROMPT.md"][0], "git log"))),
        ("N1-r5 D9", "N1-r5: D9 does not ask for the count line", planted(
            "deploy/SERVER_RUNBOOK.md", lambda t: t.replace(R6_COUNT_D9, "числа"))),
        ("N2-r5 code", "timeout: the code lacks", planted(CODE, lambda t: t.replace("http.lowSpeedTime", "http.x"))),
        ("N3-r5 code", "push urls: the code lacks", planted(CODE, lambda t: t.replace("def push_urls(", "def push_url("))),
        ("N4-r5 clone", "N4-r5: the clone is made with a checkout", planted(
            "deploy/SERVER_RUNBOOK.md", lambda t: t.replace("git clone --no-tags --no-checkout https", "git clone --no-tags https", 1))),
        ("N4-r5 read", "N4-r5: files of the clone may be read", planted(
            "deploy/SERVER_PROMPT.md", lambda t: t + "\nReading files meanwhile is fine.\n")),
        ("N5-r5 runbook", "N5-r5: the listing's net-diff limit", planted(
            "deploy/SERVER_RUNBOOK.md", lambda t: ws_sub(t, R6_NET, "The list shows the range"))),
        ("S1 owner", "S1: no fallback if the kit chat is gone", planted(
            "deploy/OWNER_GUIDE.md", lambda t: ws_sub(t, R6_S1["deploy/OWNER_GUIDE.md"], "можете удалить чат"))),
        ("S2 prompt", "S2: exit 9 of sync_reports", planted(
            "deploy/SERVER_PROMPT.md", lambda t: ws_sub(t, R6_S2["deploy/SERVER_PROMPT.md"], "the job may fail"))),
        ("S3 README", "S3: the /dev/null check still asks", planted(
            "deploy/inbox/README.md", lambda t: ws_sub(t, R6_S3[0], "commit something first"))),
        ("S4 README", "S4: the checks of point 2 for the baseline", planted(
            "deploy/inbox/README.md", lambda t: ws_sub(t, R6_S4, "For the baseline nothing is checked"))),
        ("S5 D12", "S5: D12 (А) does not name", planted(
            "deploy/SERVER_RUNBOOK.md", lambda t: t.replace(R6_S5["deploy/SERVER_RUNBOOK.md"], "If (Б)"))),
        ("S6 D9", "S6: D9 (3) does not say", planted("deploy/SERVER_RUNBOOK.md", lambda t: t.replace(R6_S6, "it repeats"))),
        ("S7 install", "S7: '-s deploy/tick.py' is missing", planted(INSTALL, lambda t: t.replace("-s deploy/tick.py", "deploy/tick.py"))),
        ("S7 tick", "S7: '\"-s\", self.script' is missing", planted(TICK, lambda t: t.replace('"-s", self.script', "self.script"))),
        ("S9 headless", "S9: supersedes: is not honoured", planted(
            "deploy/headless/INBOX_MODE_PROMPT.md", lambda t: t.replace("superseded by", "replaced by"))),
        ("S10 audit", "S10: no way for a too big owner's export", planted(
            "deploy/ZHAO_AUDIT.md", lambda t: ws_sub(t, R6_S10, "split it"))),
        ("S11 D12", "S11: D12 has no wording", planted("deploy/SERVER_RUNBOOK.md", lambda t: t.replace(R6_S11, "x"))),
        ("S12 README", "S12: a stale number", planted("deploy/inbox/README.md", lambda t: t + "\n70 commits, 381 588 added lines\n")),
        # round 6
        ("B1-r5r2 old", "B1-r5r2: the hooks are still said to come from the commit", planted(
            "deploy/inbox/README.md", lambda t: t.replace("## 4.", "the SessionStart hooks of " + R7_HOOKS_OLD + "\n## 4.", 1))),
        ("B1-r5r2 keep", "B1-r5r2: section 3 lacks", planted(
            "deploy/inbox/README.md", lambda t: ws_sub(t, R7_KEEP[0], "a cloud session starts clean"))),
        ("B1-r5r2 owner", "B1-r5r2: the separate environment for checks", planted(
            "deploy/OWNER_GUIDE.md", lambda t: ws_sub(t, R7_OWNER_ENV, "где угодно"))),
        ("N3-r5r2 look", "N3-r5r2: the look before the check lacks", planted(
            "deploy/inbox/README.md", lambda t: t.replace("`core.hooksPath`", "`core.x`"))),
        ("R7 printf", "R7: the listing after a rejected push", planted(
            "deploy/inbox/README.md", lambda t: ws_sub(t, R7_PRINTF_FIRST, "the printf line below writes that file"))),
        ("N1-r5r2 lines", "N1-r5r2: N is not compared", planted(
            "deploy/inbox/README.md", lambda t: ws_sub(t, R7_N_LINES, "N is what it is"))),
        ("N1-r5r2 overclaim", "N1-r5r2: the overclaim", planted(
            "deploy/inbox/README.md", lambda t: t.replace("## 4.", R7_OVERCLAIM + "\n## 4.", 1))),
        ("N5-r5r2 runbook", "N5-r5r2: the update is not run with the owner's counts", planted(
            "deploy/SERVER_RUNBOOK.md", lambda t: t.replace("--expect N,M", "--quiet"))),
        ("N5-r5r2 prompt", "N5-r5r2: --expect is not said to take the owner's numbers", planted(
            "deploy/SERVER_PROMPT.md", lambda t: ws_sub(t, R7_OWN_NUMBERS["deploy/SERVER_PROMPT.md"], "or count them"))),
        ("N5-r5r2 code", "round 6 expect: the code lacks", planted(CODE, lambda t: t.replace("def check_counts(", "def check_c("))),
        ("N2-r5r2 code", "round 6 inside: the code lacks", planted(
            CODE, lambda t: t.replace("raise SyncError(EXIT_PULL_REFUSED, INSIDE_STOP)", "pass"))),
        ("N2-r5r2 old code", "N2-r5r2: the INSIDE line still sends", planted(CODE, lambda t: t + "\n# " + R7_CODE_OLD + "\n")),
        ("N2-r5r2 README", "N2-r5r2: point 4 does not answer", planted(
            "deploy/inbox/README.md", lambda t: ws_sub(t, R7_INSIDE_README, "and for other lines"))),
        ("N2-r5r2 owner", "N2-r5r2: the INSIDE line is not an exception", planted(
            "deploy/OWNER_GUIDE.md", lambda t: ws_sub(t, R7_INSIDE_OWNER, "Строка"))),
        ("N2-r5r2 D9", "N2-r5r2: D9 does not keep the owner", planted(
            "deploy/SERVER_RUNBOOK.md", lambda t: t.replace(R7_INSIDE_D9, "Спросите ту сессию"))),
        ("B1-r5r2 own show", "B1-r5r2 (c): one's own commits", planted(
            "deploy/inbox/README.md", lambda t: ws_sub(t, R7_OWN_SHOW, "Trust your own commits"))),
        ("N4-r5r2 README", "N4-r5r2: .gitattributes and .lfsconfig", planted(
            "deploy/inbox/README.md", lambda t: ws_sub(t, R7_LFS_README, "`.gitmodules` and"))),
        ("N4-r5r2 code", "round 6 lfs: the code lacks", planted(CODE, lambda t: t.replace('".lfsconfig":', '".lfs":'))),
        ("group code", "round 6 group: the code lacks", planted(CODE, lambda t: t.replace("own_group=True", "own_group=False"))),
        ("R1 owner", "R1: a session opened on a branch", planted(
            "deploy/OWNER_GUIDE.md", lambda t: ws_sub(t, R7_R1["deploy/OWNER_GUIDE.md"], "Любая сессия даст номер"))),
        ("R2 README", "R2: the session on a branch has no single phrase", planted(
            "deploy/inbox/README.md", lambda t: ws_sub(t, R7_R2, "any phrase"))),
        ("R3 README", "R3: the kit chat is not the exception", planted(
            "deploy/inbox/README.md", lambda t: ws_sub(t, R7_R3[0], "never a branch tip"))),
        ("R4 README", "R4: the recovery session is not opened", planted(
            "deploy/inbox/README.md", lambda t: ws_sub(t, R7_R4["deploy/inbox/README.md"], "or anywhere"))),
        ("R5 runbook", "R5: the uninstall of a compromised clone", planted(
            "deploy/SERVER_RUNBOOK.md", lambda t: t.replace(R7_R5["deploy/SERVER_RUNBOOK.md"], "a clean stop"))),
        ("R8 signers", "R8: the comment does not state the shared key", planted(
            SIGNERS, lambda t: "# NOT KNOWN (to be checked): whether this key is shared\n" + t)),
        ("R9 D12", "R9: D12 gives --pull exit 6", planted("deploy/SERVER_RUNBOOK.md", lambda t: t.replace(R7_R9, "and `--pull` too"))),
        ("R10 prompt", "R10: the root CLAUDE.md", planted(
            "deploy/SERVER_PROMPT.md", lambda t: ws_sub(t, R7_R10["deploy/SERVER_PROMPT.md"], "holds rules"))),
        ("R11 001", "R11: tick.py as root", planted(
            "deploy/inbox/001-first-contact.md", lambda t: ws_sub(t, R7_R11, "run it"))),
        ("residual README", "residual: ", planted(
            "deploy/inbox/README.md", lambda t: ws_sub(t, "What this does not protect against", "Notes"))),
        ("residual owner", "residual: ", planted(
            "deploy/OWNER_GUIDE.md", lambda t: ws_sub(t, "двухфакторный вход в GitHub", "пароль"))),
        ("S12 runbook", "S12: a stale number '70 G SHA256'", planted(
            "deploy/SERVER_RUNBOOK.md", lambda t: t + "\nRehearsed: `70 G SHA256:32dP45...`\n")),
        ("R12 STATUS", "R12: the STATUS.md paragraph lacks", planted(
            STATUS, lambda t: t.replace("INSIDE this range", "inside"))),
        # round 7
        ("N1-r6 prompt overclaim", "N1-r6: says --reviewed never applies", planted(
            "deploy/SERVER_PROMPT.md", lambda t: t + "\nnever to a file that a commit INSIDE the range added or changed, or "
                                                     "to counts\n")),
        ("N1-r6 code overclaim", "N1-r6: says --reviewed never applies", planted(
            CODE, lambda t: t.replace("add --verbose to any of them", "a commit INSIDE the range added or changed. add "
                                      "--verbose to any of them", 1))),
        ("N1-r6 changed back", "N1-r6: the INSIDE line is not described", planted(
            "deploy/SERVER_RUNBOOK.md", lambda t: ws_sub(t, R8_CHANGED_BACK["deploy/SERVER_RUNBOOK.md"], "took out again"))),
        ("P1 README block", "P1: the command block of section 2", planted(
            "deploy/inbox/README.md", lambda t: ws_sub(t, R8_README_BLOCK[0], "INSIDE the range"))),
        ("N1-r6 net owner", "N1-r6: a Claude Code file in the net change", planted(
            "deploy/OWNER_GUIDE.md", lambda t: ws_sub(t, R8_NET["deploy/OWNER_GUIDE.md"], "сказал"))),
        ("N1-r6 net prompt", "N1-r6: a Claude Code file in the net change", planted(
            "deploy/SERVER_PROMPT.md", lambda t: ws_sub(t, R8_NET["deploy/SERVER_PROMPT.md"], "after asking anybody"))),
        ("N2-r6 code lfs", "round 7 lfs: the code lacks", planted(
            CODE, lambda t: t.replace('env["GIT_LFS_SKIP_SMUDGE"] = "1"', 'env["GIT_LFS_SKIP_SMUDGE"] = "0"'))),
        ("N2-r6 code inert", "round 7 lfs: the code lacks", planted(
            CODE, lambda t: t.replace("list(GIT_INERT) + list(args)", "list(args)"))),
        ("N2-r6 code hooks", "round 7 hooks: the code lacks", planted(
            CODE, lambda t: t.replace('"core.hooksPath=" + os.devnull', '"core.hooksPath=.git/hooks"'))),
        ("N2-r6 code tamper", "round 7 tamper: the code lacks", planted(
            CODE, lambda t: t.replace("refuse_foreign_report_branch(ctx, remote,", "pass  # (ctx, remote,"))),
        ("N2-r6 code outbox", "round 7 outbox: the code lacks", planted(
            CODE, lambda t: t.replace("is never sent; rename it", "is sent"))),
        ("N2-r6 exit 10 prompt", "N2-r6: exit 10", planted(
            "deploy/SERVER_PROMPT.md", lambda t: ws_sub(t, R8_EXIT10["deploy/SERVER_PROMPT.md"], "If the sync fails"))),
        ("N2-r6 D13", "N2-r6: D13", planted("deploy/OWNER_GUIDE.md", lambda t: t.replace("| D13 |", "| D14 |"))),
        ("N2-r6 owner text", "N2-r6: what the server does with files", planted(
            "deploy/OWNER_GUIDE.md", lambda t: ws_sub(t, R8_N2_TEXT["deploy/OWNER_GUIDE.md"], "Такой человек"))),
        ("N3-r6 look env", "N3-r6: the look of point 2 lacks", planted(
            "deploy/inbox/README.md", lambda t: t.replace("type -a git env grep ls ssh-keygen", "which git"))),
        ("N3-r6 look -uall", "N3-r6: the look of point 2 lacks", planted(
            "deploy/inbox/README.md", lambda t: t.replace("--ignored -uall --", "--ignored --"))),
        ("N3-r6 look platform", "N3-r6: the look of point 2 lacks", planted(
            "deploy/inbox/README.md", lambda t: t.replace("GIT_CONFIG_COUNT=3", "no GIT_CONFIG"))),
        ("N3-r6 old claim", "N3-r6: the old claim about the look is back", planted(
            "deploy/inbox/README.md", lambda t: t.replace("## 4.", R8_LOOK_OLD[0] + "\n## 4.", 1))),
        ("P4 start", "N3-r6: the look of point 2 lacks", planted(
            "deploy/inbox/README.md", lambda t: ws_sub(t, R8_LOOK[0], "before any other git command"))),
        ("STATUS count line", "STATUS: the update command is not said", planted(
            "deploy/inbox/README.md", lambda t: ws_sub(t, R8_COUNT_NO_LINE, "refuses the update on any difference"))),
        ("N4-r6 code", "round 7 expect: the code lacks", planted(CODE, lambda t: t.replace('action="append"', 'action="store"'))),
        ("P8 runbook", "N4-r6/P8: ", planted(
            "deploy/SERVER_RUNBOOK.md", lambda t: ws_sub(t, R8_EXPECT_DOCS["deploy/SERVER_RUNBOOK.md"][1], "x"))),
        ("P2 owner", "P2: the way out of the same-chat loop", planted(
            "deploy/OWNER_GUIDE.md", lambda t: ws_sub(t, R8_P2["deploy/OWNER_GUIDE.md"], "Если прежний чат молчит"))),
        ("P3 README", "P3: the recovery's first id may still come", planted(
            "deploy/inbox/README.md", lambda t: t.replace("## 4.", R8_P3_OLD + "\n## 4.", 1))),
        ("P3 runbook", "P3: who gives the ids", planted(
            "deploy/SERVER_RUNBOOK.md", lambda t: ws_sub(t, R8_P3["deploy/SERVER_RUNBOOK.md"][0], "Then"))),
        ("P5 runbook", "P5: the leftover check", planted(
            "deploy/SERVER_RUNBOOK.md", lambda t: ws_sub(t, R8_P5["deploy/SERVER_RUNBOOK.md"], "Afterwards"))),
        ("P6 runbook", "P6: the level-2 dry run", planted("deploy/SERVER_RUNBOOK.md", lambda t: ws_sub(t, R8_P6, "Once"))),
        ("P7 prompt", "P7: a first id is not said", planted(
            "deploy/SERVER_PROMPT.md", lambda t: ws_sub(t, R8_P7["deploy/SERVER_PROMPT.md"], "A first id comes"))),
        ("P9 runbook", "P9: the workbench of case B", planted(
            "deploy/SERVER_RUNBOOK.md", lambda t: ws_sub(t, R8_P9[0], "update it"))),
        ("round 7 STATUS", "round 7: the STATUS.md paragraph lacks", planted(
            STATUS, lambda t: t.replace("-uall", "-u"))),
        # round 8
        ("N1-r7 code dots", "round 8 dot names: the code lacks", planted(
            CODE, lambda t: t.replace('any(p.startswith(".") for p in parts)', 'False'))),
        ("N1-r7 code mode", "round 8 dot names: the code lacks", planted(
            CODE, lambda t: t.replace('REPORT_FILE_MODE = "100644"', 'REPORT_FILE_MODE = "160000"'))),
        ("N1-r7 code log", "round 8 dot names: the code lacks", planted(
            CODE, lambda t: t.replace('if name.startswith(".") or not name.endswith(".log")', 'if not name.endswith(".log")'))),
        ("N1-r7 code add", "round 8 add by name: the code lacks", planted(
            CODE, lambda t: t.replace('"--literal-pathspecs", "add", "--force"', '"add"'))),
        ("N1-r7 code check", "round 8 commit check: the code lacks", planted(
            CODE, lambda t: t.replace("check_report_commit(ctx, wg)", "pass"))),
        ("N1-r7 old purge text", "round 8: the code still says", planted(
            CODE, lambda t: t + "\n# nothing is lost: the reports are rebuilt from the server state\n")),
        ("N1-r7 prompt dots", "N1-r7: exit 10 does not name", planted(
            "deploy/SERVER_PROMPT.md", lambda t: ws_sub(t, R9_EXIT10_DOTS["deploy/SERVER_PROMPT.md"], "or a link"))),
        ("N1-r7 owner dots", "N1-r7: exit 10 does not name", planted(
            "deploy/OWNER_GUIDE.md", lambda t: ws_sub(t, R9_EXIT10_DOTS["deploy/OWNER_GUIDE.md"], ""))),
        ("N1-r7 incomplete headless", "N1-r7: REPORT NOT COMPLETE", planted(
            "deploy/headless/INBOX_MODE_PROMPT.md", lambda t: t.replace("REPORT NOT COMPLETE", "an error"))),
        ("N1-r7 incomplete runbook", "N1-r7: REPORT NOT COMPLETE", planted(
            "deploy/SERVER_RUNBOOK.md", lambda t: ws_sub(t, R9_INCOMPLETE["deploy/SERVER_RUNBOOK.md"], "`ERROR`"))),
        ("N2-r7 code cmd", "N2-r7: LOCAL_REPORT_BRANCH_FIX is not", planted(
            CODE, lambda t: t.replace('"git -c core.hooksPath=/dev/null worktree prune; "', '"git worktree prune; "'))),
        ("N2-r7 D13 cmd", "N2-r7: the local command is missing", planted(
            "deploy/SERVER_RUNBOOK.md", lambda t: t.replace(R9_LOCAL_CMD, "git branch -D server-sync", 1))),
        ("N2-r7 prompt", "N2-r7: the local report branch is not explained", planted(
            "deploy/SERVER_PROMPT.md", lambda t: ws_sub(t, R9_LOCAL_DOCS["deploy/SERVER_PROMPT.md"], "If it is local"))),
        ("P-7 old", "P-7: the local report branch still says", planted(
            "deploy/SERVER_RUNBOOK.md", lambda t: t + "\n- local: is the same case: tell the owner and wait for the cloud "
                                                      "session.\n")),
        ("N4-r7 no-push", "N4-r7: after D13 a --no-push run", planted(
            "deploy/SERVER_RUNBOOK.md", lambda t: t.replace("a `--no-push` run asks GitHub nothing", "a run"))),
        ("N4-r7 to code", "round 8 to once: the code lacks", planted(
            CODE, lambda t: t.replace("if want != (0, 0):", "if False:"))),
        ("N4-r7 to prompt", "N4-r7: --to once", planted(
            "deploy/SERVER_PROMPT.md", lambda t: ws_sub(t, R9_TO["deploy/SERVER_PROMPT.md"], "At that id"))),
        ("rewritten runbook", "round 8: the warning about a rewritten", planted(
            "deploy/SERVER_RUNBOOK.md", lambda t: ws_sub(t, R9_REWRITE_DOC, "rewritten"))),
        ("N3-r7 env rule", "N3-r7: the env -i rule", planted(
            "deploy/inbox/README.md", lambda t: ws_sub(t, R9_ENV_RULE[0], "runs as git"))),
        ("N3-r7 global", "N3-r7/P-5/P-8: the look lacks", planted(
            "deploy/inbox/README.md", lambda t: t.replace("HOME=/root /usr/bin/git config --global --list",
                                                          "/usr/bin/git config --global --list"))),
        ("P-8 ls", "N3-r7/P-5/P-8: the look lacks", planted(
            "deploy/inbox/README.md", lambda t: t.replace("type -a git env grep ls ssh-keygen", "type -a git env grep "
                                                          "ssh-keygen"))),
        ("P-5 old", "N3-r7/P-5: the old wording is back", planted(
            "deploy/inbox/README.md", lambda t: t.replace("## 4.", R9_LOOK_OLD[0] + "\n## 4.", 1))),
        ("N3-r7 listing", "N3-r7: a signature listing of section 3 without", planted(
            "deploy/inbox/README.md", lambda t: t.replace("env -i PATH=/usr/bin:/bin /usr/bin/git -c gpg.ssh.program", "git -c "
                                                          "gpg.ssh.program", 1))),
        ("N3-r7 count", "N3-r7: a count command without env -i", planted(
            "deploy/inbox/README.md", lambda t: t.replace("env -i PATH=/usr/bin:/bin /usr/bin/git rev-list --count <last id>",
                                                          "/usr/bin/git rev-list --count <last id>"))),
        ("P-1 README", "P-1: 'never by copying", planted(
            "deploy/inbox/README.md", lambda t: ws_sub(t, R9_P1["deploy/inbox/README.md"][1], "by the diff"))),
        ("P-1 old", "P-1: the old 'redoes it' is back", planted(
            "deploy/inbox/README.md", lambda t: t.replace("## 4.", R9_P1_OLD + "\n## 4.", 1))),
        ("P-2", "P-2: no push when", planted("deploy/inbox/README.md", lambda t: ws_sub(t, R9_P2, "If it is there"))),
        ("P-6", "P-6: the recovery session", planted("deploy/inbox/README.md", lambda t: ws_sub(t, R9_P6, R9_P6_OLD))),
        ("P-9", "P-9: the count line", planted("deploy/inbox/README.md", lambda t: ws_sub(t, R9_P9, "With the id"))),
        ("prompt v14", "round 9: the prompt is not v14", planted(
            "deploy/SERVER_PROMPT.md", lambda t: t.replace("# SERVER PROMPT v14 ", "# SERVER PROMPT v13 ", 1))),
        ("runbook v0.23", "round 9: the first line is not DRAFT v0.23", planted(
            "deploy/SERVER_RUNBOOK.md", lambda t: t.replace("DRAFT v0.23 ", "DRAFT v0.22 ", 1))),
        # round 9
        ("N1-r8 code names", "round 9 names git refuses: the code lacks", planted(
            CODE, lambda t: t.replace("def git_refuses_name(", "def name_rule_off(", 1))),
        ("N1-r8 code rule used", "round 8 dot names: the code lacks", planted(
            CODE, lambda t: t.replace(" or git_refuses_name(p) for p in parts)", " for p in parts)", 1))),
        ("N1-r8 code probe", "round 9 git's own check: the code lacks", planted(
            CODE, lambda t: t.replace('"-c", "core.protectHFS=true", ', "", 1))),
        ("N1-r8 code fallback", "round 9 failed checkout: the code lacks", planted(
            CODE, lambda t: t.replace('raise checkout_failed(ctx, head_id, remote, local, rc, err, EXIT_INTERNAL, '
                                      '"git reset -q --hard HEAD")', 'raise SyncError(EXIT_INTERNAL, "reset")', 1))),
        ("N3-r8 code lock", "round 9 stale lock: the code lacks", planted(
            CODE, lambda t: t.replace("    unlock_stale_worktree(ctx)\n", "\n", 1))),
        ("N2-r8 code", "round 9 delivered reply: the code lacks", planted(
            CODE, lambda t: t.replace("if num in delivered:", "if False:", 1))),
        ("N4-r8 code", "round 9 outbox bytes: the code lacks", planted(
            CODE, lambda t: t.replace("outbox_bytes_digest(f) != it.src_sig", "False"))),
        ("N4-r8 old code", "round 9: the code still has", planted(
            CODE, lambda t: t + "\n# if (st.st_size, st.st_mtime_ns) != it.src_sig:\n")),
        ("N5-r8 code", "round 9 not utf-8: the code lacks", planted(
            CODE, lambda t: t.replace("report = text_bytes(report)", 'report = report.encode("utf-8")', 1))),
        ("N1-r8 prompt", "N1-r8: exit 10 does not name a name that git refuses", planted(
            "deploy/SERVER_PROMPT.md", lambda t: ws_sub(t, R10_EXIT10_GIT["deploy/SERVER_PROMPT.md"], "a name"))),
        ("N1-r8 owner", "N1-r8: exit 10 does not name a name that git refuses", planted(
            "deploy/OWNER_GUIDE.md", lambda t: ws_sub(t, R10_EXIT10_GIT["deploy/OWNER_GUIDE.md"], "имена"))),
        ("N3-r8 cmd", "N2-r7: LOCAL_REPORT_BRANCH_FIX is not", planted(
            CODE, lambda t: t.replace("worktree remove --force --force live/state", "worktree remove --force live/state",
                                      1))),
        ("N3-r8 D13 cmd", "N2-r7: the local command is missing", planted(
            "deploy/SERVER_RUNBOOK.md", lambda t: t.replace(R9_LOCAL_CMD, R9_LOCAL_CMD.replace("--force --force",
                                                                                               "--force"), 1))),
        ("P-3 prompt", "P-3: the local command's 'is not a working tree'", planted(
            "deploy/SERVER_PROMPT.md", lambda t: ws_sub(t, R10_P3["deploy/SERVER_PROMPT.md"], "it may fail"))),
        ("P-3 D13", "P-3: D13 does not call", planted(
            "deploy/SERVER_RUNBOOK.md", lambda t: ws_sub(t, R10_D13_P3, "it may fail"))),
        ("P-5 runbook", "P-5: exit 1 is not sent to the owner", planted(
            "deploy/SERVER_RUNBOOK.md", lambda t: ws_sub(t, R10_P5["deploy/SERVER_RUNBOOK.md"], "Report it"))),
        ("P-5 old", "P-5: the old", planted(
            "deploy/SERVER_PROMPT.md", lambda t: t + "\nReport the line to the cloud session (a code problem).\n")),
        ("P-6", "P-6: the prompt lacks", planted(
            "deploy/SERVER_PROMPT.md", lambda t: ws_sub(t, R10_P6[1], "Both are named"))),
        ("P-1 README", "P-1: point 2 lacks", planted(
            "deploy/inbox/README.md", lambda t: ws_sub(t, R10_P1[0], "Push first"))),
        ("P-1 old", "P-1: 'push first' is back", planted(
            "deploy/inbox/README.md", lambda t: t.replace("## 4.", R10_P1_OLD[0] + "\n## 4.", 1))),
        ("P-4", "P-4: gc.auto=0 is not named", planted(
            "deploy/inbox/README.md", lambda t: ws_sub(t, R10_P4, "a line"))),
        ("N2-r8 README", "N2-r8: a removed delivered reply", planted(
            "deploy/inbox/README.md", lambda t: ws_sub(t, R10_N2["deploy/inbox/README.md"][0], "Such a person"))),
        ("N2-r8 D13", "N2-r8: a removed delivered reply", planted(
            "deploy/SERVER_RUNBOOK.md", lambda t: ws_sub(t, R10_N2["deploy/SERVER_RUNBOOK.md"][1], "кто-то"))),
        ("N4-r8 runbook", "N4-r8: the outbox move by content", planted(
            "deploy/SERVER_RUNBOOK.md", lambda t: ws_sub(t, R10_N4["deploy/SERVER_RUNBOOK.md"], "it moves"))),
        ("N5-r8 runbook", "N5-r8: a name that is not UTF-8", planted(
            "deploy/SERVER_RUNBOOK.md", lambda t: t.replace(R10_N5["deploy/SERVER_RUNBOOK.md"], "`NOT sent:", 1))),
        ("STATUS README", "STATUS 8f052f3: README lacks", planted(
            "deploy/inbox/README.md", lambda t: t.replace("HOME=/root /usr/bin/git config --global --list",
                                                          "/usr/bin/git config --global --list"))),
        ("round 9 STATUS", "round 9: STATUS.md lacks", planted(
            STATUS, lambda t: ws_sub(t, R10_STATUS[2], "Сначала push"))),
        ("round 8 STATUS", "round 8: the STATUS.md paragraph lacks", planted(
            STATUS, lambda t: t.replace("--no-textconv --no-ext-diff", "--no-textconv"))),
        ("changelog version", "the newest changelog entry does not name", planted(
            "deploy/SERVER_PROMPT.md", lambda t: re.sub(r"^# SERVER PROMPT v(\d+)", lambda m: "# SERVER PROMPT v%d"
                                                        % (int(m.group(1)) + 1), t, count=1, flags=re.M))),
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
