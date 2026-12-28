from dataclasses import replace
from datetime import timedelta

import numpy as np
import pytest
from scipy.stats import spearmanr

from tests.conftest import TEAMS
from united.strength import ModelConfig, fit, outcome_probs, score_matrix

CFG = ModelConfig(half_life_days=3650, shrinkage=3.0)


@pytest.fixture(scope="module")
def s(league):
    return fit(league[1], league[1][-1].date + timedelta(days=1), CFG)


def test_probabilities_are_valid(s):
    assert sum(outcome_probs(s, "A", "T")) == pytest.approx(1)
    assert score_matrix(s, "A", "T").sum() == pytest.approx(1)
    assert (score_matrix(s, "A", "T") >= 0).all()
    assert outcome_probs(s, "A", "T")[0] > outcome_probs(s, "T", "A")[0]


def test_home_advantage(s):
    assert outcome_probs(s, "J", "K")[0] > outcome_probs(s, "K", "J")[2]


def test_recovers_known_strengths(s, league):
    assert spearmanr(league[0], [s.attack(t) for t in TEAMS]).statistic > 0.8
    assert spearmanr(league[0], [s.defence(t) for t in TEAMS]).statistic > 0.8


def test_future_matches_are_ignored(league):
    matches = sorted(league[1], key=lambda m: m.date)
    cut = matches[300].date
    past = [m for m in matches if m.date < cut]
    changed = past + [replace(m, home_goals=9) for m in matches if m.date >= cut]
    assert outcome_probs(fit(changed, cut, CFG), "A", "B") == outcome_probs(fit(past, cut, CFG), "A", "B")


def test_recent_results_count_more(league):
    matches = league[1][:380]
    end = matches[-1].date + timedelta(days=1)
    late_wins = [replace(m, home_goals=6 if m.home == "T" else m.home_goals)
                 if m.date > end - timedelta(days=30) else m for m in matches]
    late_wins += [replace(m, season="extra", home="T", away=x, home_goals=6, away_goals=0,
                          date=end - timedelta(days=2)) for m, x in zip(matches, "ABCDE")]
    long, short = (fit(late_wins, end, replace(CFG, half_life_days=d)).attack("T") for d in (3650, 20))
    assert short > long


def test_little_evidence_means_more_uncertainty(league):
    end = league[1][-1].date + timedelta(days=1)
    few = [m for m in league[1] if "T" not in (m.home, m.away)] + \
          [m for m in league[1] if "T" in (m.home, m.away)][:3]
    draws = fit(few, end, CFG).sample(4000, np.random.default_rng(0))
    spread = draws.attack.std(axis=0)
    assert spread[draws.teams.index("T")] > 1.5 * spread[draws.teams.index("A")]


def test_promoted_club_starts_below_the_level_it_dominated(league):
    """The second tier is weaker; a mover links the two and a champion there is not a champion here."""
    top = league[1]
    lower = [replace(m, division="E1", home=m.home.lower(), away=m.away.lower()) for m in top]
    rng = np.random.default_rng(3)
    movers = [replace(top[i], season="next", home=h, away=a, home_goals=int(rng.poisson(0.9)),
                      away_goals=int(rng.poisson(2.2)), date=top[-1].date + timedelta(hours=i))
              for i, (h, a) in enumerate((h, a) for h in "abc" for a in TEAMS)]
    s = fit(top + lower + movers, top[-1].date + timedelta(days=9), CFG)
    assert s.attack("a") < s.attack("A") and s.defence("d") < s.defence("D")


def test_expected_goals_are_used_only_when_asked(league):
    matches = [replace(m, home_xg=3.0 if m.home == "T" else m.home_goals, away_xg=float(m.away_goals))
               for m in league[1]]
    end = matches[-1].date + timedelta(days=1)
    assert fit(matches, end, CFG).attack("T") == fit(league[1], end, CFG).attack("T")
    assert fit(matches, end, replace(CFG, xg_weight=0.5)).attack("T") > fit(matches, end, CFG).attack("T")


def test_no_history_is_an_error(league):
    with pytest.raises(ValueError, match="no matches"):
        fit(league[1], league[1][0].date, CFG)
