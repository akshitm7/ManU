"""League table, and the rest of the season played out thousands of times."""
from dataclasses import dataclass
from typing import Literal

import numpy as np
from scipy.special import factorial

from united.domain import Fixture
from united.sources import Standing
from united.strength import MAX_GOALS, Draws, Strengths, low_score_factor

Outcome = Literal["H", "D", "A"]
_CODE = {"H": 1, "D": 0, "A": -1}


@dataclass(frozen=True)
class Row:
    team: str
    played: int
    points: int
    gd: int
    gf: int


def _totals(fixtures: list[Fixture], deductions: dict[str, int]) -> dict[str, list[int]]:
    """Played, points, goal difference and goals for, by club."""
    totals = {t: [0, -deductions.get(t, 0), 0, 0] for f in fixtures for t in (f.home, f.away)}
    for f in fixtures:
        if f.finished:
            for team, scored, conceded in ((f.home, f.home_goals, f.away_goals),
                                           (f.away, f.away_goals, f.home_goals)):
                t = totals[team]
                t[0] += 1
                t[1] += 3 if scored > conceded else int(scored == conceded)
                t[2] += scored - conceded
                t[3] += scored
    return totals


def table(fixtures: list[Fixture], deductions: dict[str, int]) -> list[Row]:
    rows = [Row(team, *t) for team, t in _totals(fixtures, deductions).items()]
    return sorted(rows, key=lambda r: (-r.points, -r.gd, -r.gf, r.team))


def find_deductions(fixtures: list[Fixture], official: dict[str, Standing]) -> dict[str, int] | None:
    """Points the official table has removed, or None if the sources are not level on games played."""
    found = {}
    for r in table(fixtures, {}):
        theirs = official.get(r.team)
        if theirs is None or theirs.played != r.played or theirs.points > r.points:
            return None
        if theirs.points < r.points:
            found[r.team] = r.points - theirs.points
    return found


@dataclass(frozen=True)
class SeasonSim:
    teams: list[str]
    positions: np.ndarray  # (season, team), 1 is champion
    points: np.ndarray
    outcomes: dict[int, np.ndarray]

    def position_probs(self, team: str) -> np.ndarray:
        finishes = self.positions[:, self.teams.index(team)]
        return np.bincount(finishes, minlength=len(self.teams) + 1)[1:] / len(finishes)

    def prob(self, team: str, best: int, worst: int) -> float:
        return float(self.position_probs(team)[best - 1:worst].sum())

    def outcome_share(self, fixture_id: int, outcome: Outcome) -> float:
        return float((self.outcomes[fixture_id] == _CODE[outcome]).mean())

    def given(self, fixture_id: int, outcome: Outcome) -> "SeasonSim":
        """Only the simulated seasons in which this match ended this way."""
        keep = self.outcomes[fixture_id] == _CODE[outcome]
        if not keep.any():
            raise ValueError("no simulated season has this result")
        return SeasonSim(self.teams, self.positions[keep], self.points[keep],
                         {i: o[keep] for i, o in self.outcomes.items()})


def _draw_scores(lam, mu, rho, rng, outcome: Outcome | None) -> tuple[np.ndarray, np.ndarray]:
    """Scores from the low-score-corrected model; optionally forced to one result."""
    if outcome:
        return _draw_forced(lam, mu, rho, rng, outcome)
    home, away = np.zeros(len(lam), int), np.zeros(len(lam), int)
    ceiling = np.maximum.reduce([np.ones_like(lam), 1 - lam * mu * rho, 1 + lam * rho, 1 + mu * rho,
                                 np.full_like(lam, 1 - rho)])
    todo = np.arange(len(lam))
    while todo.size:
        h, a = rng.poisson(lam[todo]), rng.poisson(mu[todo])
        keep = rng.random(todo.size) * ceiling[todo] < low_score_factor(h, a, lam[todo], mu[todo], rho)
        home[todo[keep]], away[todo[keep]] = h[keep], a[keep]
        todo = todo[~keep]
    return home, away


def _forced_weights(lam, mu, rho, outcome: Outcome) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Every score with this result, and its probability in each season (up to 10 goals each)."""
    goals = np.arange(MAX_GOALS + 1)
    h, a = (g.ravel() for g in np.meshgrid(goals, goals, indexing="ij"))
    fits = np.sign(h - a) == _CODE[outcome]
    h, a = h[fits], a[fits]
    home, away = (np.exp(-r)[:, None] * r[:, None] ** goals / factorial(goals) for r in (lam, mu))
    weight = home[:, h] * away[:, a]
    for i in np.flatnonzero((h < 2) & (a < 2)):  # the correction only touches these scores
        weight[:, i] *= low_score_factor(h[i], a[i], lam, mu, rho)
    return h, a, weight


def _draw_forced(lam, mu, rho, rng, outcome: Outcome) -> tuple[np.ndarray, np.ndarray]:
    """Draw straight from the scores with this result, so unlikely picks are as quick as likely ones."""
    h, a, weight = _forced_weights(lam, mu, rho, outcome)
    total = weight.cumsum(axis=1)
    pick = (total < rng.random(len(lam))[:, None] * total[:, -1:]).sum(axis=1)
    return h[pick], a[pick]


def _rates(d: Draws, h: int, a: int) -> tuple[np.ndarray, np.ndarray]:
    return (np.exp(d.base + d.home + d.attack[:, h] - d.defence[:, a]),
            np.exp(d.base + d.attack[:, a] - d.defence[:, h]))


def _strengths_given(s: Strengths, fixtures: list[Fixture], fixed: dict[int, Outcome], n: int,
                     rng: np.random.Generator) -> Draws:
    """Plausible strengths. Picked results count as evidence: strengths that make them likely appear more often."""
    if not fixed:
        return s.sample(n, rng)
    pool = s.sample(2 * n, rng)
    log_weight = np.zeros(2 * n)
    for f in fixtures:
        if f.id in fixed and not f.finished:
            lam, mu = _rates(pool, pool.teams.index(f.home), pool.teams.index(f.away))
            log_weight += np.log(_forced_weights(lam, mu, s.rho, fixed[f.id])[2].sum(axis=1))
    weight = np.exp(log_weight - log_weight.max())
    keep = rng.choice(2 * n, n, p=weight / weight.sum())
    return Draws(pool.teams, pool.base[keep], pool.home[keep], pool.attack[keep], pool.defence[keep])


def simulate(s: Strengths, fixtures: list[Fixture], deductions: dict[str, int], n: int = 20000, seed: int = 0,
             fixed: dict[int, Outcome] | None = None) -> SeasonSim:
    """Play out unplayed matches n times, each time with a fresh plausible set of team strengths."""
    rng = np.random.default_rng(seed)
    fixed = fixed or {}
    totals = _totals(fixtures, deductions)
    teams = sorted(totals)
    index = {t: i for i, t in enumerate(teams)}
    points, gd, gf = (np.tile([totals[t][c] for t in teams], (n, 1)) for c in (1, 2, 3))
    d = _strengths_given(s, fixtures, fixed, n, rng)
    where = {t: d.teams.index(t) for t in teams}
    outcomes = {}
    for f in fixtures:
        if f.finished:
            continue
        h, a = where[f.home], where[f.away]
        lam, mu = _rates(d, h, a)
        hg, ag = _draw_scores(lam, mu, s.rho, rng, fixed.get(f.id))
        result = np.sign(hg - ag)
        outcomes[f.id] = result.astype(np.int8)
        for team, margin, scored in ((index[f.home], hg - ag, hg), (index[f.away], ag - hg, ag)):
            points[:, team] += np.where(margin > 0, 3, margin == 0)
            gd[:, team] += margin
            gf[:, team] += scored
    # Points, then goal difference, then goals scored, then chance.
    key = points * 1e6 + gd * 1e3 + gf + rng.random(points.shape) * 0.5
    order = np.argsort(-key, axis=1)
    positions = np.empty_like(order)
    np.put_along_axis(positions, order, np.arange(1, len(teams) + 1)[None], axis=1)
    return SeasonSim(teams, positions, points, outcomes)
