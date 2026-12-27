"""Dynamic Club Elo rating engine with league priors and standings-calibrated fallback."""

from __future__ import annotations

import math
from typing import Any

LEAGUE_BASE_ELO = {
    "EPL": 1620.0,
    "PD": 1590.0,
    "BL1": 1570.0,
    "SA": 1580.0,
    "FL1": 1530.0,
    "PT1": 1495.0,
    "NL1": 1490.0,
    "TR1": 1465.0,
    "BE1": 1465.0,
    "AT1": 1435.0,
    "UCL": 1550.0,
    "UEL": 1480.0,
    "UECL": 1420.0,
}
UEFA_COMPS = {"UCL", "UEL", "UECL"}

# Pre-2023-24 (as of July 2023, strictly pre-backtest) European club Elo baseline priors
CLUB_ELO_PRIORS: dict[str, float] = {
    # England
    "man city": 1910.0, "liverpool": 1825.0, "arsenal": 1820.0, "newcastle": 1765.0,
    "man utd": 1760.0, "brighton": 1735.0, "aston villa": 1720.0, "tottenham": 1715.0,
    "brentford": 1705.0, "chelsea": 1695.0, "fulham": 1665.0, "crystal palace": 1655.0,
    "west ham": 1665.0, "wolves": 1625.0, "bournemouth": 1600.0, "nottingham forest": 1595.0,
    "everton": 1595.0, "burnley": 1585.0, "leicester": 1610.0, "leeds": 1585.0,
    "southampton": 1565.0, "ipswich": 1525.0, "sheffield utd": 1530.0, "luton": 1505.0,
    # Spain
    "real madrid": 1875.0, "barcelona": 1835.0, "atletico madrid": 1790.0, "real sociedad": 1725.0,
    "villarreal": 1705.0, "real betis": 1685.0, "athletic bilbao": 1690.0, "sevilla": 1675.0,
    "osasuna": 1645.0, "girona": 1625.0, "rayo vallecano": 1620.0, "mallorca": 1615.0,
    "celta vigo": 1610.0, "valencia": 1605.0, "getafe": 1595.0, "cadiz": 1565.0,
    "almeria": 1550.0, "granada": 1545.0, "las palmas": 1540.0, "alaves": 1545.0,
    "espanyol": 1555.0, "valladolid": 1535.0, "leganes": 1530.0,
    # Germany
    "bayern munich": 1865.0, "dortmund": 1790.0, "leipzig": 1785.0, "leverkusen": 1735.0,
    "union berlin": 1695.0, "freiburg": 1690.0, "frankfurt": 1675.0, "wolfsburg": 1655.0,
    "mainz": 1635.0, "monchengladbach": 1625.0, "cologne": 1610.0, "hoffenheim": 1605.0,
    "werder bremen": 1575.0, "augsburg": 1565.0, "bochum": 1555.0, "stuttgart": 1605.0,
    "heidenheim": 1515.0, "darmstadt": 1495.0, "st pauli": 1520.0, "holstein kiel": 1500.0,
    # Italy
    "napoli": 1825.0, "inter": 1830.0, "ac milan": 1775.0, "juventus": 1765.0,
    "lazio": 1735.0, "roma": 1730.0, "atalanta": 1735.0, "fiorentina": 1695.0,
    "bologna": 1655.0, "torino": 1650.0, "monza": 1630.0, "udinese": 1615.0,
    "sassuolo": 1600.0, "empoli": 1580.0, "salernitana": 1560.0, "lecce": 1565.0,
    "verona": 1560.0, "frosinone": 1515.0, "genoa": 1545.0, "cagliari": 1535.0,
    "parma": 1535.0, "como": 1525.0, "venezia": 1510.0,
    # France
    "psg": 1815.0, "lens": 1735.0, "marseille": 1705.0, "rennes": 1695.0,
    "lille": 1690.0, "monaco": 1680.0, "lyon": 1665.0, "nice": 1660.0,
    "reims": 1615.0, "lorient": 1585.0, "clermont": 1585.0, "montpellier": 1585.0,
    "toulouse": 1575.0, "nantes": 1555.0, "strasbourg": 1565.0, "brest": 1560.0,
    "auxerre": 1530.0, "le havre": 1505.0, "metz": 1495.0, "saint etienne": 1505.0, "angers": 1485.0,
    # Cross-border European regulars (UEFA 5-year coefficient baseline as of July 2023)
    "sporting cp": 1685.0, "benfica": 1690.0, "porto": 1675.0, "braga": 1590.0,
    "psv": 1665.0, "feyenoord": 1655.0, "ajax": 1630.0, "az alkmaar": 1585.0, "twente": 1575.0,
    "club brugge": 1600.0, "union sg": 1605.0, "anderlecht": 1545.0, "gent": 1560.0, "genk": 1560.0,
    "galatasaray": 1605.0, "fenerbahce": 1600.0, "besiktas": 1545.0,
    "salzburg": 1615.0, "sturm graz": 1530.0, "lask": 1515.0, "rapid vienna": 1495.0,
    "celtic": 1590.0, "rangers": 1580.0, "shakhtar donetsk": 1580.0, "dinamo kyiv": 1520.0,
    "dinamo zagreb": 1565.0, "olympiacos": 1580.0, "paok": 1560.0, "panathinaikos": 1535.0,
    "aek athens": 1535.0, "slavia prague": 1590.0, "sparta prague": 1575.0, "viktoria plzen": 1550.0,
    "bodo glimt": 1580.0, "molde": 1525.0, "copenhagen": 1575.0, "midtjylland": 1545.0,
    "young boys": 1555.0, "ferencvaros": 1515.0, "qarabag": 1525.0, "malmo": 1495.0,
    "crvena zvezda": 1545.0, "slovan bratislava": 1465.0, "legia warsaw": 1505.0,
    "lech poznan": 1505.0, "fcsb": 1480.0,
}


def goal_diff_multiplier(gd: int) -> float:
    agd = abs(gd)
    if agd <= 1:
        return 1.0
    if agd == 2:
        return 1.5
    return (11.0 + agd) / 8.0


def expected_score(elo_home: float, elo_away: float, home_adv: float = 65.0) -> float:
    return 1.0 / (1.0 + 10.0 ** (-(elo_home + home_adv - elo_away) / 400.0))


class EloEngine:
    def __init__(self, k_factor: float = 20.0, home_adv: float = 65.0) -> None:
        self.k_factor = k_factor
        self.home_adv = home_adv
        self.ratings: dict[str, float] = {}
        self.team_league: dict[str, str] = {}

    def has(self, team_key: str) -> bool:
        return team_key in self.ratings

    def get(self, team_key: str, comp_code: str = "EPL") -> float:
        if team_key not in self.ratings:
            base = CLUB_ELO_PRIORS.get(team_key, LEAGUE_BASE_ELO.get(comp_code, 1500.0))
            self.ratings[team_key] = base
            self.team_league[team_key] = comp_code
        return self.ratings[team_key]

    def estimate_unknown_elo(
        self,
        comp_code: str,
        rank: int | None = None,
        total_teams: int | None = None,
        ppg: float | None = None,
        gd_per_game: float | None = None,
    ) -> float:
        """Estimate realistic Elo for clubs outside the 5 historical OpenFootball leagues (e.g. UCL/UEL/UECL or promoted clubs)."""
        base = LEAGUE_BASE_ELO.get(comp_code, 1460.0)
        # Non-top-5 clubs in European cups start slightly below league average unless standings prove otherwise
        if comp_code in ("UCL", "UEL", "UECL"):
            base -= 75.0
        else:
            # Newly promoted domestic league clubs average ~90 Elo below league mean
            base -= 90.0

        adj = 0.0
        if ppg is not None:
            # Neutral PPG ~1.35; strong 2.2 PPG -> +125 Elo; weak 0.4 PPG -> -140 Elo
            adj += max(-180.0, min(180.0, (ppg - 1.35) * 145.0))
        elif rank is not None and total_teams and total_teams > 1:
            pct = 1.0 - (rank - 1) / (total_teams - 1)  # 1.0 = top, 0.0 = bottom
            adj += (pct - 0.5) * 240.0
        if gd_per_game is not None:
            adj += max(-90.0, min(90.0, gd_per_game * 45.0))
        return round(max(1220.0, min(1760.0, base + adj)), 1)

    def regress_between_seasons(self, comp_code: str, factor: float = 0.15) -> None:
        mean = LEAGUE_BASE_ELO.get(comp_code, 1500.0)
        for tk, lg in list(self.team_league.items()):
            if lg == comp_code:
                self.ratings[tk] = self.ratings[tk] * (1.0 - factor) + mean * factor

    def update(self, home_key: str, away_key: str, hg: int, ag: int, comp_code: str = "EPL") -> tuple[float, float]:
        rh = self.get(home_key, comp_code)
        ra = self.get(away_key, comp_code)
        h_adv = 80.0 if comp_code in UEFA_COMPS else self.home_adv
        exp_h = expected_score(rh, ra, h_adv)
        actual_h = 1.0 if hg > ag else (0.5 if hg == ag else 0.0)
        mult = goal_diff_multiplier(hg - ag)
        eff_k = self.k_factor * 1.15 if comp_code in UEFA_COMPS else self.k_factor
        delta = eff_k * mult * (actual_h - exp_h)
        self.ratings[home_key] = rh + delta
        self.ratings[away_key] = ra - delta
        return self.ratings[home_key], self.ratings[away_key]

    def fit_history(self, matches: list[dict[str, Any]]) -> dict[str, float]:
        last_season_by_comp: dict[str, str] = {}
        for m in sorted(matches, key=lambda x: x["date"]):
            comp = m["competition_code"]
            season = m.get("season") or ""
            prev_season = last_season_by_comp.get(comp)
            if prev_season and prev_season != season:
                self.regress_between_seasons(comp, factor=0.15)
            last_season_by_comp[comp] = season
            self.update(m["home_key"], m["away_key"], m["home_goals"], m["away_goals"], comp)
        return dict(self.ratings)


def elo_to_lambda_shift(elo_home: float, elo_away: float) -> tuple[float, float]:
    """Convert Elo gap into multiplicative expected-goal modifiers (wider range for mismatches like 1866 vs 1330)."""
    diff = elo_home - elo_away
    # +400 Elo gap -> exp(+0.53) = 1.70x attack, exp(-0.53) = 0.59x concede
    shift = max(-0.62, min(0.62, diff / 750.0))
    return math.exp(shift), math.exp(-shift)
