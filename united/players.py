"""Player data: who is in each squad, their fitness, and what they did in every match."""
import csv
import io
import json
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime

from united.domain import Fixture, canonical, past_club
from united.sources import BadPayload, strict

PAST = "https://raw.githubusercontent.com/vaastav/Fantasy-Premier-League/master/data/{season}/{file}"
PAST_MATCHES, PAST_IDS = "gws/merged_gw.csv", "players_raw.csv"
HISTORY = "https://fantasy.premierleague.com/api/element-summary/{player}/"
GAMEWEEK = "https://fantasy.premierleague.com/api/event/{gameweek}/live/"
FIRST_PLAYER_SEASON = 2022  # expected goals per player start here
_POSITIONS = {1: "GK", 2: "DEF", 3: "MID", 4: "FWD"}


@dataclass(frozen=True)
class PlayerMatch:
    """One appearance. bps is FPL's performance score, whose rules change between seasons."""
    season: str
    code: int  # stays the same for a player from season to season
    name: str
    position: str
    team: str
    opponent: str
    home: bool
    kickoff: datetime
    minutes: int
    started: bool
    bps: int
    goals: int
    assists: int
    xg: float
    xa: float
    saves: int
    conceded: int
    xg_conceded: float
    tackles: int | None = None  # these three are published from 2025/26
    recoveries: int | None = None
    clearances: int | None = None
    yellow: int = 0
    red: int = 0
    own_goals: int = 0
    penalties_missed: int = 0


@dataclass(frozen=True)
class SquadPlayer:
    code: int
    fpl_id: int
    name: str
    position: str
    team: str
    status: str  # a available, d doubtful, i injured, s suspended, n not eligible, u left the club
    chance: float  # of playing the next match
    news: str
    news_at: datetime | None


def _numbers(r: dict) -> dict:
    count = lambda key: int(r[key]) if r.get(key) not in (None, "") else None
    return dict(
        minutes=int(r["minutes"]), started=bool(int(r["starts"])), bps=int(r["bps"]), goals=int(r["goals_scored"]),
        assists=int(r["assists"]), xg=float(r["expected_goals"]), xa=float(r["expected_assists"]),
        saves=int(r["saves"]), conceded=int(r["goals_conceded"]), xg_conceded=float(r["expected_goals_conceded"]),
        tackles=count("tackles"), recoveries=count("recoveries"), clearances=count("clearances_blocks_interceptions"),
        yellow=int(r["yellow_cards"]), red=int(r["red_cards"]), own_goals=int(r["own_goals"]),
        penalties_missed=int(r["penalties_missed"]))


@strict
def parse_past_players(merged: bytes, raw: bytes, season: str) -> list[PlayerMatch]:
    """A finished season. Players who did not come on are left out."""
    ids = {r["id"]: (int(r["code"]), r["web_name"]) for r in csv.DictReader(io.StringIO(raw.decode("utf-8")))}
    rows = [r for r in csv.DictReader(io.StringIO(merged.decode("utf-8"))) if r["position"] != "AM"]
    sides = defaultdict(dict)
    for r in rows:
        sides[r["fixture"]][r["was_home"] == "True"] = past_club(r["team"])
    matches = []
    for r in rows:
        if int(r["minutes"]) == 0:
            continue
        home = r["was_home"] == "True"
        code, name = ids[r["element"]]
        matches.append(PlayerMatch(
            season, code, name, r["position"], sides[r["fixture"]][home], sides[r["fixture"]][not home], home,
            datetime.fromisoformat(r["kickoff_time"]), **_numbers(r)))
    if not matches:
        raise BadPayload("no player matches in file")
    return matches


@strict
def parse_squad(bootstrap: bytes) -> list[SquadPlayer]:
    """Every registered player at all 20 clubs, with the latest fitness news."""
    data = json.loads(bootstrap)
    clubs = {t["id"]: canonical("fpl", t["name"]) for t in data["teams"]}
    players = []
    for p in data["elements"]:
        if p["element_type"] not in _POSITIONS:
            continue
        percent = p["chance_of_playing_next_round"]
        chance = percent / 100 if percent is not None else float(p["status"] == "a")
        players.append(SquadPlayer(
            p["code"], p["id"], p["web_name"], _POSITIONS[p["element_type"]], clubs[p["team"]], p["status"], chance,
            p["news"], datetime.fromisoformat(p["news_added"]) if p["news_added"] else None))
    if not players:
        raise BadPayload("no players")
    return players


@strict
def parse_gameweeks(bootstrap: bytes) -> dict[int, bool]:
    """Gameweeks that have begun, and whether FPL has finished checking their numbers."""
    events = json.loads(bootstrap)["events"]
    current = max((e["id"] for e in events if e["is_current"]), default=0)
    return {e["id"]: bool(e["finished"] and e["data_checked"]) for e in events if e["id"] <= current}


def _appearance(player: SquadPlayer, f: Fixture, home: bool, stats: dict, season: str) -> PlayerMatch:
    return PlayerMatch(season, player.code, player.name, player.position, f.home if home else f.away,
                       f.away if home else f.home, home, f.kickoff, **_numbers(stats))


@strict
def parse_player_history(raw: bytes, player: SquadPlayer, fixtures: dict[int, Fixture],
                         season: str) -> list[PlayerMatch]:
    """One player's finished matches this season, one row each even when two fall in a gameweek."""
    return [_appearance(player, fixtures[r["fixture"]], r["was_home"], r, season)
            for r in json.loads(raw)["history"] if r["minutes"] and fixtures[r["fixture"]].finished]


@strict
def parse_gameweek_fixtures(raw: bytes) -> set[int]:
    """The matches a gameweek's player numbers come from."""
    return {x["fixture"] for e in json.loads(raw)["elements"] for x in e["explain"]}


@strict
def parse_gameweek(raw: bytes, squad: list[SquadPlayer], fixtures: dict[int, Fixture],
                   season: str) -> list[PlayerMatch]:
    """Everyone's finished matches in a gameweek.

    Left out: players with two matches, whose numbers arrive added together, and players who have
    since moved club, because the feed does not say which side they were on.
    """
    players = {p.fpl_id: p for p in squad}
    rows = []
    for e in json.loads(raw)["elements"]:
        player = players.get(e["id"])
        if not player or not e["stats"]["minutes"] or len(e["explain"]) != 1:
            continue
        f = fixtures[e["explain"][0]["fixture"]]
        if f.finished and player.team in (f.home, f.away):
            rows.append(_appearance(player, f, player.team == f.home, e["stats"], season))
    return rows
