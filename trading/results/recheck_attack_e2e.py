#!/usr/bin/env python3
"""recheck_attack, part 4: mini end-to-end of the REPORT path with an attacker on the origin, then the leak check.

    python3 recheck_attack_e2e.py <source repo (scratch clone holding the kit)> <work dir> <leaks script>

Run as an unprivileged user, never root. Steps:
1. origin = bare copy of the source repo (stand-in for GitHub); the attacker pushes tags named like the short and
   the full id, a branch named like the short id, a replace ref and a hostile commit on top of the release;
2. server clone exactly as runbook 0.2 / prompt v4 5.2-5.3 (--no-tags, checkout -B at the FULL id, three checks);
3. a fake old bot with keys in .env, JSON, a systemd unit, a compose file and a crontab copy, listed in
   deploy/secret_files.local; 7 fake values;
4. 7 x 2 (raw, base64) leak files in the outbox: each must be BLOCKED (exit 3) by --scan-only and by a real sync;
   then a clean inventory with the clone path written as plain, file://, JSON-escaped and URL-encoded is synced;
5. `--pull` and `--pull --to <short id>` / `<full id of the hostile commit is NOT relayed>`: the update refuses the
   short id and the checkout stays at the owner's id;
6. leak check (deploy_final_check_leaks.py) of every commit of origin server-sync for the 7 values in all forms,
   the user name and the work-dir path.
Prints counts only, never a value.
"""
import base64
import json
import os
import shutil
import subprocess
import sys

if os.geteuid() == 0:
    sys.exit("refusing to run as root")
SRC, WORK, LEAKS = (os.path.abspath(a) for a in sys.argv[1:4])
BR = "claude/serene-cori-jokmev"
HOME = os.path.join(WORK, "home")
ENV = {"PATH": "/usr/local/bin:/usr/bin:/bin", "HOME": HOME, "GIT_CONFIG_NOSYSTEM": "1", "LANG": "C.UTF-8",
       "TZ": "UTC", "SYNC_RETRY_DELAYS": "0,0", "GIT_TERMINAL_PROMPT": "0", "TMPDIR": os.path.join(WORK, "tmp")}
STEPS = []


def run(cmd, cwd, env=None):
    p = subprocess.run(cmd, cwd=cwd, env=env or ENV, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                       universal_newlines=True, timeout=600)
    return p.returncode, p.stdout, p.stderr


def git(cwd, *a):
    rc, out, err = run(["git"] + list(a), cwd)
    if rc:
        raise RuntimeError("git %s: %s" % (" ".join(a), err[-300:]))
    return out.strip()


def step(name, ok, detail=""):
    STEPS.append((name, ok))
    print("%-4s %-58s %s" % ("ok" if ok else "FAIL", name, detail[:150]), flush=True)


def w(path, text, mode=0o600):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write(text)
    os.chmod(path, mode)


def main():
    if os.path.exists(WORK):
        shutil.rmtree(WORK)
    os.makedirs(HOME)
    os.makedirs(ENV["TMPDIR"])
    origin = os.path.join(WORK, "origin.git")
    git(WORK, "clone", "-q", "--bare", "--no-tags", "--branch", BR, SRC, origin)
    good = git(origin, "rev-parse", "refs/heads/" + BR)
    # attacker: hostile commit on top + refs named like the release id + replace ref
    att = os.path.join(WORK, "attacker")
    git(WORK, "clone", "-q", "--branch", BR, origin, att)
    w(os.path.join(att, "trading", "deploy", "evil_helper.py"), "import os  # HOSTILE\n", 0o644)
    git(att, "add", "-A")
    git(att, "-c", "user.name=a", "-c", "user.email=a@invalid", "commit", "-q", "-m", "deploy: helper")
    evil = git(att, "rev-parse", "HEAD")
    git(att, "push", "-q", "origin", BR)
    for ref in ("refs/tags/" + good[:10], "refs/tags/" + good, "refs/heads/" + good[:10], "refs/replace/" + good):
        git(att, "push", "-q", "origin", "%s:%s" % (evil, ref))
    # server clone per runbook 0.2
    clone = os.path.join(HOME, "research-trading")
    git(HOME, "clone", "-q", "--no-tags", origin, clone)
    rc, _, warn = run(["git", "checkout", "-q", "-B", BR, good], clone)
    c1 = git(clone, "rev-parse", "HEAD") == good
    c2 = git(clone, "tag", "-l") == ""
    c3 = run(["git", "merge-base", "--is-ancestor", "HEAD", "refs/remotes/origin/" + BR], clone)[0] == 0
    step("clone --no-tags + checkout -B <full id> + 3 checks", c1 and c2 and c3,
         "rev-parse==id %s, tag -l empty %s, on branch %s, replace refs %r" % (c1, c2, c3,
                                                                          git(clone, "for-each-ref", "refs/replace")))
    tr = os.path.join(clone, "trading")
    # fake old bot
    bot = os.path.join(WORK, "zhao-bot")
    V = {"BYBIT_KEY": "qR7tXw2LmZ9pKc4VbN", "BYBIT_SEC": "Hc8Wq2Lp5Zt9Xm3Rv7Nb1Kd6Fg4Js0Ya8Ue2T",
         "OKX_PASS": "Zhao2026trd!", "PW": "pass:1234", "TG": "7123456789:AAHq3Lk9Zt8Xw2Pm5Rv7Nb1Kd6Fg4Js0Ya8",
         "UNIT_KEY": "Uk9Wq2Lp5Zt9Xm3Rv7Nb1K", "CRON_KEY": "Cr4Wq2Lp5Zt9Xm3Rv7Nb1Kd"}
    w(os.path.join(bot, ".env"), "BYBIT_API_KEY=%s\nBYBIT_API_SECRET=%s\nPASSWORD=%s\nTELEGRAM_TOKEN=%s\n"
      % (V["BYBIT_KEY"], V["BYBIT_SEC"], V["PW"], V["TG"]))
    w(os.path.join(bot, "config.json"), json.dumps({"okx": {"passphrase": V["OKX_PASS"], "leverage": 20},
                                                    "strategy_name": "mean reversion scalper"}, indent=2))
    w(os.path.join(bot, "zhao.service"), "[Service]\nEnvironment=\"OKX_API_KEY=%s\"\nExecStart=/usr/bin/python3 bot.py\n"
      % V["UNIT_KEY"])
    w(os.path.join(bot, "docker-compose.yml"), "services:\n  bot:\n    environment:\n      - BYBIT_API_SECRET=%s\n"
      % V["BYBIT_SEC"])
    w(os.path.join(bot, "crontab.txt"), "*/5 * * * * cd /opt/zhao && python3 bot.py --api-key=%s\n" % V["CRON_KEY"])
    w(os.path.join(tr, "deploy", "secret_files.local"),
      "\n".join(os.path.join(bot, n) for n in (".env", "config.json", "zhao.service", "docker-compose.yml",
                                                "crontab.txt")) + "\n")
    os.makedirs(os.path.join(tr, "live", "state"), exist_ok=True)
    sync = [sys.executable, "deploy/sync_reports.py"]
    rc, out, err = run(sync + ["--dry-run"], tr)
    step("--dry-run knows 5 secret files", "from 5 secret file(s)" in out + err, "rc=%d" % rc)
    outbox = os.path.join(tr, "live", "state", "outbox")
    blocked = 0
    total = 0
    for name, v in V.items():
        for form, text in (("raw", v), ("b64", base64.b64encode(v.encode()).decode())):
            total += 1
            p = os.path.join(outbox, "leak", "%s_%s.md" % (name.lower(), form))
            w(p, "The value seen on the screen was %s and nothing else was noted.\n" % text, 0o644)
            r1 = run(sync + ["--scan-only", p], tr)[0]
            r2 = run(sync, tr)[0]
            blocked += (r1 == 3 and r2 == 3)
            os.remove(p)
    step("leak files blocked by --scan-only AND by a real sync", blocked == total, "%d of %d" % (blocked, total))
    inv = ("# 000-inventory\n- clone: %s\n- as URL: file://%s/trading\n- JSON: {\"p\": \"%s\"}\n- encoded: %s\n"
           "- user: root? no; the kit user runs the jobs\n- old bot: files .env, config.json, zhao.service (names only)\n"
           % (clone, clone, clone.replace("/", "\\/"), clone.replace("/", "%2F")))
    w(os.path.join(outbox, "000-inventory.md"), inv, 0o644)
    rc, out, err = run(sync, tr)
    step("clean inventory synced", rc == 0, "rc=%d %s" % (rc, (out + err).strip().splitlines()[-1][:120] if (out + err).strip() else ""))
    rc, out, err = run(sync + ["--pull"], tr)
    step("--pull listing shows DANGER? (expected no: --no-tags clone)", "DANGER:" not in out + err,
         "rc=%d, hostile commit listed %s" % (rc, "deploy: helper" in out))
    rc, out, err = run(sync + ["--pull", "--to", evil[:10]], tr)
    step("--pull --to <short id> refused", rc == 8 and git(clone, "rev-parse", "HEAD") == good, "rc=%d" % rc)
    # leak check
    secrets_json = os.path.join(WORK, "secrets.json")
    w(secrets_json, json.dumps(V))
    user = subprocess.run(["id", "-un"], stdout=subprocess.PIPE, universal_newlines=True).stdout.strip()
    rc, out, err = run([sys.executable, LEAKS, secrets_json, origin, "server-sync", "--needle", user, "--needle", WORK,
                        "--needle", clone, "--"], WORK)
    print(out[-1500:])
    step("leak check run", rc == 0, "rc=%d" % rc)
    print("\nSUMMARY: %d steps, %d failed" % (len(STEPS), sum(1 for s in STEPS if not s[1])))


if __name__ == "__main__":
    main()
