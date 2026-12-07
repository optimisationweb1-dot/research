# kit_round7_fix progress

Started 2026-12-07. No earlier progress file for this key. Sandbox: /tmp/claude-0/s/914018208470/scratchpad/kit_round7_fix/
(copy of kit_round6_fix sandbox; clones reset to cabffa9 = kit ee5ae96; helpers S= changed, r6 script + STATUS copy added).

## Steps
- [x] read kit_round6_fix.md, recheck6_attack.md, recheck6_operator.md, STATUS cloud-rule paragraph (9681aff), README/prompt/runbook/OWNER_GUIDE, doccheck
- [x] finding: the STATUS look "никаких GIT_*, PATH только из системных папок" false-alarms in a real cloud container
      (platform sets GIT_CONFIG_COUNT=3, GIT_SSL_CAINFO, GIT_EDITOR, GIT_ASKPASS, GIT_TERMINAL_PROMPT; PATH has toolchains);
      README gets a platform-aware, followable version (type -a git env grep ssh-keygen); orchestrator proposal in report
- [x] decision N2-r6: REFUSE (new exit 10) before any checkout of a report-branch tip that holds paths the kit never writes;
      all kit git calls with git-lfs inert and core.hooksPath=/dev/null; outbox never sends CLAUDE.md/AGENTS.md names
- [x] base runs as simtrader 19:11-19:17 (devnull 666): suites 63/155/52(1s)/69/5/54(1s), guard 18/46/0, 11 jobs, bash-n;
      scripts b1 D4N3S10, b1signed D4N3S10, sig3 D1I1N2S10, b1text S4, r2 A1D3N2S8, text4 N1S7, r4 N1S13, text4r2 N3S7,
      r4r2 S6, text5 N1S4, r5 A1N1S11, text5r2 N1S5, r5r2 N2S6, text6 R1S7, r6 N5R1S3; guard2 26/0, scan 67/19,
      fca 187/3, fcm 41/0; doccheck 799/0, control 157/157
- [x] code: GIT_INERT (-c core.hooksPath=/dev/null, empty filter.lfs.*), GIT_LFS_SKIP_SMUDGE/PUSH; report_path_foreign,
      foreign_report_paths, refuse_foreign_report_branch -> EXIT_TAMPERED=10 before any checkout; outbox skips CLAUDE.md
      names; --expect append + single_expect (twice -> 8) + parse_expect (malformed early; missing at the id -> 8);
      INSIDE texts "taken out again or changed back"; STOP line names the clean-check rule for a net Claude file
- [x] tests Round7Units(3) Round7Sync(5) Round7Pull(5): new code 13/13 OK; old code 12 FAIL + 1 ERROR
      (first try of "missing --expect before anything" broke 14 old tests: reverted to listing-first for a missing line)
- [x] docs: README (s2 block, sync exit 10, server-sync note, P7, look N3-r6/P4 platform-aware, counts w/o line,
      point 3 N3-r6 + P2, point 4 net-change rule, recovery P3, residual (a)), prompt v12, runbook v0.21 (0.2 P7,
      s1 exit 10, s4, s5 steps 1/2 + case B P9 + TAMPERING bullet, s6 P6, D9 P3/P5/net rule, D13, changelog),
      OWNER_GUIDE (P2, net rule, P7, D9, D13, s7 P5, s8 p4), headless prompt exit 10
- [x] doccheck round7_problems + 30 plants: 810/0, control 187/187
- [x] model results/kit_round7_fix_text.py (L01-L06): new text SAFE5 RESIDUAL1; round-6 text ATTACK4 RESIDUAL1 SAFE1
- [x] final runs 19:28-19:39 (devnull 666 everywhere): before: new tests on old code 12F+1E, new doccheck on old docs 73,
      model on old text A4 R1 S1; after: suites 63/168/52(1s)/69/5/54(1s) OK, guard 18/46/0, 11 jobs, bash-n; scripts
      literal = base except r6 N5R1S3 -> A1N2R1S5 (M04a-c SAFE, M02 'ATTACK' = old expectation of double --expect);
      shim = round-6 shim exactly; text7 R1S5; doccheck 810/0, control 187/187; real history c7d2bca..cabffa9 20/20 signed,
      only REVIEW FIRST = cloud_signers comment change of ee5ae96 (true stop)
- [x] report trading/results/kit_round7_fix.md complete. DONE.
