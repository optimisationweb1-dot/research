#!/usr/bin/env python3
"""kit_round3_fix: the 12 update-path scenarios of recheck_attack_b1.py, run in a SIGNED world.

    python3 results/kit_round3_fix_b1signed.py <trading dir of the kit to test> [--keep]

recheck_attack_b1.py (written by the round-2 checker, not changed here) builds an origin, a cloud clone, an attacker
clone and a server clone per scenario, with no commit signed and no deploy/cloud_signers. Since round 3 the kit
checks every coming commit against deploy/cloud_signers at HEAD, so in that unsigned world EVERY update stops with
REVIEW FIRST ("cannot verify: no key pinned"): S10 is then safe for a reason that has nothing to do with the attack.
This wrapper runs the same scenario code with one change: the cloud clone signs every commit (also the commits that
`git pull --rebase` re-creates in S10) with a throwaway ed25519 key made here, and the first commit the servers start
from pins that key in trading/deploy/cloud_signers. The attacker's commits stay unsigned. So a stop is now caused by
the attacker's commit, and an update to a clean cloud release must still go through (S12).

Run it as an unprivileged user (never root). Nothing here touches the network or a real repository; the key is made
in the scenario's temp folder and removed with it.
"""
import importlib.util
import os
import shutil
import subprocess
import sys

if os.geteuid() == 0:
    sys.exit("refusing to run as root (run as the unprivileged sandbox user)")
HERE = os.path.dirname(os.path.abspath(__file__))
KEYGEN = shutil.which("ssh-keygen")
if not KEYGEN:
    sys.exit("needs ssh-keygen (package openssh-client)")
if len(sys.argv) < 2:
    sys.exit(__doc__)

spec = importlib.util.spec_from_file_location("recheck_attack_b1", os.path.join(HERE, "recheck_attack_b1.py"))
b1 = importlib.util.module_from_spec(spec)
spec.loader.exec_module(b1)                    # module level only: its main() runs when it is the main program

KEY = os.path.join(b1.ROOT, "test_cloud_key")
subprocess.run([KEYGEN, "-q", "-t", "ed25519", "-N", "", "-C", "test-cloud", "-f", KEY], check=True,
               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
with open(KEY + ".pub") as f:
    PUB = " ".join(f.read().split()[:2])
_orig_init = b1.World.__init__


def _signed_world(self, name):
    _orig_init(self, name)
    for k, v in (("commit.gpgsign", "true"), ("gpg.format", "ssh"), ("user.signingkey", KEY), ("gpg.ssh.program", KEYGEN)):
        b1.git(self.cloud, "config", k, v)
    # the version every server of the scenario starts from pins the cloud key
    self.c0 = self.cloud_commit({"trading/deploy/cloud_signers": '# test key only\n* namespaces="git" %s\n' % PUB},
                                "C0b: pin the cloud key")


b1.World.__init__ = _signed_world

if __name__ == "__main__":
    print("signed world: cloud commits signed with a throwaway key; attacker commits unsigned")
    b1.main()
