"""Failed downloads must never leave missing or weaker player data behind, and a new season must open properly."""
from datetime import datetime, timedelta, timezone

import httpx
import pytest

from tests.test_web import browse
from tests.world import NOW
from united.jobs import run_due
from united.store import Store

KICKOFF = datetime(2026, 12, 30, 19, 30, tzinfo=timezone.utc)
DOWN = httpx.Response(503)


def finish_round(world):
    for f in world.fixtures[170:180]:
        f.update(team_h_score=2, team_a_score=0, finished_provisional=True)


def round_18(store):
    return [m for m in store.player_matches("2627") if m.kickoff == KICKOFF]


def test_gameweek_is_kept_open_until_its_matches_are_saved(store, client, world):
    finish_round(world)
    world.checked = 18
    world.broken["/api/fixtures"] = DOWN
    run_due(store, client, KICKOFF + timedelta(hours=60))
    assert round_18(store) == []  # the app does not know yet that these finished
    world.broken.clear()
    run_due(store, client, KICKOFF + timedelta(hours=62))
    assert len(round_18(store)) == 220


def test_waiting_for_player_numbers_does_not_reload_everything(store, client, world, monkeypatch):
    finish_round(world)
    world.broken = {"/live/": DOWN, "element-summary": DOWN}
    when = KICKOFF + timedelta(hours=2)
    run_due(store, client, when)
    loads, real = [], Store.player_matches
    monkeypatch.setattr(Store, "player_matches", lambda self, *a: loads.append(a) or real(self, *a))
    run_due(store, client, when + timedelta(seconds=15))
    assert () not in loads


def test_forecasts_wait_for_past_seasons(empty, collected, client, world):
    world.broken["vaastav"] = DOWN
    run_due(empty, client, NOW)
    assert empty.snapshots("forecast") == []
    world.broken.clear()
    run_due(empty, client, NOW + timedelta(minutes=6))
    mine, normal = ({s["fixture"]: s["players"] for s in x.snapshots("forecast")} for x in (empty, Store(collected)))
    assert len(mine) == 17 and mine == normal


def test_next_forecast_is_redone_when_past_seasons_arrive(empty, client, world):
    world.broken["vaastav"] = DOWN
    run_due(empty, client, NOW)
    before = empty.snapshots("next_forecast")[-1]["players"]
    world.broken.clear()
    run_due(empty, client, NOW + timedelta(minutes=6))
    assert empty.snapshots("next_forecast")[-1]["players"] != before


def test_forecast_is_not_frozen_without_past_seasons(empty, client, world):
    world.broken["vaastav"] = DOWN
    run_due(empty, client, KICKOFF - timedelta(hours=10))
    assert empty.snapshots("forecast") == []
    world.broken.clear()
    run_due(empty, client, KICKOFF - timedelta(hours=9))
    assert sum(not s["reconstructed"] for s in empty.snapshots("forecast")) == 1


def test_open_pages_use_past_seasons_once_they_arrive(empty, client, world):
    for f in world.fixtures[10:]:  # ratings lean on last season only while this one is young
        f.update(team_h_score=None, team_a_score=None, finished_provisional=False)
    world.checked = 1
    world.broken["vaastav"] = DOWN
    run_due(empty, client, NOW)
    pages = browse(empty)
    pages.get("/players")
    world.broken.clear()
    # Only the past seasons arrive, so nothing else can prompt the pages to update.
    from united.jobs import _forecast_players, _past_players
    _past_players(empty, client, NOW)
    _forecast_players(empty, NOW)
    assert pages.get("/players").text == browse(empty).get("/players").text


@pytest.fixture
def summer(empty, client, world):
    """The fixture list is out and nothing has been played."""
    for f in world.fixtures:
        f.update(team_h_score=None, team_a_score=None, finished_provisional=False)
    world.checked = 0
    world.broken["2627/E"] = httpx.Response(404)
    now = datetime(2026, 8, 20, 12, tzinfo=timezone.utc)
    run_due(empty, client, now)
    return browse(empty, now)


def test_players_page_opens_before_the_first_match(summer):
    page = summer.get("/players").text
    assert "Expected ratings" in page and "B.Fernandes" in page and "Yoro" in page
    assert "Collecting data" not in page and "Last match" not in page


def test_nobody_is_folded_away_before_the_first_match(summer):
    assert "yet to play for United" not in summer.get("/players").text


def test_missing_share_is_not_invented_early_in_a_season(summer):
    page = summer.get("/players").text
    assert "United could miss" not in page and "too early" in page
