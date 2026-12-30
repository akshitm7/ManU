"""What to refresh and when, and rebuilding the season odds when something changed."""
import hashlib
import json
import logging
from collections import Counter
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from functools import cache

import httpx

from united.config import FIRST_SEASON, TEAM, season_code
from united.domain import CLUBS, Fixture, Match
from united.lineup import update_forecasts
from united.lineups import (
    LEAGUES, PLAYER_STATS, ROSTER, SCOREBOARD, SUMMARY, TEAM_STATS, TEAMS, LeagueMatch, parse_player_stats, parse_roster, parse_scoreboard,
    parse_summary, parse_teams,
)
from united.news import CLUB_SITE, ESPN_NEWS, FEEDS, parse_club, parse_espn, parse_rss
from united.players import (
    FIRST_PLAYER_SEASON, GAMEWEEK, HISTORY, PAST, PAST_IDS, PAST_MATCHES, parse_gameweek,
    parse_gameweek_fixtures, parse_gameweeks, parse_past_players, parse_player_history, parse_squad,
)
from united.season import SeasonSim, find_deductions, simulate, table
from united.signings import report
from united.sources import (
    ESPN_SCORES, ESPN_TABLE, FOOTBALL_DATA, FPL_FIXTURES, FPL_TEAMS, BadPayload, fetch,
    parse_espn_scores, parse_espn_table, parse_football_data, parse_fpl_fixtures,
)
from united.store import JobState, Store
from united.styles import parse_style
from united.strength import ModelConfig, Strengths, fit, outcome_probs

log = logging.getLogger(__name__)

MODEL = ModelConfig(half_life_days=240, shrinkage=2.0)  # chosen by united.evaluate
SIMS, BACKFILL_SIMS = 20000, 5000
GOALS = {"title": (1, 1), "top4": (1, 4), "top_half": (1, 10), "survival": (1, 17)}
EVERY = {
    "fpl": timedelta(minutes=15),
    "football_data": timedelta(hours=6),
    "table": timedelta(minutes=60),
    "scores": timedelta(minutes=15),
    "players": timedelta(minutes=60),
    "past_players": timedelta(hours=24),
    "news": timedelta(minutes=15),
    "league_matches": timedelta(hours=6),
    "styles": timedelta(hours=1),
    "rosters": timedelta(days=7),
    "player_stats": timedelta(days=7),
}
URGENT = {"scores": timedelta(seconds=60), "players": timedelta(minutes=5), "league_matches": timedelta(seconds=15)}
QUIET = ("league_matches", "styles", "rosters", "player_stats")  # large downloads, never run while a match is live
AFTER_LINEUPS = ("player_stats",)  # these wait until the first download has finished
AT_ONCE = 6  # requests to ESPN
BATCH = 50  # saved and checked for an outage after each
REFUSED = (403, 429)  # ESPN is turning us away, whatever we ask for
ENOUGH = 500  # regulars across the leagues before a new season's list replaces the last one
TRIES = 3  # for a match without usable line-ups: ESPN may publish them late
REGULAR = 450  # league minutes this season before a player is considered
MATCHES_A_RUN = 300  # so that other jobs keep their timing during the first download
RETRY = timedelta(minutes=5)
FREEZE_BEFORE = timedelta(hours=48)


def due(name: str, state: JobState, now: datetime, urgent: bool) -> bool:
    if state.last_attempt is None or state.last_attempt > now:
        return True
    wait = URGENT[name] if urgent and name in URGENT else EVERY[name]
    if state.error:
        wait = RETRY if name in QUIET else min(wait, RETRY)
    return now - state.last_attempt >= wait


def is_live(fixtures: list[Fixture], now: datetime) -> bool:
    return any(f.kickoff and not f.finished and
               f.kickoff - timedelta(minutes=10) <= now <= f.kickoff + timedelta(hours=4) for f in fixtures)


def current_season(store: Store, now: datetime) -> str:
    return store.latest_season() or season_code(now.date())


def _fpl(store: Store, client: httpx.Client, now: datetime) -> None:
    bootstrap = fetch(client, FPL_TEAMS)
    fixtures = parse_fpl_fixtures(fetch(client, FPL_FIXTURES), bootstrap)
    if len(fixtures) != 380:
        raise BadPayload(f"expected 380 fixtures, got {len(fixtures)}")
    first = min((f.kickoff for f in fixtures if f.kickoff), default=now)
    store.save_fixtures(season_code(first.date()), fixtures)
    store.save_squad(parse_squad(bootstrap))


def _football_data(store: Store, client: httpx.Client, now: datetime) -> None:
    season = current_season(store, now)
    held = {(m.season, m.division) for m in store.matches()}
    first = int(season[:2]) + 2000
    seasons = [season_code(datetime(y, 8, 1).date()) for y in range(FIRST_SEASON, first + 1)]
    wanted = [(s, d) for s in seasons for d in ("E0", "E1") if s == season or (s, d) not in held]

    def get(item: tuple[str, str]) -> None:
        s, division = item
        try:
            raw = fetch(client, FOOTBALL_DATA.format(season=s, division=division))
        except httpx.HTTPStatusError as e:
            started = any(f.finished for f in store.fixtures(season))
            if s == season and e.response.status_code == 404 and not started:
                return  # the file appears after the first matches
            raise
        matches = parse_football_data(raw, s)
        if s == season and division == "E0":
            unknown = {t for m in matches for t in (m.home, m.away)} - CLUBS
            if unknown:
                raise BadPayload(f"unknown club: {', '.join(sorted(unknown))}")
        store.save_matches(matches)

    with ThreadPoolExecutor(4) as pool:
        for future in [pool.submit(get, w) for w in wanted]:
            future.result()


def _table(store: Store, client: httpx.Client, now: datetime) -> None:
    season = current_season(store, now)
    found = find_deductions(store.fixtures(season), parse_espn_table(fetch(client, ESPN_TABLE)))
    if found is not None:
        store.save_deductions(season, found)


def _scores(store: Store, client: httpx.Client, now: datetime) -> None:
    scores = parse_espn_scores(fetch(client, ESPN_SCORES))
    store.replace_snapshot("scores", now, {"matches": [vars(s) for s in scores]})


def _players(store: Store, client: httpx.Client, now: datetime) -> None:
    """This season's appearances. A gameweek is fetched again until FPL has finished checking it
    and we know all its matches have finished, because unfinished matches are not saved."""
    season = current_season(store, now)
    fixtures = {f.id: f for f in store.fixtures(season)}
    if not fixtures:
        raise BadPayload("waiting for the fixture list")
    bootstrap = fetch(client, FPL_TEAMS)
    squad, begun = parse_squad(bootstrap), parse_gameweeks(bootstrap)
    store.save_squad(squad)
    saved = store.snapshots("gameweeks")
    started = bool(saved) and saved[-1]["season"] == season
    checked = set(saved[-1]["checked"]) if started else set()
    wanted = [gw for gw in begun if gw not in checked]
    if not wanted:
        if not started:  # before the first match: there is nothing to collect yet, and forecasts can go ahead
            store.replace_snapshot("gameweeks", now, {"season": season, "checked": []})
        return

    def get(gw: int) -> bool:
        """Save a gameweek, and say whether it is complete."""
        raw = fetch(client, GAMEWEEK.format(gameweek=gw))
        store.save_player_matches(parse_gameweek(raw, squad, fixtures, season))
        return begun[gw] and all(fixtures[i].finished for i in parse_gameweek_fixtures(raw))

    with ThreadPoolExecutor(4) as pool:
        complete = {gw for gw, done in zip(wanted, pool.map(get, wanted)) if done}
        # United's own players come one by one, so double gameweeks and new arrivals are complete.
        ours = [p for p in squad if p.team == TEAM]
        for rows in pool.map(lambda p: parse_player_history(
                fetch(client, HISTORY.format(player=p.fpl_id)), p, fixtures, season), ours):
            store.save_player_matches(rows)
    store.replace_snapshot("gameweeks", now, {"season": season, "checked": sorted(checked | complete)})


def _missing_seasons(store: Store, now: datetime) -> list[int]:
    """The years of finished seasons whose player numbers are not held yet."""
    held, first = store.player_seasons(), int(current_season(store, now)[:2]) + 2000
    return [y for y in range(FIRST_PLAYER_SEASON, first) if season_code(datetime(y, 8, 1).date()) not in held]


def _past_players(store: Store, client: httpx.Client, now: datetime) -> None:
    def get(year: int) -> None:
        folder = f"{year}-{(year + 1) % 100:02d}"
        merged, raw = (fetch(client, PAST.format(season=folder, file=f)) for f in (PAST_MATCHES, PAST_IDS))
        store.save_player_matches(parse_past_players(merged, raw, season_code(datetime(year, 8, 1).date())))

    with ThreadPoolExecutor(4) as pool:
        for future in [pool.submit(get, y) for y in _missing_seasons(store, now)]:
            future.result()


def _news(store: Store, client: httpx.Client, now: datetime) -> None:
    sources = {"Manchester United": (CLUB_SITE, lambda raw: parse_club(raw, now)), "ESPN": (ESPN_NEWS, parse_espn),
               **{name: (url, lambda raw, name=name: parse_rss(raw, name)) for name, url in FEEDS.items()}}

    def get(name: str):
        url, parse = sources[name]
        try:
            return parse(fetch(client, url))
        except (httpx.HTTPError, BadPayload) as e:
            log.warning("no news from %s: %r", name, e)
            return e

    with ThreadPoolExecutor(len(sources)) as pool:
        found = dict(zip(sources, pool.map(get, sources)))
    failed = {name: e for name, e in found.items() if isinstance(e, Exception)}
    store.replace_snapshot("news_failed", now, {"sources": sorted(failed)})
    if len(failed) == len(found):
        raise next(iter(failed.values()))
    store.save_stories([s for name, stories in found.items() if name not in failed for s in stories], now)


def _collection(store: Store) -> dict:
    """How far the big five download has got."""
    saved = store.snapshots("league_progress")
    return saved[-1] if saved else {"listed": {}, "tries": {}}


def _last_season(store: Store, now: datetime) -> int:
    """The year last season began. Signings need nothing older."""
    return 1999 + int(current_season(store, now)[:2])


def missing_matches(store: Store, first: int, again: bool = False) -> list[str]:
    """Matches still to download, as league/id, from seasons beginning in the first year or later.

    With again, includes those worth another try.
    """
    progress = _collection(store)
    done = store.held_match_ids() | {i for i, n in progress["tries"].items() if not again or n >= TRIES}
    return [f"{key.split('/')[0]}/{i}" for key, found in progress["listed"].items() for i, year in found
            if year >= first and i not in done]


def lineups_ready(store: Store, now: datetime) -> bool:
    return bool(store.held_match_ids()) and not missing_matches(store, _last_season(store, now))


def _league_matches(store: Store, client: httpx.Client, now: datetime, first: int | None = None) -> None:
    """List every completed match, then download a portion of those we do not hold."""
    first = first or _last_season(store, now)
    progress = _collection(store)
    listed, tries = dict(progress["listed"]), dict(progress["tries"])
    closed = set(progress.get("closed", []))  # years listed after they ended, so nothing in them is missing
    refresh = not missing_matches(store, first)

    def save_progress() -> None:
        store.replace_snapshot("league_progress", now, {"listed": listed, "tries": tries, "closed": sorted(closed)})

    if refresh:
        wanted = [(league, y) for league in LEAGUES for y in range(first, now.year + 1)
                  if f"{league}/{y}" not in closed or y >= now.year - (now.month == 1)]
        with ThreadPoolExecutor(AT_ONCE) as pool:
            for (league, y), found in zip(wanted, pool.map(
                    lambda w: parse_scoreboard(fetch(client, SCOREBOARD.format(league=w[0], year=w[1]))), wanted)):
                listed[f"{league}/{y}"] = found
        if not any(listed.values()):
            raise BadPayload("no matches listed")
        closed |= {f"{league}/{y}" for league, y in wanted if y < now.year}
        save_progress()

    def get(key: str):
        """The match, None without usable line-ups, or what went wrong."""
        league, match = key.split("/")
        try:
            return match, parse_summary(fetch(client, SUMMARY.format(league=league, match=match)))
        except (httpx.HTTPError, BadPayload) as e:
            return match, e

    todo = missing_matches(store, first, again=refresh)[:MATCHES_A_RUN]
    with ThreadPoolExecutor(AT_ONCE) as pool:
        for start in range(0, len(todo), BATCH):
            found = dict(pool.map(get, todo[start:start + BATCH]))
            store.save_league_matches([m for m in found.values() if isinstance(m, LeagueMatch)])
            failed = {i: e for i, e in found.items() if isinstance(e, Exception)}
            outage = [e for e in failed.values() if isinstance(e, httpx.TransportError)
                      or isinstance(e, httpx.HTTPStatusError) and e.response.status_code in REFUSED]
            if not outage and len(failed) > max(5, len(found) / 2):
                outage = list(failed.values())
            if outage:  # nothing is wrong with these matches, so it does not count as a try
                raise outage[0]
            for i, e in failed.items():
                log.warning("match %s skipped: %r", i, e)
            tries.update({i: tries.get(i, 0) + 1 for i, m in found.items() if not isinstance(m, LeagueMatch)})
            save_progress()


def collect(store: Store, first: int) -> None:
    """Download every match from a season onwards, for experiments. The app itself collects a portion at a time."""
    with httpx.Client() as client:
        now = datetime.now(timezone.utc)
        _league_matches(store, client, now, first)
        while missing_matches(store, first):
            _league_matches(store, client, now, first)


def _each(get: Callable, items: list) -> tuple[dict, list]:
    """Get every item, returning the answers and the items that failed. Stops early if too many do."""
    found, failed = {}, {}

    def attempt(item):
        try:
            return get(item)
        except (httpx.HTTPError, BadPayload) as e:
            return e

    with ThreadPoolExecutor(AT_ONCE) as pool:
        for start in range(0, len(items), BATCH):
            batch = items[start:start + BATCH]
            for item, answer in zip(batch, pool.map(attempt, batch)):
                (failed if isinstance(answer, Exception) else found)[item] = answer
            if len(failed) >= max(3, len(items) / 20):
                raise next(iter(failed.values()))
    for item, e in failed.items():
        log.warning("%s kept as before: %r", item, e)
    return found, list(failed)


def _styles(store: Store, client: httpx.Client, now: datetime) -> None:
    """How both teams played in each of this season's Premier League matches not looked at yet."""
    season, held = current_season(store, now), store.style_ids()
    wanted = [m.id for m in store.league_matches(season) if m.league == "eng.1" and m.id not in held]
    for start in range(0, len(wanted), BATCH):
        found, _ = _each(lambda i: parse_style(fetch(client, SUMMARY.format(league="eng.1", match=i))), wanted[start:start + BATCH])
        store.save_styles(season, found)


def _clubs(client: httpx.Client) -> dict[tuple[str, str], str]:
    """Each club's id by league and name."""
    with ThreadPoolExecutor(AT_ONCE) as pool:
        teams = pool.map(lambda x: parse_teams(fetch(client, TEAMS.format(league=x))), LEAGUES)
        return {(league, name): i for league, found in zip(LEAGUES, teams) for name, i in found.items()}


def _rosters(store: Store, client: httpx.Client, now: datetime) -> None:
    ids = _clubs(client)
    found, failed = _each(lambda c: parse_roster(fetch(client, ROSTER.format(league=c[0], team=ids[c])), c[0]), list(ids))
    kept = [t for t in store.targets() if (t.league, t.club) in failed]
    # A player who has moved is listed by his new club last, which replaces the old entry.
    store.save_targets(kept + [t for roster in found.values() for t in roster])


def _player_stats(store: Store, client: httpx.Client, now: datetime) -> None:
    """Season totals for every regular player, used as evidence beside a suggested signing."""
    season, minutes, clubs = current_season(store, now), Counter(), {}
    for m in store.league_matches(season):
        for s in m.spells:
            minutes[s.player] += s.off - s.on
            clubs.setdefault(s.player, {})[m.league, m.home if s.side == "home" else m.away] = None
    regulars = [p for p, n in minutes.items() if n >= REGULAR]
    if not regulars:
        return  # a new season has begun: last season's numbers stay until there are some
    year = 2000 + int(season[:2])
    ids = _clubs(client) if any(len(clubs[p]) > 1 for p in regulars) else {}

    def get(player: str) -> Counter:
        """His totals. ESPN's league total covers only his latest club, so a player who moved is added up by club."""
        spells = list(clubs[player])
        if len(spells) == 1:
            urls = [PLAYER_STATS.format(league=spells[0][0], year=year, player=player)]
        elif unknown := [c for c in spells if c not in ids]:
            raise BadPayload(f"unknown club: {unknown[0][1]}")
        else:
            urls = [TEAM_STATS.format(league=c[0], year=year, team=ids[c], player=player) for c in spells]
        total = Counter()
        for url in urls:
            try:
                total.update(parse_player_stats(fetch(client, url)))
            except httpx.HTTPStatusError as e:
                if e.response.status_code != 404:  # a few players have none
                    raise
        return total

    found, failed = _each(get, regulars)
    saved = store.snapshots("player_stats")
    before = saved[-1]["players"] if saved and saved[-1]["season"] == season else {}
    players = {p: before.get(p) if p in failed else found[p] for p in regulars}
    store.replace_snapshot("player_stats", now, {
        "season": season, "players": {p: stats for p, stats in players.items() if stats and stats["minutes"] > 0}})


def update_signings(store: Store, now: datetime) -> None:
    """Rank signings again when a match, squad or set of player numbers has arrived since last time."""
    stats, season = store.snapshots("player_stats"), current_season(store, now)
    if not stats or stats[-1]["season"] != season or not store.targets() or not lineups_ready(store, now):
        return
    saved = store.snapshots("signings")
    if saved and saved[-1].get("season", season) != season and len(stats[-1]["players"]) < ENOUGH:
        return
    signature = [season, len(store.held_match_ids()), stats[-1]["made_at"], str(store.job("rosters").last_success)]
    if saved and saved[-1]["signature"] == signature:
        return
    first = _last_season(store, now)
    found = report(store.league_matches(season_code(datetime(first, 8, 1).date())), season, stats[-1]["players"],
                   store.targets(), store.squad(TEAM))
    if found["roles"]:
        store.replace_snapshot("signings", now, {**found, "signature": signature})


def collected(store: Store, now: datetime) -> tuple[int, int]:
    """How many of the matches needed for signings are held, and how many there are."""
    first = _last_season(store, now)
    total = sum(year >= first for found in _collection(store)["listed"].values() for _, year in found)
    return total - len(missing_matches(store, first)), total


def _awaiting_players(store: Store, season: str, now: datetime) -> bool:
    """A United match has just finished and its player numbers are not in yet."""
    recent = [f for f in store.fixtures(season) if f.finished and TEAM in (f.home, f.away) and f.kickoff
              and now - f.kickoff < timedelta(hours=24)]
    held = {m.kickoff for m in store.player_matches(season, TEAM)} if recent else set()
    return any(f.kickoff not in held for f in recent)


_JOBS = {"fpl": _fpl, "football_data": _football_data, "table": _table, "scores": _scores, "players": _players,
         "past_players": _past_players, "news": _news, "league_matches": _league_matches, "styles": _styles, "rosters": _rosters,
         "player_stats": _player_stats}


def _explain(e: Exception) -> str:
    if isinstance(e, httpx.HTTPStatusError):
        return f"the site answered with error {e.response.status_code}"
    if isinstance(e, httpx.TransportError):
        return "could not connect"
    return str(e) or type(e).__name__


def run_due(store: Store, client: httpx.Client, now: datetime) -> list[str]:
    """Run each overdue job once. A failure is recorded and never stops the others."""
    ran = []
    for name, job in _JOBS.items():
        season = current_season(store, now)
        live = is_live(store.fixtures(season), now)
        if name in QUIET and (live or name in AFTER_LINEUPS and not lineups_ready(store, now)):
            continue
        urgent = {"scores": lambda: live, "players": lambda: _awaiting_players(store, season, now),
                  "league_matches": lambda: bool(missing_matches(store, _last_season(store, now)))}.get(name, lambda: False)()
        if not due(name, store.job(name), now, urgent):
            continue
        ran.append(name)
        try:
            job(store, client, now)
        except Exception as e:  # noqa: BLE001 - one source must never take the app down
            log.warning("%s refresh failed: %r", name, e)
            store.record_job(name, now, _explain(e))
        else:
            store.record_job(name, now, None)
    if ran:
        rebuild(store, now)
        _backfill(store, now)
        try:
            update_signings(store, now)
        except Exception:  # noqa: BLE001 - predictions must still be recorded before kick-off
            log.exception("signings could not be ranked")
    _freeze_predictions(store, now)
    _forecast_players(store, now)
    return ran


def history(store: Store, season: str) -> list[Match]:
    """All known results. FPL fills in recent ones that football-data.co.uk has not published yet."""
    matches = store.matches()
    held = {(m.home, m.away) for m in matches if m.division == "E0" and m.season == season}
    return matches + [
        Match("E0", season, f.kickoff, f.home, f.away, f.home_goals, f.away_goals)
        for f in store.fixtures(season) if f.finished and f.kickoff and (f.home, f.away) not in held]


def next_fixture(fixtures: list[Fixture]) -> Fixture | None:
    ours = [f for f in fixtures if not f.finished and TEAM in (f.home, f.away)]
    return min(ours, key=lambda f: (f.kickoff is None, f.kickoff and f.kickoff.timestamp(), f.id), default=None)


def chances(sim: SeasonSim) -> dict[str, float]:
    return {name: sim.prob(TEAM, *span) for name, span in GOALS.items()}


def _summary(s: Strengths, sim: SeasonSim, fixtures: list[Fixture], deductions: dict[str, int]) -> dict:
    upcoming = next_fixture(fixtures)
    swing = {}
    if upcoming:
        for outcome in "HDA":
            if sim.outcome_share(upcoming.id, outcome):
                swing[outcome] = chances(sim.given(upcoming.id, outcome))
    return {
        "played": next(r.played for r in table(fixtures, deductions) if r.team == TEAM),
        "positions": {t: sim.position_probs(t).tolist() for t in sim.teams},
        "expected_points": {t: float(sim.points[:, i].mean()) for i, t in enumerate(sim.teams)},
        "chances": chances(sim),
        "match_probs": {str(f.id): outcome_probs(s, f.home, f.away) for f in fixtures if not f.finished},
        "next": {"id": upcoming.id, "swing": swing} if upcoming else None,
    }


def _signature(fixtures: list[Fixture], deductions: dict[str, int], old_matches: int) -> str:
    facts = [[f.id, f.home, f.away, f.home_goals, f.away_goals, f.finished,
              f.kickoff and f.kickoff.isoformat()] for f in fixtures]
    text = json.dumps([facts, sorted(deductions.items()), old_matches, vars(MODEL)])
    return hashlib.sha256(text.encode()).hexdigest()


def rebuild(store: Store, now: datetime) -> bool:
    """Refit and re-simulate, but only if results, fixtures or deductions changed."""
    season = current_season(store, now)
    fixtures, deductions = store.fixtures(season), store.deductions(season)
    old = sum(m.season != season for m in store.matches())
    if not fixtures or not old:
        return False
    signature = _signature(fixtures, deductions, old)
    live = [s for s in store.snapshots("odds") if not s["reconstructed"]]
    if live and live[-1]["signature"] == signature:
        return False
    strengths = fit(history(store, season), now, MODEL)
    sim = simulate(strengths, fixtures, deductions, SIMS)
    store.add_snapshot("odds", now, {
        "season": season, "as_of": now.isoformat(), "reconstructed": False, "signature": signature,
        **_summary(strengths, sim, fixtures, deductions)})
    return True


def _backfill(store: Store, now: datetime) -> None:
    """Fill gaps in the history chart: the odds as they would have stood before each match United have played.

    Only missing points are added, so an interrupted run or time away is completed later.
    """
    season = current_season(store, now)
    snapshots = [s for s in store.snapshots("odds") if s["season"] == season]
    if not snapshots:
        return
    held = {s["played"] for s in snapshots}
    fixtures, matches = store.fixtures(season), history(store, season)
    ours = sorted((f for f in fixtures if f.finished and f.kickoff and TEAM in (f.home, f.away)),
                  key=lambda f: f.kickoff)
    for played, f in enumerate(ours):
        if played in held:
            continue
        then = [replace(x, finished=False, home_goals=None, away_goals=None)
                if x.finished and x.kickoff and x.kickoff >= f.kickoff else x for x in fixtures]
        strengths = fit(matches, f.kickoff, MODEL)
        sim = simulate(strengths, then, {}, BACKFILL_SIMS)
        store.add_snapshot("odds", now, {
            "season": season, "as_of": f.kickoff.isoformat(), "reconstructed": True, "signature": "",
            "played": played, "chances": chances(sim), "positions": {TEAM: sim.position_probs(TEAM).tolist()}})


def _forecast_players(store: Store, now: datetime) -> None:
    season = current_season(store, now)
    if store.snapshots("odds"):
        results = cache(lambda: history(store, season))  # read once, and only if a forecast is needed
        update_forecasts(store, now, season, next_fixture(store.fixtures(season)), FREEZE_BEFORE,
                         lambda when: fit(results(), when, MODEL), keep=not _missing_seasons(store, now))


def _freeze_predictions(store: Store, now: datetime) -> None:
    """Record each match's prediction once, before kick-off. It is never changed afterwards."""
    season = current_season(store, now)
    odds = [s for s in store.snapshots("odds") if not s["reconstructed"] and s["season"] == season]
    if not odds:
        return
    done = {(p["season"], p["fixture"]) for p in store.snapshots("prediction")}
    for f in store.fixtures(season):
        probs = odds[-1]["match_probs"].get(str(f.id))
        if probs and f.kickoff and now < f.kickoff <= now + FREEZE_BEFORE and (season, f.id) not in done:
            store.add_snapshot("prediction", now, {
                "season": season, "fixture": f.id, "home": f.home, "away": f.away, "probs": probs})
