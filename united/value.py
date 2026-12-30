"""What each player adds to goals scored and prevents in goals conceded.

Every match is cut into stretches during which the same players were on the pitch. The goals in each stretch
are explained by the league, home advantage, the two clubs and the players, all at once. A player's worth is
what is left once his team-mates, opponents and club have been allowed for.

Run `python -m united.value` to repeat the test of this method.
"""
import json
import os
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
from scipy import sparse

from united.lineups import LEAGUES, ROLES, LeagueMatch

BACKTEST = Path(__file__).with_name("value_backtest.json")
STATS = ("assists", "shots", "on_target", "saves", "minutes")
_DRAWS = 64
_RATE_PRIOR = 900.0  # minutes at his role's average mixed into a player's numbers
_LEAGUE_LEVEL, _STAT = 0.03, 0.03  # how far these effects may stray, in log goals


@dataclass(frozen=True)
class ValueConfig:
    half_life_days: float
    spread: float  # how much players differ, in log goals per match
    use_stats: bool
    club_spread: float = 0.2  # how much clubs differ beyond their players
    shots_weight: float = 0.0  # how far shots on target stand in for goals, which are rarer and noisier
    attack: bool = True  # whether players, and not just clubs, explain goals scored
    defence: bool = True  # the same for goals conceded


@dataclass(frozen=True)
class Value:
    """Effects are in log goals per match: 0.05 is about 5% more goals. Positive is good for both."""
    attack: float
    defence: float
    attack_error: float
    defence_error: float
    minutes: float


@dataclass(frozen=True)
class Stretches:
    """One row for each stretch of a match with an unchanged set of players."""
    match: np.ndarray
    minutes: np.ndarray
    goals: np.ndarray  # home, away
    chances: np.ndarray  # goals to expect from the shots on target
    home: sparse.csr_matrix  # stretch by player: 1 when on the pitch
    away: sparse.csr_matrix
    players: list[str]
    clubs: list[str]
    league: np.ndarray  # by match
    home_club: np.ndarray
    away_club: np.ndarray
    when: np.ndarray  # by match, in days
    totals: dict[str, np.ndarray]  # by appearance
    role: np.ndarray


_LEAGUES = list(LEAGUES)
_ROLE_NAMES = list(ROLES)


def _days(t: datetime) -> float:
    return t.timestamp() / 86400


def stretches(matches: list[LeagueMatch]) -> Stretches:
    players: dict[str, int] = {}
    clubs: dict[str, int] = {}
    match, minutes, goals, chances, rows = [], [], [], [], {"home": ([], []), "away": ([], [])}
    who, where, roles, totals = [], [], [], {s: [] for s in STATS}
    for n, m in enumerate(matches):
        for club in (m.home, m.away):
            clubs.setdefault(club, len(clubs))
        cuts = sorted({s.on for s in m.spells} | {s.off for s in m.spells})
        first = len(minutes)
        for a, b in zip(cuts, cuts[1:]):
            match.append(n)
            minutes.append(b - a)
            goals.append([0, 0])
            chances.append([0.0, 0.0])
        for t, side in m.goals:
            i = max(np.searchsorted(cuts, t, side="left") - 1, 0)  # a goal belongs to those on before any change
            goals[first + min(i, len(cuts) - 2)][side == "away"] += 1
        at = {c: i for i, c in enumerate(cuts)}
        for s in m.spells:
            p = players.setdefault(s.player, len(players))
            r, c = rows[s.side]
            span = range(first + at[s.on], first + at[s.off])
            r.extend(span)
            for i in span if s.on_target else ():  # when each shot came is unknown, so spread them over his time on
                chances[i][s.side == "away"] += s.on_target * minutes[i] / (s.off - s.on)
            c.extend([p] * len(span))
            who.append(p)
            where.append(n)
            roles.append(_ROLE_NAMES.index(s.role))
            for k in STATS[:-1]:
                totals[k].append(getattr(s, k))
            totals["minutes"].append(s.off - s.on)
    shape = (len(minutes), len(players))
    goals, chances = np.array(goals, float), np.array(chances, float)
    chances *= goals.sum() / max(chances.sum(), 1e-9)
    grid = {side: sparse.csr_matrix((np.ones(len(r)), (r, c)), shape) for side, (r, c) in rows.items()}
    return Stretches(
        np.array(match), np.array(minutes), goals, chances, grid["home"], grid["away"], list(players), list(clubs),
        np.array([_LEAGUES.index(m.league) for m in matches]), np.array([clubs[m.home] for m in matches]),
        np.array([clubs[m.away] for m in matches]), np.array([_days(m.kickoff) for m in matches]),
        {**{k: np.array(v, float) for k, v in totals.items()}, "who": np.array(who), "where": np.array(where)}, np.array(roles))


def _features(d: Stretches, weight: np.ndarray, use_stats: bool) -> np.ndarray:
    """What is known about each player apart from results: his leagues, and his numbers against his role's average."""
    who, where, n = d.totals["who"], d.totals["where"], len(d.players)
    w = weight[where] * d.totals["minutes"]
    leagues = np.zeros((n, len(_LEAGUES)))
    np.add.at(leagues, (who, d.league[where]), w)
    leagues /= np.maximum(leagues.sum(axis=1, keepdims=True), 1e-9)
    if not use_stats:
        return leagues
    by_role = np.zeros((n, len(_ROLE_NAMES)))
    np.add.at(by_role, (who, d.role), w)
    share = by_role / np.maximum(by_role.sum(axis=1, keepdims=True), 1e-9)
    played = np.bincount(who, w, n)
    columns = [leagues]
    for k in STATS:
        amount = np.bincount(who, weight[where] * d.totals[k], n)
        per = played if k != "minutes" else np.bincount(who, weight[where] * 90, n)
        usual = np.array([amount @ share[:, r] / max(per @ share[:, r], 1e-9) for r in range(len(_ROLE_NAMES))])
        rate = (amount + _RATE_PRIOR * share @ usual) / (per + _RATE_PRIOR)
        gap = rate - share @ usual
        keeper = share[:, _ROLE_NAMES.index("GK")]
        one = gap * (keeper if k == "saves" else 1 if k == "minutes" else 1 - keeper)
        size = np.sqrt(played @ one ** 2 / max(played.sum(), 1e-9))
        columns.append((one / size if size > 1e-9 else one)[:, None])
    return np.hstack(columns)


@dataclass
class _Fit:
    data: Stretches
    design: "_Design"
    beta: np.ndarray
    curve: np.ndarray
    cfg: ValueConfig


class _Design:
    """Two rows a stretch: the home side's goals, then the away side's.

    A player's effect is his features times shared weights, plus his own deviation. Features are dense, so instead
    of storing them on every row, products go through one effect per player.
    """
    def __init__(self, d: Stretches, features: np.ndarray, cfg: ValueConfig):
        n, p, c = len(d.minutes), len(d.players), len(d.clubs)
        rows = np.arange(n)
        club = [sparse.csr_matrix((np.ones(n), (rows, x[d.match])), (n, c)) for x in (d.home_club, d.away_club)]
        league = sparse.csr_matrix((np.ones(n), (rows, d.league[d.match])), (n, len(_LEAGUES)))
        on = (d.home, d.away)
        count = [np.asarray(x.sum(axis=1)).ravel() for x in on]
        blocks = []
        for own, other, at_home in ((0, 1, 1.0), (1, 0, 0.0)):
            fixed = sparse.csr_matrix(np.column_stack([np.full(n, at_home), 11 - count[own], 11 - count[other]]))
            parts = [league, fixed, club[own], -club[other]]
            parts += [on[own]] * cfg.attack + [-on[other]] * cfg.defence
            blocks.append(sparse.hstack(parts, format="csr"))
        self.x = sparse.vstack(blocks, format="csr")
        self.xt = self.x.T.tocsr()
        self.features, self.parts = features, cfg.attack + cfg.defence
        self.fixed, self.p, self.k = len(_LEAGUES) + 3 + 2 * c, p, features.shape[1]
        self.shape = (self.x.shape[0], self.fixed + self.parts * (self.k + p))
        kinds = np.r_[np.full(len(_LEAGUES), _LEAGUE_LEVEL), np.full(self.k - len(_LEAGUES), _STAT)]
        spreads = [np.full(len(_LEAGUES) + 3, 10.0), np.full(2 * c, cfg.club_spread)]
        self.penalty = 1 / np.concatenate(spreads + [kinds, np.full(p, cfg.spread)] * self.parts) ** 2

    def worth(self, beta: np.ndarray) -> list[np.ndarray]:
        """Each part's effect for every player."""
        blocks = np.split(beta[self.fixed:], self.parts) if self.parts else []
        return [self.features @ b[:self.k] + b[self.k:] for b in blocks]

    def dot(self, beta: np.ndarray) -> np.ndarray:
        return self.x @ np.concatenate([beta[:self.fixed], *self.worth(beta)])

    def back(self, r: np.ndarray) -> np.ndarray:
        g = self.xt @ r
        blocks = np.split(g[self.fixed:], self.parts) if self.parts else []
        return np.concatenate([g[:self.fixed]] + [x for b in blocks for x in (self.features.T @ b, b)])

    def squares(self, curve: np.ndarray) -> np.ndarray:
        """The diagonal of X'WX, which speeds up solving."""
        g = self.x.multiply(self.x).T @ curve
        found = [g[:self.fixed]]
        for i in range(self.parts):
            a = self.fixed + i * self.p
            columns = self.x[:, a:a + self.p] @ self.features
            found += [(columns ** 2).T @ curve, g[a:a + self.p]]
        return np.concatenate(found)


def _solve(x: _Design, curve: np.ndarray, b: np.ndarray, tolerance: float, limit: int = 400) -> np.ndarray:
    """Conjugate gradients for (X'WX + penalty) z = b, several right-hand sides at once."""
    b = b.reshape(len(b), -1)
    squared = x.squares(curve) + x.penalty
    apply = lambda v: x.back(curve[:, None] * x.dot(v)) + x.penalty[:, None] * v
    z = np.zeros_like(b)
    r = b.copy()
    y = r / squared[:, None]
    q, ry = y.copy(), (r * y).sum(axis=0)
    goal = tolerance * np.maximum(np.abs(b).max(axis=0), 1e-12)
    for _ in range(limit):
        if (np.abs(r).max(axis=0) <= goal).all():
            break
        hq = apply(q)
        step = ry / np.maximum((q * hq).sum(axis=0), 1e-300)
        z += step * q
        r -= step * hq
        y = r / squared[:, None]
        new = (r * y).sum(axis=0)
        q = y + new / np.maximum(ry, 1e-300) * q
        ry = new
    return z


def _fit(d: Stretches, as_of: datetime, cfg: ValueConfig) -> _Fit:
    age = _days(as_of) - d.when
    by_match = np.where(age > 0, 0.5 ** (np.maximum(age, 0) / cfg.half_life_days), 0.0)
    if not by_match.any():
        raise ValueError("no matches before this date")
    features = _features(d, by_match, cfg.use_stats)
    x = _Design(d, features, cfg)
    weight = np.tile(by_match[d.match], 2)
    exposure = np.tile(d.minutes / 90, 2)
    y = ((1 - cfg.shots_weight) * d.goals + cfg.shots_weight * d.chances).T.ravel()
    beta = np.zeros(x.shape[1])
    beta[:len(_LEAGUES)] = np.log(max((weight @ y) / (weight @ exposure), 0.1))
    for _ in range(30):
        mean = exposure * np.exp(np.clip(x.dot(beta), -5, 4))
        step = _solve(x, weight * mean, x.back(weight * (y - mean)) - x.penalty * beta, 1e-6)[:, 0]
        beta += np.clip(step, -1, 1)
        if np.abs(step).max() < 1e-6:
            break
    else:
        raise ValueError("the player model did not settle")
    return _Fit(d, x, beta, weight * exposure * np.exp(x.dot(beta)), cfg)


def _worth(f: _Fit, beta: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Attack and defence of every player for one or many sets of coefficients."""
    found, zero = iter(f.design.worth(beta)), np.zeros((len(f.data.players), beta.shape[1]))
    return tuple(next(found) if used else zero for used in (f.cfg.attack, f.cfg.defence))


def fit_values(matches: list[LeagueMatch], as_of: datetime, cfg: ValueConfig) -> dict[str, Value]:
    """Every player's worth, using only matches before a moment."""
    d = stretches([m for m in matches if m.kickoff < as_of])
    f = _fit(d, as_of, cfg)
    attack, defence = (v[:, 0] for v in _worth(f, f.beta[:, None]))
    x, rng = f.design, np.random.default_rng(0)
    noise = x.back(np.sqrt(f.curve)[:, None] * rng.standard_normal((x.shape[0], _DRAWS)))
    noise += np.sqrt(x.penalty)[:, None] * rng.standard_normal((x.shape[1], _DRAWS))
    draws = _worth(f, _solve(x, f.curve, noise, 1e-3))
    errors = [np.sqrt((v ** 2).mean(axis=1)) for v in draws]
    minutes = np.bincount(d.totals["who"], d.totals["minutes"], len(d.players))
    return {p: Value(float(attack[i]), float(defence[i]), float(errors[0][i]), float(errors[1][i]), float(minutes[i]))
            for i, p in enumerate(d.players)}


def _saved() -> dict:
    return json.loads(BACKTEST.read_text(encoding="utf-8")) if BACKTEST.exists() else {}


SHIPPED = ValueConfig(**_saved().get("chosen", {"half_life_days": 730.0, "spread": 0.06, "use_stats": True}))


def confidence(v: Value) -> str:
    """By how small the error is compared with not knowing the player at all."""
    left = np.hypot(v.attack_error, v.defence_error) / (np.sqrt(2) * SHIPPED.spread)
    return "high" if left < 0.75 else "medium" if left < 0.9 else "low"


# --- The test of the method ---

CHOOSING, HELD_OUT = ("2324", "2425"), "2526"


def losses(d: Stretches, season: np.ndarray, test: str, cfg: ValueConfig) -> np.ndarray:
    """How badly each match of a season is predicted by a fit made just before that season began."""
    rows = season == test
    f = _fit(d, datetime.fromtimestamp(d.when[rows].min() * 86400, timezone.utc), cfg)
    mean = np.tile(d.minutes / 90, 2) * np.exp(f.design.dot(f.beta))
    y = d.goals.T.ravel()
    loss = mean - y * np.log(np.maximum(mean, 1e-12))
    return np.bincount(np.tile(d.match, 2), loss, len(season))[rows]


def newcomers(matches: list[LeagueMatch], test: str) -> np.ndarray:
    """For each match of a season: whether any starter was last seen at another big five club before it."""
    last, found = {}, []
    for m in matches:
        if m.season < test:
            last.update({s.player: m.home if s.side == "home" else m.away for s in m.spells})
        elif m.season == test:
            found.append(any(s.on == 0 and last.get(s.player, club) != club for s in m.spells
                             for club in [m.home if s.side == "home" else m.away]))
    return np.array(found)


def _task(args) -> np.ndarray:
    return losses(*args)


def _interval(gain: np.ndarray) -> list[float]:
    picks = np.random.default_rng(0).integers(0, len(gain), (5000, len(gain)))
    return [float(v) for v in np.percentile(gain[picks].mean(axis=1), [2.5, 97.5])]


def _pool():
    from concurrent.futures import ProcessPoolExecutor
    os.environ["OPENBLAS_NUM_THREADS"] = "1"
    return ProcessPoolExecutor(max(1, min(5, (os.cpu_count() or 2) - 1)))


def choose(matches: list[LeagueMatch]) -> dict:
    """Pick settings on two seasons, for the player method and for its rival, which knows only the clubs."""
    d, season = stretches(matches), np.array([m.season for m in matches])
    # Clubs-only gets the same care as the player method: a badly tuned rival would flatter it.
    clubs_only = [ValueConfig(h, 0.06, False, c, w, False, False) for h in (365.0, 730.0) for c in (0.2, 0.3)
                  for w in (0.0, 0.4, 0.8)]
    rivals = [ValueConfig(730.0, s, stats, c, w) for s in (0.03, 0.06, 0.1) for stats in (False, True) for c in (0.2, 0.3)
              for w in (0.0, 0.4, 0.8)]
    with _pool() as pool:
        tasks = [(c, t) for c in clubs_only + rivals for t in CHOOSING]
        parts = list(pool.map(_task, [(d, season, t, c) for c, t in tasks]))
        score = {c: float(np.concatenate([x for (k, _), x in zip(tasks, parts) if k == c]).mean()) for c in clubs_only + rivals}
    base, best = min(clubs_only, key=score.get), min(rivals, key=score.get)
    describe = lambda c: (f"{c.half_life_days:.0f} days, clubs {c.club_spread}, shots {c.shots_weight}" + (
        f", players {c.spread}, {'with' if c.use_stats else 'no'} stats" if c.attack else ""))
    return {"chosen": vars(best), "rival": vars(base), "choosing": {
        "clubs_only": score[base], "players": score[best], "all": {describe(c): score[c] for c in clubs_only + rivals}}}


def examine(matches: list[LeagueMatch], report: dict) -> dict:
    """The one test on the held-out season. The rule, set beforehand: a part is used only if its interval is above zero."""
    d, season = stretches(matches), np.array([m.season for m in matches])
    base, best = ValueConfig(**report["rival"]), ValueConfig(**report["chosen"])
    versions = {"clubs": base, "both": best, "attack": replace(best, defence=False), "defence": replace(best, attack=False)}
    with _pool() as pool:
        test = dict(zip(versions, pool.map(_task, [(d, season, HELD_OUT, c) for c in versions.values()])))
    moved = newcomers(matches, HELD_OUT)
    found = {"matches": len(moved), "with_newcomers": int(moved.sum()), "clubs_loss": float(test["clubs"][moved].mean())}
    for name in ("both", "attack", "defence"):
        gain = test["clubs"] - test[name]
        found[name] = {"gain": float(gain[moved].mean()), "interval": _interval(gain[moved]),
                       "gain_all": float(gain.mean()), "interval_all": _interval(gain)}
    return {**report, "held_out": found}


if __name__ == "__main__":
    from united.config import DB_PATH
    from united.store import Store
    held = Store(DB_PATH).league_matches()
    found = examine(held, choose(held))
    BACKTEST.write_text(json.dumps(found, indent=1) + "\n", encoding="utf-8")
    print(json.dumps(found, indent=1))
