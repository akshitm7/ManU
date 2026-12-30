"""The pages. They read saved snapshots, so they open instantly and work offline."""
import json
from collections.abc import Callable
from datetime import datetime, timedelta
from pathlib import Path
from threading import Lock
from typing import Literal
from zoneinfo import ZoneInfo

from fastapi import FastAPI, HTTPException, Request
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from starlette.middleware.trustedhost import TrustedHostMiddleware

from united.config import TEAM
from united.domain import Fixture
from united.evaluate import BACKTEST, live_predictions, score
from united.forecast import BACKTEST as PLAYER_BACKTEST
from united.jobs import MODEL, SIMS, chances, current_season, history, next_fixture
from united.season import simulate, table
from united.store import Store
from united.strength import Strengths, fit
from united.lab_check import RESULT as LAB_CHECK
from united.web_calls import add_call_pages
from united.web_lab import add_lab_pages
from united.web_news import add_news_pages, official
from united.web_players import absences, add_player_pages
from united.web_signings import add_signing_pages, weakest
from united.value import BACKTEST as VALUE_BACKTEST

HERE = Path(__file__).parent
SOURCES = {"fpl": "Fixtures and results", "scores": "Live scores", "table": "Official table",
           "football_data": "Past results, odds and expected goals", "players": "Player stats",
           "past_players": "Past player stats", "news": "News", "league_matches": "Big five line-ups", "styles": "Playing styles", "rosters": "Big five squads",
           "player_stats": "Big five player stats"}
GOAL_NAMES = {"survival": "Survival", "top_half": "Top half", "top4": "Top four"}
OUT_OF_DATE = timedelta(hours=3)
LIVE_FOR = timedelta(minutes=10)


def percent(p: float, certain: bool = False) -> str:
    """Whole percentages, never claiming certainty while matches remain."""
    if certain:
        return f"{p:.0%}"
    if p < 0.01:
        return "<1%"
    return ">99%" if p > 0.99 else f"{p:.0%}"


def whole_percentages(probs: tuple[float, ...]) -> list[int]:
    """Round so the parts still add up to 100.

    Spare points go first to chances that would otherwise show as zero, then to the largest remainders.
    """
    parts = [100 * p for p in probs]
    shown = [int(p + 1e-9) for p in parts]
    order = sorted(range(len(parts)), key=lambda i: (shown[i] > 0, -round(parts[i] - shown[i], 9), -parts[i]))
    for i in order[:100 - sum(shown)]:
        shown[i] += 1
    return shown


def ago(then: datetime | None, now: datetime) -> str:
    if then is None:
        return "never"
    minutes = int((now - then).total_seconds() // 60)
    if minutes < 1:
        return "just now"
    for size, name in ((1440, "day"), (60, "hour"), (1, "minute")):
        if minutes >= size:
            n = minutes // size
            return f"{n} {name}{'s' if n > 1 else ''} ago"
    raise AssertionError("unreachable")


def when(t: datetime | None) -> str:
    if t is None:
        return "Date to be confirmed"
    uk, here = t.astimezone(ZoneInfo("Europe/London")), t.astimezone()
    text = f"{uk:%A} {uk.day} {uk:%B}, {uk:%H:%M} in the UK"
    if here.utcoffset() != uk.utcoffset():
        day = "" if here.date() == uk.date() else f" {here:%A}"
        text += f", {here:%H:%M}{day} for you"
    return text


def _opponent(f: Fixture) -> str:
    return f.away if f.home == TEAM else f.home


def _for_united(f: Fixture, values: dict) -> dict:
    """Re-key home/draw/away values as win/draw/lose for United."""
    win, lose = ("H", "A") if f.home == TEAM else ("A", "H")
    return {"Win": values.get(win), "Draw": values.get("D"), "Lose": values.get(lose)}


def _live(store: Store, now: datetime) -> dict | None:
    """The score of United's next fixture while it is on. Once the result is in, the page moves to the next match."""
    f = next_fixture(store.fixtures(current_season(store, now)))
    latest = store.snapshots("scores")
    if not f or not latest or now - datetime.fromisoformat(latest[-1]["made_at"]) > LIVE_FOR:
        return None
    return next((m for m in latest[-1]["matches"] if (m["home"], m["away"]) == (f.home, f.away) and m["state"] != "pre"), None)


def _recent(store: Store, season: str, fixtures: list[Fixture]) -> list[dict]:
    xg = {(m.home, m.away): (m.home_xg, m.away_xg) for m in store.matches()
          if m.division == "E0" and m.season == season and m.home_xg is not None}
    ours = sorted((f for f in fixtures if f.finished and TEAM in (f.home, f.away) and f.kickoff),
                  key=lambda f: f.kickoff, reverse=True)[:5]
    rows = []
    for f in ours:
        home = f.home == TEAM
        ordered = lambda pair: pair if home else pair[::-1]
        scored, conceded = ordered((f.home_goals, f.away_goals))
        rows.append({"opponent": _opponent(f), "venue": "home" if home else "away",
                     "score": f"{scored}–{conceded}",
                     "result": "Won" if scored > conceded else "Drew" if scored == conceded else "Lost",
                     "xg": ordered(xg[f.home, f.away]) if (f.home, f.away) in xg else None})
    return rows


def _chart(points: list[dict], goal: str) -> dict:
    """Line-chart geometry on a 320 by 130 canvas, with labels on the left. The scale is always 0 to 100%."""
    step = 272 / max(len(points) - 1, 1)
    dots = [{"x": round(38 + i * step, 1), "y": round(118 - 106 * p["chances"][goal], 1),
             "text": percent(p["chances"][goal]), "after": p["played"], "real": not p["reconstructed"]}
            for i, p in enumerate(points)]
    return {"name": GOAL_NAMES[goal], "dots": dots, "now": dots[-1]["text"],
            "line": " ".join(f"{d['x']},{d['y']}" for d in dots)}


def create_app(store: Store, clock: Callable[[], datetime]) -> FastAPI:
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"])
    app.mount("/static", StaticFiles(directory=HERE / "static"), name="static")
    pages = Jinja2Templates(HERE / "templates")
    pages.env.filters["percent"] = percent
    pages.env.filters["ago"] = lambda t: ago(t, clock())
    fitted: dict = {}
    lock, fitting = Lock(), Lock()

    def odds_snapshots() -> list[dict]:
        season = current_season(store, clock())
        found = [s for s in store.snapshots("odds") if s["season"] == season]
        return sorted(found, key=lambda s: (s["as_of"], s["id"]))

    def newest() -> int | None:
        """The version of the odds. A page showing an older one reloads itself."""
        return max((s["id"] for s in odds_snapshots() if not s["reconstructed"]), default=None)

    def strengths() -> Strengths:
        """The model behind the odds now shown, fitted once per version."""
        if newest() is None:
            raise HTTPException(409, "The odds are not ready yet.")
        with fitting:
            if fitted.get("id") != newest() or "strengths" not in fitted:
                found = next(s for s in odds_snapshots() if s["id"] == newest())
                # As of that moment, so these agree exactly with the odds on show.
                fitted.update(id=found["id"], strengths=fit(history(store, found["season"]), datetime.fromisoformat(found["as_of"]), MODEL))
            return fitted["strengths"]

    def show(request: Request, name: str, **values):
        now = clock()
        states = [{"name": label, "ago": ago(store.job(k).last_success, now), "error": store.job(k).error}
                  for k, label in SOURCES.items()]
        updated = store.job("fpl").last_success
        base = {"sources": states, "updated": ago(updated, now), "page": name, "snapshot": newest(),
                "old": bool(updated and now - updated > OUT_OF_DATE)}
        return pages.TemplateResponse(request, f"{name}.html", base | values)

    @app.get("/")
    def home(request: Request):
        odds = [s for s in odds_snapshots() if not s["reconstructed"]]
        if not odds:
            return show(request, "loading")
        now, latest = clock(), odds[-1]
        season = latest["season"]
        fixtures = store.fixtures(season)
        rows = table(fixtures, store.deductions(season))
        f = next_fixture(fixtures)
        match = None
        if f:
            probs = latest["match_probs"].get(str(f.id))
            swing = latest["next"]["swing"] if latest["next"] and latest["next"]["id"] == f.id else {}
            match = {"opponent": _opponent(f), "venue": "at home" if f.home == TEAM else "away", "when": when(f.kickoff),
                     "probs": _for_united(f, dict(zip("HDA", zip(probs, whole_percentages(probs))))) if probs else None,
                     "swing": _for_united(f, swing) if swing else None}
        finishes = latest["positions"][TEAM]
        ladder = [{"place": i + 1, "row": r, "chance": finishes[i], "width": 100 * finishes[i] / max(finishes)}
                  for i, r in enumerate(rows)]
        place = next(i for i, r in enumerate(rows, 1) if r.team == TEAM)
        return show(request, "home", match=match, live=_live(store, now), ladder=ladder, latest=latest, team=TEAM,
                    place=place, points=rows[place - 1].points, over=not any(not x.finished for x in fixtures),
                    goals=GOAL_NAMES, out=absences(store), weak=weakest(store), stories=official(store, now, 2), recent=_recent(store, season, fixtures))

    @app.get("/odds")
    def season_odds(request: Request):
        points = odds_snapshots()
        live = [s for s in points if not s["reconstructed"]]
        if not live:
            return show(request, "loading")
        latest = live[-1]
        # One point per match played: the newest live snapshot replaces earlier ones for the same count.
        by_played = {p["played"]: p for p in points}
        fixtures = store.fixtures(latest["season"])
        ours = sorted((f for f in fixtures if not f.finished and TEAM in (f.home, f.away)),
                      key=lambda f: (f.kickoff is None, f.kickoff and f.kickoff.timestamp()))
        picks = [{"id": f.id, "opponent": _opponent(f), "venue": "home" if f.home == TEAM else "away",
                  "codes": {name: code for code, name in
                            zip("HDA", ("Win", "Draw", "Lose") if f.home == TEAM else ("Lose", "Draw", "Win"))}}
                 for f in ours]
        rows = table(fixtures, store.deductions(latest["season"]))
        everyone = [{"team": r.team, "points": latest["expected_points"][r.team],
                     "positions": latest["positions"][r.team]} for r in rows]
        everyone.sort(key=lambda r: -r["points"])
        return show(request, "odds", latest=latest, picks=picks, everyone=everyone, team=TEAM, goals=GOAL_NAMES,
                    charts=[_chart([by_played[k] for k in sorted(by_played)], g) for g in GOAL_NAMES],
                    over=not any(not f.finished for f in fixtures))

    @app.get("/accuracy")
    def accuracy(request: Request):
        preds = live_predictions(store)
        return show(request, "accuracy", lab=json.loads(LAB_CHECK.read_text(encoding="utf-8")), value=json.loads(VALUE_BACKTEST.read_text(encoding="utf-8"))["held_out"],
                    ratings=json.loads(PLAYER_BACKTEST.read_text(encoding="utf-8")),
                    backtest=json.loads(BACKTEST.read_text(encoding="utf-8")),
                    live=score(preds), waiting=len(store.snapshots("prediction")) - len(preds))

    @app.get("/api/state")
    def state():
        return {"app": "united", "snapshot": newest(), "live": _live(store, clock())}

    @app.post("/api/what-if")
    def what_if(picks: dict[int, Literal["H", "D", "A"]]):
        season = current_season(store, clock())
        fixtures = store.fixtures(season)
        if not picks.keys() <= {f.id for f in fixtures if not f.finished}:
            raise HTTPException(422, "Only matches that have not been played can be changed.")
        version = newest()
        if version is None:
            raise HTTPException(409, "The odds are not ready yet.")
        with lock:
            sim = simulate(strengths(), fixtures, store.deductions(season), SIMS, fixed=picks)
        result = chances(sim)
        return {"chances": result, "text": {k: percent(v) for k, v in result.items()},
                "points": float(sim.points[:, sim.teams.index(TEAM)].mean())}

    add_player_pages(app, store, clock, show)
    add_signing_pages(app, store, clock, show)
    add_news_pages(app, store, clock, show)
    check_team = add_lab_pages(app, store, clock, show, strengths, when, whole_percentages, percent)
    add_call_pages(app, store, clock, show, strengths, when, check_team)
    return app
