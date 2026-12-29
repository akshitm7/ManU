"""Team strengths from results: a time-weighted Poisson goals model with a low-score correction.

log(home goals) = base + home edge + attack(home) - defence(away); likewise for the away side.
Each club's strength is its division's level plus a deviation that is shrunk toward zero, so a
club with little evidence stays near its division's average.
"""
from dataclasses import dataclass
from datetime import datetime

import numpy as np
from scipy.optimize import minimize_scalar
from scipy.special import factorial

from united.domain import Match

MAX_GOALS = 10
_BASE, _HOME, _LEVEL_ATTACK, _LEVEL_DEFENCE, _FIRST = 0, 1, 2, 3, 4


@dataclass(frozen=True)
class ModelConfig:
    half_life_days: float
    shrinkage: float
    xg_weight: float = 0.0


@dataclass(frozen=True)
class Draws:
    """Many plausible versions of every club's strength: arrays are (draw, team)."""
    teams: list[str]
    base: np.ndarray
    home: np.ndarray
    attack: np.ndarray
    defence: np.ndarray


@dataclass(frozen=True)
class Strengths:
    teams: list[str]
    lower: np.ndarray  # 1.0 for clubs whose latest match was in the second tier
    params: np.ndarray
    cov: np.ndarray
    rho: float

    def _unpack(self, params: np.ndarray) -> Draws:
        n = len(self.teams)
        level = params[:, [_LEVEL_ATTACK]] * self.lower, params[:, [_LEVEL_DEFENCE]] * self.lower
        return Draws(self.teams, params[:, _BASE], params[:, _HOME],
                     params[:, _FIRST:_FIRST + n] + level[0], params[:, _FIRST + n:] + level[1])

    def attack(self, team: str) -> float:
        return float(self._unpack(self.params[None]).attack[0, self.teams.index(team)])

    def defence(self, team: str) -> float:
        return float(self._unpack(self.params[None]).defence[0, self.teams.index(team)])

    def rates(self, home: str, away: str) -> tuple[float, float]:
        d, h, a = self._unpack(self.params[None]), self.teams.index(home), self.teams.index(away)
        return (float(np.exp(d.base + d.home + d.attack[:, h] - d.defence[:, a])[0]),
                float(np.exp(d.base + d.attack[:, a] - d.defence[:, h])[0]))

    def sample(self, n: int, rng: np.random.Generator) -> Draws:
        noise = rng.standard_normal((n, len(self.params))) @ np.linalg.cholesky(self.cov).T
        return self._unpack(self.params + noise)


def low_score_factor(home_goals, away_goals, lam, mu, rho):
    """Dixon-Coles adjustment: goals are slightly dependent in 0-0, 1-0, 0-1 and 1-1 games."""
    return np.select(
        [(home_goals == 0) & (away_goals == 0), (home_goals == 0) & (away_goals == 1),
         (home_goals == 1) & (away_goals == 0), (home_goals == 1) & (away_goals == 1)],
        [1 - lam * mu * rho, 1 + lam * rho, 1 + mu * rho, np.full_like(lam, 1 - rho)], 1.0)


def fit(matches: list[Match], as_of: datetime, cfg: ModelConfig) -> Strengths:
    used = sorted((m for m in matches if m.date < as_of and m.home_goals is not None), key=lambda m: m.date)
    if not used:
        raise ValueError("no matches before this date")
    latest = {}
    for m in used:
        latest[m.home] = latest[m.away] = m.division
    teams = sorted(latest)
    index = {t: i for i, t in enumerate(teams)}
    lower = np.array([float(latest[t] != "E0") for t in teams])
    n, k = len(used), len(teams)
    h = np.array([index[m.home] for m in used])
    a = np.array([index[m.away] for m in used])
    goals = np.array([(m.home_goals, m.away_goals) for m in used], float)
    target = goals.copy()
    if cfg.xg_weight:
        for i, m in enumerate(used):
            if m.home_xg is not None and m.away_xg is not None:
                target[i] = (1 - cfg.xg_weight) * goals[i] + cfg.xg_weight * np.array([m.home_xg, m.away_xg])
    age = np.array([(as_of - m.date).total_seconds() / 86400 for m in used])
    weight = 0.5 ** (age / cfg.half_life_days)

    # One row per side per match.
    X = np.zeros((2 * n, _FIRST + 2 * k))
    rows = np.arange(n)
    X[:, _BASE] = 1
    X[rows, _HOME] = 1
    for offset, scoring, conceding in ((0, h, a), (n, a, h)):
        X[rows + offset, _FIRST + scoring] = 1
        X[rows + offset, _FIRST + k + conceding] = -1
        X[rows + offset, _LEVEL_ATTACK] = lower[scoring]
        X[rows + offset, _LEVEL_DEFENCE] = -lower[conceding]
    y, w = np.concatenate([target[:, 0], target[:, 1]]), np.concatenate([weight, weight])
    penalty = np.full(X.shape[1], cfg.shrinkage, float)
    penalty[[_BASE, _HOME]] = 1e-6
    penalty[[_LEVEL_ATTACK, _LEVEL_DEFENCE]] = 1.0

    beta = np.zeros(X.shape[1])
    beta[_BASE] = np.log(max(np.average(y, weights=w), 0.1))
    for _ in range(50):
        rate = np.exp(np.clip(X @ beta, -6, 4))
        hessian = (X * (w * rate)[:, None]).T @ X + np.diag(penalty)
        step = np.linalg.solve(hessian, X.T @ (w * (y - rate)) - penalty * beta)
        beta += np.clip(step, -1, 1)
        if np.abs(step).max() < 1e-8:
            break
    else:
        raise ValueError("the strength model did not settle")

    rate = np.exp(X @ beta)
    lam, mu = rate[:n], rate[n:]

    def loss(rho: float) -> float:
        factor = low_score_factor(goals[:, 0], goals[:, 1], lam, mu, rho)
        return -float(weight @ np.log(np.clip(factor, 1e-9, None)))
    rho = float(minimize_scalar(loss, bounds=(-0.15, 0.1), method="bounded").x)
    return Strengths(teams, lower, beta, np.linalg.inv(hessian), rho)


def score_grid(lam: float, mu: float, rho: float) -> np.ndarray:
    """Probability of every score from 0-0 to 10-10, home goals down the side."""
    goals = np.arange(MAX_GOALS + 1)
    grid = np.outer(lam ** goals / factorial(goals), mu ** goals / factorial(goals))  # scaled to sum to 1 below
    hg, ag = np.meshgrid(goals, goals, indexing="ij")
    grid *= np.clip(low_score_factor(hg, ag, np.full(grid.shape, lam), np.full(grid.shape, mu), rho), 0, None)
    return grid / grid.sum()


def score_matrix(s: Strengths, home: str, away: str) -> np.ndarray:
    return score_grid(*s.rates(home, away), s.rho)


def outcome_probs(s: Strengths, home: str, away: str) -> tuple[float, float, float]:
    grid = score_matrix(s, home, away)
    return float(np.tril(grid, -1).sum()), float(np.trace(grid)), float(np.triu(grid, 1).sum())
