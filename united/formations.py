"""Formations, and which player suits which place in them."""
import re
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Protocol

import numpy as np
from scipy.optimize import linear_sum_assignment


@dataclass(frozen=True)
class Slot:
    role: str
    x: int  # 0 is the left touchline, 100 the right
    y: int  # 0 is United's own goal line


class Placed(Protocol):
    code: int
    role: str
    x: float | None  # the side he plays on, if known


def _build(*lines: tuple[str, Sequence[int], Sequence[int]]) -> list[Slot]:
    return [Slot("GK", 50, 7)] + [Slot(role, x, y) for roles, xs, ys in lines for role, x, y in zip(roles.split(), xs, ys)]


_FOUR = ("LB CB CB RB", (13, 37, 63, 87), (31, 25, 25, 31))
_THREE = ("CB CB CB", (25, 50, 75), (26, 23, 26))
FORMATIONS = {
    "4-2-3-1": _build(_FOUR, ("CM CM", (36, 64), (48, 48)), ("W AM W", (14, 50, 86), (70, 67, 70)), ("ST",) + ((50,), (88,))),
    "4-3-3": _build(_FOUR, ("CM CM CM", (27, 50, 73), (52, 47, 52)), ("W ST W", (15, 50, 85), (76, 88, 76))),
    "4-4-2": _build(_FOUR, ("W CM CM W", (12, 37, 63, 88), (58, 50, 50, 58)), ("ST ST", (36, 64), (86, 86))),
    "4-1-4-1": _build(_FOUR, ("CM",) + ((50,), (43,)), ("W CM CM W", (12, 37, 63, 88), (68, 62, 62, 68)), ("ST",) + ((50,), (88,))),
    "3-4-2-1": _build(_THREE, ("LB CM CM RB", (10, 37, 63, 90), (50, 47, 47, 50)), ("AM AM", (31, 69), (70, 70)), ("ST",) + ((50,), (88,))),
    "3-4-3": _build(_THREE, ("LB CM CM RB", (10, 37, 63, 90), (50, 47, 47, 50)), ("W ST W", (17, 50, 83), (76, 88, 76))),
    "3-5-2": _build(_THREE, ("LB CM CM CM RB", (9, 30, 50, 70, 91), (53, 54, 46, 54, 53)), ("ST ST", (36, 64), (86, 86))),
    "5-3-2": _build(("LB CB CB CB RB", (9, 28, 50, 72, 91), (34, 26, 23, 26, 34)), ("CM CM CM", (27, 50, 73), (53, 48, 53)), ("ST ST", (36, 64), (86, 86))),
}
DEFAULT = "4-2-3-1"
GROUPS = ({"GK"}, {"RB", "CB", "LB"}, {"CM", "AM"}, {"AM", "W", "ST"})
_HOME = {"GK": (50, 7), "RB": (87, 31), "CB": (50, 25), "LB": (13, 31), "CM": (50, 48), "AM": (50, 67), "W": (50, 70), "ST": (50, 88)}
_OUT_WIDE = {"LB", "RB", "W"}
_WIDTH = {"W": 35, "CB": 13, "CM": 14, "ST": 14, "AM": 19}


def related(a: str, b: str) -> bool:
    return any(a in g and b in g for g in GROUPS)


ROLE_NAMES = {"GK": "goalkeeper", "RB": "right-back", "CB": "centre-back", "LB": "left-back", "CM": "central midfielder",
              "AM": "attacking midfielder", "W": "winger", "ST": "striker"}


def side_of(label: str, role: str) -> float | None:
    """How far across the pitch an ESPN position label puts a player."""
    if role in ("GK", "RB", "LB"):
        return float(_HOME[role][0])
    way = -1 if re.search(r"^L|-L$", label) else 1 if re.search(r"^R|-R$", label) else 0
    return 50.0 + way * _WIDTH[role] if way else None


def closest(formation: str) -> str:
    """The formation offered here that is most like one ESPN names."""
    if formation in FORMATIONS:
        return formation
    parts = [int(n) for n in re.findall(r"\d", formation)]
    if len(parts) < 3:
        return DEFAULT
    shape = lambda p: (3 * p[0], sum(p[1:-1]), 2 * p[-1])
    return min(FORMATIONS, key=lambda name: sum(abs(a - b) for a, b in zip(shape(parts), shape([int(n) for n in name.split("-")]))))


def arrange(players: Sequence[Placed], formation: str) -> list[int]:
    """Player codes in the order of the formation's slots, with the least upheaval in total.

    This is the assignment problem: every pairing of player and slot has a cost, and the cheapest full set is chosen.
    """
    slots = FORMATIONS[formation]
    cost = np.zeros((len(players), len(slots)))
    for i, p in enumerate(players):
        x, y = _HOME[p.role]
        x = x if p.x is None else p.x
        for j, s in enumerate(slots):
            # An unfamiliar job is worse the further it is up or down the pitch: two men moving one line beats one moving two.
            strange = 0 if s.role == p.role else 15 if related(s.role, p.role) else 10 + ((s.y - y) / 7) ** 2
            if s.role != p.role and {s.role, p.role} <= _OUT_WIDE and s.y >= 48:
                strange = 5  # a winger or full-back at wing-back
            elif s.role in ("LB", "RB") and p.role in ("CM", "AM", "ST"):
                strange += 20  # a central player out on the flank
            wrong_goal = 10_000 if (s.role == "GK") != (p.role == "GK") else 0
            cost[i, j] = np.hypot((s.x - x) / 2, s.y - y) + strange + wrong_goal
    rows, columns = linear_sum_assignment(cost)
    found = dict(zip(columns, rows))
    return [players[found[j]].code for j in range(len(slots))]
