# Supabase staging validation

Date: 2026-12-03. Project: `kickodds-staging`, ref `nyzjyelymbzbcgugiedo`, Tokyo `ap-northeast-1`, Free/Nano. Verified separate from project `kickodds`. No production writes, deploy, commit, or sports ingestion pipeline run.

## Hosted schema

- Initial preflight: public tables 0; archive absent.
- Baseline schema installed in a transaction through dashboard SQL Editor.
- A dashboard confirmation sequencing mistake installed archive migration before immutable snapshot migration. Attempting immutable migration then failed because `sync_schema_version()` already existed; transaction rolled back. No production project involved.
- Recovery on empty staging: ran reviewed immutable migration with its version-function declaration changed to `CREATE OR REPLACE`, then restored version 2 in the same transaction. Repository migration files unchanged.
- Final inspection: 15 public tables, sync schema version 2, both snapshot/scoped RPCs present, snapshot unique constraint and partial latest index present, archive table present.
- Dashboard execution did not register Supabase CLI migration history. Do not run `db push` against staging blindly. Reconcile applied SQL/history first, or use a fresh test project to prove canonical baseline → immutable → archive order. Canonical SQL order already passed local PGlite, not a clean hosted migration-history test.

## Real hosted checks

10 SQL check groups passed under actual `service_role`, `anon`, and `authenticated` role switching. Synthetic fixture changes were rolled back:

1. Stable snapshot ID and factors on identical retry.
2. Changed snapshot rejected.
3. Latest excludes backfill/postkickoff snapshots.
4. Invalid factor rolls back snapshot insertion.
5. Scoped tombstone preserves unseen row; invalid upsert rolls back deletion.
6. Exact Unicode archive bytes/hash and immutable retry.
7. Bad archive checksum and direct update rejected.
8. Anonymous public prediction reads allowed; archive reads, writes and writer RPC denied.
9. Authenticated archive reads and RPC denied.
10. All public tables have RLS; sync RPCs use SECURITY INVOKER.

13 real PostgREST/worker checks passed:

- Intentionally interrupted publication **after remote archive success** retained durable local inflight marker and did not advance checkpoints.
- Retry published archive and cleared inflight; another unchanged sync succeeded.
- Two concurrent cold writers succeeded; only one immutable snapshot existed.
- Remote archive preserved exact UTF-8 TEXT/SHA256.
- Publishable key read public prediction but could not read archive or invoke writer RPC.
- Cold restore preserved remote prediction ID 6, exact archive bytes, and foreign-key integrity; restored DB republished successfully.

4 web adapter/health checks passed against real staging PostgREST:

- Embedded match/team/competition/prediction mapping.
- Date-range list request returned exactly one synthetic match with latest prediction.
- Cloud HEAD counts and per-job readiness queries.
- Health handler returned 503/degraded for missing ingestion/predict/evaluate job states. No fabricated OK jobs were inserted.

Security Advisor rerun displayed 0 errors, 0 warnings, 1 informational suggestion. Informational detail not inspected; not a security certification.

## Data and secrets

Persisted staging fixture: 8 seeded competitions, 2 synthetic teams, 1 synthetic match (`stage_e2e_match`, kickoff 2099), 1 prediction and 1 private synthetic archive, plus sync completion logs. These are test data, not real forecasts or evidence of accuracy. Kept for repeat inspection; not copied to production.

Production `.env` was not read. Worker config import was guarded to suppress `.env` loading. Staging secret/publishable keys were passed from dashboard to local test processes in memory; not written to credentials files or printed. Browser key buffer cleared. Temporary localhost receiver stopped.

Evidence (Hermes scratch):

- `C:/Users/user/AppData/Local/hermes/cache/scratch/kickodds-staging-audit.sql`
- `C:/Users/user/AppData/Local/hermes/cache/scratch/kickodds-staging-e2e/result.json`
- `C:/Users/user/AppData/Local/hermes/cache/scratch/kickodds-staging-e2e/web-result.json`
- `C:/Users/user/AppData/Local/hermes/cache/scratch/kickodds-staging-e2e/{source,writer-0,writer-1,restored}.db`

## Follow-up verification (2026-12-03)

- Rebuilt **only staging application tables/functions**, removing prior synthetic fixtures. Applied exact repository baseline → immutable → archive SQL in canonical order in one transaction. Hosted result: version 2, 15 tables. No production schema change. CLI migration history still not registered; dashboard SQL is the recorded deployment method, and blind `db push` remains prohibited.
- Real hosted cold restore with **505 synthetic matches** across 500-row pages passed. `state.restore` also checked FK/integrity. Synthetic pagination rows cleaned afterward. Evidence: `C:/Users/user/AppData/Local/hermes/cache/scratch/kickodds-pagination/result.json`.
- Fresh offline Python 91/91, SQL PGlite 10 groups, web Node 10 entries / DB 9 assertions, lint, TypeScript and production build passed again. Next build reported loading existing `.env.local`; its values were not read or printed by agent. This build is not evidence of staging-rendered smoke.
- Production application-data backup (read-only REST) verified at `D:/KickOdds-backups/20261203T050529Z`: 347 predictions, 116 evaluations, 224 matches. File hashes/core FK references passed. Not a full PostgreSQL/schema/auth/storage dump; cross-table transactional consistency not claimed. Original local archive has 761 predictions, so reconciliation is required before any production write.
- Verified hosting: Vercel team `mark-98bb`, project `kickodds`, project ID `prj_et6AnAvyzT8oz5lvk2Z7H1BdhIwc`, root `web`, domain `https://kickodds-id.vercel.app`, production revision `09172ab`. GitHub credential manager grants repository admin access; hosted writers remain unchanged.

## Independent local archive repair

Parent verified hashes and reran `reconciliation-check.py` for `C:/Users/user/AppData/Local/hermes/cache/scratch/kickodds-legacy-independent-ivsgytif/`. Source SHA256 remains `7d3e071debd0516b2b8fb26de3eaca56d10254826b9d7c78ce91b4d266794085`. Repaired copy preserves 761 prediction payloads (except derived is_latest) and 2926 factors. Removes 102 invalid evaluations, 102 same-day unsafe H2H, 29 unverified availability, 24 legacy backtests; queues 257 tombstones. Integrity/FK pass, 761 unique immutable keys, no local snapshot conflicts. This does not authorize syncing stale local mutable tables over newer cloud state; remote/local comparison is separate. Earlier 84 confirmed H2H leakage cases differ from conservative 102 same-day removals.

## Representative hosted reconciliation pass

Remote backup repair independently rechecked: all 14 table hashes, source hashes, FK/integrity passed; all 116 remote evaluations referenced predictions created at/after kickoff. Preserved 347 prediction payloads and 1318 factors. Remote/local immutable comparison: 163 identical overlaps, no conflicts, 598 local-only, 184 remote-only. Numeric IDs are not portable (146 shared IDs refer to different keys).

Created new `kickodds-rollout-remote/reconciled-union.db`, retaining remote mutable state and merging local-only snapshots/factors with fresh IDs: **945 predictions, 3677 factors, 224 matches**. Source hashes unchanged. SHA256 `ea984bbe310fe025ae5854fa44740b744d4f5572e29e793a86f5a42173a33548`.

Actual staging publication and cold restore passed for this representative union. Exact normalized immutable keys/payloads and factor multisets match; FK/integrity passed; restored state republished successfully. Hosted counts: matches 224, predictions 945, factors 3677, H2H 446, news 968, availability/evaluations/backtests 0. No legacy input archives fabricated. Evidence: `C:/Users/user/AppData/Local/hermes/cache/scratch/kickodds-rollout-remote/staging-representative-result.json`. Wrapper timed out at 300 seconds, but child continued and wrote verified terminal pass; process exit and result checked separately.

## Current prediction runtime check

Fresh process using fixed `predict.py` on a new copy of real fixture ingestion completed: 108 new predictions and 108 exact replayable input archives; evaluator processed 95 finished matches. Every new prediction was checked strictly before kickoff, matched archive completion timestamp, and reproduced its persisted numeric/conclusion output. Parent rechecked result file, DB integrity and FK. Evidence: `kickodds-rollout-remote/live-prediction-fixed-result.json` and `live-prediction-fixed.db` under Hermes scratch. Gemini key intentionally absent; deterministic qualitative fallback only. This was a separate prediction/evaluation check with existing news, **not** a successful full news pipeline or prospective accuracy measurement. No cloud writes.

## Remaining gates

Representative reconciliation and hosted cold restore passed; production rollout is not yet approved by validation.

- Canonical hosted SQL order is verified. Dashboard SQL does not populate CLI migration history; keep using reviewed SQL deployment and prohibit blind `db push` until history is reconciled.
- Representative immutable merge, factor ID mapping, and >500 pagination passed. Fixture-correction REST coverage still requires verification. Resumed 2026-12-04: prior agent failed provider quota before creating test data (inspect found none). Staging browser session now requires user login; local SQL fixture-correction and web corrected-fixture tests pass.
- Rendered production-build web server connected exclusively to staging passed five mobile pages (390px), all detail tabs, empty search, no JS errors, no overflow, and zero axe WCAG A/AA violations. Evidence: `C:/Users/user/AppData/Local/hermes/cache/scratch/kickodds-qa/cloud-smoke-result.json`. Health remained 503/degraded, correctly reporting 224 matches and 945 predictions; no fabricated successful jobs.
- Initial real upstream pipeline failed closed: OpenFootball `2023-24/tr.1.json` returned HTTP 404. Upstream directory inspection confirmed TR/BE lack 2023-24 files. Removed those two from three-season feeder coverage; supported OpenFootball history is top five leagues plus PT/NL/AT. Required-source HTTP/network/malformed failures still propagate. Parent verified both changed-file hashes and reran 92 offline tests successfully. Independent scoped review `deleg_dddb79cb` passed both files; parent matched both hashes. Fresh scratch rerun completed fixtures (122 matches, 204 standings, 122 summaries, 1220 forms, 74 xG fills, 30 lineups, 450 historical H2H), then failed closed on a configured RSS HTTP 403. RSS fix identified request identity filtering: truthful `KickOdds/1.0 RSS reader` User-Agent replaced Chrome spoofing; direct live six-feed fetch returned 176 articles, required-source failures still abort. Parent verified both fix hashes; final Python 96 tests, SQL 10 groups, web tests/lint/types/build and production dependency audit (0 vulnerabilities) passed. Full pipeline rerun passed: fixtures 122, news 383, predicted lineups 8, predictions 108, evaluated matches 95; all four required jobs recorded actual OK states. SQLite totals: matches 224, predictions 1053, input archives 108, evaluations 95. Scoped RSS review `deleg_5b4c53ba` passed; parent matched both hashes. These results use deterministic qualitative fallback with Gemini unset. Staging publication/cold restore of this exact real-run DB passed: 1053 predictions, 4068 factors, 108 byte-identical archives, 95 evaluations, all required jobs OK. Evidence: `kickodds-rollout-remote/live-hosted-result.json`; restored DB SHA256 `5b99ea2923d762eebab156b6bba85a072a7a77a782d85382fc792930792ce15a`. Production schema/data remain unchanged. Old articles with valid 2017 timestamps are excluded by the prediction query's seven-day input window. Missing/malformed publication dates still fall back to current time; this existing provenance limitation is not covered by the UA fix. Cloud-only production-build health now returns HTTP 200/status ok with 224 matches and 1053 predictions; five-page mobile/browser/tab/search/axe smoke passed again. One initial repeat reported a single axe violation without details; rerun with per-page persisted diagnostics passed zero violations. Keep this transient check recorded rather than claiming no failed attempts.
- Production scheduled writers (workflow IDs 431283377/431283378) disabled temporarily; API verified no active writer runs. Final application-data backup `D:/KickOdds-backups/20261203T070357Z` verified all 14 hashes identical to reconciled earlier backup. Read-only public catalog captured separately (156 columns, 48 constraints), SHA256 `0b0751e997c265e0c2287f4fcb1d81cab08f0e245a03753a105826704687d412`. This is application data plus public catalog, not full auth/storage/config backup. Parent reran recovery rehearsal successfully: 14 tables/5413 rows, exact typed payloads, 14 FK checks, schema/index/policy agreement, sequence collision floors and injected transaction rollback. Verified 7 artifact hashes and copied recovery directory to `D:/KickOdds-backups/20261203T070357Z/recovery` for durable private retention. Exact historical sequence values and full platform ACL/auth/storage restoration are not claimed. Reviewed additive production migrations now committed successfully in guarded SQL transaction: schema version 2, original 347 predictions and 1318 factors preserved. Production publication and reconciliation cold restore passed: 1053 immutable snapshots, 4068 factors, 108 exact archives, 95 evaluations; all original 347 remote payloads preserved. Initial publication found missing legacy tombstones (consumed by staging); parent replayed 310 verified tombstones from remote-repaired.db and verified all 14 application table counts now match real-run source. Final restored SHA256 ac5a833d8f827e99cfd1cfe11dd31dcbc5c0f64648b5d506fe262859f9c1031e. Evidence: production-reconciliation-result.json. Cloud-only production-build smoke against production passed five pages/mobile/tabs/search/axe with health HTTP 200/status ok; matches 224/predictions 1053/backtests 0. Preserved postpublication DB/result and reconcile script in private backup postpublication directory. Published code 79633b7; follow-up 9d84974 fixes GitHub job-level runner.temp context with RED/GREEN regression. GitHub Quality gates run 47247318495 passed. Vercel deployment dpl_Ez3Sqa47w2KKBGnZSucppPhd3uSf READY at commit 9d8497418a46b81ca43b234c755c98a52b894c09. Public five-page mobile/tabs/search/axe smoke passed; health 503/degraded truthfully reports previous-day job freshness. Both writer workflows re-enabled and verified active. Full update workflow 47247652850 restored 1053 predictions/108 archives, then failed closed at RSS HTTP 202. Unsynced DB preserved as artifact 15793613481. Credential-free hosted probe 47247975308 proved BBC/Guardian/Sky HTTP 200 valid XML; ESPN com/co.uk variants all HTTP 202 empty. Removed unsupported ESPN direct RSS from mandatory coverage, retained ESPN whitelist and Google News search coverage; strict failure behavior unchanged. Regression RED/GREEN verifies supported feed set.
- User explicitly authorized commit/push after safety checks pass. Final independent review rejected the current code: `predict.run` reused loop-start time after computation crossed kickoff, allowing a late forecast to appear prospective. Clock-controlled reproduction stored 19:59:59 despite insertion at 20:00:20 for kickoff 20:00:00, then evaluation accepted it. Fix now samples per-match input time and rechecks actual completion immediately before insertion, skipping completion at/after kickoff. Prediction/archive share completion created_at; archive as_of stays separate. Parent verified all three fix hashes and reran 95 tests successfully, including crossing-kickoff, before-kickoff completion/replay, and long-loop cases. Independent fix re-review `deleg_1555a211` passed with 19 guarded scoped tests; parent verified all three matching hashes. Timestamp blocker resolved; no push yet. Eight critical reviewer file hashes verified; pre-review scope changes were limited to staging documentation and independently reviewed OpenFootball files.
- Reviewer confirmed whole-sync remote partial publication is possible before a later immutable conflict. Individual RPC transactions are atomic; the entire sync is not. Preserve failed local DB artifacts and reconcile before retry; fresh backup/conflict checks with paused writers remain production gates. See `docs/SYNC.md`.
- Prospective accuracy collection remains required after launch; historical inputs were not fabricated.
