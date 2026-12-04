# Worker synchronization (F24)

`sync_all_to_supabase(path)` scans local publication payloads in foreign-key order,
then sends only new or changed payloads. Counts returned and published in the sync
marker remain totals, not delta counts. An unchanged run still checks
`sync_schema_version` and publishes a fresh `sync_supabase` completion marker.

## Local checkpoints

- SQLite `sync_checkpoints` stores SHA-256 hashes of canonical JSON payloads,
  natural row keys, normalized destination REST URL, and remote prediction IDs.
  No writer keys are stored. Tables are created lazily, including on legacy DBs.
- Only the last successful destination is retained. Switching projects forces
  full publication and new remote ID mapping; switching back also republishes.
  A trailing slash or explicit `/rest/v1` denotes the same destination.
- Snapshot hashes include the immutable prediction and complete factor payload.
  New/changed snapshots use existing `sync_prediction_snapshot`; factors never
  publish separately. Remote immutable-content checks remain authoritative.
- Cached remote prediction IDs map evaluations even when snapshots are skipped.
  Changed match rows replay their snapshots because the RPC also recomputes
  latest eligibility after fixture corrections.
- Checkpoints replace the previous baseline only after every request, actual job
  state publication, and final completion marker succeeds. Checkpoint replacement
  and tombstone acknowledgement commit together.
- A durable `sync_inflight` marker is committed before data publication. Failure,
  timeout, or process death leaves it present: the next run ignores old hashes and
  republishes the current baseline idempotently. This also repairs partial remote
  writes when local edits were reverted before retry. Successful publication clears
  it in the checkpoint transaction. Local writers are locked during publication.

## Deletions and batches

Existing delete triggers keep explicit natural-key `sync_tombstones`. Missing
rows never imply remote deletion. Tombstones survive failed publication and are
acknowledged only after final success. For each scoped table, deletion requests
finish before current rows publish; a deleted/reinserted key forces an upsert even
if its payload equals the previous hash. Scoped rows and tombstones use batches
of at most 200. Regular table upserts retain `sync_table_to_supabase` batching.
Each prediction and its factors remain one atomic RPC payload.

Whole-sync publication is **not remotely atomic**. Mutable upserts and scoped
row deletions can commit before a later immutable snapshot conflict is rejected.
SQLite rollback cannot undo those remote requests. Keep the failed local DB and
retry/reconcile it; a cold restore cannot recover its unpublished changes. Before
production rollout, reconcile immutable keys against a fresh backup while writers
are paused. A failed sync requires inspection, not an assumption of unchanged
remote state.

## Restore and limits

`state.restore` downloads only published data into a new path and preserves
IDs. It never restores local checkpoints/inflight state. First sync after restore
therefore republishes and verifies snapshots before caching their remote IDs;
subsequent unchanged sync skips them.

### Private replay archives (sync schema version 2)

Apply `20261202074655_prediction_input_sync.sql` after the immutable snapshot
migration before deploying this worker. Publication requires `sync_schema_version`
2 and fails before table writes against version 1. No cloud migration was applied
by the offline verification below.

`prediction_inputs` stores exact UTF-8 `artifact TEXT`, SHA-256, archive schema
version 1, and the referenced prediction ID. JSON is parsed for validation only:
never reserialize the stored text, including whitespace or non-ASCII characters.
The sync schema version and artifact schema version are separate contracts.

- Local initialization creates the side table and immutable triggers, including
  for cold restore; existing legacy databases get the table on first sync.
- Before publication, every archive must have a valid existing positive prediction
  ID, supported schema version matching its JSON object, valid JSON without
  nonstandard NaN/Infinity constants, and matching SHA-256. Invalid archives stop
  publication, not silently disappear.
- Predictions publish first. `sync_prediction_input` receives the mapped remote
  `prediction_id`, original text, schema version, and checksum. Same bytes retry
  safely; different bytes for the same prediction ID are rejected, even if JSON
  values are equivalent. Database constraints independently validate inputs.
- Archive checkpoints hash the mapped payload and retain the remote ID. Skipping
  requires both the same payload and the same mapped ID. Failed archive/final
  marker requests retain the old checkpoint baseline and durable inflight marker;
  retry revalidates and republishes idempotently before marking sync complete.
- Restore fetches archives after predictions, paginates by `prediction_id.asc`,
  validates against restored IDs, and inserts exact text/checksum. Corrupt or
  orphan archives abort the staged restore without publishing the target path.
  Legacy predictions without archives stay nonreplayable; no inputs are invented.
- Archives contain private model/LLM data. RLS is enabled with no client policies;
  `PUBLIC`, `anon`, and `authenticated` have no table privileges or archive RPC
  execution. Only server-side `service_role` can publish/read. The archive RPC is
  `SECURITY INVOKER` with an empty search path. Mutation triggers reject updates,
  deletes, and truncation; only exact idempotent RPC retries are allowed.

This reduces network writes, not local scan/hash cost. No remote drift detection:
a remote reset or out-of-band edit at the same URL requires clearing local
`sync_checkpoints` before the next publication. Run one sync worker per local DB;
existing workflow concurrency still serializes cloud writers. Tombstones are a
pending queue for the active destination, not historical multi-project replication.
Do not discard a DB containing unsynced changes/tombstones to force a restore.

## Offline verification

`worker/tests/test_incremental_sync.py` uses temporary SQLite databases and
`httpx.MockTransport`. Coverage includes unchanged restart, changed row, new
snapshot/factors, cached evaluation mapping, immutable factor rejection, failed
partial/final publication, local revert after failure, destination switch, legacy
DB, cold restore/first sync, explicit durable tombstones, reinserted keys, and
200-row batching. No cloud, live pipeline, or original DB is needed.

Full offline suite, from repository root (suppresses `.env` before imports and
blocks socket connections):

```sh
python worker/tests/run_offline.py
PGLITE_MODULE=C:/tmp/kickodds-pg/node_modules/@electric-sql/pglite/dist/index.js node worker/tests/sync_sql_audit.mjs
```

`test_archive_sync.py` covers exact text/SHA-256 publication, remote-ID remapping,
unchanged checkpoints, changed mapping/destination, immutable mismatch rejection,
archive/final-marker retries, corrupt/orphan rejection, cold restore and legacy
coverage. The SQL audit exercises the actual migrations, private archive grants,
RLS, service-only RPC execution, immutable retries, and malformed inputs.

`config.py` normally reads `.env` on import. For a no-`.env` audit, suppress only
that read before test discovery:

```sh
python -c "from pathlib import Path; from unittest.mock import patch; import unittest; original=Path.read_text; guard=lambda p,*a,**k: '' if p.name=='.env' else original(p,*a,**k); p=patch.object(Path,'read_text',guard); p.start(); suite=unittest.defaultTestLoader.discover('worker/tests',pattern='test_incremental_sync.py'); result=unittest.TextTestRunner(verbosity=2).run(suite); raise SystemExit(not result.wasSuccessful())"
```
