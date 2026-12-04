"""Offline replay tests; fixtures synthetic, persistence in memory only."""
from __future__ import annotations

import json
import sqlite3
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


class ReplayAuditTests(unittest.TestCase):
    def replay_fixture(self, aggregate=None):
        from model.numeric import predict_snapshot
        from model.replay_archive import archive_prediction
        conn = sqlite3.connect(':memory:')
        self.addCleanup(conn.close)
        conn.row_factory = sqlite3.Row
        conn.execute('''CREATE TABLE matches (id TEXT, home_id TEXT, away_id TEXT,
            kickoff_utc TEXT, competition_code TEXT, status TEXT, home_score INTEGER,
            away_score INTEGER, updated_at TEXT, ext_ids TEXT)''')
        conn.execute('''INSERT INTO matches VALUES ('match', 'home', 'away',
            '2026-01-14T20:00:00Z', 'EPL', 'FINISHED', 2, 0,
            '2026-01-14T22:00:00Z', '{}')''')
        conn.execute('''CREATE TABLE predictions (id INTEGER PRIMARY KEY, match_id TEXT,
            created_at TEXT, model_source TEXT, p_home INTEGER, p_draw INTEGER, p_away INTEGER,
            lambda_home REAL, lambda_away REAL, top_scores TEXT, conclusion TEXT,
            confidence TEXT, ko_prob_home INTEGER, ko_prob_away INTEGER)''')
        numeric = dict(base=dict(eh=1800., ea=1500., hp=[.3, .1], ap=[-.1, -.2],
                                intercept=.15, home_adv=.24,
                                home_form={'count': 0}, away_form={'count': 0}),
                       multipliers=[[1.03], [.97]], rho=-.075, temperature=1.12,
                       aggregate=aggregate)
        context = dict(home_name='Home', away_name='Away', comp_name='League',
                       home_form_pts=None, away_form_pts=None, home_rank=None,
                       away_rank=None, key_qual_note=None)
        output = predict_snapshot(numeric, context)
        conn.execute('INSERT INTO predictions VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
                     (1, 'match', '2026-01-14T18:00:00Z', 'dixon-coles-v4',
                      *output['percentages'], round(output['lambda_home'], 3),
                      round(output['lambda_away'], 3), json.dumps(output['top_scores']),
                      output['conclusion'], output['confidence'], *output['knockout']))
        artifact = dict(schema_version=1, numeric=numeric, conclusion=context, expected=output,
                        features={'match': dict(conn.execute('SELECT * FROM matches').fetchone())})
        archive_prediction(conn, 1, artifact)
        return conn

    def test_prediction_id_cli_rejects_every_persisted_output_mutation(self):
        import os
        import subprocess
        import tempfile
        from contextlib import closing
        conn = self.replay_fixture([1, 2])
        original = dict(conn.execute('SELECT * FROM predictions').fetchone())
        mutations = {key: original[key] + 1 for key in
                     ('p_home', 'p_draw', 'p_away', 'lambda_home', 'lambda_away',
                      'ko_prob_home', 'ko_prob_away')}
        mutations.update(top_scores='[]', conclusion='changed', confidence='changed')
        scratch = Path(os.environ.get('TMPDIR') or Path.home() / 'AppData/Local/hermes/cache/scratch')
        scratch.mkdir(parents=True, exist_ok=True)
        conn.commit()
        with tempfile.TemporaryDirectory(dir=scratch) as directory:
            db = Path(directory) / 'synthetic.db'
            with closing(sqlite3.connect(db)) as target, target:
                conn.backup(target)
            command = [sys.executable, str(Path(__file__).resolve().parent.parent / 'replay.py'),
                       str(db), '--prediction-id', '1']
            before = db.read_bytes()
            valid = subprocess.run(command, capture_output=True, text=True)
            self.assertEqual(valid.returncode, 0, valid.stderr)
            self.assertTrue(json.loads(valid.stdout)['verified'])
            self.assertEqual(db.read_bytes(), before)
            for field, value in mutations.items():
                with self.subTest(field=field):
                    with closing(sqlite3.connect(db)) as target, target:
                        target.execute(f'UPDATE predictions SET {field}=?', (value,))
                    before = db.read_bytes()
                    result = subprocess.run(command, capture_output=True, text=True)
                    self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
                    self.assertFalse(json.loads(result.stdout)['verified'])
                    self.assertEqual(db.read_bytes(), before)
                    with closing(sqlite3.connect(db)) as target, target:
                        target.execute(f'UPDATE predictions SET {field}=?', (original[field],))
            with closing(sqlite3.connect(db)) as target, target:
                target.execute('DELETE FROM predictions')
            before = db.read_bytes()
            missing = subprocess.run(command, capture_output=True, text=True)
            self.assertEqual(missing.returncode, 1, missing.stdout + missing.stderr)
            self.assertFalse(json.loads(missing.stdout)['verified'])
            self.assertEqual(db.read_bytes(), before)

    def test_chronological_validation_rejects_every_persisted_output_mutation(self):
        from model.replay_archive import validate_snapshots
        for aggregate in (None, [1, 2]):
            conn = self.replay_fixture(aggregate)
            original = dict(conn.execute('SELECT * FROM predictions').fetchone())
            mutations = {key: original[key] + 1 for key in
                         ('p_home', 'p_draw', 'p_away', 'lambda_home', 'lambda_away')}
            mutations.update(top_scores='[]', conclusion='changed', confidence='changed',
                             ko_prob_home=None if aggregate else 50,
                             ko_prob_away=None if aggregate else 50)
            split = '2026-01-10T00:00:00Z'
            self.assertEqual(validate_snapshots(conn, split)['coverage']['replayable'], 1)
            for field, value in mutations.items():
                with self.subTest(aggregate=aggregate, field=field):
                    conn.execute(f'UPDATE predictions SET {field}=?', (value,))
                    report = validate_snapshots(conn, split)
                    self.assertEqual(report['coverage']['replay_mismatch'], 1)
                    self.assertEqual(report['coverage']['replayable'], 0)
                    self.assertEqual(report['holdout']['count'], 0)
                    conn.execute(f'UPDATE predictions SET {field}=?', (original[field],))

    def test_shared_numeric_snapshot_replays_scores_lambdas_and_conclusion(self):
        from model.numeric import predict_snapshot
        from model.replay_archive import replay_artifact
        from model.dixon_coles import round_1x2_to_100
        from model.numeric import base_lambdas, finish_prediction
        inputs = {
            'base': {'eh': 1800., 'ea': 1500., 'hp': [.3, .1], 'ap': [-.1, -.2],
                     'intercept': .15, 'home_adv': .24,
                     'home_form': {'count': 0}, 'away_form': {'count': 0}},
            'multipliers': [[1.03, .97, .96, 1.02], [.97, 1.03, 1., .95]],
            'rho': -.075, 'temperature': 1.12, 'aggregate': [1, 2],
        }
        context = dict(home_name='Home', away_name='Away', comp_name='League',
                       home_form_pts=None, away_form_pts=None, home_rank=None,
                       away_rank=None, key_qual_note=None)
        expected = predict_snapshot(inputs, context)
        lam, mu = base_lambdas(**inputs['base'])
        for mult in inputs['multipliers'][0]:
            lam *= mult
        for mult in inputs['multipliers'][1]:
            mu *= mult
        lam, mu, _, probs = finish_prediction(lam, mu, inputs['rho'], inputs['temperature'])
        self.assertEqual(expected['lambda_home'], lam)
        self.assertEqual(expected['lambda_away'], mu)
        self.assertEqual(expected['probabilities'], list(probs))
        self.assertEqual(expected['percentages'], list(round_1x2_to_100(*probs)))
        artifact = {'schema_version': 1, 'numeric': inputs, 'conclusion': context,
                    'expected': expected}
        with patch('socket.socket', side_effect=AssertionError('network forbidden')):
            result = replay_artifact(artifact)
        self.assertTrue(result['verified'])
        self.assertEqual(result['output'], expected)
        self.assertEqual(sum(expected['percentages']), 100)
        self.assertEqual(len(expected['top_scores']), 6)
        self.assertIn(expected['top_scores'][0]['score'], expected['conclusion'])
        artifact['expected']['lambda_home'] += .01
        self.assertFalse(replay_artifact(artifact)['verified'])

    def test_prediction_archives_exact_inputs_atomically_and_legacy_is_nonreplayable(self):
        # Existing production fixture; external sources stubbed, numeric model real.
        with patch.object(Path, 'exists', lambda path: False if path.name == '.env' else path.is_file() or path.is_dir()):
            from test_model_audit import ModelAuditTests
        from model.replay_archive import load_artifact, replay_artifact
        fixture = ModelAuditTests()
        fixture.setUp()
        self.addCleanup(fixture.tearDown)
        legacy_id = fixture.prediction('2026-01-09T00:00:00Z')
        self.assertIsNone(load_artifact(fixture.conn, legacy_id))
        fixture.conn.execute("UPDATE matches SET status='SCHEDULED'")
        fixture.run_predict('2026-01-10T19:00:00+00:00')
        row = fixture.conn.execute('SELECT * FROM predictions ORDER BY id DESC LIMIT 1').fetchone()
        artifact = load_artifact(fixture.conn, row['id'])
        self.assertIsNotNone(artifact)
        self.assertEqual(artifact['features']['home_form_rows'], [])
        self.assertIn('elo', artifact['fitted_state'])
        self.assertIn('dc_by_comp', artifact['fitted_state'])
        self.assertIn('code_sha256', artifact['provenance'])
        self.assertIn('audit', artifact['qualitative'])
        policy = artifact['numeric']['confidence_policy']
        self.assertEqual(policy['version'], 1)
        self.assertEqual(policy['cohort'], row['version'])
        self.assertEqual(len(policy['fitted_teams']), 2)
        self.assertFalse(policy['data_ready'])
        self.assertNotEqual(row['confidence'], 'Tinggi')
        self.assertTrue(row['model_source'].startswith('dixon-coles-v5'))
        self.assertTrue(replay_artifact(artifact)['verified'])
        output = artifact['expected']
        self.assertEqual(output['percentages'], [row['p_home'], row['p_draw'], row['p_away']])
        self.assertEqual(round(output['lambda_home'], 3), row['lambda_home'])
        self.assertEqual(output['conclusion'], row['conclusion'])
        self.assertEqual(output['top_scores'], json.loads(row['top_scores']))
        with self.assertRaises(sqlite3.IntegrityError):
            fixture.conn.execute('UPDATE prediction_inputs SET artifact=artifact')
        with self.assertRaises(sqlite3.IntegrityError):
            fixture.conn.execute('INSERT OR REPLACE INTO prediction_inputs SELECT * FROM prediction_inputs')
        fixture.conn.rollback()
        self.assertIsNone(load_artifact(fixture.conn, row['id']))
        self.assertEqual(fixture.conn.execute('SELECT count(*) FROM predictions').fetchone()[0], 0)

    def test_pre_kickoff_publication_records_completion_separately_from_input_cutoff(self):
        from datetime import datetime
        from test_model_audit import ModelAuditTests
        import predict
        from model.replay_archive import load_artifact, matches_prediction, replay_artifact
        fixture = ModelAuditTests()
        fixture.setUp()
        self.addCleanup(fixture.tearDown)
        fixture.conn.execute("UPDATE matches SET status='SCHEDULED'")
        started = datetime.fromisoformat('2026-01-10T19:59:00+00:00')
        completed = datetime.fromisoformat('2026-01-10T19:59:50+00:00')
        clock = [started]
        compute = predict.predict_snapshot
        def finish(*args, **kwargs):
            result = compute(*args, **kwargs)
            clock[0] = completed
            return result
        with patch.object(predict, 'predict_snapshot', side_effect=finish):
            self.assertEqual(fixture.run_predict(clock=lambda: clock[0])['created'], 1)
        row = fixture.conn.execute('SELECT * FROM predictions').fetchone()
        self.assertEqual(row['created_at'], completed.isoformat())
        artifact = load_artifact(fixture.conn, row['id'])
        assert artifact is not None
        self.assertEqual(artifact['provenance']['created_at'], row['created_at'])
        self.assertEqual(artifact['provenance']['as_of'], started.isoformat())
        replay = replay_artifact(artifact)
        self.assertTrue(replay['verified'])
        self.assertTrue(matches_prediction(replay['output'], row))

    def test_llm_artifact_contains_exact_request_response_without_credentials(self):
        with patch.object(Path, 'exists', lambda path: False if path.name == '.env' else path.is_file() or path.is_dir()):
            from model import research
        news = [{'title': 'Home new manager', 'summary': 'News', 'source_name': 'BBC',
                 'url': 'https://www.bbc.co.uk/sport/story', 'published_at': '2026-01-01'}]
        text = json.dumps({'factors': [], 'conclusion_id': 'test'})
        raw = {'candidates': [{'content': {'parts': [{'text': text}]}}], 'modelVersion': 'fixture-model'}
        class Response:
            status_code = 200
            content = json.dumps(raw).encode()
            def json(self):
                return raw
            @property
            def text(self):
                return self.content.decode()
        with patch.dict('os.environ', {'GEMINI_API_KEY': 'fixture-secret', 'GEMINI_MODEL': 'gemini-3.1-flash-lite'}), \
             patch.object(research, '_GEMINI_CIRCUIT_OPEN', False), \
             patch.object(research.httpx, 'post', return_value=Response()) as post:
            result = research.analyze_qualitative(dict(home_name='Home', away_name='Away', competition_name='League'), news, [], set(), set())
        self.assertTrue(result.used_llm)
        self.assertEqual(result.audit['request'], post.call_args.kwargs['json'])
        self.assertEqual(result.audit['attempts'][0]['raw_response'], Response().text)
        self.assertEqual(result.audit['attempts'][0]['model'], 'gemini-3.1-flash-lite')
        self.assertNotIn('fixture-secret', json.dumps(result.model_dump()))

    def test_chronological_validation_reports_no_history_and_fits_only_training(self):
        with patch.object(Path, 'exists', lambda path: False if path.name == '.env' else path.is_file() or path.is_dir()):
            from test_model_audit import ModelAuditTests
        from model.replay_archive import validate_snapshots
        fixture = ModelAuditTests()
        fixture.setUp()
        self.addCleanup(fixture.tearDown)
        fixture.conn.execute("DELETE FROM matches")
        # Four archived prospective predictions, two training dates, two holdout dates.
        for mid, kickoff, created in [
            ('train1', '2026-01-04T20:00:00Z', '2026-01-04T18:00:00+00:00'),
            ('train2', '2026-01-08T20:00:00Z', '2026-01-08T18:00:00+00:00'),
            ('hold1', '2026-01-14T20:00:00Z', '2026-01-14T18:00:00+00:00'),
            ('hold2', '2026-01-18T20:00:00Z', '2026-01-18T18:00:00+00:00'),
        ]:
            fixture.match(mid, kickoff, 'SCHEDULED')
            fixture.run_predict(created)
            fixture.conn.execute("UPDATE matches SET status='FINISHED',updated_at=? WHERE id=?", (kickoff, mid))
        fixture.match('no_history', '2026-01-19T20:00:00Z')
        fixture.match('legacy', '2026-01-20T20:00:00Z')
        fixture.conn.execute("INSERT INTO predictions (match_id,version,p_home,p_draw,p_away,lambda_home,lambda_away,confidence,conclusion,created_at) VALUES ('legacy','H1',50,30,20,1.5,1.,'Sedang','legacy','2026-01-20T18:00:00Z')")
        # A later excluded-source snapshot must not mask valid prospective archive.
        for source, mid in [('backfill', 'train1'), ('live', 'train2'), ('invalidated-fixture', 'hold1')]:
            fixture.conn.execute("""INSERT INTO predictions
                (match_id,version,p_home,p_draw,p_away,lambda_home,lambda_away,confidence,conclusion,model_source,created_at)
                SELECT match_id,version,p_home,p_draw,p_away,lambda_home,lambda_away,confidence,conclusion,?,
                    substr(created_at,1,11)||'19:00:00Z' FROM predictions WHERE match_id=?""", (source,mid))
        report = validate_snapshots(fixture.conn, '2026-01-10T00:00:00Z')
        self.assertEqual(report['coverage']['finished_matches'], 6)
        self.assertEqual(report['coverage']['replayable'], 4)
        self.assertEqual(report['coverage']['no_history'], 1)
        self.assertEqual(report['coverage']['legacy_nonreplayable'], 1)
        self.assertEqual(report['training']['count'], 2)
        self.assertEqual(report['holdout']['count'], 2)
        self.assertEqual(report['temperature_fit']['match_ids'], ['train1', 'train2'])
        self.assertEqual(report['temperature_fit']['status'], 'fit_training_only')
        fixture.conn.execute("UPDATE matches SET home_score=0,away_score=6 WHERE id LIKE 'hold%'")
        changed = validate_snapshots(fixture.conn, '2026-01-10T00:00:00Z')
        self.assertEqual(changed['temperature_fit'], report['temperature_fit'])
        self.assertNotEqual(changed['holdout']['fitted']['log_loss'], report['holdout']['fitted']['log_loss'])
        fixture.conn.execute("UPDATE matches SET ext_ids=? WHERE id='hold1'", (json.dumps({'prediction_valid_after': '2026-01-14T19:00:00Z'}),))
        self.assertEqual(validate_snapshots(fixture.conn, '2026-01-10T00:00:00Z')['coverage']['no_history'], 2)

    def test_readonly_cli_reports_empty_coverage_without_config_or_env(self):
        import os
        import subprocess
        import tempfile
        scratch = Path(os.environ.get('TMPDIR') or Path.home() / 'AppData/Local/hermes/cache/scratch')
        scratch.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=scratch) as directory:
            db = Path(directory) / 'audit.db'
            conn = sqlite3.connect(db)
            conn.execute('CREATE TABLE matches (id TEXT,status TEXT,home_score INTEGER,away_score INTEGER)')
            conn.commit()
            conn.close()
            before = db.read_bytes()
            command = [sys.executable, str(Path(__file__).resolve().parent.parent / 'replay.py'),
                       str(db), '--split', '2026-01-10T00:00:00Z']
            result = subprocess.run(command, capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            report = json.loads(result.stdout)
            self.assertEqual(report['coverage']['finished_matches'], 0)
            self.assertEqual(report['temperature_fit']['status'], 'no_training_history')
            self.assertIsNone(report['holdout']['fitted'])
            self.assertEqual(db.read_bytes(), before)

    def test_literal_production_v4_archive_replays_unchanged(self):
        from model.replay_archive import replay_artifact
        for name in ('v4_snapshot.json', 'v4_high_snapshot.json'):
            artifact = json.loads((Path(__file__).parent / 'fixtures' / name).read_text(encoding='utf-8'))
            self.assertTrue(replay_artifact(artifact)['verified'], name)

    def test_validation_reports_confidence_support_errors_and_uncertainty(self):
        from model.replay_archive import validate_snapshots
        conn = self.replay_fixture()
        report = validate_snapshots(conn, '2026-01-10T00:00:00Z')
        tier = report['holdout']['archived']['confidence_tiers']['Tinggi']
        self.assertEqual((tier['count'], tier['correct'], tier['incorrect']), (1, 1, 0))
        self.assertEqual(tier['coverage'], 1.0)
        self.assertGreater(tier['wilson_95'][1], tier['wilson_95'][0])
        self.assertFalse(tier['reliability_established'])
        self.assertIsNone(report['training']['archived']['confidence_tiers']['Tinggi']['accuracy'])

    def test_evidence_policy_preserves_legacy_replay_but_caps_new_snapshots(self):
        from model.numeric import predict_snapshot
        from model.replay_archive import load_artifact, replay_artifact
        conn = self.replay_fixture()
        artifact = load_artifact(conn, 1)
        self.assertEqual(artifact['expected']['confidence'], 'Tinggi')
        self.assertTrue(replay_artifact(artifact)['verified'])
        artifact['numeric']['confidence_policy'] = dict(version=1, data_ready=False, evidence=None)
        output = predict_snapshot(artifact['numeric'], artifact['conclusion'])
        self.assertEqual(output['confidence'], 'Sedang')
        self.assertEqual(output['probabilities'], artifact['expected']['probabilities'])
        self.assertNotIn('keyakinan tinggi', output['conclusion'])

    def test_non_dict_replay_artifacts_return_structured_failure(self):
        from model.replay_archive import replay_artifact
        for artifact in (None, [], [1], 'invalid', 1):
            with self.subTest(artifact=artifact):
                report = replay_artifact(artifact)
                self.assertFalse(report['verified'])
                self.assertEqual(report['reason'], 'invalid archive inputs')

    def test_archive_checksum_and_malformed_replay_are_rejected(self):
        from model.replay_archive import archive_prediction, load_artifact, replay_artifact
        conn = sqlite3.connect(':memory:')
        self.addCleanup(conn.close)
        conn.execute('CREATE TABLE predictions (id INTEGER PRIMARY KEY)')
        conn.execute('INSERT INTO predictions VALUES (1)')
        archive_prediction(conn, 1, {'schema_version': 1})
        conn.execute('DROP TRIGGER prediction_inputs_no_update')
        conn.execute("UPDATE prediction_inputs SET artifact='{}'")
        with self.assertRaisesRegex(ValueError, 'checksum'):
            load_artifact(conn, 1)
        self.assertFalse(replay_artifact({'schema_version': 1})['verified'])
        self.assertFalse(replay_artifact({'schema_version': 99})['verified'])
        from model.numeric import predict_snapshot
        inputs = {'base': {'eh': float('nan')}, 'multipliers': [[], []], 'rho': -.075,
                  'temperature': 1.12, 'aggregate': None}
        with self.assertRaisesRegex(ValueError, 'finite'):
            predict_snapshot(inputs, {})


if __name__ == '__main__':
    unittest.main()
