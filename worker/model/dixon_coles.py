"""Dixon-Coles bivariate Poisson model with Home/Away splits, temperature calibration, and knockout simulator."""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

import numpy as np
from scipy.optimize import minimize

MAX_GOALS = 6
DEFAULT_HOME_ADV = 0.25
DEFAULT_RHO = -0.075
# Temperature scaling calibrated on 3-season walk-forward backtest (fixes 80-100% overconfidence)
DEFAULT_CALIBRATION_TEMP = 1.12
LEAGUE_CALIBRATION_TEMP: dict[str, float] = {
    "EPL": 1.08,
    "BL1": 1.08,
    "FL1": 1.08,
    "SA": 1.05,
    "PD": 1.04,
    "UCL": 1.08,
    "UEL": 1.08,
    "UECL": 1.10,
}


def league_temperature(comp_code: str) -> float:
    return LEAGUE_CALIBRATION_TEMP.get(comp_code, DEFAULT_CALIBRATION_TEMP)


def dixon_coles_tau(x: int, y: int, lam: float, mu: float, rho: float) -> float:
    """Dixon-Coles (1997) low-score dependence correction."""
    if x == 0 and y == 0:
        return max(0.05, 1.0 - lam * mu * rho)
    if x == 0 and y == 1:
        return max(0.05, 1.0 + lam * rho)
    if x == 1 and y == 0:
        return max(0.05, 1.0 + mu * rho)
    if x == 1 and y == 1:
        return max(0.05, 1.0 - rho)
    return 1.0


def score_matrix(lam_home: float, lam_away: float, rho: float = DEFAULT_RHO, max_goals: int = MAX_GOALS) -> np.ndarray:
    """Joint probabilities; max_goals is minimum support, omitted joint tail < 1e-8."""
    lam = float(np.clip(lam_home, 0.15, 4.8))
    mu = float(np.clip(lam_away, 0.15, 4.8))

    n = max(1, max_goals)
    for rate in (lam, mu):
        term = total = math.exp(-rate)
        k = 0
        while k < n or 1.0 - total > 5e-9:
            k += 1
            term *= rate / k
            total += term
        n = max(n, k)
    g = np.arange(n + 1)
    fact = np.array([math.factorial(int(k)) for k in g], dtype=float)
    p_h = np.exp(-lam) * (lam ** g) / fact
    p_a = np.exp(-mu) * (mu ** g) / fact
    mat = np.outer(p_h, p_a)

    for x in (0, 1):
        for y in (0, 1):
            mat[x, y] *= dixon_coles_tau(x, y, lam, mu, rho)

    total = float(mat.sum())
    if total > 0:
        mat /= total
    return mat


def calibrate_1x2(
    p_home: float,
    p_draw: float,
    p_away: float,
    temperature: float = DEFAULT_CALIBRATION_TEMP,
) -> tuple[float, float, float]:
    """Smooth temperature scaling in log-probability space to eliminate extreme-favorite overconfidence."""
    t = max(0.7, min(1.5, temperature))
    eps = 1e-6
    vh = max(eps, p_home) ** (1.0 / t)
    vd = max(eps, p_draw) ** (1.0 / t)
    va = max(eps, p_away) ** (1.0 / t)
    s = vh + vd + va
    return vh / s, vd / s, va / s


def matrix_to_1x2(
    mat: np.ndarray,
    temperature: float = DEFAULT_CALIBRATION_TEMP,
) -> tuple[float, float, float]:
    """Return calibrated floating probabilities (p_home, p_draw, p_away) summing to 1.0."""
    p_home = float(np.tril(mat, k=-1).sum())
    p_draw = float(np.trace(mat))
    p_away = float(np.triu(mat, k=1).sum())
    s = p_home + p_draw + p_away
    if s <= 0:
        return 1 / 3, 1 / 3, 1 / 3
    ph, pd, pa = p_home / s, p_draw / s, p_away / s
    if abs(temperature - 1.0) > 1e-4:
        return calibrate_1x2(ph, pd, pa, temperature=temperature)
    return ph, pd, pa


def round_1x2_to_100(p_home: float, p_draw: float, p_away: float) -> tuple[int, int, int]:
    """Round probabilities to integers summing strictly to 100 (PRD F-06)."""
    raw = [p_home * 100.0, p_draw * 100.0, p_away * 100.0]
    ints = [max(1, int(round(v))) for v in raw]
    diff = 100 - sum(ints)
    if diff != 0:
        idx = int(np.argmax(raw))
        ints[idx] = max(1, ints[idx] + diff)
    return ints[0], ints[1], ints[2]


def dominant_1x2(p_home: int, p_draw: int, p_away: int) -> str:
    """Consistent 1X2 outcome selector across score extraction, conclusion, and evaluation."""
    if p_draw >= p_home and p_draw >= p_away:
        return "D"
    # True dead-heat toss-up (e.g. 35/30/35 or 36/29/35) -> tactical draw call
    if abs(p_home - p_away) <= 1 and p_draw >= 29:
        return "D"
    return "H" if p_home >= p_away else "A"


def extract_top_scores(
    mat: np.ndarray,
    p_home_int: int,
    p_draw_int: int,
    p_away_int: int,
    top_k: int = 6,
) -> list[dict[str, Any]]:
    """Extract primary predicted score + alternatives, enforcing F-08 outcome consistency."""
    dominant = dominant_1x2(p_home_int, p_draw_int, p_away_int)

    all_cells = []
    for h in range(mat.shape[0]):
        for a in range(mat.shape[1]):
            outcome = "H" if h > a else ("A" if a > h else "D")
            all_cells.append({"score": f"{h}-{a}", "prob": round(float(mat[h, a]) * 100.0, 1), "outcome": outcome})
    all_cells.sort(key=lambda c: c["prob"], reverse=True)

    primary = next((c for c in all_cells if c["outcome"] == dominant), all_cells[0])
    chosen = [{"score": primary["score"], "prob": primary["prob"]}]
    for c in all_cells:
        if len(chosen) >= top_k:
            break
        if c["score"] == primary["score"]:
            continue
        chosen.append({"score": c["score"], "prob": c["prob"]})
    return chosen


def confidence_label(p_home: int, p_draw: int, p_away: int) -> str:
    """PRD F-09 confidence tiers."""
    mx = max(p_home, p_draw, p_away)
    if mx >= 60:
        return "Tinggi"
    if mx >= 45:
        return "Sedang"
    return "Rendah"


def simulate_knockout_progression(
    mat: np.ndarray,
    agg_home_before: int,
    agg_away_before: int,
    lam_home: float,
    lam_away: float,
) -> tuple[int, int]:
    """Compute 2nd-leg qualification % (90m + extra time Poisson + 50/50 penalties, PRD F-12)."""
    p_qual_home = 0.0
    p_qual_away = 0.0
    et_mat = score_matrix(lam_home / 3.0, lam_away / 3.0, rho=0.0, max_goals=3)
    et_h, et_d, et_a = matrix_to_1x2(et_mat, temperature=1.0)
    et_home_win = et_h + 0.5 * et_d
    et_away_win = et_a + 0.5 * et_d

    for h in range(mat.shape[0]):
        for a in range(mat.shape[1]):
            p = float(mat[h, a])
            tot_h = agg_home_before + h
            tot_a = agg_away_before + a
            if tot_h > tot_a:
                p_qual_home += p
            elif tot_a > tot_h:
                p_qual_away += p
            else:
                p_qual_home += p * et_home_win
                p_qual_away += p * et_away_win

    s = p_qual_home + p_qual_away
    if s <= 0:
        return 50, 50
    qh = int(round((p_qual_home / s) * 100))
    qh = max(1, min(99, qh))
    return qh, 100 - qh


@dataclass
class LeagueDCParams:
    teams: list[str]
    attack: dict[str, float]
    defense: dict[str, float]
    home_adv: float
    intercept: float
    rho: float
    # Shrunk venue-specific residuals: home_att_delta, home_def_delta, away_att_delta, away_def_delta
    home_att_delta: dict[str, float] = field(default_factory=dict)
    home_def_delta: dict[str, float] = field(default_factory=dict)
    away_att_delta: dict[str, float] = field(default_factory=dict)
    away_def_delta: dict[str, float] = field(default_factory=dict)

    def team_home_params(self, team_key: str) -> tuple[float, float] | None:
        if team_key not in self.attack:
            return None
        return (
            self.attack[team_key] + self.home_att_delta.get(team_key, 0.0),
            self.defense[team_key] + self.home_def_delta.get(team_key, 0.0),
        )

    def team_away_params(self, team_key: str) -> tuple[float, float] | None:
        if team_key not in self.attack:
            return None
        return (
            self.attack[team_key] + self.away_att_delta.get(team_key, 0.0),
            self.defense[team_key] + self.away_def_delta.get(team_key, 0.0),
        )


def fit_dixon_coles_league(
    matches: list[dict[str, Any]],
    ref_date: str | None = None,
    xi: float = 0.0020,
    l2_reg: float = 0.12,
) -> LeagueDCParams:
    """Fit time-decayed Dixon-Coles attack/defense + Empirical-Bayes Home/Away splits via L-BFGS-B."""
    if not matches:
        return LeagueDCParams([], {}, {}, DEFAULT_HOME_ADV, 0.15, DEFAULT_RHO)

    team_set = sorted({m["home_key"] for m in matches} | {m["away_key"] for m in matches})
    t_idx = {t: i for i, t in enumerate(team_set)}
    n_teams = len(team_set)

    h_idx = np.array([t_idx[m["home_key"]] for m in matches], dtype=int)
    a_idx = np.array([t_idx[m["away_key"]] for m in matches], dtype=int)
    hg = np.array([m["home_goals"] for m in matches], dtype=float)
    ag = np.array([m["away_goals"] for m in matches], dtype=float)

    if ref_date is None:
        ref_dt = datetime.strptime(matches[-1]["date"][:10], "%Y-%m-%d")
    else:
        ref_dt = datetime.strptime(ref_date[:10], "%Y-%m-%d")

    days_ago = np.array(
        [max(0, (ref_dt - datetime.strptime(m["date"][:10], "%Y-%m-%d")).days) for m in matches],
        dtype=float,
    )
    weights = np.exp(-xi * days_ago)

    x0 = np.zeros(2 * n_teams + 2, dtype=float)
    x0[-2] = DEFAULT_HOME_ADV
    x0[-1] = math.log(max(0.8, float(np.mean(ag))))

    def nll_and_grad(params: np.ndarray) -> tuple[float, np.ndarray]:
        att = params[:n_teams]
        defn = params[n_teams : 2 * n_teams]
        h_adv = params[-2]
        mu0 = params[-1]

        raw_log_lam = mu0 + h_adv + att[h_idx] - defn[a_idx]
        raw_log_mu = mu0 + att[a_idx] - defn[h_idx]
        log_lam = np.clip(raw_log_lam, -3.0, 2.5)
        log_mu = np.clip(raw_log_mu, -3.0, 2.5)
        lam = np.exp(log_lam)
        mu = np.exp(log_mu)

        loss = float(np.sum(weights * (lam - hg * log_lam + mu - ag * log_mu)))
        loss += 0.5 * l2_reg * float(np.sum(att ** 2) + np.sum(defn ** 2))

        d_lam = weights * (lam - hg) * ((raw_log_lam > -3.0) & (raw_log_lam < 2.5))
        d_mu = weights * (mu - ag) * ((raw_log_mu > -3.0) & (raw_log_mu < 2.5))

        grad = np.zeros_like(params)
        np.add.at(grad[:n_teams], h_idx, d_lam)
        np.add.at(grad[:n_teams], a_idx, d_mu)
        np.add.at(grad[n_teams : 2 * n_teams], a_idx, -d_lam)
        np.add.at(grad[n_teams : 2 * n_teams], h_idx, -d_mu)
        grad[:n_teams] += l2_reg * att
        grad[n_teams : 2 * n_teams] += l2_reg * defn
        grad[-2] = float(np.sum(d_lam))
        grad[-1] = float(np.sum(d_lam + d_mu))
        return loss, grad

    res = minimize(nll_and_grad, x0, jac=True, method="L-BFGS-B", options={"maxiter": 120})
    if not res.success or not np.all(np.isfinite(res.x)) or not np.isfinite(res.fun):
        raise RuntimeError(f"Dixon-Coles optimization failed: {res.message}")
    p = res.x
    att = p[:n_teams] - float(np.mean(p[:n_teams]))
    defn = p[n_teams : 2 * n_teams] - float(np.mean(p[n_teams : 2 * n_teams]))
    h_adv = float(np.clip(p[-2], 0.05, 0.55))
    mu0 = float(np.clip(p[-1], -0.4, 0.7))

    lam_v = np.exp(np.clip(mu0 + h_adv + att[h_idx] - defn[a_idx], -3.0, 2.5))
    mu_v = np.exp(np.clip(mu0 + att[a_idx] - defn[h_idx], -3.0, 2.5))

    # Empirical-Bayes Home/Away venue-specific residual splits (shrunk heavily by prior=16 games)
    prior_w = 16.0
    home_att_d: dict[str, float] = {}
    home_def_d: dict[str, float] = {}
    away_att_d: dict[str, float] = {}
    away_def_d: dict[str, float] = {}

    for i, t in enumerate(team_set):
        hm = h_idx == i
        am = a_idx == i
        wh = float(np.sum(weights[hm]))
        wa = float(np.sum(weights[am]))
        if wh > 1.0:
            obs_gf_h = float(np.sum(weights[hm] * hg[hm]))
            exp_gf_h = float(np.sum(weights[hm] * lam_v[hm]))
            obs_ga_h = float(np.sum(weights[hm] * ag[hm]))
            exp_ga_h = float(np.sum(weights[hm] * mu_v[hm]))
            shrink_h = wh / (wh + prior_w)
            home_att_d[t] = float(np.clip(shrink_h * math.log((obs_gf_h + 1.5) / (exp_gf_h + 1.5)), -0.18, 0.18))
            home_def_d[t] = float(np.clip(-shrink_h * math.log((obs_ga_h + 1.5) / (exp_ga_h + 1.5)), -0.18, 0.18))
        if wa > 1.0:
            obs_gf_a = float(np.sum(weights[am] * ag[am]))
            exp_gf_a = float(np.sum(weights[am] * mu_v[am]))
            obs_ga_a = float(np.sum(weights[am] * hg[am]))
            exp_ga_a = float(np.sum(weights[am] * lam_v[am]))
            shrink_a = wa / (wa + prior_w)
            away_att_d[t] = float(np.clip(shrink_a * math.log((obs_gf_a + 1.5) / (exp_gf_a + 1.5)), -0.18, 0.18))
            away_def_d[t] = float(np.clip(-shrink_a * math.log((obs_ga_a + 1.5) / (exp_ga_a + 1.5)), -0.18, 0.18))

    low_mask = (hg <= 1) & (ag <= 1)
    best_rho = DEFAULT_RHO
    if np.any(low_mask):
        best_ll = -1e18
        for rho_cand in np.linspace(-0.15, 0.05, 21):
            ll = 0.0
            for x_i, y_i, l_i, m_i, w_i in zip(
                hg[low_mask], ag[low_mask], lam_v[low_mask], mu_v[low_mask], weights[low_mask]
            ):
                t = dixon_coles_tau(int(x_i), int(y_i), float(l_i), float(m_i), float(rho_cand))
                ll += float(w_i) * math.log(max(1e-6, t))
            if ll > best_ll:
                best_ll = ll
                best_rho = float(rho_cand)

    return LeagueDCParams(
        teams=team_set,
        attack={t: float(att[i]) for i, t in enumerate(team_set)},
        defense={t: float(defn[i]) for i, t in enumerate(team_set)},
        home_adv=h_adv,
        intercept=mu0,
        rho=best_rho,
        home_att_delta=home_att_d,
        home_def_delta=home_def_d,
        away_att_delta=away_att_d,
        away_def_delta=away_def_d,
    )


def compute_brier(p_home: float, p_draw: float, p_away: float, actual: str) -> float:
    yh = 1.0 if actual == "H" else 0.0
    yd = 1.0 if actual == "D" else 0.0
    ya = 1.0 if actual == "A" else 0.0
    return ((p_home - yh) ** 2 + (p_draw - yd) ** 2 + (p_away - ya) ** 2) / 3.0


def compute_log_loss(p_home: float, p_draw: float, p_away: float, actual: str) -> float:
    p = p_home if actual == "H" else (p_draw if actual == "D" else p_away)
    return -math.log(max(1e-6, min(1.0, p)))
