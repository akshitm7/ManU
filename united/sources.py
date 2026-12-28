"""Download and parse the free data sources.

Parsers raise BadPayload on anything unexpected, so a maintenance page never replaces good data.
"""
import csv
import io
import json
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timezone
from functools import wraps
from zoneinfo import ZoneInfo

import httpx

from united.domain import Fixture, Match, canonical

FOOTBALL_DATA = "https://www.football-data.co.uk/mmz4281/{season}/{division}.csv"
FPL_FIXTURES = "https://fantasy.premierleague.com/api/fixtures/"
FPL_TEAMS = "https://fantasy.premierleague.com/api/bootstrap-static/"
ESPN_TABLE = "https://site.api.espn.com/apis/v2/sports/soccer/eng.1/standings"
ESPN_SCORES = "https://site.api.espn.com/apis/site/v2/sports/soccer/eng.1/scoreboard"

RETRY_WAIT = 1.0
_LONDON = ZoneInfo("Europe/London")


class BadPayload(ValueError):
    """A source answered, but not with the data we expect."""


@dataclass(frozen=True)
class Standing:
    played: int
    points: int


@dataclass(frozen=True)
class LiveScore:
    home: str
    away: str
    home_goals: int
    away_goals: int
    state: str  # "pre", "in", "post", or "off" when postponed or abandoned
    clock: str  # minutes played, or the reason a match is off


def _strict[**P, T](parse: Callable[P, T]) -> Callable[P, T]:
    """Turn any surprise in the content into BadPayload."""
    @wraps(parse)
    def wrapper(*args: P.args, **kwargs: P.kwargs) -> T:
        try:
            return parse(*args, **kwargs)
        except BadPayload:
            raise
        except (ValueError, KeyError, TypeError, IndexError, AttributeError) as e:
            raise BadPayload(f"unexpected content ({type(e).__name__}: {str(e)[:120]})") from e
    return wrapper


def fetch(client: httpx.Client, url: str) -> bytes:
    """Get a page, retrying twice when the connection or the server fails briefly."""
    for attempt in range(3):
        try:
            response = client.get(url, timeout=20, follow_redirects=True)
            if response.status_code < 500 or attempt == 2:
                return response.raise_for_status().content
        except httpx.TransportError:
            if attempt == 2:
                raise
        time.sleep(RETRY_WAIT * (attempt + 1))
    raise AssertionError("unreachable")


def _number(text: str | None) -> float | None:
    return float(text) if text and text.strip() else None


@_strict
def parse_football_data(raw: bytes, season: str) -> list[Match]:
    rows = csv.DictReader(io.StringIO(raw.decode("utf-8-sig")))
    matches = []
    for r in rows:
        if not r["HomeTeam"] or not r["FTHG"]:
            continue
        local = datetime.strptime(f"{r['Date']} {r['Time']}", "%d/%m/%Y %H:%M")
        odds = tuple(_number(r[c]) for c in ("AvgH", "AvgD", "AvgA"))
        matches.append(Match(
            r["Div"], season, local.replace(tzinfo=_LONDON).astimezone(timezone.utc),
            r["HomeTeam"], r["AwayTeam"], int(r["FTHG"]), int(r["FTAG"]),
            _number(r.get("HxG")), _number(r.get("AxG")), odds if all(odds) else None))
    if not matches:
        raise BadPayload("no matches in file")
    return matches


@_strict
def parse_fpl_fixtures(fixtures: bytes, bootstrap: bytes) -> list[Fixture]:
    names = {t["id"]: canonical("fpl", t["name"]) for t in json.loads(bootstrap)["teams"]}
    parsed = []
    for f in json.loads(fixtures):
        done = bool(f["finished_provisional"])
        kickoff = datetime.fromisoformat(f["kickoff_time"]) if f["kickoff_time"] else None
        parsed.append(Fixture(
            f["id"], kickoff, names[f["team_h"]], names[f["team_a"]],
            int(f["team_h_score"]) if done else None, int(f["team_a_score"]) if done else None, done))
    if not parsed:
        raise BadPayload("no fixtures")
    return parsed


@_strict
def parse_espn_table(raw: bytes) -> dict[str, Standing]:
    table = {}
    for entry in json.loads(raw)["children"][0]["standings"]["entries"]:
        stats = {s["name"]: s.get("value") for s in entry["stats"]}
        table[canonical("espn", entry["team"]["displayName"])] = Standing(
            int(stats["gamesPlayed"]), int(stats["points"]))
    if not table:
        raise BadPayload("empty table")
    return table


@_strict
def parse_espn_scores(raw: bytes) -> list[LiveScore]:
    scores = []
    for event in json.loads(raw)["events"]:
        side = {c["homeAway"]: c for c in event["competitions"][0]["competitors"]}
        status = event["status"]
        kind = status["type"]
        # ESPN calls a postponed match "post" with a 0-0 score; only "completed" means it was played.
        off = kind["state"] == "post" and not kind["completed"]
        scores.append(LiveScore(
            canonical("espn", side["home"]["team"]["displayName"]),
            canonical("espn", side["away"]["team"]["displayName"]),
            int(side["home"]["score"]), int(side["away"]["score"]),
            "off" if off else kind["state"], kind["description"] if off else status["displayClock"]))
    return scores
