"""The user's score predictions, against the model's."""
from dataclasses import dataclass
from datetime import datetime
from typing import TYPE_CHECKING

import numpy as np

from united.config import TEAM

if TYPE_CHECKING:
    from united.store import Store

Goals = tuple[int, int]  # home, away
EXACT, RESULT = 3, 1


class Closed(ValueError):
    """This match cannot be called."""


@dataclass(frozen=True)
class Call:
    season: str
    fixture: int
    goals: Goals
    model: Goals  # the model's call at the same moment, so both knew as much
    lineup: dict | None
    saved_at: datetime


def points(call: Goals, score: Goals) -> int:
    if tuple(call) == tuple(score):
        return EXACT
    return RESULT if np.sign(call[0] - call[1]) == np.sign(score[0] - score[1]) else 0


def best_call(grid: np.ndarray) -> Goals:
    """The score that earns the most points on average, from the chance of every score."""
    n = len(grid)
    margin = np.sign(np.subtract.outer(np.arange(n), np.arange(n)))
    result = sum(np.where(margin == s, grid[margin == s].sum(), 0) for s in (-1, 0, 1))
    home, away = np.unravel_index(np.argmax((EXACT - RESULT) * grid + RESULT * result), grid.shape)
    return int(home), int(away)


def save_call(store: "Store", season: str, fixture: int, goals: Goals, model: Goals, lineup: dict | None, now: datetime) -> None:
    f = next((f for f in store.fixtures(season) if f.id == fixture and TEAM in (f.home, f.away)), None)
    if not f:
        raise Closed("There is no such United match.")
    if f.finished or f.kickoff and now >= f.kickoff:
        raise Closed("Calls close at kick-off.")
    store.save_call(Call(season, fixture, goals, model, lineup, now))


def standings(store: "Store", season: str) -> dict:
    """Points so far, and every call with its match, newest first."""
    fixtures, rows = {f.id: f for f in store.fixtures(season)}, []
    for c in store.calls(season):
        f = fixtures.get(c.fixture)
        if f:
            score = (f.home_goals, f.away_goals) if f.finished else None
            rows.append({"call": c, "fixture": f, "score": score, "you": points(c.goals, score) if score else None,
                         "model": points(c.model, score) if score else None})
    rows.sort(key=lambda r: (r["fixture"].kickoff is None, r["fixture"].kickoff and r["fixture"].kickoff.timestamp()), reverse=True)
    done = [r for r in rows if r["score"]]
    return {"you": sum(r["you"] for r in done), "model": sum(r["model"] for r in done), "played": len(done), "rows": rows}
