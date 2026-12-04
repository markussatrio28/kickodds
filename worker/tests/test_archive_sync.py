"""Private replay archives survive publication and cold restore byte-for-byte."""
from contextlib import closing
import hashlib
import json
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
from unittest.mock import patch

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
# Guard config imports even when this file runs without run_offline.py.
_exists = Path.exists
with patch.object(Path, 'exists', lambda path: False if path.name == '.env' else _exists(path)):
    import db
    import state


class ArchiveSyncTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / 'source.db'
        db.init_db(self.path)
        with db.get_conn(self.path) as conn:
            conn.execute("INSERT INTO teams(id,name,short_name,abbreviation,updated_at) VALUES('t','T','T','T','2026-01-01')")
            conn.execute("INSERT INTO matches(id,competition_code,season,home_id,away_id,kickoff_utc,updated_at) VALUES('m','EPL','2026','t','t','2026-12-05','2026-01-01')")
            conn.execute("INSERT INTO predictions(match_id,version,p_home,p_draw,p_away,lambda_home,lambda_away,confidence,conclusion,created_at) VALUES('m','H2',50,25,25,1.5,1,'Sedang','test','2026-12-01T12:00:00Z')")
        self.text = '{\n  "schema_version": 1, "private": "LLM raw café", "numeric": {}\n}\n'
        self.digest = hashlib.sha256(self.text.encode('utf-8')).hexdigest()
        self.requests = []
        self.remote_id = 101
        self.failure = None
        self.remote_archives = {}
        self.destination = 'https://offline.invalid'

    def insert_archive(self, **changes):
        row = dict(prediction_id=1, schema_version=1, artifact=self.text, sha256=self.digest)
        row.update(changes)
        with db.get_conn(self.path) as conn:
            conn.execute('INSERT INTO prediction_inputs(prediction_id,schema_version,artifact,sha256) VALUES(:prediction_id,:schema_version,:artifact,:sha256)', row)
        return row

    def respond(self, request):
        payload = json.loads(request.content)
        name = request.url.path.rsplit('/', 1)[-1]
        self.requests.append((name, payload))
        if self.failure and self.failure(name, payload):
            return httpx.Response(500, text='offline failure')
        if name == 'sync_schema_version':
            return httpx.Response(200, json=2)
        if name == 'sync_prediction_snapshot':
            return httpx.Response(200, json=[dict(payload['prediction'], id=self.remote_id)])
        if name == 'sync_prediction_input':
            identity = (request.url.host, payload['prediction_id'])
            previous = self.remote_archives.get(identity)
            if previous is not None and previous != payload:
                return httpx.Response(409, text='immutable archive content mismatch')
            self.remote_archives[identity] = payload
        return httpx.Response(200, json=[])

    def sync(self):
        self.requests.clear()
        client = httpx.Client(transport=httpx.MockTransport(self.respond))
        with patch.object(db, '_get_sb_credentials', return_value=(self.destination, 'test-key')), patch('httpx.Client', return_value=client):
            return db.sync_all_to_supabase(self.path)

    def archives(self):
        return [payload for name, payload in self.requests if name == 'sync_prediction_input']

    def test_init_publish_remaps_id_preserves_text_and_skips_unchanged(self):
        local = self.insert_archive()
        counts = self.sync()
        self.assertEqual(counts['prediction_inputs'], 1)
        self.assertEqual(self.archives(), [dict(local, prediction_id=101)])
        self.assertLess([n for n, _ in self.requests].index('sync_prediction_snapshot'), [n for n, _ in self.requests].index('sync_prediction_input'))
        self.sync()
        self.assertEqual(self.archives(), [])
        with db.get_conn(self.path) as conn:
            self.assertEqual(conn.execute("SELECT remote_id FROM sync_checkpoints WHERE table_name='prediction_inputs'").fetchone()[0], 101)

    def test_invalid_local_archive_never_publishes(self):
        cases = [dict(sha256='0' * 64), dict(artifact='not json'),
                 dict(schema_version=2), dict(artifact='[]'),
                 dict(artifact='{"schema_version":true}'), dict(artifact='{"schema_version":1,"value":NaN}')]
        for changes in cases:
            with self.subTest(changes=changes):
                with db.get_conn(self.path) as conn:
                    conn.execute('DROP TABLE prediction_inputs')
                    from model.replay_archive import init_archive_schema
                    init_archive_schema(conn)
                if 'artifact' in changes:
                    changes['sha256'] = hashlib.sha256(changes['artifact'].encode()).hexdigest()
                self.insert_archive(**changes)
                with self.assertRaisesRegex(ValueError, 'archive'):
                    self.sync()
                self.assertEqual(self.archives(), [])

    def test_orphan_archive_never_publishes(self):
        with closing(sqlite3.connect(self.path)) as conn, conn:
            conn.execute('INSERT INTO prediction_inputs VALUES(9,1,?,?)', (self.text, self.digest))
        with self.assertRaisesRegex(ValueError, 'archive'):
            self.sync()
        self.assertEqual(self.archives(), [])

    def remote_rows(self):
        with db.get_conn(self.path) as conn:
            rows = {table: [dict(r) for r in conn.execute(f'SELECT * FROM {table}')]
                    for table in state.TABLES}
        for table in ('predictions', 'prediction_inputs'):
            for row in rows[table]:
                row['id' if table == 'predictions' else 'prediction_id'] = 101
        return rows

    def restore(self, rows, target):
        def respond(request):
            table = request.url.path.rsplit('/', 1)[-1]
            offset = int(request.url.params['offset'])
            self.requests.append((table, dict(request.url.params)))
            return httpx.Response(200, json=rows.get(table, [])[offset:offset + 1])
        client = httpx.Client(transport=httpx.MockTransport(respond))
        with patch.object(state, '_get_sb_credentials', return_value=('https://offline.invalid', 'test-key')), patch('httpx.Client', return_value=client):
            return state.restore(target)

    def test_restore_preserves_remote_id_exact_text_and_empty_legacy(self):
        self.insert_archive()
        rows = self.remote_rows()
        target = Path(self.temp.name) / 'restored.db'
        counts = self.restore(rows, target)
        self.assertEqual(counts['prediction_inputs'], 1)
        with db.get_conn(target) as conn:
            self.assertEqual(tuple(conn.execute('SELECT * FROM prediction_inputs').fetchone()), (101, 1, self.text, self.digest))
            with self.assertRaisesRegex(sqlite3.IntegrityError, 'immutable'):
                conn.execute('UPDATE prediction_inputs SET artifact=artifact')
        archive_requests = [params for name, params in self.requests if name == 'prediction_inputs']
        self.assertEqual([r['order'] for r in archive_requests], ['prediction_id.asc'] * 2)
        self.assertLess([n for n, _ in self.requests].index('predictions'), [n for n, _ in self.requests].index('prediction_inputs'))
        self.path = target
        self.sync()
        self.assertEqual(self.archives()[0]['prediction_id'], 101)
        rows['prediction_inputs'] = []
        legacy = Path(self.temp.name) / 'legacy.db'
        self.assertEqual(self.restore(rows, legacy)['prediction_inputs'], 0)
        with db.get_conn(legacy) as conn:
            self.assertEqual(conn.execute('SELECT count(*) FROM prediction_inputs').fetchone()[0], 0)

    def test_restore_rejects_corrupt_or_orphan_archive_without_publishing_path(self):
        self.insert_archive()
        rows = self.remote_rows()
        original = rows['prediction_inputs'][0]
        cases = [dict(sha256='0' * 64), dict(artifact={}), dict(schema_version=2),
                 dict(prediction_id=999), dict(prediction_id=True), dict(sha256=None),
                 dict(artifact='invalid'), dict(artifact='[]'), dict(artifact='{"schema_version":2}')]
        for changes in cases:
            with self.subTest(changes=changes):
                target = Path(self.temp.name) / 'bad.db'
                row = dict(original, **changes)
                if isinstance(changes.get('artifact'), str):
                    row['sha256'] = hashlib.sha256(row['artifact'].encode()).hexdigest()
                rows['prediction_inputs'] = [row]
                with self.assertRaisesRegex(ValueError, 'archive'):
                    self.restore(rows, target)
                self.assertFalse(target.exists())

    def test_archive_skip_requires_same_cached_remote_id(self):
        self.insert_archive()
        self.sync()
        with db.get_conn(self.path) as conn:
            conn.execute("UPDATE sync_checkpoints SET remote_id=999 WHERE table_name='prediction_inputs'")
        self.sync()
        self.assertEqual(self.archives()[0]['prediction_id'], 101)

    def test_destination_change_remaps_archive_and_missing_legacy_publishes_none(self):
        self.insert_archive()
        self.sync()
        self.destination = 'https://second.invalid'
        self.remote_id = 202
        self.sync()
        self.assertEqual(self.archives()[0]['prediction_id'], 202)
        with db.get_conn(self.path) as conn:
            conn.execute('DROP TABLE prediction_inputs')
        self.assertEqual(self.sync()['prediction_inputs'], 0)
        self.assertEqual(self.archives(), [])

    def test_failed_archive_publish_keeps_checkpoints_and_retries(self):
        self.sync()
        with db.get_conn(self.path) as conn:
            before = [tuple(r) for r in conn.execute('SELECT * FROM sync_checkpoints ORDER BY table_name,row_key')]
        self.insert_archive()
        self.failure = lambda name, payload: name == 'sync_prediction_input'
        with self.assertRaisesRegex(RuntimeError, 'offline failure'):
            self.sync()
        with db.get_conn(self.path) as conn:
            self.assertEqual([tuple(r) for r in conn.execute('SELECT * FROM sync_checkpoints ORDER BY table_name,row_key')], before)
            self.assertEqual(conn.execute('SELECT count(*) FROM sync_inflight').fetchone()[0], 1)
        self.assertFalse(any(name == 'pipeline_runs' for name, _ in self.requests))
        self.failure = None
        self.sync()
        self.assertEqual(len(self.archives()), 1)
        self.sync()
        self.assertEqual(self.archives(), [])

    def test_failed_final_marker_retries_immutable_archive_same_bytes(self):
        self.insert_archive()
        self.failure = lambda name, payload: name == 'pipeline_runs'
        with self.assertRaisesRegex(RuntimeError, 'offline failure'):
            self.sync()
        self.assertEqual(len(self.remote_archives), 1)
        with db.get_conn(self.path) as conn:
            self.assertEqual(conn.execute('SELECT count(*) FROM sync_checkpoints').fetchone()[0], 0)
        self.failure = None
        self.sync()
        self.assertEqual(len(self.archives()), 1)
        self.assertEqual(len(self.remote_archives), 1)

    def test_changed_valid_archive_cannot_bypass_immutable_remote_check(self):
        self.insert_archive()
        self.sync()
        changed = self.text + ' '
        with db.get_conn(self.path) as conn:
            conn.execute('DROP TRIGGER prediction_inputs_no_update')
            conn.execute('UPDATE prediction_inputs SET artifact=?,sha256=?', (changed, hashlib.sha256(changed.encode()).hexdigest()))
        with self.assertRaisesRegex(RuntimeError, 'immutable archive content mismatch'):
            self.sync()
        self.assertEqual(next(iter(self.remote_archives.values()))['artifact'], self.text)

    def test_invalid_mapped_remote_id_never_publishes_archive(self):
        self.insert_archive()
        for remote_id in (-1, True, '101'):
            with self.subTest(remote_id=remote_id):
                self.remote_id = remote_id
                with self.assertRaisesRegex(RuntimeError, 'snapshot ID mapping'):
                    self.sync()
                self.assertEqual(self.archives(), [])

    def test_schema_preflight_rejects_v1_before_publication(self):
        self.insert_archive()
        def respond(request):
            self.assertTrue(request.url.path.endswith('/sync_schema_version'))
            return httpx.Response(200, json=1)
        client = httpx.Client(transport=httpx.MockTransport(respond))
        with patch.object(db, '_get_sb_credentials', return_value=(self.destination, 'test-key')), patch('httpx.Client', return_value=client):
            with self.assertRaisesRegex(RuntimeError, 'schema version mismatch'):
                db.sync_all_to_supabase(self.path)


if __name__ == '__main__':
    unittest.main()
