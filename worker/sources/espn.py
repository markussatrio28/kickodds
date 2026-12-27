"""ESPN public soccer API adapter — covers all 8 target competitions at Rp0 (no API key).

Strictly ignores any odds/betting fields in upstream responses (PRD §2, §14).
"""

from __future__ import annotations

import hashlib
import os
import time
from datetime import datetime, timedelta, timezone
from typing import Any

import httpx

from config import COMP_BY_CODE, COMPETITIONS, WIB, utc_now

BASE = "https://site.api.espn.com/apis"
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "en-US,en;q=0.9",
    "Origin": "https://www.espn.com",
    "Referer": "https://www.espn.com/",
}
RETRYABLE_STATUS = {408, 429, 500, 502, 503, 504}


def _color_hex(raw: str | None, fallback: str) -> str:
    if not raw:
        return fallback
    c = raw.strip().lstrip("#")
    if len(c) == 6 and all(ch in "0123456789abcdefABCDEF" for ch in c):
        return f"#{c.upper()}"
    return fallback


def _deterministic_color(name: str) -> tuple[str, str]:
    palette = [
        ("#1D4ED8", "#FFFFFF"),
        ("#B91C1C", "#FFFFFF"),
        ("#047857", "#FFFFFF"),
        ("#6D28D9", "#FFFFFF"),
        ("#C2410C", "#FFFFFF"),
        ("#0F766E", "#FFFFFF"),
        ("#A21CAF", "#FFFFFF"),
        ("#334155", "#F8FAFC"),
        ("#B45309", "#FFFFFF"),
        ("#0369A1", "#FFFFFF"),
    ]
    h = int(hashlib.md5(name.encode("utf-8")).hexdigest()[:8], 16)
    return palette[h % len(palette)]


def _parse_iso_utc(raw: str | None) -> str:
    if not raw:
        return utc_now().isoformat()
    s = raw.strip()
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(s)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc).isoformat()
    except ValueError:
        return utc_now().isoformat()


def _map_status(status_obj: dict[str, Any]) -> str:
    st = status_obj.get("type") or {}
    name = (st.get("name") or "").upper()
    state = (st.get("state") or "").lower()
    if "POSTPONE" in name or "CANCEL" in name:
        return "POSTPONED"
    if state == "post" or st.get("completed") is True or "FINAL" in name or "FULL_TIME" in name:
        return "FINISHED"
    if state == "in":
        return "LIVE"
    return "SCHEDULED"


def _parse_team(t: dict[str, Any], country: str | None = None) -> dict[str, Any]:
    tid = str(t.get("id") or "")
    name = t.get("displayName") or t.get("name") or "Unknown"
    short = t.get("shortDisplayName") or t.get("nickname") or name
    abbr = (t.get("abbreviation") or "".join(w[0] for w in name.split()[:3]) or name[:3]).upper()[:3]
    fb_p, fb_s = _deterministic_color(name)
    color_p = _color_hex(t.get("color"), fb_p)
    color_s = _color_hex(t.get("alternateColor"), fb_s)
    if color_p.lower() == color_s.lower():
        color_s = "#FFFFFF" if color_p.lower() != "#ffffff" else "#0F172A"
    return {
        "id": f"espn_{tid}" if tid else f"name_{hashlib.md5(name.lower().encode()).hexdigest()[:10]}",
        "name": name,
        "short_name": short,
        "abbreviation": abbr,
        "country": country,
        "color_primary": color_p,
        "color_secondary": color_s,
        "ext_ids": {"espn": tid},
    }


def _compute_boxscore_xg(stats_map: dict[str, Any], any_red_card: bool = False) -> float | None:
    """Estimate shot-quality xG from ESPN boxscore stats (3-tier shots + box pressure + red-card damp)."""
    def _num(key: str) -> float:
        try:
            return float(stats_map.get(key) or 0.0)
        except (ValueError, TypeError):
            return 0.0

    shots = _num("totalShots")
    sot = _num("shotsOnTarget")
    if shots <= 0 and sot <= 0:
        return None
    pen_shots = _num("penaltyKickShots")
    corners = _num("wonCorners")
    blocked = min(max(0.0, shots - sot), max(0.0, _num("blockedShots")))
    non_pen_sot = max(0.0, sot - pen_shots)
    unblocked_off = max(0.0, shots - sot - blocked)

    acc_passes = _num("accuratePasses")
    poss = _num("possessionPct")
    acc_crosses = _num("accurateCrosses")
    long_balls = _num("totalLongBalls")
    if acc_passes > 0 or poss > 0:
        control = ((poss - 50.0) / 100.0 if poss > 0 else 0.0) + min(
            0.18, max(-0.12, (acc_passes - 340.0) / 1800.0)
        )
        box_delivery = min(0.06, (acc_crosses + corners) * 0.003)
        direct_pen = 0.04 if (acc_passes > 0 and long_balls / max(1.0, acc_passes) > 0.22) else 0.0
        qual_mult = max(0.88, min(1.14, 1.0 + 0.35 * control + box_delivery - direct_pen))
    else:
        qual_mult = 1.0

    xg = (
        (0.305 * qual_mult) * non_pen_sot
        + (0.072 * qual_mult) * unblocked_off
        + 0.042 * blocked
        + 0.76 * pen_shots
        + 0.018 * corners
    )
    if any_red_card and xg > 2.2:
        xg = 2.2 + 0.65 * (xg - 2.2)
    return round(min(5.5, xg), 2)


class EspnClient:
    def __init__(self, timeout: float = 30.0, max_retries: int = 3, retry_backoff: float = 0.35) -> None:
        transport = None if os.environ.get("KICKODDS_ALLOW_IPV6") == "1" else httpx.HTTPTransport(local_address="0.0.0.0")
        self.client = httpx.Client(headers=HEADERS, timeout=timeout, follow_redirects=True, transport=transport)
        self.max_retries = max(1, int(max_retries))
        self.retry_backoff = max(0.0, float(retry_backoff))

    def close(self) -> None:
        self.client.close()

    def _get(self, url: str) -> dict[str, Any] | None:
        for attempt in range(self.max_retries):
            try:
                r = self.client.get(url)
                r.raise_for_status()
                data = r.json()
                if not isinstance(data, dict):
                    raise ValueError("expected JSON object")
                return data
            except (httpx.HTTPError, ValueError) as exc:
                retryable = isinstance(exc, (httpx.TimeoutException, httpx.TransportError)) or (
                    isinstance(exc, httpx.HTTPStatusError) and exc.response.status_code in RETRYABLE_STATUS
                )
                if retryable and attempt + 1 < self.max_retries:
                    if self.retry_backoff > 0:
                        time.sleep(self.retry_backoff * (2 ** attempt))
                    continue
                if isinstance(exc, httpx.HTTPStatusError):
                    detail = f"HTTP {exc.response.status_code}"
                else:
                    msg = str(exc).strip()
                    detail = f"{type(exc).__name__}: {msg[:120]}" if msg else type(exc).__name__
                raise RuntimeError(f"ESPN source failed ({detail}): {url}") from exc
        raise RuntimeError(f"ESPN source failed: {url}")

    def fetch_scoreboard_window(
        self,
        comp_code: str,
        days_back: int = 3,
        days_ahead: int = 7,
    ) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        """Fetch fixtures from [today_wib - days_back, today_wib + days_ahead].

        Queries day-by-day (ESPN rejects cross-month ranges with HTTP 400).
        """
        comp = COMP_BY_CODE[comp_code]
        slug = comp["espn_slug"]
        today_wib = utc_now().astimezone(WIB).date()

        teams_map: dict[str, dict[str, Any]] = {}
        matches_map: dict[str, dict[str, Any]] = {}

        # Query day-by-day across window (plus 1 day buffer for UTC/WIB boundary)
        for offset in range(-days_back, days_ahead + 2):
            day = today_wib + timedelta(days=offset)
            dstr = day.strftime("%Y%m%d")
            data = self._get(f"{BASE}/site/v2/sports/soccer/{slug}/scoreboard?dates={dstr}")
            if not data or not isinstance(data.get("events"), list):
                raise RuntimeError(f"ESPN incomplete scoreboard: {comp_code}/{dstr}")
            season_year = str((data.get("season") or {}).get("year") or today_wib.year)
            season_str = f"{season_year}-{str(int(season_year) + 1)[-2:]}" if season_year.isdigit() else season_year

            for ev in data.get("events") or []:
                comps = ev.get("competitions") or []
                if not comps:
                    continue
                c0 = comps[0]
                competitors = c0.get("competitors") or []
                home_c = next((x for x in competitors if x.get("homeAway") == "home"), None)
                away_c = next((x for x in competitors if x.get("homeAway") == "away"), None)
                if not home_c or not away_c:
                    continue

                ht = _parse_team(home_c.get("team") or {}, comp["country"] if comp["country"] != "Eropa" else None)
                at = _parse_team(away_c.get("team") or {}, comp["country"] if comp["country"] != "Eropa" else None)
                teams_map[ht["id"]] = ht
                teams_map[at["id"]] = at

                status = _map_status(c0.get("status") or ev.get("status") or {})
                hs = home_c.get("score")
                as_ = away_c.get("score")
                home_score = int(hs) if (status in ("FINISHED", "LIVE") and str(hs).isdigit()) else None
                away_score = int(as_) if (status in ("FINISHED", "LIVE") and str(as_).isdigit()) else None

                venue_obj = c0.get("venue") or {}
                addr = venue_obj.get("address") or {}
                venue = venue_obj.get("fullName") or venue_obj.get("shortName")
                city = addr.get("city")

                officials = c0.get("officials") or []
                referee = officials[0].get("displayName") if officials else None

                notes = c0.get("notes") or []
                stage = notes[0].get("headline") if notes else ((ev.get("season") or {}).get("slug") or "")
                leg = c0.get("leg", {}).get("value") if isinstance(c0.get("leg"), dict) else None
                agg_home = None
                agg_away = None
                if leg == 2:
                    ah = home_c.get("aggregateScore")
                    aa = away_c.get("aggregateScore")
                    if str(ah).isdigit() and str(aa).isdigit():
                        agg_home = int(ah)
                        agg_away = int(aa)

                mid = f"espn_{ev['id']}"
                matches_map[mid] = {
                    "id": mid,
                    "competition_code": comp_code,
                    "season": season_str,
                    "matchday": str((ev.get("week") or {}).get("number") or "") or None,
                    "stage": stage or comp["name"],
                    "home_id": ht["id"],
                    "away_id": at["id"],
                    "kickoff_utc": _parse_iso_utc(ev.get("date") or c0.get("date")),
                    "venue": venue,
                    "city": city,
                    "referee": referee,
                    "status": status,
                    "home_score": home_score,
                    "away_score": away_score,
                    "leg": leg,
                    "agg_home": agg_home,
                    "agg_away": agg_away,
                    "ext_ids": {"espn": str(ev["id"]), "espn_slug": slug},
                }

        return list(teams_map.values()), list(matches_map.values())

    def fetch_standings(self, comp_code: str) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        comp = COMP_BY_CODE[comp_code]
        slug = comp["espn_slug"]
        data = self._get(f"{BASE}/v2/sports/soccer/{slug}/standings")
        if not data or not ("children" in data or "standings" in data):
            raise RuntimeError(f"ESPN incomplete standings: {comp_code}")

        season_year = str((data.get("season") or {}).get("year") or utc_now().year)
        season_str = f"{season_year}-{str(int(season_year) + 1)[-2:]}" if season_year.isdigit() else season_year

        teams: list[dict[str, Any]] = []
        rows: list[dict[str, Any]] = []
        children = data.get("children") or []
        if not children and data.get("standings"):
            children = [{"standings": data["standings"]}]

        for group in children:
            entries = (group.get("standings") or {}).get("entries") or []
            for idx, entry in enumerate(entries, start=1):
                t_raw = entry.get("team")
                if not isinstance(t_raw, dict):
                    continue
                t = _parse_team(t_raw, comp["country"] if comp["country"] != "Eropa" else None)
                teams.append(t)
                stats_by_name = {s.get("name"): s for s in (entry.get("stats") or [])}

                def _stat_int(key: str, default: int = 0) -> int:
                    s = stats_by_name.get(key) or {}
                    v = s.get("value")
                    if v is not None:
                        try:
                            return int(round(float(v)))
                        except (ValueError, TypeError):
                            pass
                    dv = s.get("displayValue")
                    try:
                        return int(str(dv).replace("+", ""))
                    except (ValueError, TypeError):
                        return default

                rank = _stat_int("rank", idx)
                note = (entry.get("note") or {}).get("description")
                rows.append(
                    {
                        "competition_code": comp_code,
                        "season": season_str,
                        "team_id": t["id"],
                        "rank": rank,
                        "played": _stat_int("gamesPlayed"),
                        "won": _stat_int("wins"),
                        "drawn": _stat_int("ties"),
                        "lost": _stat_int("losses"),
                        "gf": _stat_int("pointsFor"),
                        "ga": _stat_int("pointsAgainst"),
                        "gd": _stat_int("pointDifferential"),
                        "points": _stat_int("points"),
                        "form": (stats_by_name.get("form") or {}).get("displayValue"),
                        "note": note,
                    }
                )
        return teams, rows

    def fetch_match_summary(self, espn_slug: str, espn_event_id: str) -> dict[str, Any] | None:
        """Fetch detailed match summary: form (last 5), rosters/lineups, venue/referee, H2H, news."""
        data = self._get(f"{BASE}/site/v2/sports/soccer/{espn_slug}/summary?event={espn_event_id}")
        if not data:
            raise RuntimeError(f"ESPN incomplete summary: {espn_event_id}")

        # Explicitly ignore betting/odds blocks
        data.pop("odds", None)
        data.pop("pickcenter", None)

        out: dict[str, Any] = {
            "venue": None,
            "city": None,
            "referee": None,
            "forms": [],
            "lineups": [],
            "h2h": [],
            "news": [],
            "injuries": [],
            "match_xg": {},  # team_id -> (xg_for, xg_against) from shots/SoT/penalties/corners
        }

        # Compute context-adjusted 3-tier shot-quality xG from boxscore for completed matches
        bs_teams = (data.get("boxscore") or {}).get("teams") or []
        if len(bs_teams) == 2:
            parsed_stats: list[tuple[str, dict[str, Any]]] = []
            any_red = False
            for bt in bs_teams:
                tid_raw = (bt.get("team") or {}).get("id")
                if not tid_raw:
                    continue
                stats_map = {s.get("name"): s.get("displayValue") for s in (bt.get("statistics") or [])}
                try:
                    if float(stats_map.get("redCards") or 0.0) > 0:
                        any_red = True
                except (ValueError, TypeError):
                    pass
                parsed_stats.append((f"espn_{tid_raw}", stats_map))
            team_xgs: list[tuple[str, float]] = []
            for tid_key, stats_map in parsed_stats:
                xg_val = _compute_boxscore_xg(stats_map, any_red_card=any_red)
                if xg_val is not None:
                    team_xgs.append((tid_key, xg_val))
            if len(team_xgs) == 2:
                out["match_xg"][team_xgs[0][0]] = (team_xgs[0][1], team_xgs[1][1])
                out["match_xg"][team_xgs[1][0]] = (team_xgs[1][1], team_xgs[0][1])

        gi = data.get("gameInfo") or {}
        venue = gi.get("venue") or {}
        out["venue"] = venue.get("fullName") or venue.get("shortName")
        out["city"] = (venue.get("address") or {}).get("city")
        officials = gi.get("officials") or []
        if officials:
            out["referee"] = officials[0].get("displayName")

        # Last 5 games per team
        for block in data.get("lastFiveGames") or []:
            t_raw = block.get("team") or {}
            tid = f"espn_{t_raw.get('id')}" if t_raw.get("id") else None
            if not tid:
                continue
            for ev in (block.get("events") or [])[:5]:
                hs = ev.get("homeTeamScore")
                as_ = ev.get("awayTeamScore")
                if not (str(hs).isdigit() and str(as_).isdigit()):
                    continue
                is_home = str(ev.get("homeTeamId")) == str(t_raw.get("id"))
                gf = int(hs) if is_home else int(as_)
                ga = int(as_) if is_home else int(hs)
                res = "W" if gf > ga else ("D" if gf == ga else "L")
                opp = ev.get("opponent") or {}
                out["forms"].append(
                    {
                        "team_id": tid,
                        "match_ref": f"espn_{ev.get('id')}",
                        "match_date": _parse_iso_utc(ev.get("gameDate")),
                        "opponent_name": opp.get("displayName") or "Unknown",
                        "opponent_abbr": (opp.get("abbreviation") or "")[:3],
                        "competition_name": ev.get("leagueAbbreviation") or ev.get("leagueName") or "",
                        "is_home": is_home,
                        "gf": gf,
                        "ga": ga,
                        "result": res,
                    }
                )

        # Rosters / lineups
        for r in data.get("rosters") or []:
            t_raw = r.get("team") or {}
            tid = f"espn_{t_raw.get('id')}" if t_raw.get("id") else None
            if not tid:
                continue
            roster_list = r.get("roster") or []
            players = []
            for p in roster_list:
                ath = p.get("athlete") or {}
                pos = p.get("position") or {}
                players.append(
                    {
                        "name": ath.get("displayName") or ath.get("shortName") or "Unknown",
                        "jersey": str(p.get("jersey") or ""),
                        "position": pos.get("abbreviation") or pos.get("displayName") or "",
                        "starter": bool(p.get("starter")),
                        "formation_place": p.get("formationPlace"),
                    }
                )
            if players:
                has_starters = sum(1 for p in players if p["starter"]) >= 11
                out["lineups"].append(
                    {
                        "team_id": tid,
                        "formation": r.get("formation") or None,
                        "players": players,
                        "is_official": has_starters,
                    }
                )

        # Missing target kickoff cannot establish safe historical ordering.
        header = data.get("header") or {}
        target_comps = header.get("competitions") or []
        target_date = (target_comps[0].get("date") if target_comps else None) or header.get("date")
        for hblock in data.get("headToHeadGames") or []:
            for ev in (hblock.get("events") or [])[:6]:
                hs = ev.get("homeTeamScore")
                as_ = ev.get("awayTeamScore")
                if not (str(hs).isdigit() and str(as_).isdigit()):
                    continue
                home_name = (ev.get("homeTeam") or {}).get("displayName") or ev.get("homeTeamName") or "Home"
                away_name = (ev.get("awayTeam") or {}).get("displayName") or ev.get("awayTeamName") or "Away"
                raw_date = ev.get("gameDate")
                if str(ev.get("id")) == str(espn_event_id) or not raw_date or not target_date:
                    continue
                try:
                    cutoff = datetime.fromisoformat(target_date.replace("Z", "+00:00"))
                    past = datetime.fromisoformat(raw_date.replace("Z", "+00:00"))
                    if len(raw_date) == 10:
                        if past.date() >= cutoff.date():
                            continue
                    elif past.tzinfo is None or past >= cutoff:
                        continue
                except (ValueError, TypeError):
                    continue
                out["h2h"].append(
                    {
                        "event_id": str(ev.get("id") or ""),
                        "past_date": raw_date if len(raw_date) == 10 else past.astimezone(timezone.utc).isoformat(),
                        "competition_name": ev.get("leagueAbbreviation") or ev.get("leagueName") or "",
                        "home_team": home_name,
                        "away_team": away_name,
                        "home_score": int(hs),
                        "away_score": int(as_),
                    }
                )

        # Summary injuries lack verified effective dates and roster reconciliation.

        # Match / League news attached to summary
        news_obj = data.get("news")
        if isinstance(news_obj, dict):
            for art in (news_obj.get("articles") or [])[:6]:
                href = ((art.get("links") or {}).get("web") or {}).get("href")
                if href and art.get("headline"):
                    out["news"].append(
                        {
                            "url": href,
                            "title": art["headline"],
                            "summary": art.get("description") or "",
                            "published_at": _parse_iso_utc(art.get("published")),
                        }
                    )

        return out

    def fetch_league_news(self, comp_code: str) -> list[dict[str, Any]]:
        comp = COMP_BY_CODE[comp_code]
        data = self._get(f"{BASE}/site/v2/sports/soccer/{comp['espn_slug']}/news?limit=25")
        if not data or not isinstance(data.get("articles"), list):
            raise RuntimeError(f"ESPN incomplete news: {comp_code}")
        articles = []
        for art in data.get("articles") or []:
            href = ((art.get("links") or {}).get("web") or {}).get("href")
            if not href or not art.get("headline"):
                continue
            articles.append(
                {
                    "url": href,
                    "title": art["headline"],
                    "summary": art.get("description") or "",
                    "published_at": _parse_iso_utc(art.get("published")),
                    "competition_code": comp_code,
                }
            )
        return articles

    def fetch_team_last_lineup(self, espn_slug: str, team_espn_id: str) -> dict[str, Any] | None:
        """Fallback: derive predicted lineup from team's latest completed match if official lineup not out yet."""
        data = self._get(f"{BASE}/site/v2/sports/soccer/{espn_slug}/teams/{team_espn_id}/schedule")
        if not data:
            return None
        events = data.get("events") or []
        completed = []
        for ev in events:
            comps = ev.get("competitions") or []
            if comps and _map_status(comps[0].get("status") or {}) == "FINISHED":
                completed.append(ev)
        if not completed:
            return None
        last_ev = completed[-1]
        summary = self.fetch_match_summary(espn_slug, str(last_ev["id"]))
        if not summary:
            return None
        target_tid = f"espn_{team_espn_id}"
        for lu in summary["lineups"]:
            if lu["team_id"] == target_tid and lu["players"]:
                return {
                    "team_id": target_tid,
                    "formation": lu["formation"],
                    "players": lu["players"],
                    "is_official": False,  # Clearly marked as predicted lineup
                }
        return None

    def fetch_season_completed_matches(self, refresh_current_month: bool = True) -> list[dict[str, Any]]:
        """Fetch completed 2025-26 UEFA & 2026-27 all-competition matches by YYYYMM (cached locally).

        Bridges the gap after May 2026 so Dixon-Coles & Elo see every match up to today!
        """
        import json
        from config import CACHE_DIR
        from sources.openfootball import normalize_team_name

        cache_dir = CACHE_DIR / "espn_months"
        cache_dir.mkdir(parents=True, exist_ok=True)
        now = utc_now()
        cur_ym = now.strftime("%Y%m")

        # Generate YYYYMM list: 2023-26 UEFA months + 2026-27 current season months up to cur_ym
        uefa_hist_months = [
            ym
            for ym in (
                "202309", "202310", "202311", "202312", "202402", "202403", "202404", "202405",
                "202409", "202410", "202411", "202412", "202501", "202502", "202503", "202504", "202505",
                "202509", "202510", "202511", "202512", "202601", "202602", "202603", "202604", "202605",
            )
            if ym <= cur_ym
        ]
        cur_season_months: list[str] = []
        y, m = 2026, 8
        while f"{y:04d}{m:02d}" <= cur_ym:
            cur_season_months.append(f"{y:04d}{m:02d}")
            m += 1
            if m > 12:
                m = 1
                y += 1

        results: list[dict[str, Any]] = []
        seen_ids: set[str] = set()

        for comp in COMPETITIONS:
            code = comp["code"]
            slug = comp["espn_slug"]
            months = (uefa_hist_months + cur_season_months) if comp["is_knockout_capable"] else cur_season_months

            for ym in months:
                cfile = cache_dir / f"{code}_{ym}.json"
                raw_events = None
                use_cache = cfile.exists() and not (refresh_current_month and ym == cur_ym)
                if use_cache:
                    try:
                        raw_events = json.loads(cfile.read_text(encoding="utf-8"))
                    except Exception:
                        raw_events = None

                if raw_events is None:
                    data = self._get(f"{BASE}/site/v2/sports/soccer/{slug}/scoreboard?dates={ym}&limit=200")
                    if not data:
                        continue
                    raw_events = []
                    for ev in data.get("events") or []:
                        comps = ev.get("competitions") or []
                        if not comps:
                            continue
                        c0 = comps[0]
                        if _map_status(c0.get("status") or ev.get("status") or {}) != "FINISHED":
                            continue
                        competitors = c0.get("competitors") or []
                        hc = next((x for x in competitors if x.get("homeAway") == "home"), None)
                        ac = next((x for x in competitors if x.get("homeAway") == "away"), None)
                        if not hc or not ac:
                            continue
                        hs, as_ = hc.get("score"), ac.get("score")
                        if not (str(hs).isdigit() and str(as_).isdigit()):
                            continue
                        ht_name = (hc.get("team") or {}).get("displayName") or ""
                        at_name = (ac.get("team") or {}).get("displayName") or ""
                        if not ht_name or not at_name:
                            continue
                        yr_i, mo_i = int(ym[:4]), int(ym[4:6])
                        start_yr = yr_i if mo_i >= 7 else yr_i - 1
                        season_lbl = f"{start_yr}-{str(start_yr + 1)[-2:]}"
                        raw_events.append(
                            {
                                "id": str(ev.get("id")),
                                "date": _parse_iso_utc(ev.get("date"))[:10],
                                "kickoff_utc": _parse_iso_utc(ev.get("date")) if ev.get("date") and len(ev["date"]) > 10 else None,
                                "season": season_lbl,
                                "home": ht_name,
                                "away": at_name,
                                "home_goals": int(hs),
                                "away_goals": int(as_),
                            }
                        )
                    try:
                        cfile.write_text(json.dumps(raw_events), encoding="utf-8")
                    except Exception:
                        pass

                for item in raw_events or []:
                    eid = f"{code}_{item['id']}"
                    if eid in seen_ids:
                        continue
                    seen_ids.add(eid)
                    results.append(
                        {
                            "id": str(item["id"]),
                            "kickoff_utc": item.get("kickoff_utc"),
                            "competition_code": code,
                            "season": item["season"],
                            "date": item["date"],
                            "home": item["home"],
                            "away": item["away"],
                            "home_key": normalize_team_name(item["home"]),
                            "away_key": normalize_team_name(item["away"]),
                            "home_goals": int(item["home_goals"]),
                            "away_goals": int(item["away_goals"]),
                        }
                    )

        results.sort(key=lambda r: r["date"])
        return results
