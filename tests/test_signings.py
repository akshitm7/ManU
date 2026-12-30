from collections import Counter
from dataclasses import replace
from datetime import timedelta

import pytest

from tests.big5 import Big5
from united.lineups import Target
from united.players import SquadPlayer
from united.signings import CLUB, Rules, find_records, on_loan, shortlist, top_clubs, weak_roles

SEASON = "2425"


@pytest.fixture(scope="module")
def world():
    """United are eng.1-0. Every player scores 50 unless a test says otherwise."""
    w = Big5(seed=1)
    w.clubs["eng.1"][0] = CLUB
    w.squad[CLUB] = w.squad.pop("eng.1-0")
    matches = w.play(SEASON, rounds=2)
    return w, matches, find_records(matches, SEASON)


def role_of(world, p):
    return next(r for s in world[0].squad.values() for q, r in s if q == p)


@pytest.fixture
def scores(world):
    """United's left-backs are poor."""
    ours = {p for p, _ in world[0].squad[CLUB]}
    return {p: 20.0 if p in ours and role_of(world, p) == "LB" else 50.0 for p in world[0].attack}


def targets(world, **change):
    return [replace(Target(p, f"Player {p}", 24, c, "eng.1" if c == CLUB else c[:5]), **change)
            for c, s in world[0].squad.items() for p, _ in s]


def picks(world, scores, rules=Rules(), people=None, loans=(), records=None):
    records = records or world[2]
    return shortlist(weak_roles(records, scores), records, scores, targets(world) if people is None else people,
                     top_clubs(world[1], SEASON), rules, loans)


def test_weakest_role_is_found(world, scores):
    weak = weak_roles(world[2], scores)
    assert (weak[0].role, weak[0].score, weak[0].middle) == ("LB", 20, 50) and len(weak) == 7  # nobody plays as an attacking midfielder here
    assert all(w.gap == 0 for w in weak[1:]) and len(weak[0].players) == 2


def test_role_without_a_regular_is_unknown_not_worst(world, scores):
    ours = {p for p, r in world[0].squad[CLUB] if r == "GK"}
    keeper = next(w for w in weak_roles(world[2], {p: v for p, v in scores.items() if p not in ours}) if w.role == "GK")
    assert keeper.score is None and keeper.gap == 0


def test_records_add_up_minutes_and_find_the_role(world):
    p = world[0].squad["eng.1-1"][0][0]
    held = [s for m in world[1] for s in m.spells if s.player == p]
    r = world[2][p]
    assert r.minutes == pytest.approx(sum(s.off - s.on for s in held)) and (r.role, r.club, r.league) == ("GK", "eng.1-1", "eng.1")


def test_player_who_changed_league_is_one_person():
    w = Big5(seed=4)
    first = w.play("2324", rounds=1)
    w.move("esp.1-2-10", "eng.1-3")
    r = find_records(first + w.play("2425", start=first[-1].kickoff + timedelta(days=30), rounds=1), "2425")["esp.1-2-10"]
    assert (r.club, r.league) == ("eng.1-3", "eng.1") and r.minutes > r.minutes_this_season > 0


def test_only_better_players_for_weak_roles(world, scores):
    found = picks(world, scores)
    assert found and {p.role for p in found} == {"LB"} and all(p.score > 20 for p in found)
    assert not picks(world, {p: 50.0 for p in scores})  # nothing is weak, so nobody is suggested


def test_no_more_than_two_per_role_and_five_in_all(world, scores):
    ours = {p for p, _ in world[0].squad[CLUB]}
    poor = {p: {"LB": 10.0, "CB": 20.0, "ST": 30.0, "W": 40.0}.get(role_of(world, p), 50.0) if p in ours else v for p, v in scores.items()}
    found = picks(world, poor)
    assert [p.role for p in found] == ["LB", "LB", "CB", "CB", "ST"]  # biggest improvement first, and not the fourth role


def test_filters(world, scores):
    some = lambda **change: [t for t in targets(world, **change) if role_of(world, t.player) == "LB"]
    assert picks(world, scores, people=some(age=28)) and picks(world, scores, people=some(age=18))
    for change in (dict(age=29), dict(age=17), dict(age=None), dict(club=CLUB)):
        assert not picks(world, scores, people=some(**change))
    assert not picks(world, scores, rules=Rules(minutes=10 ** 6)) and not picks(world, scores, rules=Rules(this_season=10 ** 6))


def test_top_clubs_are_left_out_unless_asked_for(world, scores):
    top = top_clubs(world[1], SEASON)
    assert len(top) == 8  # four in each league
    better = {p: 90.0 if any(p == q for c in top - {CLUB} for q, _ in world[0].squad[c]) else v for p, v in scores.items()}
    clubs = lambda rules: {p.club for p in picks(world, better, rules)}
    assert clubs(Rules()) and not clubs(Rules()) & top and clubs(Rules(top_clubs=True)) <= top


def test_former_and_loaned_united_players_are_not_signings(world, scores):
    one = [t for t in targets(world) if role_of(world, t.player) == "LB" and t.club != CLUB][:1]
    rules, p = Rules(top_clubs=True), one[0].player
    assert picks(world, scores, rules, people=one) and not picks(world, scores, rules, people=one, loans={p})
    former = {**world[2], p: replace(world[2][p], clubs=world[2][p].clubs | {CLUB})}
    assert not picks(world, scores, rules, people=one, records=former)


def test_loans_are_matched_by_name_and_club():
    left = lambda name, news: SquadPlayer(1, 1, name, "GK", "Man United", "u", 0.0, news, None)
    people = [Target("9", "Altay Bayindir", 27, "Celta Vigo", "esp.1"), Target("8", "Rasmus Højlund", 23, "Napoli", "ita.1"),
              Target("7", "Other Bayindir", 27, "Lens", "fra.1")]
    squad = [left("Bayindir", "Has joined Celta Vigo on loan until the end of the season"), left("Højlund", "Has joined Napoli on loan")]
    assert on_loan(squad, people) == {"9", "8"}


def test_too_few_candidates_gives_a_shorter_list(world, scores):
    one = [t for t in targets(world) if role_of(world, t.player) == "LB" and t.club != CLUB][:1]
    assert len(picks(world, scores, Rules(top_clubs=True), people=one)) == 1 and picks(world, scores, people=[]) == []


def test_confidence_is_never_high(world, scores):
    ours = {p for p, _ in world[0].squad[CLUB]}
    poor = {p: {"LB": 20.0, "W": 20.0}.get(role_of(world, p), 50.0) if p in ours else v for p, v in scores.items()}
    settled = {p: replace(r, minutes=2000.0, roles=Counter(r.roles)) for p, r in world[2].items()}
    assert {(p.role, p.confidence) for p in picks(world, poor, records=settled)} == {("LB", "low"), ("W", "medium")}
    assert {p.confidence for p in picks(world, poor, records={k: replace(r, minutes=1000.0) for k, r in settled.items()})} == {"low"}


def test_three_weakest_roles_count_even_when_none_is_behind(world, scores):
    """United at 60 everywhere but 55 at centre-back, with the rest of Europe's centre-backs split either side."""
    ours = {p for p, _ in world[0].squad[CLUB]}
    marks = {p: (55.0 if role_of(world, p) == "CB" else 60.0) if p in ours else 90.0 if p.startswith("esp") and role_of(world, p) == "CB" else 50.0
             for p in scores}
    found = picks(world, marks)
    assert [p.role for p in found] == ["CB", "CB"]


def test_role_without_a_regular_is_filled_with_someone_above_the_middle_club(world, scores):
    ours = {p for p, r in world[0].squad[CLUB] if r == "ST"}
    marks = {p: 80.0 if p.startswith("esp") and role_of(world, p) == "ST" else 60.0 if role_of(world, p) != "ST" and p in {q for q, _ in world[0].squad[CLUB]} else 50.0
             for p in scores if p not in ours}
    found = picks(world, marks)
    assert [p.role for p in found] == ["ST", "ST"] and all(p.score == 80 for p in found)
