"""Evidence gate fixtures are synthetic; no network or application configuration."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


class ConfidencePolicyTests(unittest.TestCase):
    def test_probability_alone_cannot_unlock_high_confidence(self):
        from model.confidence import confidence_label
        self.assertEqual(confidence_label([90, 6, 4]), 'Sedang')
        self.assertEqual(confidence_label([40, 30, 30]), 'Rendah')

    def test_high_confidence_requires_sufficient_calibrated_evidence_and_data(self):
        from model.confidence import confidence_label
        evidence = dict(count=100, wins=85, mean_probability=.85)
        self.assertEqual(confidence_label([85, 10, 5], data_ready=True, evidence=evidence), 'Tinggi')
        for changes in [dict(count=99, wins=85), dict(wins=70), dict(mean_probability=.99)]:
            self.assertEqual(confidence_label([85, 10, 5], data_ready=True, evidence=evidence | changes), 'Sedang')
        self.assertEqual(confidence_label([85, 10, 5], evidence=evidence), 'Sedang')
        self.assertEqual(confidence_label([60, 25, 15], data_ready=True, evidence=evidence), 'Sedang')

    def test_malformed_evidence_and_readiness_fail_closed(self):
        from model.confidence import confidence_label, data_ready
        for evidence in [dict(count=100,wins=101,mean_probability=.8),
                         dict(count=100,wins=85,mean_probability=float('nan'))]:
            with self.assertRaises(ValueError):
                confidence_label([85,10,5],data_ready=True,evidence=evidence)
        self.assertEqual(confidence_label([85,10,5],data_ready='yes',evidence=dict(count=100,wins=85,mean_probability=.85)), 'Sedang')
        self.assertFalse(data_ready([dict(team_id='h',is_official=True,players='[1]',updated_at='2026-01-01T00:00:00Z')], ['h','a'], '2026-01-01T01:00:00Z', [5,5], [True,True]))

    def test_data_readiness_rejects_duplicate_and_future_official_starters(self):
        import json
        from model.confidence import data_ready
        rows = [dict(team_id=t, is_official=1, updated_at='2026-01-01T12:00:00Z',
                     players=json.dumps([dict(name=f'{t}-{i}', starter=True) for i in range(11)])) for t in ['h','a']]
        self.assertTrue(data_ready(rows, ['h','a'], '2026-01-01T13:00:00Z', [5,5], [True,True]))
        self.assertFalse(data_ready(rows, ['h','a'], '2026-01-01T11:00:00Z', [5,5], [True,True]))
        self.assertFalse(data_ready(rows, ['h','a'], '2026-01-01T13:00:00Z', [4,5], [True,True]))
        self.assertFalse(data_ready(rows, ['h','a'], '2026-01-01T13:00:00Z', [5,5], [True,False]))
        rows[0]['players'] = json.dumps([dict(name='same',starter=True)]*11)
        self.assertFalse(data_ready(rows, ['h','a'], '2026-01-01T13:00:00Z', [5,5], [True,True]))

    def test_readiness_rejects_stale_empty_and_malformed_inputs(self):
        import json
        from model.confidence import data_ready
        rows = [dict(team_id=t, is_official=1, updated_at='2026-01-01T12:00:00Z',
                     players=json.dumps([dict(name=f'{t}-{i}', starter=True) for i in range(11)])) for t in ['h','a']]
        for as_of, counts, fitted in [('2026-01-01T18:00:01Z', [5,5], [True,True]),
                                     ('2026-01-01T13:00:00Z', [], []),
                                     ('2026-01-01T13:00:00Z', [5], [True]),
                                     ('2026-01-01T13:00:00Z', ['5',5], [True,True]),
                                     ('2026-01-01T13:00:00Z', [5,5], ['yes',True]),
                                     ('2026-01-01T13:00:00Z', [5,5], [1,True]),
                                     ('2026-01-01T13:00:00Z', None, None)]:
            with self.subTest(as_of=as_of, counts=counts, fitted=fitted):
                self.assertFalse(data_ready(rows, ['h','a'], as_of, counts, fitted))
        rows[0]['is_official'] = 'yes'
        self.assertFalse(data_ready(rows, ['h','a'], '2026-01-01T13:00:00Z', [5,5], [True,True]))

    def test_evidence_uses_only_verified_same_cohort_results_known_before_cutoff(self):
        import sqlite3
        from model.confidence import collect_evidence
        from model.replay_archive import archive_prediction
        from test_replay_audit import ReplayAuditTests
        fixture = ReplayAuditTests()
        conn = fixture.replay_fixture()
        self.addCleanup(fixture.doCleanups)
        conn.execute("UPDATE predictions SET model_source='dixon-coles-v5+nlp'")
        # Missing the new evidence/data policy: old threshold-only archives cannot certify a new model.
        self.assertEqual(collect_evidence(conn, '2026-02-01T00:00:00Z', 'EPL', 'dixon-coles-v5+nlp', 75)['count'], 0)
        from model.replay_archive import load_artifact
        from model.numeric import predict_snapshot
        artifact = load_artifact(conn, 1)
        assert artifact is not None
        artifact['numeric']['confidence_policy'] = dict(version=1, data_ready=True, evidence=None)
        output = predict_snapshot(artifact['numeric'], artifact['conclusion'])
        conn.execute('DROP TRIGGER prediction_inputs_no_update')
        conn.execute('DROP TRIGGER prediction_inputs_no_delete')
        conn.execute('DELETE FROM prediction_inputs')
        artifact['expected'] = output
        conn.execute('UPDATE predictions SET confidence=?,conclusion=?', (output['confidence'], output['conclusion']))
        archive_prediction(conn, 1, artifact)
        probability = max(output['percentages'])
        evidence = collect_evidence(conn, '2026-02-01T00:00:00Z', 'EPL', 'dixon-coles-v5+nlp', probability)
        # A policy bool is not proof: original fixture has zero form, no lineups or fitted state.
        self.assertEqual(evidence['count'], 0)

    def evidence_fixture(self):
        import json
        from model.numeric import predict_snapshot
        from model.replay_archive import load_artifact, provenance
        from test_replay_audit import ReplayAuditTests
        fixture = ReplayAuditTests()
        conn = fixture.replay_fixture()
        self.addCleanup(fixture.doCleanups)
        artifact = load_artifact(conn, 1)
        artifact['numeric']['base']['home_form']['count'] = 5
        artifact['numeric']['base']['away_form']['count'] = 5
        artifact['numeric']['confidence_policy'] = dict(version=1, data_ready=True, evidence=None,
                                                       fitted_teams=['home','away'], cohort='LINEUP')
        artifact['provenance'] = {**provenance(), 'as_of': '2026-01-14T17:59:00Z',
                                  'created_at': '2026-01-14T18:00:00Z', 'dc_sources': ['EPL','EPL']}
        artifact['qualitative'] = dict(used_llm=False, audit=dict(mode='nlp', allow_llm=True, attempts=[]))
        artifact['fitted_state'] = dict(dc_by_comp={'EPL': dict(attack={'home': .3, 'away': -.1},
                                                               defense={'home': .1, 'away': -.2})})
        artifact['features']['lineups'] = [dict(team_id=t, is_official=1, updated_at='2026-01-14T17:00:00Z',
            players=json.dumps([dict(name=f'{t}-{i}',starter=True) for i in range(11)])) for t in ['home','away']]
        for side, team in [('home','home'), ('away','away')]:
            artifact['features'][side + '_form_rows'] = [dict(team_id=team, match_date=f'2026-01-{day:02}T20:00:00Z',
                gf=2, ga=1, result='W', is_home=1) for day in range(1,6)]
        artifact['expected'] = predict_snapshot(artifact['numeric'], artifact['conclusion'])
        out = artifact['expected']
        conn.execute("UPDATE predictions SET model_source='dixon-coles-v5+nlp',confidence=?,conclusion=?", (out['confidence'],out['conclusion']))
        conn.execute("ALTER TABLE predictions ADD COLUMN version TEXT DEFAULT 'LINEUP'")
        conn.execute('DROP TRIGGER prediction_inputs_no_update')
        conn.execute('DROP TRIGGER prediction_inputs_no_delete')
        return conn, artifact

    def store_artifact(self, conn, artifact):
        import json, hashlib
        text = json.dumps(artifact, sort_keys=True, allow_nan=False)
        conn.execute('UPDATE prediction_inputs SET artifact=?,sha256=? WHERE prediction_id=1',
                     (text,hashlib.sha256(text.encode()).hexdigest()))

    def test_matching_ready_immutable_features_count_once_and_losses_count(self):
        from model.confidence import collect_evidence
        conn, artifact = self.evidence_fixture()
        self.store_artifact(conn, artifact)
        args = (conn, '2026-02-01T00:00:00Z', 'EPL', 'dixon-coles-v5+nlp', max(artifact['expected']['percentages']))
        self.assertEqual(collect_evidence(*args)['count'], 1)
        conn.execute("UPDATE matches SET home_score=0,away_score=2")
        conn.execute("INSERT INTO predictions SELECT 2,match_id,'2026-01-14T17:00:00Z',model_source,p_home,p_draw,p_away,lambda_home,lambda_away,top_scores,conclusion,confidence,ko_prob_home,ko_prob_away,version FROM predictions WHERE id=1")
        result = collect_evidence(*args)
        self.assertEqual((result['count'],result['wins']), (1,0))

    def test_evidence_excludes_non_dict_and_nested_malformed_archives(self):
        from copy import deepcopy
        from model.confidence import collect_evidence
        conn, original = self.evidence_fixture()
        args = (conn, '2026-02-01T00:00:00Z', 'EPL', 'dixon-coles-v5+nlp', max(original['expected']['percentages']))
        self.store_artifact(conn, original)
        self.assertEqual(collect_evidence(*args)['count'], 1)
        paths = [(), ('provenance',), ('numeric',), ('numeric', 'confidence_policy'),
                 ('qualitative',), ('features',), ('features', 'match'),
                 ('numeric', 'base'), ('numeric', 'base', 'home_form'),
                 ('fitted_state',), ('fitted_state', 'dc_by_comp'),
                 ('features', 'home_form_rows', 0), ('provenance', 'as_of')]
        for path in paths:
            for malformed in ([1], None, 1, 'bad'):
                with self.subTest(path=path, malformed=malformed):
                    artifact = deepcopy(original)
                    if path:
                        parent = artifact
                        for key in path[:-1]:
                            parent = parent[key]
                        parent[path[-1]] = malformed
                    else:
                        artifact = malformed
                    self.store_artifact(conn, artifact)
                    self.assertEqual(collect_evidence(*args), dict(count=0, wins=0, mean_probability=0.0))
        self.store_artifact(conn, original)
        self.assertEqual(collect_evidence(*args)['count'], 1)

    def test_evidence_denies_each_provenance_mismatch_or_missing_provenance(self):
        from copy import deepcopy
        from model.confidence import collect_evidence
        conn, original = self.evidence_fixture()
        mutations = [('provenance',None), ('predict_sha256','bad'), ('python','other')]
        mutations += [(key,'bad') for key in original['provenance']['code_sha256']]
        mutations += [(key,'other') for key in original['provenance']['packages']]
        for key,value in mutations:
            with self.subTest(key=key):
                artifact = deepcopy(original)
                if key == 'provenance':
                    artifact.pop(key)
                elif key in artifact['provenance']['code_sha256']:
                    artifact['provenance']['code_sha256'][key] = value
                elif key in artifact['provenance']['packages']:
                    artifact['provenance']['packages'][key] = value
                else:
                    artifact['provenance'][key] = value
                self.store_artifact(conn,artifact)
                self.assertEqual(collect_evidence(conn,'2026-02-01T00:00:00Z','EPL','dixon-coles-v5+nlp',max(original['expected']['percentages']))['count'],0)

    def test_evidence_rejects_invalid_times_horizon_temperature_and_features(self):
        from copy import deepcopy
        from model.confidence import collect_evidence
        conn, original = self.evidence_fixture()
        def set_path(obj, path, value):
            for key in path[:-1]:
                obj = obj[key]
            obj[path[-1]] = value
        mutations = [
            (('provenance','as_of'), '2026-01-14T20:01:00Z'),
            (('provenance','created_at'), '2026-01-14T17:58:00Z'),
            (('numeric','confidence_policy','cohort'), 'H1'),
            (('numeric','temperature'), .99),
            (('features','home_form_rows',0,'match_date'), '2026-01-15T00:00:00Z'),
            (('features','lineups',0,'updated_at'), '2026-01-10T00:00:00Z'),
            (('qualitative','used_llm'), True),
        ]
        for path, value in mutations:
            with self.subTest(path=path):
                artifact = deepcopy(original)
                set_path(artifact, path, value)
                self.store_artifact(conn, artifact)
                self.assertEqual(collect_evidence(conn,'2026-02-01T00:00:00Z','EPL','dixon-coles-v5+nlp',max(original['expected']['percentages']))['count'],0)
        self.store_artifact(conn, original)
        self.assertEqual(collect_evidence(conn,'2026-12-01T00:00:00Z','EPL','dixon-coles-v5+nlp',max(original['expected']['percentages']))['count'],0)


if __name__ == '__main__':
    unittest.main()
