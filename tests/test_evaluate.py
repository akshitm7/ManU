import math
from dataclasses import replace
from datetime import timedelta

import numpy as np
import pytest

from tests.conftest import START, play
from united.evaluate import Prediction, score, walk_forward, xg_gain
from united.strength import ModelConfig

CFG = ModelConfig(365, 3.0)


@pytest.fixture(scope="module")
def matches():
    rng = np.random.default_rng(5)
    strength = np.linspace(0.5, -0.5, 6)
    old = [replace(m, season="2425") for m in play(strength, strength, rng, START - timedelta(days=365))]
    new = [replace(m, season="2526", odds=(2.0, 4.0, 4.0)) for m in play(strength, strength, rng)]
    return sorted(old + new, key=lambda m: m.date)


def test_only_the_asked_season_is_predicted(matches):
    preds = walk_forward(matches, "2526", CFG)
    assert len(preds) == 30 and {p.match.season for p in preds} == {"2526"}


def test_no_prediction_sees_its_own_result(matches):
    last = matches[-1]
    flipped = matches[:-1] + [replace(last, home_goals=last.away_goals + 7)]
    assert walk_forward(matches, "2526", CFG)[-1].probs == walk_forward(flipped, "2526", CFG)[-1].probs


def test_bookmaker_margin_is_removed(matches):
    m = replace(matches[-1], odds=(1.9, 3.8, 3.8))
    p = walk_forward(matches[:-1] + [m], "2526", CFG)[-1]
    assert p.bookmaker == pytest.approx((0.5, 0.25, 0.25))


def test_score_by_hand(matches):
    home_win = replace(matches[0], home_goals=1, away_goals=0)
    acc = score([Prediction(home_win, (0.5, 0.3, 0.2), (0.6, 0.2, 0.2), (0.4, 0.3, 0.3))])
    assert acc.n == 1
    assert acc.log_loss == pytest.approx(-math.log(0.5))
    assert acc.brier == pytest.approx(0.25 + 0.09 + 0.04)
    assert acc.bookmaker_log_loss == pytest.approx(-math.log(0.6))
    assert acc.baseline_log_loss == pytest.approx(-math.log(0.4))


def test_comparison_uses_the_same_matches(matches):
    """A match without odds is left out for everyone, so no one is judged on an easier set."""
    a = Prediction(replace(matches[0], home_goals=1, away_goals=0), (0.5, 0.3, 0.2), (0.6, 0.2, 0.2), (0.4, 0.3, 0.3))
    assert score([a, replace(a, probs=(0.01, 0.01, 0.98), bookmaker=None)]) == score([a])
    assert score([]) is None


def test_xg_gain_interval(matches):
    good = [Prediction(replace(m, home_goals=1, away_goals=0), (0.7, 0.2, 0.1), None, (0.4, 0.3, 0.3)) for m in matches]
    bad = [replace(p, probs=(0.4, 0.3, 0.3)) for p in good]
    low, high = xg_gain(bad, good)
    assert 0 < low <= high
    assert xg_gain(good, good) == (0, 0)
