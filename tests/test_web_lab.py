import json
import re
from datetime import date, timedelta

import pytest

from tests import labworld
from tests.test_calls import KICKOFF, upcoming
from tests.test_web import browse, finish_season
from tests.world import NOW
from united.domain import espn_name
from united.web import whole_percentages


@pytest.fixture
def lab(store):
    labworld.fill(store, rival=espn_name(rival(store)))
    return store


def rival(store):
    f = upcoming(store)
    return f.away if f.home == "Man United" else f.home


def data(store, now=NOW):
    page = browse(store, now).get("/lab").text
    return json.loads(re.search(r'<script type="application/json" id="lab-data">(.*?)</script>', page, re.S)[1])


def team(store, *swaps, **change):
    d = data(store)
    slots = list(d["last"]["slots"])
    for old, new in swaps:
        slots[slots.index(labworld.CODES[old])] = labworld.CODES[new]
    return {"fixture": d["fixture"], "formation": d["last"]["formation"], "slots": slots} | change


def test_page_opens_with_the_last_line_up(lab):
    d, page = data(lab), browse(lab).get("/lab").text
    names = {p["code"]: p["name"] for p in d["players"]}
    assert [names[c] for c in d["last"]["slots"]][:2] == ["Lammens", "Dorgu"] and d["last"]["formation"] == "4-2-3-1"
    assert "Šeško" in page and rival(lab) in page and "Pochettino" in page


def test_last_line_up_shows_the_published_odds(lab):
    f = upcoming(lab)
    published = [s for s in lab.snapshots("odds") if not s["reconstructed"]][-1]["match_probs"][str(f.id)]
    shown = whole_percentages(published if f.home == "Man United" else published[::-1])
    for now in (NOW, NOW + timedelta(hours=9)):  # the odds do not drift between updates
        assert data(lab, now)["base"]["chances"] == shown
        r = browse(lab, now).post("/api/lab/odds", json=team(lab)).json()
        assert r["chances"] == shown and r["goals"] == data(lab, now)["base"]["goals"]


def test_swap_moves_the_odds(lab):
    base, r = data(lab)["base"], browse(lab).post("/api/lab/odds", json=team(lab, ("Lammens", "Heaton"))).json()
    assert r["goals"][1] > base["goals"][1] and sum(r["chances"]) == 100


@pytest.mark.parametrize("change, why", [({"slots": [1, 2]}, "eleven"), ({"formation": "1-1-8"}, "formation")])
def test_bad_teams_are_refused_with_the_reason(lab, change, why):
    for path in ("odds", "play", "arrange"):
        r = browse(lab).post(f"/api/lab/{path}", json=team(lab, **change))
        assert r.status_code == 422 and why in r.json()["detail"]


def test_injured_player_cannot_be_picked(lab):
    r = browse(lab).post("/api/lab/odds", json=team(lab, ("Shaw", "Yoro")))
    assert r.status_code == 422 and "Yoro" in r.json()["detail"]
    yoro = next(p for p in data(lab)["players"] if p["name"] == "Yoro")
    assert not yoro["available"]


def test_doubt_and_roles_reach_the_page(lab):
    players = {p["name"]: p for p in data(lab)["players"]}
    assert "50%" in players["Cunha"]["note"] and "Shaw" in players and "CB" in players["Shaw"]["fits"] and "ST" not in players["Shaw"]["fits"]


def test_starter_now_injured_is_named(lab):
    labworld.change(lab, "Šeško", status="i", chance=0.0)
    page = browse(lab).get("/lab").text
    assert "Zirkzee comes in for Šeško" in page
    assert browse(lab).post("/api/lab/odds", json=team(lab)).status_code == 200


def test_changing_shape_keeps_the_eleven(lab):
    t = team(lab)
    r = browse(lab).post("/api/lab/arrange", json=t | {"formation": "3-5-2"}).json()
    assert sorted(r["slots"]) == sorted(t["slots"]) and r["slots"][0] == labworld.CODES["Lammens"]


def test_play_tells_one_match(lab):
    r = browse(lab).post("/api/lab/play", json=team(lab)).json()
    f = upcoming(lab)
    goals = [e for e in r["events"] if e["result"] == "goal"]
    assert len(goals) == sum(r["score"]) and r["teams"] == [f.home, f.away] and sum(r["possession"]) == 100
    ours = {p["name"] for p in data(lab)["players"]}
    side = 0 if f.home == "Man United" else 1
    assert {e["shooter"] for e in r["events"] if e["side"] == side} <= ours
    assert all(e["shooter"].startswith("Rival") for e in r["events"] if e["side"] != side)


def test_page_is_honest_about_being_an_experiment(lab):
    page = browse(lab).get("/lab").text
    assert "experiment" in page and "slightly worse" in page and "imulated" in page


def test_lab_never_changes_the_real_odds(lab):
    before = [lab.snapshots(k) for k in ("odds", "prediction")]
    c = browse(lab)
    for path in ("odds", "play", "arrange"):
        assert c.post(f"/api/lab/{path}", json=team(lab)).status_code == 200
    assert [lab.snapshots(k) for k in ("odds", "prediction")] == before


def test_line_up_is_saved_with_the_call_and_kept(lab):
    f, t = upcoming(lab), team(lab, ("Mount", "Cunha"))
    del t["fixture"]
    body = {"fixture": f.id, "home": 2, "away": 1}
    c = browse(lab)
    assert c.post("/api/call", json=body | {"lineup": t}).status_code == 200
    assert lab.calls("2627")[0].lineup == t and data(lab)["saved"] == t and "4-2-3-1" in c.get("/calls").text
    assert c.post("/api/call", json=body | {"home": 3}).status_code == 200  # changed on My calls, which has no line-up
    assert lab.calls("2627")[0].lineup == t and lab.calls("2627")[0].goals == (3, 1)
    assert c.post("/api/call", json=body | {"lineup": team(lab, ("Shaw", "Yoro"))}).status_code == 422
    assert browse(lab, KICKOFF).post("/api/call", json=body | {"lineup": t}).status_code == 409


def test_other_sites_cannot_use_the_lab(lab):
    r = browse(lab).post("/api/lab/play", json=team(lab), headers={"Origin": "https://evil.example"})
    assert r.status_code == 403


def test_names_cannot_inject_html(lab):
    labworld.change(lab, "Shaw", name="</script><b>x")
    assert "<b>x" not in browse(lab).get("/lab").text


def test_page_opens_when_there_is_nothing_to_show(store, empty):
    assert browse(empty).get("/lab").status_code == 200
    page = browse(store).get("/lab")  # no United line-up held yet
    assert page.status_code == 200 and "line-ups" in page.text
    labworld.fill(store)
    finish_season(store)
    assert "Season finished" in browse(store).get("/lab").text


def test_opponent_without_a_line_up_or_styles_still_plays(lab):
    with lab._db() as db:
        db.execute("DELETE FROM styles")
    r = browse(lab).get("/lab")
    assert r.status_code == 200 and "still being measured" in r.text
    assert browse(lab).post("/api/lab/play", json=team(lab)).status_code == 409


def test_new_opponent_never_seen_before_still_plays(store):
    labworld.fill(store, rival="Some Other Club")
    r = browse(store).post("/api/lab/play", json=team(store))
    assert r.status_code == 200 and r.json()["events"]


def test_stand_ins_are_in_your_teams_odds_from_the_start(lab):
    labworld.change(lab, "Lammens", status="i", chance=0.0)
    d, r = data(lab), browse(lab).post("/api/lab/odds", json=team(lab)).json()
    assert d["start"] == {k: r[k] for k in ("chances", "goals")} and d["base"] == r["base"]
    assert d["start"]["goals"][1] > d["base"]["goals"][1]
    row = re.search(r'id="yours">(.*?)</tr>', browse(lab).get("/lab").text, re.S)[1]
    assert f"{d['start']['goals'][1]:.2f}" in row


def test_open_page_does_not_move_on_to_the_next_opponent(lab):
    t = team(lab)
    for path in ("odds", "play"):
        r = browse(lab, KICKOFF + timedelta(minutes=5)).post(f"/api/lab/{path}", json=t)
        assert r.status_code == 409 and "kicked off" in r.json()["detail"]


def test_style_card_dates_from_the_seasons_start_for_a_manager_already_there(lab, monkeypatch):
    monkeypatch.setattr("united.web_lab.MANAGER", ("Some Manager", date(2025, 1, 1)))
    first = min(t.kickoff for t in lab.styles("2627"))
    page = browse(lab).get("/lab").text
    assert f"since {first.day} {first:%B %Y}" in page and "2025" not in re.search(r"From \d+ match.*?</p>", page, re.S)[0]
