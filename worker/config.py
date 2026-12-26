"""Central configuration for KickOdds worker (PRD v2.0)."""

from __future__ import annotations

import os
import socket
from datetime import datetime, timezone, timedelta
from pathlib import Path
from urllib.parse import urlsplit

ROOT_DIR = Path(__file__).resolve().parent.parent


def _load_dotenv(env_path: Path) -> None:
    if not env_path.exists():
        return
    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        key = k.strip()
        val = v.strip().strip('"').strip("'")
        if key and val and not os.environ.get(key):
            os.environ[key] = val


_load_dotenv(ROOT_DIR / ".env")

_ORIG_GETADDRINFO = socket.getaddrinfo


def _enable_ipv4_preference() -> None:
    if getattr(socket.getaddrinfo, "_kickodds_ipv4", False):
        return

    def _ipv4_getaddrinfo(host, port, family=0, type=0, proto=0, flags=0):
        res = _ORIG_GETADDRINFO(host, port, family, type, proto, flags)
        if family in (0, socket.AF_UNSPEC):
            v4 = [item for item in res if item[0] == socket.AF_INET]
            if v4:
                return v4
        return res

    _ipv4_getaddrinfo._kickodds_ipv4 = True  # type: ignore[attr-defined]
    socket.getaddrinfo = _ipv4_getaddrinfo


if os.environ.get("KICKODDS_FORCE_IPV4", "").strip() == "1":
    _enable_ipv4_preference()

DEFAULT_DB_PATH = ROOT_DIR / "data" / "kickodds.db"
DB_PATH = Path(os.environ.get("KICKODDS_DB_PATH") or DEFAULT_DB_PATH)
CACHE_DIR = Path(__file__).resolve().parent / ".cache"

WIB = timezone(timedelta(hours=7))

# 8 target competitions (PRD §3)
COMPETITIONS = [
    {
        "code": "UCL",
        "name": "UEFA Champions League",
        "country": "Eropa",
        "flag_code": "eu",
        "espn_slug": "uefa.champions",
        "openfootball_slug": None,
        "is_knockout_capable": True,
        "sort_order": 1,
    },
    {
        "code": "UEL",
        "name": "UEFA Europa League",
        "country": "Eropa",
        "flag_code": "eu",
        "espn_slug": "uefa.europa",
        "openfootball_slug": None,
        "is_knockout_capable": True,
        "sort_order": 2,
    },
    {
        "code": "UECL",
        "name": "UEFA Conference League",
        "country": "Eropa",
        "flag_code": "eu",
        "espn_slug": "uefa.europa.conf",
        "openfootball_slug": None,
        "is_knockout_capable": True,
        "sort_order": 3,
    },
    {
        "code": "EPL",
        "name": "Premier League",
        "country": "Inggris",
        "flag_code": "gb-eng",
        "espn_slug": "eng.1",
        "openfootball_slug": "en.1",
        "is_knockout_capable": False,
        "sort_order": 4,
    },
    {
        "code": "BL1",
        "name": "Bundesliga",
        "country": "Jerman",
        "flag_code": "de",
        "espn_slug": "ger.1",
        "openfootball_slug": "de.1",
        "is_knockout_capable": False,
        "sort_order": 5,
    },
    {
        "code": "FL1",
        "name": "Ligue 1",
        "country": "Prancis",
        "flag_code": "fr",
        "espn_slug": "fra.1",
        "openfootball_slug": "fr.1",
        "is_knockout_capable": False,
        "sort_order": 6,
    },
    {
        "code": "SA",
        "name": "Serie A",
        "country": "Italia",
        "flag_code": "it",
        "espn_slug": "ita.1",
        "openfootball_slug": "it.1",
        "is_knockout_capable": False,
        "sort_order": 7,
    },
    {
        "code": "PD",
        "name": "La Liga",
        "country": "Spanyol",
        "flag_code": "es",
        "espn_slug": "esp.1",
        "openfootball_slug": "es.1",
        "is_knockout_capable": False,
        "sort_order": 8,
    },
]

COMP_BY_CODE = {c["code"]: c for c in COMPETITIONS}
COMP_BY_ESPN = {c["espn_slug"]: c for c in COMPETITIONS}

# Trusted news domains whitelist (PRD §7.1)
WHITELIST_DOMAINS = {
    "bbc.co.uk": "BBC Sport",
    "bbc.com": "BBC Sport",
    "theguardian.com": "The Guardian",
    "skysports.com": "Sky Sports",
    "espn.com": "ESPN FC",
    "espn.co.uk": "ESPN FC",
    "uefa.com": "UEFA.com",
    "premierleague.com": "Premier League",
    "bundesliga.com": "Bundesliga.com",
    "ligue1.com": "Ligue 1",
    "legaseriea.it": "Lega Serie A",
    "laliga.com": "LaLiga",
    "marca.com": "Marca",
    "as.com": "AS",
    "gazzetta.it": "La Gazzetta dello Sport",
    "kicker.de": "Kicker",
    "lequipe.fr": "L'Équipe",
    "goal.com": "GOAL",
}

RSS_FEEDS = [
    ("BBC Sport", "bbc.co.uk", "https://feeds.bbci.co.uk/sport/football/rss.xml"),
    ("The Guardian", "theguardian.com", "https://www.theguardian.com/football/rss"),
    ("Sky Sports", "skysports.com", "https://www.skysports.com/rss/12040"),
]

# Historical seasons for Dixon-Coles fitting & 3-season backtest
HISTORICAL_SEASONS = ["2023-24", "2024-25", "2025-26"]


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def to_wib(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(WIB)


def is_dini_hari_wib(dt: datetime) -> bool:
    """True when WIB local hour is between 00:00 and 05:59 (PRD US-01)."""
    w = to_wib(dt)
    return 0 <= w.hour <= 5


def extract_domain(url: str | None) -> str:
    if not url or any(ord(char) < 32 or ord(char) == 127 for char in url):
        return ""
    try:
        parsed = urlsplit(url.strip())
        if parsed.scheme.lower() not in ("http", "https") or not parsed.netloc or parsed.username or parsed.password:
            return ""
        host = (parsed.hostname or "").lower().removeprefix("www.")
        if not host or not host.isascii() or parsed.port is not None and not (1 <= parsed.port <= 65535):
            return ""
        return host
    except ValueError:
        return ""


def is_whitelisted_url(url: str | None) -> tuple[bool, str, str]:
    """Return (allowed, matched_domain, display_name) against PRD §7.1 whitelist."""
    host = extract_domain(url)
    if not host:
        return False, "", ""
    for dom, label in WHITELIST_DOMAINS.items():
        if host == dom or host.endswith("." + dom):
            return True, dom, label
    return False, host, ""
