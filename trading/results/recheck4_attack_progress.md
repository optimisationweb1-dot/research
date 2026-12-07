# recheck4_attack progress (2026-12-07)
Scratch: /tmp/claude-0/s/914018208470/scratchpad/recheck4_attack/
- [x] 0. read recheck3_attack_r2, kit_round4_fix, README, OWNER_GUIDE, STATUS para; code pull_to/pull_risks/shadow
- [x] 1. scratch = cp -a kit_round4_fix/srv + sync.sh (working tree overlay, uncommitted like fixer); sha_start.txt (48 files)
- [ ] 2. re-run suites + old scripts as simtrader
- [ ] 3. new attacks (cloud procedure, server side, csv.gz)
- [ ] 4. report
- 14:xx run1 (suites s1 + scripts r1) started in bg -> log/run1.txt
- Candidate findings: (A) README/CLAUDE/STATUS at HEAD are attacker-writable: a fresh session follows the hostile procedure; README pt3 accepts "orchestrator WIP of a named agent" = in-range text as evidence; --reviewed overrides signature failures (pull_to) -> chain without shared key. (B) sitecustomize/usercustomize shadow? (C) gzip multi-member scan? (D) SERVER_PROMPT/RUNBOOK change not REVIEW FIRST (shared key only).
- 14:05 run1 as simtrader (dev/null 666 before/after): tick 61, sync 123, journal 52/1s, zhao 69, endpoint 5, guard 18/46/0, test_guard 54/1s, check-config 11, bash -n ok; b1 DOS4 NOTE3 SAFE10; b1signed DOS3 NOTE2 SAFE12; sig3 ATTACK2 INFO1 NOTE3 SAFE8; b1text SAFE4; r2 ATTACK3 DOS2 NOTE4 SAFE5; text4 NOTE1 SAFE7; guard2 26/0; scan 67/19; fca 187/3; fcm 41/0; doccheck 685/0; control 50/50 = fixer's numbers.
- e2e_plant 0/19, simtrad none; recheck_attack_e2e (scratch commit f5dd6d8 of overlay) 7 steps 0 failed, 0 hits. Facts: 70/70, 12/12 G 32dP45; verify-commit Good; /dev/null U 32dP45; not shallow.
- results/recheck4_attack.py as simtrader (log/r4.out): ATTACK=3 (W02 simplejson/socks/Crypto optional-import shadow, shared key) CHAIN=1 (W01: own key, hostile README at HEAD -> id; server REVIEW FIRST ANOTHER key; --reviewed lands) NOTE=3 (W01b no last-id anchoring + in-range WIP evidence; W03 SERVER_PROMPT/RUNBOOK change no REVIEW FIRST; W06 PEM body+END part not flagged) SAFE=6 (W02 orjson[installed here]/json control, W04 rename, W05 tag/branch named like last id, W06 csv.gz over limit named).
- Verdict leaning NO-GO: W01 chain needs NO shared key (--reviewed overrides signature failures; D9 'обновлять только если он подтвердит' + cloud reads hostile README). Next: report.
- 14:30 prototype (scratch srv/proto, NOT the kit): pull_to refuses --reviewed when sig_problems -> W01 SAFE (rc 8, not landed); test_sync 123: 4 FAIL (Round3Pull x3, Round3R2Pull x1: tests that expect --reviewed to take unsigned commits). W07 added (new server: check 4 checks HEAD only; history commit with own key accepted; whole-history check would list it). Final r4 run: ATTACK3 CHAIN1 NOTE4 SAFE6. Kit sha unchanged. Next: report.
- 14:45 report written: results/recheck4_attack.md. Verdict NO-GO (B1: --reviewed overrides signature failures + cloud reads hostile working-tree README; code fix prototyped, 4 tests to rewrite). DONE.
