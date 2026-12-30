"""A small league in which United have a line-up, so the lab has something to work with."""
from dataclasses import replace
from datetime import timedelta

from tests.world import NOW
from united.lineups import LeagueMatch, Spell, Target
from united.players import PlayerMatch, SquadPlayer
from united.signings import CLUB
from united.styles import TeamMatch

ELEVEN = [  # name, FPL position, role, ESPN label
    ("Lammens", "GK", "GK", "G"), ("Dorgu", "MID", "LB", "LB"), ("Shaw", "DEF", "CB", "CD-L"), ("Maguire", "DEF", "CB", "CD-R"),
    ("Dalot", "DEF", "RB", "RB"), ("Mainoo", "MID", "CM", "LM"), ("Tielemans", "MID", "CM", "RM"), ("B.Fernandes", "MID", "AM", "AM"),
    ("Mount", "MID", "W", "AM-L"), ("Mbeumo", "MID", "W", "AM-R"), ("Šeško", "FWD", "ST", "F")]
BENCH = [("Heaton", "GK", "GK"), ("Yoro", "DEF", "CB"), ("Heaven", "DEF", "CB"), ("Mazraoui", "DEF", "RB"), ("Cunha", "MID", "W"),
         ("Zirkzee", "FWD", "ST"), ("Lacey", "MID", "W")]
FULL = {"B.Fernandes": "Bruno Fernandes", "Šeško": "Benjamin Sesko"}
GOALS = {"FWD": 0.5, "MID": 0.25, "DEF": 0.04, "GK": 0.0}
CODES = {name: 500 + i for i, (name, *_) in enumerate(ELEVEN + BENCH)}


def fill(store, rival="Sunderland", out=("Yoro",), season="2627", rounds=12):
    """United have played the same eleven every week. Heaven has never played; the rest of the bench came on."""
    squad = [SquadPlayer(CODES[n], CODES[n], n, pos, "Man United", "i" if n in out else "d" if n == "Cunha" else "a",
                         0.0 if n in out else 0.5 if n == "Cunha" else 1.0, "", None) for n, pos, *_ in ELEVEN + BENCH]
    others = [p for p in store.squad() if p.team != "Man United"]
    store.save_squad(others + squad)
    full = lambda n: FULL.get(n, f"Someone {n}")
    store.save_targets([Target(f"p{CODES[n]}", full(n), 24, CLUB, "eng.1") for n in CODES])
    matches, rows, styles = [], [], {}
    for r in range(rounds):
        when = NOW - timedelta(days=7 * (rounds - r))
        spells = [Spell(f"p{CODES[n]}", full(n), "home", role, 0, 90, int(pos == "FWD" and r % 2 == 0), 0, 3, 1, 0) for n, pos, role, _ in ELEVEN]
        spells += [Spell(f"p{CODES[n]}", full(n), "home", role, 80, 90, 0, 0, 0, 0, 0) for n, pos, role in BENCH if n not in ("Heaven", "Heaton")]
        spells += [Spell(f"r{i}", f"Rival {i}", "away", role, 0, 90, int(role == "ST"), 0, 2, 1, 0) for i, (_, _, role, _) in enumerate(ELEVEN)]
        matches.append(LeagueMatch(f"m{r}", "eng.1", season, when, CLUB, rival, tuple(spells), ((20.0, "home"), (70.0, "away"))))
        for n, pos, *_ in ELEVEN + BENCH:
            minutes = 90 if n in {e[0] for e in ELEVEN} else 0 if n in ("Heaven", "Heaton") else 10
            if minutes:
                rows.append(PlayerMatch(season, CODES[n], n, pos, "Man United", rival, True, when, minutes, minutes == 90, 10, 0, 0,
                                        GOALS[pos] * minutes / 90, GOALS[pos] / 2 * minutes / 90, 0, 1, 1.0, 1, 1, 1))
        kinds = {"cross": 4, "open play": 6, "long shot": 4, "set piece": 2}
        styles[f"m{r}"] = [
            TeamMatch(f"m{r}", CLUB, when, "4-2-3-1", 55.0, 500, 50, 15, 16, kinds, {"cross": 1}, {f"p{CODES[n]}": label for n, _, _, label in ELEVEN}),
            TeamMatch(f"m{r}", rival, when, "4-4-2", 45.0, 400, 70, 18, 11, {"open play": 7, "cross": 4}, {"open play": 1}, {})]
    with store._db() as db:
        db.execute("DELETE FROM league_matches")
        db.execute("DELETE FROM player_matches WHERE team = 'Man United' AND season = ?", (season,))
    store.save_league_matches(matches)
    store.save_player_matches(rows)
    store.save_styles(season, styles)
    return CODES


def change(store, who, **values):
    store.save_squad([replace(p, **values) if p.name == who and p.team == "Man United" else p for p in store.squad()])
