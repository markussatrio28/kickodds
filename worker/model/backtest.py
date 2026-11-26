"""3-season walk-forward backtest across 5 top European leagues (PRD §9.3, §15)."""

from __future__ import annotations

import json
import math
from typing import Any

import numpy as np

from config import utc_now
from db import get_conn, init_db, log_pipeline_run
from model.dixon_coles import (
    DEFAULT_HOME_ADV,
    DEFAULT_RHO,
    compute_brier,
    compute_log_loss,
    extract_top_scores,
    fit_dixon_coles_league,
    matrix_to_1x2,
    round_1x2_to_100,
    score_matrix,
)
from model.elo import EloEngine, elo_to_lambda_shift
from sources.openfootball import load_historical_matches


def _predict_historical_match(
    home_key: str,
    away_key: str,
    comp: str,
    dc_params,
    elo_engine: EloEngine,
    recent_form: dict[str, list[float]],
) -> tuple[float, float, float, str]:
    eh = elo_engine.get(home_key, comp)
    ea = elo_engine.get(away_key, comp)
    elo_hm, elo_am = elo_to_lambda_shift(eh, ea)

    if dc_params and home_key in dc_params.attack and away_key in dc_params.attack:
        lam_dc = math.exp(dc_params.intercept + dc_params.home_adv + dc_params.attack[home_key] - dc_params.defense[away_key])
        mu_dc = math.exp(dc_params.intercept + dc_params.attack[away_key] - dc_params.defense[home_key])
        rho = dc_params.rho
        # Blend 65% Dixon-Coles + 35% Elo-adjusted baseline
        lam = 0.65 * lam_dc + 0.35 * (1.42 * elo_hm)
        mu = 0.65 * mu_dc + 0.35 * (1.12 * elo_am)
    else:
        lam = 1.42 * elo_hm
        mu = 1.12 * elo_am
        rho = DEFAULT_RHO

    # Small recent 5-match form boost (±6% max)
    fh = recent_form.get(home_key, [])[-5:]
    fa = recent_form.get(away_key, [])[-5:]
    if fh:
        form_h = (sum(fh) / len(fh) - 1.35) / 1.65  # roughly [-0.8, +1.0]
        lam *= 1.0 + 0.05 * max(-1.0, min(1.0, form_h))
    if fa:
        form_a = (sum(fa) / len(fa) - 1.35) / 1.65
        mu *= 1.0 + 0.05 * max(-1.0, min(1.0, form_a))

    mat = score_matrix(lam, mu, rho=rho)
    ph, pd, pa = matrix_to_1x2(mat)
    ih, id_, ia = round_1x2_to_100(ph, pd, pa)
    top_scores = extract_top_scores(mat, ih, id_, ia, top_k=1)
    return ph, pd, pa, top_scores[0]["score"]


def _calibration_buckets(records: list[tuple[float, int]]) -> list[dict[str, Any]]:
    """Group (predicted_prob, actual_hit) into calibration bins for Rekam Jejak UI."""
    bins = [(0.1, 0.25), (0.25, 0.35), (0.35, 0.45), (0.45, 0.55), (0.55, 0.65), (0.65, 0.80), (0.80, 1.01)]
    out = []
    for lo, hi in bins:
        pts = [r for r in records if lo <= r[0] < hi]
        if len(pts) < 10:
            continue
        avg_pred = sum(p for p, _ in pts) / len(pts)
        avg_act = sum(a for _, a in pts) / len(pts)
        out.append(
            {
                "bucket": f"{int(lo * 100)}–{min(100, int(hi * 100))}%",
                "count": len(pts),
                "predicted_pct": round(avg_pred * 100.0, 1),
                "actual_pct": round(avg_act * 100.0, 1),
            }
        )
    return out


def run_backtest(save_to_db: bool = True) -> dict[str, Any]:
    """Run strict walk-forward backtest on 3 seasons (no future leakage)."""
    matches = load_historical_matches()
    if not matches:
        raise RuntimeError("No historical matches available for backtesting.")

    by_comp: dict[str, list[dict[str, Any]]] = {}
    for m in matches:
        by_comp.setdefault(m["competition_code"], []).append(m)

    elo = EloEngine()
    summary_rows: list[dict[str, Any]] = []
    all_briers: list[float] = []
    all_losses: list[float] = []
    all_1x2: list[int] = []
    all_exact: list[int] = []
    all_cal: list[tuple[float, int]] = []

    for comp, comp_matches in sorted(by_comp.items()):
        comp_matches.sort(key=lambda x: x["date"])
        seasons = sorted({m["season"] for m in comp_matches})
        past_matches: list[dict[str, Any]] = []
        recent_form: dict[str, list[float]] = {}
        dc_params = None
        last_fit_count = 0

        for season in seasons:
            season_matches = [m for m in comp_matches if m["season"] == season]
            s_brier, s_ll, s_1x2, s_exact = [], [], [], []
            s_cal: list[tuple[float, int]] = []

            if past_matches:
                elo.regress_between_seasons(comp, factor=0.15)

            for m in season_matches:
                # Re-fit Dixon-Coles periodically every ~60 matches (strictly on past matches only!)
                if len(past_matches) >= 50 and (dc_params is None or len(past_matches) - last_fit_count >= 60):
                    dc_params = fit_dixon_coles_league(past_matches[-760:], ref_date=m["date"])
                    last_fit_count = len(past_matches)

                # Evaluate only after initial warmup of 30 matches in league
                if len(past_matches) >= 30:
                    ph, pd, pa, pred_score = _predict_historical_match(
                        m["home_key"], m["away_key"], comp, dc_params, elo, recent_form
                    )
                    hg, ag = m["home_goals"], m["away_goals"]
                    actual = "H" if hg > ag else ("D" if hg == ag else "A")
                    pred = "H" if (ph >= pd and ph >= pa) else ("A" if (pa >= ph and pa >= pd) else "D")
                    act_score = f"{hg}-{ag}"

                    b = compute_brier(ph, pd, pa, actual)
                    ll = compute_log_loss(ph, pd, pa, actual)
                    c1 = 1 if pred == actual else 0
                    cs = 1 if pred_score == act_score else 0

                    s_brier.append(b)
                    s_ll.append(ll)
                    s_1x2.append(c1)
                    s_exact.append(cs)
                    for prob_o, code_o in ((ph, "H"), (pd, "D"), (pa, "A")):
                        s_cal.append((prob_o, 1 if actual == code_o else 0))

                # Update state AFTER predicting (zero leakage)
                hg, ag = m["home_goals"], m["away_goals"]
                elo.update(m["home_key"], m["away_key"], hg, ag, comp)
                hp = 3.0 if hg > ag else (1.0 if hg == ag else 0.0)
                ap = 3.0 if ag > hg else (1.0 if hg == ag else 0.0)
                recent_form.setdefault(m["home_key"], []).append(hp)
                recent_form.setdefault(m["away_key"], []).append(ap)
                past_matches.append(m)

            if s_brier:
                row = {
                    "competition_code": comp,
                    "season": season,
                    "total_matches": len(s_brier),
                    "accuracy_1x2": round(float(np.mean(s_1x2)) * 100.0, 2),
                    "accuracy_score": round(float(np.mean(s_exact)) * 100.0, 2),
                    "brier_score": round(float(np.mean(s_brier)), 4),
                    "log_loss": round(float(np.mean(s_ll)), 4),
                    "calibration": _calibration_buckets(s_cal),
                }
                summary_rows.append(row)
                all_briers.extend(s_brier)
                all_losses.extend(s_ll)
                all_1x2.extend(s_1x2)
                all_exact.extend(s_exact)
                all_cal.extend(s_cal)

    overall = {
        "competition_code": "ALL",
        "season": "2023-2026",
        "total_matches": len(all_briers),
        "accuracy_1x2": round(float(np.mean(all_1x2)) * 100.0, 2),
        "accuracy_score": round(float(np.mean(all_exact)) * 100.0, 2),
        "brier_score": round(float(np.mean(all_briers)), 4),
        "log_loss": round(float(np.mean(all_losses)), 4),
        "calibration": _calibration_buckets(all_cal),
    }
    summary_rows.append(overall)

    if save_to_db:
        init_db()
        now = utc_now().isoformat()
        with get_conn() as conn:
            for r in summary_rows:
                conn.execute(
                    """
                    INSERT INTO backtest_results
                      (competition_code, season, total_matches, accuracy_1x2, accuracy_score, brier_score, log_loss, calibration, computed_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(competition_code, season) DO UPDATE SET
                      total_matches=excluded.total_matches,
                      accuracy_1x2=excluded.accuracy_1x2,
                      accuracy_score=excluded.accuracy_score,
                      brier_score=excluded.brier_score,
                      log_loss=excluded.log_loss,
                      calibration=excluded.calibration,
                      computed_at=excluded.computed_at
                    """,
                    (
                        r["competition_code"], r["season"], r["total_matches"],
                        r["accuracy_1x2"], r["accuracy_score"], r["brier_score"],
                        r["log_loss"], json.dumps(r["calibration"]), now,
                    ),
                )
            log_pipeline_run(
                conn,
                "backtest",
                "OK",
                f"n={overall['total_matches']}, acc1x2={overall['accuracy_1x2']}%, score={overall['accuracy_score']}%, brier={overall['brier_score']}",
            )

    print(
        f"[backtest] ALL (n={overall['total_matches']}): "
        f"1X2={overall['accuracy_1x2']}%, Exact={overall['accuracy_score']}%, "
        f"Brier={overall['brier_score']}, LogLoss={overall['log_loss']}"
    )
    return overall


if __name__ == "__main__":
    run_backtest(save_to_db=True)
