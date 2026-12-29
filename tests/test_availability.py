from dataclasses import replace
from datetime import timedelta

import pytest

from tests.test_ratings import T, appearance
from united.availability import Missing, missing_share
from united.players import SquadPlayer

NOW = T + timedelta(days=100)


def games(n=10):
    """A striker with half the attacking threat, a midfielder with the rest, and two defenders."""
    rows = []
    for i in range(n):
        for code, position, xg in ((1, "FWD", 0.5), (2, "MID", 0.5), (3, "DEF", 0.0), (4, "GK", 0.0)):
            rows.append(replace(appearance(code, position=position, xg=xg, xa=0.0), kickoff=T + timedelta(days=7 * i)))
    return rows


def squad(**chances):
    return [SquadPlayer(c, c, f"P{c}", "MID", "Man United", "a", chances.get(f"p{c}", 1.0), "", None) for c in (1, 2, 3, 4)]


def test_nobody_missing():
    assert missing_share(squad(), games(), "Man United", NOW) == Missing(0, 0)


def test_missing_forward_lowers_only_attack():
    m = missing_share(squad(p1=0.0), games(), "Man United", NOW)
    assert m.attack == pytest.approx(0.5) and m.defence == 0


def test_missing_defender_lowers_only_defence():
    m = missing_share(squad(p3=0.0), games(), "Man United", NOW)
    assert m.attack == 0 and m.defence == pytest.approx(0.5)


def test_doubt_counts_in_part():
    assert missing_share(squad(p1=0.75), games(), "Man United", NOW).attack == pytest.approx(0.125)


def test_long_absence_no_longer_counts():
    """The team's recent results already show life without them."""
    rows = [m for m in games(20) if m.code != 1 or m.kickoff < T + timedelta(days=60)]
    assert missing_share(squad(p1=0.0), rows, "Man United", T + timedelta(days=200)).attack == 0


def test_departed_player_counts_as_missing():
    assert missing_share(squad()[1:], games(), "Man United", NOW).attack == pytest.approx(0.5)


def test_too_little_history_says_nothing():
    assert missing_share(squad(p1=0.0), games(3), "Man United", NOW) == Missing(0, 0)
