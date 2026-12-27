"""Ingest whitelist football news, availability/injuries, and predicted/official lineups."""

from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import timedelta
from typing import Any

from config import COMPETITIONS, is_whitelisted_url, utc_now
from db import get_conn, init_db, log_pipeline_run
from sources.espn import EspnClient
from sources.fpl import FPL_SOURCE, fetch_fpl_availability
from sources.rss import fetch_rss_articles, tag_article_teams

def _extract_availability_from_news(conn, article: dict[str, Any], team_ids: list[str]) -> int:
    # ponytail: news has no verified roster/status; add structured snapshots before enabling writes.
    return 0


def _fetch_predicted_lineup_task(espn_slug: str, team_espn_id: str, match_id: str) -> tuple[str, dict[str, Any] | None]:
    c = EspnClient(timeout=25.0)
    try:
        return match_id, c.fetch_team_last_lineup(espn_slug, team_espn_id)
    finally:
        c.close()


def refresh_lineups(only_imminent: bool = False) -> int:
    """Refresh official lineups for imminent matches (KO-75m..KO) or predicted lineups for upcoming 72h matches."""
    now = utc_now()
    with get_conn() as conn:
        if only_imminent:
            lo = now.isoformat()
            hi = (now + timedelta(minutes=80)).isoformat()
            rows = conn.execute(
                """
                SELECT m.id, m.ext_ids, m.home_id, m.away_id
                FROM matches m
                WHERE m.status IN ('SCHEDULED', 'LINEUP_READY')
                  AND m.kickoff_utc BETWEEN ? AND ?
                """,
                (lo, hi),
            ).fetchall()
        else:
            lo = now.isoformat()
            hi = (now + timedelta(hours=72)).isoformat()
            rows = conn.execute(
                """
                SELECT m.id, m.ext_ids, m.home_id, m.away_id,
                       th.ext_ids AS home_ext, ta.ext_ids AS away_ext
                FROM matches m
                JOIN teams th ON th.id = m.home_id
                JOIN teams ta ON ta.id = m.away_id
                WHERE m.status = 'SCHEDULED'
                  AND m.kickoff_utc BETWEEN ? AND ?
                """,
                (lo, hi),
            ).fetchall()

    if not rows:
        return 0

    updated = 0
    if only_imminent:
        espn = EspnClient(timeout=25.0)
        try:
            with get_conn() as conn:
                ts = utc_now().isoformat()
                for r in rows:
                    ext = json.loads(r["ext_ids"] or "{}")
                    if not ext.get("espn") or not ext.get("espn_slug"):
                        continue
                    s = espn.fetch_match_summary(ext["espn_slug"], ext["espn"])
                    if not s:
                        continue
                    for lu in s.get("lineups") or []:
                        if lu["team_id"] not in (r["home_id"], r["away_id"]):
                            continue
                        conn.execute(
                            """
                            INSERT INTO lineups (match_id, team_id, formation, players, is_official, updated_at)
                            VALUES (?, ?, ?, ?, ?, ?)
                            ON CONFLICT(match_id, team_id) DO UPDATE SET
                              formation=COALESCE(excluded.formation, lineups.formation),
                              players=CASE WHEN excluded.is_official=1 OR lineups.is_official=0 THEN excluded.players ELSE lineups.players END,
                              is_official=MAX(lineups.is_official, excluded.is_official),
                              updated_at=excluded.updated_at
                            """,
                            (
                                r["id"], lu["team_id"], lu.get("formation"),
                                json.dumps(lu["players"]), 1 if lu["is_official"] else 0, ts,
                            ),
                        )
                        if lu["is_official"]:
                            conn.execute(
                                "UPDATE matches SET status='LINEUP_READY' WHERE id=? AND status='SCHEDULED'",
                                (r["id"],),
                            )
                            updated += 1
        finally:
            espn.close()
        return updated

    # Predicted lineups for upcoming 72h matches that lack any lineup yet
    tasks = []
    with get_conn() as conn:
        for r in rows[:25]:
            ext = json.loads(r["ext_ids"] or "{}")
            slug = ext.get("espn_slug")
            if not slug:
                continue
            for tid, text_json in [(r["home_id"], r["home_ext"]), (r["away_id"], r["away_ext"])]:
                exists = conn.execute(
                    "SELECT 1 FROM lineups WHERE match_id=? AND team_id=?",
                    (r["id"], tid),
                ).fetchone()
                if exists:
                    continue
                te = json.loads(text_json or "{}").get("espn")
                if te:
                    tasks.append((slug, te, r["id"]))

    if not tasks:
        return 0

    results = []
    with ThreadPoolExecutor(max_workers=6) as pool:
        futs = [pool.submit(_fetch_predicted_lineup_task, slug, te, mid) for slug, te, mid in tasks]
        for fut in as_completed(futs):
            mid, lu = fut.result()
            if lu:
                results.append((mid, lu))

    with get_conn() as conn:
        ts = utc_now().isoformat()
        for mid, lu in results:
            conn.execute(
                """
                INSERT OR IGNORE INTO lineups (match_id, team_id, formation, players, is_official, updated_at)
                VALUES (?, ?, ?, ?, 0, ?)
                """,
                (mid, lu["team_id"], lu.get("formation"), json.dumps(lu["players"]), ts),
            )
            updated += 1
    return updated


def _run(only_lineups: bool = False) -> dict[str, int]:
    init_db()
    if only_lineups:
        lu_cnt = refresh_lineups(only_imminent=True)
        with get_conn() as conn:
            log_pipeline_run(conn, "lineups", "OK", f"official_lineups_updated={lu_cnt}")
        print(f"[lineups] DONE: official={lu_cnt}")
        return {"lineups": lu_cnt}

    # 1. Fetch RSS whitelist feeds + ESPN league news
    articles = fetch_rss_articles(max_per_feed=35)
    espn = EspnClient(timeout=25.0)
    try:
        for comp in COMPETITIONS:
            for a in espn.fetch_league_news(comp["code"]):
                ok, dom, label = is_whitelisted_url(a["url"])
                if ok:
                    articles.append(
                        {
                            "url": a["url"],
                            "domain": dom,
                            "source_name": label,
                            "title": a["title"],
                            "summary": a["summary"],
                            "published_at": a["published_at"],
                            "competition_code": comp["code"],
                        }
                    )
    finally:
        espn.close()

    news_saved = 0
    avail_saved = 0
    with get_conn() as conn:
        teams = [dict(r) for r in conn.execute("SELECT id, name, short_name FROM teams").fetchall()]
        # Re-tag existing untagged news too
        for art in articles:
            # Allow both direct whitelisted URLs AND Google News RSS items already verified by <source url> whitelist
            ok, dom, label = is_whitelisted_url(art["url"])
            if not ok:
                dom_cand = art.get("domain") or ""
                ok2, dom, label = is_whitelisted_url(f"https://{dom_cand}/") if dom_cand else (False, "", "")
                if not ok2:
                    continue
            tids = tag_article_teams(art, teams)
            comp_codes = [art["competition_code"]] if art.get("competition_code") else []
            conn.execute(
                """
                INSERT INTO news (url, domain, source_name, title, summary, published_at, team_ids, competition_codes)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(url) DO UPDATE SET
                  team_ids=CASE WHEN excluded.team_ids != '[]' THEN excluded.team_ids ELSE news.team_ids END,
                  competition_codes=CASE WHEN excluded.competition_codes != '[]' THEN excluded.competition_codes ELSE news.competition_codes END
                """,
                (
                    art["url"], dom, label, art["title"], art.get("summary") or "",
                    art["published_at"], json.dumps(tids), json.dumps(comp_codes),
                ),
            )
            news_saved += 1
            avail_saved += _extract_availability_from_news(conn, art, tids)

        # Also tag any news inserted earlier during fixture summary ingestion
        untagged = conn.execute("SELECT id, title, summary, url, source_name FROM news WHERE team_ids = '[]'").fetchall()
        for row in untagged:
            tids = tag_article_teams(dict(row), teams)
            if tids:
                conn.execute("UPDATE news SET team_ids = ? WHERE id = ?", (json.dumps(tids), row["id"]))
                avail_saved += _extract_availability_from_news(conn, dict(row), tids)

    if any(c.get("code") == "EPL" for c in COMPETITIONS):
        try:
            fpl_rows = fetch_fpl_availability(teams)
        except Exception as exc:
            print(f"[squads_news] FPL availability warning: {exc}")
            fpl_rows = None
        if fpl_rows is not None:
            active_keys = {(r["team_id"], r["player_name"]) for r in fpl_rows}
            with get_conn() as conn:
                existing = conn.execute(
                    "SELECT team_id, player_name FROM availability WHERE source = ?",
                    (FPL_SOURCE,),
                ).fetchall()
                for er in existing:
                    if (er["team_id"], er["player_name"]) not in active_keys:
                        conn.execute(
                            "DELETE FROM availability WHERE team_id = ? AND player_name = ? AND source = ?",
                            (er["team_id"], er["player_name"], FPL_SOURCE),
                        )
                for r in fpl_rows:
                    conn.execute(
                        """
                        INSERT INTO availability (team_id, player_name, type, detail, importance, source, source_url, updated_at)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                        ON CONFLICT(team_id, player_name) DO UPDATE SET
                          type=excluded.type,
                          detail=excluded.detail,
                          importance=excluded.importance,
                          source=excluded.source,
                          source_url=excluded.source_url,
                          updated_at=excluded.updated_at
                        """,
                        (
                            r["team_id"], r["player_name"], r["type"], r["detail"],
                            r["importance"], r["source"], r["source_url"], r["updated_at"],
                        ),
                    )
                avail_saved += len(fpl_rows)

    lu_cnt = refresh_lineups(only_imminent=True)
    lu_cnt += refresh_lineups(only_imminent=False)
    with get_conn() as conn:
        details = f"news={news_saved}, availability={avail_saved}, predicted_lineups={lu_cnt}"
        log_pipeline_run(conn, "ingest_squads_news", "OK", details)
    print(f"[squads_news] DONE: {details}")
    return {"news": news_saved, "availability": avail_saved, "lineups": lu_cnt}


def run(only_lineups: bool = False) -> dict[str, int]:
    try:
        return _run(only_lineups=only_lineups)
    except Exception as exc:
        with get_conn() as conn:
            log_pipeline_run(conn, "lineups" if only_lineups else "ingest_squads_news", "ERROR", f"incomplete snapshot; {type(exc).__name__}: {exc}")
        raise


if __name__ == "__main__":
    import sys

    run(only_lineups="--lineups-only" in sys.argv)
