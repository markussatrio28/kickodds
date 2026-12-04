"""Immutable local input artifacts. No config, environment, DB path or network access."""
from __future__ import annotations

import hashlib
import json
import platform
from pathlib import Path

from model.numeric import predict_snapshot


def provenance():
    root = Path(__file__).resolve().parent
    from importlib.metadata import version
    return {'python': platform.python_version(), 'packages': {name: version(name) for name in ('numpy', 'scipy', 'pydantic')}, 'predict_sha256': hashlib.sha256((root.parent / 'predict.py').read_bytes()).hexdigest(), 'code_sha256': {
        name: hashlib.sha256((root / name).read_bytes()).hexdigest()
        for name in ('numeric.py', 'dixon_coles.py', 'elo.py', 'research.py', 'conclusion.py', 'confidence.py')
    }}


def init_archive_schema(conn):
    # execute, not executescript: never commit caller's prediction transaction.
    conn.execute("""CREATE TABLE IF NOT EXISTS prediction_inputs (
        prediction_id INTEGER PRIMARY KEY REFERENCES predictions(id),
        schema_version INTEGER NOT NULL, artifact TEXT NOT NULL, sha256 TEXT NOT NULL
    )""")
    for action in ('UPDATE', 'DELETE'):
        conn.execute(f"""CREATE TRIGGER IF NOT EXISTS prediction_inputs_no_{action.lower()}
            BEFORE {action} ON prediction_inputs BEGIN
            SELECT RAISE(ABORT, 'prediction inputs immutable'); END""")
    conn.execute("""CREATE TRIGGER IF NOT EXISTS prediction_inputs_no_replace
        BEFORE INSERT ON prediction_inputs
        WHEN EXISTS (SELECT 1 FROM prediction_inputs WHERE prediction_id=NEW.prediction_id)
        BEGIN SELECT RAISE(ABORT, 'prediction inputs immutable'); END""")


def archive_prediction(conn, prediction_id, artifact):
    init_archive_schema(conn)
    text = json.dumps(artifact, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False)
    conn.execute('INSERT INTO prediction_inputs VALUES (?,?,?,?)',
                 (prediction_id, artifact['schema_version'], text, hashlib.sha256(text.encode()).hexdigest()))


def load_artifact(conn, prediction_id):
    if not conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='prediction_inputs'").fetchone():
        return None
    row = conn.execute('SELECT artifact,sha256 FROM prediction_inputs WHERE prediction_id=?', (prediction_id,)).fetchone()
    if row is None:
        return None
    if hashlib.sha256(row[0].encode()).hexdigest() != row[1]:
        raise ValueError('archive checksum mismatch')
    return json.loads(row[0])


def replay_artifact(artifact):
    if not isinstance(artifact, dict):
        return {'verified': False, 'reason': 'invalid archive inputs'}
    if artifact.get('schema_version') != 1:
        return {'verified': False, 'reason': 'unsupported archive version'}
    try:
        output = predict_snapshot(artifact['numeric'], artifact['conclusion'])
        return {'verified': output == artifact['expected'], 'output': output}
    except (ValueError, KeyError, TypeError, IndexError, OverflowError):
        return {'verified': False, 'reason': 'invalid archive inputs'}


def matches_prediction(output, prediction):
    """Compare replay output using production's persisted lambda precision."""
    if prediction is None:
        return False
    try:
        return (output['percentages'] == [prediction['p_home'], prediction['p_draw'], prediction['p_away']]
                and output['top_scores'] == json.loads(prediction['top_scores'])
                and output['conclusion'] == prediction['conclusion']
                and output['confidence'] == prediction['confidence']
                and output['knockout'] == [prediction['ko_prob_home'], prediction['ko_prob_away']]
                and all(round(output[key], 3) == prediction[key] for key in ('lambda_home', 'lambda_away')))
    except (ValueError, KeyError, TypeError, IndexError, OverflowError):
        return False


def validate_snapshots(conn, split_utc):
    """Chronological frozen-model audit; temperature selection never sees holdout labels."""
    from copy import deepcopy
    import re
    from datetime import datetime, timezone
    from model.dixon_coles import compute_brier, compute_log_loss, dominant_1x2

    def instant(value):
        dt = datetime.fromisoformat(value.replace('Z', '+00:00'))
        if dt.tzinfo is None:
            raise ValueError('timestamp must include UTC offset')
        return dt.astimezone(timezone.utc)

    split = instant(split_utc)
    coverage = dict(finished_matches=0, no_history=0, legacy_nonreplayable=0,
                    invalid_archive=0, replay_mismatch=0, replayable=0)
    training, holdout = [], []
    matches = [dict(r) for r in conn.execute("SELECT * FROM matches WHERE status='FINISHED' AND home_score IS NOT NULL AND away_score IS NOT NULL")]
    matches.sort(key=lambda m: (instant(m['kickoff_utc']), m['id']))
    for match in matches:
        coverage['finished_matches'] += 1
        kickoff = instant(match['kickoff_utc'])
        marker = json.loads(match.get('ext_ids') or '{}').get('prediction_valid_after')
        candidates = [dict(r) for r in conn.execute('SELECT * FROM predictions WHERE match_id=?', (match['id'],))
                      if instant(r['created_at']) < kickoff and (not marker or instant(r['created_at']) >= instant(marker))
                      and not re.search(r'backfill|live|invalidated-fixture', r['model_source'], re.IGNORECASE)]
        if not candidates:
            coverage['no_history'] += 1
            continue
        prediction = max(candidates, key=lambda p: (instant(p['created_at']), p['id']))
        try:
            artifact = load_artifact(conn, prediction['id'])
            if artifact is None:
                coverage['legacy_nonreplayable'] += 1
                continue
            replay = replay_artifact(artifact)
            if not replay['verified']:
                coverage['replay_mismatch'] += 1
                continue
            if not matches_prediction(replay['output'], prediction):
                coverage['replay_mismatch'] += 1
                continue
            frozen = artifact['features']['match']
            if any(frozen[key] != match[key] for key in ('id', 'home_id', 'away_id', 'kickoff_utc', 'competition_code')):
                coverage['invalid_archive'] += 1
                continue
        except (ValueError, KeyError, TypeError, OverflowError):
            coverage['invalid_archive'] += 1
            continue
        coverage['replayable'] += 1
        hg, ag = match['home_score'], match['away_score']
        actual = 'H' if hg > ag else ('D' if hg == ag else 'A')
        record = (match['id'], artifact, actual, f'{hg}-{ag}')
        # Late-recorded results cannot be used to fit at split time.
        if kickoff < split and instant(match['updated_at']) < split:
            training.append(record)
        elif kickoff >= split:
            holdout.append(record)
        else:
            coverage.setdefault('late_training_result', 0)
            coverage['late_training_result'] += 1

    def metrics(records, temperature=None):
        import math
        rows = []
        tiers = {name: [] for name in ('Tinggi', 'Sedang', 'Rendah')}
        for _, artifact, actual, score in records:
            inputs = deepcopy(artifact['numeric'])
            if temperature is not None:
                inputs['temperature'] = temperature
            out = predict_snapshot(inputs, artifact['conclusion'])
            probs = out['probabilities']
            selected = dominant_1x2(*out['percentages'])
            tiers[out['confidence']].append((probs['HDA'.index(selected)], selected == actual))
            rows.append((compute_log_loss(*probs, actual), compute_brier(*probs, actual),
                         selected == actual, out['top_scores'][0]['score'] == score))
        tier_report = {}
        for name, values in tiers.items():
            n = len(values)
            correct = sum(v[1] for v in values)
            rate = correct/n if n else None
            interval = None
            if n:
                z = 1.96
                center = (rate + z*z/(2*n))/(1+z*z/n)
                half = z*math.sqrt(rate*(1-rate)/n+z*z/(4*n*n))/(1+z*z/n)
                interval = [max(0.,center-half), min(1.,center+half)]
            tier_report[name] = dict(count=n, correct=correct, incorrect=n-correct,
                                     coverage=n/len(rows) if rows else 0., accuracy=rate,
                                     mean_probability=sum(v[0] for v in values)/n if n else None,
                                     wilson_95=interval, reliability_established=False)
        return dict(count=len(rows), confidence_tiers=tier_report, log_loss=sum(r[0] for r in rows) / len(rows) if rows else None,
                    brier=sum(r[1] for r in rows) / len(rows) if rows else None,
                    accuracy_1x2=sum(r[2] for r in rows) / len(rows) if rows else None,
                    accuracy_score=sum(r[3] for r in rows) / len(rows) if rows else None)

    temperature = min((n / 100 for n in range(70, 151)), key=lambda t: (metrics(training, t)['log_loss'], abs(t - 1.0))) if training else None
    return {
        'scope': 'archived prospective inputs only; no historical full-feature reconstruction',
        'split_utc': split.isoformat(), 'coverage': coverage,
        'temperature_fit': {'status': 'fit_training_only' if training else 'no_training_history',
                            'temperature': temperature, 'grid': [0.7, 1.5, 0.01],
                            'match_ids': [r[0] for r in training]},
        'training': {'count': len(training), 'archived': metrics(training), 'fitted': metrics(training, temperature)},
        'holdout': {'count': len(holdout), 'archived': metrics(holdout),
                    'fitted': metrics(holdout, temperature) if temperature is not None else None},
    }
