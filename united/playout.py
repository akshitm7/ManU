"""One simulated match, told as it might happen.

The score is drawn from the same chances the page shows. The two styles decide everything else: who has the ball, how
many shots there are and what kind. So a style changes how goals come, not how many.
"""
from bisect import bisect_right
from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from itertools import accumulate

import numpy as np

from united.strength import score_grid
from united.styles import KINDS, Style

_MISSED = {"saved": 0.24, "blocked": 0.34, "wide": 0.42}  # what became of 4,226 shots that did not go in, 2026/27
_ENDING = {"saved": "Saved.", "blocked": "Blocked.", "wide": "Wide."}
_WIDE = ("LB", "RB", "W")
_LINES = {  # with a creator, then without one
    "cross": (("{c} crosses to {s}.", "{c} finds {s} from out wide.", "{c} whips it in and {s} gets there first."), ()),
    "set piece": (("{c}'s delivery reaches {s}.", "A set piece from {c}, and {s} meets it."), ("{s} goes straight for goal from the free kick.",)),
    "fast break": (("{team} break quickly and {c} feeds {s}.", "On the counter, {c} releases {s}."), ()),
    "through ball": (("{c} slips {s} in behind.", "A through ball from {c}, and {s} is in."), ()),
    "long shot": (("{c} lays it off and {s} shoots from distance.",), ("{s} tries from long range.",)),
    "open play": (("{c} finds {s} in the box.", "{c} and {s} combine near goal."), ("{s} makes room for a shot.", "It falls to {s} in the box.")),
    "penalty": ((), ("Penalty to {team}. {s} steps up.",)),
}
_ALONE = {"penalty": 1.0, "long shot": 0.4, "open play": 0.3, "set piece": 0.15}  # how often nobody set the shot up


@dataclass(frozen=True)
class Person:
    name: str
    role: str
    shoots: float  # expected goals a match
    creates: float  # expected assists a match


@dataclass(frozen=True)
class SimulatedMatch:
    score: tuple[int, int]
    possession: tuple[int, int]
    shots: tuple[int, int]
    events: list[dict]


def _draw(rng: np.random.Generator, options: Sequence, weights: Iterable[float]):
    """One option, each as likely as its weight. Much quicker than numpy's own choice for short lists."""
    totals = list(accumulate(weights))
    return options[min(bisect_right(totals, rng.random() * totals[-1]), len(options) - 1)]


def _shooter(rng: np.random.Generator, team: list[Person], kind: str) -> Person:
    outfield = [p for p in team if p.role != "GK"]
    if kind == "penalty":
        return max(outfield, key=lambda p: p.shoots)
    better = {"set piece": ("CB",), "long shot": ("CM", "AM")}.get(kind, ())
    return _draw(rng, outfield, [(p.shoots + 0.01) * (3 if p.role in better else 1) for p in outfield])


def _creator(rng: np.random.Generator, team: list[Person], kind: str, shooter: Person) -> Person | None:
    if rng.random() < _ALONE.get(kind, 0):
        return None
    others = [p for p in team if p.role != "GK" and p is not shooter]
    return _draw(rng, others, [(p.creates + 0.01) * (4 if kind == "cross" and p.role in _WIDE else 1) for p in others])


def _kinds(rng: np.random.Generator, style: Style, scored: dict[str, float], n: int, goal: bool) -> list[str]:
    weights = [style.measures[k].value * (scored[k] if goal else 1 - scored[k]) for k in KINDS]
    return [_draw(rng, KINDS, weights) for _ in range(n)]


def play(home_rate: float, away_rate: float, rho: float, styles: tuple[Style, Style], elevens: tuple[list[Person], list[Person]],
         teams: tuple[str, str], scored: dict[str, float], goal_times: list[float], rng: np.random.Generator) -> SimulatedMatch:
    """Home side first everywhere. scored is the share of each kind of shot that goes in; goal_times are real minutes."""
    grid = score_grid(home_rate, away_rate, rho)
    score = tuple(int(v) for v in divmod(_draw(rng, range(grid.size), grid.ravel().tolist()), len(grid)))
    ball = [s.measures["possession"].value - 50 for s in styles]
    home_ball = int(round(np.clip(50 + ball[0] - ball[1] + rng.normal(0, 5), 20, 80)))
    chances, shots = [], []
    for i, style in enumerate(styles):
        others = max(int(rng.poisson(style.measures["shots"].value)) - score[i], 0)
        shots.append(score[i] + others)
        for kind in _kinds(rng, style, scored, score[i], True):
            chances.append((int(np.clip(np.ceil(goal_times[rng.integers(len(goal_times))]), 1, 90)), i, kind, "goal"))
        for kind in _kinds(rng, style, scored, others, False):
            chances.append((int(rng.integers(1, 91)), i, kind, _draw(rng, list(_MISSED), _MISSED.values())))
    order = rng.permutation(len(chances))
    events, running = [], Counter()
    for minute, i, kind, result in sorted((chances[j] for j in order), key=lambda c: c[0]):
        shooter = _shooter(rng, elevens[i], kind)
        creator = _creator(rng, elevens[i], kind, shooter)
        lines = _LINES[kind][0 if creator else 1]
        text = lines[rng.integers(len(lines))].format(c=creator and creator.name, s=shooter.name, team=teams[i])
        if result == "goal":
            running[i] += 1
            ending = f"Goal! {teams[0]} {running[0]}–{running[1]} {teams[1]}."
        else:
            ending = _ENDING[result]
        events.append({"minute": minute, "side": i, "kind": kind, "result": result, "shooter": shooter.name,
                       "creator": creator.name if creator else None, "text": f"{text} {ending}"})
    return SimulatedMatch(score, (home_ball, 100 - home_ball), tuple(shots), events)
