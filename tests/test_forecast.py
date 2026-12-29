import json
from dataclasses import replace
from datetime import timedelta

import numpy as np
import pytest

from tests.test_ratings import T, appearance
from united.forecast import BACKTEST, Expected, Form, expect, forms, reasons
from united.ratings import Scale


def career(code, n, bps=14, **kw):
    return [replace(appearance(code, bps=bps, **kw), kickoff=T + timedelta(days=7 * i)) for i in range(n)]


@pytest.fixture(scope="module")
def world():
    rng = np.random.default_rng(0)
    return [replace(m, bps=int(rng.normal(14, 8))) for c in range(40) for m in career(c, 20)]


@pytest.fixture(scope="module")
def scale(world):
    return Scale.from_matches(world)


EVEN = dict(position="MID", home=True, scoring=1.4, conceding=1.4)


def test_match_is_not_part_of_its_own_forecast(world, scale):
    last = career(5, 1)[0].kickoff + timedelta(days=7 * 19)
    changed = [replace(m, bps=99, xg=3.0) if m.code == 5 and m.kickoff == last else m for m in world]
    assert forms(world, scale, last)[5] == forms(changed, scale, last)[5]


def test_better_form_means_a_better_forecast(world, scale):
    good, bad = (forms(world + career(99, 20, b), scale, T + timedelta(days=900))[99] for b in (30, 0))
    assert expect(good, **EVEN).rating > expect(bad, **EVEN).rating + 0.2


@pytest.mark.parametrize("position", ["GK", "DEF", "MID", "FWD"])
def test_new_signing_gets_position_average(position):
    e = expect(Form(), **{**EVEN, "position": position})
    assert e.confidence == "low" and e.rating == pytest.approx(6.5, abs=0.5)
    assert e.low < e.rating < e.high


def test_confidence_grows_with_matches(world, scale):
    after = T + timedelta(days=900)
    level = lambda n: expect(forms(career(1, n), scale, after)[1], **EVEN).confidence
    assert [level(n) for n in (5, 6, 19, 20)] == ["low", "medium", "medium", "high"]


def test_harder_opponent_lowers_a_forwards_forecast():
    vs = lambda scoring, conceding: expect(Form(), "FWD", True, scoring, conceding).rating
    assert vs(0.7, 2.2) < vs(2.2, 0.7)


def expected(rating=6.5, **stats):
    usual = dict(xg=0.1, xa=0.1, tackles=2.0, recoveries=4.0, clearances=1.0, saves=0.0)
    return Expected(rating, rating - 1, rating + 1, usual | stats, "high")


def test_goal_is_the_first_reason():
    m = appearance(goals=1, xg=0.07, tackles=5, recoveries=4, clearances=1)
    assert reasons(m, expected(), 8.0) == ["Scored from chances worth 0.07 goals", "5 tackles, usually 2"]


def test_reasons_point_the_same_way_as_the_gap():
    m = appearance(position="DEF", goals=1, xg=0.05, conceded=3, tackles=2, recoveries=4, clearances=1)
    assert reasons(m, expected(), 8.0) == ["Scored from chances worth 0.05 goals"]
    assert reasons(m, expected(), 5.0) == ["3 goals conceded while on the pitch"]


def test_usual_numbers_allow_for_minutes():
    m = appearance(minutes=45, tackles=1, recoveries=2, clearances=0)
    assert reasons(m, expected(), 5.5) == []


def test_missing_stats_give_no_reasons():
    assert reasons(appearance(), expected(), 5.0) == []


def test_at_most_three_reasons():
    m = appearance(position="DEF", goals=2, xg=0.3, assists=2, conceded=0, tackles=9, recoveries=12, clearances=12)
    assert len(reasons(m, expected(), 9.5)) == 3


def test_shipped_forecaster_beat_the_constant_on_the_held_out_season():
    report = json.loads(BACKTEST.read_text(encoding="utf-8"))["held_out"]
    assert report["model"] < report["constant"] and 0.7 < report["inside_range"] < 0.9


def test_costly_moments_explain_a_poor_rating():
    m = appearance(yellow=1, own_goals=1, tackles=2, recoveries=4, clearances=1)
    assert reasons(m, expected(), 4.0) == ["Own goal", "Yellow card"]
    assert reasons(appearance(red=1, penalties_missed=1), expected(), 3.0) == ["Sent off", "Missed a penalty"]
    assert reasons(m, expected(), 8.0) == []
