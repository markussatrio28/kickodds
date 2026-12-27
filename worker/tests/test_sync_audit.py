"""Offline sync regressions. Run: python -m unittest discover -s tests -p test_sync_audit.py -v"""
import json
import os
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import db


class SyncAuditTests(unittest.TestCase):
    def test_old_cloud_fails_before_any_table_write(self):
        import httpx
        requests = []
        def respond(request):
            requests.append(request.url.path)
            return httpx.Response(404 if '/rpc/' in request.url.path else 201, json=[])
        client = httpx.Client(transport=httpx.MockTransport(respond))
        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ, {'SUPABASE_URL':'https://offline.invalid', 'SUPABASE_SECRET_KEY':'test'}, clear=True), patch('httpx.Client', return_value=client):
            path = Path(directory) / 'state.db'
            db.init_db(path)
            with self.assertRaises(RuntimeError):
                db.sync_all_to_supabase(path)
        self.assertEqual(requests, ['/rest/v1/rpc/sync_schema_version'])

    def test_sync_keeps_all_snapshot_keys_batches_factors_and_maps_evaluation(self):
        import httpx
        requests = []
        snapshots = []
        def respond(request):
            payload = json.loads(request.content)
            requests.append((request.url.path, payload))
            if request.url.path.endswith('/sync_schema_version'):
                return httpx.Response(200, json=2)
            if request.url.path.endswith('/sync_prediction_snapshot'):
                snapshots.append(payload)
                p = payload['prediction']
                return httpx.Response(200, json=[dict(p, id=100 + len(snapshots))])
            return httpx.Response(200, json=[])
        client = httpx.Client(transport=httpx.MockTransport(respond))
        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ, {'SUPABASE_URL':'https://offline.invalid', 'SUPABASE_SECRET_KEY':'test'}, clear=True), patch('httpx.Client', return_value=client) as clients:
            path = Path(directory) / 'state.db'
            db.init_db(path)
            with db.get_conn(path) as conn:
                conn.execute("INSERT INTO teams(id,name,short_name,abbreviation,updated_at) VALUES('t','T','T','T','2026-01-01')")
                conn.execute("INSERT INTO matches(id,competition_code,season,home_id,away_id,kickoff_utc,updated_at) VALUES('m','EPL','2026','t','t','2026-12-05','2026-01-01')")
                for stamp in ('2026-12-01T12:00:00Z', '2026-12-02T12:00:00Z'):
                    conn.execute("INSERT INTO predictions(match_id,version,p_home,p_draw,p_away,lambda_home,lambda_away,confidence,conclusion,created_at) VALUES('m','H2',50,25,25,1.5,1,'Sedang','test',?)", (stamp,))
                conn.execute("INSERT INTO prediction_factors(prediction_id,team,direction,category,summary,impact,source_name) VALUES(1,'home','up','form','first','kecil','official')")
                conn.execute("INSERT INTO evaluations VALUES('m',1,'EPL','H','H','1-0','1-0',1,1,.1,.2,'2026-12-06')")
                conn.execute("INSERT INTO availability(team_id,player_name,type,source,updated_at) VALUES('t','Recovered','injury','official','2026-01-01')")
                conn.execute("DELETE FROM availability")
                db.log_pipeline_run(conn, "predict", "ERROR", "offline")
            traced = []
            original = db.get_conn
            from contextlib import contextmanager
            @contextmanager
            def traced_connection(path):
                with original(path) as conn:
                    conn.set_trace_callback(traced.append)
                    yield conn
            with patch.object(db, 'get_conn', traced_connection):
                counts = db.sync_all_to_supabase(path)
            self.assertEqual(len(snapshots), 2)
            self.assertEqual([s['prediction']['created_at'] for s in snapshots], ['2026-12-01T12:00:00Z','2026-12-02T12:00:00Z'])
            self.assertEqual(snapshots[0]['factors'][0]['summary'], 'first')
            self.assertEqual(snapshots[1]['factors'], [])
            self.assertFalse(any(path.endswith('/prediction_factors') or path.endswith('/predictions') for path, _ in requests))
            evaluated = [p for path,p in requests if path.endswith('/sync_scoped_rows') and p['table_name']=='evaluations'][0]
            self.assertEqual(evaluated['rows'][0]['prediction_id'],101)
            deleted = [p for path,p in requests if path.endswith('/sync_scoped_rows') and p['table_name']=='availability'][0]
            self.assertEqual(deleted['tombstones'], [{'team_id':'t','player_name':'Recovered'}])
            self.assertEqual(counts['predictions'], 2)
            logs = [item for path,payload in requests if path.endswith('/pipeline_runs') for item in payload]
            self.assertTrue(any(r['job_name'] == 'predict' and r['status'] == 'ERROR' for r in logs))
            self.assertEqual(clients.call_count, 1)
            self.assertEqual(len([q for q in traced if q.startswith('SELECT * FROM prediction_factors')]), 1)
            with db.get_conn(path) as conn:
                self.assertEqual(conn.execute('SELECT count(*) FROM sync_tombstones').fetchone()[0],0)

    def test_explicit_deletes_leave_durable_natural_key_tombstones(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "state.db"
            db.init_db(path)
            with db.get_conn(path) as conn:
                conn.execute("INSERT INTO teams(id,name,short_name,abbreviation,updated_at) VALUES('t','T','T','T','2026-01-01')")
                conn.execute("INSERT INTO availability(team_id,player_name,type,source,updated_at) VALUES('t','Recovered','injury','official','2026-01-01')")
                conn.execute("DELETE FROM availability WHERE player_name='Recovered'")
            with db.get_conn(path) as conn:
                rows = conn.execute("SELECT table_name,key_json FROM sync_tombstones").fetchall()
                self.assertEqual([(r[0], json.loads(r[1])) for r in rows], [("availability", {"team_id": "t", "player_name": "Recovered"})])
                self.assertEqual(conn.execute("SELECT count(*) FROM availability").fetchone()[0], 0)

    def test_h2h_deduplicates_date_only_and_timestamptz_equivalents(self):
        import httpx
        h2h_batches = []
        def respond(request):
            payload = json.loads(request.content)
            if request.url.path.endswith('/sync_schema_version'):
                return httpx.Response(200, json=2)
            if request.url.path.endswith('/sync_scoped_rows') and payload.get('table_name') == 'head_to_head':
                h2h_batches.extend(payload.get('rows') or [])
            return httpx.Response(200, json=[])
        client = httpx.Client(transport=httpx.MockTransport(respond))
        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ, {'SUPABASE_URL': 'https://offline.invalid', 'SUPABASE_SECRET_KEY': 'test'}, clear=True), patch('httpx.Client', return_value=client):
            path = Path(directory) / 'h2h.db'
            db.init_db(path)
            with db.get_conn(path) as conn:
                conn.execute("INSERT INTO teams(id,name,short_name,abbreviation,updated_at) VALUES('t','T','T','T','2026-01-01')")
                conn.execute("INSERT INTO matches(id,competition_code,season,home_id,away_id,kickoff_utc,updated_at) VALUES('m','EPL','2026','t','t','2026-12-05','2026-01-01')")
                conn.execute("INSERT INTO head_to_head(match_id,past_date,competition_name,home_team,away_team,home_score,away_score) VALUES('m','2024-04-20','EPL','Arsenal','Chelsea',2,1)")
                conn.execute("INSERT INTO head_to_head(match_id,past_date,competition_name,home_team,away_team,home_score,away_score) VALUES('m','2024-04-20T00:00:00+00:00','EPL','Arsenal','Chelsea',2,1)")
            counts = db.sync_all_to_supabase(path)
        self.assertEqual(counts['head_to_head'], 1)
        self.assertEqual(len(h2h_batches), 1)
        self.assertEqual(h2h_batches[0]['past_date'], '2024-04-20T00:00:00+00:00')


if __name__ == "__main__":
    unittest.main()
