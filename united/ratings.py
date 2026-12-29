"""This app's own player ratings, from 1 to 10 with 6.5 as the middle.

A rating says how a performance score compares with other appearances in the same season, position and
length of time on the pitch. That keeps ratings steady when FPL changes how the score is worked out.
"""
from bisect import bisect_left, bisect_right
from collections import defaultdict
from dataclasses import dataclass

from scipy.special import ndtri

from united.players import PlayerMatch

MIDDLE = 6.5
MIN_MINUTES = 20
_SETTLED = 200  # long appearances in a position before a season stands on its own
_ENOUGH = 30


def _band(minutes: int) -> int:
    return 90 if minutes >= 90 else 60 if minutes >= 60 else MIN_MINUTES


def _previous(season: str) -> str:
    return f"{int(season[:2]) - 1:02d}{season[:2]}"


@dataclass(frozen=True)
class Scale:
    groups: dict[tuple, list[int]]  # sorted scores by (season, position, band) and (season, position)
    settled: dict[tuple[str, str], int]

    @classmethod
    def from_matches(cls, matches: list[PlayerMatch]) -> "Scale":
        groups, settled = defaultdict(list), defaultdict(int)
        for m in matches:
            if m.minutes >= MIN_MINUTES:
                groups[m.season, m.position, _band(m.minutes)].append(m.bps)
                groups[m.season, m.position].append(m.bps)
                settled[m.season, m.position] += m.minutes >= 60
        return cls({k: sorted(v) for k, v in groups.items()}, dict(settled))

    def _share_below(self, season: str, m: PlayerMatch) -> float | None:
        group = self.groups.get((season, m.position, _band(m.minutes)), [])
        if len(group) < _ENOUGH:
            group = self.groups.get((season, m.position), [])
        if not group:
            return None
        rank = (bisect_left(group, m.bps) + bisect_right(group, m.bps)) / 2
        return min(max(rank / len(group), 0.5 / len(group)), 1 - 0.5 / len(group))

    def share_below(self, m: PlayerMatch) -> float | None:
        now = self._share_below(m.season, m)
        weight = min(self.settled.get((m.season, m.position), 0) / _SETTLED, 1)
        before = self._share_below(_previous(m.season), m) if weight < 1 else None
        if now is None or before is None:
            return before if now is None else now
        return weight * now + (1 - weight) * before


def rate(m: PlayerMatch, scale: Scale) -> float | None:
    """The rating, or None for a short appearance."""
    share = scale.share_below(m) if m.minutes >= MIN_MINUTES else None
    return None if share is None else float(min(max(MIDDLE + ndtri(share), 1), 10))
