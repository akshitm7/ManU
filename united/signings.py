"""Where United are weakest, and who would help most."""
import unicodedata
from collections import Counter, defaultdict
from collections.abc import Collection
from dataclasses import dataclass, field, replace

import numpy as np

from united.domain import Fixture
from united.lineups import ROLES, LeagueMatch, Target
from united.players import SquadPlayer
from united.season import simulate
from united.strength import _FIRST, Strengths, outcome_probs
from united.value import Value, confidence

CLUB = "Manchester United"
SHARE = 0.8  # of the minutes in his role a signing is assumed to play
SLOTS = {"GK": 1, "RB": 1, "CB": 2, "LB": 1, "CM": 3, "W": 2, "ST": 1}  # in a typical line-up
GOALS = 1.4  # a typical team's goals in a match, to turn log effects into goals
WEAKEST, PER_ROLE, PICKS = 3, 2, 5
_80_PERCENT = 1.28


@dataclass(frozen=True)
class Rules:
    """Who counts as a realistic signing."""
    ages: tuple[int, int] = (18, 28)
    minutes: float = 900  # in league matches since the start of last season
    this_season: float = 450
    top_clubs: bool = False  # whether to include clubs in their league's top four


@dataclass
class Record:
    """A player's league matches since the start of last season."""
    name: str
    club: str = ""
    minutes: float = 0.0
    minutes_this_season: float = 0.0
    roles: Counter = field(default_factory=Counter)
    leagues: set[str] = field(default_factory=set)
    clubs: set[str] = field(default_factory=set)

    @property
    def role(self) -> str:
        return self.roles.most_common(1)[0][0]


@dataclass(frozen=True)
class Weakness:
    role: str
    gap: float  # goals a match against the middle Premier League club; negative is worse
    players: list[tuple[str, float]]  # United's, with this season's minutes there
    attack: float
    defence: float
    error: float


@dataclass(frozen=True)
class Pick:
    player: str
    name: str
    club: str
    league: str
    age: int
    role: str
    minutes: int
    points: float  # over 38 matches
    low: float
    high: float
    survival: float  # this season, if he started from the next match
    confidence: str
    new_to_england: bool


def _previous(season: str) -> str:
    return f"{int(season[:2]) - 1:02d}{season[:2]}"


def find_records(matches: list[LeagueMatch], season: str) -> dict[str, Record]:
    found: dict[str, Record] = {}
    for m in matches:
        if m.season not in (season, _previous(season)):
            continue
        for s in m.spells:
            r = found.setdefault(s.player, Record(s.name))
            r.club = m.home if s.side == "home" else m.away
            r.clubs.add(r.club)
            r.leagues.add(m.league)
            r.minutes += s.off - s.on
            r.roles[s.role] += s.off - s.on
            if m.season == season:
                r.minutes_this_season += s.off - s.on
    return found


def weak_roles(matches: list[LeagueMatch], values: dict[str, Value], season: str) -> list[Weakness]:
    """Every role, worst first, by who has actually played there this season."""
    minutes: dict[tuple[str, str], Counter] = defaultdict(Counter)
    names = {}
    for m in matches:
        if m.season == season and m.league == "eng.1":
            for s in m.spells:
                minutes[s.role, m.home if s.side == "home" else m.away][s.player] += s.off - s.on
                names[s.player] = s.name

    def average(played: Counter, part: str) -> float:
        return sum(n * getattr(values[p], part) for p, n in played.items() if p in values) / max(sum(played.values()), 1e-9)

    found = []
    for role in ROLES:
        clubs = {c: played for (r, c), played in minutes.items() if r == role}
        ours = clubs.pop(CLUB, None)
        if not ours or not clubs:
            continue
        attack, defence = average(ours, "attack"), average(ours, "defence")
        middle = float(np.median([average(p, "attack") + average(p, "defence") for p in clubs.values()]))
        share = np.array([n for n in ours.values()]) / sum(ours.values())
        errors = np.array([[values[p].attack_error, values[p].defence_error] if p in values else [0, 0] for p in ours])
        found.append(Weakness(role, GOALS * SLOTS[role] * (attack + defence - middle),
                              [(names[p], n) for p, n in ours.most_common(4)], attack, defence,
                              float(np.sqrt((share[:, None] ** 2 * errors ** 2).sum()))))
    return sorted(found, key=lambda w: w.gap)


def top_clubs(matches: list[LeagueMatch], season: str) -> set[str]:
    """The four clubs leading each league now."""
    points: dict[str, Counter] = defaultdict(Counter)
    for m in matches:
        if m.season == season:
            margin = sum(1 if side == "home" else -1 for _, side in m.goals)
            for club, gap in ((m.home, margin), (m.away, -margin)):
                # Goal difference only separates clubs level on points.
                points[m.league][club] += (3 if gap > 0 else gap == 0) + gap / 1000
    return {c for clubs in points.values() for c, _ in clubs.most_common(4)}


def _plain(name: str) -> str:
    text = unicodedata.normalize("NFKD", name.replace("ø", "o").replace("Ø", "O"))
    return "".join(c for c in text if not unicodedata.combining(c)).lower()


def on_loan(squad: list[SquadPlayer], targets: list[Target]) -> set[str]:
    """United players away on loan, found by name and by the club their news mentions."""
    away = [(_plain(p.name).split(".")[-1], _plain(p.news)) for p in squad if p.status == "u" and "loan" in p.news.lower()]
    return {t.player for t in targets for name, news in away
            if _plain(t.name).endswith(name) and any(w in news for w in _plain(t.club).split() if len(w) >= 4)}


class Impact:
    """What a change in a club's strength is worth, using the season model."""

    def __init__(self, s: Strengths, fixtures: list[Fixture], deductions: dict[str, int], team: str, sims: int = 20000):
        self.s, self.fixtures, self.deductions, self.team, self.sims = s, fixtures, deductions, team, sims
        self.others = sorted({f.home for f in fixtures} - {team})
        self.base = self._expected(s)

    def shifted(self, attack: float, defence: float) -> Strengths:
        params, i = self.s.params.copy(), self.s.teams.index(self.team)
        params[_FIRST + i] += attack
        params[_FIRST + len(self.s.teams) + i] += defence
        return replace(self.s, params=params)

    def _expected(self, s: Strengths) -> float:
        """Average points from playing every other club home and away. Exact, so there is no luck to average out."""
        total = 0.0
        for other in self.others:
            win, draw, _ = outcome_probs(s, self.team, other)
            _, away_draw, away_win = outcome_probs(s, other, self.team)
            total += 3 * (win + away_win) + draw + away_draw
        return total

    def points(self, attack: float, defence: float) -> float:
        return self._expected(self.shifted(attack, defence)) - self.base

    def survival(self, attack: float, defence: float) -> float:
        sim = simulate(self.shifted(attack, defence), self.fixtures, self.deductions, self.sims)
        return sim.prob(self.team, 1, 17)


def shortlist(weak: list[Weakness], records: dict[str, Record], values: dict[str, Value], targets: list[Target], impact,
              top: set[str], rules: Rules, loans: Collection[str]) -> list[Pick]:
    """The best few realistic players for United's weakest roles, by points added."""
    roles = {w.role: w for w in weak[:WEAKEST]}
    found = []
    for t in targets:
        r, v = records.get(t.player), values.get(t.player)
        if not r or not v or t.player in loans or CLUB in r.clubs or t.club == CLUB or r.role not in roles:
            continue
        if (t.age is None or not rules.ages[0] <= t.age <= rules.ages[1] or r.minutes < rules.minutes
                or r.minutes_this_season < rules.this_season or (t.club in top and not rules.top_clubs)):
            continue
        w = roles[r.role]
        attack, defence = SHARE * (v.attack - w.attack), SHARE * (v.defence - w.defence)
        points = impact.points(attack, defence)
        # The spread of points that comes from not knowing either player exactly.
        slope = [(impact.points(attack + a, defence + d) - points) / 0.01 for a, d in ((0.01, 0), (0, 0.01))]
        spread = SHARE * _80_PERCENT * float(np.sqrt(
            (slope[0] * v.attack_error) ** 2 + (slope[1] * v.defence_error) ** 2 + (np.mean(slope) * w.error) ** 2))
        if points > 1e-9:
            found.append((points, spread, attack, defence, t, r, v))
    found.sort(key=lambda x: -x[0])
    picks, used = [], Counter()
    for points, spread, attack, defence, t, r, v in found:
        if len(picks) == PICKS:
            break
        if used[r.role] == PER_ROLE:
            continue
        used[r.role] += 1
        picks.append(Pick(t.player, t.name, t.club, t.league, t.age, r.role, round(r.minutes), points, points - spread,
                          points + spread, impact.survival(attack, defence), confidence(v), "eng.1" not in r.leagues))
    return picks
