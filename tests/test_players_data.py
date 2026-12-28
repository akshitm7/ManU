import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from tests.world import MAINTENANCE, NOW
from united import jobs
from united.domain import Fixture
from united.jobs import run_due
from united.players import parse_gameweek, parse_past_players, parse_player_history, parse_squad
from united.sources import BadPayload

DIR = Path(__file__).parent / "fixtures"
read = lambda name: (DIR / name).read_bytes()
SQUAD = read("fpl_squad.json")
HISTORY = json.loads(read("fpl_history.json"))["history"]
KICKOFF = datetime(2026, 12, 27, 16, 30, tzinfo=timezone.utc)
FIXTURES = {
    HISTORY[0]["fixture"]: Fixture(HISTORY[0]["fixture"], KICKOFF - timedelta(days=6), "Arsenal", "Man United", 3, 2, True),
    HISTORY[1]["fixture"]: Fixture(HISTORY[1]["fixture"], KICKOFF, "Man United", "Nott'm Forest", 2, 0, True),
}


@pytest.fixture(scope="module")
def squad():
    return {p.name: p for p in parse_squad(SQUAD)}


@pytest.fixture(scope="module")
def past():
    return parse_past_players(read("players_2526.csv"), read("players_raw_2526.csv"), "2526")


def test_past_season(past, squad):
    bruno = past[0]
    assert (bruno.team, bruno.position, bruno.season) == ("Man United", "MID", "2526")
    assert bruno.code == squad["B.Fernandes"].code and bruno.name == "B.Fernandes"
    assert bruno.opponent == past[1].team and past[1].opponent == "Man United"
    assert len(past) == 3  # the player who did not come on is dropped


def test_doubtful_injured_and_departed(squad):
    assert [squad[n].chance for n in ("Cunha", "Yoro", "Bayindir")] == [0.75, 0, 0]
    assert squad["Bayindir"].status == "u" and "Hamstring" in squad["Yoro"].news


def test_available_player_without_a_percentage_is_fully_available(squad):
    assert squad["Maguire"].chance == 1 and squad["Maguire"].team == "Man United"


def test_accents_survive(squad):
    assert "Šeško" in squad


def test_history_gives_one_row_per_match(squad):
    """Two matches in one gameweek arrive as two rows."""
    rows = parse_player_history(json.dumps({"history": HISTORY}).encode(), squad["B.Fernandes"], FIXTURES, "2627")
    assert [(m.opponent, m.home, m.minutes) for m in rows] == [("Arsenal", False, HISTORY[0]["minutes"]),
                                                              ("Nott'm Forest", True, 90)]
    assert rows[1].bps == 31 and rows[1].tackles == 2


def test_unfinished_match_is_not_recorded(squad):
    open_match = {k: Fixture(f.id, f.kickoff, f.home, f.away, None, None, False) for k, f in FIXTURES.items()}
    assert parse_player_history(json.dumps({"history": HISTORY}).encode(), squad["B.Fernandes"], open_match, "2627") == []
    assert parse_gameweek(read("fpl_gameweek.json"), list(squad.values()), open_match, "2627") == []


def test_gameweek(squad):
    rows = {m.name: m for m in parse_gameweek(read("fpl_gameweek.json"), list(squad.values()), FIXTURES, "2627")}
    assert set(rows) == {"B.Fernandes", "Lammens"} and rows["Lammens"].saves == 3
    assert rows["B.Fernandes"].xa == 0.27 and rows["B.Fernandes"].opponent == "Nott'm Forest"


def test_gameweek_skips_players_with_two_matches(squad):
    """Their numbers are added together there, so they cannot be split."""
    raw = json.loads(read("fpl_gameweek.json"))
    for e in raw["elements"]:
        e["explain"] = e["explain"] * 2
    assert parse_gameweek(json.dumps(raw).encode(), list(squad.values()), FIXTURES, "2627") == []


@pytest.mark.parametrize("raw", [b"<!DOCTYPE html><title>Back soon</title>", b"", b"{}", b"[]", b"404: Not Found"])
def test_wrong_content_is_rejected(raw, squad):
    for parse in (parse_squad, lambda r: parse_past_players(r, read("players_raw_2526.csv"), "2526"),
                  lambda r: parse_past_players(read("players_2526.csv"), r, "2526"),
                  lambda r: parse_player_history(r, squad["B.Fernandes"], FIXTURES, "2627"),
                  lambda r: parse_gameweek(r, list(squad.values()), FIXTURES, "2627")):
        with pytest.raises(BadPayload):
            parse(raw)


def test_revised_points_replace_old_ones(empty, past):
    from dataclasses import replace
    empty.save_player_matches(past)
    empty.save_player_matches([replace(past[0], bps=99)])
    rows = empty.player_matches()
    assert len(rows) == 3 and [m.bps for m in rows if m.code == past[0].code] == [99]
    assert empty.player_matches(season="2425") == [] and len(empty.player_matches(team="Man United")) == 1


def test_first_run_loads_players(store):
    assert {m.season for m in store.player_matches()} == {"2223", "2324", "2425", "2526", "2627"}
    ours = store.player_matches(season="2627", team="Man United")
    assert len({m.kickoff for m in ours}) == 17
    assert {p.name for p in store.squad("Man United")} >= {"B.Fernandes", "Šeško"}
    assert len({p.team for p in store.squad()}) == 20


def test_past_seasons_and_checked_gameweeks_are_downloaded_once(store, client, world):
    world.calls.clear()
    run_due(store, client, NOW + timedelta(hours=2))
    assert not [c for c in world.calls if "vaastav" in c or "/live/" in c or "element-summary" in c]


def test_new_match_gets_player_rows(store, client, world):
    n = next(i for i, f in enumerate(world.fixtures) if not f["finished_provisional"] and 16 in (f["team_h"], f["team_a"]))
    world.fixtures[n].update(team_h_score=2, team_a_score=0, finished_provisional=True)
    run_due(store, client, datetime(2026, 12, 30, 21, 30, tzinfo=timezone.utc))
    assert len({m.kickoff for m in store.player_matches(season="2627", team="Man United")}) == 18


def test_player_source_failure_leaves_the_odds_alone(empty, client, world):
    world.broken["vaastav"] = MAINTENANCE
    world.broken["/live/"] = MAINTENANCE
    run_due(empty, client, NOW)
    assert empty.job("past_players").error and empty.job("players").error and empty.snapshots("odds")


def test_mid_season_move_keeps_both_matches(empty, past):
    """Guéhi went to Chelsea with Palace, then again with City."""
    from dataclasses import replace
    empty.save_player_matches([past[0], replace(past[0], team="Man City", kickoff=past[0].kickoff + timedelta(days=200))])
    assert [m.team for m in empty.player_matches()] == ["Man United", "Man City"]


def test_players_load_at_once_when_the_squad_is_not_stored_yet(store, client):
    """An install from before player data existed has fixtures but no squad."""
    store.save_squad([])
    store.replace_snapshot("gameweeks", NOW, {"season": "2627", "checked": []})
    jobs._players(store, client, NOW)
    assert store.squad() and len(store.snapshots("gameweeks")[-1]["checked"]) == 17
