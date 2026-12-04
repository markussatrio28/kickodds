"""Evaluate finished matches against their latest pre-kickoff predictions (PRD F-13, F-14)."""

from __future__ import annotations

import json

from config import utc_now
from db import get_conn, init_db, log_pipeline_run
from model.dixon_coles import compute_brier, compute_log_loss, dominant_1x2


def run() -> dict[str, int]:
    init_db()
    evaluated = 0
    now_iso = utc_now().isoformat()

    with get_conn() as conn:
        # Raw prediction archives stay intact; invalid derived metrics do not.
        conn.execute("""
            DELETE FROM evaluations WHERE NOT EXISTS (
                SELECT 1 FROM matches m JOIN predictions p ON p.id = evaluations.prediction_id
                WHERE m.id = evaluations.match_id AND p.match_id = m.id
                  AND m.status = 'FINISHED' AND m.home_score IS NOT NULL AND m.away_score IS NOT NULL
                  AND julianday(p.created_at) < julianday(m.kickoff_utc)
                  AND julianday(p.created_at) >= julianday(COALESCE(json_extract(m.ext_ids,'$.prediction_valid_after'),'0001-01-01'))
                  AND p.model_source NOT LIKE '%backfill%' AND p.model_source NOT LIKE '%live%' AND p.model_source != 'invalidated-fixture'
            )
        """)
        rows = conn.execute(
            """
            SELECT m.id AS match_id, m.competition_code, m.home_score, m.away_score,
                   p.id AS prediction_id, p.p_home, p.p_draw, p.p_away, p.top_scores
            FROM matches m
            JOIN predictions p ON p.id = (
                SELECT p0.id FROM predictions p0
                WHERE p0.match_id = m.id
                  AND julianday(p0.created_at) < julianday(m.kickoff_utc)
                  AND julianday(p0.created_at) >= julianday(COALESCE(json_extract(m.ext_ids,'$.prediction_valid_after'),'0001-01-01'))
                  AND p0.model_source NOT LIKE '%backfill%' AND p0.model_source NOT LIKE '%live%' AND p0.model_source != 'invalidated-fixture'
                ORDER BY julianday(p0.created_at) DESC, p0.id DESC LIMIT 1
            )
            WHERE m.status = 'FINISHED'
              AND m.home_score IS NOT NULL
              AND m.away_score IS NOT NULL
            """
        ).fetchall()

        for r in rows:
            hg, ag = int(r["home_score"]), int(r["away_score"])
            actual_res = "H" if hg > ag else ("D" if hg == ag else "A")
            ph, pd, pa = int(r["p_home"]), int(r["p_draw"]), int(r["p_away"])
            pred_res = dominant_1x2(ph, pd, pa)

            top_scores = json.loads(r["top_scores"] or "[]")
            pred_score = top_scores[0]["score"] if top_scores else "1-1"
            actual_score = f"{hg}-{ag}"

            brier = round(compute_brier(ph / 100.0, pd / 100.0, pa / 100.0, actual_res), 4)
            ll = round(compute_log_loss(ph / 100.0, pd / 100.0, pa / 100.0, actual_res), 4)

            conn.execute(
                """
                INSERT INTO evaluations (
                  match_id, prediction_id, competition_code,
                  actual_result, predicted_result, actual_score, predicted_score,
                  correct_1x2, correct_score, brier, log_loss, evaluated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(match_id) DO UPDATE SET
                  prediction_id=excluded.prediction_id,
                  actual_result=excluded.actual_result,
                  predicted_result=excluded.predicted_result,
                  actual_score=excluded.actual_score,
                  predicted_score=excluded.predicted_score,
                  correct_1x2=excluded.correct_1x2,
                  correct_score=excluded.correct_score,
                  brier=excluded.brier,
                  log_loss=excluded.log_loss,
                  evaluated_at=excluded.evaluated_at
                """,
                (
                    r["match_id"], r["prediction_id"], r["competition_code"],
                    actual_res, pred_res, actual_score, pred_score,
                    1 if pred_res == actual_res else 0,
                    1 if pred_score == actual_score else 0,
                    brier, ll, now_iso,
                ),
            )
            evaluated += 1

        log_pipeline_run(conn, "evaluate", "OK", f"evaluated={evaluated}")
    print(f"[evaluate] DONE: evaluated={evaluated} finished matches")
    return {"evaluated": evaluated}


if __name__ == "__main__":
    run()
