import json
import sqlite3
from datetime import datetime, timedelta, timezone

import pytest

from tests.test_web import browse
from tests.world import NOW
from united.jobs import next_fixture, run_due

KICKOFF = datetime(2026, 12, 30, 19, 30, tzinfo=timezone.utc)


@pytest.fixture
def client_(store):
    return browse(store)


def code(store, name):
    return next(p.code for p in store.squad("Man United") if p.name == name)


def test_players_page_lists_forecasts_and_absences(client_):
    page = client_.get("/players").text
    forecasts, out = page.split("Out or doubtful")
    assert "B.Fernandes" in forecasts and "Šeško" in forecasts and "Yoro" not in forecasts
    assert "Yoro" in out and "Hamstring injury" in out and "20 December" in out
    assert "75%" in page and "this app's own ratings" in page


def test_departed_player_is_not_listed(client_):
    assert "Bayindir" not in client_.get("/players").text


def test_last_match_shows_expected_and_actual(client_, store):
    page = client_.get("/players").text
    assert "Expected" in page and "Actual" in page and "Reconstructed" in page


def test_absences_are_said_not_to_move_the_odds(client_):
    assert "do not change the odds" in client_.get("/players").text


def test_player_page(client_, store):
    page = client_.get(f"/players/{code(store, 'B.Fernandes')}").text
    assert "B.Fernandes" in page and page.count("<tr") >= 17 and "Season average" in page


def test_unknown_player_is_404(client_):
    assert client_.get("/players/1").status_code == 404 and client_.get("/players/x").status_code == 422


def test_player_without_matches_has_a_page(client_, store):
    assert "No matches rated yet" in client_.get(f"/players/{code(store, 'Bayindir')}").text


def test_home_names_the_missing(client_):
    page = client_.get("/").text
    assert "Missing or doubtful" in page and "Yoro" in page


def test_accuracy_page_covers_ratings(client_):
    assert "Expected ratings" in client_.get("/accuracy").text


@pytest.mark.parametrize("path", ["/players", "/players/5"])
def test_first_run(empty, path):
    assert browse(empty).get(path).status_code in (200, 404)


def test_every_past_match_gets_one_reconstructed_forecast(store, client):
    saved = store.snapshots("forecast")
    assert len(saved) == 17 and all(f["reconstructed"] for f in saved)
    run_due(store, client, NOW + timedelta(hours=2))
    assert len(store.snapshots("forecast")) == 17


def test_forecast_is_frozen_before_kickoff_and_kept(store, client):
    run_due(store, client, NOW + timedelta(hours=12))
    f = next_fixture(store.fixtures("2627"))
    frozen = [s for s in store.snapshots("forecast") if s["fixture"] == f.id]
    assert len(frozen) == 1 and not frozen[0]["reconstructed"]
    run_due(store, client, NOW + timedelta(hours=30))
    assert [s for s in store.snapshots("forecast") if s["fixture"] == f.id] == frozen


def finish_next(world):
    n = next(i for i, f in enumerate(world.fixtures) if not f["finished_provisional"] and 16 in (f["team_h"], f["team_a"]))
    world.fixtures[n].update(team_h_score=2, team_a_score=0, finished_provisional=True)
    return world.fixtures[n]["id"]


def test_missed_forecast_is_reconstructed_not_passed_off_as_live(store, client, world):
    fixture = finish_next(world)
    run_due(store, client, KICKOFF + timedelta(hours=2))
    saved = [s for s in store.snapshots("forecast") if s["fixture"] == fixture]
    assert len(saved) == 1 and saved[0]["reconstructed"]


def test_no_forecast_is_stated(store, client, world):
    run_due(store, client, NOW + timedelta(hours=12))
    fixture, bruno = finish_next(world), code(store, "B.Fernandes")
    with sqlite3.connect(store.path) as db:
        for i, payload in db.execute("SELECT id, payload FROM snapshots WHERE kind = 'forecast'").fetchall():
            data = json.loads(payload)
            if data["fixture"] == fixture:
                del data["players"][str(bruno)]
                db.execute("UPDATE snapshots SET payload = ? WHERE id = ?", (json.dumps(data), i))
    db.close()
    run_due(store, client, KICKOFF + timedelta(hours=2))
    assert "No forecast recorded" in browse(store, KICKOFF + timedelta(hours=2)).get(f"/players/{bruno}").text


def test_players_yet_to_feature_are_folded_away(store):
    """A new arrival is still listed, but not among those who have played."""
    from dataclasses import replace
    squad = store.squad()
    new = replace(next(p for p in squad if p.name == "Šeško"), code=77, fpl_id=77, name="Newcomer")
    store.save_squad(squad + [new])
    from united.jobs import _forecast_players
    _forecast_players(store, NOW)
    main, folded = browse(store).get("/players").text.split("<details", 1)
    assert "Newcomer" in folded and "Newcomer" not in main and "B.Fernandes" in main


def test_match_without_reasons_says_so(client_, store):
    page = client_.get(f"/players/{code(store, 'B.Fernandes')}").text
    assert "Nothing unusual" in page


@pytest.mark.parametrize("path", ["/", "/odds", "/players", "/players/{code}", "/accuracy"])
def test_every_page_carries_the_current_version(client_, store, path):
    """A page whose version differs from /api/state reloads itself, so a missing one reloads for ever."""
    page = client_.get(path.format(code=code(store, "B.Fernandes"))).text
    assert f'data-snapshot="{client_.get("/api/state").json()["snapshot"]}"' in page
