import json
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import httpx
import numpy as np
import pytest

from tests.world import NOW
from united import jobs
from united.sources import BadPayload
from united.styles import KINDS, MEASURES, TeamMatch, parse_style, shot_kind, style_of

RAW = (Path(__file__).parent / "fixtures" / "espn_style.json").read_bytes()
START = datetime(2026, 8, 22, 14, tzinfo=timezone.utc)


def test_real_match_is_read():
    united, forest = parse_style(RAW)
    assert (united.team, united.formation, forest.formation) == ("Manchester United", "4-2-3-1", "3-4-2-1")
    assert (united.possession, united.passes, united.long_balls, united.crosses, united.shots) == (55.1, 528, 44, 15, 16)
    assert united.scored == {"set piece": 2} and forest.scored == {}
    assert len(united.starters) == 11 and list(united.starters.values()).count("G") == 1
    assert set(united.kinds) <= set(KINDS) and sum(united.kinds.values()) == 16 and united.kickoff.year == 2026


@pytest.mark.parametrize("text, kind", [
    ("Attempt blocked. A (X) header from the centre of the box is blocked. Assisted by B with a cross.", "cross"),
    ("Attempt saved. A (X) header from the box is saved. Assisted by B with a cross following a corner.", "set piece"),
    ("Attempt missed. A (X) from a direct free kick misses.", "set piece"),
    ("Goal! X 2, Y 2. A (X) converts the penalty with a right footed shot.", "penalty"),
    ("Penalty saved. A (X) right footed shot saved by B (Y).", "penalty"),
    ("Attempt missed. A (X) shot from the box. Assisted by B with a through ball following a fast break.", "fast break"),
    ("Attempt missed. A (X) shot from the box. Assisted by B with a through ball.", "through ball"),
    ("Attempt missed. A (X) right footed shot from outside the box is high.", "long shot"),
    ("Attempt missed. A (X) right footed shot from the centre of the box is high.", "open play"),
])
def test_kinds_of_shot(text, kind):
    assert shot_kind(text) == kind


def test_other_events_are_not_shots():
    assert shot_kind("Penalty conceded by A (X) after a foul in the penalty area.") is None
    assert shot_kind("Own Goal by A, X. Y 1, X 0.") is None


def test_empty_numbers_are_dropped_not_zero():
    data = json.loads(RAW)
    for s in data["boxscore"]["teams"][0]["statistics"]:
        s["displayValue"] = "0"
    assert [r.team for r in parse_style(json.dumps(data).encode())] == ["Nottingham Forest"]


def test_maintenance_page_is_rejected():
    with pytest.raises(BadPayload):
        parse_style(b"<!DOCTYPE html>Back soon")


def season(rounds=17, special=None, seed=0):
    """Twenty clubs that truly differ: club i has 40 + i percent possession, and club 0 may be given its own numbers."""
    rng, rows = np.random.default_rng(seed), []
    for r in range(rounds):
        for i in range(20):
            shots = int(rng.poisson(13)) + 1
            chance = 0.1 + 0.01 * i
            if i == 0 and special:
                chance = special
            crossed = int(rng.binomial(shots, chance))
            rows.append(TeamMatch(str(r * 10 + i // 2), f"club {i}", START + timedelta(days=7 * r), "3-4-3" if i == 0 and r < 9 else "4-3-3",
                                  float(rng.normal(40 + i, 6)), 450, 45, 15, shots, {"cross": crossed, "open play": shots - crossed}, {}, {}))
    return rows


def test_no_matches_gives_the_league_average():
    s = style_of(season(), "nobody", None)
    assert s.matches == 0 and s.formation is None
    assert all(m.value == pytest.approx(m.league) and m.low < m.value < m.high for k, m in s.measures.items() if k in ("possession", "cross"))


def test_more_matches_move_further_from_average_and_are_surer():
    rows = season()
    few = style_of(rows, "club 19", (START + timedelta(days=7 * 15)).date()).measures["possession"]
    many = style_of(rows, "club 19", None).measures["possession"]
    assert many.league < few.value + 3 and many.value > 54
    assert abs(few.value - few.league) < abs(many.value - many.league) + 3 and few.high - few.low > many.high - many.low


def test_shares_use_the_number_of_shots():
    s = style_of(season(special=0.6), "club 0", None).measures["cross"]
    assert s.value > s.league + 0.2 and 0 <= s.low < s.high <= 1


def test_only_matches_since_the_manager_arrived_count():
    rows = season()
    s = style_of(rows, "club 0", (START + timedelta(days=7 * 9)).date())
    assert s.matches == 8 and s.formation == "4-3-3" and style_of(rows, "club 0", None).formation == "3-4-3"


def test_kinds_add_up_to_one():
    s = style_of(season(), "club 3", None)
    assert sum(s.measures[k].value for k in KINDS) == pytest.approx(1) and set(s.measures) == {*MEASURES, *KINDS}


def test_nothing_held_gives_nothing():
    assert style_of([], "club 0", None) is None


def test_styles_are_collected_once(empty, client, world, monkeypatch):
    from dataclasses import replace
    from united.lineups import parse_summary
    from tests.world import summary
    monkeypatch.setattr(jobs, "_JOBS", {"styles": jobs._JOBS["styles"]})
    monkeypatch.setattr(jobs, "current_season", lambda store, now: "2627")
    base = parse_summary(json.dumps(summary("1000")).encode())
    empty.save_league_matches([replace(base, id=i, season="2627", league=league) for i, league in (("1", "eng.1"), ("2", "eng.1"), ("3", "esp.1"))])
    world.broken["event="] = httpx.Response(200, content=RAW)
    jobs.run_due(empty, client, NOW)
    assert len(empty.styles("2627")) == 4 and len([c for c in world.calls if "event=" in c]) == 2
    world.calls.clear()
    jobs.run_due(empty, client, NOW + timedelta(hours=2))
    assert not [c for c in world.calls if "event=" in c] and empty.styles("2526") == []


def test_manager_is_set():
    from united.config import MANAGER
    assert isinstance(MANAGER[0], str) and isinstance(MANAGER[1], date) and MANAGER[1] <= date.today()


def test_clubs_that_do_not_differ_still_give_a_range():
    """Every club has the same 10% of crosses here, but 17 matches cannot prove that."""
    from dataclasses import replace
    rng = np.random.default_rng(3)
    rows = [replace(r, kinds={"cross": (k := int(rng.binomial(r.shots, 0.1))), "open play": r.shots - k}) for r in season()]
    for club in ("club 0", "club 7"):
        m = style_of(rows, club, None).measures["cross"]
        assert m.high - m.low > 0.01 and m.low < 0.1 < m.high


@pytest.mark.parametrize("rounds", [1, 2])
def test_start_of_a_season_claims_little(rounds):
    rng = np.random.default_rng(3)
    rows = [TeamMatch(f"{c}-{r}", f"Club {c}", datetime(2027, 8, 14 + r, tzinfo=timezone.utc), "4-3-3", 72.0 if c == 0 else float(rng.normal(50, 9)),
                      450, 50, 15, 13, {"open play": 13}, {}, {}) for c in range(20) for r in range(rounds)]
    m = style_of(rows, "Club 0", None).measures["possession"]
    assert 50 < m.value < 68 and m.high - m.low > 6
