"""The player pages."""
from collections.abc import Callable
from datetime import datetime
from zoneinfo import ZoneInfo

from fastapi import FastAPI, HTTPException, Request

from united.availability import missing_share
from united.config import TEAM
from united.domain import Fixture
from united.forecast import Expected, reasons
from united.jobs import current_season, next_fixture
from united.players import PlayerMatch, SquadPlayer
from united.ratings import Scale, rate
from united.store import Store
from united.web_news import stories_about

POSITIONS = {"GK": "Goalkeeper", "DEF": "Defender", "MID": "Midfielder", "FWD": "Forward"}


def opponent_of(f: Fixture) -> str:
    return f.away if f.home == TEAM else f.home


def absences(store: Store) -> list[dict]:
    """United players who are out or doubtful, surest absences first."""
    found = [p for p in store.squad(TEAM) if p.status != "u" and p.chance < 1]
    return [{"code": p.code, "name": p.name, "chance": p.chance, "news": p.news, "since": _day(p.news_at)}
            for p in sorted(found, key=lambda p: (p.chance, p.name))]


def _day(t: datetime | None) -> str:
    if t is None:
        return ""
    uk = t.astimezone(ZoneInfo("Europe/London"))
    return f"{uk.day} {uk:%B}"


def _place(rating: float) -> float:
    """Where a rating sits along a 3 to 10 scale, in percent."""
    return round(min(max((rating - 3) / 7 * 100, 0), 100), 1)


def add_player_pages(app: FastAPI, store: Store, clock: Callable[[], datetime], show: Callable) -> None:
    cached: dict = {}

    def scale(season: str) -> Scale:
        """Normal scores for this season, worked out again when new player numbers arrive."""
        weeks = store.snapshots("gameweeks")
        key = (season, weeks[-1]["made_at"] if weeks else None, store.player_seasons())
        if cached.get("key") != key:
            before = f"{int(season[:2]) - 1:02d}{season[:2]}"
            cached.update(key=key, scale=Scale.from_matches(store.player_matches(season) + store.player_matches(before)))
        return cached["scale"]

    def review(m: PlayerMatch, f: Fixture, forecast: dict | None, marks: Scale) -> dict:
        saved = forecast and forecast["players"].get(str(m.code))
        e = Expected(**saved) if saved else None
        actual = rate(m, marks)
        home = f.home == TEAM
        scored, conceded = (f.home_goals, f.away_goals) if home else (f.away_goals, f.home_goals)
        return {"code": m.code, "name": m.name, "minutes": m.minutes, "actual": actual, "expected": e,
                "gap": actual - e.rating if e and actual is not None else None,
                "reasons": reasons(m, e, actual) if e and actual is not None else [],
                "reconstructed": bool(forecast and forecast["reconstructed"]), "opponent": opponent_of(f),
                "venue": "home" if home else "away", "score": f"{scored}–{conceded}"}

    def played(season: str) -> list[Fixture]:
        return sorted((f for f in store.fixtures(season) if f.finished and f.kickoff and TEAM in (f.home, f.away)),
                      key=lambda f: f.kickoff)

    @app.get("/players")
    def players(request: Request):
        season = current_season(store, clock())
        squad = {p.code: p for p in store.squad(TEAM) if p.status != "u"}
        rows = store.player_matches(season, TEAM)
        if not squad:
            return show(request, "loading")
        upcoming, saved = next_fixture(store.fixtures(season)), store.snapshots("next_forecast")
        expected = []
        if upcoming and saved and saved[-1]["fixture"] == upcoming.id:
            for code, e in saved[-1]["players"].items():
                p: SquadPlayer | None = squad.get(int(code))
                if p and p.chance > 0:
                    expected.append({"player": p, "position": POSITIONS[p.position], "e": Expected(**e),
                                     "low": _place(e["low"]), "high": _place(e["high"]), "at": _place(e["rating"])})
            expected.sort(key=lambda r: -r["e"].rating)
        forecasts = {f["fixture"]: f for f in store.snapshots("forecast") if f["season"] == season}
        marks, last, reviews = scale(season), None, []
        for f in reversed(played(season)):
            ours = [m for m in rows if m.kickoff == f.kickoff]
            if ours:
                last = f
                reviews = [review(m, f, forecasts.get(f.id), marks) for m in ours]
                reviews.sort(key=lambda r: (r["gap"] is None, -abs(r["gap"] or 0)))
                break
        featured = {m.code for m in rows} or set(squad)  # before the first match, nobody is singled out
        return show(request, "players", upcoming=upcoming and {
            "opponent": opponent_of(upcoming), "venue": "at home" if upcoming.home == TEAM else "away"},
            groups=[[r for r in expected if (r["player"].code in featured) == yes] for yes in (True, False)], out=absences(store), reviews=reviews, last=last and opponent_of(last),
            missing=missing_share(store.squad(TEAM), rows, TEAM, clock()))

    @app.get("/players/{code}")
    def player(request: Request, code: int):
        season = current_season(store, clock())
        rows = {m.kickoff: m for m in store.player_matches(season, TEAM) if m.code == code}
        person = next((p for p in store.squad(TEAM) if p.code == code), None)
        if not person and not rows:
            raise HTTPException(404, "There is no United player here.")
        forecasts = {f["fixture"]: f for f in store.snapshots("forecast") if f["season"] == season}
        marks = scale(season)
        matches = [review(rows[f.kickoff], f, forecasts.get(f.id), marks) for f in played(season) if f.kickoff in rows]
        rated = [m for m in matches if m["actual"] is not None]
        step = 272 / max(len(rated) - 1, 1)
        spot = lambda i, r: {"x": round(38 + i * step, 1), "y": round(118 - 1.06 * _place(r), 1)}
        dots = [{**spot(i, m["actual"]), "text": f"{m['actual']:.1f} v {m['opponent']}" +
                 (f", expected {m['expected'].rating:.1f}" if m["expected"] else "")} for i, m in enumerate(rated)]
        line = " ".join("{x},{y}".format(**spot(i, m["expected"].rating)) for i, m in enumerate(rated) if m["expected"])
        latest = person or next(reversed(rows.values()))
        return show(request, "player", who=latest.name, position=POSITIONS[latest.position], person=person,
                    since=_day(person.news_at) if person else "", matches=matches[::-1], rated=rated,
                    stories=stories_about(store, clock(), code) if person else [], dots=dots, line=line,
                    average=sum(m["actual"] for m in rated) / len(rated) if rated else None,
                    best=max(rated, key=lambda m: m["actual"], default=None),
                    worst=min(rated, key=lambda m: m["actual"], default=None))
