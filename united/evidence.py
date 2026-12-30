"""How a player's published numbers compare with others in his role. Shown beside a suggestion, never used to rank."""
from bisect import bisect_left, bisect_right
from collections.abc import Callable
from dataclasses import asdict, dataclass

from united.lineups import ROLES
from united.signings import CLUB, Record

Stats = dict[str, float]


@dataclass(frozen=True)
class Fact:
    label: str
    value: str
    percentile: int  # share of regulars in this role he beats, in percent
    ours: str | None  # United's players in the role, weighted by minutes


@dataclass(frozen=True)
class _Measure:
    label: str
    read: Callable[[Stats], float | None]
    share: bool = False  # a percentage instead of a number per 90 minutes

    def text(self, v: float) -> str:
        return f"{v:.0%}" if self.share else f"{v:.2f}" if v < 1 else f"{v:.1f}"


def _per_90(label: str, key: str) -> _Measure:
    return _Measure(label, lambda s: s.get(key, 0) / s["minutes"] * 90)


def _ratio(label: str, part: str, whole: Callable[[Stats], float], least: float) -> _Measure:
    return _Measure(label, lambda s: s.get(part, 0) / whole(s) if whole(s) >= least else None, share=True)


_MEASURES = {
    "goals": _per_90("Goals", "totalGoals"),
    "assists": _per_90("Assists", "goalAssists"),
    "on_target": _per_90("Shots on target", "shotsOnTarget"),
    "key_passes": _per_90("Passes leading to a shot", "shotAssists"),
    "box": _per_90("Touches in the opposition box", "touchesInOppBox"),
    "carries": _per_90("Runs carrying the ball forward", "progressiveCarries"),
    "tackles": _per_90("Tackles won", "effectiveTackles"),
    "interceptions": _per_90("Interceptions", "interceptions"),
    "recoveries": _per_90("Loose balls won", "recoveries"),
    "clearances": _per_90("Clearances", "totalClearance"),
    "duels": _ratio("Duels won", "duelsWon", lambda s: s.get("duels", 0), 30),
    "passing": _ratio("Passes completed", "accuratePasses", lambda s: s.get("totalPasses", 0), 100),
    "saves": _ratio("Shots on target saved", "saves", lambda s: s.get("saves", 0) + s.get("goalsConceded", 0), 20),
}
_FULL_BACK = "tackles interceptions recoveries duels key_passes carries passing assists"
_FOR_ROLE = {
    "GK": "saves passing", "RB": _FULL_BACK, "LB": _FULL_BACK,
    "CB": "interceptions clearances duels recoveries tackles passing carries",
    "CM": "key_passes carries recoveries tackles interceptions duels passing goals assists",
    "W": "goals assists on_target key_passes box carries duels", "ST": "goals on_target assists box key_passes duels",
}


def facts(player: str, role: str, stats: dict[str, Stats], records: dict[str, Record]) -> list[Fact]:
    """Every measure for the role, best first. Regulars in the same role across the big five are the comparison."""
    if player not in stats:
        return []
    same = [p for p in stats if p in records and records[p].role == role]
    ours = [p for p in same if records[p].club == CLUB]
    found = []
    for name in _FOR_ROLE[role].split():
        m = _MEASURES[name]
        mine = m.read(stats[player])
        others = sorted(v for v in (m.read(stats[p]) for p in same if p != player) if v is not None)
        if mine is None or not others:
            continue
        united = [(m.read(stats[p]), stats[p]["minutes"]) for p in ours]
        united = [(v, n) for v, n in united if v is not None]
        average = sum(v * n for v, n in united) / sum(n for _, n in united) if united else None
        rank = (bisect_left(others, mine) + bisect_right(others, mine)) / 2 / len(others)
        found.append(Fact(m.label, m.text(mine), round(100 * rank), m.text(average) if average is not None else None))
    return sorted(found, key=lambda f: -f.percentile)


def story(player: str, role: str, stats: dict[str, Stats], records: dict[str, Record]) -> dict:
    """What he does best, and the one thing he does worst."""
    found = facts(player, role, stats, records)
    good = [f for f in found[:3] if f.percentile >= 60]
    worst = found[-1] if found and found[-1].percentile <= 40 else None
    return {"good": [asdict(f) for f in good], "worst": asdict(worst) if worst else None, "role": ROLES[role]}
