# recheck3_attack_r2 progress (2026-12-07)
Scratch: /tmp/claude-0/s/914018208470/scratchpad/recheck3_attack_r2/ (as-sim.sh etc. copied from kit_round3_fix_r2, S= changed)
- 12:52 scratch clone = /home/user/research + working-tree overlay, scratch commit 826256a; sha256 of kit at start: sha_start.txt
- 12:54 suites as simtrader (dev/null 666 before/after): tick 61 OK, sync 114 OK, journal 52/1s, zhao 69, endpoint 5, guard self 18/46/0, test_guard 53/1s, check-config 11, bash -n OK
- 12:56 scripts as simtrader: b1 DOS=4 NOTE=3 SAFE=10 (S08 S09 S10 SAFE); b1signed DOS=3 NOTE=2 SAFE=12; sig3 ATTACK=2 INFO=1 NOTE=3 SAFE=8; guard 26/0; scan 67/19; fca 187/3; fcm 41/0
- 13:00 b1text SAFE=4; recheck_attack_e2e 7/0, 0 hits; operator plant e2e 0 of 19, simtrad masked
- Findings so far: (1) STATUS.md still has OLD R1 rule (key from clone's cloud_signers; accept "made by cloud sessions + signed") -> contradicts README s3 -> blocking candidate (orchestrator file). (2) README s3 point 3 list of "what the server runs" misses trading/gex_levels.py (gex job imports it), bt/, strategies/, and module shadowing (-m from trading/ cwd). (3) grep check fails open when git log errors (unknown last id) / shallow clone truncates whole-history silently. (4) cherry-pick/rebase of foreign commit re-signs it.
- next: write results/recheck3_attack_r2.py (new scenarios), run as simtrader, then report.
- 13:05 results/recheck3_attack_r2.py as simtrader (log scratch log/r2.out): ATTACK=4 (V01b STATUS rule + shared key; V02a/V02b shallow clone fail-open; V03s gex_levels/json shadow under shared key) DOS=2 (V05a/b cert-authority -> fail closed) INFO=1 (V04p fake ssh-keygen on PATH) NOTE=4 (V01a, V02c, V06 cherry-pick/squash re-sign) SAFE=3 (V03o, V04 config/env injection, V05c)
- doccheck 675/0, control 29/29; orchestrator facts reproduced (67/67, 12/12, verify-commit Good); kit sha unchanged
- verdict NO-GO: B1 STATUS.md old rule (orchestrator), B2 README point 3 list wrong (gex_levels.py, bt/, strategies/, -m shadowing). Next: write report.
- 13:12 report written: results/recheck3_attack_r2.md. Verdict NO-GO (B1 STATUS.md old rule, B2 README point 3 list). DONE.
