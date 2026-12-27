"""Offline ingestion regressions; no production database or HTTP access."""
from __future__ import annotations

import json
import sqlite3
import sys
import unittest
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import ingest_fixtures as fixtures
import ingest_squads_news as squads
from db import SQLITE_SCHEMA, upsert_team
from sources.espn import EspnClient


class IngestionAuditTests(unittest.TestCase):
    def setUp(self):
        self.conn = sqlite3.connect(":memory:")
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript(SQLITE_SCHEMA)
        for code in ("EPL", "UCL"):
            self.conn.execute("INSERT INTO competitions(code,name,country,flag_code,espn_slug) VALUES(?,?,?,?,?)", (code, code, "X", "X", "eng.1"))
        for tid, name in (("a", "Arsenal"), ("b", "Chelsea"), ("c", "Liverpool")):
            upsert_team(self.conn, {"id": tid, "name": name})
        self.match = dict(id="espn_123", competition_code="EPL", season="2026-27", home_id="a", away_id="b", kickoff_utc="2026-12-02T20:00:00+00:00", status="SCHEDULED", ext_ids={"espn": "123", "espn_slug": "eng.1"})
        fixtures._upsert_match(self.conn, self.match)

    def tearDown(self):
        self.conn.close()

    @contextmanager
    def connection(self):
        with self.conn:
            yield self.conn

    def test_historical_h2h_rejects_target_same_date_and_future(self):
        def history(date, **extra):
            return dict(date=date, home_key="arsenal", away_key="chelsea", home="Arsenal", away="Chelsea", home_goals=1, away_goals=0, competition_code="EPL", **extra)
        history_rows = [history("2026-12-02"), history("2026-12-03"), history("2026-11-30", id="123"), history("2026-11-29"), history("2026-11-28", kickoff_utc="2026-11-28T18:30:00+00:00")]
        with patch.object(fixtures, "load_historical_matches", return_value=history_rows):
            fixtures._populate_historical_h2h(self.conn)
        dates = [r[0] for r in self.conn.execute("SELECT past_date FROM head_to_head ORDER BY past_date")]
        self.assertEqual(dates, ["2026-11-28T18:30:00+00:00", "2026-11-29"])

    def test_summary_h2h_keeps_original_event_identity_and_precision(self):
        client = EspnClient()
        self.addCleanup(client.close)
        events = [dict(id="123", gameDate="2026-12-02T19:00:00Z"), dict(id="124", gameDate="2026-12-02"), dict(id="125", gameDate="2026-12-03T00:00:00Z"), dict(id="126", gameDate="2026-11-01T18:00:00Z")]
        for ev in events:
            ev.update(homeTeamScore="1", awayTeamScore="0", homeTeamName="Arsenal", awayTeamName="Chelsea")
        data = dict(header=dict(id="123", competitions=[dict(date=self.match["kickoff_utc"])]), headToHeadGames=[dict(events=events)])
        with patch.object(client, "_get", return_value=data):
            summary = client.fetch_match_summary("eng.1", "123")
        self.assertEqual([h.get("event_id") for h in summary["h2h"]], ["126"])
        self.assertEqual(summary["h2h"][0]["past_date"], "2026-11-01T18:00:00+00:00")

    def test_news_never_creates_or_refreshes_unverified_availability(self):
        self.conn.execute("INSERT INTO availability(team_id,player_name,type,importance,source,updated_at) VALUES('a','Bukayo Saka','injury','key','BBC','2026-10-23')")
        before = [tuple(r) for r in self.conn.execute("SELECT * FROM availability")]
        for title in ("Bukayo Saka returns after hamstring injury", "Luis Enrique discusses injury", "Man United win red card appeal", "Lamine Yamal injury ahead of Chelsea"):
            article = dict(title=title, summary="Fit again", source_name="BBC", url="https://www.bbc.co.uk/sport/test", published_at="2026-10-23")
            self.assertEqual(squads._extract_availability_from_news(self.conn, article, ["a", "b"]), 0)
        self.assertEqual([tuple(r) for r in self.conn.execute("SELECT * FROM availability")], before)

    def test_summary_without_effective_injury_timestamp_is_not_availability(self):
        client = EspnClient()
        self.addCleanup(client.close)
        data = dict(injuries=[dict(team=dict(id="a"), injuries=[dict(athlete=dict(id="1", displayName="Bukayo Saka"), status="Out", date="2026-10-23")])])
        with patch.object(client, "_get", return_value=data):
            self.assertEqual(client.fetch_match_summary("eng.1", "123")["injuries"], [])

    def test_identity_correction_invalidates_derivatives_preserves_prediction_archive(self):
        mid = self.match["id"]
        self.conn.execute("INSERT INTO predictions(match_id,version,p_home,p_draw,p_away,lambda_home,lambda_away,confidence,conclusion,created_at) VALUES(?, 'H1',50,25,25,1.5,1,'Sedang','old','2026-12-01')", (mid,))
        self.conn.execute("INSERT INTO lineups(match_id,team_id,updated_at) VALUES(?, 'a','old')", (mid,))
        self.conn.execute("INSERT INTO head_to_head(match_id,past_date,home_team,away_team,home_score,away_score) VALUES(?,'2026-01-01','Arsenal','Chelsea',1,0)", (mid,))
        self.conn.execute("INSERT INTO team_form(team_id,match_ref,match_date,opponent_name,is_home,gf,ga,result) VALUES('a',?,'2026-12-02','Chelsea',1,1,0,'W')", (mid,))
        corrected = dict(self.match, home_id="c", season="2027-28", competition_code="UCL")
        fixtures._upsert_match(self.conn, corrected)
        row = self.conn.execute("SELECT * FROM matches WHERE id=?", (mid,)).fetchone()
        self.assertEqual((row["home_id"], row["season"], row["competition_code"]), ("c", "2027-28", "UCL"))
        for table, key in (("lineups", "match_id"), ("head_to_head", "match_id"), ("team_form", "match_ref")):
            self.assertEqual(self.conn.execute(f"SELECT COUNT(*) FROM {table} WHERE {key}=?", (mid,)).fetchone()[0], 0)
        pred = self.conn.execute("SELECT * FROM predictions").fetchone()
        self.assertEqual(pred["is_latest"], 0)
        self.assertEqual(pred["model_source"], "dixon-coles+nlp")
        self.assertIn("prediction_valid_after", json.loads(row["ext_ids"]))

    def test_espn_failure_raises_instead_of_empty_success(self):
        import httpx
        client = EspnClient()
        self.addCleanup(client.close)
        response = httpx.Response(503, request=httpx.Request("GET", "https://offline.invalid"))
        with patch.object(client.client, "get", return_value=response):
            with self.assertRaises(RuntimeError) as ctx:
                client.fetch_scoreboard_window("EPL", days_back=0, days_ahead=0)
        self.assertIn("HTTP 503", str(ctx.exception))

    def test_espn_retries_transient_503_before_succeeding(self):
        import httpx
        client = EspnClient(retry_backoff=0.0)
        self.addCleanup(client.close)
        req = httpx.Request("GET", "https://offline.invalid")
        resp_503 = httpx.Response(503, request=req)
        resp_200 = httpx.Response(200, json={"events": []}, request=req)
        with patch.object(client.client, "get", side_effect=[resp_503, resp_200]) as mocked_get:
            data = client._get("https://offline.invalid")
        self.assertEqual(data, {"events": []})
        self.assertEqual(mocked_get.call_count, 2)

    def test_espn_non_retryable_403_fails_fast_with_status_detail(self):
        import httpx
        client = EspnClient(retry_backoff=0.0)
        self.addCleanup(client.close)
        resp_403 = httpx.Response(403, request=httpx.Request("GET", "https://offline.invalid"))
        with patch.object(client.client, "get", return_value=resp_403) as mocked_get:
            with self.assertRaises(RuntimeError) as ctx:
                client._get("https://offline.invalid")
        self.assertIn("HTTP 403", str(ctx.exception))
        self.assertEqual(mocked_get.call_count, 1)

    def test_rss_partial_failure_never_returns_partial_snapshot(self):
        import httpx
        from sources import rss
        ok = httpx.Response(200, content=b"<rss><channel/></rss>")
        bad = httpx.Response(503)
        with patch.object(rss, "RSS_FEEDS", [("BBC", "bbc.co.uk", "https://offline.invalid/1"), ("BBC", "bbc.co.uk", "https://offline.invalid/2")]), patch.object(rss, "WHITELIST_GNEWS_QUERIES", []), patch.object(httpx.Client, "get", side_effect=[ok, bad]):
            with self.assertRaises(RuntimeError):
                rss.fetch_rss_articles()

    def test_fixture_failure_logs_error_and_propagates(self):
        with patch.object(fixtures, "init_db"), patch.object(fixtures, "get_conn", self.connection), patch.object(EspnClient, "fetch_scoreboard_window", side_effect=RuntimeError("source failed")):
            with self.assertRaises(RuntimeError):
                fixtures.run()
        row = self.conn.execute("SELECT status FROM pipeline_runs ORDER BY id DESC").fetchone()
        self.assertIsNotNone(row)
        self.assertEqual(row[0], "ERROR")

    def test_news_source_failure_logs_error_without_saving_partial_news(self):
        with patch.object(squads, "init_db"), patch.object(squads, "get_conn", self.connection), patch.object(squads, "fetch_rss_articles", side_effect=RuntimeError("incomplete RSS")):
            with self.assertRaises(RuntimeError):
                squads.run()
        row = self.conn.execute("SELECT status FROM pipeline_runs ORDER BY id DESC").fetchone()
        self.assertIsNotNone(row)
        self.assertEqual(row[0], "ERROR")
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM news").fetchone()[0], 0)

    def test_full_news_run_refreshes_imminent_before_predicted_lineups(self):
        with patch.object(squads, "init_db"), patch.object(squads, "get_conn", self.connection), patch.object(squads, "fetch_rss_articles", return_value=[]), patch.object(squads, "COMPETITIONS", []), patch.object(squads, "refresh_lineups", return_value=0) as refresh:
            squads.run()
        self.assertEqual(refresh.call_args_list, [unittest.mock.call(only_imminent=True), unittest.mock.call(only_imminent=False)])

    def test_correction_drops_old_scores_and_lineup_ready_status(self):
        self.conn.execute("UPDATE matches SET status='LINEUP_READY', home_score=2, away_score=1, referee='old', venue='old'")
        fixtures._upsert_match(self.conn, dict(self.match, away_id="c"))
        row = self.conn.execute("SELECT * FROM matches").fetchone()
        self.assertEqual(row["status"], "SCHEDULED")
        self.assertIsNone(row["home_score"])
        self.assertIsNone(row["referee"])
        self.assertIsNone(row["venue"])

    def test_fixtures_only_refreshes_scores_without_heavy_enrichment(self):
        import inspect
        self.assertIn("fixtures_only", inspect.signature(fixtures.run).parameters)
        result_match = dict(self.match, status="LIVE", home_score=2, away_score=1)
        with patch.object(fixtures, "init_db"), patch.object(fixtures, "get_conn", self.connection), patch.object(fixtures, "COMPETITIONS", [dict(code="EPL")]), patch.object(EspnClient, "fetch_scoreboard_window", return_value=([], [result_match])), patch.object(EspnClient, "fetch_standings") as standings, patch.object(EspnClient, "fetch_season_completed_matches") as history, patch.object(fixtures, "_fetch_summary_task") as summary:
            fixtures.run(days_back=0, days_ahead=1, fixtures_only=True)
        self.assertEqual(self.conn.execute("SELECT home_score FROM matches").fetchone()[0], 2)
        standings.assert_not_called()
        history.assert_not_called()
        summary.assert_not_called()
        self.assertEqual(self.conn.execute("SELECT status FROM pipeline_runs ORDER BY id DESC").fetchone()[0], "OK")

    def test_summary_task_reuses_caller_client_without_closing_it(self):
        import inspect
        self.assertIn("client", inspect.signature(fixtures._fetch_summary_task).parameters)
        client = EspnClient()
        self.addCleanup(client.close)
        with patch.object(client, "fetch_match_summary", return_value={"forms": []}) as fetch, patch.object(client, "close") as close, patch.object(fixtures, "EspnClient") as factory:
            self.assertEqual(fixtures._fetch_summary_task("eng.1", "123", "espn_123", client=client), ("espn_123", {"forms": []}))
        fetch.assert_called_once_with("eng.1", "123")
        close.assert_not_called()
        factory.assert_not_called()

    def test_season_history_preserves_cached_event_id_and_kickoff(self):
        import tempfile
        from sources import espn as source
        client = EspnClient()
        self.addCleanup(client.close)
        with tempfile.TemporaryDirectory() as tmp:
            cache = Path(tmp) / "espn_months"
            cache.mkdir()
            for month in ("202608", "202609", "202610", "202611", "202612"):
                rows = [dict(id="123", date="2026-11-01", kickoff_utc="2026-11-01T19:00:00+00:00", season="2026-27", home="Arsenal", away="Chelsea", home_goals=1, away_goals=0)] if month == "202611" else []
                (cache / f"EPL_{month}.json").write_text(json.dumps(rows), encoding="utf-8")
            with patch("config.CACHE_DIR", Path(tmp)), patch.object(source, "COMPETITIONS", [dict(code="EPL", espn_slug="eng.1", is_knockout_capable=False)]), patch.object(source, "utc_now", return_value=datetime(2026,12,2,tzinfo=timezone.utc)), patch.object(client, "_get", side_effect=AssertionError("network forbidden")):
                rows = client.fetch_season_completed_matches(refresh_current_month=False)
        self.assertEqual(rows[0].get("id"), "123")
        self.assertEqual(rows[0].get("kickoff_utc"), "2026-11-01T19:00:00+00:00")

    def test_imminent_refresh_preserves_official_lineup_on_partial_summary(self):
        now = datetime(2026,12,2,19,30,tzinfo=timezone.utc)
        self.conn.execute("INSERT INTO lineups(match_id,team_id,players,is_official,updated_at) VALUES(?,'a',?,1,'old')", (self.match["id"], json.dumps(["official"])))
        summary = dict(lineups=[dict(team_id="a", players=["partial"], is_official=False)])
        with patch.object(squads, "utc_now", return_value=now), patch.object(squads, "get_conn", self.connection), patch.object(EspnClient, "fetch_match_summary", return_value=summary):
            squads.refresh_lineups(only_imminent=True)
        self.assertEqual(self.conn.execute("SELECT players FROM lineups").fetchone()[0], '["official"]')

    def test_openfootball_extras_require_complete_three_season_upstream_coverage(self):
        import tempfile
        import httpx
        from sources import openfootball
        # GitHub contents API: 2023-24 lacks tr.1/be.1; later seasons have both.
        supported = {"en.1": "EPL", "de.1": "BL1", "fr.1": "FL1", "it.1": "SA", "es.1": "PD", "pt.1": "PT1", "nl.1": "NL1", "at.1": "AT1"}
        seasons = ["2023-24", "2024-25", "2025-26"]

        def upstream(url):
            season, filename = url.rsplit("/", 2)[-2:]
            slug = filename.removesuffix(".json")
            if slug not in supported and not (season != "2023-24" and slug in ("tr.1", "be.1")):
                return httpx.Response(404)
            return httpx.Response(200, json={"matches": [dict(date=f"{season[:4]}-08-15", team1="Home", team2="Away", score={"ft": [1, 0]})]})

        with tempfile.TemporaryDirectory() as tmp, patch.object(openfootball, "CACHE_DIR", Path(tmp)), patch.object(httpx.Client, "get", side_effect=upstream):
            rows = openfootball.load_historical_matches(include_extra_euro=True)
        self.assertEqual(openfootball.HISTORICAL_SEASONS, seasons)
        self.assertEqual(len(rows), len(seasons) * len(supported))
        self.assertEqual({(r["season"], r["competition_code"]) for r in rows}, {(season, code) for season in seasons for code in supported.values()})

    def test_openfootball_source_failure_never_returns_partial_history(self):
        import tempfile
        import httpx
        from sources import openfootball
        slugs = ["en.1", "de.1", "fr.1", "it.1", "es.1", "pt.1", "nl.1", "at.1"]
        failures = [httpx.Response(404), httpx.Response(503), httpx.ConnectError("offline"), httpx.Response(200, content=b"not JSON"), httpx.Response(200, json={})]
        for slug in slugs:
            for failure in failures:
                def upstream(url):
                    if url.endswith(f"/{slug}.json"):
                        if isinstance(failure, Exception):
                            raise failure
                        return failure
                    return httpx.Response(200, json={"matches": []})

                with self.subTest(slug=slug, failure=repr(failure)), tempfile.TemporaryDirectory() as tmp, patch.object(openfootball, "CACHE_DIR", Path(tmp)), patch.object(httpx.Client, "get", side_effect=upstream):
                    with self.assertRaisesRegex(RuntimeError, f"incomplete history: 2025-26/{slug}"):
                        openfootball.load_historical_matches(seasons=["2025-26"], include_extra_euro=True)

    def test_malformed_scoreboard_is_failure_not_no_fixtures(self):
        client = EspnClient()
        self.addCleanup(client.close)
        with patch.object(client, "_get", return_value={}):
            with self.assertRaises(RuntimeError):
                client.fetch_scoreboard_window("EPL", days_back=0, days_ahead=0)

    def test_fixture_run_does_not_repeat_summary_for_missing_xg(self):
        summary = dict(forms=[dict(team_id="a", match_ref=self.match["id"], match_date="2026-11-01T18:00:00+00:00", opponent_name="Chelsea", is_home=True, gf=1, ga=0, result="W")])
        with patch.object(fixtures, "init_db"), patch.object(fixtures, "get_conn", self.connection), patch.object(fixtures, "COMPETITIONS", [dict(code="EPL")]), patch.object(EspnClient, "fetch_scoreboard_window", return_value=([], [self.match])), patch.object(EspnClient, "fetch_standings", return_value=([], [])), patch.object(EspnClient, "fetch_season_completed_matches", return_value=[]), patch.object(fixtures, "load_historical_matches", return_value=[]), patch.object(EspnClient, "fetch_match_summary", return_value=summary) as fetch:
            fixtures.run()
        self.assertEqual(fetch.call_count, 1)

    def test_imminent_refresh_excludes_past_kickoff_and_wrong_team(self):
        now = datetime(2026,12,2,19,30,tzinfo=timezone.utc)
        self.conn.execute("UPDATE matches SET kickoff_utc='2026-12-02T19:25:00+00:00'")
        summary = dict(lineups=[dict(team_id="c", players=["wrong club"], is_official=True)])
        with patch.object(squads, "utc_now", return_value=now), patch.object(squads, "get_conn", self.connection), patch.object(EspnClient, "fetch_match_summary", return_value=summary) as fetch:
            squads.refresh_lineups(only_imminent=True)
            fetch.assert_not_called()
            self.conn.execute("UPDATE matches SET kickoff_utc='2026-12-02T20:00:00+00:00'")
            squads.refresh_lineups(only_imminent=True)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM lineups").fetchone()[0], 0)
        self.assertEqual(self.conn.execute("SELECT status FROM matches").fetchone()[0], "SCHEDULED")

    def test_malformed_required_summary_and_standings_fail_closed(self):
        client = EspnClient()
        self.addCleanup(client.close)
        with patch.object(client, "_get", return_value={}):
            with self.assertRaises(RuntimeError):
                client.fetch_match_summary("eng.1", "123")
            with self.assertRaises(RuntimeError):
                client.fetch_standings("EPL")
            with self.assertRaises(RuntimeError):
                client.fetch_league_news("EPL")

    def test_boxscore_xg_distinguishes_shot_quality_and_blocked_shots(self):
        from sources.espn import _compute_boxscore_xg
        dominant = {
            "totalShots": "16", "shotsOnTarget": "6", "blockedShots": "2",
            "wonCorners": "8", "possessionPct": "65.0", "accuratePasses": "520",
            "accurateCrosses": "10", "totalLongBalls": "40",
        }
        speculative = {
            "totalShots": "16", "shotsOnTarget": "6", "blockedShots": "8",
            "wonCorners": "2", "possessionPct": "34.0", "accuratePasses": "200",
            "accurateCrosses": "1", "totalLongBalls": "75",
        }
        xg_dom = _compute_boxscore_xg(dominant, any_red_card=False)
        xg_spec = _compute_boxscore_xg(speculative, any_red_card=False)
        self.assertIsNotNone(xg_dom)
        self.assertIsNotNone(xg_spec)
        self.assertGreater(xg_dom, xg_spec)
        xg_red = _compute_boxscore_xg({**dominant, "shotsOnTarget": "11", "totalShots": "24"}, any_red_card=True)
        xg_normal = _compute_boxscore_xg({**dominant, "shotsOnTarget": "11", "totalShots": "24"}, any_red_card=False)
        self.assertLess(xg_red, xg_normal)

    def test_fpl_bootstrap_parses_verified_timestamps_and_importance(self):
        from sources.fpl import FPL_SOURCE, parse_fpl_bootstrap
        payload = {
            "teams": [{"id": 1, "name": "Arsenal"}, {"id": 2, "name": "Spurs"}],
            "elements": [
                # Key injured player with valid UTC timestamp -> included as key
                {"first_name": "Bukayo", "second_name": "Saka", "web_name": "Saka", "team": 1, "status": "i",
                 "chance_of_playing_next_round": 0, "news": "Thigh injury", "news_added": "2026-10-21T20:30:00Z",
                 "minutes": 900, "starts": 10, "goals_scored": 5, "assists": 4, "expected_goal_involvements": "6.2"},
                # Reserve youth player (0 mins) -> excluded
                {"first_name": "Youth", "second_name": "Player", "web_name": "Youth", "team": 1, "status": "i",
                 "chance_of_playing_next_round": 0, "news": "Knock", "news_added": "2026-10-21T20:30:00Z",
                 "minutes": 0, "starts": 0, "goals_scored": 0, "assists": 0, "expected_goal_involvements": "0.0"},
                # Missing timezone / date-only -> excluded
                {"first_name": "No", "second_name": "Tz", "web_name": "NoTz", "team": 1, "status": "s",
                 "chance_of_playing_next_round": 0, "news": "Suspended", "news_added": "2026-10-21",
                 "minutes": 800, "starts": 9, "goals_scored": 2, "assists": 1, "expected_goal_involvements": "2.0"},
                # Suspended starter -> included as starter
                {"first_name": "Pedro", "second_name": "Porro", "web_name": "Porro", "team": 2, "status": "s",
                 "chance_of_playing_next_round": 0, "news": "Red card", "news_added": "2026-10-22T12:00:00Z",
                 "minutes": 500, "starts": 5, "goals_scored": 1, "assists": 1, "expected_goal_involvements": "1.7"},
            ],
        }
        db_teams = [
            {"id": "espn_ars", "name": "Arsenal", "short_name": "Arsenal"},
            {"id": "espn_tot", "name": "Tottenham Hotspur", "short_name": "Tottenham"},
        ]
        rows = parse_fpl_bootstrap(payload, db_teams)
        self.assertEqual(len(rows), 2)
        by_name = {r["player_name"]: r for r in rows}
        self.assertEqual(by_name["Bukayo Saka"]["importance"], "key")
        self.assertEqual(by_name["Bukayo Saka"]["source"], FPL_SOURCE)
        self.assertEqual(by_name["Pedro Porro"]["type"], "suspension")
        self.assertEqual(by_name["Pedro Porro"]["team_id"], "espn_tot")
        self.assertEqual(by_name["Pedro Porro"]["importance"], "starter")


if __name__ == "__main__":
    unittest.main()
