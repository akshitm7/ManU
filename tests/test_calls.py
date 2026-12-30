from dataclasses import replace
from datetime import datetime, timedelta, timezone

import numpy as np
import pytest

from tests.test_web import browse, finish_season
from tests.world import NOW
from united.calls import Closed, best_call, points, save_call, standings
from united.jobs import next_fixture, run_due
from united.strength import score_grid

KICKOFF = datetime(2026, 12, 30, 19, 30, tzinfo=timezone.utc)


def upcoming(store):
    return next_fixture(store.fixtures("2627"))


def finish(store, fixture, home, away):
    store.save_fixtures("2627", [replace(f, home_goals=home, away_goals=away, finished=True) if f.id == fixture else f
                                 for f in store.fixtures("2627")])


@pytest.mark.parametrize("call, expected", [((2, 1), 3), ((1, 0), 1), ((1, 1), 0), ((0, 2), 0)])
def test_exact_score_3_right_result_1_otherwise_0(call, expected):
    assert points(call, (2, 1)) == expected


def test_right_draw_with_the_wrong_score_is_1():
    assert points((0, 0), (2, 2)) == 1


def test_model_calls_the_score_worth_most_on_average():
    grid = score_grid(1.7, 1.0, -0.05)
    h, a = best_call(grid)
    worth = lambda x, y: sum(p * points((x, y), (i, j)) for (i, j), p in np.ndenumerate(grid))
    assert worth(h, a) == pytest.approx(max(worth(x, y) for x in range(5) for y in range(5))) and h > a


def test_call_can_change_until_kick_off_then_is_refused(store):
    f = upcoming(store)
    save_call(store, "2627", f.id, (2, 0), (1, 0), None, KICKOFF - timedelta(hours=5))
    save_call(store, "2627", f.id, (3, 1), (1, 1), None, KICKOFF - timedelta(seconds=1))
    call, = store.calls("2627")
    assert (call.goals, call.model) == ((3, 1), (1, 1))
    with pytest.raises(Closed):
        save_call(store, "2627", f.id, (0, 0), (1, 1), None, KICKOFF)
    assert store.calls("2627")[0].goals == (3, 1)


def test_postponed_match_stays_open(store):
    f = upcoming(store)
    for later in (None, KICKOFF + timedelta(days=40)):
        store.save_fixtures("2627", [replace(x, kickoff=later) if x.id == f.id else x for x in store.fixtures("2627")])
        save_call(store, "2627", f.id, (1, 1), (1, 1), None, KICKOFF + timedelta(hours=1))


def test_only_united_matches_that_exist(store):
    other = next(f for f in store.fixtures("2627") if not f.finished and "Man United" not in (f.home, f.away))
    for fixture in (other.id, 99999):
        with pytest.raises(Closed):
            save_call(store, "2627", fixture, (1, 1), (1, 1), None, NOW)


def test_calls_survive_a_refresh(store, client):
    f = upcoming(store)
    save_call(store, "2627", f.id, (2, 0), (1, 0), None, NOW)
    run_due(store, client, NOW + timedelta(hours=1))
    assert store.calls("2627")[0].goals == (2, 0)


def test_standings(store):
    f = upcoming(store)
    save_call(store, "2627", f.id, (2, 0), (1, 0), None, NOW)
    s = standings(store, "2627")
    assert (s["you"], s["model"], s["played"]) == (0, 0, 0) and s["rows"][0]["score"] is None
    finish(store, f.id, 2, 0)
    s = standings(store, "2627")
    assert (s["you"], s["model"], s["played"]) == (3, 1, 1)


def post(store, now=NOW, headers=None, **change):
    body = {"fixture": upcoming(store).id, "home": 2, "away": 1} | change
    return browse(store, now).post("/api/call", json=body, headers=headers)


def test_call_is_saved_from_the_page(store):
    assert post(store).status_code == 200
    call, = store.calls("2627")
    assert call.goals == (2, 1) and all(0 <= g <= 10 for g in call.model)
    assert 'value="2"' in browse(store).get("/calls").text


def test_model_call_is_only_shown_after_yours(store):
    assert "The model says" not in browse(store).get("/calls").text
    post(store)
    assert "The model says" in browse(store).get("/calls").text


def test_late_call_is_refused_with_a_reason(store):
    r = post(store, now=KICKOFF)
    assert r.status_code == 409 and "kick-off" in r.json()["detail"]


def test_other_sites_cannot_save_a_call(store):
    assert post(store, headers={"Origin": "https://evil.example"}).status_code == 403 and store.calls("2627") == []
    assert post(store, headers={"Origin": "http://127.0.0.1"}).status_code == 200


@pytest.mark.parametrize("change", [{"home": -1}, {"away": 11}, {"home": "x"}, {"home": 1.5}])
def test_impossible_scores_are_refused(store, change):
    assert post(store, **change).status_code == 422


def test_page_without_calls_or_matches(store, empty):
    assert "No calls yet" in browse(store).get("/calls").text
    assert browse(empty).get("/calls").status_code == 200
    finish_season(store)
    assert "Season finished" in browse(store).get("/calls").text


def test_past_calls_are_listed_with_the_result(store):
    f = upcoming(store)
    save_call(store, "2627", f.id, (2, 0), (1, 0), None, NOW)
    finish(store, f.id, 1, 1)
    page = browse(store).get("/calls").text
    assert "2–0" in page and "1–0" in page and "1–1" in page
