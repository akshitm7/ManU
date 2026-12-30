"""A fake internet and season for tests."""
import copy
import json
from datetime import datetime, timedelta, timezone
from itertools import permutations
from pathlib import Path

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


_SAMPLE = json.loads((Path(__file__).parent / "fixtures" / "espn_match_own_goal.json").read_bytes())
LEAGUES = ("eng.1", "esp.1", "ger.1", "ita.1", "fra.1")


def summary(match_id):
    """A real match under another id. Matches 1000 to 1011 belong to the five leagues in turn."""
    data = copy.deepcopy(_SAMPLE)
    data["header"].update(id=match_id, league={"slug": LEAGUES[(int(match_id) - 1000) % 5]})
    return data


def club_page(stories):
    """The shape of manutd.com's listing: a card with a link, a date and a heading."""
    cards = "".join(
        f'<article data-testid="article-card"><a data-testid="article-card__floating-link" href="{link}"><span>{title}</span></a>'
        f'<div data-testid="publish-date"><span>{ago}</span></div><h5 data-testid="heading">{title}</h5></article>' for link, title, ago in stories)
    return f"<html><body>{cards}</body></html>".encode()


def rss(stories):
    items = "".join(f"<item><title><![CDATA[{t}]]></title><link>{link}</link><pubDate>{at}</pubDate></item>" for t, link, at in stories)
    return f'<?xml version="1.0"?><rss version="2.0"><channel><title>Feed</title>{items}</channel></rss>'.encode()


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
        self.elements = [
            dict(id=t * 100 + i, code=10000 + t * 100 + i, web_name=f"P{t}-{i}", element_type=kind, team=t, status="a",
                 chance_of_playing_next_round=None, news="", news_added=None)
            for t in range(1, 21) for i, kind in enumerate((1, 1, 2, 2, 2, 2, 3, 3, 3, 4, 4, 4))]
        united = [e for e in self.elements if e["team"] == NAMES.index("Man United") + 1]
        since = "2026-12-20T12:00:00Z"
        for i, changes in {
            0: dict(web_name="Lammens"),
            1: dict(web_name="Bayindir", status="u", chance_of_playing_next_round=0, news="Has joined Celta Vigo on loan"),
            2: dict(web_name="Yoro", status="i", chance_of_playing_next_round=0, news="Hamstring injury - Unknown return date"),
            6: dict(web_name="B.Fernandes"),
            9: dict(web_name="Šeško"),
            10: dict(web_name="Cunha", status="d", chance_of_playing_next_round=75, news="Knock - 75% chance of playing"),
        }.items():
            united[i].update(changes, news_added=since if "news" in changes else None)
        self.checked = 17  # gameweeks FPL has finished checking
        self.broken = {}
        self.league_years = {}  # by big five match id
        self.calls = []

    def gameweek(self):
        return max((n // 10 + 1 for n, f in enumerate(self.fixtures) if f["finished_provisional"]), default=0)

    def appearances(self, f):
        """Everyone except the reserve goalkeeper plays; the numbers depend only on the match and player."""
        if not f["finished_provisional"]:
            return []
        rows = []
        for e in self.elements:
            if e["team"] in (f["team_h"], f["team_a"]) and e["id"] % 100 != 1:
                rng = np.random.default_rng([f["id"], e["id"]])
                goal = int(rng.random() < 0.05 * e["element_type"])
                rows.append(dict(
                    element=e["id"], fixture=f["id"], was_home=e["team"] == f["team_h"], minutes=90, starts=1, yellow_cards=0, red_cards=0,
                    own_goals=0, penalties_missed=0,
                    kickoff_time=f["kickoff_time"], bps=int(rng.normal(14, 6)) + 20 * goal, goals_scored=goal, assists=0,
                    expected_goals=f"{rng.random() * 0.1 * e['element_type']:.2f}", expected_assists="0.10",
                    saves=3 if e["element_type"] == 1 else 0, goals_conceded=1, expected_goals_conceded="1.20",
                    tackles=int(rng.poisson(1.5)), recoveries=int(rng.poisson(4)),
                    clearances_blocks_interceptions=int(rng.poisson(3))))
        return rows

    def past(self, url):
        """Ten rounds of an earlier season with the same players."""
        if "players_raw" in url:
            return ("id,code,web_name\n" + "\n".join(f"{e['id']},{e['code']},{e['web_name']}" for e in self.elements)).encode()
        year = int(url.split("/data/")[1][:4])
        lines = ["name,position,team,element,fixture,was_home,kickoff_time,minutes,starts,bps,goals_scored,assists,"
                 "expected_goals,expected_assists,saves,goals_conceded,expected_goals_conceded,yellow_cards,red_cards,"
                 "own_goals,penalties_missed"]
        by_id = {e["id"]: e for e in self.elements}
        for n, f in enumerate(self.fixtures[:100]):
            when = datetime(year, 9, 1, 14, tzinfo=timezone.utc) + timedelta(days=7 * (n // 10))
            for r in self.appearances({**f, "id": year * 1000 + f["id"]}):
                e = by_id[r["element"]]
                lines.append(f"{e['web_name']},{('GK', 'DEF', 'MID', 'FWD')[e['element_type'] - 1]},"
                             f"{_CLUBS[NAMES[e['team'] - 1]][0]},{e['id']},{f['id']},{r['was_home']},"
                             f"{when:%Y-%m-%dT%H:%M:%SZ},90,1,{r['bps']},{r['goals_scored']},0,{r['expected_goals']},0.10,"
                             f"{r['saves']},1,1.20,0,0,0,0")
        return "\n".join(lines).encode()

    def handler(self, request):
        url = str(request.url)
        self.calls.append(url)
        for part, response in self.broken.items():
            if part in url:
                if isinstance(response, Exception):
                    raise response
                return response
        if "manutd.com" in url:
            return httpx.Response(200, content=club_page([("/en/news/one", "Club story", "2 hours ago")]))
        for part, name in (("bbci", "BBC Sport"), ("guardian", "The Guardian"), ("skysports", "Sky Sports")):
            if part in url:
                return httpx.Response(200, content=rss([(f"{name} story", f"https://{part}.example/1", "Mon, 28 Dec 2026 09:00:00 GMT")]))
        if "news?team" in url:
            return httpx.Response(200, json={"articles": [
                {"headline": "ESPN story", "published": "2026-12-28T08:00:00Z", "links": {"web": {"href": "https://espn.example/1"}}}]})
        if "football-data" in url:
            return httpx.Response(200, content=self.csv(url))
        if "vaastav" in url:
            return httpx.Response(200, content=self.past(url))
        if "bootstrap" in url:
            return httpx.Response(200, json={
                "teams": [{"id": i + 1, "name": _CLUBS[n][0]} for i, n in enumerate(NAMES)],
                "elements": self.elements,
                "events": [{"id": g, "finished": g <= self.checked, "data_checked": g <= self.checked, "is_current": g == self.gameweek()}
                           for g in range(1, 39)]})
        if "/live/" in url:
            gw = int(url.split("/event/")[1].split("/")[0])
            return httpx.Response(200, json={"elements": [
                {"id": r["element"], "stats": r, "explain": [{"fixture": r["fixture"]}]}
                for f in self.fixtures[(gw - 1) * 10:gw * 10] for r in self.appearances(f)]})
        if "element-summary" in url:
            pid = int(url.rstrip("/").split("/")[-1])
            return httpx.Response(200, json={"history": [
                r for f in self.fixtures if pid // 100 in (f["team_h"], f["team_a"])
                for r in self.appearances(f) if r["element"] == pid]})
        if "fantasy" in url:
            return httpx.Response(200, json=self.fixtures)
        league = next((x for x in LEAGUES if f"/{x}/" in url), None)
        if "scoreboard?dates=" in url:
            ids = [str(i) for i in range(1000, 1012) if LEAGUES[(i - 1000) % 5] == league] if "dates=2025" in url else []
            return httpx.Response(200, json={"events": [
                {"id": i, "season": {"year": self.league_years.get(i, 2025)}, "status": {"type": {"completed": True}}} for i in ids]})
        if "summary?event=" in url:
            return httpx.Response(200, json=summary(url.split("event=")[1]))
        if "/athletes/" in url:
            return httpx.Response(200, content=(Path(__file__).parent / "fixtures" / "espn_player_stats.json").read_bytes())
        if "/roster" in url:
            return httpx.Response(200, json={"team": {"displayName": f"Club {league}"}, "athletes": [
                {"id": f"{league}-{i}", "displayName": f"Player {i}", "age": 20 + i} for i in range(3 if "/teams/1/" in url else 0)]})
        if url.endswith("/teams"):
            return httpx.Response(200, json={"sports": [{"leagues": [{"teams": [
                {"team": {"id": i, "displayName": n}} for i, n in (("1", f"Club {league}"), ("2", "Real Sociedad"), ("3", "Valencia"))]}]}]})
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
