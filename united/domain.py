"""Shared types and club names. Canonical club names are football-data.co.uk's."""
from dataclasses import dataclass
from datetime import datetime


@dataclass(frozen=True)
class Match:
    division: str
    season: str
    date: datetime
    home: str
    away: str
    home_goals: int | None
    away_goals: int | None
    home_xg: float | None = None
    away_xg: float | None = None
    odds: tuple[float, float, float] | None = None


@dataclass(frozen=True)
class Fixture:
    id: int
    kickoff: datetime | None
    home: str
    away: str
    home_goals: int | None
    away_goals: int | None
    finished: bool


class UnknownTeam(ValueError):
    """A source used a club name we cannot match."""


# canonical: (FPL name, ESPN name)
_CLUBS = {
    "Arsenal": ("Arsenal", "Arsenal"),
    "Aston Villa": ("Aston Villa", "Aston Villa"),
    "Bournemouth": ("Bournemouth", "AFC Bournemouth"),
    "Brentford": ("Brentford", "Brentford"),
    "Brighton": ("Brighton", "Brighton & Hove Albion"),
    "Chelsea": ("Chelsea", "Chelsea"),
    "Coventry": ("Coventry City", "Coventry City"),
    "Crystal Palace": ("Crystal Palace", "Crystal Palace"),
    "Everton": ("Everton", "Everton"),
    "Fulham": ("Fulham", "Fulham"),
    "Hull": ("Hull City", "Hull City"),
    "Ipswich": ("Ipswich Town", "Ipswich Town"),
    "Leeds": ("Leeds", "Leeds United"),
    "Liverpool": ("Liverpool", "Liverpool"),
    "Man City": ("Man City", "Manchester City"),
    "Man United": ("Man Utd", "Manchester United"),
    "Newcastle": ("Newcastle", "Newcastle United"),
    "Nott'm Forest": ("Nott'm Forest", "Nottingham Forest"),
    "Sunderland": ("Sunderland", "Sunderland"),
    "Tottenham": ("Spurs", "Tottenham Hotspur"),
}
CLUBS = frozenset(_CLUBS)
_LOOKUP = {
    "fpl": {fpl: name for name, (fpl, _) in _CLUBS.items()},
    "espn": {espn: name for name, (_, espn) in _CLUBS.items()},
}


def canonical(source: str, name: str) -> str:
    try:
        return _LOOKUP[source][name]
    except KeyError:
        raise UnknownTeam(f"{source} sent an unknown club: {name}") from None


def espn_name(name: str) -> str:
    return _CLUBS[name][1]


def past_club(name: str) -> str:
    """FPL's name for a club in an earlier season. Clubs since relegated already match, bar one."""
    return "Sheffield United" if name == "Sheffield Utd" else _LOOKUP["fpl"].get(name, name)
