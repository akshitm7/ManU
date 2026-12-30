"""Does moving the odds with the line-up help? Run `python -m united.lab_check` to repeat the test on 2025/26.

For each side in each match, the eleven who really started are compared with the eleven who started its previous match,
much as the Team lab compares your eleven with United's last one. Attack uses four broad positions here, not eight
roles, and there is no rule for players out of position. Nothing is tuned here: the sizes were set from
2022/23 to 2024/25 by united.availability.
"""
import json
import os
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np

from united.availability import _week
from united.domain import Match, UnknownTeam, canonical
from united.lab import AT_THE_BACK, RECENT, SETTLED, Side, back_shares, rates
from united.lineups import LeagueMatch
from united.players import PlayerMatch
from united.strength import ModelConfig, score_grid

RESULT = Path(__file__).with_name("lab_check.json")
SEASON, BEFORE = "2526", "2425"
_ENOUGH = 5  # matches before the usual defenders are known
_SINCE_RELEGATED = {"Wolverhampton Wanderers": "Wolves", "West Ham United": "West Ham", "Burnley": "Burnley"}


def _name(club: str) -> str:
    try:
        return canonical("espn", club)
    except UnknownTeam:
        return _SINCE_RELEGATED[club]


def _defences(lineups: list[LeagueMatch]) -> dict[tuple, tuple[float, float]]:
    """(home, away, team) -> the usual defence held by the side that started, and by the side before it."""
    past, found = defaultdict(list), {}
    for m in sorted((m for m in lineups if m.season == SEASON and m.league == "eng.1"), key=lambda m: m.kickoff):
        for club, side in ((m.home, "home"), (m.away, "away")):
            if len(past[club]) >= _ENOUGH:
                shares = back_shares(past[club][-RECENT:], club)
                before = past[club][-1]
                held = lambda match, where: sum(shares.get(s.player, 0) for s in match.spells
                                                if s.side == where and s.on == 0 and s.role in AT_THE_BACK)
                found[_name(m.home), _name(m.away), _name(club)] = held(m, side), held(before, "home" if before.home == club else "away")
            past[club].append(m)
    return found


def _sides(players: list[PlayerMatch], lineups: list[LeagueMatch]) -> dict[tuple, tuple[Side, Side]]:
    """(home, away, team) -> the side that started, and the side that started its match before."""
    defences = _defences(lineups)
    average = {}
    for position in ("GK", "DEF", "MID", "FWD"):
        rows = [m for m in players if m.season == BEFORE and m.position == position]
        average[position] = 90 * sum(m.xg + m.xa for m in rows) / sum(m.minutes for m in rows)
    totals = defaultdict(lambda: np.zeros(2))  # minutes, expected goals and assists
    for m in players:
        if m.season == BEFORE:
            totals[m.code] += np.array([m.minutes, m.xg + m.xa]) / 2
    days = defaultdict(lambda: defaultdict(list))
    for m in players:
        if m.season == SEASON:
            days[m.kickoff][m.team].append(m)
    past, found = defaultdict(list), {}
    for kickoff in sorted(days):
        for team, rows in days[kickoff].items():
            def attack(match: list[PlayerMatch]) -> float:
                return sum((90 * totals[m.code][1] + SETTLED * average[m.position]) / (totals[m.code][0] + SETTLED) for m in match if m.started)

            first = rows[0]
            key = (team, first.opponent, team) if first.home else (first.opponent, team, team)
            if key in defences and past[team] and all(sum(m.started for m in x) == 11 for x in (rows, past[team][-1])):
                now, before = defences[key]
                found[key] = Side(attack(rows), now), Side(attack(past[team][-1]), before)
        for team, rows in days[kickoff].items():  # only now is this match known
            past[team].append(rows)
            for m in rows:
                totals[m.code] += (m.minutes, m.xg + m.xa)
    return found


def check(matches: list[Match], players: list[PlayerMatch], lineups: list[LeagueMatch], cfg: ModelConfig) -> dict:
    os.environ["OPENBLAS_NUM_THREADS"] = "1"
    weeks = defaultdict(list)
    for m in matches:
        if m.division == "E0" and m.season == SEASON:
            weeks[m.date.isocalendar()[:2]].append(m)
    with ProcessPoolExecutor(max(1, min(6, (os.cpu_count() or 2) - 1))) as pool:
        games = [g for part in pool.map(_week, [(matches, sorted(w, key=lambda m: m.date), cfg) for w in weeks.values()]) for g in part]
    sides = _sides(players, lineups)

    def loss(lam: float, mu: float, rho: float, m: Match) -> float:
        grid = score_grid(lam, mu, rho)
        won = np.tril(grid, -1).sum() if m.home_goals > m.away_goals else np.triu(grid, 1).sum() if m.home_goals < m.away_goals else np.trace(grid)
        return -float(np.log(won))

    gain, plain, moves = [], [], []
    for m, lam, mu, rho in games:
        home, away = (sides.get((m.home, m.away, team)) for team in (m.home, m.away))
        if home and away:
            a, b = rates(*home, lam, mu)
            b, a = rates(*away, b, a)
            plain.append(loss(lam, mu, rho, m))
            gain.append(plain[-1] - loss(a, b, rho, m))
            moves += [abs(np.log(a / lam)), abs(np.log(b / mu))]
    gain = np.array(gain)
    picks = np.random.default_rng(0).integers(0, len(gain), (5000, len(gain)))
    return {"matches": len(gain), "log_loss_without": float(np.mean(plain)), "log_loss_with": float(np.mean(plain) - gain.mean()),
            "gain": float(gain.mean()), "gain_interval": [float(v) for v in np.percentile(gain[picks].mean(axis=1), [2.5, 97.5])],
            "typical_change_in_goals": float(np.median(moves)), "largest_change_in_goals": float(np.max(moves))}


if __name__ == "__main__":
    from united.config import DB_PATH
    from united.jobs import MODEL
    from united.store import Store
    store = Store(DB_PATH)
    found = json.dumps(check(store.matches(), store.player_matches(), store.league_matches(SEASON), MODEL), indent=1)
    RESULT.write_text(found + "\n", encoding="utf-8")
    print(found)
