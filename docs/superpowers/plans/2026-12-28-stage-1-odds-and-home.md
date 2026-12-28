# Stage 1: Live Data, Season Odds and Home Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A laptop app that keeps Premier League data current and shows United's next match, finishing-position odds, odds history, what-if results and prediction accuracy.

**Architecture:** One Python process runs a background refresher and a local website. Sources write to SQLite; a time-weighted goals model reads it, simulates the rest of the season, and saves a snapshot whenever results change. Pages read saved snapshots, so they open instantly and work offline.

**Tech Stack:** Python 3.13, numpy, scipy, httpx, FastAPI, uvicorn, Jinja2, tzdata, pytest. Plain CSS and JavaScript (no Node).

**Spec:** docs/superpowers/specs/2026-12-28-united-command-centre-design.md

**Later stages, each with its own plan:** 2 players, ratings and injury-aware predictions; 3 signings; 4 news and My calls.

## Global Constraints

- Windows 11, Python 3.13; no Node or Docker.
- Serve on `127.0.0.1:8717` only.
- Database and virtual environment live in `%LOCALAPPDATA%\UnitedCommandCentre`, never in the OneDrive project folder.
- Free sources only; never bypass a site that blocks automated access.
- Every panel shows its data's age; failures are visible; no invented numbers.
- Accuracy is reported only on matches predicted before kick-off or held out from fitting.
- Tests never use the network; they read small saved samples in `tests/fixtures/`.
- Store times in UTC; display Europe/London and the laptop's own time zone.

## Review Focus

1. Laptop wakes after hours asleep or offline: old data stays up with its age, and overdue jobs run once (Task 4).
2. A source answers "200 OK" with a maintenance page or unknown team name: reject it and keep the last good data (Task 2).
3. A postponed match with no date: still counted and simulated as unplayed (Task 3).
4. A points deduction: our table matches the official table (Task 3).
5. App started twice: the second start opens the browser and exits (Task 6).

## Files

| File | Responsibility |
|---|---|
| `pyproject.toml`, `.gitignore`, `scripts/setup.ps1` | dependencies and install |
| `united/config.py` | paths, port, `TEAM = "Man United"`, season code |
| `united/domain.py` | `Match`, `Fixture`, team-name mapping |
| `united/store.py` | SQLite access |
| `united/sources.py` | download and parse the three sources |
| `united/strength.py` | goals model |
| `united/season.py` | table and season simulation |
| `united/evaluate.py` | walk-forward accuracy |
| `united/jobs.py` | what to refresh and when |
| `united/web.py`, `united/templates/`, `united/static/` | pages |
| `united/__main__.py`, `scripts/autostart.ps1` | start the app; opt in to start at login |

---

### Task 1: Project, domain types and storage

**Files:** Create `pyproject.toml`, `.gitignore`, `scripts/setup.ps1`, `united/__init__.py`, `united/config.py`, `united/domain.py`, `united/store.py`; test `tests/test_domain.py`, `tests/test_store.py`

**Produces:**
- `Match(division, season, date, home, away, home_goals, away_goals, home_xg, away_xg, odds)`; goals, xG and `odds: tuple[float, float, float]` may be `None`
- `Fixture(id, kickoff, home, away, home_goals, away_goals, finished)`; `kickoff` may be `None`
- `canonical(source: str, name: str) -> str`; canonical names are football-data.co.uk's; raises `UnknownTeam`
- `season_code(day: date) -> str`
- `Store(path)`: `save_matches(list[Match])`, `matches() -> list[Match]`, `save_fixtures(season, list[Fixture])`, `fixtures(season) -> list[Fixture]`, `save_deductions(season, dict[str, int])`, `deductions(season)`, `add_snapshot(kind, made_at, payload: dict)`, `snapshots(kind) -> list[dict]`, `record_job(name, at, error: str | None)`, `job(name) -> JobState(last_attempt, last_success, error)`

- [ ] **Step 1:** `setup.ps1` creates the virtual environment at the constrained path and installs the project with its `dev` extra. Run it; `python -m pytest --version` in that environment succeeds.
- [ ] **Step 2: Failing tests**

```python
def test_names_agree():
    assert canonical("fpl", "Man Utd") == canonical("espn", "Manchester United") == "Man United"
    assert canonical("fpl", "Spurs") == canonical("espn", "Tottenham Hotspur") == "Tottenham"

def test_unknown_team_is_an_error():
    with pytest.raises(UnknownTeam): canonical("fpl", "Real Madrid")

def test_season_code():
    assert season_code(date(2026, 12, 28)) == "2627"
    assert season_code(date(2027, 7, 1)) == "2728"

def test_saving_twice_does_not_duplicate(tmp_path, match):
    s = Store(tmp_path / "t.db"); s.save_matches([match]); s.save_matches([match])
    assert s.matches() == [match]

def test_failed_job_keeps_last_success(tmp_path):
    s = Store(tmp_path / "t.db"); s.record_job("fpl", T0, None); s.record_job("fpl", T1, "offline")
    assert s.job("fpl") == JobState(T1, T0, "offline")
```

- [ ] **Step 3:** Run; expect import failures. Implement. Map all 20 current clubs for `fpl` and `espn`. Run; expect pass.
- [ ] **Step 4:** Commit "Add project, domain types and storage".

### Task 2: Sources

**Files:** Create `united/sources.py`, `tests/fixtures/*`; test `tests/test_sources.py`

**Produces:**
- `parse_football_data(raw: bytes, season: str) -> list[Match]`
- `parse_fpl_fixtures(fixtures: bytes, bootstrap: bytes) -> list[Fixture]`
- `parse_espn_table(raw: bytes) -> dict[str, int]` (points)
- `parse_espn_scores(raw: bytes) -> list[LiveScore(home, away, home_goals, away_goals, state, clock)]`, `state` in `"pre" | "in" | "post"`
- `fetch(client: httpx.Client, url: str) -> bytes`: 20 s timeout, two retries on connection errors and 5xx
- `BadPayload`, raised by every parser on wrong content

FPL is the authority for this season's results because football-data.co.uk lags by up to a round. Football-data supplies past seasons, xG and odds (`AvgH/AvgD/AvgA`) for `E0` and `E1`, from season `2122`. A result counts once FPL's `finished_provisional` is true.

- [ ] **Step 1:** Save trimmed real samples: 5 rows of `E0` 2627 and of 2526 (no xG columns), 4 FPL fixtures with the team list, an ESPN table and scoreboard.
- [ ] **Step 2: Failing tests**

```python
def test_xg_and_odds():
    m = parse_football_data(E0_2627, "2627")[1]
    assert (m.home, m.away, m.home_goals, m.away_goals, m.away_xg) == ("Hull", "Man United", 2, 0, 1.83)

def test_older_season_has_no_xg():
    assert parse_football_data(E0_2526, "2526")[0].home_xg is None

@pytest.mark.parametrize("parse", ALL_PARSERS)
def test_maintenance_page_is_rejected(parse):
    with pytest.raises(BadPayload): parse(b"<!DOCTYPE html><title>We will come back soon</title>")

def test_undated_fixture_is_kept():
    assert any(f.kickoff is None and not f.finished for f in parse_fpl_fixtures(FIXTURES_ONE_UNDATED, TEAMS))

def test_official_points():
    assert parse_espn_table(TABLE)["Man United"] == 14
```

- [ ] **Step 3:** Run; expect failures. Implement; run; expect pass.
- [ ] **Step 4:** Download everything once, in parallel. Expect 380 `E0` matches for each finished season and 380 FPL fixtures.
- [ ] **Step 5:** Commit "Add data sources".

### Task 3: Match model and season simulation

**Files:** Create `united/strength.py`, `united/season.py`; test `tests/test_strength.py`, `tests/test_season.py`

**Produces:**
- `ModelConfig(half_life_days, shrinkage, xg_weight=0.0)`
- `fit(matches: list[Match], as_of: datetime, cfg: ModelConfig) -> Strengths`
- `score_matrix(s: Strengths, home: str, away: str) -> ndarray` (0 to 10 goals each, sums to 1)
- `outcome_probs(s, home, away) -> tuple[float, float, float]` (home, draw, away)
- `table(fixtures, deductions) -> list[Row(team, played, points, gd, gf)]`, sorted
- `find_deductions(fixtures, official: dict[str, int]) -> dict[str, int]`; call only when both sources agree on games played
- `simulate(s, fixtures, deductions, n=20000, seed=0, fixed: dict[int, Literal["H","D","A"]] | None = None) -> SeasonSim`
- `SeasonSim.position_probs(team) -> ndarray` (20 values), `.prob(team, best, worst) -> float`, `.given(fixture_id, outcome) -> SeasonSim`

**Decisions:**
- Poisson goals with attack and defence per team, home advantage and the Dixon-Coles low-score correction. Weight halves every `half_life_days`.
- Fit `E0` and `E1` together. Each team shrinks toward its division's average, so promoted clubs get a fair starting strength.
- Use only matches dated before `as_of`.
- Each simulated season draws team strengths from the fit's approximate covariance. Ignoring that uncertainty would make the odds overconfident.
- Rank by points, goal difference, goals scored, then at random (head-to-head is not modelled; say so on the page).

- [ ] **Step 1: Failing tests**

```python
def test_probabilities_are_valid(s):
    assert sum(outcome_probs(s, "Strong", "Weak")) == pytest.approx(1)
    assert outcome_probs(s, "Strong", "Weak")[0] > outcome_probs(s, "Weak", "Strong")[0]

def test_future_matches_are_ignored(history, future):
    assert outcome_probs(fit(history + future, T, CFG), "A", "B") == outcome_probs(fit(history, T, CFG), "A", "B")

def test_recovers_known_strengths(synthetic):
    assert spearman(synthetic.true_attack, fitted_attack(synthetic)) > 0.8

def test_every_position_filled_once(sim):
    assert sum(sim.position_probs(t) for t in sim.teams) == pytest.approx(np.ones(20))

def test_finished_season_is_certain(s, finished):
    assert simulate(s, finished, {}).position_probs("Champion")[0] == 1

def test_undated_match_is_simulated(s, one_undated_left):
    assert 0 < simulate(s, one_undated_left, {}).prob("A", 1, 1) < 1

def test_deduction_found_and_applied(fixtures):
    d = find_deductions(fixtures, official={**computed(fixtures), "A": computed(fixtures)["A"] - 6})
    assert d == {"A": 6} and points(table(fixtures, d), "A") == computed(fixtures)["A"] - 6

def test_winning_helps(sim, s, fixtures):
    assert sim.given(NEXT, "H").prob("A", 1, 17) > sim.given(NEXT, "A").prob("A", 1, 17)

def test_what_if_is_respected(s, fixtures):
    assert simulate(s, fixtures, {}, fixed={NEXT: "D"}).outcome_share(NEXT, "D") == 1
```

- [ ] **Step 2:** Add `SeasonSim.outcome_share(fixture_id, outcome) -> float` to the interface. Run; expect failures. Implement with vectorised numpy; run; expect pass.
- [ ] **Step 3:** Fit on real data and simulate 20,000 seasons. Expect under 10 s in total, and a computed table matching ESPN's points for all 20 clubs.
- [ ] **Step 4:** Commit "Add match model and season simulation".

### Task 4: Accuracy check and refresh jobs

**Files:** Create `united/evaluate.py`, `united/jobs.py`; test `tests/test_evaluate.py`, `tests/test_jobs.py`

**Produces:**
- `walk_forward(matches, season, cfg) -> list[Prediction(match, probs, bookmaker)]`, refitting weekly
- `score(preds) -> Accuracy(n, log_loss, brier, bookmaker_log_loss, baseline_log_loss)`; bookmaker odds have their margin removed proportionally; the baseline is the outcome frequencies of earlier seasons
- `due(name, state: JobState, now, live: bool) -> bool`
- `run_due(store, client, now) -> list[str]`
- `rebuild(store, now)`: fit, simulate, save an `"odds"` snapshot and pre-match `"prediction"` snapshots

**Decisions:**
- Choose `half_life_days` from (120, 240, 365, 540) and `shrinkage` from three values on seasons 2324 and 2425. Test once on 2526. Report that result whatever it is, including if bookmakers win.
- Run grid settings in parallel processes, at most `cpu_count() - 1`.
- `xg_weight` stays 0 because only this season has xG. Raise it only if this season's walk-forward log-loss gain has a 95% bootstrap interval above zero.
- Intervals: FPL 15 min; ESPN scores 60 s from 10 min before a kick-off until all that day's matches end, otherwise 15 min; ESPN table 60 min; football-data 6 h; failures retry after 5 min.
- Rebuild only when results, fixtures or deductions change.
- A prediction is stored once, before kick-off, and never edited. If the laptop was off, there is no prediction to score.

- [ ] **Step 1: Failing tests**

```python
def test_no_prediction_sees_its_own_result(matches):
    flipped = flip_result(matches, LAST)
    assert walk_forward(matches, "2526", CFG)[-1].probs == walk_forward(flipped, "2526", CFG)[-1].probs

def test_overdue_job_runs_once_after_sleep(store, client):
    store.record_job("fpl", NOW - timedelta(hours=9), None)
    assert run_due(store, client, NOW).count("fpl") == 1
    assert "fpl" not in run_due(store, client, NOW + timedelta(seconds=30))

def test_bad_download_keeps_old_data(store, maintenance_client):
    before = store.fixtures("2627"); run_due(store, maintenance_client, NOW)
    assert store.fixtures("2627") == before and store.job("fpl").error

def test_one_failure_does_not_stop_others(store, espn_down): assert "fpl" in run_due(store, espn_down, NOW)

def test_unchanged_results_do_not_rebuild(store):
    rebuild(store, NOW); rebuild(store, NOW); assert len(store.snapshots("odds")) == 1

def test_late_prediction_is_not_recorded(store, started_match):
    rebuild(store, started_match.kickoff + timedelta(minutes=1)); assert store.snapshots("prediction") == []
```

- [ ] **Step 2:** Run; expect failures. Implement; run; expect pass.
- [ ] **Step 3:** Run the tuning and the single 2526 test. Write the numbers to `docs/model-accuracy.md`. If the model does not beat the baseline, stop and report.
- [ ] **Step 4:** Backfill odds history by re-running the season as of each finished gameweek; mark these snapshots `"reconstructed": true`.
- [ ] **Step 5:** Commit "Add accuracy check and refresh jobs".

### Task 5: Pages

**Files:** Create `united/web.py`, `united/templates/{base,home,odds,accuracy}.html`, `united/static/{style.css,app.js}`; test `tests/test_web.py`

**Produces:** `create_app(store: Store, clock: Callable[[], datetime]) -> FastAPI`

| Route | Shows |
|---|---|
| `/` | next match or live score; win/draw/loss chances; survival, top-half and top-four odds; what a win, draw or loss does to each; table around United; last five results with xG |
| `/odds` | 20-position chart, history chart with reconstructed points marked, what-if picker |
| `/accuracy` | model, bookmakers and baseline, with match counts; backtest kept apart from live predictions |
| `GET /api/state` | snapshot id and live score, polled every 30 s to refresh the page |
| `POST /api/what-if` | body `{fixture_id: "H"|"D"|"A"}`; returns new odds beside the current ones |

Load the `frontend-design:frontend-design` and `dataviz` skills before writing markup. No club crest or official imagery. Charts are inline SVG with text alternatives. Usable at 390 px and 1440 px wide.

- [ ] **Step 1: Failing tests**

```python
def test_home_shows_match_odds_and_age(client):
    page = client.get("/").text
    assert "Sunderland" in page and "Survival" in page and "Updated" in page

def test_first_run_says_it_is_loading(empty_client):
    r = empty_client.get("/"); assert r.status_code == 200 and "Collecting data" in r.text

def test_failed_source_is_visible(client_fpl_failed): assert "FPL update failed" in client_fpl_failed.get("/").text

def test_no_certainty_from_rounding(client_tiny_chance):
    page = client_tiny_chance.get("/odds").text; assert "&lt;1%" in page

def test_what_if_rejects_finished_match(client):
    assert client.post("/api/what-if", json={str(FINISHED): "H"}).status_code == 422

def test_season_over(client_finished): assert client_finished.get("/").status_code == 200
```

- [ ] **Step 2:** Run; expect failures. Implement; run; expect pass.
- [ ] **Step 3:** Open each page at both widths and check it by eye.
- [ ] **Step 4:** Commit "Add Home, odds and accuracy pages".

### Task 6: Start, autostart and README

**Files:** Create `united/__main__.py`, `scripts/autostart.ps1`; modify `README.md`; test `tests/test_main.py`

**Produces:** `python -m united [--no-browser]`; `autostart.ps1 [-Remove]`

- [ ] **Step 1: Failing tests**

```python
def test_second_start_opens_browser_and_exits(running_app, opened):
    assert main([]) == 0 and opened == ["http://127.0.0.1:8717"]

def test_port_used_by_another_program(other_program, capsys):
    assert main([]) == 1 and "8717" in capsys.readouterr().err
```

- [ ] **Step 2:** Implement. The refresher checks for due jobs every 15 s in a background thread. Tell our app from another program using `/api/state`. Run; expect pass.
- [ ] **Step 3:** `autostart.ps1` adds a shortcut to the user's Startup folder and `-Remove` deletes it. Do not run it; the user opts in.
- [ ] **Step 4:** Start the app on real data. Confirm that Home loads, a refresh is recorded, and a second start exits.
- [ ] **Step 5:** README covers what it does, setup, sources, method, measured accuracy and limits. Commit "Add launcher and README".
