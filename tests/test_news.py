import json
from datetime import datetime, timedelta, timezone

import httpx
import pytest

from tests.test_web import browse
from tests.world import NOW, club_page, rss
from united import jobs
from united.jobs import run_due
from united.names import match_names
from united.news import Story, about, parse_club, parse_espn, parse_rss
from united.players import SquadPlayer
from united.sources import BadPayload

HOUR = timedelta(hours=1)


@pytest.fixture
def only_news(monkeypatch):
    monkeypatch.setattr(jobs, "_JOBS", {"news": jobs._JOBS["news"]})


def person(code, name):
    return SquadPlayer(code, code, name, "MID", "Man United", "a", 1.0, "", None)


def test_club_page_is_parsed():
    a, b, c = parse_club(club_page([("/en/news/a", "Team news &amp; more", "2 hours ago"), ("/en/news/b", "Older", "3 days ago"),
                                    ("/en/news/c", "Undated", "Soon")]), NOW)
    assert a == Story("https://www.manutd.com/en/news/a", "Team news & more", "Manchester United", True, NOW - 2 * HOUR)
    assert b.at == NOW - 72 * HOUR and c.at is None


def test_rss_is_parsed():
    one, = parse_rss(rss([("Rashford stays", "https://www.bbc.co.uk/sport/x?at_medium=RSS&amp;a=b#top", "Tue, 29 Dec 2026 11:55:17 GMT")]), "BBC Sport")
    assert one == Story("https://www.bbc.co.uk/sport/x", "Rashford stays", "BBC Sport", False, datetime(2026, 12, 29, 11, 55, 17, tzinfo=timezone.utc))


def test_espn_is_parsed():
    raw = json.dumps({"articles": [{"headline": "A", "published": "2026-12-30T08:43:43Z", "links": {"web": {"href": "https://www.espn.com/a"}}},
                                   {"headline": "No link", "published": "2026-12-30T08:43:43Z", "links": {}}]}).encode()
    assert parse_espn(raw) == [Story("https://www.espn.com/a", "A", "ESPN", False, datetime(2026, 12, 30, 8, 43, 43, tzinfo=timezone.utc))]


def test_only_web_links_are_kept():
    assert parse_rss(rss([("Bad", "javascript:alert(1)", ""), ("Good", "https://x.com/a", "")]), "BBC Sport")[0].title == "Good"


@pytest.mark.parametrize("parse", [lambda r: parse_club(r, NOW), lambda r: parse_rss(r, "BBC Sport"), parse_espn])
def test_page_without_stories_is_rejected(parse):
    with pytest.raises(BadPayload):
        parse(b"<!DOCTYPE html><title>We will come back soon</title>")


def test_same_link_is_kept_once_and_old_stories_go(empty):
    first = Story("https://x.com/a", "Old title", "BBC Sport", False, None)
    empty.save_stories([first], NOW)
    empty.save_stories([Story("https://x.com/a", "New title", "BBC Sport", False, None)], NOW + 5 * HOUR)
    held, = empty.stories(NOW - HOUR)
    assert held.title == "New title" and held.at == NOW  # first seen
    assert empty.stories(NOW + HOUR) == []
    empty.save_stories([], NOW + timedelta(days=31))
    assert empty.stories(NOW - HOUR) == []


def test_story_dated_in_the_future_counts_as_now(empty):
    empty.save_stories([Story("https://x.com/a", "A", "ESPN", False, NOW + 50 * HOUR)], NOW)
    assert empty.stories(NOW - HOUR)[0].at == NOW


def test_all_sources_are_collected_and_official_comes_first(empty, client, only_news):
    run_due(empty, client, NOW)
    page = browse(empty).get("/news").text
    for name in ("Manchester United", "BBC Sport", "The Guardian", "Sky Sports", "ESPN"):
        assert name in page
    assert page.index("From the club") < page.index("Club story") < page.index("From the press") < page.index("BBC Sport story")


def test_one_source_down_keeps_the_others_and_says_so(empty, client, world, only_news):
    world.broken["skysports"] = httpx.Response(500)
    run_due(empty, client, NOW)
    page = browse(empty).get("/news").text
    assert "BBC Sport story" in page and "Sky Sports could not be reached" in page and empty.job("news").error is None


def test_every_source_down_is_an_error(empty, client, world, only_news):
    for part in ("manutd.com", "bbci", "guardian", "skysports", "news?team"):
        world.broken[part] = httpx.ConnectError("offline")
    run_due(empty, client, NOW)
    assert empty.job("news").error and "No stories" in browse(empty).get("/news").text


def test_html_in_a_headline_is_escaped(empty):
    empty.save_stories([Story("https://x.com/a", "<script>alert(1)</script>", "ESPN", False, NOW)], NOW)
    page = browse(empty).get("/news").text
    assert "<script>alert" not in page and "&lt;script&gt;alert" in page


def test_names_are_matched_to_the_squad():
    squad = [person(1, "B.Fernandes"), person(2, "J.Fletcher"), person(3, "Fletcher"), person(4, "Amad"), person(5, "Šeško"), person(6, "De Ligt")]
    full = {"a": "Bruno Fernandes", "b": "Tyler Fletcher", "c": "Jack Fletcher", "d": "Amad Diallo", "e": "Benjamin Sesko",
            "f": "Matthijs de Ligt", "g": "Somebody Else"}
    assert match_names(squad, full) == {"a": 1, "b": 3, "c": 2, "d": 4, "e": 5, "f": 6}


def test_stories_are_matched_to_players():
    squad = [person(1, "B.Fernandes"), person(2, "J.Fletcher"), person(3, "Fletcher"), person(4, "Amad"), person(5, "Šeško"), person(6, "Heaven")]
    full = {1: "Bruno Fernandes", 2: "Jack Fletcher", 3: "Tyler Fletcher", 4: "Amad Diallo", 5: "Benjamin Sesko", 6: "Ayden Heaven"}
    found = lambda title: about(title, squad, full)
    assert found("Bruno's year in numbers") == [1] and found("Fernandes and Amad start") == [1, 4]
    assert found("Darren Fletcher speaks") == [] and found("Tyler Fletcher signs") == [3]
    assert found("Sesko's return date") == [5] and found("Amadou Onana linked") == []
    assert found("A match made in heaven") == [] and found("Heaven signs new deal") == [6]


def test_player_page_lists_his_stories(store):
    code = next(p.code for p in store.squad("Man United") if p.name == "Yoro")
    store.save_stories([Story("https://x.com/a", "Yoro back in training", "ESPN", False, NOW - HOUR),
                        Story("https://x.com/b", "Cunha talks", "ESPN", False, NOW - HOUR)], NOW)
    page = browse(store).get(f"/players/{code}").text
    assert "Yoro back in training" in page and "Cunha talks" not in page


def test_home_shows_only_official_stories(store):
    page = browse(store).get("/").text
    assert "Club story" in page and "BBC Sport story" not in page
