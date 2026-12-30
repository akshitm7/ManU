import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
import pytest

from tests.world import NOW
from united import jobs
from united.jobs import run_due
from united.lineups import (
    parse_player_stats, parse_roster, parse_scoreboard, parse_summary, parse_teams, roles,
)
from united.sources import BadPayload

HERE = Path(__file__).parent / "fixtures"
OWN_GOAL, RED_CARD = ((HERE / f"espn_match_{n}.json").read_bytes() for n in ("own_goal", "red_card"))


def spell(match, name):
    found = [s for s in match.spells if s.name == name]
    assert len(found) == 1
    return found[0]


def changed(raw, change):
    data = json.loads(raw)
    change(data)
    return json.dumps(data).encode()


def starter(data):
    return next(p for p in data["rosters"][0]["roster"] if p["starter"])


def test_match_details():
    m = parse_summary(OWN_GOAL)
    assert (m.id, m.league, m.season, m.home, m.away) == ("643892", "esp.1", "2223", "Real Sociedad", "Valencia")
    assert len([s for s in m.spells if s.on == 0]) == 22


def test_substitute_takes_over_role_and_minutes():
    m = parse_summary(RED_CARD)
    off, on = spell(m, "Jacob Ramsey"), spell(m, "Philippe Coutinho")
    assert off.on == 0 and off.off == on.on == pytest.approx(4220 / 60, abs=0.01) and on.off == pytest.approx(90, abs=0.01)
    assert off.role == on.role and off.side == on.side == "home"


def test_red_card_ends_a_spell():
    assert spell(parse_summary(OWN_GOAL), "Aritz Elustondo").off == pytest.approx(985 / 60, abs=0.01)


def test_player_brought_on_then_sent_off():
    s = spell(parse_summary(RED_CARD), "Matthew Lowton")
    assert 84 < s.on < s.off <= 90.1


def test_own_goal_counts_for_the_other_side():
    assert [side for _, side in parse_summary(OWN_GOAL).goals] == ["home", "away"]  # Guillamon, of Valencia, scored it


def test_events_in_the_same_minute_keep_their_order():
    times = [t for t, _ in parse_summary(RED_CARD).goals]
    assert times == sorted(times)
    m = parse_summary(OWN_GOAL)
    subs = [s.on for s in m.spells if 44 < s.on < 46]
    assert len(subs) == len(set(subs)) == 3


def test_unused_substitutes_are_left_out():
    assert all(s.off > s.on for s in parse_summary(OWN_GOAL).spells)


def test_match_without_eleven_starters_is_skipped():
    assert parse_summary(changed(OWN_GOAL, lambda d: d["rosters"][0]["roster"].remove(starter(d)))) is None
    assert parse_summary(changed(OWN_GOAL, lambda d: d.update(rosters=[]))) is None


def test_goals_must_match_the_final_score():
    def awarded(d):
        d["header"]["competitions"][0]["competitors"][0]["score"] = "3"
    assert parse_summary(changed(OWN_GOAL, awarded)) is None


def test_unknown_position_is_rejected():
    def odd(d):
        starter(d)["position"]["abbreviation"] = "QB"
    with pytest.raises(BadPayload, match="QB"):
        parse_summary(changed(OWN_GOAL, odd))


def test_scoreboard_lists_only_completed_matches_with_their_season():
    event = lambda i, done, year: {"id": i, "season": {"year": year}, "date": "2026-03-01T15:00Z", "status": {"type": {"completed": done}}}
    raw = json.dumps({"events": [event("1", True, 2025), event("2", False, 2026), event("3", True, 2021)]}).encode()
    assert parse_scoreboard(raw) == [("1", 2025), ("3", 2021)]


@pytest.mark.parametrize("labels, expected", [
    ("G RB CD-R CD-L LB LM RM AM AM-L AM-R F", "GK RB CB CB LB CM CM AM W W ST"),  # 4-2-3-1
    ("G RB CD-R CD-L LB LM CM RM LF RF F", "GK RB CB CB LB CM CM CM W W ST"),  # 4-3-3
    ("G RB CD-R CD-L LB LM CM-L CM-R RM CF-L CF-R", "GK RB CB CB LB W CM CM W ST ST"),  # 4-4-2
    ("G CD CD-R CD-L LM CM-L CM-R RM CF-L CF-R F", "GK CB CB CB LB CM CM RB W W ST"),  # 3-4-2-1
    ("G CD CD-R CD-L SW LM CM-L CM-R RM CF-L CF-R", "GK CB CB CB CM LB CM CM RB ST ST"),  # 3-1-4-2
])
def test_role_depends_on_the_formation(labels, expected):
    assert roles(labels.split()) == expected.split()


def test_only_last_season_and_this_one_are_downloaded(empty, client, world, only_big_five):
    world.league_years = {"1003": 2024}
    run_due(empty, client, NOW)
    assert "1003" not in asked(world) and len(empty.league_matches()) == 11
    jobs._league_matches(empty, client, NOW, first=2022)
    assert len(empty.league_matches()) == 12


def test_roster():
    raw = json.dumps({"team": {"displayName": "Lens"}, "athletes": [
        {"id": "5", "displayName": "A. Player", "age": 24}, {"id": "6", "displayName": "No Age"}]}).encode()
    assert [(t.player, t.age, t.club, t.league) for t in parse_roster(raw, "fra.1")] == [("5", 24, "Lens", "fra.1"), ("6", None, "Lens", "fra.1")]


@pytest.mark.parametrize("parse", [parse_player_stats, parse_summary, parse_scoreboard, parse_teams, lambda raw: parse_roster(raw, "x")])
def test_maintenance_page_is_rejected(parse):
    with pytest.raises(BadPayload):
        parse(b"<!DOCTYPE html>We will come back soon")


# --- Downloading ---

@pytest.fixture
def only_big_five(monkeypatch):
    """Leave out the jobs that rebuild the season odds, which take seconds."""
    monkeypatch.setattr(jobs, "_JOBS", {k: jobs._JOBS[k] for k in ("fpl", "scores", "league_matches", "rosters", "player_stats")})


def asked(world):
    return [c.split("event=")[1] for c in world.calls if "summary?event" in c]


def test_matches_are_saved_and_read_back(store):
    held = store.league_matches()
    assert len(held) == 12 and held[0] == parse_summary(json.dumps(jobs_summary(held[0].id)).encode())


def jobs_summary(match_id):
    from tests.world import summary
    return summary(match_id)


def test_download_goes_in_portions_and_continues(empty, client, world, only_big_five, monkeypatch):
    monkeypatch.setattr(jobs, "MATCHES_A_RUN", 5)
    for i in range(3):
        run_due(empty, client, NOW + timedelta(seconds=20 * i))
    assert len(empty.league_matches()) == 12
    assert len(asked(world)) == len(set(asked(world))) == 12
    world.calls.clear()
    run_due(empty, client, NOW + timedelta(minutes=2))
    assert asked(world) == []


def test_connection_lost_midway_keeps_what_arrived(empty, client, world, only_big_five):
    world.broken["event=1007"] = httpx.Response(503)
    run_due(empty, client, NOW)
    assert len(empty.league_matches()) == 11 and empty.job("league_matches").error
    world.broken.clear()
    world.calls.clear()
    run_due(empty, client, NOW + timedelta(minutes=6))
    assert asked(world) == ["1007"] and empty.job("league_matches").error is None


def test_match_without_lineups_is_tried_three_times(empty, client, world, only_big_five):
    """ESPN can publish line-ups late, but some matches never get them."""
    world.broken["event=1007"] = httpx.Response(200, json={**jobs_summary("1007"), "rosters": []})
    for i in range(5):
        run_due(empty, client, NOW - timedelta(days=9) + timedelta(hours=7 * i))
    assert asked(world).count("1007") == 3 and len(empty.league_matches()) == 11


def test_late_lineups_are_picked_up(empty, client, world, only_big_five):
    world.broken["event=1007"] = httpx.Response(200, json={**jobs_summary("1007"), "rosters": []})
    run_due(empty, client, NOW)
    world.broken.clear()
    run_due(empty, client, NOW + timedelta(hours=7))
    assert len(empty.league_matches()) == 12


def test_download_waits_while_a_match_is_live(empty, client, world, only_big_five):
    run_due(empty, client, NOW)
    world.calls.clear()
    ran = run_due(empty, client, datetime(2026, 12, 30, 20, tzinfo=timezone.utc))
    assert "scores" in ran and not {"league_matches", "rosters"} & set(ran)


def test_current_clubs_are_saved(store):
    targets = store.targets()
    assert targets and {t.league for t in targets} == {"eng.1", "esp.1", "ger.1", "ita.1", "fra.1"}


def test_player_stats():
    stats = parse_player_stats((HERE / "espn_player_stats.json").read_bytes())
    assert (stats["minutes"], stats["totalTackles"], stats["recoveries"]) == (1260, 23, 51)


def test_stats_are_collected_for_regulars_only(empty, client, world, only_big_five, monkeypatch):
    monkeypatch.setattr(jobs, "REGULAR", 100)
    monkeypatch.setattr(jobs, "current_season", lambda store, now: "2223")
    run_due(empty, client, NOW)
    saved = empty.snapshots("player_stats")[-1]["players"]
    minutes = {}
    for m in empty.league_matches():
        for s in m.spells:
            minutes[s.player] = minutes.get(s.player, 0) + s.off - s.on
    assert set(saved) == {p for p, n in minutes.items() if n >= 100} and len(saved) < len(minutes)


def test_stats_wait_for_the_lineups(empty, client, world, only_big_five, monkeypatch):
    monkeypatch.setattr(jobs, "MATCHES_A_RUN", 5)
    run_due(empty, client, NOW)
    assert empty.job("player_stats").last_attempt is None and empty.job("player_stats").error is None
