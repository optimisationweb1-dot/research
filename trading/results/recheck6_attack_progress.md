# recheck6_attack progress (2026-12-07)

- [x] read round-5/6 reports, STATUS paragraph, README section 3, prompt section 8, runbook section 5/D9, OWNER_GUIDE section 8
- [x] sandbox /tmp/claude-0/s/914018208470/scratchpad/recheck6_attack (copy of kit_round6_fix srv, synced to the working tree; cmp: 0 diffs)
- [x] suites + old scripts + shim as simtrader (log/go1_*): all equal to the fixer's claims
- [x] new scenarios results/recheck6_attack.py (log/m_final.txt): M01 SAFE, M02 SAFE, M03 NOTE (doc overpromise), M04a/b/c NOTE (report branch content on the server disk; LFS egress with git-lfs), M05 SAFE, M06 NOTE, M06f RESIDUAL (boundary (a); README overclaims the look)
- [x] LFS option test (srv/lfst/t.py): GIT_LFS_SKIP_SMUDGE=1 or empty filter.lfs.* stop the egress
- [x] report recheck6_attack.md (verdict GO; N1-r6..N4-r6 non-blocking)
