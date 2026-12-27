"""Official Fantasy Premier League public API adapter for verified EPL injury/suspension snapshots (Rp0)."""

from __future__ import annotations

from datetime import datetime, timezone
import re
from typing import Any

import httpx

from sources.openfootball import normalize_team_name

FPL_BOOTSTRAP_URL = "https://fantasy.premierleague.com/api/bootstrap-static/"
FPL_SOURCE = "Fantasy Premier League Official"
FPL_SOURCE_URL = "https://fantasy.premierleague.com/"

FPL_TEAM_ALIASES: dict[str, str] = {
    "man utd": "man utd",
    "man city": "man city",
    "spurs": "tottenham",
    "nottm forest": "nottingham forest",
    "nott m forest": "nottingham forest",
    "wolves": "wolves",
    "brighton": "brighton",
    "newcastle": "newcastle",
    "west ham": "west ham",
    "leicester": "leicester",
    "ipswich": "ipswich",
    "southampton": "southampton",
    "leeds": "leeds",
    "burnley": "burnley",
    "sunderland": "sunderland",
    "sheffield utd": "sheffield utd",
    "luton": "luton",
}


def _parse_utc_iso(raw: str | None) -> str | None:
    if not raw or not isinstance(raw, str):
        return None
    s = raw.strip()
    if len(s) <= 10:
        return None
    s = re.sub(r"\.(\d{1,5})(?=[+-]\d{2}:\d{2}|Z|$)", lambda m: "." + m.group(1).ljust(6, "0"), s)
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(s)
        if dt.tzinfo is None:
            return None
        return dt.astimezone(timezone.utc).isoformat()
    except ValueError:
        return None


def _classify_importance(el: dict[str, Any]) -> str:
    try:
        xgi = float(el.get("expected_goal_involvements") or 0.0)
    except (ValueError, TypeError):
        xgi = 0.0
    ga = int(el.get("goals_scored") or 0) + int(el.get("assists") or 0)
    starts = int(el.get("starts") or 0)
    mins = int(el.get("minutes") or 0)
    if xgi >= 3.5 or ga >= 4 or starts >= 9 or mins >= 800:
        return "key"
    if xgi >= 1.5 or ga >= 2 or starts >= 4 or mins >= 360:
        return "starter"
    return "rotation"


def parse_fpl_bootstrap(
    payload: dict[str, Any],
    db_teams: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Convert FPL bootstrap-static JSON into verified timestamped availability records."""
    if not isinstance(payload, dict):
        raise ValueError("expected FPL JSON object")
    fpl_teams = payload.get("teams")
    elements = payload.get("elements")
    if not isinstance(fpl_teams, list) or not isinstance(elements, list):
        raise ValueError("incomplete FPL bootstrap payload")

    db_by_key: dict[str, str] = {}
    for t in db_teams:
        tid = str(t.get("id") or "")
        if not tid:
            continue
        for field in (t.get("name"), t.get("short_name")):
            if field:
                k = normalize_team_name(str(field))
                if k:
                    db_by_key.setdefault(k, tid)

    fpl_id_to_db_id: dict[int, str] = {}
    for ft in fpl_teams:
        fid = ft.get("id")
        if fid is None:
            continue
        name = str(ft.get("name") or "")
        k = normalize_team_name(name)
        k = FPL_TEAM_ALIASES.get(k, k)
        if k in db_by_key:
            fpl_id_to_db_id[int(fid)] = db_by_key[k]

    out: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    for el in elements:
        status = str(el.get("status") or "").lower()
        if status not in ("i", "s", "u", "d"):
            continue
        fid = el.get("team")
        if fid is None or int(fid) not in fpl_id_to_db_id:
            continue
        ts = _parse_utc_iso(el.get("news_added"))
        if not ts:
            continue
        chance = el.get("chance_of_playing_next_round")
        if status == "d" and chance is not None and int(chance) > 75:
            continue
        mins = int(el.get("minutes") or 0)
        starts = int(el.get("starts") or 0)
        if mins < 180 and starts < 2:
            continue

        first = str(el.get("first_name") or "").strip()
        second = str(el.get("second_name") or "").strip()
        web_name = str(el.get("web_name") or "").strip()
        player_name = f"{first} {second}".strip() or web_name
        if not player_name:
            continue

        team_id = fpl_id_to_db_id[int(fid)]
        if (team_id, player_name) in seen:
            continue
        seen.add((team_id, player_name))

        avail_type = "suspension" if status == "s" else ("doubtful" if status == "d" else "injury")
        importance = _classify_importance(el)
        news_txt = str(el.get("news") or "").strip()
        xgi_raw = el.get("expected_goal_involvements")
        meta = f"{starts} starter"
        try:
            xgi_val = float(xgi_raw or 0.0)
            if xgi_val >= 0.5:
                meta += f", {xgi_val:.1f} xGI"
        except (ValueError, TypeError):
            pass
        detail = f"{news_txt} ({meta})" if news_txt else meta

        out.append(
            {
                "team_id": team_id,
                "player_name": player_name,
                "type": avail_type,
                "detail": detail[:220],
                "importance": importance,
                "source": FPL_SOURCE,
                "source_url": FPL_SOURCE_URL,
                "updated_at": ts,
            }
        )
    return out


def fetch_fpl_availability(
    db_teams: list[dict[str, Any]],
    timeout: float = 20.0,
) -> list[dict[str, Any]]:
    """Fetch official FPL bootstrap-static snapshot and return verified availability rows."""
    headers = {"User-Agent": "KickOdds/1.0", "Accept": "application/json"}
    with httpx.Client(headers=headers, timeout=timeout, follow_redirects=True) as client:
        r = client.get(FPL_BOOTSTRAP_URL)
        r.raise_for_status()
        payload = r.json()
    return parse_fpl_bootstrap(payload, db_teams)
