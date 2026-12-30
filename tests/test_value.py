import json
from dataclasses import replace
from datetime import timedelta

import numpy as np
import pytest

from tests.big5 import Big5
from united.value import BACKTEST, ValueConfig, fit_values, stretches

CFG = ValueConfig(half_life_days=730, spread=0.12, use_stats=False)


@pytest.fixture(scope="module")
def big5():
    world = Big5()
    return world, world.play(rounds=6)


@pytest.fixture(scope="module")
def values(big5):
    _, matches = big5
    return fit_values(matches, matches[-1].kickoff + timedelta(days=1), CFG)


def test_stretches_cover_every_minute_and_goal(big5):
    m = big5[1][0]
    s = stretches([m])
    assert s.minutes.sum() == pytest.approx(90, abs=0.1) and s.goals.sum() == len(m.goals)
    assert (np.asarray(s.home.sum(axis=1)) == 11).all() and (np.asarray(s.away.sum(axis=1)) == 11).all()


def test_shots_on_target_keep_the_goal_total(big5):
    s = stretches(big5[1][:50])
    assert s.chances.sum() == pytest.approx(s.goals.sum()) and (s.chances >= 0).all()


def test_men_short_after_a_red_card(big5):
    m = big5[1][0]
    first = next(x for x in m.spells if x.off == 60 and x.side == "home")
    sent_off = replace(m, spells=tuple(replace(x, off=30.0) if x is first else x for x in m.spells))
    assert np.asarray(stretches([sent_off]).home.sum(axis=1)).min() == 10


def test_recovers_known_values(big5, values):
    """Differences between players at one club, where the club effect cannot do the work."""
    world, _ = big5
    for part in ("attack", "defence"):
        truth, found = [], []
        for club, squad in world.squad.items():
            t = np.array([getattr(world, part)[p] for p, _ in squad])
            f = np.array([getattr(values[p], part) for p, _ in squad])
            truth += list(t - t.mean())
            found += list(f - f.mean())
        assert np.corrcoef(truth, found)[0, 1] > 0.4


def test_errors_are_honest(big5, values):
    """About two in three true values should lie within one error of the estimate."""
    world, _ = big5
    off = [abs(values[p].attack - world.attack[p]) / values[p].attack_error for p in values]
    assert 0.5 < np.mean(np.array(off) < 1) < 0.85


def test_players_always_together_share_credit(big5):
    world, matches = big5
    a, b = "eng.1-0-0", "twin"  # a second goalkeeper who is on the pitch exactly when the first is
    paired = [replace(m, spells=m.spells + tuple(replace(s, player=b) for s in m.spells if s.player == a)) for m in matches]
    v = fit_values(paired, matches[-1].kickoff + timedelta(days=1), CFG)
    assert v[a].defence == pytest.approx(v[b].defence, abs=1e-4)


def test_few_minutes_stay_near_average(big5):
    world, matches = big5
    last = matches[-1]
    lucky = replace(last, spells=tuple(replace(s, player="new") if i == 5 else s for i, s in enumerate(last.spells)),
                    goals=tuple((float(t), last.spells[5].side) for t in range(1, 4)))
    v = fit_values(matches[:-1] + [lucky], last.kickoff + timedelta(days=1), CFG)["new"]
    assert abs(v.attack) < 0.05 and v.attack_error > 0.1


def test_only_earlier_matches_are_used(big5):
    _, matches = big5
    middle = matches[len(matches) // 2].kickoff
    changed = [m if m.kickoff < middle else replace(m, goals=()) for m in matches]
    one, two = (fit_values(x, middle, CFG) for x in (matches, changed))
    assert one == two


def test_stats_help_when_they_carry_information():
    world = Big5(seed=3)
    matches = world.play(rounds=1)
    when = matches[-1].kickoff + timedelta(days=1)
    truth = [world.attack[p] for s in world.squad.values() for p, _ in s]

    def fit(stats):
        v = fit_values(matches, when, replace(CFG, use_stats=stats))
        return [v[p].attack for s in world.squad.values() for p, _ in s]
    assert np.corrcoef(truth, fit(True))[0, 1] > np.corrcoef(truth, fit(False))[0, 1]


def test_mover_links_two_leagues():
    """Players who shone in Spain and then sink in England show that Spain is weaker."""
    world = Big5(seed=5, spread=0.05)
    for p in world.attack:
        if p.startswith("esp"):
            world.attack[p] -= 0.08
            world.defence[p] -= 0.08
    before = world.play("2425", rounds=2)
    for c in range(8):
        for i in (1, 5, 8, 10):
            world.move(f"esp.1-{c}-{i}", f"eng.1-{(c + 1) % 8}")
            world.move(f"eng.1-{c}-{i}", f"esp.1-{(c + 1) % 8}")
    matches = before + world.play("2526", start=before[-1].kickoff + timedelta(days=60), rounds=2)
    v = fit_values(matches, matches[-1].kickoff + timedelta(days=1), CFG)
    mean = lambda lg: np.mean([v[p].attack + v[p].defence for p in v if p.startswith(lg)])
    assert mean("eng") > mean("esp") + 0.02


def test_contest_sees_only_the_past_and_counts_every_match(big5):
    """Players matter in this world, so knowing them must beat knowing only the clubs."""
    from united.value import losses, newcomers
    world = Big5(seed=2)
    past = world.play("2425", rounds=4)
    for c in range(8):
        world.move(f"eng.1-{c}-0", f"eng.1-{(c + 1) % 8}")
    later = world.play("2526", start=past[-1].kickoff + timedelta(days=60), rounds=4)
    d = stretches(past + later)
    season = np.array([m.season for m in past + later])
    clubs, players = (losses(d, season, "2526", replace(CFG, attack=x, defence=x)) for x in (False, True))
    assert len(clubs) == len(later) and players.mean() < clubs.mean()
    scrambled = stretches(past + [replace(m, goals=()) for m in later])
    assert losses(scrambled, season, "2526", CFG).shape == clubs.shape
    assert newcomers(past + later, "2526").sum() > 0 and newcomers(past, "2425").sum() == 0


def test_published_verdict_matches_the_saved_result():
    """The app leaves this method out because neither part beat knowing only the clubs."""
    held = json.loads(BACKTEST.read_text())["held_out"]
    assert held["attack"]["interval"][0] < 0 and held["defence"]["interval"][0] < 0
