"""The My calls page."""
from collections.abc import Callable
from datetime import datetime

from fastapi import FastAPI, HTTPException, Request
from pydantic import BaseModel, Field, StrictInt

from united.calls import Closed, best_call, save_call, standings
from united.jobs import current_season, next_fixture
from united.store import Store
from united.strength import Strengths, score_matrix


class NewCall(BaseModel):
    fixture: StrictInt
    home: StrictInt = Field(ge=0, le=10)
    away: StrictInt = Field(ge=0, le=10)


def own_page(request: Request) -> None:
    """Refuse a request sent by another website open in the same browser."""
    origin = request.headers.get("origin")
    if origin and origin != f"http://{request.headers['host']}":
        raise HTTPException(403, "This request came from another site.")


def add_call_pages(app: FastAPI, store: Store, clock: Callable[[], datetime], show: Callable,
                   strengths: Callable[[], Strengths], when: Callable) -> None:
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
            save_call(store, season, f.id, (new.home, new.away), best_call(score_matrix(strengths(), f.home, f.away)), None, now)
        except Closed as e:
            raise HTTPException(409, str(e)) from e
        return {"saved": True}
