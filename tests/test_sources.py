import json
from datetime import datetime, timezone
from pathlib import Path

import httpx
import pytest

from united import sources
from united.sources import (
    BadPayload, LiveScore, Standing, fetch, parse_espn_scores, parse_espn_table,
    parse_football_data, parse_fpl_fixtures,
)

DIR = Path(__file__).parent / "fixtures"
read = lambda name: (DIR / name).read_bytes()
TEAMS = read("fpl_teams.json")
ALL_PARSERS = [
    lambda raw: parse_football_data(raw, "2627"),
    lambda raw: parse_fpl_fixtures(raw, TEAMS),
    lambda raw: parse_fpl_fixtures(read("fpl_fixtures.json"), raw),
    parse_espn_table,
    parse_espn_scores,
]


def test_xg_and_odds():
    matches = parse_football_data(read("e0_2627.csv"), "2627")
    m = matches[1]
    assert (m.home, m.away, m.home_goals, m.away_goals, m.away_xg) == ("Hull", "Man United", 2, 0, 1.83)
    assert m.odds == (8.37, 4.93, 1.36)
    assert m.date == datetime(2026, 8, 22, 11, 30, tzinfo=timezone.utc)  # 12:30 in the UK
    assert len(matches) == 5  # the blank trailing row is dropped


def test_older_season_has_no_xg():
    assert parse_football_data(read("e0_2526.csv"), "2526")[0].home_xg is None


@pytest.mark.parametrize("parse", ALL_PARSERS)
@pytest.mark.parametrize("raw", [
    b"<!DOCTYPE html><title>We will come back soon</title>", b"", b"{}", b"[]", b"null", b"\xff\xfe\x00"])
def test_wrong_content_is_rejected(parse, raw):
    with pytest.raises(BadPayload):
        parse(raw)


def test_fpl_results_and_upcoming():
    played, _, upcoming, _ = parse_fpl_fixtures(read("fpl_fixtures.json"), TEAMS)
    assert played.finished and played.home_goals is not None
    assert not upcoming.finished and upcoming.home_goals is None
    assert (upcoming.home, upcoming.away) == ("Man United", "Sunderland")
    assert upcoming.kickoff == datetime(2026, 12, 30, 19, 30, tzinfo=timezone.utc)


def test_undated_fixture_is_kept():
    raw = json.loads(read("fpl_fixtures.json"))
    raw[-1]["kickoff_time"] = None
    fixtures = parse_fpl_fixtures(json.dumps(raw).encode(), TEAMS)
    assert len(fixtures) == 4 and fixtures[-1].kickoff is None and not fixtures[-1].finished


def test_match_in_progress_is_not_a_result():
    raw = json.loads(read("fpl_fixtures.json"))
    raw[-1].update(started=True, team_h_score=1, team_a_score=0)
    last = parse_fpl_fixtures(json.dumps(raw).encode(), TEAMS)[-1]
    assert (last.finished, last.home_goals, last.away_goals) == (False, None, None)


def test_official_table():
    table = parse_espn_table(read("espn_table.json"))
    assert table["Man United"] == Standing(played=17, points=14) and len(table) == 20


def test_live_scores():
    raw = json.loads(read("espn_scores.json"))
    raw["events"][3]["status"].update(displayClock="63'")
    raw["events"][3]["status"]["type"]["state"] = "in"
    raw["events"][3]["competitions"][0]["competitors"][0]["score"] = "2"
    assert parse_espn_scores(json.dumps(raw).encode())[3] == LiveScore(
        "Man United", "Sunderland", 2, 0, "in", "63'")


def test_no_matches_today_is_fine():
    assert parse_espn_scores(b'{"events": []}') == []


def client(*responses):
    queue = list(responses)

    def handler(request):
        r = queue.pop(0)
        if isinstance(r, Exception):
            raise r
        return r
    return httpx.Client(transport=httpx.MockTransport(handler))


def test_fetch_retries_brief_failures(monkeypatch):
    monkeypatch.setattr(sources, "RETRY_WAIT", 0)
    c = client(httpx.ConnectError("offline"), httpx.Response(503), httpx.Response(200, content=b"ok"))
    assert fetch(c, "https://example.test") == b"ok"


def test_fetch_does_not_retry_a_block():
    with pytest.raises(httpx.HTTPStatusError):
        fetch(client(httpx.Response(403)), "https://example.test")


@pytest.mark.parametrize("espn,ours", [
    ({"name": "STATUS_FULL_TIME", "state": "post", "completed": True, "description": "Full Time"}, ("post", "0'")),
    ({"name": "STATUS_POSTPONED", "state": "post", "completed": False, "description": "Postponed"}, ("off", "Postponed")),
    ({"name": "STATUS_ABANDONED", "state": "post", "completed": False, "description": "Abandoned"}, ("off", "Abandoned"))])
def test_only_completed_matches_are_full_time(espn, ours):
    raw = json.loads(read("espn_scores.json"))
    raw["events"][3]["status"]["type"].update(espn)
    s = parse_espn_scores(json.dumps(raw).encode())[3]
    assert (s.state, s.clock) == ours
