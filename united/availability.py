"""How much of a team's recent attack and defence is missing, and whether knowing that helps.

Run `python -m united.availability` to repeat the test on past seasons.
"""
import json
import os
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass
from datetime import datetime

import numpy as np

from united.domain import Match
from united.players import PlayerMatch, SquadPlayer
from united.strength import ModelConfig, fit, score_grid

RECENT = 10  # matches
_ENOUGH = 5


@dataclass(frozen=True)
class Missing:
    attack: float  # share of recent expected goals and assists
    defence: float  # share of recent goalkeeping and defending minutes


def _shares(rows: list[PlayerMatch]) -> dict[int, tuple[float, float]]:
    """Each player's share of a team's attack and defence over these appearances."""
    attack, defence = defaultdict(float), defaultdict(float)
    for m in rows:
        attack[m.code] += m.xg + m.xa
        if m.position in ("GK", "DEF"):
            defence[m.code] += m.minutes
    total_attack, total_defence = sum(attack.values()) or 1, sum(defence.values()) or 1
    return {c: (attack[c] / total_attack, defence[c] / total_defence) for c in {m.code for m in rows}}


def missing_share(squad: list[SquadPlayer], matches: list[PlayerMatch], team: str, as_of: datetime) -> Missing | None:
    """Weighted by each player's chance of missing out. Someone who has left the club counts as missing.

    Only recent matches count: once a player has been out for a while, results already reflect it.
    None means too few matches to say.
    """
    ours = [m for m in matches if m.team == team and m.kickoff < as_of]
    dates = sorted({m.kickoff for m in ours})[-RECENT:]
    if len(dates) < _ENOUGH:
        return None
    chance = {p.code: p.chance for p in squad if p.team == team}
    shares = _shares([m for m in ours if m.kickoff >= dates[0]])
    out = [(1 - chance.get(code, 0.0), share) for code, share in shares.items()]
    return Missing(sum(o * s[0] for o, s in out), sum(o * s[1] for o, s in out))


# --- Does it help? ---

def _week(args: tuple[list[Match], list[Match], ModelConfig]) -> list[tuple[Match, float, float, float]]:
    matches, week, cfg = args
    s = fit(matches, week[0].date, cfg)
    return [(m, *s.rates(m.home, m.away), s.rho) for m in week]


def _past_absences(players: list[PlayerMatch]) -> dict[tuple, Missing]:
    """For each team's past match: the share of its recent attack and defence that did not play."""
    games = defaultdict(lambda: defaultdict(list))
    for m in players:
        games[m.season, m.team][m.kickoff].append(m)
    found = {}
    for (season, team), by_date in games.items():
        dates = sorted(by_date)
        for i, date in enumerate(dates):
            if i < _ENOUGH:
                continue
            shares = _shares([m for d in dates[max(0, i - RECENT):i] for m in by_date[d]])
            played = {m.code for m in by_date[date]}
            rows = by_date[date][0]
            home, away = (team, rows.opponent) if rows.home else (rows.opponent, team)
            absent = [s for code, s in shares.items() if code not in played]
            found[season, home, away, team] = Missing(sum(s[0] for s in absent), sum(s[1] for s in absent))
    return found


def experiment(matches: list[Match], players: list[PlayerMatch], cfg: ModelConfig) -> dict:
    """Estimate the two effects on 2223 to 2425, then test once on 2526."""
    os.environ["OPENBLAS_NUM_THREADS"] = "1"
    weeks = defaultdict(list)
    for m in sorted(matches, key=lambda m: m.date):
        if m.division == "E0" and m.season in ("2223", "2324", "2425", "2526"):
            weeks[m.date.isocalendar()[:2]].append(m)
    with ProcessPoolExecutor(max(1, min(6, (os.cpu_count() or 2) - 1))) as pool:
        games = [g for part in pool.map(_week, [(matches, w, cfg) for w in weeks.values()]) for g in part]
    absences = _past_absences(players)
    rows = []
    for m, lam, mu, rho in games:
        home, away = (absences.get((m.season, m.home, m.away, t)) for t in (m.home, m.away))
        if home and away:
            rows.append((m, lam, mu, rho, home, away))

    past = [r for r in rows if r[0].season < "2526"]
    base = np.log([x for r in past for x in (r[1], r[2])])
    goals = np.array([x for r in past for x in (r[0].home_goals, r[0].away_goals)], float)
    x = np.array([line for r in past for line in (
        (1, r[4].attack, r[5].defence), (1, r[5].attack, r[4].defence))], float)
    effect = np.zeros(3)
    for _ in range(20):
        rate = np.exp(base + x @ effect)
        information = (x * rate[:, None]).T @ x
        effect += np.linalg.solve(information, x.T @ (goals - rate))
    error = np.sqrt(np.diag(np.linalg.inv(information)))

    centre = x.mean(axis=0)
    result = lambda m: 0 if m.home_goals > m.away_goals else 1 if m.home_goals == m.away_goals else 2
    def loss(lam, mu, rho, m):
        grid = score_grid(lam, mu, rho)
        return -np.log((np.tril(grid, -1).sum(), np.trace(grid), np.triu(grid, 1).sum())[result(m)])
    gain = []
    for m, lam, mu, rho, home, away in (r for r in rows if r[0].season == "2526"):
        up = lambda own, other: np.exp(effect[1] * (own.attack - centre[1]) + effect[2] * (other.defence - centre[2]))
        gain.append(loss(lam, mu, rho, m) - loss(lam * up(home, away), mu * up(away, home), rho, m))
    gain = np.array(gain)
    picks = np.random.default_rng(0).integers(0, len(gain), (5000, len(gain)))
    return {
        "attack_effect": [float(effect[1]), float(error[1])], "defence_effect": [float(effect[2]), float(error[2])],
        "estimated_on": len(past), "tested_on": len(gain), "gain": float(gain.mean()),
        "gain_interval": [float(v) for v in np.percentile(gain[picks].mean(axis=1), [2.5, 97.5])],
        "typical_missing": centre[1:].tolist(),
    }


if __name__ == "__main__":
    from united.config import DB_PATH
    from united.jobs import MODEL
    from united.store import Store
    store = Store(DB_PATH)
    print(json.dumps(experiment(store.matches(), store.player_matches(), MODEL), indent=1))
