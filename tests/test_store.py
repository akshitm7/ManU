from dataclasses import replace
from datetime import datetime, timedelta, timezone

import pytest

from united.domain import Fixture, Match
from united.store import JobState, Store

T0 = datetime(2026, 12, 28, 12, tzinfo=timezone.utc)
T1 = T0 + timedelta(hours=1)
MATCH = Match("E0", "2627", T0, "Hull", "Man United", 2, 0, 1.01, 1.83, (8.4, 4.9, 1.36))


@pytest.fixture
def store(tmp_path):
    return Store(tmp_path / "t.db")


def test_saving_twice_does_not_duplicate(store):
    store.save_matches([MATCH])
    store.save_matches([MATCH])
    assert store.matches() == [MATCH]


def test_corrected_result_replaces_the_old_one(store):
    store.save_matches([MATCH])
    store.save_matches([replace(MATCH, away_goals=1, odds=None)])
    assert store.matches() == [replace(MATCH, away_goals=1, odds=None)]


def test_fixtures_round_trip_including_undated(store):
    fixtures = [
        Fixture(1, T0, "Arsenal", "Fulham", 1, 0, True),
        Fixture(2, None, "Fulham", "Arsenal", None, None, False),
    ]
    store.save_fixtures("2627", fixtures)
    assert store.fixtures("2627") == fixtures
    assert store.fixtures("2526") == []


def test_deductions_are_replaced(store):
    store.save_deductions("2627", {"Hull": 6})
    store.save_deductions("2627", {})
    assert store.deductions("2627") == {}


def test_snapshots_keep_order_and_kind(store):
    store.add_snapshot("odds", T0, {"n": 1})
    store.add_snapshot("odds", T1, {"n": 2})
    store.add_snapshot("other", T1, {"n": 3})
    got = store.snapshots("odds")
    assert [s["n"] for s in got] == [1, 2]
    assert got[0]["made_at"] == T0.isoformat() and got[0]["id"] != got[1]["id"]


def test_failed_job_keeps_last_success(store):
    store.record_job("fpl", T0, None)
    store.record_job("fpl", T1, "offline")
    assert store.job("fpl") == JobState(T1, T0, "offline")


def test_job_never_run(store):
    assert store.job("fpl") == JobState(None, None, None)
