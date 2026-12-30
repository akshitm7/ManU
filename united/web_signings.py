"""The Signings page."""
from collections.abc import Callable
from datetime import datetime

from fastapi import FastAPI, Request

from united.jobs import collected, current_season
from united.store import Store

_WIDEST = 38  # percent of the chart's width for the biggest gap, leaving room for its label


def weakest(store: Store) -> dict | None:
    """The role most in need, for the first page."""
    saved = store.snapshots("signings")
    roles = saved[-1]["roles"] if saved else []
    return {**roles[0], "pick": (saved[-1]["lists"]["realistic"] or [None])[0]} if roles and roles[0]["gap"] < 0 else None


def plural(role: str) -> str:
    return role.lower() + "s"


def add_signing_pages(app: FastAPI, store: Store, clock: Callable[[], datetime], show: Callable) -> None:
    @app.get("/signings")
    def signings(request: Request, top: bool = False):
        saved = store.snapshots("signings")
        if not saved or not saved[-1]["roles"]:
            held, total = collected(store, clock())
            return show(request, "signings", data=None, held=held, total=total)
        data = saved[-1]
        widest = max(abs(r["gap"]) for r in data["roles"]) or 1
        rows = [{**r, "width": round(_WIDEST * abs(r["gap"]) / widest, 1)} for r in data["roles"]]
        old = data["season"] if data["season"] != current_season(store, clock()) else None
        unfilled = [r["name"].lower() for r in data["roles"] if r["score"] is None]
        return show(request, "signings", data=data, old=old and f"20{old[:2]}/{old[2:]}", unfilled=unfilled, rows=rows, top=top, picks=data["lists"]["everyone" if top else "realistic"],
                    ours={r["role"]: r for r in data["roles"]}, plural=plural)
