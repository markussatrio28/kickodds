"""Offline audit regressions; all persistence isolated in memory."""
from __future__ import annotations

import json
import sqlite3
import sys
import unittest
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import evaluate
import predict
from db import SQLITE_SCHEMA


class ModelAuditTests(unittest.TestCase):
    def setUp(self):
        self.conn = sqlite3.connect(":memory:")
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript(SQLITE_SCHEMA)
        self.conn.execute("INSERT INTO competitions (code,name,country,flag_code,espn_slug) VALUES ('EPL','League','GB','gb','eng.1')")
        for team in ('home', 'away'):
            self.conn.execute("INSERT INTO teams (id,name,short_name,abbreviation,updated_at) VALUES (?,?,?,?,?)", (team, team, team, team, '2026-01-01'))
        self.match('target', '2026-01-10T20:00:00+00:00')

    def tearDown(self):
        self.conn.close()

    def match(self, mid, kickoff, status='FINISHED'):
        self.conn.execute("INSERT INTO matches (id,competition_code,season,home_id,away_id,kickoff_utc,status,home_score,away_score,updated_at) VALUES (?,'EPL','2026','home','away',?,?,2,0,'2026-01-01')", (mid, kickoff, status))

    def prediction(self, created_at, latest=1, home=70):
        return self.conn.execute("INSERT INTO predictions (match_id,version,p_home,p_draw,p_away,lambda_home,lambda_away,confidence,conclusion,is_latest,created_at) VALUES ('target','H1',?,20,?,1.5,1.0,'Sedang','fixture',?,?)", (home, 80-home, latest, created_at)).lastrowid

    @contextmanager
    def connection(self):
        yield self.conn

    def evaluate(self):
        with patch.object(evaluate, 'init_db'), patch.object(evaluate, 'get_conn', self.connection):
            return evaluate.run()

    def test_evaluate_uses_last_strictly_pre_kickoff_not_latest(self):
        self.prediction('2026-01-10T18:00:00Z', latest=0)
        expected = self.prediction('2026-01-10T19:30:00Z', latest=0, home=20)
        self.prediction('2026-01-10T20:00:00+00:00', latest=0)
        self.prediction('2026-01-10T21:00:00+00:00')
        self.evaluate()
        row = self.conn.execute('SELECT * FROM evaluations').fetchone()
        self.assertEqual(row['prediction_id'], expected)
        self.assertEqual(row['correct_1x2'], 0)

    def test_evaluate_removes_invalid_metric_without_deleting_raw_prediction(self):
        pred_id = self.prediction('2026-01-10T21:00:00+00:00')
        self.conn.execute("INSERT INTO evaluations VALUES ('target',?,'EPL','H','H','2-0','2-0',1,1,0,0,'2026-01-11')", (pred_id,))
        self.assertEqual(self.evaluate()['evaluated'], 0)
        self.assertEqual(self.conn.execute('SELECT COUNT(*) FROM evaluations').fetchone()[0], 0)
        self.assertEqual(self.conn.execute('SELECT COUNT(*) FROM predictions').fetchone()[0], 1)

    def test_corrected_fixture_cannot_reevaluate_old_archived_prediction(self):
        self.prediction('2026-01-10T18:00:00Z')
        self.conn.execute("UPDATE matches SET ext_ids=?", (json.dumps({'prediction_valid_after':'2026-01-10T19:00:00Z'}),))
        self.assertEqual(self.evaluate()['evaluated'], 0)
        self.assertEqual(self.conn.execute('SELECT count(*) FROM predictions').fetchone()[0], 1)

    def run_predict(self, now='2026-01-11T12:00:00+00:00', clock=None):
        with patch.object(predict, 'init_db'), patch.object(predict, 'get_conn', self.connection), \
             patch.object(predict, 'load_historical_matches', return_value=[]), \
             patch('model.research._call_gemini', return_value=None), \
             patch.object(predict, 'EspnClient') as client, \
             patch.object(predict, 'utc_now', side_effect=clock, return_value=datetime.fromisoformat(now)):
            client.return_value.fetch_season_completed_matches.return_value = []
            return predict.run(force=True)

    def test_live_and_backfill_cannot_replace_prospective_even_with_force(self):
        pred_id = self.prediction('2026-01-10T19:00:00+00:00')
        for status in ('LIVE', 'FINISHED', 'SCHEDULED'):
            with self.subTest(status=status):
                self.conn.execute('UPDATE matches SET status=?', (status,))
                self.assertEqual(self.run_predict()['created'], 0)
                rows = self.conn.execute('SELECT id,is_latest FROM predictions').fetchall()
                self.assertEqual([(r['id'], r['is_latest']) for r in rows], [(pred_id, 1)])

    def test_prediction_crossing_kickoff_during_computation_is_not_published(self):
        from model.replay_archive import init_archive_schema
        init_archive_schema(self.conn)
        self.conn.execute("UPDATE matches SET status='SCHEDULED'")
        for stage in ('analyze_qualitative', 'predict_snapshot'):
            for completion in ('2026-01-10T20:00:00+00:00', '2026-01-10T20:00:20+00:00'):
                with self.subTest(stage=stage, completion=completion):
                    clock = [datetime.fromisoformat('2026-01-10T19:59:59+00:00')]
                    compute = getattr(predict, stage)
                    def finish(*args, **kwargs):
                        result = compute(*args, **kwargs)
                        clock[0] = datetime.fromisoformat(completion)
                        return result
                    with patch.object(predict, stage, side_effect=finish):
                        self.assertEqual(self.run_predict(clock=lambda: clock[0])['created'], 0)
                    self.assertEqual(self.conn.execute('SELECT count(*) FROM predictions').fetchone()[0], 0)
                    self.assertEqual(self.conn.execute('SELECT count(*) FROM prediction_inputs').fetchone()[0], 0)
                    self.conn.execute("UPDATE matches SET status='FINISHED'")
                    self.assertEqual(self.evaluate()['evaluated'], 0)
                    self.conn.execute("UPDATE matches SET status='SCHEDULED'")

    def test_long_match_loop_rechecks_kickoff_and_uses_fresh_input_cutoff(self):
        from model.replay_archive import load_artifact
        self.conn.execute("UPDATE matches SET status='SCHEDULED'")
        self.match('expired', '2026-01-10T20:00:10+00:00', 'SCHEDULED')
        self.match('upcoming', '2026-01-10T20:05:00+00:00', 'SCHEDULED')
        clock = [datetime.fromisoformat('2026-01-10T19:59:59+00:00')]
        compute = predict.analyze_qualitative
        def finish(*args, **kwargs):
            result = compute(*args, **kwargs)
            clock[0] = datetime.fromisoformat('2026-01-10T20:00:20+00:00')
            return result
        with patch.object(predict, 'analyze_qualitative', side_effect=finish) as research:
            self.assertEqual(self.run_predict(clock=lambda: clock[0])['created'], 1)
        self.assertEqual(research.call_count, 2)
        row = self.conn.execute('SELECT * FROM predictions').fetchone()
        self.assertEqual(row['match_id'], 'upcoming')
        artifact = load_artifact(self.conn, row['id'])
        assert artifact is not None
        self.assertEqual(artifact['provenance']['as_of'], clock[0].isoformat())

    def upcoming_lambdas(self):
        self.conn.execute("UPDATE matches SET status='SCHEDULED' WHERE id='target'")
        self.run_predict('2026-01-10T19:00:00+00:00')
        return tuple(self.conn.execute('SELECT lambda_home,lambda_away FROM predictions ORDER BY id DESC LIMIT 1').fetchone())

    def test_h2h_same_day_legacy_or_date_only_never_changes_prediction(self):
        before = self.upcoming_lambdas()
        for date in ('2026-01-10', '2026-01-10T15:00:00+00:00', '2026-01-10T16:00:00+00:00', '2026-01-10T21:00:00+00:00'):
            self.conn.execute("INSERT INTO head_to_head (match_id,past_date,home_team,away_team,home_score,away_score) VALUES ('target',?,'home','away',3,0)", (date,))
        self.assertEqual(self.upcoming_lambdas(), before)

    def test_standings_updated_after_asof_cannot_change_fallback_strength(self):
        before = self.upcoming_lambdas()
        self.conn.execute("INSERT INTO standings (competition_code,season,team_id,rank,played,gf,ga,gd,points,updated_at) VALUES ('EPL','2026','home',1,10,40,1,39,30,'2026-01-11T00:00:00Z')")
        self.assertEqual(self.upcoming_lambdas(), before)

    def test_unverified_availability_never_changes_prediction(self):
        before = self.upcoming_lambdas()
        self.conn.execute("INSERT INTO availability (team_id,player_name,type,importance,source,updated_at) VALUES ('home','Coach Name','injury','key','regex','2026-01-09')")
        self.assertEqual(self.upcoming_lambdas(), before)

    def test_form_at_or_after_asof_never_enters_features_or_readiness(self):
        from model.dixon_coles import LeagueDCParams
        from model.elo import EloEngine
        from model.replay_archive import load_artifact
        elo = EloEngine()
        elo.ratings.update(home=1900.0, away=1400.0)
        dc = LeagueDCParams(['home', 'away'], {'home': .8, 'away': -.4}, {'home': .4, 'away': -.5}, .24, .15, -.075)
        self.conn.execute("UPDATE matches SET status='SCHEDULED'")
        for team in ('home', 'away'):
            players = json.dumps([dict(name=f'{team}-{i}', starter=True) for i in range(11)])
            self.conn.execute("INSERT INTO lineups (match_id,team_id,players,is_official,updated_at) VALUES ('target',?,?,1,'2026-01-10T18:00:00Z')", (team, players))

        def add_form(team, ref, date):
            self.conn.execute("INSERT INTO team_form (team_id,match_ref,match_date,opponent_name,is_home,gf,ga,result) VALUES (?,?,?,'opponent',1,9,0,'W')", (team, ref, date))

        def snapshot():
            self.assertEqual(self.run_predict('2026-01-10T19:00:00+00:00')['created'], 1)
            row = self.conn.execute('SELECT * FROM predictions ORDER BY id DESC LIMIT 1').fetchone()
            artifact = load_artifact(self.conn, row['id'])
            assert artifact is not None
            return artifact

        with patch.object(predict, '_build_state_at_cutoff', return_value=(elo, {'EPL': dc})), \
             patch('model.confidence.collect_evidence', return_value=dict(count=100, wins=85, mean_probability=.85)):
            for past_dates in ([], ['2026-01-10T20:30:00+03:00', '2026-01-09T18:00:00Z',
                                    '2026-01-08T18:00:00Z', '2026-01-07T18:00:00Z']):
                with self.subTest(past_dates=past_dates):
                    self.conn.execute('DELETE FROM team_form')
                    for team in ('home', 'away'):
                        for i, date in enumerate(past_dates):
                            add_form(team, f'past-{i}', date)
                    before = snapshot()
                    for team in ('home', 'away'):
                        for i, date in enumerate(['2026-01-10T19:30:00Z', '2026-01-10T12:30:00-07:00',
                                                  '2026-01-10T19:00:00+00:00', '2026-01-10T12:00:00-07:00',
                                                  '2026-01-10T19:45:00+00:00']):
                            add_form(team, f'future-{i}', date)
                    after = snapshot()
                    for side in ('home', 'away'):
                        rows = after['features'][side + '_form_rows']
                        self.assertEqual({r['match_ref'] for r in rows}, {f'past-{i}' for i in range(len(past_dates))})
                        self.assertEqual(after['numeric']['base'][side + '_form']['count'], len(past_dates))
                    self.assertEqual(after['numeric'], before['numeric'])
                    self.assertEqual(after['expected'], before['expected'])
                    self.assertIs(after['numeric']['confidence_policy']['data_ready'], False)
                    self.assertNotEqual(after['expected']['confidence'], 'Tinggi')

    def test_news_after_asof_cannot_change_prediction(self):
        before = self.upcoming_lambdas()
        self.conn.execute("INSERT INTO news (url,domain,source_name,title,published_at,team_ids) VALUES ('https://www.bbc.co.uk/story','bbc.co.uk','BBC','home injury crisis','2026-01-11T00:00:00Z','[\"home\"]')")
        self.assertEqual(self.upcoming_lambdas(), before)

    def lineup(self, mid, names, updated='2026-01-09T12:00:00+00:00'):
        players = json.dumps([{'name': name, 'starter': True} for name in names])
        self.conn.execute("INSERT INTO lineups (match_id,team_id,players,is_official,updated_at) VALUES (?,'home',?,1,?)", (mid, players, updated))

    def test_future_lineup_cannot_change_rotation(self):
        names = [f'P{i}' for i in range(11)]
        self.lineup('target', names)
        self.match('past', '2026-01-08T20:00:00Z')
        self.lineup('past', names)
        before = predict._detect_lineup_rotation(self.conn, 'target', 'home')
        self.match('future', '2026-01-12T20:00:00Z')
        self.lineup('future', [f'X{i}' for i in range(11)])
        self.assertEqual(predict._detect_lineup_rotation(self.conn, 'target', 'home'), before)

    def test_rotation_uses_last_starters_not_union(self):
        names = [f'P{i}' for i in range(11)]
        self.lineup('target', names)
        self.match('last', '2026-01-08T20:00:00Z')
        self.lineup('last', names)
        self.match('older', '2026-01-05T20:00:00Z')
        self.lineup('older', names[:5] + [f'X{i}' for i in range(6)])
        self.assertEqual(predict._detect_lineup_rotation(self.conn, 'target', 'home'), (1.0, 0))

    def test_score_matrix_keeps_poisson_tail_below_tolerance(self):
        from math import exp, factorial
        from model.dixon_coles import score_matrix
        for lam, mu in ((3.5, 1.0), (4.8, 1.0), (4.8, 4.8)):
            mat = score_matrix(lam, mu, rho=0.0)
            retained = sum(exp(-lam)*lam**k/factorial(k) for k in range(mat.shape[0])) * sum(exp(-mu)*mu**k/factorial(k) for k in range(mat.shape[1]))
            self.assertLess(1.0-retained, 1e-8)
            self.assertAlmostEqual(float(mat.sum()), 1.0)

    def test_calibration_covers_zero_and_small_buckets(self):
        from model.backtest import _calibration_buckets
        records = [(0.0, 0)] + [(0.05, 0)]*19 + [(0.3, 1)]*3 + [(0.9, 1)]*10 + [(1.0, 1)]
        buckets = _calibration_buckets(records)
        self.assertEqual(sum(b['count'] for b in buckets), len(records))
        self.assertEqual(buckets[0]['count'], 20)
        self.assertTrue(next(b for b in buckets if b['count'] == 3)['small_sample'])

    def test_production_backtest_same_numeric_snapshot(self):
        from model.backtest import _predict_historical_match
        from model.dixon_coles import LeagueDCParams, round_1x2_to_100
        from model.elo import EloEngine
        elo = EloEngine()
        elo.ratings.update(home=1900.0, away=1400.0)
        dc = LeagueDCParams(['home', 'away'], {'home': .8, 'away': -.4}, {'home': .4, 'away': -.5}, .24, .15, -.075)
        self.conn.execute("UPDATE matches SET status='SCHEDULED'")
        with patch.object(predict, '_build_state_at_cutoff', return_value=(elo, {'EPL': dc})):
            self.run_predict('2026-01-10T19:00:00+00:00')
        live = tuple(self.conn.execute('SELECT p_home,p_draw,p_away FROM predictions').fetchone())
        hist = _predict_historical_match('home', 'away', 'EPL', dc, elo, {})
        self.assertEqual(live, round_1x2_to_100(*hist[:3]))

    def test_new_predictions_identify_revised_model_without_relabeling_archive(self):
        old_id = self.prediction('2026-01-10T18:00:00Z')
        self.upcoming_lambdas()
        sources = dict(self.conn.execute('SELECT id,model_source FROM predictions'))
        self.assertEqual(sources[old_id], 'dixon-coles+nlp')
        from model.numeric import MODEL_SOURCE
        self.assertTrue(sources[max(sources)].startswith(MODEL_SOURCE))

    def test_verified_fpl_availability_before_asof_applies_while_future_ignored(self):
        from sources.fpl import FPL_SOURCE
        before = self.upcoming_lambdas()
        # Future verified snapshot (after 19:00 as_of) must NOT alter prediction
        self.conn.execute(
            "INSERT INTO availability (team_id,player_name,type,importance,source,updated_at) VALUES ('home','Future Star','injury','key',?,'2026-01-10T19:30:00+00:00')",
            (FPL_SOURCE,),
        )
        self.assertEqual(self.upcoming_lambdas(), before)
        # Pre-cutoff verified FPL key injury MUST reduce home lambda
        self.conn.execute(
            "INSERT INTO availability (team_id,player_name,type,importance,source,updated_at) VALUES ('home','Key Striker','injury','key',?,'2026-01-09T12:00:00+00:00')",
            (FPL_SOURCE,),
        )
        after = self.upcoming_lambdas()
        self.assertLess(after[0], before[0])

    def test_weighted_attacking_rotation_penalizes_core_forwards_dropped(self):
        base_xi = [{'name': f'D{i}', 'starter': True, 'position': 'DF'} for i in range(5)] + \
                  [{'name': f'M{i}', 'starter': True, 'position': 'MF'} for i in range(4)] + \
                  [{'name': f'F{i}', 'starter': True, 'position': 'FW'} for i in range(2)]
        for idx, day in enumerate(('2026-01-02', '2026-01-05', '2026-01-08')):
            mid = f'prev_{idx}'
            self.match(mid, f'{day}T20:00:00Z')
            self.conn.execute(
                "INSERT INTO lineups (match_id,team_id,players,is_official,updated_at) VALUES (?,'home',?,1,?)",
                (mid, json.dumps(base_xi), f'{day}T19:00:00+00:00'),
            )
        # Drop both core forwards (2 regular FW starters -> weighted 2 * 1.30 * 1.20 = 3.12 >= 2.4)
        rotated = base_xi[:9] + [
            {'name': 'Sub1', 'starter': True, 'position': 'FW'},
            {'name': 'Sub2', 'starter': True, 'position': 'FW'},
        ]
        self.conn.execute(
            "INSERT INTO lineups (match_id,team_id,players,is_official,updated_at) VALUES ('target','home',?,1,'2026-01-10T19:00:00+00:00')",
            (json.dumps(rotated),),
        )
        mult, cnt = predict._detect_lineup_rotation(self.conn, 'target', 'home')
        self.assertEqual(cnt, 2)
        self.assertLess(mult, 1.0)


if __name__ == '__main__':
    unittest.main()
