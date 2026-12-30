"""Where United are weakest, and who would help most."""
import unicodedata
from collections import Counter, defaultdict
from collections.abc import Collection
from dataclasses import asdict, dataclass, field

import numpy as np

from united.lineups import LEAGUES, ROLES, LeagueMatch, Target
from united.players import SquadPlayer

CLUB = "Manchester United"
WEAKEST, PER_ROLE, PICKS = 3, 2, 5


@dataclass(frozen=True)
class Rules:
    """Who counts as a realistic signing."""
    ages: tuple[int, int] = (18, 28)
    minutes: float = 900  # in league matches since the start of last season
    this_season: float = 450
    top_clubs: bool = False  # whether to include clubs in their league's top four


RULES = {"realistic": Rules(), "everyone": Rules(top_clubs=True)}


@dataclass
class Record:
    """A player's league matches since the start of last season."""
    name: str
    club: str = ""  # where he last played
    league: str = ""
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
    score: float | None  # United's regulars there, 0 to 100, weighted by minutes; None without one
    middle: float  # the middle Premier League club
    players: list[tuple[str, int]]  # United's, with this season's minutes there

    @property
    def gap(self) -> float:
        return 0.0 if self.score is None else self.score - self.middle


@dataclass(frozen=True)
class Pick:
    player: str
    name: str
    club: str
    league: str
    age: int
    role: str
    minutes: int
    score: float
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
            r.league = m.league
            r.clubs.add(r.club)
            r.leagues.add(m.league)
            r.minutes += s.off - s.on
            r.roles[s.role] += s.off - s.on
            if m.season == season:
                r.minutes_this_season += s.off - s.on
    return found


def weak_roles(records: dict[str, Record], scores: dict[str, float]) -> list[Weakness]:
    """Every role, worst first: United's regulars against those of the middle Premier League club."""
    found = []
    for role in ROLES:
        clubs: dict[str, list[tuple[float, float]]] = defaultdict(list)
        ours = []
        for p, r in records.items():
            if r.league == "eng.1" and r.minutes_this_season and r.role == role:
                if r.club == CLUB:
                    ours.append((r.name, round(r.minutes_this_season)))
                if p in scores:
                    clubs[r.club].append((scores[p], r.minutes_this_season))
        average = {c: sum(v * n for v, n in x) / sum(n for _, n in x) for c, x in clubs.items()}
        score = average.pop(CLUB, None)
        if average:
            found.append(Weakness(role, score, float(np.median(list(average.values()))), sorted(ours, key=lambda x: -x[1])[:3]))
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


def _confidence(r: Record) -> str:
    """Never high: these numbers describe players, and have not been shown to predict results."""
    return "medium" if r.role in ("CM", "AM", "W", "ST") and r.minutes >= 1800 else "low"


def shortlist(weak: list[Weakness], records: dict[str, Record], scores: dict[str, float], targets: list[Target],
              top: set[str], rules: Rules, loans: Collection[str]) -> list[Pick]:
    """The best few realistic players for United's weakest roles. Biggest improvement on United's own first."""
    # Without a United regular to beat, a signing should at least beat the middle Premier League club.
    ours = {w.role: w.middle if w.score is None else w.score for w in weak[:WEAKEST]}
    found = []
    for t in targets:
        r = records.get(t.player)
        if not r or t.player not in scores or t.player in loans or CLUB in r.clubs or t.club == CLUB or r.role not in ours:
            continue
        if (t.age is None or not rules.ages[0] <= t.age <= rules.ages[1] or r.minutes < rules.minutes
                or r.minutes_this_season < rules.this_season or (t.club in top and not rules.top_clubs)):
            continue
        if scores[t.player] > ours[r.role]:
            found.append(Pick(t.player, t.name, t.club, t.league, t.age, r.role, round(r.minutes), scores[t.player],
                              _confidence(r), "eng.1" not in r.leagues))
    found.sort(key=lambda p: (ours[p.role] - p.score, p.name))
    picks, used = [], Counter()
    for p in found:
        if used[p.role] < PER_ROLE and len(picks) < PICKS:
            used[p.role] += 1
            picks.append(p)
    return picks


def report(matches: list[LeagueMatch], season: str, stats: dict, targets: list[Target], squad: list[SquadPlayer]) -> dict:
    """Everything the Signings page shows."""
    from united.evidence import scores, story  # evidence compares players using the records made here
    records = find_records(matches, season)
    marks = scores(stats, records)
    weak, top, loans = weak_roles(records, marks), top_clubs(matches, season), on_loan(squad, targets)
    return {
        "season": season, "compared": len(marks),
        "roles": [{**asdict(w), "name": ROLES[w.role], "gap": w.gap} for w in weak],
        "lists": {name: [{**asdict(p), "key": p.role, "league": LEAGUES[p.league], **story(p.player, p.role, stats, records)}
                         for p in shortlist(weak, records, marks, targets, top, rules, loans)] for name, rules in RULES.items()}}
