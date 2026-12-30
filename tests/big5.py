"""A made-up football world where every player's true worth is known."""
from datetime import datetime, timedelta, timezone

import numpy as np

from united.lineups import LeagueMatch, Spell

XI = ("GK", "RB", "CB", "CB", "LB", "CM", "CM", "CM", "W", "W", "ST")
START = datetime(2024, 8, 10, 14, tzinfo=timezone.utc)
LEAGUE_NAMES = ("eng.1", "esp.1")


class Big5:
    """Two leagues of clubs with 16 players each. attack[p] and defence[p] are true log-goal effects."""

    def __init__(self, seed=0, clubs=8, spread=0.12):
        self.rng = np.random.default_rng(seed)
        self.clubs = {lg: [f"{lg}-{c}" for c in range(clubs)] for lg in LEAGUE_NAMES}
        self.squad = {c: [(f"{c}-{i}", role) for i, role in enumerate(XI + ("CB", "LB", "CM", "W", "ST"))]
                      for cs in self.clubs.values() for c in cs}
        everyone = [p for s in self.squad.values() for p, _ in s]
        self.attack = dict(zip(everyone, self.rng.normal(0, spread, len(everyone))))
        self.defence = dict(zip(everyone, self.rng.normal(0, spread, len(everyone))))
        self.n = 0

    def side(self, club):
        """Eleven starters, then three swaps at 60 minutes."""
        squad, picked, bench = self.squad[club], [], []
        order = self.rng.permutation(len(squad))
        need = list(XI)
        for i in order:
            p, role = squad[i]
            if role in need:
                need.remove(role)
                picked.append((p, role))
            else:
                bench.append((p, role))
        swaps = []
        for p, role in bench:
            out = next((x for x in picked if x[1] == role and x not in [s[0] for s in swaps]), None)
            if out and len(swaps) < 3:
                swaps.append((out, (p, role)))
        return picked, swaps

    def match(self, league, season, when, home, away):
        r, sides = self.rng, {"home": self.side(home), "away": self.side(away)}
        goals, scored = [], {}
        for on, off, late in ((0.0, 60.0, False), (60.0, 90.0, True)):
            team = {s: [p for p, _ in xi if not late or p not in [o[0] for o, _ in swaps]] +
                       ([i[0] for _, i in swaps] if late else []) for s, (xi, swaps) in sides.items()}
            for s, o in (("home", "away"), ("away", "home")):
                rate = 1.35 * np.exp(0.2 * (s == "home") + sum(self.attack[p] for p in team[s]) - sum(self.defence[p] for p in team[o]))
                for _ in range(r.poisson(rate * (off - on) / 90)):
                    goals.append((float(r.uniform(on, off)), s))
                    who = team[s][int(r.integers(1, len(team[s])))]
                    scored[who] = scored.get(who, 0) + 1
        spells = []
        for s, (xi, swaps) in sides.items():
            out = {o[0] for o, _ in swaps}
            times = [(p, role, 0.0, 60.0 if p in out else 90.0) for p, role in xi] + [(i[0], i[1], 60.0, 90.0) for _, i in swaps]
            for p, role, on, off in times:
                shots = int(r.poisson(max(0.0, 1.5 + 6 * self.attack[p]) * (off - on) / 90))
                spells.append(Spell(p, f"Player {p}", s, role, on, off, scored.get(p, 0), 0, shots, shots // 2, 3 if role == "GK" else 0))
        self.n += 1
        return LeagueMatch(str(self.n), league, season, when, home, away, tuple(spells), tuple(sorted(goals)))

    def play(self, season="2425", start=START, rounds=2):
        found = []
        for league, clubs in self.clubs.items():
            pairs = [(h, a) for h in clubs for a in clubs if h != a] * rounds
            for i in self.rng.permutation(len(pairs)):
                found.append((league, pairs[i]))
        when = [start + timedelta(hours=float(h)) for h in np.linspace(0, 280 * 24, len(found))]
        order = self.rng.permutation(len(found))
        return [self.match(found[i][0], season, t, *found[i][1]) for i, t in zip(order, when)]

    def move(self, player, club):
        old = next(c for c, s in self.squad.items() if player in [p for p, _ in s])
        entry = next(x for x in self.squad[old] if x[0] == player)
        self.squad[old].remove(entry)
        self.squad[club].append(entry)
