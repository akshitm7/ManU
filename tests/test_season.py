from dataclasses import replace
from datetime import timedelta

import numpy as np
import pytest

from tests.conftest import TEAMS
from united.season import find_deductions, simulate, table
from united.sources import Standing
from united.strength import ModelConfig, fit

NEXT = 191


@pytest.fixture(scope="module")
def s(league):
    return fit(league[1], league[1][-1].date + timedelta(days=1), ModelConfig(3650, 3.0))


@pytest.fixture(scope="module")
def sim(s, schedule):
    return simulate(s, schedule, {}, n=8000)


def official(fixtures):
    return {r.team: Standing(r.played, r.points) for r in table(fixtures, {})}


def test_table_adds_up(schedule):
    rows = table(schedule, {})
    played = [f for f in schedule if f.finished]
    draws = sum(f.home_goals == f.away_goals for f in played)
    assert sum(r.points for r in rows) == 3 * len(played) - draws
    assert sum(r.gd for r in rows) == 0 and sum(r.played for r in rows) == 380
    assert [(r.points, r.gd, r.gf) for r in rows] == sorted(((r.points, r.gd, r.gf) for r in rows), reverse=True)


def test_every_position_filled_once(sim):
    assert sum(sim.position_probs(t) for t in sim.teams) == pytest.approx(np.ones(20))
    assert sim.position_probs("A").sum() == pytest.approx(1)


def test_finished_season_is_certain(s, schedule):
    done = [replace(f, home_goals=1, away_goals=0, finished=True) if not f.finished else f for f in schedule]
    rows = table(done, {})
    sim = simulate(s, done, {}, n=500)
    clear = [i for i in range(20) if all((rows[i].points, rows[i].gd, rows[i].gf) !=
             (rows[j].points, rows[j].gd, rows[j].gf) for j in range(20) if j != i)]
    assert clear and all(sim.position_probs(rows[i].team)[i] == 1 for i in clear)


def test_undated_match_is_simulated(s, schedule):
    undated = [replace(f, kickoff=None) if f.id == NEXT else f for f in schedule]
    sim = simulate(s, undated, {}, n=500)
    assert 0 < sim.outcome_share(NEXT, "H") < 1


def test_deduction_found_and_applied(schedule):
    truth = official(schedule)
    docked = {**truth, "A": Standing(truth["A"].played, truth["A"].points - 6)}
    found = find_deductions(schedule, docked)
    assert found == {"A": 6}
    assert {r.team: r.points for r in table(schedule, found)}["A"] == truth["A"].points - 6


def test_lagging_source_is_not_a_deduction(schedule):
    truth = official(schedule)
    assert find_deductions(schedule, {**truth, "A": Standing(truth["A"].played - 1, truth["A"].points - 3)}) is None
    assert find_deductions(schedule, truth) == {}


def test_deduction_hurts_in_simulation(s, schedule, sim):
    docked = simulate(s, schedule, {"A": 30}, n=2000)
    assert docked.prob("A", 1, 4) < sim.prob("A", 1, 4)


def test_winning_helps(sim, schedule):
    home = next(f for f in schedule if f.id == NEXT).home
    best = lambda x: float(np.arange(1, 21) @ sim.given(NEXT, x).position_probs(home))
    assert best("H") < best("D") < best("A")


@pytest.mark.parametrize("outcome", ["H", "D", "A"])
def test_what_if_is_respected(s, schedule, outcome):
    sim = simulate(s, schedule, {}, n=1000, fixed={NEXT: outcome})
    assert sim.outcome_share(NEXT, outcome) == 1


def test_simulated_outcomes_match_the_model(s, schedule):
    from united.strength import outcome_probs
    f = next(f for f in schedule if f.id == NEXT)
    sim = simulate(s, schedule, {}, n=20000)
    shares = [sim.outcome_share(NEXT, o) for o in "HDA"]
    assert shares == pytest.approx(outcome_probs(s, f.home, f.away), abs=0.03)


def test_same_seed_same_answer(s, schedule):
    a, b = (simulate(s, schedule, {}, n=300, seed=4) for _ in range(2))
    assert (a.positions == b.positions).all()


def test_forced_scores_follow_the_same_model():
    """Forcing a result gives the same scores as keeping only the free draws that ended that way."""
    from united.season import _draw_scores
    rng = np.random.default_rng(0)
    lam, mu = np.full(60000, 1.1), np.full(60000, 1.7)
    h, a = _draw_scores(lam, mu, -0.05, rng, None)
    for outcome, keep in (("H", h > a), ("D", h == a), ("A", h < a)):
        fh, fa = _draw_scores(lam, mu, -0.05, rng, outcome)
        assert (fh.mean(), fa.mean()) == pytest.approx((h[keep].mean(), a[keep].mean()), abs=0.04)


def test_very_unlikely_pick_is_drawn_at_once():
    from united.season import _draw_scores

    class CountingRng:
        def __init__(self):
            self.rng, self.calls = np.random.default_rng(0), 0

        def __getattr__(self, name):
            self.calls += 1
            return getattr(self.rng, name)

    rng = CountingRng()
    h, a = _draw_scores(np.full(2000, 0.1), np.full(2000, 5.0), -0.05, rng, "H")
    assert (h > a).all() and rng.calls <= 3


@pytest.mark.parametrize("outcome", ["H", "A"])
def test_picking_a_result_agrees_with_seasons_where_it_happened(league, schedule, outcome):
    """A result is also evidence about how strong the teams are, whichever way we look at it."""
    weak = fit(league[1][::12], league[1][-1].date + timedelta(days=1), ModelConfig(3650, 1.0))
    home = next(f for f in schedule if f.id == NEXT).home
    free = simulate(weak, schedule, {}, n=40000)
    mean = lambda sim: sim.points[:, sim.teams.index(home)].mean()
    picked = simulate(weak, schedule, {}, n=40000, seed=1, fixed={NEXT: outcome})
    assert mean(picked) == pytest.approx(mean(free.given(NEXT, outcome)), abs=0.35)
