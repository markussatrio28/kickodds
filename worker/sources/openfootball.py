"""OpenFootball CC0 historical match dataset (3 seasons x 5 top leagues = ~5,256 matches).

Used for Dixon-Coles parameter fitting, dynamic Club Elo computation, and 3-season backtesting.
Cached locally in worker/.cache/openfootball/.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import httpx

from config import CACHE_DIR, COMPETITIONS, HISTORICAL_SEASONS

OPENFOOTBALL_BASE = "https://raw.githubusercontent.com/openfootball/football.json/master"


def normalize_team_name(name: str) -> str:
    """Canonical ASCII-ish key for matching team names between OpenFootball and ESPN."""
    s = name.lower().strip()
    # Replace common accents / umlauts
    repl = {
        "ä": "a", "ö": "o", "ü": "u", "ß": "ss",
        "é": "e", "è": "e", "ê": "e", "ë": "e",
        "á": "a", "à": "a", "â": "a", "ã": "a",
        "í": "i", "ì": "i", "î": "i",
        "ó": "o", "ò": "o", "ô": "o", "ñ": "n",
        "ú": "u", "ù": "u", "û": "u", "ç": "c",
    }
    for k, v in repl.items():
        s = s.replace(k, v)
    # Strip frequent suffixes/prefixes
    s = re.sub(r"\b(fc|cf|sc|ac|as|ss|ssc|us|ud|rcd|cd|rc|sv|vfl|vfb|tsg|fsv|rb|1\.|04|05|1899|1909|98|29|bc|afc|ogc|osc|aj|stade)\b", " ", s)
    s = re.sub(r"[^a-z0-9]+", " ", s).strip()
    # Known aliases between OpenFootball and ESPN
    aliases = {
        "manchester united": "man utd",
        "man united": "man utd",
        "manchester city": "man city",
        "tottenham hotspur": "tottenham",
        "wolverhampton wanderers": "wolves",
        "nottingham forest": "nottingham forest",
        "nottm forest": "nottingham forest",
        "brighton hove albion": "brighton",
        "brighton and hove albion": "brighton",
        "west ham united": "west ham",
        "newcastle united": "newcastle",
        "leicester city": "leicester",
        "ipswich town": "ipswich",
        "leeds united": "leeds",
        "afc bournemouth": "bournemouth",
        "bayern munchen": "bayern munich",
        "bayern munich": "bayern munich",
        "borussia dortmund": "dortmund",
        "borussia monchengladbach": "monchengladbach",
        "bayer leverkusen": "leverkusen",
        "bayer 04 leverkusen": "leverkusen",
        "eintracht frankfurt": "frankfurt",
        "rasenballsport leipzig": "leipzig",
        "leipzig": "leipzig",
        "paris saint germain": "psg",
        "paris sg": "psg",
        "olympique marseille": "marseille",
        "olympique de marseille": "marseille",
        "olympique lyonnais": "lyon",
        "olympique lyon": "lyon",
        "monaco": "monaco",
        "internazionale": "inter",
        "inter milan": "inter",
        "inter": "inter",
        "milan": "ac milan",
        "ac milan": "ac milan",
        "hellas verona": "verona",
        "atletico madrid": "atletico madrid",
        "atletico de madrid": "atletico madrid",
        "athletic club": "athletic bilbao",
        "athletic bilbao": "athletic bilbao",
        "real betis balompie": "real betis",
        "real betis": "real betis",
        "celta vigo": "celta vigo",
        "celta de vigo": "celta vigo",
        "alaves": "alaves",
        "deportivo alaves": "alaves",
        "espanyol barcelona": "espanyol",
        "real sociedad": "real sociedad",
    }
    return aliases.get(s, s)


def load_historical_matches(seasons: list[str] | None = None, refresh: bool = False) -> list[dict[str, Any]]:
    """Fetch/load historical completed matches from OpenFootball across top 5 leagues."""
    seasons = seasons or HISTORICAL_SEASONS
    cache_root = CACHE_DIR / "openfootball"
    cache_root.mkdir(parents=True, exist_ok=True)

    rows: list[dict[str, Any]] = []
    client = httpx.Client(timeout=20.0, follow_redirects=True)
    try:
        for season in seasons:
            for comp in COMPETITIONS:
                of_slug = comp.get("openfootball_slug")
                if not of_slug:
                    continue
                cache_file: Path = cache_root / f"{season}_{of_slug}.json"
                data = None
                if cache_file.exists() and not refresh:
                    try:
                        data = json.loads(cache_file.read_text(encoding="utf-8"))
                    except Exception:
                        data = None
                if data is None:
                    url = f"{OPENFOOTBALL_BASE}/{season}/{of_slug}.json"
                    try:
                        r = client.get(url)
                        if r.status_code == 200:
                            data = r.json()
                            cache_file.write_text(json.dumps(data), encoding="utf-8")
                    except Exception:
                        continue
                if not data:
                    continue

                for m in data.get("matches") or []:
                    raw_score = m.get("score")
                    if isinstance(raw_score, dict):
                        score = raw_score.get("ft")
                    elif isinstance(raw_score, list):
                        score = raw_score
                    else:
                        score = None
                    if not score or len(score) != 2:
                        continue
                    try:
                        hg, ag = int(score[0]), int(score[1])
                    except (ValueError, TypeError):
                        continue
                    rows.append(
                        {
                            "competition_code": comp["code"],
                            "season": season,
                            "date": m.get("date") or f"{season[:4]}-08-15",
                            "home": m.get("team1") or "",
                            "away": m.get("team2") or "",
                            "home_key": normalize_team_name(m.get("team1") or ""),
                            "away_key": normalize_team_name(m.get("team2") or ""),
                            "home_goals": hg,
                            "away_goals": ag,
                        }
                    )
    finally:
        client.close()

    rows.sort(key=lambda r: r["date"])
    return rows
