import os

os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")  # tests already run on several cores

import shutil
import time
from datetime import datetime, timedelta, timezone
from itertools import permutations

import httpx
import numpy as np
import pytest

from tests.world import NOW, World
from united import jobs, sources
from united.domain import Fixture, Match
from united.jobs import run_due
from united.store import Store

START = datetime(2025, 8, 15, 14, tzinfo=timezone.utc)
TEAMS = [chr(ord("A") + i) for i in range(20)]


def play(attack, defence, rng, start=START, season="2526", rounds=1):
    """Simulated results where the true strengths are known."""
    matches = []
    for r in range(rounds):
        for i, (h, a) in enumerate(permutations(range(len(attack)), 2)):
            lam, mu = np.exp(0.35 + attack[h] - defence[a]), np.exp(0.1 + attack[a] - defence[h])
            matches.append(Match("E0", f"{season}{r}", start + timedelta(hours=18 * i / 1), TEAMS[h], TEAMS[a],
                                 int(rng.poisson(lam)), int(rng.poisson(mu))))
    return matches


@pytest.fixture(scope="session")
def league():
    """True strengths fall steadily from A to T, with two rounds of results."""
    rng = np.random.default_rng(1)
    strength = np.linspace(0.45, -0.45, 20)
    return strength, play(strength, strength, rng, rounds=2)


@pytest.fixture(scope="session")
def schedule(league):
    """A season with its first 190 matches played."""
    _, matches = league
    first = matches[:380]
    order = np.random.default_rng(2).permutation(380)
    return [
        Fixture(n + 1, START + timedelta(days=n // 10 * 7), first[i].home, first[i].away,
                first[i].home_goals if n < 190 else None, first[i].away_goals if n < 190 else None, n < 190)
        for n, i in enumerate(order)
    ]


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
    """A database just after the first run at NOW. The first test process builds it; the others wait and share it."""
    folder = tmp_path_factory.getbasetemp()
    if os.environ.get("PYTEST_XDIST_WORKER"):
        folder = folder.parent
    path, ready = folder / "base.db", folder / "ready"
    try:
        (folder / "building").touch(exist_ok=False)
    except FileExistsError:
        for _ in range(600):
            if ready.exists():
                return path
            time.sleep(0.1)
        raise RuntimeError("the shared test database was never finished")
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(jobs, "SIMS", 300)
        mp.setattr(jobs, "BACKFILL_SIMS", 100)
        run_due(Store(path), httpx.Client(transport=httpx.MockTransport(World().handler)), NOW)
    ready.touch()
    return path


@pytest.fixture
def store(tmp_path, collected):
    return Store(shutil.copy(collected, tmp_path / "t.db"))
