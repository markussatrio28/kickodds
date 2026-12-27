"""Master prediction pipeline v3:
- Trains Elo & Dixon-Coles on 9,700+ matches (10 European OpenFootball leagues + 2025-27 ESPN all-8-comp history)
- Zero leakage on finished matches (uses strictly pre-kickoff matches)
- Opponent-Adjusted 5-Match Form (Points Above Expectation + Elo-weighted Goals/xG)
- UEFA European night home advantage + official lineup rotation detection
- Top-6 scoreline matrix + calibrated 1X2 probabilities
"""

from __future__ import annotations

import json
import hashlib
import math
import re
import sys
from datetime import datetime, timedelta, timezone
from typing import Any

from config import COMP_BY_CODE, utc_now
from db import get_conn, init_db, log_pipeline_run
from model.dixon_coles import (
    DEFAULT_CALIBRATION_TEMP,
    DEFAULT_RHO,
    fit_dixon_coles_league,
    league_temperature,
)
from model.elo import UEFA_COMPS, EloEngine, expected_score
from model.research import analyze_qualitative
from model.numeric import MODEL_SOURCE, predict_snapshot
from model.replay_archive import archive_prediction, provenance
from dataclasses import asdict
from sources.espn import EspnClient
from sources.fpl import FPL_SOURCE
from sources.openfootball import load_historical_matches, normalize_team_name


def _parse_dt(iso_str: str) -> datetime:
    s = re.sub(r"\.(\d{1,5})(?=[+-]\d{2}:\d{2}|Z|$)", lambda m: "." + m.group(1).ljust(6, "0"), iso_str.strip()).replace("Z", "+00:00")
    dt = datetime.fromisoformat(s)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _determine_version(kickoff_utc: str, has_official_lineup: bool) -> str:
    if has_official_lineup:
        return "LINEUP"
    hrs = (_parse_dt(kickoff_utc) - utc_now()).total_seconds() / 3600.0
    return "H1" if hrs <= 36.0 else "H2"


def _form_stats(
    form_rows: list[dict[str, Any]],
    target_is_home: bool,
    team_elo: float,
    elo_by_key: dict[str, float],
) -> dict[str, Any]:
    """Compute both raw & opponent-Elo-adjusted 5-match form + shot-based xG blend."""
    if not form_rows:
        return {
            "count": 0, "pts": None, "pae": 0.0, "gf_avg": None, "ga_avg": None,
            "xg_for_avg": None, "xg_against_avg": None,
            "weighted_gf": None, "weighted_ga": None,
            "seq": "", "last_date": None,
        }
    pts = sum(3 if r["result"] == "W" else (1 if r["result"] == "D" else 0) for r in form_rows)
    gf_avg = sum(r["gf"] for r in form_rows) / len(form_rows)
    ga_avg = sum(r["ga"] for r in form_rows) / len(form_rows)

    weights = [1.25 if bool(r["is_home"]) == target_is_home else 0.85 for r in form_rows]
    sw = sum(weights)

    adj_gf_list: list[float] = []
    adj_ga_list: list[float] = []
    pae_list: list[float] = []
    xg_f_vals: list[float] = []
    xg_a_vals: list[float] = []

    for r in form_rows:
        opp_key = normalize_team_name(r.get("opponent_name") or "")
        opp_elo = elo_by_key.get(opp_key, 1520.0)
        is_h = bool(r["is_home"])
        exp_pts = 3.0 * (
            expected_score(team_elo, opp_elo, 65.0)
            if is_h
            else (1.0 - expected_score(opp_elo, team_elo, 65.0))
        )
        act_pts = 3.0 if r["result"] == "W" else (1.0 if r["result"] == "D" else 0.0)
        pae_list.append(act_pts - exp_pts)

        if r.get("xg_for") is not None and r.get("xg_against") is not None:
            xg_f_vals.append(float(r["xg_for"]))
            xg_a_vals.append(float(r["xg_against"]))
            eff_gf = 0.55 * float(r["xg_for"]) + 0.45 * float(r["gf"])
            eff_ga = 0.55 * float(r["xg_against"]) + 0.45 * float(r["ga"])
        else:
            eff_gf = float(r["gf"])
            eff_ga = float(r["ga"])

        # Scale goals scored by opponent defensive strength (proxied by opponent Elo vs 1550 baseline)
        opp_scale = max(0.78, min(1.28, (opp_elo / 1550.0) ** 0.75))
        adj_gf_list.append(eff_gf * opp_scale)
        adj_ga_list.append(eff_ga / opp_scale)

    w_gf = sum(w * g for w, g in zip(weights, adj_gf_list)) / sw
    w_ga = sum(w * g for w, g in zip(weights, adj_ga_list)) / sw
    w_pae = sum(w * p for w, p in zip(weights, pae_list)) / sw

    return {
        "count": len(form_rows),
        "pts": pts,
        "pae": w_pae,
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
    base_att = -0.12 if comp_code in UEFA_COMPS else -0.10
    base_def = -0.12 if comp_code in UEFA_COMPS else -0.08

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
    if ":" in summary:
        prefix = summary.split(":", 1)[0].strip()
        if len(prefix) >= 12:
            return prefix[0].lower() + prefix[1:]
    txt = summary.replace('"', "").strip()
    if len(txt) > 95:
        txt = txt[:95].rsplit(" ", 1)[0]
    return txt


def _build_state_at_cutoff(
    all_hist: list[dict[str, Any]],
    cutoff_date: str,
) -> tuple[EloEngine, dict[str, Any]]:
    filtered = [m for m in all_hist if m["date"] < cutoff_date]
    elo = EloEngine()
    elo.fit_history(filtered)

    by_comp: dict[str, list[dict[str, Any]]] = {}
    for hm in filtered:
        by_comp.setdefault(hm["competition_code"], []).append(hm)

    dc_by_comp: dict[str, Any] = {}
    for comp, rows in by_comp.items():
        if len(rows) >= 40:
            dc_by_comp[comp] = fit_dixon_coles_league(rows[-850:], ref_date=cutoff_date, xi=0.0022, l2_reg=0.10)
    return elo, dc_by_comp


def _load_verified_availability(
    conn,
    team_id: str,
    as_of: datetime,
    official_starters: set[str],
) -> list[dict[str, Any]]:
    """Load strictly verified, timezone-stamped pre-cutoff availability snapshots."""
    cutoff_old = (as_of - timedelta(days=60)).isoformat()
    rows = conn.execute(
        """
        SELECT * FROM availability
        WHERE team_id = ?
          AND source = ?
          AND length(updated_at) > 10
          AND julianday(updated_at) < julianday(?)
          AND julianday(updated_at) >= julianday(?)
        ORDER BY CASE importance WHEN 'key' THEN 0 WHEN 'starter' THEN 1 ELSE 2 END, player_name ASC
        """,
        (team_id, FPL_SOURCE, as_of.isoformat(), cutoff_old),
    ).fetchall()
    starter_lowers = {s.strip().lower() for s in official_starters if s and s.strip()}
    starter_lasts = {s.split()[-1] for s in starter_lowers if len(s.split()[-1]) >= 4}
    out: list[dict[str, Any]] = []
    for r in rows:
        raw_ts = str(r["updated_at"] or "").strip()
        try:
            norm_ts = re.sub(r"\.(\d{1,5})(?=[+-]\d{2}:\d{2}|Z|$)", lambda m: "." + m.group(1).ljust(6, "0"), raw_ts).replace("Z", "+00:00")
            dt = datetime.fromisoformat(norm_ts)
        except ValueError:
            continue
        if dt.tzinfo is None or dt.astimezone(timezone.utc) >= as_of:
            continue
        pname = str(r["player_name"] or "").strip()
        plower = pname.lower()
        plast = plower.split()[-1] if plower else ""
        if starter_lowers and (plower in starter_lowers or (len(plast) >= 4 and plast in starter_lasts)):
            continue
        out.append(dict(r))
    return out


def _detect_lineup_rotation(conn, match_id: str, team_id: str) -> tuple[float, int]:
    """Compare official starters vs previous match, weighted by starter regularity & attacking position."""
    cur_lu = conn.execute(
        "SELECT players, is_official FROM lineups WHERE match_id=? AND team_id=?",
        (match_id, team_id),
    ).fetchone()
    if not cur_lu or not cur_lu["is_official"]:
        return 1.0, 0

    cur_starters = {
        p.get("name")
        for p in json.loads(cur_lu["players"] or "[]")
        if p.get("starter") and p.get("name")
    }
    if len(cur_starters) < 11:
        return 1.0, 0

    prev_rows = conn.execute(
        """
        SELECT l.players FROM lineups l
        JOIN matches m ON m.id = l.match_id
        WHERE l.team_id = ? AND l.match_id != ? AND m.status = 'FINISHED'
          AND julianday(m.kickoff_utc) < julianday((SELECT kickoff_utc FROM matches WHERE id=?))
        ORDER BY julianday(m.kickoff_utc) DESC LIMIT 5
        """,
        (team_id, match_id, match_id),
    ).fetchall()
    if not prev_rows:
        return 1.0, 0

    last_players = json.loads(prev_rows[0]["players"] or "[]")
    regulars: set[str] = set()
    pos_by_name: dict[str, str] = {}
    for p in last_players:
        if p.get("starter") and p.get("name"):
            name = p["name"]
            regulars.add(name)
            pos_by_name[name] = str(p.get("position") or "").strip().upper()
    if len(regulars) < 9:
        return 1.0, 0

    missing = regulars - cur_starters
    if not missing:
        return 1.0, 0

    freq: dict[str, int] = {}
    for pr in prev_rows:
        for p in json.loads(pr["players"] or "[]"):
            if p.get("starter") and p.get("name"):
                freq[p["name"]] = freq.get(p["name"], 0) + 1

    attack_pos = {"F", "FW", "ST", "CF", "LW", "RW", "AM", "SS"}
    gk_pos = {"G", "GK"}
    mid_pos = {"M", "MF", "CM", "DM", "LM", "RM", "CDM", "CAM"}
    def_pos = {"D", "DF", "CB", "LB", "RB", "WB", "LWB", "RWB"}

    weighted_missing = 0.0
    for name in missing:
        pos = pos_by_name.get(name, "")
        if pos in attack_pos:
            pos_w = 1.30
        elif pos in gk_pos:
            pos_w = 1.15
        elif pos in mid_pos:
            pos_w = 1.05
        elif pos in def_pos:
            pos_w = 0.90
        else:
            pos_w = 1.0
        freq_w = 1.20 if (len(prev_rows) >= 3 and freq.get(name, 0) >= 3) else 1.0
        weighted_missing += pos_w * freq_w

    missing_cnt = len(missing)
    if weighted_missing >= 6.0:
        return 0.93, missing_cnt
    if weighted_missing >= 4.0:
        return 0.96, missing_cnt
    if weighted_missing >= 2.4:
        return 0.98, missing_cnt
    return 1.0, 0


def run(include_recent_finished: bool = True, force: bool = False) -> dict[str, int]:
    init_db()
    # Combine 10-league OpenFootball + 2025-27 ESPN all-8-competition history (~9,760 matches!)
    hist_of = load_historical_matches(include_extra_euro=True)
    espn = EspnClient()
    try:
        hist_espn = espn.fetch_season_completed_matches(refresh_current_month=False)
    finally:
        espn.close()

    dedup: dict[tuple[str, str, str, str], dict[str, Any]] = {}
    for hm in hist_of + hist_espn:
        dedup[(hm["competition_code"], hm["date"], hm["home_key"], hm["away_key"])] = hm
    all_hist = sorted(dedup.values(), key=lambda x: x["date"])

    today_str = (utc_now() + timedelta(days=1)).strftime("%Y-%m-%d")
    live_elo, live_dc = _build_state_at_cutoff(all_hist, today_str)

    # Cache pre-kickoff states by date for historical evaluation without leakage
    state_cache: dict[str, tuple[EloEngine, dict[str, Any]]] = {today_str: (live_elo, live_dc)}

    with get_conn() as conn:
        comp_sizes = {
            r["competition_code"]: int(r["cnt"])
            for r in conn.execute(
                "SELECT competition_code, COUNT(DISTINCT team_id) AS cnt FROM standings GROUP BY competition_code"
            ).fetchall()
        }

        standing_by_comp_team: dict[tuple[str, str], dict[str, Any]] = {}
        standing_by_team: dict[str, dict[str, Any]] = {}
        for sr in conn.execute("SELECT * FROM standings ORDER BY updated_at ASC").fetchall():
            sd = dict(sr)
            standing_by_comp_team[(sd["competition_code"], sd["team_id"])] = sd
            standing_by_team[sd["team_id"]] = sd

        # Save live Elo & DC strengths to teams table for UI display
        all_teams = conn.execute("SELECT id, name FROM teams").fetchall()
        for t in all_teams:
            tk = normalize_team_name(t["name"])
            if live_elo.has(tk):
                r_elo = live_elo.ratings[tk]
            else:
                st = standing_by_team.get(t["id"])
                if st and st["played"] >= 2:
                    r_elo = live_elo.estimate_unknown_elo(
                        st["competition_code"],
                        rank=st["rank"],
                        total_teams=comp_sizes.get(st["competition_code"], 20),
                        ppg=st["points"] / st["played"],
                        gd_per_game=st["gd"] / st["played"],
                    )
                else:
                    r_elo = 1435.0

            att = defn = 0.0
            for pref_c in ("EPL", "PD", "BL1", "SA", "FL1", "PT1", "NL1", "TR1", "BE1", "AT1", "UCL", "UEL", "UECL"):
                dcp_t = live_dc.get(pref_c)
                if dcp_t and tk in dcp_t.attack:
                    att = dcp_t.attack[tk]
                    defn = dcp_t.defense[tk]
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

        for m in target_matches:
            now_iso = utc_now().isoformat()
            mid = m["id"]
            comp_code = m["competition_code"]
            comp_name = COMP_BY_CODE[comp_code]["name"]

            # No live/backfill publication: prospective snapshots must stay intact, even with --force.
            if m["status"] in ("LIVE", "FINISHED") or _parse_dt(now_iso) >= _parse_dt(m["kickoff_utc"]):
                continue

            lu_rows = conn.execute("SELECT team_id, is_official, formation, players FROM lineups WHERE match_id = ?", (mid,)).fetchall()
            has_official_lu = any(r["is_official"] == 1 for r in lu_rows)
            official_starters_by_team: dict[str, set[str]] = {}
            for lr in lu_rows:
                if lr["is_official"] == 1:
                    official_starters_by_team[lr["team_id"]] = {
                        p.get("name")
                        for p in json.loads(lr["players"] or "[]")
                        if p.get("starter") and p.get("name")
                    }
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

            # Fit using completed results before cutoff day; optional feature parity is documented separately.
            ko_date_str = m["kickoff_utc"][:10]
            state_key = ko_date_str if m["status"] == "FINISHED" else today_str
            if state_key not in state_cache:
                state_cache[state_key] = _build_state_at_cutoff(all_hist, state_key)
            elo_cur, dc_by_comp = state_cache[state_key]

            hk = normalize_team_name(m["home_name"])
            ak = normalize_team_name(m["away_name"])

            as_of = min(_parse_dt(now_iso), _parse_dt(m["kickoff_utc"]))
            st_h = standing_by_comp_team.get((comp_code, m["home_id"]))
            st_a = standing_by_comp_team.get((comp_code, m["away_id"]))
            st_h = st_h if st_h and _parse_dt(st_h["updated_at"]) <= as_of else None
            st_a = st_a if st_a and _parse_dt(st_a["updated_at"]) <= as_of else None

            def _resolve_elo(t_id: str, t_key: str, st_row: dict[str, Any] | None) -> float:
                if elo_cur.has(t_key):
                    return elo_cur.ratings[t_key]
                st_any = st_row
                if st_any and st_any["played"] >= 2:
                    return elo_cur.estimate_unknown_elo(
                        st_any["competition_code"],
                        rank=st_any["rank"],
                        total_teams=comp_sizes.get(st_any["competition_code"], 20),
                        ppg=st_any["points"] / st_any["played"],
                        gd_per_game=st_any["gd"] / st_any["played"],
                    )
                return 1435.0

            eh = _resolve_elo(m["home_id"], hk, st_h)
            ea = _resolve_elo(m["away_id"], ak, st_a)

            home_form_rows = [
                dict(r)
                for r in conn.execute(
                    "SELECT * FROM team_form WHERE team_id=? AND julianday(match_date) < julianday(?) ORDER BY julianday(match_date) DESC LIMIT 5",
                    (m["home_id"], as_of.isoformat()),
                ).fetchall()
            ]
            away_form_rows = [
                dict(r)
                for r in conn.execute(
                    "SELECT * FROM team_form WHERE team_id=? AND julianday(match_date) < julianday(?) ORDER BY julianday(match_date) DESC LIMIT 5",
                    (m["away_id"], as_of.isoformat()),
                ).fetchall()
            ]
            hf = _form_stats(home_form_rows, True, eh, elo_cur.ratings)
            af = _form_stats(away_form_rows, False, ea, elo_cur.ratings)

            h2h_rows = conn.execute(
                # Legacy rows have no timestamp provenance; reject entire target date conservatively.
                "SELECT * FROM head_to_head WHERE match_id=? AND date(past_date) < date(?) ORDER BY julianday(past_date) DESC LIMIT 6",
                (mid, m["kickoff_utc"]),
            ).fetchall()

            avail_h = _load_verified_availability(conn, m["home_id"], as_of, official_starters_by_team.get(m["home_id"], set()))
            avail_a = _load_verified_availability(conn, m["away_id"], as_of, official_starters_by_team.get(m["away_id"], set()))

            cutoff_news = (as_of - timedelta(days=7)).isoformat()
            all_recent_news = [
                dict(r)
                for r in conn.execute(
                    "SELECT * FROM news WHERE is_hidden=0 AND julianday(published_at) >= julianday(?) AND julianday(published_at) < julianday(?) ORDER BY julianday(published_at) DESC LIMIT 180",
                    (cutoff_news, as_of.isoformat()),
                ).fetchall()
            ]
            home_news = [n for n in all_recent_news if m["home_id"] in json.loads(n["team_ids"] or "[]")]
            away_news = [n for n in all_recent_news if m["away_id"] in json.loads(n["team_ids"] or "[]")]

            # --- LAYER 1: Dixon-Coles (Home/Away Split) + Live Elo + Opponent-Adjusted Form ---
            # Prefer domestic league DC ratings first (larger sample), then UEFA cup DC ratings
            search_order = [comp_code] + [
                c for c in ("EPL", "PD", "BL1", "SA", "FL1", "PT1", "NL1", "TR1", "BE1", "AT1", "UCL", "UEL", "UECL")
                if c != comp_code
            ]
            # For UEFA matches, prefer domestic league attack/defense (calibrated with league strength offset!)
            if comp_code in UEFA_COMPS:
                search_order = ["EPL", "PD", "BL1", "SA", "FL1", "PT1", "NL1", "TR1", "BE1", "AT1", comp_code]

            LEAGUE_QUALITY_OFFSET = {
                "EPL": 0.14, "PD": 0.08, "SA": 0.06, "BL1": 0.05, "FL1": -0.02,
                "PT1": -0.08, "NL1": -0.09, "TR1": -0.13, "BE1": -0.13, "AT1": -0.18,
                "UCL": 0.06, "UEL": -0.06, "UECL": -0.16,
            }

            hp = ap = None
            hp_src = ap_src = comp_code
            for lg_c in search_order:
                p_lg = dc_by_comp.get(lg_c)
                if not p_lg:
                    continue
                if hp is None:
                    cand_h = p_lg.team_home_params(hk)
                    if cand_h is not None:
                        off = LEAGUE_QUALITY_OFFSET.get(lg_c, 0.0) if comp_code in UEFA_COMPS else 0.0
                        hp = (cand_h[0] + off, cand_h[1] + off)
                        hp_src = lg_c
                if ap is None:
                    cand_a = p_lg.team_away_params(ak)
                    if cand_a is not None:
                        off = LEAGUE_QUALITY_OFFSET.get(lg_c, 0.0) if comp_code in UEFA_COMPS else 0.0
                        ap = (cand_a[0] + off, cand_a[1] + off)
                        ap_src = lg_c

            dcp_cur = dc_by_comp.get(comp_code)
            # UEFA European nights carry stronger home advantage (~+0.30 log-goals)
            h_adv = 0.30 if comp_code in UEFA_COMPS else (dcp_cur.home_adv if dcp_cur else 0.24)
            mu0 = dcp_cur.intercept if dcp_cur else 0.15
            rho = dcp_cur.rho if dcp_cur else DEFAULT_RHO

            att_h, def_h = hp if hp is not None else _estimate_missing_dc_params(comp_code, st_h, hf)
            att_a, def_a = ap if ap is not None else _estimate_missing_dc_params(comp_code, st_a, af)

            numeric_inputs = {
                'base': dict(eh=eh + (15.0 if comp_code in UEFA_COMPS else 0.0), ea=ea,
                             hp=[att_h, def_h], ap=[att_a, def_a], intercept=mu0,
                             home_adv=h_adv, home_form=hf, away_form=af),
                'multipliers': [[], []], 'rho': rho, 'temperature': league_temperature(comp_code),
                'aggregate': [m['agg_home'], m['agg_away']] if m['leg'] == 2 and m['agg_home'] is not None and m['agg_away'] is not None else None,
            }
            mult_h, mult_a = numeric_inputs['multipliers']

            # Mild current-season standings PPG signal (for non-finished matches only to avoid leakage!)
            if m["status"] != "FINISHED" and st_h and st_a and st_h["played"] >= 3 and st_a["played"] >= 3:
                ppg_diff = max(-1.3, min(1.3, (st_h["points"] / st_h["played"]) - (st_a["points"] / st_a["played"])))
                mult_h.append(1.0 + 0.03 * ppg_diff)
                mult_a.append(1.0 - 0.03 * ppg_diff)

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
                mult_h.append(1.0 + 0.035 * h2h_edge)
                mult_a.append(1.0 - 0.035 * h2h_edge)

            # Squad availability, official lineup rotation, & rest fatigue
            mult_h.append(_availability_penalty(avail_h))
            mult_a.append(_availability_penalty(avail_a))

            rot_mult_h, rot_cnt_h = _detect_lineup_rotation(conn, mid, m["home_id"])
            rot_mult_a, rot_cnt_a = _detect_lineup_rotation(conn, mid, m["away_id"])
            mult_h.append(rot_mult_h)
            mult_a.append(rot_mult_a)

            ko_dt = _parse_dt(m["kickoff_utc"])
            rest_h = (ko_dt - _parse_dt(hf["last_date"])).days if hf["last_date"] else None
            rest_a = (ko_dt - _parse_dt(af["last_date"])).days if af["last_date"] else None
            if rest_h is not None and 0 < rest_h < 3:
                mult_h.append(0.96)
            if rest_a is not None and 0 < rest_a < 3:
                mult_a.append(0.96)

            # --- LAYER 2: Qualitative Research (use Gemini LLM only on upcoming/live matches to save quota!) ---
            qual = analyze_qualitative(
                {"home_name": m["home_name"], "away_name": m["away_name"], "competition_name": comp_name},
                home_news,
                away_news,
                {a["player_name"] for a in avail_h},
                {a["player_name"] for a in avail_a},
                allow_llm=(m["status"] != "FINISHED"),
            )
            mult_h.append(qual.home_lambda_mult)
            mult_a.append(qual.away_lambda_mult)

            conclusion_context = dict(
                home_name=m['home_name'], away_name=m['away_name'], comp_name=comp_name,
                home_form_pts=hf['pts'], away_form_pts=af['pts'],
                home_rank=st_h['rank'] if st_h else None, away_rank=st_a['rank'] if st_a else None,
                key_qual_note=_clean_qual_note(qual.factors[0].summary) if qual.factors else None,
            )
            from model.confidence import collect_evidence, data_ready
            # ponytail: official starters + fitted teams + full form; no unverified injury signal.
            lineup_rows = conn.execute('SELECT * FROM lineups WHERE match_id=?', (mid,)).fetchall()
            ready = data_ready(lineup_rows, [m['home_id'], m['away_id']], as_of.isoformat(),
                               [hf['count'], af['count']], [hp is not None, ap is not None])
            numeric_inputs['confidence_policy'] = dict(version=1, data_ready=ready, evidence=None,
                                                       fitted_teams=[hk, ak], cohort=version)
            output = predict_snapshot(numeric_inputs, conclusion_context)
            if ready and max(output['percentages']) >= 70:
                numeric_inputs['confidence_policy']['evidence'] = collect_evidence(
                    conn, as_of.isoformat(), comp_code,
                    MODEL_SOURCE + ('+gemini' if qual.used_llm else '+nlp'), max(output['percentages']),
                    cohort=version, temperature=numeric_inputs['temperature'])
                output = predict_snapshot(numeric_inputs, conclusion_context)
            lam_h, lam_a = output['lambda_home'], output['lambda_away']
            p_home, p_draw, p_away = output['percentages']
            top_scores, conf = output['top_scores'], output['confidence']
            ko_h, ko_a = output['knockout']

            # --- Assemble 3-6 Transparent Cited Factors ---
            factors: list[dict[str, Any]] = []

            elo_diff = round(eh - ea)
            if abs(elo_diff) >= 35:
                better_side = "home" if elo_diff > 0 else "away"
                better_name = m["home_name"] if elo_diff > 0 else m["away_name"]
                imp = "besar" if abs(elo_diff) >= 135 else ("sedang" if abs(elo_diff) >= 75 else "kecil")
                factors.append(
                    {
                        "team": better_side,
                        "direction": "up",
                        "category": "strength",
                        "summary": f"{better_name} unggul kualitas skuad & rating Elo ({round(eh)} vs {round(ea)}; proyeksi gol {lam_h:.2f}–{lam_a:.2f})",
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
                        "summary": f"Atmosfer kandang {m['venue'] or m['home_short']} menjadi pembeda di tengah kekuatan Elo yang seimbang ({round(eh)} vs {round(ea)})",
                        "impact": "sedang" if comp_code in UEFA_COMPS else "kecil",
                        "delta_pct": 5.5 if comp_code in UEFA_COMPS else 4.0,
                        "source_name": "Model Dixon-Coles H/A",
                        "source_url": None,
                        "source_date": now_iso[:10],
                    }
                )

            if hf["count"] >= 3 and af["count"] >= 3:
                score_h = (hf["pts"] or 0) + (hf["pae"] * 1.5) + (hf["gf_avg"] or 0)
                score_a = (af["pts"] or 0) + (af["pae"] * 1.5) + (af["gf_avg"] or 0)
                if abs(score_h - score_a) >= 1.2:
                    better_f = "home" if score_h >= score_a else "away"
                    bname = m["home_name"] if better_f == "home" else m["away_name"]
                    bf = hf if better_f == "home" else af
                    of = af if better_f == "home" else hf
                    xg_txt = f", xG {bf['xg_for_avg']:.1f}/laga" if bf["xg_for_avg"] is not None else ""
                    factors.append(
                        {
                            "team": better_f,
                            "direction": "up",
                            "category": "form",
                            "summary": f"Performa 5 laga (disesuaikan kekuatan lawan) memihak {bname}: {bf['seq']} ({bf['pts']} vs {of['pts']} poin, {bf['gf_avg']:.1f} gol/laga{xg_txt})",
                            "impact": "sedang" if abs((bf["pts"] or 0) - (of["pts"] or 0)) >= 4 else "kecil",
                            "delta_pct": round(min(7.0, abs(score_h - score_a) * 0.6), 1),
                            "source_name": "Analisis 5 Laga & Kekuatan Lawan",
                            "source_url": None,
                            "source_date": now_iso[:10],
                        }
                    )

            if m["status"] != "FINISHED" and st_h and st_a:
                rdiff = st_a["rank"] - st_h["rank"]
                if abs(rdiff) >= 4:
                    side_s = "home" if rdiff > 0 else "away"
                    tname = m["home_name"] if side_s == "home" else m["away_name"]
                    factors.append(
                        {
                            "team": side_s,
                            "direction": "up",
                            "category": "motivation",
                            "summary": f"{tname} lebih konsisten di klasemen {comp_name} (#{st_h['rank']} vs #{st_a['rank']}, selisih {abs(st_h['points'] - st_a['points'])} poin)",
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

            for side_rot, rot_mult, rot_cnt, tname in (
                ("home", rot_mult_h, rot_cnt_h, m["home_name"]),
                ("away", rot_mult_a, rot_cnt_a, m["away_name"]),
            ):
                if rot_mult < 1.0:
                    factors.append(
                        {
                            "team": side_rot,
                            "direction": "down",
                            "category": "tactical",
                            "summary": f"Rotasi pada lineup resmi {tname}: {rot_cnt} starter laga sebelumnya digantikan",
                            "impact": "sedang" if rot_mult <= 0.96 else "kecil",
                            "delta_pct": round((rot_mult - 1.0) * 100.0, 1),
                            "source_name": "Analisis Lineup Resmi",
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

            for qf in qual.factors:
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

            while len(factors) < 3:
                if len(factors) == 1:
                    factors.append(
                        {
                            "team": "both",
                            "direction": "neutral",
                            "category": "goals",
                            "summary": f"Proyeksi ekspektasi gol kandang/tandang: {m['home_short']} {lam_h:.2f} vs {m['away_short']} {lam_a:.2f}",
                            "impact": "kecil",
                            "delta_pct": 0.0,
                            "source_name": "Model Dixon-Coles H/A",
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
                            "summary": f"Faktor kandang memberi tambahan dorongan serangan untuk {m['home_name']} di {comp_name}",
                            "impact": "kecil",
                            "delta_pct": 3.5,
                            "source_name": "Model Dixon-Coles",
                            "source_url": None,
                            "source_date": now_iso[:10],
                        }
                    )
            factors = factors[:6]

            conclusion = output['conclusion']

            completed_at = utc_now()
            if completed_at >= ko_dt:
                continue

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
                    MODEL_SOURCE + ("+gemini" if qual.used_llm else "+nlp"),
                    completed_at.isoformat(),
                ),
            )
            pred_id = cur.lastrowid
            archive_prediction(conn, pred_id, {
                'schema_version': 1, 'numeric': numeric_inputs, 'conclusion': conclusion_context,
                'expected': output, 'qualitative': qual.model_dump(),
                'fitted_state': {'elo': vars(elo_cur), 'dc_by_comp': {c: asdict(dc) for c, dc in dc_by_comp.items()}},
                'features': {'match': dict(m), 'home_form_rows': home_form_rows, 'away_form_rows': away_form_rows,
                             'home_standing': st_h, 'away_standing': st_a, 'home_news': home_news, 'away_news': away_news,
                             'h2h_rows': [dict(r) for r in h2h_rows], 'availability': [avail_h, avail_a],
                             'rotation': [rot_mult_h, rot_cnt_h, rot_mult_a, rot_cnt_a], 'rest_days': [rest_h, rest_a],
                             'lineups': [dict(r) for r in conn.execute('SELECT * FROM lineups WHERE match_id=?', (mid,))]},
                'provenance': {**provenance(), 'created_at': completed_at.isoformat(),
                               'as_of': as_of.isoformat(), 'state_cutoff': state_key,
                               'dc_sources': [hp_src, ap_src], 'model_source': MODEL_SOURCE,
                               'history_count': sum(h['date'] < state_key for h in all_hist),
                               'history_sha256': hashlib.sha256(json.dumps([h for h in all_hist if h['date'] < state_key], sort_keys=True).encode()).hexdigest(),
                               'fit_config': {'window': 850, 'minimum': 40, 'xi': .0022, 'l2_reg': .10}},
            })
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
