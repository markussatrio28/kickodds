"""Shared numeric core. Inputs are explicit as-of strengths/form, not current DB state."""
from __future__ import annotations

import math
from typing import Any
from model.dixon_coles import DEFAULT_CALIBRATION_TEMP, matrix_to_1x2, score_matrix
from model.elo import elo_to_lambda_shift

MODEL_SOURCE = 'dixon-coles-v5'


def base_lambdas(eh, ea, hp, ap, intercept, home_adv, home_form, away_form):
    elo_hm, elo_am = elo_to_lambda_shift(eh, ea)
    ah, dh = hp
    aa, da = ap
    lam = .64 * math.exp(intercept + home_adv + ah - da) + .36 * (1.42 * elo_hm)
    mu = .64 * math.exp(intercept + aa - dh) + .36 * (1.12 * elo_am)
    for form, is_home in ((home_form, True), (away_form, False)):
        if form['count'] < 3 or form.get('weighted_gf') is None:
            continue
        attack = 1 + .035 * max(-1.2, min(1.2, form['pae'])) + .055 * max(-.9, min(1.3, (form['weighted_gf'] - (1.38 if is_home else 1.18)) / 1.4))
        defense = 1 + .035 * max(-.8, min(1.1, (form['weighted_ga'] - (1.25 if is_home else 1.30)) / 1.4))
        if is_home:
            lam *= attack
            mu *= defense
        else:
            mu *= attack
            lam *= defense
    return lam, mu


def finish_prediction(lam, mu, rho, temperature=DEFAULT_CALIBRATION_TEMP):
    lam = 2.8 + .45 * (lam - 2.8) if lam > 2.8 else lam
    mu = 2.8 + .45 * (mu - 2.8) if mu > 2.8 else mu
    eff_rho = rho - .02 * math.exp(-(((lam - mu) / .35) ** 2))
    mat = score_matrix(lam, mu, rho=eff_rho)
    return lam, mu, mat, matrix_to_1x2(mat, temperature=temperature)


def predict_snapshot(inputs: dict[str, Any], conclusion_context: dict[str, Any]) -> dict[str, Any]:
    """Run exact production numeric inputs, including ordered feature multipliers."""
    from model.conclusion import build_consistent_conclusion_id
    from model.dixon_coles import confidence_label, extract_top_scores, round_1x2_to_100, simulate_knockout_progression

    import json
    try:
        json.dumps(inputs, allow_nan=False)
    except ValueError as exc:
        raise ValueError('numeric inputs must be finite') from exc
    lam, mu = base_lambdas(**inputs['base'])
    for multiplier in inputs['multipliers'][0]:
        lam *= multiplier
    for multiplier in inputs['multipliers'][1]:
        mu *= multiplier
    lam, mu, mat, probabilities = finish_prediction(lam, mu, inputs['rho'], inputs['temperature'])
    percentages = round_1x2_to_100(*probabilities)
    scores = extract_top_scores(mat, *percentages, top_k=6)
    policy = inputs.get('confidence_policy')
    if policy is None:
        confidence = confidence_label(*percentages)  # Legacy immutable archives retain their exact output.
    else:
        from model.confidence import confidence_label as evidence_confidence
        if policy['version'] != 1:
            raise ValueError('unsupported confidence policy')
        confidence = evidence_confidence(list(percentages), data_ready=policy['data_ready'], evidence=policy['evidence'])
    aggregate = inputs.get('aggregate')
    knockout = list(simulate_knockout_progression(mat, aggregate[0], aggregate[1], lam, mu)) if aggregate is not None else [None, None]
    conclusion = build_consistent_conclusion_id(
        **conclusion_context, p_home=percentages[0], p_draw=percentages[1], p_away=percentages[2],
        primary_score=scores[0]['score'], confidence=confidence,
    )
    return dict(lambda_home=lam, lambda_away=mu, probabilities=list(probabilities),
                percentages=list(percentages), top_scores=scores, confidence=confidence,
                knockout=knockout, conclusion=conclusion)
