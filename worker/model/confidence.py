"""Evidence-based confidence for new snapshots; legacy replay keeps its old policy."""
import math


def confidence_label(percentages, *, data_ready=False, evidence=None):
    if len(percentages) != 3 or any(type(p) is not int or p < 0 or p > 100 for p in percentages) or sum(percentages) != 100:
        raise ValueError('probabilities must be three percentages summing to 100')
    if data_ready is True and max(percentages) >= 70 and evidence:
        n, wins, mean = evidence['count'], evidence['wins'], evidence['mean_probability']
        if type(n) is not int or type(wins) is not int or not 0 <= wins <= n or not math.isfinite(mean) or not 0 <= mean <= 1:
            raise ValueError('invalid confidence evidence')
        if n >= 100:
            rate = wins / n
            z = 1.96
            lower = (rate + z*z/(2*n) - z*math.sqrt(rate*(1-rate)/n + z*z/(4*n*n))) / (1 + z*z/n)
            if lower >= .70 and abs(rate - mean) <= .05:
                return 'Tinggi'
    return 'Sedang' if max(percentages) >= 45 else 'Rendah'


def _instant(value):
    from datetime import datetime
    import re
    norm = re.sub(r"\.(\d{1,5})(?=[+-]\d{2}:\d{2}|Z|$)", lambda m: "." + m.group(1).ljust(6, "0"), value.strip())
    dt = datetime.fromisoformat(norm.replace('Z', '+00:00'))
    if dt.tzinfo is None:
        raise ValueError('timezone required')
    return dt


def data_ready(lineups, teams, as_of, form_counts, fitted):
    import json
    complete = set()
    try:
        if (not isinstance(teams, (list, tuple)) or len(teams) != 2 or len(set(teams)) != 2
                or not all(isinstance(t, str) and t for t in teams)
                or not isinstance(form_counts, (list, tuple)) or len(form_counts) != 2
                or not all(type(n) is int and n >= 5 for n in form_counts)
                or not isinstance(fitted, (list, tuple)) or len(fitted) != 2
                or not all(v is True for v in fitted)):
            return False
        cutoff = _instant(as_of)
        for row in lineups:
            if type(row['is_official']) in (bool, int) and row['is_official'] == 1 and 0 <= (cutoff - _instant(row['updated_at'])).total_seconds() <= 21600:
                starters = [p['name'] for p in json.loads(row['players'])
                            if p.get('starter') is True and isinstance(p.get('name'), str) and p['name'].strip()]
                if len(starters) == len(set(starters)) == 11:
                    complete.add(row['team_id'])
        return set(teams) <= complete
    except (ValueError, TypeError, KeyError, AttributeError):
        return False


def collect_evidence(conn, as_of, competition, model_source, probability, *, cohort='LINEUP', temperature=1.12):
    """Recent verified snapshots with matching code, readiness and forecast cohort."""
    import json
    from model.replay_archive import load_artifact, matches_prediction, replay_artifact, provenance
    from model.numeric import MODEL_SOURCE
    current = provenance()
    cutoff = _instant(as_of)
    band = min(9, probability // 10)
    empty = dict(count=0, wins=0, mean_probability=0.0)
    # ponytail: LLM configuration equivalence is unproven; only deterministic NLP can certify evidence.
    if model_source != MODEL_SOURCE + '+nlp' or cohort != 'LINEUP':
        return empty
    if not conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='prediction_inputs'").fetchone():
        return empty
    rows = conn.execute("""
        SELECT m.* FROM matches m WHERE m.status='FINISHED'
        AND m.home_score IS NOT NULL AND m.away_score IS NOT NULL
        AND m.competition_code=? AND julianday(m.updated_at)<julianday(?)
        AND julianday(m.kickoff_utc)<julianday(?)
        """, (competition, as_of, as_of)).fetchall()
    probabilities, wins = [], 0
    for match in rows:
        prediction = conn.execute("""
            SELECT * FROM predictions WHERE match_id=? AND model_source=?
            AND julianday(created_at)<julianday(?)
            AND julianday(created_at)>=julianday(?)
            ORDER BY julianday(created_at) DESC,id DESC LIMIT 1
            """, (match['id'], model_source, match['kickoff_utc'],
                  json.loads(match['ext_ids'] or '{}').get('prediction_valid_after', '0001-01-01'))).fetchone()
        if prediction is None or min(9, max(prediction[k] for k in ('p_home','p_draw','p_away')) // 10) != band:
            continue
        try:
            artifact = load_artifact(conn, prediction['id'])
            if not artifact or any(artifact.get('provenance', {}).get(k) != v for k, v in current.items()):
                continue
            policy = artifact['numeric'].get('confidence_policy', {})
            if (policy.get('version') != 1 or policy.get('data_ready') is not True
                    or policy.get('cohort') != cohort or prediction['version'] != cohort
                    or artifact['numeric']['temperature'] != temperature
                    or artifact['qualitative']['used_llm'] is not False):
                continue
            recorded = artifact['provenance']
            input_time, published = _instant(recorded['as_of']), _instant(prediction['created_at'])
            kickoff, result_time = _instant(match['kickoff_utc']), _instant(match['updated_at'])
            if (not input_time <= published < kickoff < result_time < cutoff
                    or _instant(recorded['created_at']) != published
                    or (cutoff - kickoff).total_seconds() > 180 * 86400):
                continue
            features, base = artifact['features'], artifact['numeric']['base']
            frozen = features['match']
            counts = [base['home_form']['count'], base['away_form']['count']]
            keys, sources = policy['fitted_teams'], artifact['provenance']['dc_sources']
            if len(keys) != 2 or len(sources) != 2:
                continue
            fitted = [all(key in artifact['fitted_state']['dc_by_comp'][source][part]
                          for part in ('attack', 'defense')) for key, source in zip(keys, sources)]
            if not data_ready(features['lineups'], [frozen['home_id'], frozen['away_id']],
                              artifact['provenance']['as_of'], counts, fitted):
                continue
            if any(len(features[side + '_form_rows']) != counts[i]
                   or any(row['team_id'] != frozen[side + '_id'] or _instant(row['match_date']) >= input_time
                          for row in features[side + '_form_rows'])
                   for i, side in enumerate(('home', 'away'))):
                continue
            frozen = artifact['features']['match']
            if any(frozen[k] != match[k] for k in ('id','home_id','away_id','competition_code','kickoff_utc')):
                continue
            replay = replay_artifact(artifact)
            if not replay['verified'] or not matches_prediction(replay['output'], prediction):
                continue
            p = replay['output']['probabilities']
            pick = max(range(3), key=lambda i: p[i])
            actual = 0 if match['home_score'] > match['away_score'] else 1 if match['home_score'] == match['away_score'] else 2
            wins += pick == actual
            probabilities.append(max(p))
        except (ValueError, KeyError, TypeError, IndexError, OverflowError, AttributeError):
            continue
    return dict(count=len(probabilities), wins=wins,
                mean_probability=sum(probabilities)/len(probabilities) if probabilities else 0.0)
