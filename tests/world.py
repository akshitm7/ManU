"""A fake internet and season for tests."""
import json
from datetime import datetime, timedelta, timezone
from itertools import permutations

import httpx
import numpy as np

from united import sources
from united.domain import _CLUBS
from united.season import table

NOW = datetime(2026, 12, 28, 12, tzinfo=timezone.utc)
NAMES = list(_CLUBS)
MAINTENANCE = httpx.Response(200, content=b"<!DOCTYPE html><title>We will come back soon</title>")


def round_robin(n):
    """Circle method: every team plays exactly once per round."""
    ring, rounds = list(range(n)), []
    for r in range(n - 1):
        pairs = [(ring[i], ring[n - 1 - i]) for i in range(n // 2)]
        rounds.append([(b, a) if r % 2 else (a, b) for a, b in pairs])
        ring = [ring[0], ring[-1], *ring[1:-1]]
    return rounds


class World:
    """A fake internet with a coherent season: 170 played, 210 to come, from 30 December."""

    def __init__(self):
        rng = np.random.default_rng(0)
        half = round_robin(20)
        rounds = half + [[(a, h) for h, a in r] for r in half]
        pairs = [pair for r in rounds for pair in r]
        self.fixtures = []
        for n, (home, away) in enumerate(pairs):
            done = n < 170
            when = datetime(2026, 8, 21, 19, tzinfo=timezone.utc) + timedelta(days=n // 10 * 7) if done else \
                datetime(2026, 12, 30, 19, 30, tzinfo=timezone.utc) + timedelta(days=(n - 170) // 10 * 7)
            hg, ag = (int(x) for x in rng.poisson((1.6, 1.2)))
            self.fixtures.append(dict(
                id=n + 1, kickoff_time=when.isoformat(), team_h=home + 1, team_a=away + 1,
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


def united_played(world):
    united = NAMES.index("Man United") + 1
    return sum(f["finished_provisional"] and united in (f["team_h"], f["team_a"]) for f in world.fixtures)
