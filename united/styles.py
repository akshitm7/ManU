"""How a team plays: measured from its matches, and pulled towards the league average when there are few."""
import json
import re
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import date, datetime

import numpy as np

from united.sources import strict

# The first pattern that fits decides, so a cross from a corner counts as a set piece.
_SHOTS = {
    "penalty": r"converts the penalty|^Penalty (?:missed|saved)",
    "set piece": r"following a (?:corner|set piece)|free kick",
    "fast break": r"fast break",
    "through ball": r"through ball",
    "cross": r"with a cross",
    "long shot": r"outside the box|long range|more than \d+ yards",
}
KINDS = (*_SHOTS, "open play")
MEASURES = ("possession", "shots", "long_balls", "crosses")
# How much each measure varies from match to match (variance, 2026/27 to December). It counts as twenty matches' worth of
# evidence, because in the first weeks of a season clubs have played too few to show it themselves.
_USUAL_SPREAD = {"possession": 118.0, "shots": 24.0, "long_balls": 19.0, "crosses": 1.95}
_SPREAD_WEIGHT = 20
_SURE = 1.28  # 80% of a normal distribution lies within this many standard errors


@dataclass(frozen=True)
class TeamMatch:
    match: str
    team: str
    kickoff: datetime
    formation: str
    possession: float
    passes: int
    long_balls: int
    crosses: int
    shots: int
    kinds: dict[str, int]
    scored: dict[str, int]  # the shots of each kind that went in
    starters: dict[str, str]  # ESPN player id to position label


@dataclass(frozen=True)
class Measure:
    value: float
    league: float
    low: float
    high: float


@dataclass(frozen=True)
class Style:
    formation: str | None  # the one used most
    matches: int
    measures: dict[str, Measure]  # possession in percent, shots a match, long balls and crosses per 100 passes, shares of shots


def shot_kind(text: str) -> str | None:
    if not re.match(r"Attempt |Goal! |Penalty (?:missed|saved)", text):
        return None
    return next((kind for kind, pattern in _SHOTS.items() if re.search(pattern, text)), "open play")


@strict
def parse_style(raw: bytes) -> list[TeamMatch]:
    """Both teams' numbers. A team whose numbers were left empty is dropped."""
    data = json.loads(raw)
    game = data["header"]["competitions"][0]
    formations = {r["team"]["displayName"]: r.get("formation") or "" for r in data["rosters"]}
    starters = {r["team"]["displayName"]: {p["athlete"]["id"]: p["position"]["abbreviation"] for p in r.get("roster", []) if p["starter"]}
                for r in data["rosters"]}
    kinds: dict[str, Counter] = defaultdict(Counter)
    scored: dict[str, Counter] = defaultdict(Counter)
    for c in data.get("commentary") or []:
        kind = shot_kind(c["text"])
        if kind and c.get("play"):
            kinds[c["play"]["team"]["displayName"]][kind] += 1
            scored[c["play"]["team"]["displayName"]][kind] += c["text"].startswith("Goal!")
    found = []
    for t in data["boxscore"]["teams"]:
        name = t["team"]["displayName"]
        n = {s["name"]: float(s["displayValue"]) for s in t["statistics"]}
        if n["totalPasses"] and n["possessionPct"]:
            found.append(TeamMatch(data["header"]["id"], name, datetime.fromisoformat(game["date"]), formations[name], n["possessionPct"],
                                   int(n["totalPasses"]), int(n["totalLongBalls"]), int(n["totalCrosses"]), int(n["totalShots"]), dict(kinds[name]),
                                   {k: v for k, v in scored[name].items() if v}, starters[name]))
    return found


def _pull(own: np.ndarray, own_spread: float, means: np.ndarray, noise: np.ndarray, league: float) -> tuple[float, float]:
    """A team's likely true level and its standard error, given how far clubs really differ from each other.

    The spread between clubs' averages is part real and part luck. Taking away the luck leaves the real part, which
    says how far to trust an average that rests on few matches.
    """
    # Luck can also hide real differences, so they are never taken to be smaller than this many clubs could show.
    floor = float(noise.mean()) * (2 / max(len(means) - 1, 1)) ** 0.5
    real = max(float(np.var(means) - noise.mean()), floor, 1e-9)
    if not len(own):
        return league, real ** 0.5
    luck = own_spread / len(own)
    trust = real / (real + luck)
    return league + trust * (float(own.mean()) - league), (trust * luck) ** 0.5


def style_of(rows: list[TeamMatch], team: str, since: date | None) -> Style | None:
    """A team's style, from its matches on or after a day if one is given. None when nothing is held at all."""
    if not rows:
        return None
    clubs: dict[str, list[TeamMatch]] = defaultdict(list)
    for r in rows:
        clubs[r.team].append(r)
    ours = [r for r in clubs.get(team, []) if since is None or r.kickoff.date() >= since]
    measures = {}
    reads = {"possession": lambda r: r.possession, "shots": lambda r: r.shots, "long_balls": lambda r: 100 * r.long_balls / r.passes,
             "crosses": lambda r: 100 * r.crosses / r.passes}
    for name, read in reads.items():
        values = [np.array([read(r) for r in found], dtype=float) for found in clubs.values()]
        league = float(np.concatenate(values).mean())
        around = float(sum(((v - v.mean()) ** 2).sum() for v in values))
        free = sum(len(v) - 1 for v in values)  # each club's own average uses up one match
        spread = (around + _SPREAD_WEIGHT * _USUAL_SPREAD[name]) / (free + _SPREAD_WEIGHT)
        value, error = _pull(np.array([read(r) for r in ours], dtype=float), spread, np.array([v.mean() for v in values]),
                             np.array([spread / len(v) for v in values]), league)
        measures[name] = Measure(value, league, max(value - _SURE * error, 0), value + _SURE * error)
    counts = {club: sum((Counter(r.kinds) for r in found), Counter()) for club, found in clubs.items()}
    total, mine = sum(counts.values(), Counter()), sum((Counter(r.kinds) for r in ours), Counter())
    totals = {club: sum(c.values()) for club, c in counts.items() if sum(c.values())}
    for kind in KINDS:
        league = total[kind] / max(sum(total.values()), 1)
        spread = max(league * (1 - league), 1e-9)
        value, error = _pull(np.repeat([1.0, 0.0], [mine[kind], sum(mine.values()) - mine[kind]]), spread,
                             np.array([counts[c][kind] / n for c, n in totals.items()] or [league]),
                             np.array([spread / n for n in totals.values()] or [0.0]), league)
        measures[kind] = Measure(value, league, max(value - _SURE * error, 0.0), min(value + _SURE * error, 1.0))
    whole = sum(measures[k].value for k in KINDS) or 1
    for kind in KINDS:  # each share was pulled by a different amount, so make them add up again
        m = measures[kind]
        measures[kind] = Measure(m.value / whole, m.league, m.low / whole, min(m.high / whole, 1.0))
    used = Counter(r.formation for r in ours if r.formation).most_common(1)
    return Style(used[0][0] if used else None, len(ours), measures)
