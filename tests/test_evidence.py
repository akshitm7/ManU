from collections import Counter

import pytest

from united.evidence import facts, scores, story
from united.signings import CLUB, Record


def person(role="LB", club="Lens"):
    return Record("x", club, "fra.1", 900, 900, Counter({role: 900}), {"fra.1"}, {club})


def stats(carries=9.0, passes=80.0, duels=50.0, minutes=900.0):
    return dict(minutes=minutes, recoveries=40.0, duelsWon=duels, duels=100.0,
                shotAssists=5.0, progressiveCarries=carries, accuratePasses=passes, totalPasses=100.0, goalAssists=1.0)


@pytest.fixture
def world():
    people = {f"p{i}": person() for i in range(10)} | {"ours": person(club=CLUB), "keeper": person("GK")}
    numbers = {f"p{i}": stats(carries=float(i), passes=90.0 - i) for i in range(10)} | {"ours": stats(carries=2.0), "keeper": stats(99)}
    return numbers, people


def test_percentile_against_the_same_role(world):
    best = facts("p9", "LB", *world)[0]
    assert (best.label, best.value, best.percentile, best.ours) == ("Runs carrying the ball forward", "0.90", 100, "0.20")


def test_ties_sit_in_the_middle(world):
    assert next(f for f in facts("p3", "LB", *world) if f.label == "Assists").percentile == 50


def test_story_has_strengths_and_a_doubt(world):
    s = story("p9", "LB", *world)
    assert [g["label"] for g in s["good"]] == ["Runs carrying the ball forward"] and s["worst"]["label"] == "Passes completed"


def test_few_duels_are_not_judged(world):
    numbers, people = world
    people = {p: person("CB") for p in people}
    label = lambda: [f.label for f in facts("p9", "CB", numbers, people)]
    assert "Duels won" in label()
    numbers["p9"] = {**numbers["p9"], "duels": 10.0, "duelsWon": 10.0}
    assert "Duels won" not in label()


def test_player_without_numbers_has_no_story(world):
    assert story("nobody", "LB", *world) == {"good": [], "worst": None, "role": "Left-back"}


def test_scores_run_from_poor_to_good_within_a_role():
    people = {f"p{i}": person() for i in range(9)}
    v = scores({f"p{i}": dict(stats(carries=float(i), passes=80.0 + i), shotAssists=i, recoveries=i, goalAssists=i) for i in range(9)}, people)
    assert [v[f"p{i}"] for i in range(9)] == sorted(v.values()) and v["p4"] == pytest.approx(50) and 0 < v["p0"] < 25 and 75 < v["p8"] < 100


def test_few_minutes_pull_a_score_to_the_middle(world):
    numbers, people = world
    settled = scores({**numbers, "p9": stats(carries=30.0, minutes=3000.0)}, people)["p9"]
    brief = scores({**numbers, "p9": stats(carries=5.0, minutes=500.0)}, people)["p9"]  # the same rate
    assert abs(brief - 50) < abs(settled - 50)


def test_busy_defending_is_not_rewarded(world):
    numbers, people = world
    busy = {**numbers, "p5": {**numbers["p5"], "effectiveTackles": 99.0, "interceptions": 99.0, "totalClearance": 99.0}}
    assert scores(busy, people) == scores(numbers, people)
