"""Dynamic Club Elo rating engine (zero external API dependency)."""

from __future__ import annotations

import math
from typing import Any

LEAGUE_BASE_ELO = {
    "EPL": 1610.0,
    "PD": 1585.0,
    "BL1": 1565.0,
    "SA": 1575.0,
    "FL1": 1525.0,
    "UCL": 1550.0,
    "UEL": 1490.0,
    "UECL": 1440.0,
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

    def get(self, team_key: str, comp_code: str = "EPL") -> float:
        if team_key not in self.ratings:
            base = LEAGUE_BASE_ELO.get(comp_code, 1500.0)
            self.ratings[team_key] = base
            self.team_league[team_key] = comp_code
        return self.ratings[team_key]

    def regress_between_seasons(self, comp_code: str, factor: float = 0.15) -> None:
        mean = LEAGUE_BASE_ELO.get(comp_code, 1500.0)
        for tk, lg in list(self.team_league.items()):
            if lg == comp_code:
                self.ratings[tk] = self.ratings[tk] * (1.0 - factor) + mean * factor

    def update(self, home_key: str, away_key: str, hg: int, ag: int, comp_code: str = "EPL") -> tuple[float, float]:
        rh = self.get(home_key, comp_code)
        ra = self.get(away_key, comp_code)
        exp_h = expected_score(rh, ra, self.home_adv)
        actual_h = 1.0 if hg > ag else (0.5 if hg == ag else 0.0)
        mult = goal_diff_multiplier(hg - ag)
        delta = self.k_factor * mult * (actual_h - exp_h)
        self.ratings[home_key] = rh + delta
        self.ratings[away_key] = ra - delta
        return self.ratings[home_key], self.ratings[away_key]

    def fit_history(self, matches: list[dict[str, Any]]) -> dict[str, float]:
        """Chronologically process historical matches and return final Elo ratings."""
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
    """Convert Elo gap into multiplicative expected-goal modifiers (clamped safely)."""
    diff = elo_home - elo_away
    # +200 Elo => ~+22% attack / -18% concede (symmetric in log-space)
    shift = max(-0.42, min(0.42, diff / 900.0))
    return math.exp(shift), math.exp(-shift)
