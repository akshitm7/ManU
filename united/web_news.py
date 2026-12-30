"""The News page."""
from collections.abc import Callable
from datetime import datetime, timedelta
from itertools import groupby
from zoneinfo import ZoneInfo

from fastapi import FastAPI, Request

from united.config import TEAM
from united.names import match_names
from united.news import Story, about
from united.signings import CLUB
from united.store import Store

RECENT = timedelta(days=7)


def official(store: Store, now: datetime, n: int) -> list[Story]:
    return [s for s in store.stories(now - RECENT) if s.official][:n]


def stories_about(store: Store, now: datetime, code: int) -> list[Story]:
    squad = store.squad(TEAM)
    names = {t.player: t.name for t in store.targets() if t.club == CLUB}
    full = {c: names[k] for k, c in match_names(squad, names).items()}
    return [s for s in store.stories(now - 2 * RECENT) if code in about(s.title, squad, full)][:8]


def add_news_pages(app: FastAPI, store: Store, clock: Callable[[], datetime], show: Callable) -> None:
    @app.get("/news")
    def news(request: Request):
        now = clock()
        today = now.astimezone(ZoneInfo("Europe/London")).date()

        def day(s: Story) -> str:
            d = s.at.astimezone(ZoneInfo("Europe/London")).date()
            return {0: "Today", 1: "Yesterday"}.get((today - d).days, f"{d:%A} {d.day} {d:%B}")

        found = store.stories(now - RECENT)
        failed = store.snapshots("news_failed")
        return show(request, "news", official=official(store, now, 12), failed=failed[-1]["sources"] if failed else [],
                    days=[(name, list(group)) for name, group in groupby((s for s in found if not s.official), key=day)])
