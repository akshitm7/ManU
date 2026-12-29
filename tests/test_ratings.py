from dataclasses import replace
from datetime import datetime, timedelta, timezone

import numpy as np
import pytest

from united.players import PlayerMatch
from united.ratings import Scale, rate

T = datetime(2025, 8, 20, tzinfo=timezone.utc)


def appearance(i=0, season="2425", position="MID", bps=14, minutes=90, **kw):
    base = dict(season=season, code=i, name=f"P{i}", position=position, team="Man United", opponent="Hull", home=True,
                kickoff=T + timedelta(days=i % 200), minutes=minutes, started=True, bps=bps, goals=0, assists=0, xg=0.1,
                xa=0.1, saves=0, conceded=1, xg_conceded=1.2)
    return PlayerMatch(**base | kw)


def season(code, shift, n=400, position="GK", seed=0):
    draws = np.random.default_rng(seed).normal(14 + shift, 8, n)
    return [appearance(i, code, position, int(b)) for i, b in enumerate(draws)]


@pytest.fixture(scope="module")
def data():
    return season("2324", 4) + season("2425", -2, seed=1) + season("2324", 0, position="MID") + \
        season("2425", 2, position="MID", seed=2)


@pytest.fixture(scope="module")
def scale(data):
    return Scale.from_matches(data)


def test_middle_of_the_scale(data, scale):
    middle = int(np.median([m.bps for m in data if m.season == "2425" and m.position == "MID"]))
    assert rate(appearance(bps=middle), scale) == pytest.approx(6.5, abs=0.2)


def test_ratings_stay_in_range_and_spread_sensibly(data, scale):
    ratings = [rate(m, scale) for m in data]
    assert all(1 <= r <= 10 for r in ratings) and rate(appearance(bps=500), scale) <= 10
    assert 0.6 < np.mean([5.5 <= r <= 7.5 for r in ratings]) < 0.75


def test_more_points_never_lowers_a_rating(scale):
    ratings = [rate(appearance(bps=b), scale) for b in range(-20, 80)]
    assert ratings == sorted(ratings)


def test_brief_substitute_is_not_rated(scale):
    assert rate(appearance(minutes=19), scale) is None and rate(appearance(minutes=20), scale) is not None


def test_rule_change_does_not_move_ratings(data, scale):
    mean = lambda s: np.mean([rate(m, scale) for m in data if m.season == s and m.position == "GK"])
    assert mean("2324") == pytest.approx(mean("2425"), abs=0.1)


def test_new_season_leans_on_the_last_one_until_it_has_enough_matches(data):
    """Three freak results must not define what is normal."""
    freak = [appearance(i, "2526", bps=60) for i in range(3)]
    scale = Scale.from_matches(data + freak)
    assert rate(appearance(season="2526", bps=60), scale) > 8.5
    assert rate(appearance(season="2526", bps=16), scale) == pytest.approx(6.5, abs=0.3)
