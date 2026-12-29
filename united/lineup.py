"""Saves what each United player was expected to do, before the match whenever the app was running."""
from collections.abc import Callable
from dataclasses import asdict
from datetime import datetime, timedelta

from united.config import TEAM
from united.domain import Fixture
from united.forecast import expect, forms
from united.players import PlayerMatch
from united.ratings import Scale
from united.store import Store
from united.strength import Strengths


def _forecast(f: Fixture, players: dict[int, str], rows: list[PlayerMatch], scale: Scale, before: datetime,
              strengths: Strengths) -> dict:
    """players maps code to position."""
    home = f.home == TEAM
    lam, mu = strengths.rates(f.home, f.away)
    form = forms([m for m in rows if m.code in players], scale, before)
    return {str(code): asdict(expect(form[code], position, home, *((lam, mu) if home else (mu, lam))))
            for code, position in players.items()}


def update_forecasts(store: Store, now: datetime, season: str, upcoming: Fixture | None, freeze_before: timedelta,
                     fit_before: Callable[[datetime], Strengths]) -> None:
    fixtures = store.fixtures(season)
    saved = {(s["season"], s["fixture"]) for s in store.snapshots("forecast")}
    ours = [f for f in fixtures if f.finished and f.kickoff and TEAM in (f.home, f.away) and (season, f.id) not in saved]
    squad = {p.code: p.position for p in store.squad(TEAM) if p.status != "u"}
    odds, weeks = store.snapshots("odds"), store.snapshots("gameweeks")
    signature = [season, upcoming and upcoming.id, upcoming and upcoming.kickoff and upcoming.kickoff.isoformat(),
                 odds[-1]["id"] if odds else None, weeks[-1]["made_at"] if weeks else None, sorted(squad)]
    latest = store.snapshots("next_forecast")
    stale = bool(upcoming and odds and weeks and squad) and (not latest or latest[-1]["signature"] != signature)
    if stale or (ours and weeks):
        rows = store.player_matches()
        scale = Scale.from_matches(rows)
    if stale:
        store.replace_snapshot("next_forecast", now, {
            "season": season, "fixture": upcoming.id, "signature": signature,
            "players": _forecast(upcoming, squad, rows, scale, now, fit_before(now))})
    latest = store.snapshots("next_forecast")
    if (latest and upcoming and latest[-1]["fixture"] == upcoming.id and latest[-1]["season"] == season
            and upcoming.kickoff and now < upcoming.kickoff <= now + freeze_before and (season, upcoming.id) not in saved):
        store.add_snapshot("forecast", now, {"season": season, "fixture": upcoming.id, "reconstructed": False,
                                             "players": latest[-1]["players"]})
    if not weeks:
        return
    for f in ours:
        played = {m.code: m.position for m in rows if m.season == season and m.team == TEAM and m.kickoff == f.kickoff}
        if played:
            store.add_snapshot("forecast", now, {
                "season": season, "fixture": f.id, "reconstructed": True,
                "players": _forecast(f, played, rows, scale, f.kickoff, fit_before(f.kickoff))})
