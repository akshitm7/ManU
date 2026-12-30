"""SQLite storage. Each call opens its own connection, so any thread may use a Store."""
import json
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from united.calls import Call
from united.domain import Fixture, Match
from united.lineups import LeagueMatch, Spell, Target
from united.news import KEEP, Story
from united.players import PlayerMatch, SquadPlayer
from united.styles import TeamMatch

_SCHEMA = """
CREATE TABLE IF NOT EXISTS matches (
    division TEXT, season TEXT, date TEXT, home TEXT, away TEXT, home_goals INT, away_goals INT,
    home_xg REAL, away_xg REAL, odds TEXT, PRIMARY KEY (division, season, home, away));
CREATE TABLE IF NOT EXISTS fixtures (
    season TEXT, id INT, kickoff TEXT, home TEXT, away TEXT, home_goals INT, away_goals INT,
    finished INT, PRIMARY KEY (season, id));
CREATE TABLE IF NOT EXISTS deductions (season TEXT, team TEXT, points INT, PRIMARY KEY (season, team));
CREATE TABLE IF NOT EXISTS snapshots (id INTEGER PRIMARY KEY, kind TEXT, made_at TEXT, payload TEXT);
CREATE INDEX IF NOT EXISTS snapshots_kind ON snapshots (kind, id);
CREATE TABLE IF NOT EXISTS player_matches (
    season TEXT, code INT, name TEXT, position TEXT, team TEXT, opponent TEXT, home INT, kickoff TEXT, minutes INT,
    started INT, bps INT, goals INT, assists INT, xg REAL, xa REAL, saves INT, conceded INT, xg_conceded REAL,
    tackles INT, recoveries INT, clearances INT, yellow INT, red INT, own_goals INT, penalties_missed INT,
    PRIMARY KEY (season, code, kickoff));
CREATE TABLE IF NOT EXISTS squad (
    code INT PRIMARY KEY, fpl_id INT, name TEXT, position TEXT, team TEXT, status TEXT, chance REAL, news TEXT,
    news_at TEXT);
CREATE TABLE IF NOT EXISTS league_matches (
    id TEXT PRIMARY KEY, league TEXT, season TEXT, kickoff TEXT, home TEXT, away TEXT, spells TEXT, goals TEXT);
CREATE TABLE IF NOT EXISTS targets (player TEXT PRIMARY KEY, name TEXT, age INT, club TEXT, league TEXT);
CREATE TABLE IF NOT EXISTS styles (match TEXT PRIMARY KEY, season TEXT, teams TEXT);
CREATE TABLE IF NOT EXISTS stories (link TEXT PRIMARY KEY, title TEXT, source TEXT, official INT, at TEXT);
CREATE TABLE IF NOT EXISTS calls (
    season TEXT, fixture INT, home INT, away INT, model_home INT, model_away INT, lineup TEXT, saved_at TEXT,
    PRIMARY KEY (season, fixture));
CREATE TABLE IF NOT EXISTS jobs (name TEXT PRIMARY KEY, last_attempt TEXT, last_success TEXT, error TEXT);
"""


@dataclass(frozen=True)
class JobState:
    last_attempt: datetime | None
    last_success: datetime | None
    error: str | None


def _iso(t: datetime | None) -> str | None:
    return t.isoformat() if t else None


def _time(s: str | None) -> datetime | None:
    return datetime.fromisoformat(s) if s else None


class Store:
    def __init__(self, path: Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._db() as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.executescript(_SCHEMA)

    @contextmanager
    def _db(self) -> Iterator[sqlite3.Connection]:
        db = sqlite3.connect(self.path, timeout=30)
        try:
            with db:
                yield db
        finally:
            db.close()

    def save_matches(self, matches: list[Match]) -> None:
        rows = [
            (m.division, m.season, _iso(m.date), m.home, m.away, m.home_goals, m.away_goals,
             m.home_xg, m.away_xg, json.dumps(m.odds) if m.odds else None)
            for m in matches
        ]
        with self._db() as db:
            db.executemany("INSERT OR REPLACE INTO matches VALUES (?,?,?,?,?,?,?,?,?,?)", rows)

    def matches(self) -> list[Match]:
        with self._db() as db:
            rows = db.execute("SELECT * FROM matches ORDER BY date, division, home").fetchall()
        return [
            Match(r[0], r[1], _time(r[2]), *r[3:9], tuple(json.loads(r[9])) if r[9] else None)
            for r in rows
        ]

    def save_fixtures(self, season: str, fixtures: list[Fixture]) -> None:
        rows = [
            (season, f.id, _iso(f.kickoff), f.home, f.away, f.home_goals, f.away_goals, f.finished)
            for f in fixtures
        ]
        with self._db() as db:
            db.execute("DELETE FROM fixtures WHERE season = ?", (season,))
            db.executemany("INSERT INTO fixtures VALUES (?,?,?,?,?,?,?,?)", rows)

    def fixtures(self, season: str) -> list[Fixture]:
        with self._db() as db:
            rows = db.execute(
                "SELECT id, kickoff, home, away, home_goals, away_goals, finished "
                "FROM fixtures WHERE season = ? ORDER BY id", (season,)).fetchall()
        return [Fixture(r[0], _time(r[1]), *r[2:6], bool(r[6])) for r in rows]

    def latest_season(self) -> str | None:
        with self._db() as db:
            return db.execute("SELECT max(season) FROM fixtures").fetchone()[0]

    def save_deductions(self, season: str, points: dict[str, int]) -> None:
        with self._db() as db:
            db.execute("DELETE FROM deductions WHERE season = ?", (season,))
            db.executemany("INSERT INTO deductions VALUES (?,?,?)",
                           [(season, team, n) for team, n in points.items()])

    def deductions(self, season: str) -> dict[str, int]:
        with self._db() as db:
            return dict(db.execute("SELECT team, points FROM deductions WHERE season = ?", (season,)))

    def save_player_matches(self, rows: list[PlayerMatch]) -> None:
        values = [tuple(_iso(v) if isinstance(v, datetime) else v for v in vars(r).values()) for r in rows]
        with self._db() as db:
            db.executemany(f"INSERT OR REPLACE INTO player_matches VALUES ({','.join('?' * 25)})", values)

    def player_matches(self, season: str | None = None, team: str | None = None) -> list[PlayerMatch]:
        """Appearances, oldest first."""
        with self._db() as db:
            rows = db.execute(
                "SELECT * FROM player_matches WHERE (?1 IS NULL OR season = ?1) AND (?2 IS NULL OR team = ?2) "
                "ORDER BY kickoff, code", (season, team)).fetchall()
        return [PlayerMatch(*r[:6], bool(r[6]), _time(r[7]), r[8], bool(r[9]), *r[10:]) for r in rows]

    def player_seasons(self) -> set[str]:
        with self._db() as db:
            return {r[0] for r in db.execute("SELECT DISTINCT season FROM player_matches")}

    def save_squad(self, players: list[SquadPlayer]) -> None:
        rows = [(*list(vars(p).values())[:-1], _iso(p.news_at)) for p in players]
        with self._db() as db:
            db.execute("DELETE FROM squad")
            db.executemany("INSERT INTO squad VALUES (?,?,?,?,?,?,?,?,?)", rows)

    def squad(self, team: str | None = None) -> list[SquadPlayer]:
        with self._db() as db:
            rows = db.execute("SELECT * FROM squad WHERE ?1 IS NULL OR team = ?1 ORDER BY code", (team,)).fetchall()
        return [SquadPlayer(*r[:8], _time(r[8])) for r in rows]

    def save_league_matches(self, matches: list[LeagueMatch]) -> None:
        rows = [(m.id, m.league, m.season, _iso(m.kickoff), m.home, m.away,
                 json.dumps([list(vars(s).values()) for s in m.spells]), json.dumps(m.goals)) for m in matches]
        with self._db() as db:
            db.executemany("INSERT OR REPLACE INTO league_matches VALUES (?,?,?,?,?,?,?,?)", rows)

    def league_matches(self, since: str = "") -> list[LeagueMatch]:
        """Big five matches with line-ups from a season onwards, oldest first."""
        with self._db() as db:
            rows = db.execute("SELECT * FROM league_matches WHERE season >= ? ORDER BY kickoff, id", (since,)).fetchall()
        return [LeagueMatch(*r[:3], _time(r[3]), *r[4:6], tuple(Spell(*s) for s in json.loads(r[6])),
                            tuple((t, side) for t, side in json.loads(r[7]))) for r in rows]

    def held_match_ids(self) -> set[str]:
        with self._db() as db:
            return {r[0] for r in db.execute("SELECT id FROM league_matches")}

    def save_targets(self, targets: list[Target]) -> None:
        with self._db() as db:
            db.execute("DELETE FROM targets")
            db.executemany("INSERT OR REPLACE INTO targets VALUES (?,?,?,?,?)", [tuple(vars(t).values()) for t in targets])

    def targets(self) -> list[Target]:
        with self._db() as db:
            return [Target(*r) for r in db.execute("SELECT * FROM targets ORDER BY player")]

    def save_stories(self, stories: list[Story], now: datetime) -> None:
        """A story without a date, or dated in the future, counts from when it was first seen."""
        rows = [(s.link, s.title, s.source, s.official, _iso(min(s.at or now, now).astimezone(timezone.utc))) for s in stories]
        with self._db() as db:
            db.executemany("INSERT INTO stories VALUES (?,?,?,?,?) ON CONFLICT (link) DO UPDATE SET title = excluded.title", rows)
            db.execute("DELETE FROM stories WHERE at < ?", (_iso((now - KEEP).astimezone(timezone.utc)),))

    def stories(self, since: datetime) -> list[Story]:
        """Newest first."""
        with self._db() as db:
            rows = db.execute("SELECT * FROM stories WHERE at >= ? ORDER BY at DESC, link", (_iso(since.astimezone(timezone.utc)),)).fetchall()
        return [Story(*r[:3], bool(r[3]), _time(r[4])) for r in rows]

    def save_styles(self, season: str, found: dict[str, list[TeamMatch]]) -> None:
        """By match. One without usable numbers is saved empty, so it is not asked for again."""
        rows = [(match, season, json.dumps([{**vars(t), "kickoff": _iso(t.kickoff)} for t in teams])) for match, teams in found.items()]
        with self._db() as db:
            db.executemany("INSERT OR REPLACE INTO styles VALUES (?,?,?)", rows)

    def style_ids(self) -> set[str]:
        with self._db() as db:
            return {r[0] for r in db.execute("SELECT match FROM styles")}

    def styles(self, season: str) -> list[TeamMatch]:
        with self._db() as db:
            rows = db.execute("SELECT teams FROM styles WHERE season = ?", (season,)).fetchall()
        return [TeamMatch(**{**t, "kickoff": _time(t["kickoff"])}) for r in rows for t in json.loads(r[0])]

    def save_call(self, c: Call) -> None:
        with self._db() as db:
            db.execute("INSERT OR REPLACE INTO calls VALUES (?,?,?,?,?,?,?,?)",
                       (c.season, c.fixture, *c.goals, *c.model, json.dumps(c.lineup) if c.lineup else None, _iso(c.saved_at)))

    def calls(self, season: str) -> list[Call]:
        with self._db() as db:
            rows = db.execute("SELECT * FROM calls WHERE season = ?", (season,)).fetchall()
        return [Call(r[0], r[1], r[2:4], r[4:6], json.loads(r[6]) if r[6] else None, _time(r[7])) for r in rows]

    def add_snapshot(self, kind: str, made_at: datetime, payload: dict) -> None:
        with self._db() as db:
            db.execute("INSERT INTO snapshots (kind, made_at, payload) VALUES (?,?,?)",
                       (kind, _iso(made_at), json.dumps(payload)))

    def replace_snapshot(self, kind: str, made_at: datetime, payload: dict) -> None:
        """Keep only the newest, for data whose history does not matter."""
        with self._db() as db:
            db.execute("DELETE FROM snapshots WHERE kind = ?", (kind,))
            db.execute("INSERT INTO snapshots (kind, made_at, payload) VALUES (?,?,?)",
                       (kind, _iso(made_at), json.dumps(payload)))

    def snapshots(self, kind: str) -> list[dict]:
        with self._db() as db:
            rows = db.execute("SELECT id, made_at, payload FROM snapshots WHERE kind = ? ORDER BY id",
                              (kind,)).fetchall()
        return [{**json.loads(p), "id": i, "made_at": t} for i, t, p in rows]

    def record_job(self, name: str, at: datetime, error: str | None) -> None:
        with self._db() as db:
            db.execute(
                "INSERT INTO jobs VALUES (?1, ?2, CASE WHEN ?3 IS NULL THEN ?2 END, ?3) "
                "ON CONFLICT (name) DO UPDATE SET last_attempt = ?2, error = ?3, "
                "last_success = CASE WHEN ?3 IS NULL THEN ?2 ELSE last_success END",
                (name, _iso(at), error))

    def job(self, name: str) -> JobState:
        with self._db() as db:
            row = db.execute("SELECT last_attempt, last_success, error FROM jobs WHERE name = ?",
                             (name,)).fetchone()
        return JobState(_time(row[0]), _time(row[1]), row[2]) if row else JobState(None, None, None)
