"""Master prediction pipeline v2:
- Per-team independent Home/Away split Dixon-Coles attack/defense (never discards known team ratings!)
- Standings-calibrated Elo & attack/defense estimates for non-top-5 UEFA / promoted clubs
- Recent 5-match goal & shot-based xG productivity + venue-matched weighting
- Temperature-calibrated 1X2 probabilities (fixes extreme-favorite overconfidence)
- Clean Bahasa Indonesia conclusion without truncated headline quotes
"""

from __future__ import annotations

import json
import math
import sys
from datetime import datetime, timedelta, timezone
from typing import Any

from config import COMP_BY_CODE, utc_now
from db import get_conn, init_db, log_pipeline_run
from model.dixon_coles import (
    DEFAULT_CALIBRATION_TEMP,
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
from model.research import analyze_qualitative, build_consistent_conclusion_id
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


def _form_stats(form_rows: list[dict[str, Any]], target_is_home: bool) -> dict[str, Any]:
    if not form_rows:
        return {
            "count": 0, "pts": None, "gf_avg": None, "ga_avg": None,
            "xg_for_avg": None, "xg_against_avg": None,
            "weighted_gf": None, "weighted_ga": None,
            "seq": "", "last_date": None,
        }
    pts = sum(3 if r["result"] == "W" else (1 if r["result"] == "D" else 0) for r in form_rows)
    gf_avg = sum(r["gf"] for r in form_rows) / len(form_rows)
    ga_avg = sum(r["ga"] for r in form_rows) / len(form_rows)

    # Venue-matched weighting (home form matters more at home; away form matters more away)
    weights = [1.3 if bool(r["is_home"]) == target_is_home else 0.85 for r in form_rows]
    sw = sum(weights)
    # Blend actual goals with shot-based xG when available (55% xG + 45% actual reduces luck noise)
    eff_gf = []
    eff_ga = []
    xg_f_vals = []
    xg_a_vals = []
    for r in form_rows:
        if r.get("xg_for") is not None and r.get("xg_against") is not None:
            xg_f_vals.append(float(r["xg_for"]))
            xg_a_vals.append(float(r["xg_against"]))
            eff_gf.append(0.55 * float(r["xg_for"]) + 0.45 * float(r["gf"]))
            eff_ga.append(0.55 * float(r["xg_against"]) + 0.45 * float(r["ga"]))
        else:
            eff_gf.append(float(r["gf"]))
            eff_ga.append(float(r["ga"]))

    w_gf = sum(w * g for w, g in zip(weights, eff_gf)) / sw
    w_ga = sum(w * g for w, g in zip(weights, eff_ga)) / sw

    return {
        "count": len(form_rows),
        "pts": pts,
        "gf_avg": gf_avg,
        "ga_avg": ga_avg,
        "xg_for_avg": round(sum(xg_f_vals) / len(xg_f_vals), 2) if xg_f_vals else None,
        "xg_against_avg": round(sum(xg_a_vals) / len(xg_a_vals), 2) if xg_a_vals else None,
        "weighted_gf": w_gf,
        "weighted_ga": w_ga,
        "seq": "".join(r["result"] for r in form_rows),
        "last_date": form_rows[0]["match_date"],
    }


def _availability_penalty(avail_rows: list[dict[str, Any]]) -> float:
    pen = 0.0
    for a in avail_rows:
        w = 0.045 if a["importance"] == "key" else (0.025 if a["importance"] == "starter" else 0.01)
        if a["type"] == "doubtful":
            w *= 0.5
        pen += w
    return max(0.86, 1.0 - min(0.14, pen))


def _estimate_missing_dc_params(
    comp_code: str,
    standing: dict[str, Any] | None,
    form: dict[str, Any],
) -> tuple[float, float]:
    """Estimate (attack, defense) in Dixon-Coles log-space for non-top-5 UEFA / promoted clubs."""
    base_att = -0.12 if comp_code in ("UCL", "UEL", "UECL") else -0.10
    base_def = -0.12 if comp_code in ("UCL", "UEL", "UECL") else -0.08

    gf_rate = None
    ga_rate = None
    n_obs = 0
    if standing and standing["played"] >= 2:
        gf_rate = standing["gf"] / standing["played"]
        ga_rate = standing["ga"] / standing["played"]
        n_obs = standing["played"]
    elif form["count"] >= 2 and form["gf_avg"] is not None:
        gf_rate = form["gf_avg"]
        ga_rate = form["ga_avg"]
        n_obs = form["count"]

    if gf_rate is not None and ga_rate is not None:
        shrink = n_obs / (n_obs + 8.0)
        est_att = base_att + 0.75 * shrink * math.log((gf_rate + 0.6) / (1.35 + 0.6))
        est_def = base_def - 0.75 * shrink * math.log((ga_rate + 0.6) / (1.30 + 0.6))
        return float(max(-0.55, min(0.40, est_att))), float(max(-0.55, min(0.40, est_def)))

    return base_att, base_def


def _clean_qual_note(summary: str) -> str:
    """Turn raw qualitative factor summary into a clean Bahasa Indonesia clause without broken quotes."""
    if ":" in summary:
        prefix = summary.split(":", 1)[0].strip()
        if len(prefix) >= 12:
            return prefix[0].lower() + prefix[1:]
    txt = summary.replace('"', "").strip()
    if len(txt) > 95:
        txt = txt[:95].rsplit(" ", 1)[0]
    return txt


def run(include_recent_finished: bool = True, force: bool = False) -> dict[str, int]:
    init_db()
    hist = load_historical_matches()
    elo = EloEngine()
    elo.fit_history(hist)

    dc_by_comp: dict[str, Any] = {}
    by_comp: dict[str, list[dict[str, Any]]] = {}
    for hm in hist:
        by_comp.setdefault(hm["competition_code"], []).append(hm)
    for comp, rows in by_comp.items():
        dc_by_comp[comp] = fit_dixon_coles_league(rows[-760:], xi=0.0020, l2_reg=0.12)

    with get_conn() as conn:
        # Standings size per competition for rank-based Elo fallback
        comp_sizes = {
            r["competition_code"]: int(r["cnt"])
            for r in conn.execute(
                "SELECT competition_code, COUNT(DISTINCT team_id) AS cnt FROM standings GROUP BY competition_code"
            ).fetchall()
        }

        # Cache latest standing per (comp, team) & per team overall
        standing_by_comp_team: dict[tuple[str, str], dict[str, Any]] = {}
        standing_by_team: dict[str, dict[str, Any]] = {}
        for sr in conn.execute("SELECT * FROM standings ORDER BY updated_at ASC").fetchall():
            sd = dict(sr)
            standing_by_comp_team[(sd["competition_code"], sd["team_id"])] = sd
            standing_by_team[sd["team_id"]] = sd

        # Update teams table with realistic Elo (historical OR standings-calibrated!) & DC strength
        all_teams = conn.execute("SELECT id, name FROM teams").fetchall()
        team_elo_map: dict[str, float] = {}
        for t in all_teams:
            tk = normalize_team_name(t["name"])
            if elo.has(tk):
                r_elo = elo.ratings[tk]
            else:
                st = standing_by_team.get(t["id"])
                if st and st["played"] >= 2:
                    ppg = st["points"] / st["played"]
                    gd_pg = st["gd"] / st["played"]
                    r_elo = elo.estimate_unknown_elo(
                        st["competition_code"],
                        rank=st["rank"],
                        total_teams=comp_sizes.get(st["competition_code"], 20),
                        ppg=ppg,
                        gd_per_game=gd_pg,
                    )
                else:
                    r_elo = 1435.0
            team_elo_map[t["id"]] = r_elo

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

            if m["status"] == "FINISHED" and not force:
                existing = conn.execute("SELECT 1 FROM predictions WHERE match_id = ?", (mid,)).fetchone()
                if existing:
                    continue

            lu_rows = conn.execute("SELECT team_id, is_official, formation FROM lineups WHERE match_id = ?", (mid,)).fetchall()
            has_official_lu = any(r["is_official"] == 1 for r in lu_rows)
            version = _determine_version(m["kickoff_utc"], has_official_lu)

            if not force:
                prev = conn.execute(
                    "SELECT id, version, created_at FROM predictions WHERE match_id=? AND is_latest=1",
                    (mid,),
                ).fetchone()
                if prev and prev["version"] == version:
                    age_min = (utc_now() - _parse_dt(prev["created_at"])).total_seconds() / 60.0
                    if age_min < 120:
                        continue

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
            hf = _form_stats(home_form_rows, target_is_home=True)
            af = _form_stats(away_form_rows, target_is_home=False)

            st_h = standing_by_comp_team.get((comp_code, m["home_id"]))
            st_a = standing_by_comp_team.get((comp_code, m["away_id"]))

            h2h_rows = conn.execute(
                "SELECT * FROM head_to_head WHERE match_id=? ORDER BY past_date DESC LIMIT 6",
                (mid,),
            ).fetchall()

            avail_h = [dict(r) for r in conn.execute("SELECT * FROM availability WHERE team_id=?", (m["home_id"],)).fetchall()]
            avail_a = [dict(r) for r in conn.execute("SELECT * FROM availability WHERE team_id=?", (m["away_id"],)).fetchall()]

            cutoff_news = (utc_now() - timedelta(days=7)).isoformat()
            all_recent_news = [
                dict(r)
                for r in conn.execute(
                    "SELECT * FROM news WHERE is_hidden=0 AND published_at >= ? ORDER BY published_at DESC LIMIT 180",
                    (cutoff_news,),
                ).fetchall()
            ]
            home_news = [n for n in all_recent_news if m["home_id"] in json.loads(n["team_ids"] or "[]")]
            away_news = [n for n in all_recent_news if m["away_id"] in json.loads(n["team_ids"] or "[]")]

            # --- LAYER 1: Per-Team Home/Away Dixon-Coles + Realistic Elo + Goal/xG Productivity ---
            hk = normalize_team_name(m["home_name"])
            ak = normalize_team_name(m["away_name"])
            eh = team_elo_map.get(m["home_id"], 1450.0)
            ea = team_elo_map.get(m["away_id"], 1450.0)
            elo_hm, elo_am = elo_to_lambda_shift(eh, ea)

            dcp = dc_by_comp.get(comp_code)
            h_adv = dcp.home_adv if dcp else 0.24
            mu0 = dcp.intercept if dcp else 0.16
            rho = dcp.rho if dcp else DEFAULT_RHO

            # Resolve Home and Away DC params INDEPENDENTLY (never discard Barcelona's +0.72 attack!)
            hp = dcp.team_home_params(hk) if dcp else None
            ap = dcp.team_away_params(ak) if dcp else None
            if hp is None:
                for p_lg in dc_by_comp.values():
                    hp = p_lg.team_home_params(hk)
                    if hp is not None:
                        break
            if ap is None:
                for p_lg in dc_by_comp.values():
                    ap = p_lg.team_away_params(ak)
                    if ap is not None:
                        break

            att_h, def_h = hp if hp is not None else _estimate_missing_dc_params(comp_code, st_h, hf)
            att_a, def_a = ap if ap is not None else _estimate_missing_dc_params(comp_code, st_a, af)

            lam_dc = math.exp(mu0 + h_adv + att_h - def_a)
            mu_dc = math.exp(mu0 + att_a - def_h)

            # Blend 70% Dixon-Coles (Home/Away split) + 30% Elo-shifted baseline (validated on 5,085 matches)
            lam_h = 0.70 * lam_dc + 0.30 * (1.42 * elo_hm)
            lam_a = 0.70 * mu_dc + 0.30 * (1.12 * elo_am)

            # Current-season standings goal rate & PPG adjustment (mild, avoids double-counting DC)
            if st_h and st_h["played"] >= 3:
                gf_sh = st_h["gf"] / st_h["played"]
                ga_sh = st_h["ga"] / st_h["played"]
                lam_h *= 1.0 + 0.04 * max(-0.8, min(1.2, (gf_sh - 1.40) / 1.4))
                lam_a *= 1.0 + 0.03 * max(-0.8, min(1.1, (ga_sh - 1.30) / 1.4))
            if st_a and st_a["played"] >= 3:
                gf_sa = st_a["gf"] / st_a["played"]
                ga_sa = st_a["ga"] / st_a["played"]
                lam_a *= 1.0 + 0.04 * max(-0.8, min(1.2, (gf_sa - 1.25) / 1.4))
                lam_h *= 1.0 + 0.03 * max(-0.8, min(1.1, (ga_sa - 1.30) / 1.4))
            if st_h and st_a and st_h["played"] >= 3 and st_a["played"] >= 3:
                ppg_diff = max(-1.3, min(1.3, (st_h["points"] / st_h["played"]) - (st_a["points"] / st_a["played"])))
                lam_h *= 1.0 + 0.035 * ppg_diff
                lam_a *= 1.0 - 0.035 * ppg_diff

            # Recent 5-match goal / shot-xG productivity & venue-weighted form
            if hf["count"] >= 3 and hf["weighted_gf"] is not None:
                lam_h *= 1.0 + 0.065 * max(-0.9, min(1.4, (hf["weighted_gf"] - 1.40) / 1.4))
                lam_a *= 1.0 + 0.04 * max(-0.8, min(1.2, (hf["weighted_ga"] - 1.25) / 1.4))
            if af["count"] >= 3 and af["weighted_gf"] is not None:
                lam_a *= 1.0 + 0.065 * max(-0.9, min(1.4, (af["weighted_gf"] - 1.20) / 1.4))
                lam_h *= 1.0 + 0.04 * max(-0.8, min(1.2, (af["weighted_ga"] - 1.30) / 1.4))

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

            # Squad availability & rest fatigue
            lam_h *= _availability_penalty(avail_h)
            lam_a *= _availability_penalty(avail_a)

            ko_dt = _parse_dt(m["kickoff_utc"])
            rest_h = (ko_dt - _parse_dt(hf["last_date"])).days if hf["last_date"] else None
            rest_a = (ko_dt - _parse_dt(af["last_date"])).days if af["last_date"] else None
            if rest_h is not None and 0 < rest_h < 3:
                lam_h *= 0.96
            if rest_a is not None and 0 < rest_a < 3:
                lam_a *= 0.96

            # --- LAYER 2: Qualitative Research ---
            qual = analyze_qualitative(
                {"home_name": m["home_name"], "away_name": m["away_name"], "competition_name": comp_name},
                home_news,
                away_news,
                {a["player_name"] for a in avail_h},
                {a["player_name"] for a in avail_a},
            )
            lam_h *= qual.home_lambda_mult
            lam_a *= qual.away_lambda_mult

            # Soft-damp extreme lambdas above 2.8 so mismatches stay realistically calibrated (~3.0-3.5 max)
            if lam_h > 2.8:
                lam_h = 2.8 + 0.45 * (lam_h - 2.8)
            if lam_a > 2.8:
                lam_a = 2.8 + 0.45 * (lam_a - 2.8)

            # --- LAYER 3: Calibrated Score Matrix & 1X2 ---
            mat = score_matrix(lam_h, lam_a, rho=rho)
            ph_f, pd_f, pa_f = matrix_to_1x2(mat, temperature=DEFAULT_CALIBRATION_TEMP)
            p_home, p_draw, p_away = round_1x2_to_100(ph_f, pd_f, pa_f)
            top_scores = extract_top_scores(mat, p_home, p_draw, p_away, top_k=3)
            conf = confidence_label(p_home, p_draw, p_away)

            ko_h = ko_a = None
            if m["leg"] == 2 and m["agg_home"] is not None and m["agg_away"] is not None:
                ko_h, ko_a = simulate_knockout_progression(mat, m["agg_home"], m["agg_away"], lam_h, lam_a)

            # --- Assemble 3-6 Transparent Cited Factors ---
            factors: list[dict[str, Any]] = []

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
                        "summary": f"{better_name} unggul rating kekuatan Elo ({round(eh)} vs {round(ea)}) & proyeksi gol {lam_h:.2f}–{lam_a:.2f}",
                        "impact": imp,
                        "delta_pct": round(min(14.0, abs(elo_diff) / 22.0), 1),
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

            if hf["count"] >= 3 and af["count"] >= 3:
                if hf["pts"] != af["pts"] or abs((hf["gf_avg"] or 0) - (af["gf_avg"] or 0)) >= 0.7:
                    better_f = "home" if (hf["pts"] + (hf["gf_avg"] or 0)) >= (af["pts"] + (af["gf_avg"] or 0)) else "away"
                    bname = m["home_name"] if better_f == "home" else m["away_name"]
                    bseq = hf["seq"] if better_f == "home" else af["seq"]
                    bgf = (hf["gf_avg"] if better_f == "home" else af["gf_avg"]) or 0.0
                    bpts = hf["pts"] if better_f == "home" else af["pts"]
                    opts = af["pts"] if better_f == "home" else hf["pts"]
                    diff_pts = abs(hf["pts"] - af["pts"])
                    factors.append(
                        {
                            "team": better_f,
                            "direction": "up",
                            "category": "form",
                            "summary": f"Tren 5 laga & ketajaman unggul untuk {bname} ({bseq}, {bpts} poin vs {opts} poin; rata-rata {bgf:.1f} gol/laga)",
                            "impact": "sedang" if (diff_pts >= 5 or bgf >= 2.4) else "kecil",
                            "delta_pct": round(max(2.0, diff_pts * 0.8), 1),
                            "source_name": "Statistik 5 Laga Terakhir",
                            "source_url": None,
                            "source_date": now_iso[:10],
                        }
                    )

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

            if len(h2h_rows) >= 3 and h2h_home_w != h2h_away_w:
                h2h_side = "home" if h2h_home_w > h2h_away_w else "away"
                tname = m["home_name"] if h2h_side == "home" else m["away_name"]
                w_cnt = h2h_home_w if h2h_side == "home" else h2h_away_w
                l_cnt = h2h_away_w if h2h_side == "home" else h2h_home_w
                factors.append(
                    {
                        "team": h2h_side,
                        "direction": "up",
                        "category": "h2h",
                        "summary": f"Rekor H2H memihak {tname} ({w_cnt} menang, {h2h_draws} seri, {l_cnt} kalah dari {len(h2h_rows)} pertemuan)",
                        "impact": "kecil",
                        "delta_pct": 2.5,
                        "source_name": "Rekor Head-to-Head",
                        "source_url": None,
                        "source_date": now_iso[:10],
                    }
                )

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

            qual_note = None
            for qf in qual.factors:
                if qual_note is None:
                    qual_note = _clean_qual_note(qf.summary)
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

            if len(factors) < 3:
                factors.append(
                    {
                        "team": "both",
                        "direction": "neutral",
                        "category": "goals",
                        "summary": f"Proyeksi ekspektasi gol (model Dixon-Coles H/A): {m['home_short']} {lam_h:.2f} vs {m['away_short']} {lam_a:.2f}",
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
    run(force="--force" in sys.argv)
