"""How good are the predictions? Every one scored here was made without seeing its result.

Run `python -m united.evaluate` to repeat the tuning and the held-out test.
"""
import json
import os
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from dataclasses import asdict, dataclass
from itertools import groupby, product
from pathlib import Path

import numpy as np

from united.domain import Match
from united.strength import ModelConfig, fit, outcome_probs

Probs = tuple[float, float, float]
BACKTEST = Path(__file__).with_name("backtest.json")


@dataclass(frozen=True)
class Prediction:
    match: Match
    probs: Probs
    bookmaker: Probs | None
    baseline: Probs


@dataclass(frozen=True)
class Accuracy:
    n: int
    log_loss: float
    brier: float
    bookmaker_log_loss: float
    baseline_log_loss: float


def _result(m: Match) -> int:
    return 0 if m.home_goals > m.away_goals else 1 if m.home_goals == m.away_goals else 2


def fair(odds: Probs | None) -> Probs | None:
    """Bookmaker odds as probabilities, with the bookmaker's margin removed."""
    if odds is None:
        return None
    implied = [1 / o for o in odds]
    return tuple(p / sum(implied) for p in implied)


def baseline(matches: list[Match], season: str) -> Probs:
    """How often home wins, draws and away wins happened in earlier top-flight seasons."""
    seen = Counter(_result(m) for m in matches if m.division == "E0" and m.season < season)
    return tuple(seen[i] / seen.total() for i in range(3))


def walk_forward(matches: list[Match], season: str, cfg: ModelConfig) -> list[Prediction]:
    """Predict a season week by week, refitting each week on earlier matches only."""
    base = baseline(matches, season)
    wanted = sorted((m for m in matches if m.division == "E0" and m.season == season), key=lambda m: m.date)
    preds = []
    for _, week in groupby(wanted, key=lambda m: m.date.isocalendar()[:2]):
        week = list(week)
        strengths = fit(matches, week[0].date, cfg)
        preds += [Prediction(m, outcome_probs(strengths, m.home, m.away), fair(m.odds), base) for m in week]
    return preds


def live_predictions(store) -> list[Prediction]:
    """Predictions this app froze before kick-off, joined to what then happened."""
    matches = store.matches()
    results = {(m.season, m.home, m.away): m for m in matches if m.division == "E0"}
    preds = []
    for p in store.snapshots("prediction"):
        m = results.get((p["season"], p["home"], p["away"]))
        if m:
            preds.append(Prediction(m, tuple(p["probs"]), fair(m.odds), baseline(matches, m.season)))
    return preds


def _losses(preds: list[Prediction], which: str) -> np.ndarray:
    return np.array([-np.log(max(getattr(p, which)[_result(p.match)], 1e-12)) for p in preds])


def score(preds: list[Prediction]) -> Accuracy | None:
    """Lower is better. Only matches with bookmaker odds count, so all three face the same set."""
    preds = [p for p in preds if p.bookmaker]
    if not preds:
        return None
    brier = np.mean([sum((q - (i == _result(p.match))) ** 2 for i, q in enumerate(p.probs)) for p in preds])
    return Accuracy(len(preds), float(_losses(preds, "probs").mean()), float(brier),
                    float(_losses(preds, "bookmaker").mean()), float(_losses(preds, "baseline").mean()))


def xg_gain(without: list[Prediction], with_xg: list[Prediction]) -> tuple[float, float]:
    """95% bootstrap interval for how much expected goals lower the average log loss."""
    gain = _losses(without, "probs") - _losses(with_xg, "probs")
    picks = np.random.default_rng(0).integers(0, len(gain), (5000, len(gain)))
    low, high = np.percentile(gain[picks].mean(axis=1), [2.5, 97.5])
    return float(low), float(high)


def _run(args: tuple[list[Match], str, ModelConfig]) -> list[Prediction]:
    return walk_forward(*args)


def tune(matches: list[Match]) -> dict:
    """Choose settings on two seasons, then test once on the next, which played no part in choosing."""
    os.environ["OPENBLAS_NUM_THREADS"] = "1"  # one core per worker process
    grid = [ModelConfig(h, k) for h, k in product((120, 240, 365, 540), (2.0, 6.0, 15.0))]
    tasks = [(cfg, season) for cfg in grid for season in ("2324", "2425")]
    with ProcessPoolExecutor(max(1, min(len(tasks), (os.cpu_count() or 2) - 1))) as pool:
        runs = list(pool.map(_run, [(matches, season, cfg) for cfg, season in tasks]))
        by_config = {cfg: score([p for (c, _), r in zip(tasks, runs) if c == cfg for p in r]) for cfg in grid}
        best = min(grid, key=lambda cfg: by_config[cfg].log_loss)
        with_xg = ModelConfig(best.half_life_days, best.shrinkage, 0.5)
        held_out, plain, xg = pool.map(
            _run, [(matches, "2526", best), (matches, "2627", best), (matches, "2627", with_xg)])
    bookmaker = [p for p in held_out if p.bookmaker]
    picks = np.random.default_rng(0).integers(0, len(bookmaker), (5000, len(bookmaker)))
    gap = (_losses(bookmaker, "probs") - _losses(bookmaker, "bookmaker"))[picks].mean(axis=1)
    return {
        "chosen": asdict(best),
        "grid": [{**asdict(c), "log_loss": a.log_loss} for c, a in by_config.items()],
        "held_out": asdict(score(held_out)),
        "gap_to_bookmaker": [float(x) for x in np.percentile(gap, [2.5, 97.5])],
        "this_season": asdict(score(plain)),
        "xg_gain": xg_gain(plain, xg),
    }


if __name__ == "__main__":
    from united.config import DB_PATH
    from united.store import Store
    report = tune(Store(DB_PATH).matches())
    BACKTEST.write_text(json.dumps(report, indent=1) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=1))
