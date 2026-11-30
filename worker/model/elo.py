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
            base = LEAGUE_BASE_ELO.get(comp_code, 1500.0)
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
        delta = self.k_factor * mult * (actual_h - exp_h)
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
