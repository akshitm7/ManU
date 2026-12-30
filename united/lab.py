"""Team lab: change United's line-up and see how the next match's odds move.

The size of a change comes from united.availability: losing 10% of a team's attack went with about 3% fewer goals, and
losing 10% of its defence with about 3% more conceded. That test could not rule out luck, so this is an experiment.
"""
from collections import Counter, defaultdict
from dataclasses import dataclass, replace
from datetime import datetime

import numpy as np

from united.config import TEAM
from united.formations import DEFAULT, FORMATIONS, ROLE_NAMES, arrange, closest, related, side_of
from united.jobs import current_season
from united.lineups import ROLES, LeagueMatch
from united.names import match_names
from united.playout import Person
from united.signings import CLUB, find_records, previous
from united.store import Store
from united.styles import KINDS, TeamMatch

EFFECT = 0.3  # of the attack or defence, on the logarithm of goals
LIMIT = 0.5  # nothing bigger than losing or gaining half the attack was ever tested
SETTLED = 900  # minutes at which a player's own numbers count as much as his position's average
RECENT = 10  # matches that say who the usual defenders are
_ROLE_OF = {"GK": "GK", "DEF": "CB", "MID": "CM", "FWD": "ST"}
AT_THE_BACK = ("GK", "RB", "CB", "LB")


class BadEleven(ValueError):
    """A line-up that cannot be played, with the reason."""


@dataclass(frozen=True)
class LabPlayer:
    code: int
    name: str
    role: str  # where he usually plays
    roles: frozenset[str]  # where he has played at least a tenth of his minutes
    x: float | None  # the side he usually plays on
    chance: float
    available: bool
    minutes: int  # this season
    xg: float  # a match, pulled towards his position's average
    xa: float
    defence: float  # his share of the minutes in goal and at the back in United's recent matches


@dataclass(frozen=True)
class LastLineUp:
    formation: str
    eleven: list[int]  # player codes in slot order, all available
    played: list[int]  # the ones who really started
    replaced: list[tuple[str, str]]  # who is out, and who takes his place
    opponent: str
    kickoff: datetime


@dataclass(frozen=True)
class Side:
    attack: float  # expected goals and assists a match
    defence: float  # share of the usual defence


class Sheet(dict[int, LabPlayer]):
    """United's players by code, with what their positions usually produce."""
    usual: dict[str, tuple[float, float]]  # goals and assists a match by role, across the big five
    matches: list[LeagueMatch]


def usual_output(matches: list[LeagueMatch]) -> dict[str, tuple[float, float]]:
    totals = defaultdict(lambda: np.zeros(3))
    for m in matches:
        for s in m.spells:
            totals[s.role] += (s.off - s.on, s.goals, s.assists)
    return {role: tuple(90 * totals[role][1:] / totals[role][0]) if totals[role][0] else (0.0, 0.0) for role in ROLES}


def back_shares(matches: list[LeagueMatch], club: str) -> dict[str, float]:
    """Each player's share of a club's minutes in goal and at the back, over these matches, by where he lined up."""
    held = Counter()
    for m in matches:
        side = "home" if m.home == club else "away"
        for s in m.spells:
            if s.side == side and s.role in AT_THE_BACK:
                held[s.player] += s.off - s.on
    whole = sum(held.values()) or 1
    return {player: n / whole for player, n in held.items()}


def sheet(store: Store, now: datetime) -> Sheet:
    season = current_season(store, now)
    before = previous(season)
    found = Sheet()
    found.matches = store.league_matches(before)
    found.usual = usual_output(found.matches)
    records = find_records(found.matches, season)
    squad = store.squad(TEAM)
    clubs = {t.player: t.club for t in store.targets()}
    ours = match_names(squad, {k: r.name for k, r in records.items() if CLUB in r.clubs or clubs.get(k) == CLUB})
    record_of = {code: records[k] for k, code in ours.items()}
    labels: dict[int, Counter] = defaultdict(Counter)
    for t in store.styles(season):
        if t.team == CLUB:
            for player, label in t.starters.items():
                if player in ours:
                    labels[ours[player]][label] += 1

    lately = sorted((m for m in found.matches if CLUB in (m.home, m.away) and m.season == season and m.kickoff < now), key=lambda m: m.kickoff)
    back = {ours[player]: share for player, share in back_shares(lately[-RECENT:], CLUB).items() if player in ours}
    codes = {p.code for p in squad}
    totals: dict[int, np.ndarray] = defaultdict(lambda: np.zeros(3))
    minutes = Counter()
    for weight, year in ((0.5, before), (1.0, season)):
        for m in store.player_matches(year):
            if m.code in codes:
                totals[m.code] += np.array([m.minutes, m.xg, m.xa]) * weight
                if year == season:
                    minutes[m.code] += m.minutes

    for p in squad:
        r = record_of.get(p.code)
        role = r.role if r else _ROLE_OF[p.position]
        if (p.position == "GK") != (role == "GK"):
            role = _ROLE_OF[p.position]
        played = {k for k, n in r.roles.items() if n >= r.minutes / 10} if r else set()
        side = next((side_of(label, role) for label, _ in labels[p.code].most_common() if side_of(label, role) is not None), None)
        n, xg, xa = totals[p.code]
        usual = found.usual[role]
        found[p.code] = LabPlayer(
            p.code, p.name, role, frozenset(played | {role}), side, p.chance, p.status != "u" and p.chance > 0, minutes[p.code],
            (90 * xg + SETTLED * usual[0]) / (n + SETTLED), (90 * xa + SETTLED * usual[1]) / (n + SETTLED), back.get(p.code, 0.0))
    return found


def last_line_up(store: Store, players: Sheet, now: datetime) -> LastLineUp | None:
    """United's latest starters. Someone who has left the squad altogether is added to the sheet as unavailable."""
    match = max((m for m in players.matches if CLUB in (m.home, m.away) and m.kickoff < now), key=lambda m: m.kickoff, default=None)
    if not match:
        return None
    at_home = match.home == CLUB
    starters = [s for s in match.spells if s.on == 0 and s.side == ("home" if at_home else "away")]
    codes = match_names(store.squad(TEAM), {s.player: s.name for s in starters})
    lately = sorted((m for m in players.matches if CLUB in (m.home, m.away) and m.season == match.season and m.kickoff < now), key=lambda m: m.kickoff)
    shares = back_shares(lately[-RECENT:], CLUB)
    style = next((t for t in store.styles(match.season) if t.match == match.id and t.team == CLUB), None)
    labels = style.starters if style else {}
    placed = []
    for i, s in enumerate(starters):
        code = codes.get(s.player)
        if code is None:
            code = -1 - i
            players[code] = LabPlayer(code, s.name, s.role, frozenset({s.role}), None, 0.0, False, 0, *players.usual[s.role], shares.get(s.player, 0.0))
        placed.append(replace(players[code], role=s.role, x=side_of(labels.get(s.player, ""), s.role)))
    count = Counter(p.role for p in placed)
    shape = f"{count['LB'] + count['CB'] + count['RB']}-{count['CM']}-{count['AM'] + count['W'] + count['ST']}"
    formation = closest(style.formation if style else shape)
    played = arrange(placed, formation)
    eleven, replaced = list(played), []
    for i, slot in enumerate(FORMATIONS[formation]):
        out = players[eleven[i]]
        if out.available:
            continue
        spare = [p for p in players.values() if p.available and p.code not in eleven and (p.role == "GK") == (slot.role == "GK")]
        if spare:
            new = min(spare, key=lambda p: (slot.role not in p.roles, not related(slot.role, p.role), -p.minutes * p.chance, p.name))
            eleven[i] = new.code
            replaced.append((out.name, new.name))
    return LastLineUp(formation, eleven, played, replaced, match.away if at_home else match.home, match.kickoff)


def check(eleven: list[int], formation: str, players: dict[int, LabPlayer]) -> None:
    if formation not in FORMATIONS:
        raise BadEleven("That formation is not offered.")
    if len(eleven) != 11:
        raise BadEleven("A team needs eleven players.")
    if len(set(eleven)) != 11:
        raise BadEleven("A player is picked twice.")
    for code, slot in zip(eleven, FORMATIONS[formation]):
        p = players.get(code)
        if not p:
            raise BadEleven("One of these players is not in the squad.")
        if not p.available:
            raise BadEleven(f"{p.name} is not available.")
        if (p.role == "GK") != (slot.role == "GK"):
            raise BadEleven("Only a goalkeeper can play in goal, and nowhere else.")


def output(p: LabPlayer, role: str, usual: dict[str, tuple[float, float]]) -> tuple[float, float]:
    """Expected goals and assists a match in a role. Far from his own position, no better than an average player there."""
    if related(role, p.role):
        return p.xg, p.xa
    return min(p.xg, usual[role][0]), min(p.xa, usual[role][1])


def side(eleven: list[int], formation: str, players: Sheet) -> Side:
    pairs = [(players[c], s.role) for c, s in zip(eleven, FORMATIONS[formation])]
    return Side(sum(sum(output(p, role, players.usual)) for p, role in pairs), sum(p.defence for p, role in pairs if role in AT_THE_BACK))


def rates(new: Side, base: Side, own: float, other: float) -> tuple[float, float]:
    """United's and the opponent's expected goals, starting from the app's own for the line-up that played last."""
    change = np.clip(new.attack / base.attack - 1, -LIMIT, LIMIT) if base.attack else 0.0
    return float(own * np.exp(EFFECT * change)), float(other * np.exp(EFFECT * (base.defence - new.defence)))


# --- What the play-out needs ---

def people(eleven: list[int], formation: str, players: Sheet) -> list[Person]:
    return [Person(players[c].name, s.role, *output(players[c], s.role, players.usual)) for c, s in zip(eleven, FORMATIONS[formation])]


def rivals(players: Sheet, club: str, name: str, now: datetime) -> list[Person]:
    """The opponent's last starters, weighted by their goals and assists this season and last. Expected goals are not
    held for them under the same names. A club never seen gets unnamed players in a common formation."""
    ours = [m for m in players.matches if club in (m.home, m.away) and m.kickoff < now]
    if not ours:
        return [Person(f"{name}'s {ROLE_NAMES[s.role]}", s.role, *players.usual[s.role]) for s in FORMATIONS[DEFAULT]]
    last = max(ours, key=lambda m: m.kickoff)
    starters = [s for s in last.spells if s.on == 0 and s.side == ("home" if last.home == club else "away")]
    totals = defaultdict(lambda: np.zeros(3))
    for m in players.matches:
        for s in m.spells:
            totals[s.player] += (s.off - s.on, s.goals, s.assists)
    found = []
    for s in starters:
        n, goals, assists = totals[s.player]
        usual = players.usual[s.role]
        found.append(Person(s.name, s.role, float((90 * goals + SETTLED * usual[0]) / (n + SETTLED)), float((90 * assists + SETTLED * usual[1]) / (n + SETTLED))))
    return found


def conversion(styles: list[TeamMatch]) -> dict[str, float]:
    """The share of each kind of shot that goes in, steadied by twenty average shots."""
    tried, scored = Counter(), Counter()
    for t in styles:
        tried.update(t.kinds)
        scored.update(t.scored)
    usual = sum(scored.values()) / (sum(tried.values()) or 1) or 0.1
    return {k: (scored[k] + 20 * usual) / (tried[k] + 20) for k in KINDS}


def goal_times(players: Sheet) -> list[float]:
    return [minute for m in players.matches if m.league == "eng.1" for minute, _ in m.goals] or [45.0]
