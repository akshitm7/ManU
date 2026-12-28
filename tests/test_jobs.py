import json
import shutil
from datetime import datetime, timedelta, timezone
from itertools import permutations

import httpx
import numpy as np
import pytest

from united import jobs, sources
from united.domain import _CLUBS
from united.evaluate import BACKTEST
from united.jobs import due, is_live, rebuild, run_due
from united.season import table
from united.store import JobState, Store

NOW = datetime(2026, 12, 28, 12, tzinfo=timezone.utc)
NAMES = list(_CLUBS)
MAINTENANCE = httpx.Response(200, content=b"<!DOCTYPE html><title>We will come back soon</title>")


class World:
    """A fake internet with a coherent season: 170 played, 210 to come, from 30 December."""

    def __init__(self):
        rng = np.random.default_rng(0)
        pairs = [(h, a) for h, a in permutations(range(20), 2)]
        order = rng.permutation(380)
        self.fixtures = []
        for n, i in enumerate(order):
            done = n < 170
            when = datetime(2026, 8, 21, 19, tzinfo=timezone.utc) + timedelta(days=n // 10 * 7) if done else \
                datetime(2026, 12, 30, 19, 30, tzinfo=timezone.utc) + timedelta(days=(n - 170) // 10 * 7)
            hg, ag = (int(x) for x in rng.poisson((1.6, 1.2)))
            self.fixtures.append(dict(
                id=n + 1, kickoff_time=when.isoformat(), team_h=pairs[i][0] + 1, team_a=pairs[i][1] + 1,
                team_h_score=hg if done else None, team_a_score=ag if done else None, finished_provisional=done))
        self.broken = {}
        self.calls = []

    def handler(self, request):
        url = str(request.url)
        self.calls.append(url)
        for part, response in self.broken.items():
            if part in url:
                if isinstance(response, Exception):
                    raise response
                return response
        if "football-data" in url:
            return httpx.Response(200, content=self.csv(url))
        if "bootstrap" in url:
            return httpx.Response(200, json={"teams": [
                {"id": i + 1, "name": _CLUBS[n][0]} for i, n in enumerate(NAMES)]})
        if "fantasy" in url:
            return httpx.Response(200, json=self.fixtures)
        if "standings" in url:
            fx = sources.parse_fpl_fixtures(json.dumps(self.fixtures).encode(), json.dumps(
                {"teams": [{"id": i + 1, "name": _CLUBS[n][0]} for i, n in enumerate(NAMES)]}).encode())
            return httpx.Response(200, json={"children": [{"standings": {"entries": [
                {"team": {"displayName": _CLUBS[r.team][1]},
                 "stats": [{"name": "gamesPlayed", "value": r.played}, {"name": "points", "value": r.points}]}
                for r in table(fx, {})]}}]})
        return httpx.Response(200, json={"events": []})

    def csv(self, url):
        season, division = url.split("/")[-2], url.split("/")[-1][:2]
        if season == "2627":
            rows = [(NAMES[f["team_h"] - 1], NAMES[f["team_a"] - 1], f["team_h_score"], f["team_a_score"])
                    for f in self.fixtures[:160]]
        else:
            rng = np.random.default_rng(int(season))
            rows = [(h, a, *rng.poisson((1.6, 1.2))) for h, a in permutations(NAMES[:20], 2)]
        lines = ["Div,Date,Time,HomeTeam,AwayTeam,FTHG,FTAG,AvgH,AvgD,AvgA"]
        lines += [f"{division},01/09/20{season[:2]},15:00,{h},{a},{x},{y},2.1,3.4,3.5" for h, a, x, y in rows]
        return "\n".join(lines).encode()


@pytest.fixture
def world(monkeypatch):
    monkeypatch.setattr(jobs, "SIMS", 300)
    monkeypatch.setattr(jobs, "BACKFILL_SIMS", 100)
    monkeypatch.setattr(sources, "RETRY_WAIT", 0)
    return World()


@pytest.fixture
def client(world):
    return httpx.Client(transport=httpx.MockTransport(world.handler))


@pytest.fixture
def empty(tmp_path):
    return Store(tmp_path / "t.db")


@pytest.fixture(scope="session")
def collected(tmp_path_factory):
    """A database just after the first run at NOW. Built once, then copied for each test."""
    path = tmp_path_factory.mktemp("db") / "base.db"
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(jobs, "SIMS", 300)
        mp.setattr(jobs, "BACKFILL_SIMS", 100)
        run_due(Store(path), httpx.Client(transport=httpx.MockTransport(World().handler)), NOW)
    return path


@pytest.fixture
def store(tmp_path, collected):
    return Store(shutil.copy(collected, tmp_path / "t.db"))


def united_played(world):
    united = NAMES.index("Man United") + 1
    return sum(f["finished_provisional"] and united in (f["team_h"], f["team_a"]) for f in world.fixtures)


def ago(**kw):
    return JobState(NOW - timedelta(**kw), NOW - timedelta(**kw), None)


def test_when_jobs_are_due():
    assert due("fpl", JobState(None, None, None), NOW, live=False)
    assert not due("fpl", ago(minutes=14), NOW, live=False) and due("fpl", ago(minutes=15), NOW, live=False)
    assert not due("scores", ago(minutes=2), NOW, live=False) and due("scores", ago(minutes=2), NOW, live=True)
    failed = JobState(NOW - timedelta(minutes=5), NOW - timedelta(minutes=5, seconds=1), "offline")
    assert due("football_data", failed, NOW, live=False)
    assert due("fpl", ago(hours=-3), NOW, live=False)  # the laptop clock was corrected backwards


def test_first_run_collects_everything(empty, client, world):
    store = empty
    assert set(run_due(store, client, NOW)) == {"fpl", "table", "scores", "football_data"}
    odds = [s for s in store.snapshots("odds") if not s["reconstructed"]]
    assert len(odds) == 1 and odds[0]["played"] == united_played(world)
    assert sum(odds[0]["positions"]["Man United"]) == pytest.approx(1)
    swing = odds[0]["next"]["swing"]
    assert set(swing) == {"H", "D", "A"} and "survival" in swing["H"]


def test_history_is_reconstructed_once(store, client, world):
    n = united_played(world)
    old = [s for s in store.snapshots("odds") if s["reconstructed"]]
    assert len(old) == n and [s["played"] for s in old] == list(range(n))
    run_due(store, client, NOW + timedelta(hours=1))
    assert len(store.snapshots("odds")) == n + 1


def test_overdue_job_runs_once_after_sleep(store, client):
    wake = NOW + timedelta(hours=9)
    assert run_due(store, client, wake).count("fpl") == 1
    assert run_due(store, client, wake + timedelta(seconds=30)) == []


def test_old_seasons_are_downloaded_once(store, client, world):
    world.calls.clear()
    run_due(store, client, NOW + timedelta(hours=7))
    assert sorted(c.split("mmz4281/")[1] for c in world.calls if "mmz4281" in c) == ["2627/E0.csv", "2627/E1.csv"]


def test_bad_download_keeps_old_data(store, client, world):
    before = store.fixtures("2627")
    world.broken["fantasy"] = MAINTENANCE
    run_due(store, client, NOW + timedelta(hours=1))
    assert store.fixtures("2627") == before and "unexpected content" in store.job("fpl").error
    assert store.job("fpl").last_success == NOW


def test_partial_fixture_list_is_rejected(store, client, world):
    world.fixtures = world.fixtures[:200]
    run_due(store, client, NOW + timedelta(hours=1))
    assert len(store.fixtures("2627")) == 380 and "200" in store.job("fpl").error


def test_one_failure_does_not_stop_others(empty, client, world):
    store = empty
    world.broken["espn"] = httpx.ConnectError("offline")
    assert "fpl" in run_due(store, client, NOW)
    assert store.job("fpl").error is None and store.job("scores").error
    assert store.snapshots("odds")


def test_no_odds_without_past_seasons(empty, client, world):
    store = empty
    world.broken["football-data"] = httpx.ConnectError("offline")
    run_due(store, client, NOW)
    assert store.snapshots("odds") == []
    world.broken.clear()
    run_due(store, client, NOW + timedelta(minutes=6))
    assert store.snapshots("odds")


def test_unchanged_results_do_not_rebuild(store, client):
    assert rebuild(store, NOW) is False


def test_new_result_rebuilds(store, client, world):
    world.fixtures[170].update(team_h_score=2, team_a_score=0, finished_provisional=True)
    later = datetime(2026, 12, 30, 21, 30, tzinfo=timezone.utc)
    run_due(store, client, later)
    assert store.snapshots("odds")[-1]["made_at"] == later.isoformat()


def test_deduction_reaches_the_odds(store, client, world, monkeypatch):
    real = jobs.parse_espn_table
    def docked(raw):
        t = real(raw)
        return {**t, "Hull": sources.Standing(t["Hull"].played, t["Hull"].points - 6)}
    monkeypatch.setattr(jobs, "parse_espn_table", docked)
    run_due(store, client, NOW + timedelta(hours=1))
    assert store.deductions("2627") == {"Hull": 6}
    assert store.snapshots("odds")[-1]["made_at"] == (NOW + timedelta(hours=1)).isoformat()


def test_predictions_are_frozen_before_kickoff(store, client):
    assert store.snapshots("prediction") == []  # more than 48 hours away
    run_due(store, client, NOW + timedelta(hours=12))
    first = store.snapshots("prediction")
    assert len(first) == 10 and sum(first[0]["probs"]) == pytest.approx(1)
    run_due(store, client, NOW + timedelta(hours=20))
    assert store.snapshots("prediction") == first


def test_late_prediction_is_not_recorded(store, client):
    run_due(store, client, datetime(2026, 12, 30, 19, 31, tzinfo=timezone.utc))
    assert store.snapshots("prediction") == []


def test_live_window(store, client):
    fixtures = store.fixtures("2627")
    kickoff = datetime(2026, 12, 30, 19, 30, tzinfo=timezone.utc)
    assert not is_live(fixtures, kickoff - timedelta(minutes=11))
    assert is_live(fixtures, kickoff - timedelta(minutes=10)) and is_live(fixtures, kickoff + timedelta(hours=2))
    assert not is_live(fixtures, kickoff + timedelta(hours=5))


def test_model_uses_the_tuned_settings():
    assert vars(jobs.MODEL) == json.loads(BACKTEST.read_text())["chosen"]
