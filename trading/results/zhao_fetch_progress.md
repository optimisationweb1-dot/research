# zhao_fetch_history — progress (resume run, 2026-12-07)

Owned files: trading/deploy/zhao_fetch_history.py, trading/deploy/test_zhao_fetch.py,
trading/deploy/fixtures/exchange_{bybit,bingx,bitunix}.json, trading/deploy/READONLY_KEYS.md.
Scratch: /tmp/claude-0/s/914018208470/scratchpad/zhao_fetch/ (docs/ = saved official doc pages,
mut/run_mut.py = mutation checks, integ/gen.py = mocked end-to-end run, ccxt_old/ = ccxt 4.5.64 and 4.2.100).

## State recovered from the interrupted run
- Previous run made 124 tool calls and died right after its final verification (57 tests OK, pyflakes clean,
  28 mutations caught, report-bridge scan clean). No structured output was returned.
- All four deliverables exist on disk (commit 6d2bc77 "WIP").

## Steps of this run
- [x] 1. Recover state (git log, transcript tail, scratch listing)
- [x] 2. Test suite re-run: 57 tests OK on ccxt 4.5.96. Tool re-read end to end (2591 lines): guard (ccxt fetch wrapper +
  session adapter + self-test; Bitunix client), key policy, scrubber, dry-run, write boundary all present.
- [x] 3. integ/gen.py regenerated mocked outputs for bybit/bingx/bitunix; FINAL journal_audit.py reads each fills.csv as
  'canonical fills.csv' (all 12 columns mapped), with --funding funding.csv --cashflows cashflows.csv, exit 0.
  (Verdict INSUFFICIENT-DATA comes from the synthetic identical trades, not from the schema.)
- [x] 4. Live keyless check (--public-check) re-run: Bitunix OK direct and via proxy; BingX OK via the sandbox egress
  proxy (--allow-env-proxy); Bybit = HTTP 403 CloudFront geo-block from this sandbox (host/path reached).
  Finding: "direct" ccxt calls fail HERE with a certificate error (the sandbox intercepts TLS; requests uses
  certifi when trust_env is off). Added: kind "tls" = clear message, no retry, run stops (was: 52 s of retries
  and a bare "NetworkError").
- [x] 4b. Code changes of this run: TLS diagnosis (_cert_failure, TLS_HELP), BingX empty permission list =
  unverified, real redirect test for the Bitunix transport (local server), RECOMMEND in the no-key message,
  source of Bybit "2 years" cited. Tests: 60 OK; mutation run: 33 of 33 caught (mut/run_mut.py).
- [x] 4c. Spot-check of doc facts against the saved official pages (scratch docs/): Bybit windows / fields / signs OK;
  Bitunix signature + history endpoints OK; BingX: found that the CURRENT docs require fromAccount AND toAccount on
  /openApi/api/v3/asset/transferRecord -> transfers are now asked pair by pair (USDTMPerp <-> fund/spot/stdFutures/
  coinMPerp), test mock made strict. Bitunix note added: closed positions are selected by create time.
- [x] 5. READONLY_KEYS.md reviewed: 80 lines, all 8 cited URLs answer 200 (2026-12-07), wording checked against the saved
  Bybit help article / FAQ, the BingX docs bundle and the earlier Bitunix page fetches; commands match the CLI. No edit needed.
- [x] 5b. Final verification: 60 tests OK on ccxt 4.5.96 and 4.5.64, OK (3 BingX tests skipped) on 4.2.100; pyflakes clean;
  Python 3.8 grammar OK; 33/33 mutations caught; mocked end-to-end outputs pass journal_audit.py (exit 0, canonical
  fills.csv) and `sync_reports.py --scan-only` (clean) for all three exchanges.
- [x] 6. Structured output returned. Nothing committed or pushed (as instructed).

## Not verifiable from the cloud (first real run = first live test)
- Any signed call (no keys here). Bitunix signature = formula of the docs, never accepted by a live server yet.
- Bybit host from this sandbox: HTTP 403 CloudFront geo-block (path reached, body not).
- Sign conventions marked "not verified live" in fetch_report.md (BingX commission / profit, Bitunix fee / funding / hedge side).
