from collections import Counter
from dataclasses import replace
from datetime import timedelta

import numpy as np
import pytest

from tests import labworld
from tests.world import NOW
from united.formations import FORMATIONS, arrange, closest
from united.lab import BadEleven, Side, check, last_line_up, rates, sheet, side
from united.lineups import ROLES
from united.playout import Person, play
from united.strength import score_grid
from united.styles import KINDS, Measure, Style


@pytest.fixture
def lab(store):
    labworld.fill(store)
    return store


def names(players, eleven):
    return [players[c].name for c in eleven]


def test_every_formation_is_eleven_known_roles():
    for name, slots in FORMATIONS.items():
        assert len(slots) == 11 and [s.role for s in slots].count("GK") == 1 and {s.role for s in slots} <= set(ROLES)
        assert sum(int(n) for n in name.split("-")) == 10 and len({(s.x, s.y) for s in slots}) == 11
        assert all(5 <= s.x <= 95 and 0 <= s.y <= 95 for s in slots)


def test_unlisted_formation_finds_the_closest():
    assert closest("4-2-3-1") == "4-2-3-1" and closest("4-4-1-1") in ("4-2-3-1", "4-4-2") and closest("3-3-3-1") in FORMATIONS and closest("") == "4-2-3-1"


def test_last_line_up_keeps_everyone_in_place(lab):
    players = sheet(lab, NOW)
    last = last_line_up(lab, players, NOW)
    slots = FORMATIONS[last.formation]
    assert last.formation == "4-2-3-1" and last.replaced == []
    placed = {players[c].name: (s.role, s.x) for c, s in zip(last.eleven, slots)}
    assert placed["Mount"][1] < 50 < placed["Mbeumo"][1] and placed["Mainoo"][1] < placed["Tielemans"][1]
    assert placed["Shaw"][1] < placed["Maguire"][1] and placed["Lammens"][0] == "GK" and placed["B.Fernandes"][0] == "AM"


def test_injured_starter_is_replaced_and_named(lab):
    labworld.change(lab, "Šeško", status="i", chance=0.0)
    players = sheet(lab, NOW)
    last = last_line_up(lab, players, NOW)
    assert last.replaced == [("Šeško", "Zirkzee")] and "Šeško" in names(players, last.played) and "Šeško" not in names(players, last.eleven)


def test_sold_starter_is_replaced(lab):
    labworld.change(lab, "Dalot", status="u", chance=0.0)
    last = last_line_up(lab, sheet(lab, NOW), NOW)
    assert last.replaced == [("Dalot", "Mazraoui")]


def test_no_matches_held_gives_none(store):
    with store._db() as db:
        db.execute("DELETE FROM league_matches")
    assert last_line_up(store, sheet(store, NOW), NOW) is None


@pytest.mark.parametrize("formation", list(FORMATIONS))
def test_changing_formation_keeps_the_same_eleven(lab, formation):
    players = sheet(lab, NOW)
    last = last_line_up(lab, players, NOW)
    new = arrange([players[c] for c in last.eleven], formation)
    assert sorted(new) == sorted(last.eleven)
    placed = {players[c].name: s.role for c, s in zip(new, FORMATIONS[formation])}
    assert placed["Lammens"] == "GK" and placed["Šeško"] == "ST" and {placed["Shaw"], placed["Maguire"]} == {"CB"}


def test_line_ups_that_cannot_be_played_are_refused(lab):
    players = sheet(lab, NOW)
    last = last_line_up(lab, players, NOW)
    c = labworld.CODES
    good = list(last.eleven)
    check(good, last.formation, players)
    swap = lambda old, new: [c[new] if x == c[old] else x for x in good]
    for bad, why in ((good[:10], "eleven"), (good[:10] + good[:1], "twice"), (swap("Shaw", "Yoro"), "Yoro"), (good[:10] + [1], "not in the squad"),
                     (swap("Shaw", "Heaton"), "goal"), ([good[1], good[0], *good[2:]], "goal")):
        with pytest.raises(BadEleven, match=why):
            check(bad, last.formation, players)
    with pytest.raises(BadEleven, match="formation"):
        check(good, "1-1-8", players)


def total(lab, changes=(), formation=None):
    players = sheet(lab, NOW)
    last = last_line_up(lab, players, NOW)
    c = labworld.CODES
    eleven = list(last.eleven)
    for old, new in changes:
        eleven[eleven.index(c[old])] = c[new]
    return rates(side(eleven, last.formation, players), side(last.played, last.formation, players), 1.5, 1.2)


def test_last_line_up_changes_nothing(lab):
    assert total(lab) == (1.5, 1.2)


def test_dropping_the_main_scorer_lowers_goals_a_little(lab):
    lam, mu = total(lab, [("Šeško", "Lacey")])
    # wingers never score in this league, so about 36% of the attack goes: exp(-0.3 * 0.36) = 0.90
    assert 0.88 * 1.5 < lam < 0.92 * 1.5 and mu == pytest.approx(1.2)


def test_reserve_goalkeeper_raises_goals_conceded(lab):
    lam, mu = total(lab, [("Lammens", "Heaton")])
    assert 1.01 * 1.2 < mu < 1.10 * 1.2 and lam == pytest.approx(1.5, rel=0.01)


def test_striker_at_centre_back_does_not_add_goals(lab):
    lam, mu = total(lab, [("Shaw", "Zirkzee")])
    assert lam <= 1.5 * 1.01 and mu > 1.2


def test_defending_counts_where_he_lines_up_not_what_fpl_calls_him(lab):
    _, mu = total(lab, [("Dorgu", "Zirkzee")])  # FPL lists Dorgu as a midfielder
    assert 1.01 * 1.2 < mu < 1.10 * 1.2


def test_extra_defender_is_the_nearest_player_not_a_forward(lab):
    players = sheet(lab, NOW)
    last = last_line_up(lab, players, NOW)
    new = arrange([players[c] for c in last.eleven], "5-3-2")
    placed = {players[c].name: s.role for c, s in zip(new, FORMATIONS["5-3-2"])}
    assert [n for n, role in placed.items() if role == "CB" and n not in ("Shaw", "Maguire")][0] in ("Mainoo", "Tielemans", "Dorgu", "Dalot")


def test_a_winger_not_the_number_ten_becomes_a_wing_back(lab):
    players = sheet(lab, NOW)
    last = last_line_up(lab, players, NOW)
    for shape in ("3-4-3", "3-4-2-1"):
        placed = {players[c].name: s.role for c, s in zip(arrange([players[c] for c in last.eleven], shape), FORMATIONS[shape])}
        assert placed["B.Fernandes"] not in ("LB", "RB")


def test_player_who_has_never_played_works(lab):
    lam, mu = total(lab, [("Shaw", "Heaven")])
    assert 1.3 < lam < 1.7 and 1.2 < mu < 1.4


def test_effect_is_capped():
    lam, mu = rates(Side(9.0, 0.0), Side(1.0, 1.0), 1.5, 1.2)
    assert lam <= 1.5 * np.exp(0.15) + 1e-9 and mu <= 1.2 * np.exp(0.3) + 1e-9


def test_new_season_starts_from_last_seasons_defence(lab):
    """August: fixtures for the new season exist, but nobody has played in it."""
    lab.save_fixtures("2728", [replace(f, kickoff=f.kickoff and f.kickoff + timedelta(days=364), home_goals=None, away_goals=None, finished=False)
                               for f in lab.fixtures("2627")])
    summer = NOW + timedelta(days=200)
    players = sheet(lab, summer)
    last = last_line_up(lab, players, summer)
    base = side(last.played, last.formation, players)
    assert base.defence > 0.9 and players[labworld.CODES["Shaw"]].minutes > 90
    labworld.change(lab, "Dalot", status="u", chance=0.0)
    players = sheet(lab, summer)
    assert last_line_up(lab, players, summer).replaced == [("Dalot", "Mazraoui")]


# --- Playing it out ---

def style(cross=0.1, possession=50.0, shots=13.0):
    rest = (1 - cross) / (len(KINDS) - 1)
    m = {k: Measure(rest, rest, 0, 1) for k in KINDS} | {"cross": Measure(cross, 0.1, 0, 1)}
    return Style("4-4-2", 10, m | {"possession": Measure(possession, 50, 40, 60), "shots": Measure(shots, 13, 10, 16),
                                   "long_balls": Measure(10, 13, 8, 12), "crosses": Measure(3, 4, 2, 4)})


PEOPLE = [Person("Keeper", "GK", 0.0, 0.0)] + [Person(f"P{i}", r, 0.1 * i, 0.1) for i, r in enumerate(["LB", "CB", "CB", "RB", "CM", "CM", "AM", "W", "W", "ST"], 1)]
SCORED = {k: 0.1 for k in KINDS}
TIMES = [10.0, 30.0, 55.0, 80.0, 90.0]


def one(seed=0, lam=1.6, mu=1.1, ours=None, theirs=None):
    return play(lam, mu, -0.05, (ours or style(), theirs or style()), (PEOPLE, PEOPLE), ("Man United", "Sunderland"), SCORED, TIMES, np.random.default_rng(seed))


def test_plays_agree_with_the_odds():
    grid = score_grid(1.6, 1.1, -0.05)
    rng = np.random.default_rng(1)
    n = 6000
    seen = Counter(np.sign(m.score[0] - m.score[1]) for m in (play(1.6, 1.1, -0.05, (style(), style()), (PEOPLE, PEOPLE), ("A", "B"), SCORED, TIMES, rng) for _ in range(n)))
    assert seen[1] / n == pytest.approx(np.tril(grid, -1).sum(), abs=0.02) and seen[0] / n == pytest.approx(np.trace(grid), abs=0.02)


def test_events_add_up():
    for seed in range(60):
        m = one(seed)
        for i in (0, 1):
            goals = [e for e in m.events if e["side"] == i and e["result"] == "goal"]
            assert len(goals) == m.score[i] and m.shots[i] == sum(e["side"] == i and e["result"] != "" for e in m.events) >= m.score[i]
        minutes = [e["minute"] for e in m.events]
        assert minutes == sorted(minutes) and 1 <= minutes[0] and minutes[-1] <= 90
        assert sum(m.possession) == 100 and all(20 <= p <= 80 for p in m.possession)


def test_running_score_is_in_the_goal_lines():
    m = next(m for m in map(one, range(50)) if sum(m.score) >= 2)
    last = [e for e in m.events if e["result"] == "goal"][-1]
    assert f"{m.score[0]}–{m.score[1]}" in last["text"]


def test_crossing_team_gets_more_crossed_shots():
    count = lambda s: sum(e["kind"] == "cross" for seed in range(80) for e in one(seed, ours=s).events if e["side"] == 0)
    assert count(style(cross=0.5)) > 2 * count(style(cross=0.1))


def test_style_changes_shots_and_possession_not_goals():
    many = [one(s, ours=style(shots=22, possession=65)) for s in range(300)]
    few = [one(s, ours=style(shots=8, possession=40)) for s in range(300)]
    mean = lambda ms, f: np.mean([f(m) for m in ms])
    assert mean(many, lambda m: m.shots[0]) > mean(few, lambda m: m.shots[0]) + 8 and mean(many, lambda m: m.possession[0]) > 60
    assert mean(many, lambda m: m.score[0]) == pytest.approx(mean(few, lambda m: m.score[0]), abs=0.3)


def test_goalkeeper_never_shoots_and_nobody_passes_to_himself():
    for seed in range(80):
        for e in one(seed).events:
            assert "Keeper" != e.get("shooter") and (e.get("creator") is None or e["creator"] != e["shooter"])


def test_same_seed_same_match():
    assert one(5) == one(5)
