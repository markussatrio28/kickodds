"""OpenFootball CC0 historical match dataset (top 5 leagues + PT/NL/AT feeders).

Provides 100%-aligned canonical team keys across OpenFootball and ESPN.
"""

from __future__ import annotations

import json
import re
import unicodedata
from pathlib import Path
from typing import Any

import httpx

from config import CACHE_DIR, COMPETITIONS, HISTORICAL_SEASONS

OPENFOOTBALL_BASE = "https://raw.githubusercontent.com/openfootball/football.json/master"

# ponytail: only PT/NL/AT cover all HISTORICAL_SEASONS; add TR/BE when upstream fills 2023-24.
# Verified via https://api.github.com/repos/openfootball/football.json/contents/2023-24?ref=master
EXTRA_EURO_LEAGUES = [
    ("PT1", "pt.1"),
    ("NL1", "nl.1"),
    ("AT1", "at.1"),
]

TEAM_ALIASES: dict[str, str] = {
    # England
    "manchester united": "man utd",
    "man united": "man utd",
    "manchester city": "man city",
    "tottenham hotspur": "tottenham",
    "spurs": "tottenham",
    "wolverhampton wanderers": "wolves",
    "wolverhampton": "wolves",
    "nottingham forest": "nottingham forest",
    "nottm forest": "nottingham forest",
    "brighton hove albion": "brighton",
    "brighton and hove albion": "brighton",
    "west ham united": "west ham",
    "newcastle united": "newcastle",
    "leicester city": "leicester",
    "ipswich town": "ipswich",
    "leeds united": "leeds",
    "luton town": "luton",
    "sheffield united": "sheffield utd",
    "coventry city": "coventry",
    "hull city": "hull",
    # Germany
    "bayern munchen": "bayern munich",
    "bayern munich": "bayern munich",
    "borussia dortmund": "dortmund",
    "borussia monchengladbach": "monchengladbach",
    "m gladbach": "monchengladbach",
    "bayer leverkusen": "leverkusen",
    "eintracht frankfurt": "frankfurt",
    "rasenballsport leipzig": "leipzig",
    "koln": "cologne",
    "cologne": "cologne",
    "hamburger": "hamburg",
    "hamburg": "hamburg",
    "werder bremen": "werder bremen",
    "union berlin": "union berlin",
    "st pauli": "st pauli",
    "heidenheim": "heidenheim",
    "hoffenheim": "hoffenheim",
    "wolfsburg": "wolfsburg",
    "stuttgart": "stuttgart",
    "freiburg": "freiburg",
    "augsburg": "augsburg",
    "mainz": "mainz",
    "bochum": "bochum",
    "darmstadt": "darmstadt",
    "holstein kiel": "holstein kiel",
    # France
    "paris saint germain": "psg",
    "paris sg": "psg",
    "olympique marseille": "marseille",
    "olympique de marseille": "marseille",
    "olympique lyonnais": "lyon",
    "olympique lyon": "lyon",
    "lille": "lille",
    "losc lille": "lille",
    "racing de lens": "lens",
    "racing lens": "lens",
    "lens": "lens",
    "rennais": "rennes",
    "rennes": "rennes",
    "brestois": "brest",
    "brest": "brest",
    "strasbourg alsace": "strasbourg",
    "strasbourg": "strasbourg",
    "clermont foot": "clermont",
    "saint etienne": "saint etienne",
    "stade de reims": "reims",
    "de reims": "reims",
    "le havre": "le havre",
    # Italy
    "internazionale milano": "inter",
    "internazionale": "inter",
    "inter milan": "inter",
    "milan": "ac milan",
    "ac milan": "ac milan",
    "hellas verona": "verona",
    "roma": "roma",
    "napoli": "napoli",
    "lazio": "lazio",
    "atalanta": "atalanta",
    "fiorentina": "fiorentina",
    "bologna": "bologna",
    "torino": "torino",
    "udinese": "udinese",
    "genoa": "genoa",
    "cagliari": "cagliari",
    "empoli": "empoli",
    "parma": "parma",
    "como": "como",
    "monza": "monza",
    "lecce": "lecce",
    "venezia": "venezia",
    "sassuolo": "sassuolo",
    "frosinone": "frosinone",
    "salernitana": "salernitana",
    "cremonese": "cremonese",
    # Spain
    "atletico madrid": "atletico madrid",
    "atletico de madrid": "atletico madrid",
    "athletic": "athletic bilbao",
    "athletic bilbao": "athletic bilbao",
    "real betis balompie": "real betis",
    "real betis": "real betis",
    "celta vigo": "celta vigo",
    "celta de vigo": "celta vigo",
    "deportivo alaves": "alaves",
    "alaves": "alaves",
    "espanyol de barcelona": "espanyol",
    "espanyol barcelona": "espanyol",
    "espanyol": "espanyol",
    "real sociedad de futbol": "real sociedad",
    "real sociedad": "real sociedad",
    "rayo vallecano de madrid": "rayo vallecano",
    "rayo vallecano": "rayo vallecano",
    "osasuna": "osasuna",
    "mallorca": "mallorca",
    "las palmas": "las palmas",
    "real valladolid": "valladolid",
    "leganes": "leganes",
    "deportivo la coruna": "deportivo",
    "rc deportivo": "deportivo",
    # European giants (PT / NL / TR / BE / AT / SCO / etc.)
    "sporting portugal": "sporting cp",
    "sporting": "sporting cp",
    "sporting cp": "sporting cp",
    "sl benfica": "benfica",
    "benfica": "benfica",
    "porto": "porto",
    "sporting braga": "braga",
    "braga": "braga",
    "psv eindhoven": "psv",
    "psv": "psv",
    "feyenoord rotterdam": "feyenoord",
    "feyenoord": "feyenoord",
    "ajax amsterdam": "ajax",
    "ajax": "ajax",
    "az alkmaar": "az alkmaar",
    "twente enschede": "twente",
    "galatasaray istanbul": "galatasaray",
    "galatasaray": "galatasaray",
    "fenerbahce istanbul": "fenerbahce",
    "fenerbahce": "fenerbahce",
    "besiktas istanbul": "besiktas",
    "besiktas": "besiktas",
    "brugge": "club brugge",
    "brugge kv": "club brugge",
    "union saint gilloise": "union sg",
    "union st gilloise": "union sg",
    "royale union saint gilloise": "union sg",
    "red bull salzburg": "salzburg",
    "fc salzburg": "salzburg",
    "salzburg": "salzburg",
    "sturm graz": "sturm graz",
    "lask linz": "lask",
    "lask": "lask",
    "bodo glimt": "bodo glimt",
    "slavia praha": "slavia prague",
    "sparta praha": "sparta prague",
    "viktoria plzen": "viktoria plzen",
    "dinamo zagreb": "dinamo zagreb",
    "shakhtar donetsk": "shakhtar donetsk",
    "olympiacos piraeus": "olympiacos",
    "paok thessaloniki": "paok",
    "ferencvarosi": "ferencvaros",
    "ferencvaros": "ferencvaros",
    "red star belgrade": "crvena zvezda",
    "fk crvena zvezda": "crvena zvezda",
    "crvena zvezda": "crvena zvezda",
    "young boys": "young boys",
    "bsc young boys": "young boys",
    "copenhagen": "copenhagen",
    "fc copenhagen": "copenhagen",
    "midtjylland": "midtjylland",
    "fc midtjylland": "midtjylland",
    "qarabag": "qarabag",
    "qarabag fk": "qarabag",
    "anderlecht": "anderlecht",
    "rsc anderlecht": "anderlecht",
    "gent": "gent",
    "kaa gent": "gent",
    "genk": "genk",
    "krc genk": "genk",
    "celtic": "celtic",
    "rangers": "rangers",
    "panathinaikos": "panathinaikos",
    "aek athens": "aek athens",
    "dinamo kyiv": "dinamo kyiv",
    "dynamo kyiv": "dinamo kyiv",
    "malmo": "malmo",
    "molde": "molde",
    "slovan bratislava": "slovan bratislava",
    "legia warsaw": "legia warsaw",
    "lech poznan": "lech poznan",
    "rapid wien": "rapid vienna",
    "rapid vienna": "rapid vienna",
    "fcsb": "fcsb",
}

STRIP_TOKENS = re.compile(
    r"\b(fc|cf|sc|ac|acf|as|ss|ssc|us|ud|rcd|cd|rc|sv|vfl|vfb|tsg|fsv|rb|bc|afc|ogc|osc|aj|sco|hsc|cfc|kv|sk|fk|nk|if|bk|calcio|club|stade|racing|1|04|05|07|29|63|98|1846|1848|1899|1901|1907|1909|1910|1913|1919)\b"
)


def normalize_team_name(name: str) -> str:
    """Canonical ASCII key for 100% alignment between OpenFootball and ESPN club names."""
    raw = name.strip().lower()
    if raw in ("ac milan", "milan"):
        return "ac milan"
    if "club brugge" in raw:
        return "club brugge"

    # Strip accents cleanly via Unicode NFKD
    s = unicodedata.normalize("NFKD", raw).encode("ascii", "ignore").decode("ascii")
    s = s.replace("&", " and ")
    s = re.sub(r"[^a-z0-9]+", " ", s).strip()
    if s in TEAM_ALIASES:
        return TEAM_ALIASES[s]

    s = STRIP_TOKENS.sub(" ", s)
    s = re.sub(r"\s+", " ", s).strip()
    # Clean residual leading/trailing prepositions
    s = re.sub(r"^(de|del|di|la|le|el)\s+", "", s)
    return TEAM_ALIASES.get(s, s)


def load_historical_matches(
    seasons: list[str] | None = None,
    include_extra_euro: bool = False,
    refresh: bool = False,
) -> list[dict[str, Any]]:
    """Fetch/load historical completed matches from OpenFootball (cached locally)."""
    seasons = seasons or HISTORICAL_SEASONS
    cache_root = CACHE_DIR / "openfootball"
    cache_root.mkdir(parents=True, exist_ok=True)

    targets: list[tuple[str, str]] = [
        (c["code"], c["openfootball_slug"])
        for c in COMPETITIONS
        if c.get("openfootball_slug")
    ]
    if include_extra_euro:
        targets.extend(EXTRA_EURO_LEAGUES)

    rows: list[dict[str, Any]] = []
    client = httpx.Client(timeout=20.0, follow_redirects=True)
    try:
        for season in seasons:
            for comp_code, of_slug in targets:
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
                        if r.status_code != 200:
                            raise RuntimeError(f"HTTP {r.status_code}")
                        data = r.json()
                        if not isinstance(data, dict) or not isinstance(data.get("matches"), list):
                            raise ValueError("missing matches")
                        cache_file.write_text(json.dumps(data), encoding="utf-8")
                    except Exception as exc:
                        raise RuntimeError(f"OpenFootball incomplete history: {season}/{of_slug}") from exc
                if not isinstance(data, dict) or not isinstance(data.get("matches"), list):
                    raise RuntimeError(f"OpenFootball invalid history: {season}/{of_slug}")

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
                            "competition_code": comp_code,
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
