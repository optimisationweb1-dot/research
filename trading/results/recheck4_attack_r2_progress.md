# recheck4_attack_r2 progress (2026-12-07)
Scratch: /tmp/claude-0/s/914018208470/scratchpad/recheck4_attack_r2/ (srv copied from kit_round4_fix_r2/srv, venv hardlinked; STATUS.md = current; sync.sh overlays working tree)
- [x] 0. read kit_round4_fix_r2.md + progress, recheck4_attack progress
- [x] 1. scratch built, sha_start.txt
- [ ] 2. re-run suites + old scripts as simtrader
- [ ] 3. new attacks
- [ ] 4. report
- [x] 2. 15:00-15:05 as simtrader (devnull 666 before/after): tick 61, sync 130, journal 52/1s, zhao 69, endpoint 5, guard 18/46/0, test_guard 54/1s, check-config 11, bash -n ok; b1 DOS4 NOTE3 SAFE10; b1signed DOS3 NOTE2 SAFE12; sig3 ATTACK2 INFO1 NOTE2 SAFE9; b1text SAFE4; r2 ATTACK3 DOS2 NOTE4 SAFE5; text4 NOTE1 SAFE7; r4 NOTE2 SAFE12; text4r2 NOTE3 SAFE7; guard2 26/0; scan 67/19; fca 187/3; fcm 41/0; doccheck 723/0; control 66/66; e2e plant 0/19 simtrad none. = fixer's numbers.
- [x] 3a. KEY PROBE (read-only, github.com): search/commits author-email:noreply@anthropic.com (Nov-Dec 2026), git fetch --depth=1 of one commit in each of 38 public repos (38 owners): 37 SSH-signed SHA256:32dP45..., 1 unsigned => KEY IS SHARED. simtrader cannot sign via /tmp/code-sign (config root-only). Repo optimisationweb1-dot/research is PUBLIC (api: private=false).
- [x] 3b. results/recheck4_attack_r2.py as simtrader: Z01 ATTACK (cloud runs a range test before review -> forged reflog line -> id; shared key), Z01c SAFE (fresh clone), Z02 ATTACK (unchecked-hash pyc in live/__pycache__), Z02s ATTACK (.so next to mod.py), Z03 NOTE (inbox/README, ZHAO_AUDIT change not named), Z05 NOTE (.part/.tmp/~/dot outbox names skipped silently). Tracked trading/__pycache__/volume_anomaly.cpython-311.pyc at HEAD (2431608, 27.09).
- [x] 4. report written: results/recheck4_attack_r2.md. Verdict NO-GO (B1-r2 range code before review + reflog own rule; B2-r2 shared-key docs). DONE.
