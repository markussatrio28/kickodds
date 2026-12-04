"""Offline incremental publication checks; temporary SQLite and HTTP transport only."""
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import db


class IncrementalSyncTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / 'state.db'
        db.init_db(self.path)
        with db.get_conn(self.path) as conn:
            conn.execute("INSERT INTO teams(id,name,short_name,abbreviation,updated_at) VALUES('t','T','T','T','2026-01-01')")
            conn.execute("INSERT INTO matches(id,competition_code,season,home_id,away_id,kickoff_utc,updated_at) VALUES('m','EPL','2026','t','t','2026-12-05','2026-01-01')")
            conn.execute("INSERT INTO predictions(match_id,version,p_home,p_draw,p_away,lambda_home,lambda_away,confidence,conclusion,created_at) VALUES('m','H2',50,25,25,1.5,1,'Sedang','test','2026-12-01T12:00:00Z')")
            conn.execute("INSERT INTO prediction_factors(prediction_id,team,direction,category,summary,impact,source_name) VALUES(1,'home','up','form','first','kecil','official')")
            conn.execute("INSERT INTO evaluations VALUES('m',1,'EPL','H','H','1-0','1-0',1,1,.1,.2,'2026-12-06')")
        self.requests = []
        self.remote = {}
        self.failure = None
        self.destination = 'https://offline.invalid'

    def respond(self, request):
        payload = json.loads(request.content)
        path = request.url.path.rsplit('/', 1)[-1]
        self.requests.append((path, payload))
        if self.failure and self.failure(path, payload):
            return httpx.Response(500, text='offline failure')
        if path == 'sync_schema_version':
            return httpx.Response(200, json=2)
        if path == 'sync_prediction_snapshot':
            identity = (request.url.host, payload['prediction']['created_at'])
            if identity in self.remote:
                old, remote_id = self.remote[identity]
                if old != payload:
                    return httpx.Response(409, text='immutable snapshot content mismatch')
            else:
                remote_id = 100 + len(self.remote)
                self.remote[identity] = (payload, remote_id)
            return httpx.Response(200, json=[dict(payload['prediction'], id=remote_id)])
        return httpx.Response(200, json=[])

    def sync(self):
        self.requests.clear()
        client = httpx.Client(transport=httpx.MockTransport(self.respond))
        with patch.object(db, '_get_sb_credentials', return_value=(self.destination, 'test-key')), patch('httpx.Client', return_value=client):
            return db.sync_all_to_supabase(self.path)

    def publications(self):
        return [(name, payload) for name, payload in self.requests
                if name != 'sync_schema_version' and not
                (name == 'pipeline_runs' and all(r['job_name'] == 'sync_supabase' for r in payload))]

    def test_unchanged_second_sync_skips_rows_and_snapshots_durably(self):
        first = self.sync()
        self.assertEqual(first['predictions'], 1)
        self.assertTrue(self.publications())
        self.sync()
        self.assertEqual(self.publications(), [])
        self.assertEqual(self.requests[-1][0], 'pipeline_runs')

    def test_match_change_rechecks_snapshot_latest_without_resending_other_matches(self):
        self.sync()
        with db.get_conn(self.path) as conn:
            conn.execute("UPDATE matches SET ext_ids=? WHERE id='m'", ('{"prediction_valid_after":"2026-12-02T12:00:00Z"}',))
        self.sync()
        self.assertEqual([name for name, _ in self.publications()], ['matches', 'sync_prediction_snapshot'])

    def test_failed_partial_sync_then_local_revert_republishes_baseline(self):
        self.sync()
        with db.get_conn(self.path) as conn:
            conn.execute("UPDATE teams SET name='Changed' WHERE id='t'")
        self.failure = lambda name, payload: name == 'pipeline_runs'
        with self.assertRaisesRegex(RuntimeError, 'offline failure'):
            self.sync()
        self.assertTrue(any(name == 'teams' for name, _ in self.publications()))
        with db.get_conn(self.path) as conn:
            conn.execute("UPDATE teams SET name='T' WHERE id='t'")
        self.failure = None
        self.sync()
        self.assertIn(('teams', [self.team_payload()]), self.publications())
        self.sync()
        self.assertEqual(self.publications(), [])

    def team_payload(self):
        with db.get_conn(self.path) as conn:
            row = dict(conn.execute("SELECT * FROM teams WHERE id='t'").fetchone())
        row['ext_ids'] = json.loads(row['ext_ids'])
        return row

    def test_changed_row_only_resends_changed_row(self):
        self.sync()
        with db.get_conn(self.path) as conn:
            conn.execute("UPDATE teams SET name='Changed' WHERE id='t'")
        self.sync()
        self.assertEqual(self.publications(), [('teams', [self.team_payload()])])

    def test_added_snapshot_and_factor_publish_once_keep_cached_evaluation_mapping(self):
        self.sync()
        with db.get_conn(self.path) as conn:
            pid = conn.execute("INSERT INTO predictions(match_id,version,p_home,p_draw,p_away,lambda_home,lambda_away,confidence,conclusion,created_at) VALUES('m','H1',50,25,25,1.5,1,'Sedang','new','2026-12-02T12:00:00Z')").lastrowid
            conn.execute("INSERT INTO prediction_factors(prediction_id,team,direction,category,summary,impact,source_name) VALUES(?,'home','up','form','new factor','kecil','official')", (pid,))
            conn.execute("UPDATE evaluations SET brier=.3")
        counts = self.sync()
        snapshots = [p for name, p in self.publications() if name == 'sync_prediction_snapshot']
        self.assertEqual(len(snapshots), 1)
        self.assertEqual(snapshots[0]['factors'][0]['summary'], 'new factor')
        evaluation = [p for name, p in self.publications() if name == 'sync_scoped_rows'][0]
        self.assertEqual(evaluation['rows'][0]['prediction_id'], 100)
        self.assertEqual((counts['predictions'], counts['prediction_factors']), (2, 2))
        self.sync()
        self.assertEqual(self.publications(), [])

    def test_factor_change_cannot_bypass_immutable_rpc(self):
        self.sync()
        with db.get_conn(self.path) as conn:
            conn.execute("UPDATE prediction_factors SET summary='changed'")
        with self.assertRaisesRegex(RuntimeError, 'immutable snapshot content mismatch'):
            self.sync()
        self.assertTrue(any(name == 'sync_prediction_snapshot' for name, _ in self.publications()))

    def test_failed_first_publication_keeps_checkpoints_empty_and_retries_same_remote_ids(self):
        self.failure = lambda name, payload: name == 'sync_scoped_rows' and payload['table_name'] == 'evaluations'
        with self.assertRaisesRegex(RuntimeError, 'offline failure'):
            self.sync()
        with db.get_conn(self.path) as conn:
            self.assertEqual(conn.execute('SELECT count(*) FROM sync_checkpoints').fetchone()[0], 0)
        self.assertEqual(len(self.remote), 1)
        self.failure = None
        self.sync()
        self.assertEqual(len(self.remote), 1)
        evaluation = [p for name, p in self.publications() if name == 'sync_scoped_rows'][0]
        self.assertEqual(evaluation['rows'][0]['prediction_id'], 100)
        self.sync()
        self.assertEqual(self.publications(), [])

    def test_final_marker_failure_does_not_advance_existing_checkpoints(self):
        self.sync()
        with db.get_conn(self.path) as conn:
            before = [tuple(r) for r in conn.execute('SELECT * FROM sync_checkpoints ORDER BY table_name,row_key')]
            conn.execute("UPDATE teams SET name='Changed' WHERE id='t'")
        self.failure = lambda name, payload: name == 'pipeline_runs'
        with self.assertRaisesRegex(RuntimeError, 'offline failure'):
            self.sync()
        with db.get_conn(self.path) as conn:
            after = [tuple(r) for r in conn.execute('SELECT * FROM sync_checkpoints ORDER BY table_name,row_key')]
        self.assertEqual(before, after)
        self.failure = None
        self.sync()
        self.assertIn(('teams', [self.team_payload()]), self.publications())

    def test_destination_switch_republishes_and_uses_new_remote_ids(self):
        self.sync()
        self.destination = 'https://other.invalid/'
        self.sync()
        self.assertTrue(any(name == 'competitions' for name, _ in self.publications()))
        self.assertTrue(any(name == 'sync_prediction_snapshot' for name, _ in self.publications()))
        evaluation = [p for name, p in self.publications() if name == 'sync_scoped_rows'][0]
        self.assertEqual(evaluation['rows'][0]['prediction_id'], 101)
        self.destination = 'https://other.invalid/rest/v1'
        self.sync()
        self.assertEqual(self.publications(), [])
        self.destination = 'https://offline.invalid'
        self.sync()
        self.assertTrue(any(name == 'sync_prediction_snapshot' for name, _ in self.publications()))

    def test_tombstones_survive_failure_replay_unchanged_reinserted_row(self):
        with db.get_conn(self.path) as conn:
            conn.execute("INSERT INTO availability(team_id,player_name,type,source,updated_at) VALUES('t','Recovered','injury','official','2026-01-01')")
        self.sync()
        with db.get_conn(self.path) as conn:
            conn.execute("DELETE FROM availability")
            conn.execute("INSERT INTO availability(team_id,player_name,type,source,updated_at) VALUES('t','Recovered','injury','official','2026-01-01')")
        self.failure = lambda name, payload: name == 'pipeline_runs'
        with self.assertRaisesRegex(RuntimeError, 'offline failure'):
            self.sync()
        with db.get_conn(self.path) as conn:
            self.assertEqual(conn.execute('SELECT count(*) FROM sync_tombstones').fetchone()[0], 1)
        self.failure = None
        self.sync()
        scoped = [p for name, p in self.publications() if name == 'sync_scoped_rows' and p['table_name'] == 'availability']
        self.assertEqual(scoped[0]['tombstones'], [{'team_id': 't', 'player_name': 'Recovered'}])
        self.assertEqual(scoped[1]['rows'][0]['player_name'], 'Recovered')
        with db.get_conn(self.path) as conn:
            self.assertEqual(conn.execute('SELECT count(*) FROM sync_tombstones').fetchone()[0], 0)
        self.sync()
        self.assertEqual(self.publications(), [])
        with db.get_conn(self.path) as conn:
            conn.execute('DELETE FROM availability')
        self.sync()
        self.assertTrue(any(p.get('tombstones') for name, p in self.publications() if name == 'sync_scoped_rows'))
        self.sync()
        self.assertEqual(self.publications(), [])

    def test_legacy_database_without_checkpoints_does_full_first_sync(self):
        with db.get_conn(self.path) as conn:
            conn.execute('DROP TABLE IF EXISTS sync_checkpoints')
            conn.execute('DROP TABLE IF EXISTS sync_inflight')
        self.sync()
        self.assertTrue(any(name == 'competitions' for name, _ in self.publications()))
        self.assertTrue(any(name == 'sync_prediction_snapshot' for name, _ in self.publications()))
        self.sync()
        self.assertEqual(self.publications(), [])

    def test_cold_restore_does_not_inherit_skip_state_first_sync_verifies_snapshots(self):
        import state
        with db.get_conn(self.path) as conn:
            tables = {table: [dict(r) for r in conn.execute(f'SELECT * FROM {table}')] for table in state.TABLES}
        self.sync()
        target = Path(self.temp.name) / 'restored.db'
        restored_tables = []

        def get(_client, url, **kwargs):
            table = url.rsplit('/', 1)[-1]
            restored_tables.append(table)
            offset = kwargs['params']['offset']
            return httpx.Response(200, json=tables[table][offset:offset + 500])

        with patch.object(state, '_get_sb_credentials', return_value=(self.destination, 'test-key')), patch('httpx.Client.get', get):
            state.restore(target)
        self.assertNotIn('sync_checkpoints', restored_tables)
        self.path = target
        self.sync()
        self.assertTrue(any(name == 'competitions' for name, _ in self.publications()))
        self.assertTrue(any(name == 'sync_prediction_snapshot' for name, _ in self.publications()))
        self.sync()
        self.assertEqual(self.publications(), [])

    def test_regular_upserts_keep_existing_200_row_batches(self):
        with db.get_conn(self.path) as conn:
            conn.executemany("INSERT INTO teams(id,name,short_name,abbreviation,updated_at) VALUES(?,'T','T','T','2026-01-01')", [(str(i),) for i in range(400)])
        self.sync()
        batches = [p for name, p in self.publications() if name == 'teams']
        self.assertEqual([len(p) for p in batches], [200, 200, 1])

    def test_scoped_rows_and_tombstones_use_bounded_batches(self):
        with db.get_conn(self.path) as conn:
            conn.executemany("INSERT INTO availability(team_id,player_name,type,source,updated_at) VALUES('t',?,'injury','official','2026-01-01')",
                             [(str(i),) for i in range(401)])
        self.sync()
        scoped = [p for name, p in self.requests if name == 'sync_scoped_rows' and p['table_name'] == 'availability']
        self.assertEqual(sum(len(p['rows']) for p in scoped), 401)
        self.assertTrue(all(len(p['rows']) <= 200 and len(p['tombstones']) <= 200 for p in scoped))
        with db.get_conn(self.path) as conn:
            conn.execute('DELETE FROM availability')
        self.sync()
        scoped = [p for name, p in self.requests if name == 'sync_scoped_rows' and p['table_name'] == 'availability']
        self.assertEqual(sum(len(p['tombstones']) for p in scoped), 401)
        self.assertTrue(all(len(p['rows']) <= 200 and len(p['tombstones']) <= 200 for p in scoped))


if __name__ == '__main__':
    unittest.main()
