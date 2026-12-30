from dataclasses import replace
from datetime import timedelta

import pytest

from tests.big5 import Big5
from united.lineups import Target
from united.players import SquadPlayer
from united.signings import CLUB, Impact, Rules, find_records, on_loan, shortlist, top_clubs, weak_roles
from united.strength import ModelConfig, fit
from united.value import Value

SEASON = "2425"


@pytest.fixture(scope="module")
def world():
    """United are eng.1-0, with a poor left-back. Everyone is worth exactly zero otherwise."""
    w = Big5(seed=1)
    w.clubs["eng.1"][0] = CLUB
    w.squad[CLUB] = w.squad.pop("eng.1-0")
    return w, w.play(SEASON, rounds=2)


@pytest.fixture
def values(world):
    v = {p: Value(0.0, 0.0, 0.03, 0.03, 2000.0) for p in world[0].attack}
    for p, role in world[0].squad[CLUB]:
        if role == "LB":
            v[p] = replace(v[p], defence=-0.10)
    return v


def targets(world, age=24):
    return [Target(p, f"Player {p}", age, c, c[:5] if c != CLUB else "eng.1") for c, s in world[0].squad.items() for p, _ in s]


class Even:
    """A simple stand-in: each 0.01 of attack or defence is worth half a point."""
    def points(self, attack, defence):
        return 50 * (attack + defence)

    def survival(self, attack, defence):
        return 0.8 + attack + defence


def picks(world, values, rules=Rules(), people=None, loans=()):
    records = find_records(world[1], SEASON)
    return shortlist(weak_roles(world[1], values, SEASON), records, values, people or targets(world), Even(),
                     top_clubs(world[1], SEASON), rules, loans)


def by_role(world, role, skip=CLUB):
    return [p for c, s in world[0].squad.items() if c != skip for p, r in s if r == role]


def test_weakest_role_is_found(world, values):
    weak = weak_roles(world[1], values, SEASON)
    assert weak[0].role == "LB" and weak[0].gap < -0.05 and len(weak) == 7
    assert all(abs(w.gap) < 1e-9 for w in weak[1:])


def test_records_add_up_minutes_and_find_the_role(world):
    records = find_records(world[1], SEASON)
    p = world[0].squad["eng.1-1"][0][0]
    held = [s for m in world[1] for s in m.spells if s.player == p]
    assert records[p].minutes == pytest.approx(sum(s.off - s.on for s in held)) and records[p].role == "GK"
    assert records[p].club == "eng.1-1"


def test_player_who_changed_league_is_one_person(world):
    w = Big5(seed=4)
    first = w.play("2324", rounds=1)
    p = "esp.1-2-10"
    w.move(p, "eng.1-3")
    r = find_records(first + w.play("2425", start=first[-1].kickoff + timedelta(days=30), rounds=1), "2425")[p]
    assert r.club == "eng.1-3" and r.minutes > r.minutes_this_season > 0


def test_identical_player_adds_nothing(world, values):
    """Everyone available is as good as the average, but United's left-backs are worse."""
    found = picks(world, values)
    assert found and {f.role for f in found} == {"LB"}
    assert found[0].points == pytest.approx(50 * 0.8 * 0.10)


def test_no_more_than_two_per_role_and_five_in_all(world, values):
    better = {p: replace(v, attack=v.attack + 0.05) if not any(p == q for q, _ in world[0].squad[CLUB]) else v for p, v in values.items()}
    found = picks(world, better)
    assert len(found) == 5 and max([f.role for f in found].count(r) for r in {f.role for f in found}) == 2
    assert [f.points for f in found] == sorted((f.points for f in found), reverse=True)


def test_filters(world, values):
    best = by_role(world, "LB")
    one = lambda **change: [replace(t, **change) for t in targets(world) if t.player in best]
    assert picks(world, values, people=one(age=28)) and not picks(world, values, people=one(age=29))
    assert not picks(world, values, people=one(age=None)) and not picks(world, values, people=one(club=CLUB))
    assert not picks(world, values, rules=Rules(minutes=10 ** 6)) and not picks(world, values, rules=Rules(this_season=10 ** 6))


def test_top_club_players_appear_when_included(world, values):
    top = top_clubs(world[1], SEASON)
    assert len(top) == 8  # four in each league
    values = {p: replace(v, defence=0.2) if any(p == q for c in top - {CLUB} for q, _ in world[0].squad[c]) and v.defence == 0 else v
              for p, v in values.items()}
    clubs = lambda rules: {f.club for f in picks(world, values, rules)}
    assert not clubs(Rules()) & top and clubs(Rules(top_clubs=True)) <= top


def test_former_and_loaned_united_players_are_not_signings(world, values):
    p = by_role(world, "LB")[0]
    club = next(c for c, s in world[0].squad.items() if p in [q for q, _ in s])
    one = [t for t in targets(world) if t.player == p]
    rules = Rules(top_clubs=True)
    assert picks(world, values, rules, people=one)
    assert not picks(world, values, rules, people=one, loans={p})
    old = replace(world[1][0], id="x", spells=world[1][0].spells + (replace(world[1][0].spells[0], player=p),), home=CLUB)
    first = replace(old, kickoff=old.kickoff - timedelta(days=1))
    assert not shortlist(weak_roles(world[1], values, SEASON), find_records([first] + world[1], SEASON), values, one, Even(), set(), rules, ())
    assert club != CLUB


def test_loans_are_matched_by_name():
    left = lambda name, news: SquadPlayer(1, 1, name, "GK", "Man United", "u", 0.0, news, None)
    people = [Target("9", "Altay Bayindir", 27, "Celta Vigo", "esp.1"), Target("8", "Rasmus Højlund", 23, "Napoli", "ita.1"),
              Target("7", "Other Bayindir", 27, "Lens", "fra.1")]
    squad = [left("Bayindir", "Has joined Celta Vigo on loan until the end of the season"), left("Højlund", "Has joined Napoli on loan")]
    assert on_loan(squad, people) == {"9", "8"}


def test_too_few_candidates_gives_a_shorter_list(world, values):
    one = [t for t in targets(world) if t.player in by_role(world, "LB")][:3]
    assert 0 < len(picks(world, values, Rules(top_clubs=True), people=one)) <= 2


def test_range_and_confidence_follow_the_error(world, values):
    sure = picks(world, values)[0]
    vague = picks(world, {p: replace(v, attack_error=0.1, defence_error=0.1) for p, v in values.items()})[0]
    assert vague.high - vague.low > 2 * (sure.high - sure.low) and sure.low < sure.points < sure.high


# --- Against the real season model ---

@pytest.fixture(scope="module")
def impact(schedule, league):
    s = fit(league[1], schedule[-1].kickoff, ModelConfig(400, 2.0))
    return Impact(s, schedule, {}, "T", sims=4000)  # T is the weakest club


def test_no_change_adds_exactly_nothing(impact):
    assert impact.points(0, 0) == 0


def test_better_player_adds_points_and_survival(impact):
    assert 0 < impact.points(0.05, 0) < impact.points(0.05, 0.05) < 15
    assert impact.survival(0.3, 0.3) > impact.survival(0, 0)
