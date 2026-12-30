"""The My calls page."""
from collections.abc import Callable
from datetime import datetime

from fastapi import FastAPI, HTTPException, Request
from pydantic import BaseModel, Field, StrictInt

from united.calls import Closed, best_call, save_call, standings
from united.jobs import current_season, next_fixture
from united.store import Store
from united.strength import Strengths, score_matrix
from united.web_lab import Team, own_page


class NewCall(BaseModel):
    fixture: StrictInt
    home: StrictInt = Field(ge=0, le=10)
    away: StrictInt = Field(ge=0, le=10)
    lineup: Team | None = None


def add_call_pages(app: FastAPI, store: Store, clock: Callable[[], datetime], show: Callable,
                   strengths: Callable[[], Strengths], when: Callable, check_team: Callable[[Team], None]) -> None:
    @app.get("/calls")
    def calls(request: Request):
        now = clock()
        season = current_season(store, now)
        fixtures = store.fixtures(season)
        if not fixtures:
            return show(request, "loading")
        # A match under way is closed, so the next one after it is offered.
        f = next_fixture([x for x in fixtures if x.kickoff is None or x.kickoff > now])
        found = standings(store, season)
        mine = next((r["call"] for r in found["rows"] if f and r["fixture"].id == f.id), None)
        return show(request, "calls", f=f, mine=mine, when=f and when(f.kickoff), **found)

    @app.post("/api/call")
    def call(new: NewCall, request: Request):
        own_page(request)
        now = clock()
        season = current_season(store, now)
        f = next((f for f in store.fixtures(season) if f.id == new.fixture), None)
        try:
            if not f:
                raise Closed("There is no such United match.")
            if new.lineup:
                check_team(new.lineup)
                lineup = new.lineup.model_dump()
            else:  # changing the score on this page keeps a line-up chosen in the lab
                lineup = next((c.lineup for c in store.calls(season) if c.fixture == f.id), None)
            save_call(store, season, f.id, (new.home, new.away), best_call(score_matrix(strengths(), f.home, f.away)), lineup, now)
        except Closed as e:
            raise HTTPException(409, str(e)) from e
        return {"saved": True}
