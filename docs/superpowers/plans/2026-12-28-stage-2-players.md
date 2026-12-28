# Stage 2: Players, Ratings and Injuries Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Give every United player an expected rating before each match and an actual rating with reasons after it, and let injuries move the season odds if that proves to help.

**Architecture:** Past player matches train a rating forecaster that competes against a simple form average. FPL supplies this season's matches and injuries. Availability becomes an attack and defence adjustment to the stage 1 model, switched on only if it improves held-out predictions.

**Tech Stack:** Stage 1's, plus scikit-learn.

**Spec:** docs/superpowers/specs/2026-12-28-united-command-centre-design.md

## Global Constraints

- All stage 1 constraints still apply (`2026-12-28-stage-1-odds-and-home.md`).
- Ratings are always described as this app's own, never as official ratings.
- Settings are chosen on seasons 2223 to 2425. Season 2526 is the held-out test and is used once.
- Expected ratings are saved before kick-off and never edited. A rating without one says "No forecast recorded".
- Player ids are FPL `code` values, which stay the same between seasons.

## Facts the plan relies on (checked 2026-12-28)

- `vaastav/Fantasy-Premier-League` (MIT) has `gws/merged_gw.csv` and `players_raw.csv` for 2022-23 onwards, about 7,800 appearances of 60+ minutes a season; all ids map to codes. Its 2026-27 file stops at gameweek 10, so this season comes from FPL.
- FPL `event/{gw}/live/` has every player's stats for a gameweek; `element-summary/{id}/` has one player's matches, one row per fixture.
- `bps` (FPL performance points) exists in every season, but its rules change: goalkeepers averaged 18.6 in 2023-24 and 12.6 in 2024-25. Tackles, recoveries and clearances exist only from 2025-26.

## Review Focus

1. A new signing with no Premier League history: shows a forecast at the position average, marked low confidence (Task 2).
2. Two matches in one gameweek: rated separately (Task 1).
3. A player leaves or goes on loan (status `u`): off the squad list, past ratings kept (Task 4).
4. A substitute with few minutes: "Not rated" under 20 minutes, no extreme score (Task 2).
5. An injury with "75% chance": counts as 25% missing, not fully out (Task 3).

---

### Task 1: Player data

**Files:** Create `united/players.py`; modify `united/sources.py`, `united/store.py`, `united/jobs.py`; test `tests/test_players_data.py`, samples in `tests/fixtures/`

**Produces:**
- `PlayerMatch(season, code, name, position, team, opponent, home, kickoff, minutes, started, bps, goals, assists, xg, xa, saves, conceded, xg_conceded, tackles, recoveries, clearances)`; the last three may be `None`; `position` in `"GK" | "DEF" | "MID" | "FWD"`
- `SquadPlayer(code, fpl_id, name, position, status, chance, news, news_at)`; `chance` is 0 to 1
- `parse_past_players(merged, raw, season)`, `parse_player_history(raw, player, teams)`, `parse_squad(bootstrap, team)`, `parse_gameweek(raw, bootstrap)`
- `Store.save_player_matches`, `.player_matches(season=None, team=None)`, `.save_squad`, `.squad()`
- Jobs: `squad` (15 min); `player_matches` (runs when a finished United fixture has no player rows, and hourly for 24 h afterwards because FPL revises points); past seasons once

- [ ] **Step 1: Failing tests**

```python
def test_double_gameweek_gives_two_matches(): assert len(parse_player_history(DOUBLE, BRUNO, TEAMS)) == 2
def test_available_player_without_a_percentage_is_fully_available(): assert squad["B.Fernandes"].chance == 1
def test_doubtful_injured_and_departed(): assert [squad[n].chance for n in ("Cunha", "Yoro", "Bayindir")] == [0.75, 0, 0]
def test_same_code_across_seasons(): assert bruno_2526.code == bruno_2627.code
def test_revised_points_replace_old_ones(store): ...  # save bps 31, then 33: one row, 33
def test_maintenance_page_is_rejected(parse): ...     # every new parser raises BadPayload
```

- [ ] **Step 2:** Run; expect failures. Implement; run; expect pass. Rows with an assistant-manager position (`AM`) are dropped.
- [ ] **Step 3:** Load real data in parallel. Expect 7,800 to 7,860 appearances of 60+ minutes for each full season and 17 rows for Bruno Fernandes this season.
- [ ] **Step 4:** Commit "Add player data".

### Task 2: Ratings and forecasts

**Files:** Create `united/ratings.py`, `united/forecast.py`, `united/player_backtest.json`, `docs/rating-accuracy.md`; test `tests/test_ratings.py`, `tests/test_forecast.py`

**Produces:**
- `Scale.from_matches(matches) -> Scale`; `rate(m, scale) -> float | None`
- `reasons(m, expected: Expected) -> list[str]` (at most three, largest effect first)
- `Expected(rating, low, high, stats: dict[str, float], confidence: "high" | "medium" | "low")`
- `Forecaster.train(matches, strengths_by_week)`, `.expect(player, history, fixture, strengths) -> Expected`

**Decisions:**
- **Rating:** bps compared with players of the same season, position and minutes band (20-59, 60-89, 90), turned into a percentile, then mapped to a 1-10 scale with 6.5 as the middle and about two thirds of ratings between 5.5 and 7.5. Early in a season, blend with last season's scale until a position has 200 appearances.
- **Forecast inputs, all known before kick-off:** time-weighted form, minutes, recent xG and xA, position, home or away, and expected goals for and against from the stage 1 model as fitted before that week.
- **Contest:** time-weighted form average, ridge regression, and gradient-boosted trees. Choose by mean absolute error on 2223-2425, test once on 2526. Ship the simplest model whose error is within the noise (95% bootstrap interval) of the best.
- `low` and `high` span the middle 80% of past forecast errors, and the held-out test must report how often they contain the real rating.
- **Reasons** compare actual with expected stats, for example "Scored from chances worth 0.07 goals" or "5 tackles, usually 2". They describe the match and never claim to be the cause.
- Confidence: high from 20 earlier rated matches, medium from 6, otherwise low.

- [ ] **Step 1: Failing tests**

```python
def test_middle_of_the_scale(): assert rate(median_midfielder, SCALE) == pytest.approx(6.5, abs=0.2)
def test_ratings_stay_in_range(): assert all(1 <= r <= 10 for r in all_ratings)
def test_brief_substitute_is_not_rated(): assert rate(replace(M, minutes=19), SCALE) is None
def test_rule_change_does_not_move_ratings(): assert mean_gk_rating("2324") == pytest.approx(mean_gk_rating("2425"), abs=0.1)
def test_forecast_ignores_the_match_itself(): assert expect_before(M) == expect_before(replace(M, bps=99))
def test_new_signing_gets_position_average(): assert e.confidence == "low" and e.rating == pytest.approx(6.5, abs=0.4)
def test_harder_opponent_lowers_a_forwards_forecast(): assert expect(vs="Arsenal").rating < expect(vs="Ipswich").rating
def test_goal_is_the_first_reason(): assert reasons(SCORED, E)[0].startswith("Scored")
```

- [ ] **Step 2:** Run; expect failures. Implement; run; expect pass.
- [ ] **Step 3:** Run the contest and the single held-out test; write the numbers, including if form alone wins. Beating a constant 6.5 is the minimum: if nothing does, stop and report.
- [ ] **Step 4:** Commit "Add player ratings and forecasts".

### Task 3: Injuries in the odds

**Files:** Create `united/availability.py`; modify `united/strength.py`, `united/season.py`, `united/jobs.py`, `united/evaluate.py`; test `tests/test_availability.py`

**Produces:**
- `missing_share(squad, matches, as_of) -> Missing(attack, defence)`: the share of a team's recent xG plus xA, and of its regular defensive and goalkeeping minutes, belonging to players expected to miss out
- `simulate(..., adjustments: dict[int, dict[str, Missing]] | None = None)`; `AVAILABILITY: Effect(attack, defence)`, zero when switched off

**Decisions:**
- Estimate the two effects on 2223-2425 from regulars who did not play; test on 2526. Switch on only if the held-out log-loss gain has a 95% interval above zero. Otherwise the effect stays 0 and the page says injuries were tested and did not clearly help.
- Past data shows who was absent, not what was known beforehand, so the test slightly flatters the effect. State this in the docs.
- Apply it to all 20 clubs using FPL news, so United are not the only side penalised. An injury affects matches until its stated return date, or the next three matches when none is given.
- A change in anyone's chance of playing triggers a rebuild, at most once every 15 minutes.

- [ ] **Step 1: Failing tests**

```python
def test_nobody_missing_changes_nothing(): assert simulate(..., adjustments={}).positions == pytest.approx(simulate(...).positions)
def test_doubt_counts_in_part(): assert missing(chance=0.75).attack == pytest.approx(0.25 * missing(chance=0).attack)
def test_missing_forward_lowers_only_attack(): assert m.attack > 0 and m.defence == 0
def test_return_date_is_respected(): assert affected(BALEBA_BACK_1_FEB) == [f for f in fixtures if f.kickoff < FEB_1]
def test_injury_news_triggers_a_rebuild(store): assert rebuild(store, NOW) is True
```

- [ ] **Step 2:** Run; expect failures. Implement; run; expect pass.
- [ ] **Step 3:** Run the held-out test, record the result in `docs/model-accuracy.md` and set `AVAILABILITY` accordingly.
- [ ] **Step 4:** Commit "Add availability to the odds".

### Task 4: Pages

**Files:** Create `united/templates/{players,player}.html`; modify `united/web.py`, `home.html`, `accuracy.html`, `base.html`, `static/style.css`, `README.md`; test `tests/test_web_players.py`

| Route | Shows |
|---|---|
| `/players` | Next match: each available player's expected rating with its likely range, then who is out or doubtful, with the news and its date. Last match: expected against actual, gap and reasons, biggest gaps first |
| `/players/{code}` | Expected and actual rating for each match this season, season average, best and worst match |
| `/` | adds "Missing for this match" and, when switched on, how many points of survival chance the absences cost |
| `/accuracy` | adds the rating forecast test |

Save expected ratings on the same 48-hour rule as match predictions. Matches already played get forecasts rebuilt from earlier data only, marked "Reconstructed".

- [ ] **Step 1: Failing tests**

```python
def test_players_page_lists_forecasts_and_absences(client): ...  # Bruno with a rating, Yoro under "Out"
def test_departed_player_is_not_listed(client): assert "Bayindir" not in page
def test_ratings_are_called_our_own(client): assert "this app's own ratings" in page
def test_unknown_player_is_404(client): assert client.get("/players/1").status_code == 404
def test_player_name_with_accents(client): assert "Šeško" in page
def test_no_forecast_is_stated(client): assert "No forecast recorded" in page
```

- [ ] **Step 2:** Run; expect failures. Implement; run; expect pass.
- [ ] **Step 3:** Check each page in a browser at 390 px and 1440 px, with no console errors or sideways scrolling.
- [ ] **Step 4:** Commit "Add player pages".
