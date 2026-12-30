"""Big five league matches: who was on the pitch, where they played and when the goals went in."""
import json
from dataclasses import dataclass
from datetime import datetime

from united.config import season_code
from united.sources import BadPayload, strict

SITE = "https://site.api.espn.com/apis/site/v2/sports/soccer/{league}"
SCOREBOARD = SITE + "/scoreboard?dates={year}&limit=1000"
SUMMARY = SITE + "/summary?event={match}"
TEAMS = SITE + "/teams"
ROSTER = SITE + "/teams/{team}/roster"
PLAYER_STATS = ("https://sports.core.api.espn.com/v2/sports/soccer/leagues/{league}/seasons/{year}/types/1/athletes/"
                "{player}/statistics")
TEAM_STATS = PLAYER_STATS.replace("/athletes/", "/teams/{team}/athletes/")  # one club only
LEAGUES = {"eng.1": "Premier League", "esp.1": "La Liga", "ger.1": "Bundesliga", "ita.1": "Serie A", "fra.1": "Ligue 1"}
FIRST_YEAR = 2022  # the earliest season used, and only to test united.value
_ROLES = {
    "GK": "G", "RB": "RB RWB", "CB": "CD CD-L CD-R CB SW LCB RCB", "LB": "LB LWB",
    "CM": "CM CM-L CM-R DM DM-L DM-R LCM RCM", "AM": "AM", "W": "LM RM AM-L AM-R LW RW LF RF",
    "ST": "F CF CF-L CF-R LCF RCF M",  # M is only seen up front, in a 4-3-1-2
}
ROLES = {"GK": "Goalkeeper", "RB": "Right-back", "CB": "Centre-back", "LB": "Left-back", "CM": "Central midfielder",
         "AM": "Attacking midfielder", "W": "Winger", "ST": "Striker"}
_ROLE_OF = {label: role for role, labels in _ROLES.items() for label in labels.split()}


@dataclass(frozen=True)
class Spell:
    """One player's time on the pitch in one match, in minutes from 0 to 90."""
    player: str
    name: str
    side: str  # "home" or "away"
    role: str
    on: float
    off: float
    goals: int
    assists: int
    shots: int
    on_target: int
    saves: int


@dataclass(frozen=True)
class LeagueMatch:
    id: str
    league: str
    season: str
    kickoff: datetime
    home: str
    away: str
    spells: tuple[Spell, ...]
    goals: tuple[tuple[float, str], ...]  # when, and which side it counted for


@dataclass(frozen=True)
class Target:
    """A player at a big five club now."""
    player: str
    name: str
    age: int | None
    club: str
    league: str


@strict
def parse_scoreboard(raw: bytes) -> list[tuple[str, int]]:
    """Completed matches in a calendar year, with the year each one's season began."""
    return [(e["id"], e["season"]["year"]) for e in json.loads(raw)["events"] if e["status"]["type"]["completed"]]


def roles(labels: list[str]) -> list[str]:
    """Each starter's role. The same label means different things in different formations."""
    team = set(labels)
    back_three = not team & {"LB", "RB", "LWB", "RWB"}
    found = []
    for label in labels:
        if label not in _ROLE_OF:
            raise BadPayload(f"unknown position: {label}")
        role = _ROLE_OF[label]
        if label in ("LM", "RM"):
            if back_three:
                role = "LB" if label == "LM" else "RB"  # wing-backs
            elif not {"CM-L", "CM-R"} <= team:
                role = "CM"  # the pair in a 4-2-3-1, or two of the three in a 4-3-3
        elif label in ("CF-L", "CF-R") and "F" in team:
            role = "W"  # inside forwards either side of a striker
        elif label == "SW" and {"CD", "CD-L", "CD-R"} <= team:
            role = "CM"  # in front of a back three, not behind it
        found.append(role)
    return found


@strict
def parse_summary(raw: bytes) -> LeagueMatch | None:
    """None when the line-ups are incomplete or the goals do not add up to the final score."""
    data = json.loads(raw)
    header, game = data["header"], data["header"]["competitions"][0]
    clubs = {c["homeAway"]: c for c in game["competitors"]}
    side_of = {c["team"]["id"]: side for side, c in clubs.items()}
    people, playing = {}, {}  # playing: player -> (role, minute he came on)
    for r in data["rosters"]:
        starters = [p for p in r.get("roster", []) if p["starter"]]
        if len(starters) != 11:
            return None
        for p in r["roster"]:
            people[p["athlete"]["id"]] = (p, r["homeAway"])
        found = roles([p["position"]["abbreviation"] for p in starters])
        playing.update({p["athlete"]["id"]: (role, 0.0) for p, role in zip(starters, found)})
    if len(playing) != 22:
        return None

    times, goals, clock = {}, [], 0.0

    def leave(player: str) -> str | None:
        if player not in playing:  # shown a card on the bench
            return None
        role, on = playing.pop(player)
        times[player] = (role, on, clock)
        return role

    for e in data["keyEvents"]:
        kind, who = e["type"]["type"], [p["athlete"]["id"] for p in e.get("participants") or [] if "athlete" in p]
        if not (e.get("scoringPlay") or kind in ("substitution", "red-card")):
            continue
        # Several events can share a time, so each is nudged just after the one before it.
        clock = max(clock + 0.001, min(e["clock"]["value"] / 60, 45 if e["period"]["number"] == 1 else 90))
        if e.get("scoringPlay"):
            goals.append((clock, side_of[e["team"]["id"]]))
        elif kind == "red-card" and who:
            leave(who[0])
        elif kind == "substitution":
            if len(who) != 2 or who[0] not in people:
                return None
            role = leave(who[1])
            if role is None:
                return None
            playing[who[0]] = (role, clock)
    if [sum(side == s for _, side in goals) for s in ("home", "away")] != [int(clubs[s]["score"]) for s in ("home", "away")]:
        return None
    end = max(90.0, clock + 0.001)
    times.update({p: (role, on, end) for p, (role, on) in playing.items()})

    spells = []
    for player, (role, on, off) in times.items():
        p, side = people[player]
        n = {s["name"]: int(s.get("value") or 0) for s in p.get("stats", [])}
        spells.append(Spell(player, p["athlete"]["displayName"], side, role, on, off, n.get("totalGoals", 0),
                            n.get("goalAssists", 0), n.get("totalShots", 0), n.get("shotsOnTarget", 0), n.get("saves", 0)))
    year = header["season"]["year"]
    return LeagueMatch(header["id"], header["league"]["slug"], season_code(datetime(year, 8, 1).date()),
                       datetime.fromisoformat(game["date"]), clubs["home"]["team"]["displayName"],
                       clubs["away"]["team"]["displayName"], tuple(spells), tuple(goals))


@strict
def parse_player_stats(raw: bytes) -> dict[str, float]:
    """One player's season totals. This season only: ESPN's defensive numbers are incomplete before 2025/26."""
    found = {s["name"]: float(s.get("value") or 0) for c in json.loads(raw)["splits"]["categories"] for s in c["stats"]}
    if "minutes" not in found:
        raise BadPayload("no minutes")
    return found


@strict
def parse_teams(raw: bytes) -> dict[str, str]:
    """Each club's id by name."""
    teams = {t["team"]["displayName"]: t["team"]["id"] for t in json.loads(raw)["sports"][0]["leagues"][0]["teams"]}
    if not teams:
        raise BadPayload("no clubs")
    return teams


@strict
def parse_roster(raw: bytes, league: str) -> list[Target]:
    data = json.loads(raw)
    return [Target(p["id"], p["displayName"], p.get("age"), data["team"]["displayName"], league) for p in data["athletes"]]
