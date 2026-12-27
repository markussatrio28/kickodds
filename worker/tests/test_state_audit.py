"""Cold runner recovery must preserve IDs and never replace a good DB on failure."""
import importlib.util
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import db


class StateRecoveryTests(unittest.TestCase):
    def test_remote_restore_preserves_ids_and_json_across_pages(self):
        self.assertIsNotNone(importlib.util.find_spec('state'), 'Cold runner has no recovery entrypoint')
        import state
        from httpx import Response, Request
        requested = []
        stamp = '2026-12-01T12:00:00Z'
        snapshots = [dict(id=pid, match_id='m', version='H2', p_home=50, p_draw=25,
            p_away=25, lambda_home=1.5, lambda_away=1., confidence='Sedang',
            conclusion='test', created_at=stamp if pid == 41 else '2026-12-02T12:00:00Z',
            model_source='dixon-coles+nlp', is_latest=pid == 107, top_scores=[])
            for pid in (41, 107)]
        extras = {
            'matches': [dict(id='m', competition_code='EPL', season='2026', home_id='h',
                away_id='a', kickoff_utc='2026-12-05T12:00:00Z', updated_at=stamp)],
            'predictions': snapshots,
            'prediction_factors': [dict(id=203, prediction_id=41, team='home', direction='up',
                category='form', summary='source preserved', impact='kecil', source_name='official')],
            'evaluations': [dict(match_id='m', prediction_id=41, competition_code='EPL',
                actual_result='H', predicted_result='H', actual_score='1-0', predicted_score='1-0',
                correct_1x2=True, correct_score=True, brier=.1, log_loss=.2, evaluated_at=stamp)],
        }
        def get(_client, url, **kwargs):
            table = url.rsplit('/', 1)[-1]
            offset = int(kwargs['params']['offset'])
            requested.append((table, offset))
            rows = {'competitions': [{'id': 7, 'code': 'EPL', 'name': 'Premier League', 'country': 'England', 'flag_code': 'gb-eng', 'espn_slug': 'eng.1', 'is_knockout_capable': False, 'sort_order': 1}], 'teams': [{'id': 'h', 'name': 'Home', 'short_name': 'H', 'abbreviation': 'H', 'updated_at': '2026-01-01T00:00:00Z', 'ext_ids': {'espn': '1'}}, {'id': 'a', 'name': 'Away', 'short_name': 'A', 'abbreviation': 'A', 'updated_at': '2026-01-01T00:00:00Z', 'ext_ids': {}}]}.get(table, [])
            rows = extras.get(table, rows)
            return Response(200, json=rows[offset:offset+1], request=Request('GET', url))
        with tempfile.TemporaryDirectory() as temp, patch.object(state, '_get_sb_credentials', return_value=('https://audit.invalid', 'test-key')), patch('httpx.Client.get', get):
            target = Path(temp) / 'state.db'
            state.restore(target)
            with closing(sqlite3.connect(target)) as conn:
                self.assertEqual(conn.execute('SELECT id FROM competitions').fetchall(), [(7,)])
                self.assertEqual(json.loads(conn.execute("SELECT ext_ids FROM teams WHERE id='h'").fetchone()[0]), {'espn': '1'})
                self.assertEqual(conn.execute('PRAGMA foreign_key_check').fetchall(), [])
                self.assertEqual(conn.execute('SELECT id FROM predictions ORDER BY id').fetchall(), [(41,), (107,)])
                self.assertEqual(conn.execute('SELECT id,prediction_id FROM prediction_factors').fetchall(), [(203,41)])
                self.assertEqual(conn.execute('SELECT prediction_id FROM evaluations').fetchone()[0], 41)
            submitted = []
            import httpx
            def respond(request):
                payload = json.loads(request.content)
                if request.url.path.endswith('/sync_schema_version'):
                    return Response(200, json=2)
                if request.url.path.endswith('/sync_prediction_snapshot'):
                    submitted.append(payload)
                    prediction = payload['prediction']
                    original = next(p for p in snapshots if p['created_at'] == prediction['created_at'])
                    self.assertEqual(prediction, {**{k:v for k,v in original.items() if k not in ('id','is_latest')},
                        'ko_prob_home':None, 'ko_prob_away':None})
                    return Response(200, json=[dict(prediction, id=original['id'])])
                if isinstance(payload, dict) and payload.get('table_name') == 'evaluations':
                    self.assertEqual(payload['rows'][0]['prediction_id'], 41)
                return Response(200, json=[])
            client = httpx.Client(transport=httpx.MockTransport(respond))
            with patch.object(db, '_get_sb_credentials', return_value=('https://audit.invalid','test-key')), patch('httpx.Client', return_value=client):
                db.sync_all_to_supabase(target)
            self.assertEqual(len(submitted), 2)
            self.assertEqual(submitted[0]['factors'][0]['summary'], 'source preserved')
            self.assertEqual(submitted[1]['factors'], [])
            self.assertIn(('teams', 1), requested)
            self.assertIn(('teams', 2), requested)

    def test_failed_download_keeps_existing_database(self):
        self.assertIsNotNone(importlib.util.find_spec('state'), 'Cold runner has no recovery entrypoint')
        import state
        with tempfile.TemporaryDirectory() as temp:
            target = Path(temp) / 'state.db'
            target.write_bytes(b'original')
            with patch.object(state, '_get_sb_credentials', return_value=('https://audit.invalid', 'test-key')), patch('httpx.Client.get', side_effect=RuntimeError('offline')) as get:
                with self.assertRaisesRegex(RuntimeError, 'already exists'):
                    state.restore(target)
                get.assert_not_called()
                self.assertEqual(target.read_bytes(), b'original')
                missing = Path(temp) / 'new.db'
                with self.assertRaisesRegex(RuntimeError, 'offline'):
                    state.restore(missing)
                self.assertFalse(missing.exists())

    def test_empty_remote_requires_explicit_bootstrap(self):
        self.assertIsNotNone(importlib.util.find_spec('state'), 'Cold runner has no recovery entrypoint')
        import state
        from httpx import Response, Request
        with tempfile.TemporaryDirectory() as temp, patch.object(state, '_get_sb_credentials', return_value=('https://audit.invalid', 'test-key')), patch('httpx.Client.get', return_value=Response(200, json=[], request=Request('GET', 'https://audit.invalid'))):
            target = Path(temp) / 'state.db'
            with self.assertRaisesRegex(RuntimeError, 'bootstrap'):
                state.restore(target)
            self.assertFalse(target.exists())
            state.restore(target, bootstrap=True)
            self.assertTrue(target.exists())

    def test_prediction_inputs_switches_to_keyset_cursor_after_full_page(self):
        import hashlib
        import state
        from httpx import Request, Response

        stamp = '2026-12-01T12:00:00Z'
        artifact = '{"schema_version":1,"numeric":{}}'
        digest = hashlib.sha256(artifact.encode('utf-8')).hexdigest()
        predictions = [
            dict(
                id=pid, match_id='m', version='H2', p_home=50, p_draw=25, p_away=25,
                lambda_home=1.5, lambda_away=1.0, confidence='Sedang', conclusion='test',
                created_at=f'2026-12-01T12:{pid // 60:02d}:{pid % 60:02d}Z',
                model_source='dixon-coles+nlp', is_latest=(pid == 60), top_scores=[],
            )
            for pid in range(1, 61)
        ]
        archives = [
            dict(prediction_id=pid, schema_version=1, artifact=artifact, sha256=digest)
            for pid in range(1, 61)
        ]
        tables = {
            'competitions': [{'id': 7, 'code': 'EPL', 'name': 'Premier League', 'country': 'England', 'flag_code': 'gb-eng', 'espn_slug': 'eng.1', 'is_knockout_capable': False, 'sort_order': 1}],
            'teams': [
                {'id': 'h', 'name': 'Home', 'short_name': 'H', 'abbreviation': 'H', 'updated_at': stamp, 'ext_ids': {}},
                {'id': 'a', 'name': 'Away', 'short_name': 'A', 'abbreviation': 'A', 'updated_at': stamp, 'ext_ids': {}},
            ],
            'matches': [dict(id='m', competition_code='EPL', season='2026', home_id='h', away_id='a', kickoff_utc='2026-12-05T12:00:00Z', updated_at=stamp)],
            'predictions': predictions,
            'prediction_inputs': archives,
        }
        archive_params = []

        def get(_client, url, **kwargs):
            table = url.rsplit('/', 1)[-1]
            params = dict(kwargs['params'])
            rows = list(tables.get(table, []))
            if table == 'prediction_inputs':
                archive_params.append(params)
                cursor = params.get('prediction_id')
                if isinstance(cursor, str) and cursor.startswith('gt.'):
                    after = int(cursor[3:])
                    rows = [r for r in rows if r['prediction_id'] > after]
            offset = int(params['offset'])
            limit = int(params['limit'])
            return Response(200, json=rows[offset:offset + limit], request=Request('GET', url))

        with tempfile.TemporaryDirectory() as temp, patch.object(state, '_get_sb_credentials', return_value=('https://audit.invalid', 'test-key')), patch('httpx.Client.get', get):
            target = Path(temp) / 'cursor.db'
            counts = state.restore(target)
            self.assertEqual(counts['prediction_inputs'], 60)
            with closing(sqlite3.connect(target)) as conn:
                self.assertEqual(conn.execute('SELECT count(*) FROM prediction_inputs').fetchone()[0], 60)

        self.assertEqual([p['limit'] for p in archive_params], [25, 25, 25, 25])
        self.assertEqual([p['offset'] for p in archive_params], [0, 0, 0, 0])
        self.assertEqual([p.get('prediction_id') for p in archive_params], [None, 'gt.25', 'gt.50', 'gt.60'])

    def test_replace_mode_atomically_updates_existing_wal_db_and_preserves_on_failure(self):
        import state
        from httpx import Request, Response

        stamp = '2026-12-01T12:00:00Z'
        remote_tables = {
            'competitions': [{'id': 7, 'code': 'EPL', 'name': 'Premier League', 'country': 'England', 'flag_code': 'gb-eng', 'espn_slug': 'eng.1', 'is_knockout_capable': False, 'sort_order': 1}],
            'teams': [{'id': 'h', 'name': 'Arsenal Updated', 'short_name': 'ARS', 'abbreviation': 'ARS', 'updated_at': stamp, 'ext_ids': {}}],
        }

        def get_ok(_client, url, **kwargs):
            table = url.rsplit('/', 1)[-1]
            offset = int(kwargs['params']['offset'])
            rows = remote_tables.get(table, [])
            return Response(200, json=rows[offset:offset + 500], request=Request('GET', url))

        with tempfile.TemporaryDirectory() as temp:
            target = Path(temp) / 'live.db'
            db.init_db(target)
            with db.get_conn(target) as conn:
                conn.execute("INSERT INTO teams(id,name,short_name,abbreviation,updated_at) VALUES('h','Old Name','OLD','OLD',?)", (stamp,))
            with patch.object(state, '_get_sb_credentials', return_value=('https://audit.invalid', 'test-key')), patch('httpx.Client.get', get_ok):
                counts = state.restore(target, replace=True)
            self.assertEqual(counts['teams'], 1)
            with closing(sqlite3.connect(target)) as conn:
                self.assertEqual(conn.execute("SELECT name FROM teams WHERE id='h'").fetchone()[0], 'Arsenal Updated')
            # A subsequent failed replace must leave live.db untouched.
            with patch.object(state, '_get_sb_credentials', return_value=('https://audit.invalid', 'test-key')), patch('httpx.Client.get', side_effect=RuntimeError('network down')):
                with self.assertRaisesRegex(RuntimeError, 'network down'):
                    state.restore(target, replace=True)
            with closing(sqlite3.connect(target)) as conn:
                self.assertEqual(conn.execute("SELECT name FROM teams WHERE id='h'").fetchone()[0], 'Arsenal Updated')


if __name__ == '__main__':
    unittest.main()
