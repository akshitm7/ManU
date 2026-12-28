from datetime import timedelta

import pytest
from fastapi.testclient import TestClient

from tests.world import NOW
from united.evaluate import live_predictions
from united.jobs import next_fixture
from united.season import table
from united.store import Store
from united.web import create_app, percent, whole_percentages


def browse(store, now=NOW):
    return TestClient(create_app(store, lambda: now), base_url="http://127.0.0.1")


@pytest.fixture
def client(store):
    return browse(store)


def finish_season(store):
    from dataclasses import replace
    store.save_fixtures("2627", [f if f.finished else replace(f, home_goals=1, away_goals=1, finished=True)
                                 for f in store.fixtures("2627")])


def test_home_shows_match_odds_and_age(client, store):
    f = next_fixture(store.fixtures("2627"))
    page = client.get("/").text
    assert (f.away if f.home == "Man United" else f.home) in page
    assert "Survival" in page and "Updated" in page and "19:30 in the UK" in page


@pytest.mark.parametrize("path", ["/", "/odds", "/accuracy"])
def test_first_run_says_it_is_loading(empty, path):
    r = browse(empty).get(path)
    assert r.status_code == 200 and ("Collecting data" in r.text or path == "/accuracy")


def test_failed_source_is_visible(store):
    store.record_job("fpl", NOW, "could not connect")
    page = browse(store).get("/").text
    assert "Fixtures and results update failed" in page and "could not connect" in page


def test_old_data_is_called_old(store):
    page = browse(store, NOW + timedelta(hours=30)).get("/").text
    assert "1 day ago" in page and "out of date" in page


@pytest.mark.parametrize("p,certain,text", [
    (0.0, False, "<1%"), (0.004, False, "<1%"), (0.0149, False, "1%"), (0.5, False, "50%"),
    (0.995, False, ">99%"), (1.0, False, ">99%"), (1.0, True, "100%"), (0.0, True, "0%")])
def test_no_certainty_from_rounding(p, certain, text):
    assert percent(p, certain) == text


def test_odds_page_escapes_and_lists_everyone(client):
    page = client.get("/odds").text
    assert "&lt;1%" in page and page.count("<tr") >= 20 and "Reconstructed" in page


def test_what_if_changes_the_odds(client, store):
    f = next_fixture(store.fixtures("2627"))
    win, lose = ("H", "A") if f.home == "Man United" else ("A", "H")
    good, bad = (client.post("/api/what-if", json={str(f.id): o}).json() for o in (win, lose))
    assert good["points"] > bad["points"]
    assert set(good["chances"]) == {"title", "top4", "top_half", "survival"}


@pytest.mark.parametrize("body", [{"1": "H"}, {"9999": "H"}, {"x": "H"}, {"200": "Z"}, []])
def test_what_if_rejects_nonsense(client, body):
    """Fixture 1 is already finished."""
    assert client.post("/api/what-if", json=body).status_code == 422


def test_season_over(store):
    finish_season(store)
    from united.jobs import rebuild
    rebuild(store, NOW + timedelta(days=150))
    c = browse(store, NOW + timedelta(days=150))
    assert "Season finished" in c.get("/").text
    assert c.get("/odds").status_code == 200


def live(store, state, clock, at=NOW):
    f = next_fixture(store.fixtures("2627"))
    store.replace_snapshot("scores", at, {"matches": [dict(
        home=f.home, away=f.away, home_goals=2, away_goals=1, state=state, clock=clock)]})


def test_live_score(store):
    live(store, "in", "63'")
    c = browse(store)
    assert "2–1" in c.get("/").text and "63" in c.get("/").text
    assert c.get("/api/state").json()["live"]["clock"] == "63'"


def test_stale_live_score_is_hidden(store):
    live(store, "in", "63'", NOW - timedelta(minutes=20))
    assert browse(store).get("/api/state").json()["live"] is None


def test_scheduled_match_is_not_live(store):
    live(store, "pre", "0'")
    assert browse(store).get("/api/state").json()["live"] is None


def test_other_hosts_are_refused(client):
    assert client.get("/", headers={"host": "evil.example"}).status_code == 400


def test_live_predictions_are_scored_after_the_match(store):
    done = [f for f in store.fixtures("2627") if f.finished][0]
    assert live_predictions(store) == []
    store.add_snapshot("prediction", done.kickoff - timedelta(hours=3), {
        "season": "2627", "fixture": done.id, "home": done.home, "away": done.away, "probs": [0.5, 0.3, 0.2]})
    preds = live_predictions(store)
    assert len(preds) == 1 and preds[0].probs == (0.5, 0.3, 0.2) and preds[0].bookmaker
    assert "1 match" in browse(store).get("/accuracy").text


@pytest.mark.parametrize("probs,shown", [
    ((0.516, 0.258, 0.226), [52, 26, 22]), ((1 / 3, 1 / 3, 1 / 3), [34, 33, 33]), ((0.98, 0.015, 0.005), [98, 1, 1])])
def test_match_chances_add_up_to_100(probs, shown):
    assert whole_percentages(probs) == shown and sum(shown) == 100


def test_finished_score_is_not_shown_under_the_next_opponent(store):
    """Once the result is in, the page moves on, but ESPN still lists the old match."""
    from dataclasses import replace
    live(store, "post", "90'")
    f = next_fixture(store.fixtures("2627"))
    store.save_fixtures("2627", [replace(x, home_goals=2, away_goals=1, finished=True) if x.id == f.id else x
                                 for x in store.fixtures("2627")])
    c = browse(store)
    assert c.get("/api/state").json()["live"] is None
    assert "Full time" not in c.get("/").text and "from before kick-off" not in c.get("/").text


def test_postponed_match_shows_no_score(store):
    live(store, "off", "Postponed")
    page = browse(store).get("/").text
    assert '<p class="score"><b>Postponed</b></p>' in page and "Full time" not in page
