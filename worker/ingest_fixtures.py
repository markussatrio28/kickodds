"""Ingest fixtures (today -3d to +7d), standings, last-5 form, and H2H for all 8 competitions."""

from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta, timezone
from typing import Any

from config import COMPETITIONS, is_whitelisted_url, utc_now
from db import get_conn, init_db, log_pipeline_run, upsert_team
from sources.espn import EspnClient
from sources.openfootball import load_historical_matches, normalize_team_name


def _upsert_match(conn, m: dict[str, Any]) -> None:
    now = utc_now().isoformat()
    identity = ("home_id", "away_id", "season", "competition_code", "kickoff_utc")
    previous = conn.execute("SELECT * FROM matches WHERE id=?", (m["id"],)).fetchone()
    corrected = previous is not None and any(previous[k] != m[k] for k in identity)
    ext_ids = dict(m.get("ext_ids") or {})
    previous_ext = json.loads(previous["ext_ids"] or "{}") if previous else {}
    if corrected:
        ext_ids["prediction_valid_after"] = now
    elif previous_ext.get("prediction_valid_after"):
        ext_ids["prediction_valid_after"] = previous_ext["prediction_valid_after"]
    conn.execute(
        """
        INSERT INTO matches (
          id, competition_code, season, matchday, stage, home_id, away_id,
          kickoff_utc, venue, city, referee, status, home_score, away_score,
          leg, agg_home, agg_away, ext_ids, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(id) DO UPDATE SET
          home_id=excluded.home_id, away_id=excluded.away_id,
          season=excluded.season, competition_code=excluded.competition_code,
          matchday=COALESCE(excluded.matchday, matches.matchday),
          stage=COALESCE(excluded.stage, matches.stage),
          kickoff_utc=excluded.kickoff_utc,
          venue=COALESCE(excluded.venue, matches.venue),
          city=COALESCE(excluded.city, matches.city),
          referee=COALESCE(excluded.referee, matches.referee),
          status=CASE
            WHEN excluded.status IN ('LIVE','FINISHED','POSTPONED') THEN excluded.status
            WHEN matches.status = 'LINEUP_READY' AND excluded.status = 'SCHEDULED' THEN 'LINEUP_READY'
            ELSE excluded.status
          END,
          home_score=COALESCE(excluded.home_score, matches.home_score),
          away_score=COALESCE(excluded.away_score, matches.away_score),
          leg=COALESCE(excluded.leg, matches.leg),
          agg_home=COALESCE(excluded.agg_home, matches.agg_home),
          agg_away=COALESCE(excluded.agg_away, matches.agg_away),
          ext_ids=excluded.ext_ids,
          updated_at=excluded.updated_at
        """,
        (
            m["id"],
            m["competition_code"],
            m["season"],
            m.get("matchday"),
            m.get("stage"),
            m["home_id"],
            m["away_id"],
            m["kickoff_utc"],
            m.get("venue"),
            m.get("city"),
            m.get("referee"),
            m["status"],
            m.get("home_score"),
            m.get("away_score"),
            m.get("leg"),
            m.get("agg_home"),
            m.get("agg_away"),
            json.dumps(ext_ids),
            now,
        ),
    )

    if corrected:
        conn.execute(
            "UPDATE matches SET status=?, home_score=?, away_score=?, venue=?, city=?, referee=?, leg=?, agg_home=?, agg_away=? WHERE id=?",
            (m["status"], m.get("home_score"), m.get("away_score"), m.get("venue"), m.get("city"), m.get("referee"), m.get("leg"), m.get("agg_home"), m.get("agg_away"), m["id"]),
        )
        # Preserve prediction archive, but never expose it as current after identity correction.
        conn.execute("DELETE FROM evaluations WHERE match_id=?", (m["id"],))
        conn.execute("UPDATE predictions SET is_latest=0 WHERE match_id=?", (m["id"],))
        conn.execute("DELETE FROM lineups WHERE match_id=?", (m["id"],))
        conn.execute("DELETE FROM head_to_head WHERE match_id=?", (m["id"],))
        conn.execute("DELETE FROM team_form WHERE match_ref=?", (m["id"],))


def _fetch_summary_task(espn_slug: str, event_id: str, match_id: str, client: EspnClient | None = None) -> tuple[str, dict[str, Any] | None]:
    c = client or EspnClient(timeout=25.0)
    try:
        return match_id, c.fetch_match_summary(espn_slug, event_id)
    finally:
        if client is None:
            c.close()


def _valid_h2h(past: dict[str, Any], target: dict[str, Any]) -> bool:
    """Date-only history cannot prove order within target's calendar day."""
    event_id = str(past.get("id") or past.get("event_id") or "")
    if event_id and event_id == str(target["id"]).removeprefix("espn_"):
        return False
    raw = past.get("kickoff_utc") or past.get("past_date") or past.get("date")
    if not raw:
        return False
    cutoff = datetime.fromisoformat(target["kickoff_utc"].replace("Z", "+00:00"))
    if len(raw) == 10:
        return raw < cutoff.date().isoformat()
    try:
        dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        return dt.tzinfo is not None and dt < cutoff
    except ValueError:
        return False


def _populate_historical_h2h(conn, extra_matches: list[dict[str, Any]] | None = None) -> int:
    """Fill head_to_head from 3-season OpenFootball + 2025-27 ESPN history."""
    hist = load_historical_matches(include_extra_euro=True) + (extra_matches or [])
    if not hist:
        return 0

    pair_index: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for hm in hist:
        k = tuple(sorted([hm["home_key"], hm["away_key"]]))
        pair_index.setdefault(k, []).append(hm)

    rows = conn.execute(
        """
        SELECT m.id, m.kickoff_utc, th.name AS home_name, ta.name AS away_name
        FROM matches m
        JOIN teams th ON th.id = m.home_id
        JOIN teams ta ON ta.id = m.away_id
        """
    ).fetchall()

    inserted = 0
    for r in rows:
        hk = normalize_team_name(r["home_name"])
        ak = normalize_team_name(r["away_name"])
        k = tuple(sorted([hk, ak]))
        past = [pm for pm in pair_index.get(k, []) if _valid_h2h(pm, r)]
        past.sort(key=lambda pm: pm.get("kickoff_utc") or pm["date"])
        for pm in past[-6:]:
            pdate = pm.get("kickoff_utc") or pm["date"]
            try:
                cur = conn.execute(
                    """
                    INSERT OR IGNORE INTO head_to_head
                      (match_id, past_date, competition_name, home_team, away_team, home_score, away_score)
                    SELECT ?, ?, ?, ?, ?, ?, ?
                    WHERE NOT EXISTS (
                      SELECT 1 FROM head_to_head
                      WHERE match_id = ? AND home_team = ? AND away_team = ?
                        AND abs(julianday(past_date) - julianday(?)) < 1e-6
                    )
                    """,
                    (
                        r["id"],
                        pdate,
                        pm["competition_code"],
                        pm["home"],
                        pm["away"],
                        pm["home_goals"],
                        pm["away_goals"],
                        r["id"],
                        pm["home"],
                        pm["away"],
                        pdate,
                    ),
                )
                inserted += cur.rowcount
            except Exception:
                pass
    return inserted


def run(days_back: int = 3, days_ahead: int = 7, fixtures_only: bool = False) -> dict[str, int]:
    init_db()
    espn = EspnClient()
    total_matches = 0
    total_standings = 0
    all_matches: list[dict[str, Any]] = []

    try:
        with get_conn() as conn:
            for comp in COMPETITIONS:
                code = comp["code"]
                teams, matches = espn.fetch_scoreboard_window(code, days_back=days_back, days_ahead=days_ahead)
                for t in teams:
                    upsert_team(conn, t)
                for m in matches:
                    _upsert_match(conn, m)
                    all_matches.append(m)
                total_matches += len(matches)

                if fixtures_only:
                    continue
                st_teams, st_rows = espn.fetch_standings(code)
                for t in st_teams:
                    upsert_team(conn, t)
                now = utc_now().isoformat()
                for s in st_rows:
                    conn.execute(
                        """
                        INSERT INTO standings
                          (competition_code, season, team_id, rank, played, won, drawn, lost, gf, ga, gd, points, form, note, updated_at)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        ON CONFLICT(competition_code, season, team_id) DO UPDATE SET
                          rank=excluded.rank, played=excluded.played, won=excluded.won,
                          drawn=excluded.drawn, lost=excluded.lost, gf=excluded.gf,
                          ga=excluded.ga, gd=excluded.gd, points=excluded.points,
                          form=excluded.form, note=excluded.note, updated_at=excluded.updated_at
                        """,
                        (
                            s["competition_code"], s["season"], s["team_id"], s["rank"],
                            s["played"], s["won"], s["drawn"], s["lost"],
                            s["gf"], s["ga"], s["gd"], s["points"],
                            s.get("form"), s.get("note"), now,
                        ),
                    )
                total_standings += len(st_rows)
                print(f"[fixtures] {code}: {len(matches)} matches, {len(st_rows)} standings rows")

        if fixtures_only:
            with get_conn() as conn:
                log_pipeline_run(conn, "ingest_fixtures", "OK", f"fixtures_only; matches={total_matches}; coverage={len(COMPETITIONS)} competitions; failures=0")
            return {"matches": total_matches, "standings": 0, "forms": 0, "lineups": 0}

        # Fetch detailed match summaries concurrently (last 5 form, lineups, referee, H2H)
        summaries: dict[str, dict[str, Any]] = {}
        tasks = [
            (m["ext_ids"]["espn_slug"], m["ext_ids"]["espn"], m["id"])
            for m in all_matches
            if m.get("ext_ids", {}).get("espn")
        ]
        with ThreadPoolExecutor(max_workers=8) as pool:
            futs = [pool.submit(_fetch_summary_task, slug, eid, mid, client=espn) for slug, eid, mid in tasks]
            for fut in as_completed(futs):
                mid, res = fut.result()
                if res:
                    summaries[mid] = res

        forms_saved = 0
        lineups_saved = 0
        with get_conn() as conn:
            now = utc_now().isoformat()
            for mid, s in summaries.items():
                if s.get("venue") or s.get("referee"):
                    conn.execute(
                        """
                        UPDATE matches
                        SET venue = COALESCE(?, venue),
                            city = COALESCE(?, city),
                            referee = COALESCE(?, referee),
                            updated_at = ?
                        WHERE id = ?
                        """,
                        (s.get("venue"), s.get("city"), s.get("referee"), now, mid),
                    )

                match_xg = s.get("match_xg") or {}
                for tid_x, (xgf, xga) in match_xg.items():
                    conn.execute(
                        "UPDATE team_form SET xg_for=?, xg_against=? WHERE team_id=? AND match_ref=?",
                        (xgf, xga, tid_x, mid),
                    )

                for f in s.get("forms") or []:
                    # Ensure team exists before inserting FK
                    exists = conn.execute("SELECT 1 FROM teams WHERE id = ?", (f["team_id"],)).fetchone()
                    if not exists:
                        continue
                    xgf, xga = (None, None)
                    if f["match_ref"] == mid and f["team_id"] in match_xg:
                        xgf, xga = match_xg[f["team_id"]]
                    conn.execute(
                        """
                        INSERT INTO team_form
                          (team_id, match_ref, match_date, opponent_name, opponent_abbr, competition_name, is_home, gf, ga, xg_for, xg_against, result)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        ON CONFLICT(team_id, match_ref) DO UPDATE SET
                          gf=excluded.gf, ga=excluded.ga,
                          xg_for=COALESCE(excluded.xg_for, team_form.xg_for),
                          xg_against=COALESCE(excluded.xg_against, team_form.xg_against),
                          result=excluded.result
                        """,
                        (
                            f["team_id"], f["match_ref"], f["match_date"],
                            f["opponent_name"], f.get("opponent_abbr"),
                            f.get("competition_name"), 1 if f["is_home"] else 0,
                            f["gf"], f["ga"], xgf, xga, f["result"],
                        ),
                    )
                    forms_saved += 1

                for h in s.get("h2h") or []:
                    conn.execute(
                        """
                        INSERT OR IGNORE INTO head_to_head
                          (match_id, past_date, competition_name, home_team, away_team, home_score, away_score)
                        SELECT ?, ?, ?, ?, ?, ?, ?
                        WHERE NOT EXISTS (
                          SELECT 1 FROM head_to_head
                          WHERE match_id = ? AND home_team = ? AND away_team = ?
                            AND abs(julianday(past_date) - julianday(?)) < 1e-6
                        )
                        """,
                        (
                            mid, h["past_date"], h.get("competition_name"),
                            h["home_team"], h["away_team"], h["home_score"], h["away_score"],
                            mid, h["home_team"], h["away_team"], h["past_date"],
                        ),
                    )

                for lu in s.get("lineups") or []:
                    exists = conn.execute("SELECT 1 FROM teams WHERE id = ?", (lu["team_id"],)).fetchone()
                    if not exists:
                        continue
                    conn.execute(
                        """
                        INSERT INTO lineups (match_id, team_id, formation, players, is_official, updated_at)
                        VALUES (?, ?, ?, ?, ?, ?)
                        ON CONFLICT(match_id, team_id) DO UPDATE SET
                          formation=COALESCE(excluded.formation, lineups.formation),
                          players=CASE WHEN excluded.is_official = 1 OR lineups.is_official = 0 THEN excluded.players ELSE lineups.players END,
                          is_official=MAX(lineups.is_official, excluded.is_official),
                          updated_at=excluded.updated_at
                        """,
                        (
                            mid, lu["team_id"], lu.get("formation"),
                            json.dumps(lu["players"]), 1 if lu["is_official"] else 0, now,
                        ),
                    )
                    if lu["is_official"]:
                        conn.execute(
                            "UPDATE matches SET status='LINEUP_READY' WHERE id=? AND status='SCHEDULED'",
                            (mid,),
                        )
                    lineups_saved += 1

                for art in s.get("news") or []:
                    ok, dom, label = is_whitelisted_url(art["url"])
                    if not ok:
                        continue
                    conn.execute(
                        """
                        INSERT OR IGNORE INTO news (url, domain, source_name, title, summary, published_at, team_ids, competition_codes)
                        VALUES (?, ?, ?, ?, ?, ?, '[]', '[]')
                        """,
                        (art["url"], dom, label, art["title"], art["summary"], art["published_at"]),
                    )

            season_hist = espn.fetch_season_completed_matches(refresh_current_month=True)
            h2h_hist = _populate_historical_h2h(conn, extra_matches=season_hist)

            # Enrich missing shot-based xG on team_form for teams playing in upcoming matches (capped at 45 fast calls)
            missing_xg_rows = conn.execute(
                """
                SELECT DISTINCT tf.match_ref, m.competition_code
                FROM team_form tf
                JOIN matches m ON (m.home_id = tf.team_id OR m.away_id = tf.team_id)
                WHERE m.status IN ('SCHEDULED', 'LINEUP_READY')
                  AND tf.xg_for IS NULL
                  AND tf.match_ref LIKE 'espn_%'
                ORDER BY tf.match_date DESC
                LIMIT 45
                """
            ).fetchall()

        xg_filled = 0
        if missing_xg_rows:
            from config import COMP_BY_CODE

            xg_tasks = []
            for mr in missing_xg_rows:
                if mr["match_ref"] in summaries:
                    continue
                eid = mr["match_ref"].replace("espn_", "")
                slug = COMP_BY_CODE[mr["competition_code"]]["espn_slug"]
                xg_tasks.append((slug, eid, mr["match_ref"]))

            with ThreadPoolExecutor(max_workers=8) as pool:
                futs = [pool.submit(_fetch_summary_task, sl, eid, mref, client=espn) for sl, eid, mref in xg_tasks]
                xg_results = [fut.result() for fut in as_completed(futs)]

            with get_conn() as conn:
                for mref, s in xg_results:
                    if not s:
                        continue
                    for tid_x, (xgf, xga) in (s.get("match_xg") or {}).items():
                        cur = conn.execute(
                            "UPDATE team_form SET xg_for=?, xg_against=? WHERE team_id=? AND match_ref=?",
                            (xgf, xga, tid_x, mref),
                        )
                        xg_filled += cur.rowcount

        with get_conn() as conn:
            details = f"matches={total_matches}, standings={total_standings}, summaries={len(summaries)}, forms={forms_saved}, xg_filled={xg_filled}, lineups={lineups_saved}, h2h_hist={h2h_hist}"
            log_pipeline_run(conn, "ingest_fixtures", "OK", details)
            print(f"[fixtures] DONE: {details}")
            return {
                "matches": total_matches,
                "standings": total_standings,
                "forms": forms_saved,
                "lineups": lineups_saved,
            }
    except Exception as exc:
        with get_conn() as conn:
            log_pipeline_run(conn, "ingest_fixtures", "ERROR", f"incomplete snapshot; {type(exc).__name__}: {exc}")
        raise
    finally:
        espn.close()


if __name__ == "__main__":
    run()
