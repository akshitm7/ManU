import os

os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")  # tests already run on several cores

from datetime import datetime, timedelta, timezone
from itertools import permutations

import numpy as np
import pytest

from united.domain import Fixture, Match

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
