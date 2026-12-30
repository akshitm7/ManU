from collections import Counter

import pytest

from united.evidence import facts, story
from united.signings import CLUB, Record


def person(role="LB", club="Lens"):
    return Record("x", club, 900, 900, Counter({role: 900}), {"fra.1"}, {club})


def stats(tackles=9.0, passes=80.0, duels=50.0, minutes=900.0):
    return dict(minutes=minutes, effectiveTackles=tackles, interceptions=5.0, recoveries=40.0, duelsWon=duels, duels=100.0,
                shotAssists=5.0, progressiveCarries=30.0, accuratePasses=passes, totalPasses=100.0, goalAssists=1.0)


@pytest.fixture
def world():
    people = {f"p{i}": person() for i in range(10)} | {"ours": person(club=CLUB), "keeper": person("GK")}
    numbers = {f"p{i}": stats(tackles=float(i), passes=90.0 - i) for i in range(10)} | {"ours": stats(tackles=2.0), "keeper": stats(99)}
    return numbers, people


def test_percentile_against_the_same_role(world):
    best = facts("p9", "LB", *world)[0]
    assert (best.label, best.value, best.percentile, best.ours) == ("Tackles won", "0.90", 100, "0.20")


def test_ties_sit_in_the_middle(world):
    assert next(f for f in facts("p3", "LB", *world) if f.label == "Duels won").percentile == 50


def test_story_has_strengths_and_a_doubt(world):
    s = story("p9", "LB", *world)
    assert [g["label"] for g in s["good"]] == ["Tackles won"] and s["worst"]["label"] == "Passes completed"


def test_few_duels_are_not_judged(world):
    numbers, people = world
    numbers["p9"] = {**numbers["p9"], "duels": 10.0, "duelsWon": 10.0}
    assert "Duels won" not in [f.label for f in facts("p9", "LB", numbers, people)]


def test_player_without_numbers_has_no_story(world):
    assert story("nobody", "LB", *world) == {"good": [], "worst": None, "role": "Left-back"}
