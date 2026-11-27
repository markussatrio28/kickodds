"""3-season walk-forward backtest with Home/Away split, goal productivity, temperature calibration, and confidence-tier accuracy."""

from __future__ import annotations

import json
import math
from typing import Any

import numpy as np

from config import utc_now
from db import get_conn, init_db, log_pipeline_run
from model.dixon_coles import (
    DEFAULT_CALIBRATION_TEMP,
    DEFAULT_RHO,
    compute_brier,
    compute_log_loss,
    confidence_label,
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
    recent_form: dict[str, list[tuple[float, int, int, bool]]],  # (pts, gf, ga, is_home)
    temperature: float = DEFAULT_CALIBRATION_TEMP,
) -> tuple[float, float, float, str, str]:
    eh = elo_engine.get(home_key, comp)
    ea = elo_engine.get(away_key, comp)
    elo_hm, elo_am = elo_to_lambda_shift(eh, ea)

    # Resolve Home/Away split Dixon-Coles params INDEPENDENTLY per team (fixes Bug #1!)
    hp = dc_params.team_home_params(home_key) if dc_params else None
    ap = dc_params.team_away_params(away_key) if dc_params else None
    h_adv = dc_params.home_adv if dc_params else 0.25
    mu0 = dc_params.intercept if dc_params else 0.14
    rho = dc_params.rho if dc_params else DEFAULT_RHO

    if hp is not None or ap is not None:
        ah, dh = hp if hp is not None else (-0.12, -0.10)  # Promoted / unseen team slight underdog prior
        aa, da = ap if ap is not None else (-0.12, -0.10)
        lam_dc = math.exp(mu0 + h_adv + ah - da)
        mu_dc = math.exp(mu0 + aa - dh)
        lam = 0.65 * lam_dc + 0.35 * (1.42 * elo_hm)
        mu = 0.65 * mu_dc + 0.35 * (1.12 * elo_am)
    else:
        lam = 1.42 * elo_hm
        mu = 1.12 * elo_am

    # Recent 5-match form + goal productivity (gf_avg / ga_avg) + venue-matched weighting (fixes Bug #2!)
    fh = recent_form.get(home_key, [])[-5:]
    fa = recent_form.get(away_key, [])[-5:]
    if fh:
        w_h = [1.3 if is_h else 0.85 for _, _, _, is_h in fh]
        sw_h = sum(w_h)
        pts_h = sum(w * p for w, (p, _, _, _) in zip(w_h, fh)) / sw_h
        gf_h = sum(w * g for w, (_, g, _, _) in zip(w_h, fh)) / sw_h
        ga_h = sum(w * g for w, (_, _, g, _) in zip(w_h, fh)) / sw_h
        lam *= 1.0 + 0.045 * max(-1.0, min(1.0, (pts_h - 1.35) / 1.65))
        lam *= 1.0 + 0.08 * max(-1.0, min(1.4, (gf_h - 1.40) / 1.5))
        mu *= 1.0 + 0.05 * max(-1.0, min(1.2, (ga_h - 1.25) / 1.5))

    if fa:
        w_a = [1.3 if not is_h else 0.85 for _, _, _, is_h in fa]
        sw_a = sum(w_a)
        pts_a = sum(w * p for w, (p, _, _, _) in zip(w_a, fa)) / sw_a
        gf_a = sum(w * g for w, (_, g, _, _) in zip(w_a, fa)) / sw_a
        ga_a = sum(w * g for w, (_, _, g, _) in zip(w_a, fa)) / sw_a
        mu *= 1.0 + 0.045 * max(-1.0, min(1.0, (pts_a - 1.35) / 1.65))
        mu *= 1.0 + 0.08 * max(-1.0, min(1.4, (gf_a - 1.20) / 1.5))
        lam *= 1.0 + 0.05 * max(-1.0, min(1.2, (ga_a - 1.30) / 1.5))

    mat = score_matrix(lam, mu, rho=rho)
    ph, pd, pa = matrix_to_1x2(mat, temperature=temperature)
    ih, id_, ia = round_1x2_to_100(ph, pd, pa)
    top_scores = extract_top_scores(mat, ih, id_, ia, top_k=1)
    conf = confidence_label(ih, id_, ia)
    return ph, pd, pa, top_scores[0]["score"], conf


def _calibration_buckets(records: list[tuple[float, int]]) -> list[dict[str, Any]]:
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


def run_backtest(save_to_db: bool = True, temperature: float = DEFAULT_CALIBRATION_TEMP) -> dict[str, Any]:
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
    tier_stats: dict[str, dict[str, list[float]]] = {
        "Tinggi": {"c1": [], "cs": [], "b": [], "ll": []},
        "Sedang": {"c1": [], "cs": [], "b": [], "ll": []},
        "Rendah": {"c1": [], "cs": [], "b": [], "ll": []},
    }

    for comp, comp_matches in sorted(by_comp.items()):
        comp_matches.sort(key=lambda x: x["date"])
        seasons = sorted({m["season"] for m in comp_matches})
        past_matches: list[dict[str, Any]] = []
        recent_form: dict[str, list[tuple[float, int, int, bool]]] = {}
        dc_params = None
        last_fit_count = 0

        for season in seasons:
            season_matches = [m for m in comp_matches if m["season"] == season]
            s_brier, s_ll, s_1x2, s_exact = [], [], [], []
            s_cal: list[tuple[float, int]] = []

            if past_matches:
                elo.regress_between_seasons(comp, factor=0.15)

            for m in season_matches:
                if len(past_matches) >= 50 and (dc_params is None or len(past_matches) - last_fit_count >= 50):
                    dc_params = fit_dixon_coles_league(past_matches[-760:], ref_date=m["date"])
                    last_fit_count = len(past_matches)

                if len(past_matches) >= 30:
                    ph, pd, pa, pred_score, conf = _predict_historical_match(
                        m["home_key"], m["away_key"], comp, dc_params, elo, recent_form, temperature=temperature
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
                    tier_stats[conf]["c1"].append(c1)
                    tier_stats[conf]["cs"].append(cs)
                    tier_stats[conf]["b"].append(b)
                    tier_stats[conf]["ll"].append(ll)
                    for prob_o, code_o in ((ph, "H"), (pd, "D"), (pa, "A")):
                        s_cal.append((prob_o, 1 if actual == code_o else 0))

                hg, ag = m["home_goals"], m["away_goals"]
                elo.update(m["home_key"], m["away_key"], hg, ag, comp)
                hp = 3.0 if hg > ag else (1.0 if hg == ag else 0.0)
                ap = 3.0 if ag > hg else (1.0 if hg == ag else 0.0)
                recent_form.setdefault(m["home_key"], []).append((hp, hg, ag, True))
                recent_form.setdefault(m["away_key"], []).append((ap, ag, hg, False))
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

    # Zero-migration storage of confidence-tier accuracy breakdown (competition_code='CONF')
    for tier_name in ("Tinggi", "Sedang", "Rendah"):
        ts = tier_stats[tier_name]
        if ts["b"]:
            summary_rows.append(
                {
                    "competition_code": "CONF",
                    "season": tier_name,
                    "total_matches": len(ts["b"]),
                    "accuracy_1x2": round(float(np.mean(ts["c1"])) * 100.0, 2),
                    "accuracy_score": round(float(np.mean(ts["cs"])) * 100.0, 2),
                    "brier_score": round(float(np.mean(ts["b"])), 4),
                    "log_loss": round(float(np.mean(ts["ll"])), 4),
                    "calibration": [],
                }
            )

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
    for tier_name in ("Tinggi", "Sedang", "Rendah"):
        ts = tier_stats[tier_name]
        if ts["b"]:
            print(
                f"  Tier {tier_name:6s} (n={len(ts['b']):4d}): "
                f"1X2={np.mean(ts['c1'])*100:.2f}%, Exact={np.mean(ts['cs'])*100:.2f}%, Brier={np.mean(ts['b']):.4f}"
            )
    for b in overall["calibration"]:
        print(f"  Cal {b['bucket']:8s}: pred={b['predicted_pct']:4.1f}% vs actual={b['actual_pct']:4.1f}% (n={b['count']})")
    return overall


if __name__ == "__main__":
    run_backtest(save_to_db=True)
