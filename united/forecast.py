"""What rating to expect from a player before a match, and why the real one differed.

Run `python -m united.forecast` to repeat the contest between methods and refresh the saved numbers.
"""
import json
import math
import os
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass, field
from datetime import datetime
from functools import cache
from pathlib import Path

import numpy as np

from united.domain import Match
from united.players import PlayerMatch
from united.ratings import MIDDLE, Scale, rate
from united.strength import ModelConfig, Strengths, fit

BACKTEST = Path(__file__).with_name("player_backtest.json")
POSITIONS = ("GK", "DEF", "MID", "FWD")
STATS = ("xg", "xa", "tackles", "recoveries", "clearances", "saves")
_USUAL_PRIOR = 3.0  # full matches' worth of the position's average mixed into a player's usual numbers


@dataclass(frozen=True)
class FormConfig:
    half_life: float = 40.0  # in matches
    prior: float = 8.0  # matches' worth of an average rating


@dataclass
class Form:
    """A player's past, with recent matches counting most."""
    rated: int = 0
    rating_weight: float = 0.0
    rating_sum: float = 0.0
    weight: float = 0.0
    minutes: float = 0.0
    totals: dict[str, float] = field(default_factory=lambda: dict.fromkeys(STATS, 0.0))
    stat_minutes: dict[str, float] = field(default_factory=lambda: dict.fromkeys(STATS, 0.0))

    def add(self, m: PlayerMatch, rating: float | None, cfg: FormConfig) -> None:
        fade = 0.5 ** (1 / cfg.half_life)
        self.weight = self.weight * fade + 1
        self.minutes = self.minutes * fade + m.minutes
        for s in STATS:
            value = getattr(m, s)
            if value is not None:  # some numbers are missing before 2025/26
                self.totals[s] = self.totals[s] * fade + value
                self.stat_minutes[s] = self.stat_minutes[s] * fade + m.minutes
        if rating is not None:
            self.rated += 1
            self.rating_weight = self.rating_weight * fade + 1
            self.rating_sum = self.rating_sum * fade + rating

    def average(self, cfg: FormConfig) -> float:
        return (self.rating_sum + cfg.prior * MIDDLE) / (self.rating_weight + cfg.prior)


@dataclass(frozen=True)
class Expected:
    rating: float
    low: float  # the middle 80% of past forecasts landed between low and high
    high: float
    stats: dict[str, float]  # usual numbers per 90 minutes
    confidence: str


def forms(matches: list[PlayerMatch], scale: Scale, before: datetime, cfg: FormConfig = FormConfig()) -> dict[int, Form]:
    """Every player's form just before a moment. Matches must be oldest first."""
    found: dict[int, Form] = defaultdict(Form)
    for m in matches:
        if m.kickoff < before:
            found[m.code].add(m, rate(m, scale), cfg)
    return found


def _features(form: Form, position: str, home: bool, scoring: float, conceding: float, cfg: FormConfig) -> list[float]:
    nineties = form.minutes / 90 + 2
    where = [float(position == p) for p in POSITIONS]
    attack, defence = math.log(scoring), math.log(conceding)
    return [form.average(cfg), (form.minutes + 180) / (form.weight + 3), (form.totals["xg"] + 0.2) / nineties,
            (form.totals["xa"] + 0.2) / nineties, math.log1p(form.rated), float(home), attack, defence,
            *where, *(w * attack for w in where), *(w * defence for w in where)]


@cache
def _saved() -> dict:
    return json.loads(BACKTEST.read_text(encoding="utf-8"))


def expect(form: Form, position: str, home: bool, scoring: float, conceding: float) -> Expected:
    """scoring and conceding are the goals the match model expects for and against the player's team."""
    saved = _saved()
    model = saved["model"]
    x = np.array(_features(form, position, home, scoring, conceding, FormConfig(**saved["form"])))
    rating = float((x - model["mean"]) / model["spread"] @ np.array(model["weights"]) + model["middle"])
    usual = {}
    for s in STATS:
        nineties = form.stat_minutes[s] / 90
        usual[s] = (form.totals[s] + _USUAL_PRIOR * saved["typical"][position][s]) / (nineties + _USUAL_PRIOR)
    confidence = "high" if form.rated >= 20 else "medium" if form.rated >= 6 else "low"
    bound = lambda r: min(max(r, 1.0), 10.0)
    return Expected(bound(rating), bound(rating + saved["range"][0]), bound(rating + saved["range"][1]), usual, confidence)


def reasons(m: PlayerMatch, e: Expected, rating: float) -> list[str]:
    """Up to three things that stood out, in the direction of the surprise, biggest first.

    The sizes loosely follow how FPL scores each action. They describe the match; they do not prove a cause.
    """
    found: list[tuple[float, str]] = []
    goal = {"FWD": 24, "MID": 18}.get(m.position, 12)
    chances = f"chances worth {m.xg:.2f} goals"
    if m.goals:
        found.append((goal * m.goals, f"Scored {f'{m.goals} ' if m.goals > 1 else ''}from {chances}"))
    elif m.xg >= 0.5:
        found.append((-goal * m.xg / 2, f"Did not score from {chances}"))
    if m.assists:
        found.append((9 * m.assists, f"{m.assists} assist{'s' if m.assists > 1 else ''}"))
    if m.position in ("GK", "DEF") and m.minutes >= 60:
        if m.conceded == 0:
            found.append((12, "Kept a clean sheet"))
        elif m.conceded >= 2:
            found.append((-4 * m.conceded, f"{m.conceded} goals conceded while on the pitch"))
    for count, size, text in ((m.red, 9, "Sent off"), (m.own_goals, 6, "Own goal"),
                              (m.penalties_missed, 6, "Missed a penalty"), (m.yellow, 3, "Yellow card")):
        if count:
            found.append((-size * count, text))
    for stat, size in (("tackles", 2.0), ("saves", 2.0), ("clearances", 1.0), ("recoveries", 0.7)):
        actual = getattr(m, stat)
        if actual is None or (stat == "saves" and m.position != "GK"):
            continue
        usual = e.stats[stat] * m.minutes / 90
        if abs(actual - usual) >= 2 and abs(actual - usual) * size >= 3:
            label = stat if actual != 1 else {"recoveries": "recovery"}.get(stat, stat[:-1])
            found.append(((actual - usual) * size, f"{actual} {label}, usually {usual:.0f}"))
    better = rating >= e.rating
    same_way = [(abs(size), text) for size, text in found if (size > 0) == better]
    return [text for _, text in sorted(same_way, key=lambda r: -r[0])[:3]]


# --- The contest between methods ---

def _week_rates(args: tuple[list[Match], datetime, set, ModelConfig]) -> dict:
    matches, start, games, cfg = args
    s: Strengths = fit(matches, start, cfg)
    return {game: s.rates(game[1], game[2]) for game in games}


def _game(m: PlayerMatch) -> tuple[datetime, str, str]:
    return (m.kickoff, m.team, m.opponent) if m.home else (m.kickoff, m.opponent, m.team)


def _table(rows: list[PlayerMatch], ratings: list[float | None], rates: dict, cfg: FormConfig) -> np.ndarray:
    """One row of inputs per appearance, each using only what came before it."""
    found, out = defaultdict(Form), []
    for m, r in zip(rows, ratings):
        lam, mu = rates[_game(m)]
        out.append(_features(found[m.code], m.position, m.home, *((lam, mu) if m.home else (mu, lam)), cfg))
        found[m.code].add(m, r, cfg)
    return np.array(out)


def _ridge(x: np.ndarray, y: np.ndarray, penalty: float = 300.0) -> dict:
    mean, spread = x.mean(axis=0), x.std(axis=0) + 1e-9
    z = (x - mean) / spread
    weights = np.linalg.solve(z.T @ z + penalty * np.eye(x.shape[1]), z.T @ (y - y.mean()))
    return {"mean": mean.tolist(), "spread": spread.tolist(), "weights": weights.tolist(), "middle": float(y.mean())}


def _predict(model: dict, x: np.ndarray) -> np.ndarray:
    return (x - model["mean"]) / model["spread"] @ np.array(model["weights"]) + model["middle"]


def _trees(x: np.ndarray, y: np.ndarray, new: np.ndarray) -> np.ndarray:
    from sklearn.ensemble import HistGradientBoostingRegressor
    return HistGradientBoostingRegressor(loss="absolute_error", learning_rate=0.05, max_iter=80, max_leaf_nodes=8,
                                         min_samples_leaf=80, l2_regularization=5, random_state=0).fit(x, y).predict(new)


def _interval(gain: np.ndarray) -> list[float]:
    picks = np.random.default_rng(0).integers(0, len(gain), (2000, len(gain)))
    return [float(v) for v in np.percentile(gain[picks].mean(axis=1), [2.5, 97.5])]


def contest(matches: list[Match], players: list[PlayerMatch], cfg: ModelConfig) -> dict:
    """Choose on seasons 2223 to 2425, test once on 2526, then refit the winner on all four."""
    os.environ["OPENBLAS_NUM_THREADS"] = "1"
    rows = [m for m in players if m.season in ("2223", "2324", "2425", "2526")]
    weeks = defaultdict(set)
    for m in rows:
        weeks[m.kickoff.isocalendar()[:2]].add(_game(m))
    tasks = [(matches, min(g[0] for g in games), games, cfg) for games in weeks.values()]
    with ProcessPoolExecutor(max(1, min(6, (os.cpu_count() or 2) - 1))) as pool:
        rates = {k: v for part in pool.map(_week_rates, tasks) for k, v in part.items()}
    scale = Scale.from_matches(rows)
    ratings = [rate(m, scale) for m in rows]
    y = np.array([np.nan if r is None else r for r in ratings])
    season, rated = np.array([m.season for m in rows]), ~np.isnan(y)
    folds = [(rated & (season == "2223"), rated & (season == "2324")),
             (rated & (season < "2425"), rated & (season == "2425"))]
    truth = np.concatenate([y[test] for _, test in folds])
    tables = {c: _table(rows, ratings, rates, c) for c in (FormConfig(h, k) for h in (20, 40, 80) for k in (8, 15))}

    def errors(method) -> np.ndarray:
        return np.concatenate([method(train, test) for train, test in folds]) - truth
    miss = lambda e: float(np.abs(e).mean())
    form = {c: errors(lambda _, test, x=x: x[test, 0]) for c, x in tables.items()}
    ridge = {c: errors(lambda train, test, x=x: _predict(_ridge(x[train], y[train]), x[test])) for c, x in tables.items()}
    best_form, best = (min(e, key=lambda c: miss(e[c])) for e in (form, ridge))
    x = tables[best]
    trees = errors(lambda train, test: _trees(x[train], y[train], x[test]))
    span = np.percentile(-ridge[best], [10, 90])

    train, test = rated & (season < "2526"), rated & (season == "2526")
    held = {"model": _predict(_ridge(x[train], y[train]), x[test]) - y[test],
            "form": tables[best_form][test, 0] - y[test], "constant": MIDDLE - y[test]}
    inside = (-held["model"] >= span[0]) & (-held["model"] <= span[1])
    recent = [m for m in rows if m.season == "2526"]
    typical = {}
    for p in POSITIONS:
        group = [m for m in recent if m.position == p]
        nineties = sum(m.minutes for m in group) / 90
        typical[p] = {s: sum(getattr(m, s) for m in group) / nineties for s in STATS}
    return {
        "form": vars(best), "range": span.tolist(), "typical": typical, "model": _ridge(x[rated], y[rated]),
        "choosing": {"constant": miss(MIDDLE - truth), "form": miss(form[best_form]), "regression": miss(ridge[best]),
                     "trees": miss(trees), "trees_over_regression": _interval(np.abs(ridge[best]) - np.abs(trees)),
                     "regression_over_form": _interval(np.abs(form[best_form]) - np.abs(ridge[best]))},
        "held_out": {"n": int(test.sum()), **{k: miss(e) for k, e in held.items()}, "inside_range": float(inside.mean()),
                     "gain_over_constant": _interval(np.abs(held["constant"]) - np.abs(held["model"])),
                     "gain_over_form": _interval(np.abs(held["form"]) - np.abs(held["model"]))},
    }


if __name__ == "__main__":
    from united.config import DB_PATH
    from united.jobs import MODEL
    from united.store import Store
    store = Store(DB_PATH)
    report = contest(store.matches(), store.player_matches(), MODEL)
    BACKTEST.write_text(json.dumps(report, indent=1) + "\n", encoding="utf-8")
    print(json.dumps({k: report[k] for k in ("form", "range", "choosing", "held_out")}, indent=1))
