"""The Team lab page."""
import json
from collections.abc import Callable
from dataclasses import asdict
from datetime import datetime
from threading import Lock

import numpy as np
from fastapi import FastAPI, HTTPException, Request
from pydantic import BaseModel, StrictInt

from united.config import MANAGER, TEAM
from united.domain import espn_name
from united.formations import FORMATIONS, ROLE_NAMES, arrange, related
from united.jobs import current_season, next_fixture
from united.lab import BadEleven, check, conversion, goal_times, last_line_up, people, rates, rivals, sheet, side
from united.lab_check import RESULT
from united.lineups import ROLES
from united.playout import play
from united.signings import CLUB, previous
from united.store import Store
from united.strength import Strengths, score_grid
from united.styles import style_of

FEW_MINUTES = 90  # below this a player counts as average for his position, and the page says so
MEASURES = [  # name, label, what it is measured in
    ("possession", "Possession", "%"), ("shots", "Shots a match", ""), ("long_balls", "Long balls per 100 passes", ""),
    ("crosses", "Crosses per 100 passes", ""), ("cross", "Shots from crosses", "share"), ("set piece", "Shots from set pieces", "share"),
    ("fast break", "Shots on the break", "share"), ("through ball", "Shots from through balls", "share"), ("long shot", "Shots from long range", "share")]


class Team(BaseModel):
    formation: str
    slots: list[StrictInt]


class TeamFor(Team):
    fixture: StrictInt  # the match the open page is about


def own_page(request: Request) -> None:
    """Refuse a request sent by another website open in the same browser."""
    origin = request.headers.get("origin")
    if origin and origin != f"http://{request.headers['host']}":
        raise HTTPException(403, "This request came from another site.")


def add_lab_pages(app: FastAPI, store: Store, clock: Callable[[], datetime], show: Callable, strengths: Callable[[], Strengths],
                  when: Callable, whole: Callable, percent: Callable) -> Callable[[Team], None]:
    """Returns the check that a saved line-up must pass."""
    held: dict = {}
    lock = Lock()

    def load():
        """The players and United's last line-up, read again only after an update."""
        now = clock()
        season = current_season(store, now)
        key = (season, *(store.job(j).last_success for j in ("fpl", "players", "past_players", "league_matches", "rosters", "styles")))
        with lock:
            if held.get("key") != key:
                players = sheet(store, now)
                held.update(key=key, players=players, last=last_line_up(store, players, now), 
                            styles=store.styles(season) or store.styles(previous(season)))
            return held["players"], held["last"], held["styles"]

    def upcoming():
        now = clock()
        fixtures = store.fixtures(current_season(store, now))
        return next_fixture([f for f in fixtures if f.kickoff is None or f.kickoff > now])

    def ready(fixture: int):
        players, last, styles = load()
        f = upcoming()
        if f and f.id != fixture:
            raise HTTPException(409, "This match has kicked off or moved. Reload the page to pick a team for the next one.")
        if not last or not f:
            raise HTTPException(409, "There is no line-up or no match to work with yet.")
        return players, last, styles, f

    def checked(team: Team, players) -> None:
        try:
            check(team.slots, team.formation, players)
        except BadEleven as e:
            raise HTTPException(422, str(e)) from e

    def check_team(team: Team) -> None:
        checked(team, load()[0])

    def goals(slots, formation, players, last, f) -> tuple[float, float, float]:
        """United's and the opponent's expected goals with this team, and the model's link between low scores."""
        s = strengths()
        lam, mu = s.rates(f.home, f.away)
        own, other = (lam, mu) if f.home == TEAM else (mu, lam)
        return *rates(side(slots, formation, players), side(last.played, last.formation, players), own, other), s.rho

    def odds(own: float, other: float, rho: float) -> dict:
        grid = score_grid(own, other, rho)
        return {"chances": whole((float(np.tril(grid, -1).sum()), float(np.trace(grid)), float(np.triu(grid, 1).sum()))),
                "goals": [round(own, 2), round(other, 2)]}

    @app.get("/lab")
    def lab(request: Request):
        season = current_season(store, clock())
        fixtures = store.fixtures(season)
        if not fixtures:
            return show(request, "loading")
        f = upcoming()
        if not f:
            return show(request, "lab", f=None, last=None)
        players, last, styles = load()
        if not last:
            return show(request, "lab", f=f, last=None)
        try:
            base, start = (odds(*goals(e, last.formation, players, last, f)) for e in (last.played, last.eleven))
        except HTTPException:
            return show(request, "loading")

        def note(p) -> str:
            if not p.available:
                return "Unavailable"
            if p.chance < 1:
                return f"{percent(p.chance)} likely to be fit"
            return "Hardly played, so treated as average" if p.minutes < FEW_MINUTES else ""

        listed = [{"code": p.code, "name": p.name, "role": p.role, "job": ROLE_NAMES[p.role], "available": p.available, "note": note(p),
                   "fits": [r for r in ROLES if r in p.roles or related(r, p.role)]} for p in players.values() if p.code > 0]
        listed.sort(key=lambda p: (list(ROLES).index(p["role"]), not p["available"], p["name"]))
        saved = next((c.lineup for c in store.calls(season) if c.fixture == f.id), None)
        name, since = MANAGER
        style, card = style_of(styles, CLUB, since), []
        if style:
            for key, label, unit in MEASURES:
                m = style.measures[key]
                text = (lambda v: f"{v:.0%}") if unit == "share" else (lambda v: f"{v:.0f}%") if unit else (lambda v: f"{v:.1f}")
                card.append({"label": label, "value": text(m.value), "league": text(m.league), "range": f"{text(m.low)} to {text(m.high)}",
                             "differs": not m.low <= m.league <= m.high})
        data = {"formations": {k: [asdict(s) for s in v] for k, v in FORMATIONS.items()}, "players": listed, "base": base, "start": start, "saved": saved,
                "last": {"formation": last.formation, "slots": last.eleven}, "jobs": ROLE_NAMES, "fixture": f.id, "home": f.home == TEAM}
        return show(request, "lab", f=f, last=last, data=data, when=when(f.kickoff), opponent=f.away if f.home == TEAM else f.home,
                    names={p.code: p.name for p in players.values()}, slots=FORMATIONS[last.formation], card=card, style=style,
                    manager=name, since=max(since, min(t.kickoff.date() for t in styles)) if styles else since, test=json.loads(RESULT.read_text(encoding="utf-8")))

    @app.post("/api/lab/arrange")
    def shape(team: Team, request: Request):
        own_page(request)
        players = load()[0]
        if team.formation not in FORMATIONS:
            raise HTTPException(422, "That formation is not offered.")
        if len(team.slots) != 11 or len(set(team.slots)) != 11 or not set(team.slots) <= players.keys():
            raise HTTPException(422, "A team needs eleven different players from the squad.")
        slots = arrange([players[c] for c in team.slots], team.formation)
        checked(Team(formation=team.formation, slots=slots), players)
        return {"slots": slots}

    @app.post("/api/lab/odds")
    def new_odds(team: TeamFor, request: Request):
        own_page(request)
        players, last, _, f = ready(team.fixture)
        checked(team, players)
        # The last line-up's odds go too, so both rows always come from the same version of the model.
        return {**odds(*goals(team.slots, team.formation, players, last, f)), "base": odds(*goals(last.played, last.formation, players, last, f))}

    @app.post("/api/lab/play")
    def play_match(team: TeamFor, request: Request):
        own_page(request)
        players, last, styles, f = ready(team.fixture)
        checked(team, players)
        if not styles:
            raise HTTPException(409, "Playing styles are still being measured. Try again in a few minutes.")
        own, other, rho = goals(team.slots, team.formation, players, last, f)
        opponent = f.away if f.home == TEAM else f.home
        club = espn_name(opponent)
        ours = (own, style_of(styles, CLUB, MANAGER[1]), people(team.slots, team.formation, players), TEAM)
        theirs = (other, style_of(styles, club, None), rivals(players, club, opponent, clock()), opponent)
        first, second = (ours, theirs) if f.home == TEAM else (theirs, ours)
        m = play(first[0], second[0], rho, (first[1], second[1]), (first[2], second[2]), (first[3], second[3]),
                 conversion(styles), goal_times(players), np.random.default_rng())
        return {"teams": [first[3], second[3]], **asdict(m)}

    return check_team
