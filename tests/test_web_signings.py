import json
import re
from datetime import timedelta

import pytest

from tests.big5 import Big5
from tests.test_web import browse
from tests.world import NOW
from united.jobs import run_due, update_signings
from united.lineups import Target
from united.signings import CLUB


def fill(store):
    """Two leagues this season. United's left-backs are the poorest and the Spanish left-backs the best."""
    w = Big5(seed=1)
    w.clubs["eng.1"][0] = CLUB
    w.squad[CLUB] = w.squad.pop("eng.1-0")
    store.save_league_matches(w.play("2627", rounds=1))
    people, numbers = [], {}
    for n, (club, squad) in enumerate(w.squad.items()):
        for i, (p, role) in enumerate(squad):
            level = 0.2 if club == CLUB and role == "LB" else 3.0 if club.startswith("esp") and role == "LB" else 1 + 0.01 * n
            people.append(Target(p, f"Player {p}", 24, club, "eng.1" if club == CLUB else club[:5]))
            numbers[p] = dict(minutes=900.0, **{k: 10 * level for k in (
                "totalGoals", "goalAssists", "shotsOnTarget", "shotAssists", "touchesInOppBox", "progressiveCarries", "recoveries")},
                duels=100.0, duelsWon=20 * level, totalPasses=1000.0, accuratePasses=250 * level, saves=20 * level, goalsConceded=20.0)
    store.save_targets(people)
    store.replace_snapshot("player_stats", NOW, {"season": "2627", "players": numbers})
    year = "2025"
    store.replace_snapshot("league_progress", NOW, {"listed": {f"eng.1/{year}": []}, "tries": {}})


@pytest.fixture
def ready(store, monkeypatch):
    from united import signings
    monkeypatch.setattr(signings, "RULES", {"realistic": signings.Rules(minutes=100, this_season=100),
                                            "everyone": signings.Rules(minutes=100, this_season=100, top_clubs=True)})
    fill(store)
    update_signings(store, NOW)
    return store


def test_page_names_the_weakest_role_and_lists_players(ready):
    page = browse(ready).get("/signings").text
    assert "Left-back" in page and page.count('class="pick"') == 2
    assert re.search(r"Player esp\.1-\d", page) and "La Liga" in page


def test_each_player_has_evidence_and_confidence(ready):
    page = browse(ready).get("/signings").text
    assert "Loose balls won" in page and "of left-backs" in page and "Low confidence" in page
    assert "has not played in the Premier League" in page


def test_unknowns_are_stated(ready):
    page = browse(ready).get("/signings").text
    for word in ("fee", "wages", "injur", "did not predict results"):
        assert word in page


def test_no_points_are_promised(ready):
    assert "points added" not in browse(ready).get("/signings").text.lower()


def test_switch_includes_top_clubs(ready):
    client = browse(ready)
    one, two = client.get("/signings").text, client.get("/signings?top=1").text
    assert one != two and 'href="/signings"' in two and 'href="/signings?top=1"' in one


def test_first_download_shows_progress(store):
    store.replace_snapshot("league_progress", NOW, {"listed": {"eng.1/2025": [[str(i), 2025] for i in range(1000, 1040)]}, "tries": {}})
    page = browse(store).get("/signings").text
    held = len([i for i in store.held_match_ids() if 1000 <= int(i) < 1040])
    assert f"{held} of 40" in page and 'class="pick"' not in page


def test_no_database_at_all(empty):
    assert browse(empty).get("/signings").status_code == 200


def test_page_carries_the_current_version(ready):
    client = browse(ready)
    assert f'data-snapshot="{client.get("/api/state").json()["snapshot"]}"' in client.get("/signings").text


def test_home_has_the_weakest_role(ready):
    assert "/signings" in browse(ready).get("/").text and "left-back" in browse(ready).get("/").text


def test_nothing_is_recalculated_until_something_changes(ready):
    first = ready.snapshots("signings")[-1]["made_at"]
    update_signings(ready, NOW + timedelta(hours=1))
    assert ready.snapshots("signings")[-1]["made_at"] == first
    ready.save_targets([t for t in ready.targets() if not t.player.startswith("esp")])
    ready.record_job("rosters", NOW + timedelta(hours=2), None)
    update_signings(ready, NOW + timedelta(hours=2))
    assert ready.snapshots("signings")[-1]["made_at"] != first


def test_new_player_numbers_are_noticed(ready):
    """A replaced snapshot can be given the id of the one it replaced, so the id alone does not show a change."""
    stats = ready.snapshots("player_stats")[-1]
    ready.replace_snapshot("signings", NOW, {k: v for k, v in ready.snapshots("signings")[-1].items() if k not in ("id", "made_at")})
    ready.replace_snapshot("player_stats", NOW + timedelta(days=7), {"season": stats["season"], "players": stats["players"]})
    update_signings(ready, NOW + timedelta(days=7))
    assert ready.snapshots("signings")[-1]["made_at"].startswith((NOW + timedelta(days=7)).date().isoformat())


def test_signings_wait_for_player_numbers(store):
    update_signings(store, NOW)
    assert store.snapshots("signings") == [] or not store.snapshots("signings")[-1]["lists"]["realistic"]


def test_refresh_makes_the_page_ready(store, client):
    run_due(store, client, NOW + timedelta(seconds=30))
    assert browse(store).get("/signings").status_code == 200


def test_too_few_results_is_said(ready):
    data = {k: v for k, v in ready.snapshots("signings")[-1].items() if k not in ("id", "made_at")}
    data["lists"] = {"realistic": [], "everyone": []}
    ready.replace_snapshot("signings", NOW, json.loads(json.dumps(data)))
    assert "No player" in browse(ready).get("/signings").text


def test_accuracy_page_reports_the_failed_test(ready):
    page = browse(ready).get("/accuracy").text
    assert "Player value" in page and "worse" in page and "not used" in page


def test_waiting_page_refreshes_itself(empty):
    assert 'http-equiv="refresh"' in browse(empty).get("/signings").text


def test_finished_page_does_not_refresh_itself(ready):
    assert 'http-equiv="refresh"' not in browse(ready).get("/signings").text


def test_position_without_a_regular_is_explained(ready):
    data = {k: v for k, v in ready.snapshots("signings")[-1].items() if k not in ("id", "made_at")}
    role = next(r for r in data["roles"] if r["role"] == "LB")
    role.update(score=None, gap=0.0)
    ready.replace_snapshot("signings", NOW, data)
    page = browse(ready).get("/signings").text
    assert "United have no regular left-back" in page and page.count('class="pick"') == 2


def next_season(store, monkeypatch, players=0):
    """The new fixture list is out, and this many players have been regulars."""
    from united import jobs
    monkeypatch.setattr(jobs, "current_season", lambda store, now: "2728")
    monkeypatch.setattr("united.web_signings.current_season", lambda store, now: "2728")
    if players:
        held = store.snapshots("player_stats")[-1]["players"]
        store.replace_snapshot("player_stats", NOW, {"season": "2728", "players": dict(list(held.items())[:players])})


@pytest.mark.parametrize("players", [0, 40])
def test_last_seasons_list_stays_until_enough_is_known(ready, monkeypatch, players):
    before = ready.snapshots("signings")[-1]
    next_season(ready, monkeypatch, players)
    update_signings(ready, NOW + timedelta(days=230))
    assert ready.snapshots("signings")[-1] == before
    page = browse(ready).get("/signings").text
    assert "Based on 2026/27" in page and page.count('class="pick"') == 2


def test_current_list_does_not_mention_an_old_season(ready):
    assert "Based on" not in browse(ready).get("/signings").text


def test_waiting_for_numbers_is_not_called_a_download(store):
    page = browse(store).get("/signings").text  # every match is held, but nobody has enough minutes
    assert "first run" not in page and "enough minutes" in page


def test_failed_ranking_never_stops_the_other_work(ready, client, monkeypatch):
    from united import jobs
    monkeypatch.setattr(jobs, "report", lambda *a: 1 / 0)
    monkeypatch.setattr(jobs, "_JOBS", {"scores": jobs._JOBS["scores"]})
    ready.replace_snapshot("signings", NOW, {"signature": "old", "roles": [], "lists": {}})
    later = NOW + timedelta(hours=36)  # new matches are now within the 48 hours before kick-off
    before = len(ready.snapshots("prediction"))
    run_due(ready, client, later)
    assert len(ready.snapshots("prediction")) >= before and ready.job("scores").last_success


def test_no_weak_spot_still_names_a_position_without_a_regular(ready):
    data = {k: v for k, v in ready.snapshots("signings")[-1].items() if k not in ("id", "made_at")}
    for r in data["roles"]:
        r.update(gap=5.0)
    next(r for r in data["roles"] if r["role"] == "ST").update(score=None, gap=0.0)
    ready.replace_snapshot("signings", NOW, data)
    page = browse(ready).get("/signings").text
    assert "in every role" not in page and "no regular striker" in page.split("<main")[0].lower()
