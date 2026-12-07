# recheck_attack progress (independent checker, attacker lens)

Scratch: /tmp/claude-0/s/914018208470/scratchpad/recheck_attack/
- srv/home/research-trading = clone of /home/user/research @ f002ede + working tree overlay, commit d856b2acb8 (10:29 UTC)
- kit sha256 at start: log/kit_sha256_at_start.txt
- "previous code" = commit 10abfd4 (sync_reports.py sha256 f760d8f1..., same as kit_round2_fix srv/before)

## Steps
1. [done 10:30] read deploy_final_check.md, kit_integrate.md, kit_round2_fix.md, prompt v4 diff
2. [part, 10:45] new tests before(10abfd4)/after as simtrader: test_sync FullCommitId+ScanRound2 before 48 failures (all 12 tests fail incl. tag/ref/replace/N6), after 12 OK; test_tick 2 root tests before 2 FAIL, after OK; test_guard replace test before 4 FAIL, after OK. Logs log/b15/. TODO: own B1 repro script, docs B2-B4 grep.
   Candidate findings so far: R1 cloud merges attacker commit (no cloud-side rule); V12 REVIEW FIRST computed on base..tip not base..id; symlinked .claude dir not flagged.
2b. [done 11:05] recheck_attack_b1.py (12 scenarios) after: ATTACK=3 (S08 REVIEW FIRST range base..tip, S09 symlinked .claude not flagged, S10 cloud rebases on attacker commit) DOS=3 NOTE=3 SAFE=8; before: S01t ATTACK (B1 reproduced: short id -> hostile), after SAFE. logs log/b1_*.out. GitHub docs: 40-hex branch/tag names refused (GH002) [provider docs].
2c. [done 11:20] prev scripts on fixed kit: attack 187 checks 3 unexpected (j07,j16,j22), more 41/0 failed (confirms fixer).
   recheck_attack_scan.py: after 67 checks 26 not as expected (16 secret values in 10 shapes: netrc, 'name value' conf, XML, YAML next-line quoted, pgpass, setdefault, -p short opt, curl -u, annotated py, positional 12-char; paths: FILE:/// upper, //, /./, /../, /, %252F, &#47;, user name alone x3); before 34 (no regression). logs log/scan_*.out
   (times above are approximate; real clock: suites started 10:41 UTC)
3. [done] guard probes recheck_attack_guard.py 26/26 as expected; docs B2/B3/B4 grep ok; doccheck 634 mentions 1 problem (whales README:104), control 10/10; N6: --reviewed only in owner-decision text; attacker text reaches listing (S06, NOTE).
4. [done 10:43] suites all OK (326 tests + 63 guard cases), e2e 7/7 ok, leak check 0 hits. Kit sha256 unchanged at 10:43.
5. [done 10:50] report trading/results/recheck_attack.md: NO-GO, 1 blocking (R1 cloud integrates foreign commits; text fix), non-blocking R2-R7. (B1 variants, N6, B5/N9, N8, guard)
4. [ ] suites as simtrader
5. [ ] report
