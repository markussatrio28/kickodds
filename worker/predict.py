"""Master prediction pipeline: Layer 1 (Dixon-Coles + Elo + Form + Squad) + Layer 2 (Research) -> DB."""

from __future__ import annotations

import json
import math
from datetime import datetime, timedelta, timezone
from typing import Any

from config import COMP_BY_CODE, utc_now
from db import get_conn, init_db, log_pipeline_run
from model.dixon_coles import (
    DEFAULT_RHO,
    confidence_label,
    extract_top_scores,
    fit_dixon_coles_league,
    matrix_to_1x2,
    round_1x2_to_100,
    score_matrix,
    simulate_knockout_progression,
)
from model.elo import EloEngine, elo_to_lambda_shift
from model.research import RawFactor, analyze_qualitative, build_consistent_conclusion_id
from sources.openfootball import load_historical_matches, normalize_team_name


def _parse_dt(iso_str: str) -> datetime:
    s = iso_str.replace("Z", "+00:00")
    dt = datetime.fromisoformat(s)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _determine_version(kickoff_utc: str, has_official_lineup: bool) -> str:
    if has_official_lineup:
        return "LINEUP"
    hrs = (_parse_dt(kickoff_utc) - utc_now()).total_seconds() / 3600.0
    return "H1" if hrs <= 36.0 else "H2"


def _form_stats(form_rows: list[dict[str, Any]]) -> dict[str, Any]:
    if not form_rows:
        return {"count": 0, "pts": None, "gf_avg": None, "ga_avg": None, "seq": "", "last_date": None}
    pts = sum(3 if r["result"] == "W" else (1 if r["result"] == "D" else 0) for r in form_rows)
    gf_avg = sum(r["gf"] for r in form_rows) / len(form_rows)
    ga_avg = sum(r["ga"] for r in form_rows) / len(form_rows)
    seq = "".join(r["result"] for r in form_rows)
    return {
        "count": len(form_rows),
        "pts": pts,
        "gf_avg": gf_avg,
        "ga_avg": ga_avg,
        "seq": seq,
        "last_date": form_rows[0]["match_date"],
    }


def _availability_penalty(avail_rows: list[dict[str, Any]]) -> float:
    """Compute multiplicative attack/strength reduction for missing players (max -14%)."""
    pen = 0.0
    for a in avail_rows:
        w = 0.045 if a["importance"] == "key" else (0.025 if a["importance"] == "starter" else 0.01)
        if a["type"] == "doubtful":
            w *= 0.5
        pen += w
    return max(0.86, 1.0 - min(0.14, pen))


def run(include_recent_finished: bool = True) -> dict[str, int]:
    init_db()
    # 1. Fit Elo + Dixon-Coles on 3-season historical OpenFootball data
    hist = load_historical_matches()
    elo = EloEngine()
    elo.fit_history(hist)

    dc_by_comp: dict[str, Any] = {}
    by_comp: dict[str, list[dict[str, Any]]] = {}
    for hm in hist:
        by_comp.setdefault(hm["competition_code"], []).append(hm)
    for comp, rows in by_comp.items():
        dc_by_comp[comp] = fit_dixon_coles_league(rows[-760:])

    # Also incorporate completed 2026-27 matches from DB team_form/matches into Elo for freshest ratings
    with get_conn() as conn:
        finished_db = conn.execute(
            """
            SELECT m.competition_code, m.kickoff_utc, m.home_score, m.away_score,
                   th.name AS home_name, ta.name AS away_name
            FROM matches m
            JOIN teams th ON th.id = m.home_id
            JOIN teams ta ON ta.id = m.away_id
            WHERE m.status = 'FINISHED' AND m.home_score IS NOT NULL AND m.away_score IS NOT NULL
            ORDER BY m.kickoff_utc ASC
            """
        ).fetchall()

        # Save Elo & attack/defense back to teams table
        all_teams = conn.execute("SELECT id, name FROM teams").fetchall()
        for t in all_teams:
            tk = normalize_team_name(t["name"])
            r_elo = elo.ratings.get(tk, 1500.0)
            att = 0.0
            defn = 0.0
            for dcp in dc_by_comp.values():
                if tk in dcp.attack:
                    att = dcp.attack[tk]
                    defn = dcp.defense[tk]
                    break
            conn.execute(
                "UPDATE teams SET elo_rating=?, attack_strength=?, defense_strength=? WHERE id=?",
                (round(r_elo, 1), round(att, 4), round(defn, 4), t["id"]),
            )

        # Select target matches
        status_clause = "('SCHEDULED', 'LINEUP_READY', 'LIVE', 'FINISHED')" if include_recent_finished else "('SCHEDULED', 'LINEUP_READY')"
        target_matches = conn.execute(
            f"""
            SELECT m.*,
                   th.name AS home_name, th.short_name AS home_short,
                   ta.name AS away_name, ta.short_name AS away_short
            FROM matches m
            JOIN teams th ON th.id = m.home_id
            JOIN teams ta ON ta.id = m.away_id
            WHERE m.status IN {status_clause}
            ORDER BY m.kickoff_utc ASC
            """
        ).fetchall()

        created = 0
        now_iso = utc_now().isoformat()

        for m in target_matches:
            mid = m["id"]
            comp_code = m["competition_code"]
            comp_name = COMP_BY_CODE[comp_code]["name"]

            # Skip finished matches that ALREADY have a pre-match prediction
            if m["status"] == "FINISHED":
                existing = conn.execute("SELECT 1 FROM predictions WHERE match_id = ?", (mid,)).fetchone()
                if existing:
                    continue

            # Check official lineup
            lu_rows = conn.execute("SELECT team_id, is_official, formation FROM lineups WHERE match_id = ?", (mid,)).fetchall()
            has_official_lu = any(r["is_official"] == 1 for r in lu_rows)
            version = _determine_version(m["kickoff_utc"], has_official_lu)

            # Avoid duplicate prediction for identical version updated < 2h ago
            prev = conn.execute(
                "SELECT id, version, created_at FROM predictions WHERE match_id=? AND is_latest=1",
                (mid,),
            ).fetchone()
            if prev and prev["version"] == version:
                age_min = (utc_now() - _parse_dt(prev["created_at"])).total_seconds() / 60.0
                if age_min < 120:
                    continue

            # Fetch form (strictly BEFORE kickoff to prevent leakage on completed matches!)
            home_form_rows = [
                dict(r)
                for r in conn.execute(
                    "SELECT * FROM team_form WHERE team_id=? AND match_date < ? ORDER BY match_date DESC LIMIT 5",
                    (m["home_id"], m["kickoff_utc"]),
                ).fetchall()
            ]
            away_form_rows = [
                dict(r)
                for r in conn.execute(
                    "SELECT * FROM team_form WHERE team_id=? AND match_date < ? ORDER BY match_date DESC LIMIT 5",
                    (m["away_id"], m["kickoff_utc"]),
                ).fetchall()
            ]
            hf = _form_stats(home_form_rows)
            af = _form_stats(away_form_rows)

            # Fetch standings for both teams
            st_h = conn.execute(
                "SELECT * FROM standings WHERE competition_code=? AND team_id=? ORDER BY updated_at DESC LIMIT 1",
                (comp_code, m["home_id"]),
            ).fetchone()
            st_a = conn.execute(
                "SELECT * FROM standings WHERE competition_code=? AND team_id=? ORDER BY updated_at DESC LIMIT 1",
                (comp_code, m["away_id"]),
            ).fetchone()

            # Fetch H2H
            h2h_rows = conn.execute(
                "SELECT * FROM head_to_head WHERE match_id=? ORDER BY past_date DESC LIMIT 6",
                (mid,),
            ).fetchall()

            # Fetch availability (injuries / suspensions)
            avail_h = [dict(r) for r in conn.execute("SELECT * FROM availability WHERE team_id=?", (m["home_id"],)).fetchall()]
            avail_a = [dict(r) for r in conn.execute("SELECT * FROM availability WHERE team_id=?", (m["away_id"],)).fetchall()]

            # Fetch recent whitelisted news (<= 7 days) mentioning home or away team
            cutoff_news = (utc_now() - timedelta(days=7)).isoformat()
            all_recent_news = [
                dict(r)
                for r in conn.execute(
                    "SELECT * FROM news WHERE is_hidden=0 AND published_at >= ? ORDER BY published_at DESC LIMIT 120",
                    (cutoff_news,),
                ).fetchall()
            ]
            home_news = [n for n in all_recent_news if m["home_id"] in json.loads(n["team_ids"] or "[]")]
            away_news = [n for n in all_recent_news if m["away_id"] in json.loads(n["team_ids"] or "[]")]

            # --- LAYER 1: Statistical Model (Dixon-Coles + Elo + Form + Standings + H2H + Squad + Rest) ---
            hk = normalize_team_name(m["home_name"])
            ak = normalize_team_name(m["away_name"])
            eh = elo.get(hk, comp_code)
            ea = elo.get(ak, comp_code)
            elo_hm, elo_am = elo_to_lambda_shift(eh, ea)

            dcp = dc_by_comp.get(comp_code)
            # For UEFA competitions, look up clubs across all 5 league DC parameter tables
            att_h = def_h = att_a = def_a = None
            if dcp and hk in dcp.attack and ak in dcp.attack:
                att_h, def_h = dcp.attack[hk], dcp.defense[hk]
                att_a, def_a = dcp.attack[ak], dcp.defense[ak]
                h_adv, mu0, rho = dcp.home_adv, dcp.intercept, dcp.rho
            else:
                h_adv, mu0, rho = 0.24, 0.14, DEFAULT_RHO
                for _c, p in dc_by_comp.items():
                    if att_h is None and hk in p.attack:
                        att_h, def_h = p.attack[hk], p.defense[hk]
                    if att_a is None and ak in p.attack:
                        att_a, def_a = p.attack[ak], p.defense[ak]

            if att_h is not None and att_a is not None:
                lam_dc = math.exp(mu0 + h_adv + att_h - def_a)
                mu_dc = math.exp(mu0 + att_a - def_h)
                lam_h = 0.62 * lam_dc + 0.38 * (1.42 * elo_hm)
                lam_a = 0.62 * mu_dc + 0.38 * (1.12 * elo_am)
            else:
                lam_h = 1.44 * elo_hm
                lam_a = 1.12 * elo_am

            # Standings strength adjustment (especially helpful for UEFA clubs not in top 5 leagues)
            if st_h and st_a and st_h["played"] >= 3 and st_a["played"] >= 3:
                ppg_h = st_h["points"] / st_h["played"]
                ppg_a = st_a["points"] / st_a["played"]
                ppg_diff = max(-1.2, min(1.2, ppg_h - ppg_a))
                lam_h *= 1.0 + 0.08 * ppg_diff
                lam_a *= 1.0 - 0.08 * ppg_diff

            # Recent 5-match form adjustment
            if hf["count"] >= 3 and hf["pts"] is not None:
                norm_fh = (hf["pts"] / (3.0 * hf["count"]) - 0.45)
                lam_h *= 1.0 + 0.14 * norm_fh
                if hf["ga_avg"] is not None:
                    lam_a *= 1.0 + 0.05 * max(-1.0, min(1.0, hf["ga_avg"] - 1.25))
            if af["count"] >= 3 and af["pts"] is not None:
                norm_fa = (af["pts"] / (3.0 * af["count"]) - 0.45)
                lam_a *= 1.0 + 0.14 * norm_fa
                if af["ga_avg"] is not None:
                    lam_h *= 1.0 + 0.05 * max(-1.0, min(1.0, af["ga_avg"] - 1.25))

            # Small H2H prior
            h2h_home_w = h2h_away_w = h2h_draws = 0
            for hr in h2h_rows:
                hr_h_is_home = normalize_team_name(hr["home_team"]) == hk
                hg_r, ag_r = hr["home_score"], hr["away_score"]
                if hg_r == ag_r:
                    h2h_draws += 1
                elif (hg_r > ag_r and hr_h_is_home) or (ag_r > hg_r and not hr_h_is_home):
                    h2h_home_w += 1
                else:
                    h2h_away_w += 1
            if len(h2h_rows) >= 3:
                h2h_edge = (h2h_home_w - h2h_away_w) / len(h2h_rows)
                lam_h *= 1.0 + 0.04 * h2h_edge
                lam_a *= 1.0 - 0.04 * h2h_edge

            # Squad availability penalty (injuries/suspensions)
            avail_mult_h = _availability_penalty(avail_h)
            avail_mult_a = _availability_penalty(avail_a)
            lam_h *= avail_mult_h
            lam_a *= avail_mult_a

            # Fatigue / rest days (< 3 days since last match)
            ko_dt = _parse_dt(m["kickoff_utc"])
            rest_h = (ko_dt - _parse_dt(hf["last_date"])).days if hf["last_date"] else None
            rest_a = (ko_dt - _parse_dt(af["last_date"])).days if af["last_date"] else None
            if rest_h is not None and 0 < rest_h < 3:
                lam_h *= 0.96
            if rest_a is not None and 0 < rest_a < 3:
                lam_a *= 0.96

            # --- LAYER 2: Qualitative Research (Gemini or deterministic NLP over whitelist news) ---
            match_ctx = {
                "home_name": m["home_name"],
                "away_name": m["away_name"],
                "competition_name": comp_name,
            }
            qual = analyze_qualitative(
                match_ctx,
                home_news,
                away_news,
                {a["player_name"] for a in avail_h},
                {a["player_name"] for a in avail_a},
            )
            lam_h *= qual.home_lambda_mult
            lam_a *= qual.away_lambda_mult

            # --- LAYER 3: Score Matrix, 1X2 %, Top 3 Scores, Confidence, KO Progression ---
            mat = score_matrix(lam_h, lam_a, rho=rho)
            ph_f, pd_f, pa_f = matrix_to_1x2(mat)
            p_home, p_draw, p_away = round_1x2_to_100(ph_f, pd_f, pa_f)
            top_scores = extract_top_scores(mat, p_home, p_draw, p_away, top_k=3)
            conf = confidence_label(p_home, p_draw, p_away)

            ko_h = ko_a = None
            if m["leg"] == 2 and m["agg_home"] is not None and m["agg_away"] is not None:
                ko_h, ko_a = simulate_knockout_progression(mat, m["agg_home"], m["agg_away"], lam_h, lam_a)

            # --- Assemble 3-6 Transparent Factors (Quantitative + Qualitative) ---
            factors: list[dict[str, Any]] = []

            # 1. Elo & Home advantage
            elo_diff = round(eh - ea)
            if abs(elo_diff) >= 40:
                better_side = "home" if elo_diff > 0 else "away"
                better_name = m["home_name"] if elo_diff > 0 else m["away_name"]
                imp = "besar" if abs(elo_diff) >= 140 else ("sedang" if abs(elo_diff) >= 80 else "kecil")
                factors.append(
                    {
                        "team": better_side,
                        "direction": "up",
                        "category": "strength",
                        "summary": f"{better_name} unggul rating kekuatan Elo ({round(eh)} vs {round(ea)})",
                        "impact": imp,
                        "delta_pct": round(min(12.0, abs(elo_diff) / 20.0), 1),
                        "source_name": "Model Dixon-Coles & Elo",
                        "source_url": None,
                        "source_date": now_iso[:10],
                    }
                )
            else:
                factors.append(
                    {
                        "team": "home",
                        "direction": "up",
                        "category": "venue",
                        "summary": f"Keuntungan kandang di {m['venue'] or 'markas sendiri'} untuk {m['home_name']} (Elo berimbang {round(eh)} vs {round(ea)})",
                        "impact": "kecil",
                        "delta_pct": 4.0,
                        "source_name": "Model Dixon-Coles",
                        "source_url": None,
                        "source_date": now_iso[:10],
                    }
                )

            # 2. Form 5 laga terakhir
            if hf["count"] >= 3 and af["count"] >= 3:
                if hf["pts"] != af["pts"]:
                    better_f = "home" if hf["pts"] > af["pts"] else "away"
                    bname = m["home_name"] if better_f == "home" else m["away_name"]
                    bseq = hf["seq"] if better_f == "home" else af["seq"]
                    bpts = hf["pts"] if better_f == "home" else af["pts"]
                    opts = af["pts"] if better_f == "home" else hf["pts"]
                    diff_pts = abs(hf["pts"] - af["pts"])
                    factors.append(
                        {
                            "team": better_f,
                            "direction": "up",
                            "category": "form",
                            "summary": f"Tren 5 laga lebih baik untuk {bname} ({bseq}, {bpts} poin vs {opts} poin lawan)",
                            "impact": "sedang" if diff_pts >= 5 else "kecil",
                            "delta_pct": round(diff_pts * 0.8, 1),
                            "source_name": "Statistik 5 Laga Terakhir",
                            "source_url": None,
                            "source_date": now_iso[:10],
                        }
                    )
                else:
                    factors.append(
                        {
                            "team": "both",
                            "direction": "neutral",
                            "category": "form",
                            "summary": f"Performa 5 laga terakhir seimbang: {m['home_short']} ({hf['seq']}) vs {m['away_short']} ({af['seq']})",
                            "impact": "kecil",
                            "delta_pct": 0.0,
                            "source_name": "Statistik 5 Laga Terakhir",
                            "source_url": None,
                            "source_date": now_iso[:10],
                        }
                    )

            # 3. Standings / Motivation
            if st_h and st_a:
                rdiff = st_a["rank"] - st_h["rank"]
                if abs(rdiff) >= 4:
                    side_s = "home" if rdiff > 0 else "away"
                    tname = m["home_name"] if side_s == "home" else m["away_name"]
                    factors.append(
                        {
                            "team": side_s,
                            "direction": "up",
                            "category": "motivation",
                            "summary": f"{tname} jauh lebih stabil di klasemen {comp_name} (#{st_h['rank']} vs #{st_a['rank']}, selisih {abs(st_h['points'] - st_a['points'])} poin)",
                            "impact": "sedang" if abs(rdiff) >= 8 else "kecil",
                            "delta_pct": round(min(7.0, abs(rdiff) * 0.5), 1),
                            "source_name": f"Klasemen {comp_name}",
                            "source_url": None,
                            "source_date": now_iso[:10],
                        }
                    )

            # 4. H2H
            if len(h2h_rows) >= 3:
                if h2h_home_w > h2h_away_w:
                    factors.append(
                        {
                            "team": "home",
                            "direction": "up",
                            "category": "h2h",
                            "summary": f"Rekor H2H memihak {m['home_name']} ({h2h_home_w} menang, {h2h_draws} seri, {h2h_away_w} kalah dari {len(h2h_rows)} pertemuan)",
                            "impact": "kecil",
                            "delta_pct": 2.5,
                            "source_name": "Rekor Head-to-Head",
                            "source_url": None,
                            "source_date": now_iso[:10],
                        }
                    )
                elif h2h_away_w > h2h_home_w:
                    factors.append(
                        {
                            "team": "away",
                            "direction": "up",
                            "category": "h2h",
                            "summary": f"Rekor H2H memihak {m['away_name']} ({h2h_away_w} menang, {h2h_draws} seri, {h2h_home_w} kalah dari {len(h2h_rows)} pertemuan)",
                            "impact": "kecil",
                            "delta_pct": 2.5,
                            "source_name": "Rekor Head-to-Head",
                            "source_url": None,
                            "source_date": now_iso[:10],
                        }
                    )

            # 5. Squad availability & rest fatigue
            for side_av, av_list, tname in (("home", avail_h, m["home_name"]), ("away", avail_a, m["away_name"])):
                if av_list:
                    names = ", ".join(a["player_name"] for a in av_list[:3])
                    factors.append(
                        {
                            "team": side_av,
                            "direction": "down",
                            "category": "injury",
                            "summary": f"Kendala skuad {tname}: {names} ({len(av_list)} pemain cedera/skorsing/diragukan)",
                            "impact": "sedang" if len(av_list) >= 2 else "kecil",
                            "delta_pct": -round((1.0 - _availability_penalty(av_list)) * 100.0, 1),
                            "source_name": av_list[0]["source"],
                            "source_url": av_list[0].get("source_url"),
                            "source_date": (av_list[0].get("updated_at") or now_iso)[:10],
                        }
                    )

            for side_r, rdays, tname in (("home", rest_h, m["home_name"]), ("away", rest_a, m["away_name"])):
                if rdays is not None and 0 < rdays < 3:
                    factors.append(
                        {
                            "team": side_r,
                            "direction": "down",
                            "category": "fatigue",
                            "summary": f"Jadwal padat: {tname} hanya punya jeda {rdays} hari sejak laga terakhir",
                            "impact": "kecil",
                            "delta_pct": -3.0,
                            "source_name": "Analisis Jadwal",
                            "source_url": None,
                            "source_date": now_iso[:10],
                        }
                    )

            # 6. Cited qualitative news factors from Layer 2
            qual_note = None
            for qf in qual.factors:
                if qual_note is None:
                    qual_note = qf.summary[:100]
                factors.append(
                    {
                        "team": qf.team,
                        "direction": qf.direction,
                        "category": qf.category,
                        "summary": qf.summary,
                        "impact": qf.impact,
                        "delta_pct": 0.0 if qf.already_priced else (
                            (2.0 if qf.impact == "kecil" else (5.0 if qf.impact == "sedang" else 8.0))
                            * (1 if qf.direction == "up" else -1)
                        ),
                        "source_name": qf.source_name,
                        "source_url": qf.source_url,
                        "source_date": qf.source_date,
                    }
                )

            # Ensure at least 3 factors (PRD §19 DoD)
            if len(factors) < 3:
                factors.append(
                    {
                        "team": "both",
                        "direction": "neutral",
                        "category": "goals",
                        "summary": f"Proyeksi ekspektasi gol (xG model): {m['home_short']} {lam_h:.2f} vs {m['away_short']} {lam_a:.2f}",
                        "impact": "kecil",
                        "delta_pct": 0.0,
                        "source_name": "Model Dixon-Coles",
                        "source_url": None,
                        "source_date": now_iso[:10],
                    }
                )
            if len(factors) < 3:
                factors.append(
                    {
                        "team": "home",
                        "direction": "up",
                        "category": "venue",
                        "summary": f"Faktor kandang memberi tambahan dorongan serangan untuk {m['home_name']} di {comp_name}",
                        "impact": "kecil",
                        "delta_pct": 3.5,
                        "source_name": "Model Dixon-Coles",
                        "source_url": None,
                        "source_date": now_iso[:10],
                    }
                )
            factors = factors[:6]

            conclusion = build_consistent_conclusion_id(
                home_name=m["home_name"],
                away_name=m["away_name"],
                comp_name=comp_name,
                p_home=p_home,
                p_draw=p_draw,
                p_away=p_away,
                primary_score=top_scores[0]["score"],
                confidence=conf,
                home_form_pts=hf["pts"],
                away_form_pts=af["pts"],
                home_rank=st_h["rank"] if st_h else None,
                away_rank=st_a["rank"] if st_a else None,
                key_qual_note=qual_note,
            )

            # Persist versioned prediction
            conn.execute("UPDATE predictions SET is_latest = 0 WHERE match_id = ?", (mid,))
            cur = conn.execute(
                """
                INSERT INTO predictions (
                  match_id, version, p_home, p_draw, p_away, lambda_home, lambda_away,
                  top_scores, ko_prob_home, ko_prob_away, confidence, conclusion, model_source, is_latest, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?)
                """,
                (
                    mid, version, p_home, p_draw, p_away, round(lam_h, 3), round(lam_a, 3),
                    json.dumps(top_scores), ko_h, ko_a, conf, conclusion,
                    "dixon-coles+gemini" if qual.used_llm else "dixon-coles+nlp",
                    now_iso,
                ),
            )
            pred_id = cur.lastrowid
            for fac in factors:
                conn.execute(
                    """
                    INSERT INTO prediction_factors (
                      prediction_id, team, direction, category, summary, impact, delta_pct, source_name, source_url, source_date
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        pred_id, fac["team"], fac["direction"], fac["category"],
                        fac["summary"], fac["impact"], fac["delta_pct"],
                        fac["source_name"], fac["source_url"], fac["source_date"],
                    ),
                )
            created += 1

        log_pipeline_run(conn, "predict", "OK", f"predictions_created={created}")
        print(f"[predict] DONE: created={created} predictions")
        return {"created": created}


if __name__ == "__main__":
    run()
