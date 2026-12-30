# Stage 3: Signings Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Show where United are weakest and five players from the big five leagues who would help most, with evidence, estimated points added and a confidence level.

**Architecture:** Every big five league match since 2022 is split into the stretches between substitutions. A regression on those stretches estimates how much each player adds to goals scored and prevents in goals conceded. Swapping a candidate for United's current players shifts United's strengths in the stage 1 model, and the season is simulated again.

**Tech Stack:** Existing (numpy, scipy sparse, httpx, FastAPI). No new dependencies.

**Spec:** docs/superpowers/specs/2026-12-28-united-command-centre-design.md

## Global Constraints

- All earlier constraints apply. Python 3.13, free sources only, no bypassing of blocks, 127.0.0.1 only.
- No transfer fees, wages or claims that a player is available. The page says so.
- Settings are chosen on seasons up to 2024/25. 2025/26 is the held-out test and is used once. This season is never used for choosing.
- At most 6 ESPN requests at once. Heavy work never runs while a Premier League match is live.
- `docs/concepts.md` gains an entry for every new idea, in its existing format.

## Facts the plan relies on (checked 2026-12-30)

- ESPN scoreboard: `site.api.espn.com/apis/site/v2/sports/soccer/{league}/scoreboard?dates={year}&limit=1000` lists a calendar year in one request. Date ranges return 400. Leagues: `eng.1 esp.1 ger.1 ita.1 fra.1`.
- ESPN `{league}/summary?event={id}`: both line-ups with positions (`CD-L`, `LB`, `AM-R`...), goals, shots, shots on target and assists per player, and timed goals and substitutions in `keyEvents`. 54 of 54 sampled matches from 2022 to 2026 had full line-ups. 6 at once gives about 7 matches a second, so about 7,800 matches take about 20 minutes, once.
- ESPN `{league}/teams/{id}/roster`: age, position and current club. Injury lists were empty, so fitness outside the Premier League is unknown.
- ESPN `sports.core.api.espn.com/.../leagues/{league}/seasons/{year}/types/1/athletes/{id}/statistics`: season totals. Minutes, shots and key passes are sound from 2022. **Tackles, interceptions and clearances are unusable before 2025/26; duels, recoveries and touches in the box exist only for 2026/27.** They are evidence on the page, never model inputs.
- Player ids stay the same between leagues. FBref blocks automated access and Understat is still down.

## Decisions for the user

1. **Realistic targets by default:** aged 18 to 28, not at a club in its league's current top four, 900 league minutes since the start of last season and 450 this season. A switch on the page includes the top-four clubs.
2. **Points are estimated two ways:** over a full 38-match season, and as the change in this season's survival chance if the player started from the next match.
3. **Five players, at most two per position,** from United's three weakest positions.

## Review Focus

1. A United player out on loan elsewhere in the big five: never suggested as a signing (Task 3).
2. A player who changed club or league mid-season: one person, both spells counted, current club shown (Task 1).
3. A match that is abandoned, awarded or missing line-ups: skipped and reported, not counted as 0-0 (Task 1).
4. A squad player who only plays beside stars: his estimate stays near average, with low confidence (Task 2).
5. The laptop sleeps during the first 20-minute download: it carries on where it stopped (Task 1).

---

### Task 1: Line-ups from the big five leagues

**Files:** Create `united/lineups.py`; modify `united/store.py`, `united/jobs.py`; test `tests/test_lineups.py`, samples in `tests/fixtures/`

**Produces:**
- `Spell(player, name, side, position, on, off, goals, assists, shots, on_target)`; `side` is `"home" | "away"`, minutes run 0 to 90
- `LeagueMatch(id, league, season, kickoff, home, away, spells, goals)`; `goals` is `[(minute, side)]`, with own goals credited to the side that benefits
- `ROLES`: `GK, RB, CB, LB, CM, W, ST`. `G`→GK; `CD*, SW`→CB; `RB, RWB`→RB; `LB, LWB`→LB; `CM*, DM*, AM, M`→CM; `LM, RM, AM-L, AM-R, LW, RW, LF, RF`→W; `F, CF*, RCF, LCF`→ST. An unknown label raises `BadPayload`. A substitute takes the role of the player replaced.
- `parse_scoreboard(raw) -> list[str]` of completed match ids; `parse_summary(raw) -> LeagueMatch | None`; `parse_roster(raw) -> list[Target]`; `Target(player, name, age, club, league)`
- `Store.save_league_matches`, `.league_matches(since=None)`, `.held_match_ids()`, `.save_targets`, `.targets()`
- Jobs: `league_matches` (every 6 h, saved in batches of 50, at most 300 a run so other jobs keep their timing); `rosters` (weekly)

- [ ] **Step 1: Failing tests**

```python
def test_substitute_takes_over_role_and_minutes():       # starter off at 73, sub on at 73, both "W"
def test_red_card_ends_a_spell():
def test_own_goal_counts_for_the_other_side():
def test_stoppage_time_goal_belongs_to_those_on_the_pitch():
def test_match_without_eleven_starters_is_skipped():     # returns None
def test_unknown_position_is_rejected():                 # BadPayload
def test_goals_match_the_final_score():                  # otherwise None: never save a contradiction
def test_interrupted_download_continues(store): ...      # second run asks only for missing ids
def test_download_waits_while_a_match_is_live(store): ...
```

- [ ] **Step 2:** Run; expect failures. Implement; run; expect pass.
- [ ] **Step 3:** Collect the real data. Expect 1,752 matches for each full season (three leagues of 380, two of 306) and under 1% skipped. Compare one season's computed minutes with ESPN's totals for 50 players; expect 95% within 3%.
- [ ] **Step 4: Commit** "Add big five line-ups"

### Task 2: What each player is worth

**Files:** Create `united/value.py`, `united/value_backtest.json`; test `tests/test_value.py`

**Consumes:** `LeagueMatch`, `Spell`

**Produces:**
- `Value(attack, defence, attack_error, defence_error, minutes)`, in log goals per match, positive is good
- `fit_values(matches, as_of, cfg) -> dict[str, Value]`; `ValueConfig(half_life_days, shrinkage, use_stats)`
- `confidence(value) -> "high" | "medium" | "low"`: by the size of the error, cut at thirds of the choosing seasons
- `python -m united.value` repeats the contest

**Method:** Each stretch gives two rows: goals by each side ~ Poisson(minutes/90 × exp(league + home + sum of own attack − sum of opponent defence)). Ridge pulls every player towards a starting guess: the average for his role, plus (if `use_stats`) what his shots, shots on target, goals and assists per 90 suggest. Red cards add a men-short term. Players who moved between leagues tie the leagues to one scale.

**The contest:** Fit on everything before a season and predict that season's goals from the line-ups that played. Rivals: (A) club strength only; (B) role averages plus stats; (C) players on/off; (D) both. Choose on 2023/24 and 2024/25; test once on 2025/26 with an interval that resamples whole matches. Then test the attack and defence parts separately.

**The rule, fixed now:** a part is used only if its held-out gain over (A) has a 95% interval above zero, measured on matches where at least one starter changed club that summer.
- Both pass: points added use both.
- Only attack passes: defenders and goalkeepers are ranked by percentiles, labelled low confidence, with no points figure.
- Neither passes: every player is ranked by percentiles with no points figure, and the page says why.

- [ ] **Step 1: Failing tests**

```python
def test_recovers_known_values():                 # simulated league, 60 players: correlation with truth > 0.7
def test_players_always_together_share_credit():  # equal values, larger errors
def test_few_minutes_stay_near_the_role_average():
def test_mover_links_two_leagues():               # stronger league's identical stats are worth more
def test_only_earlier_matches_are_used():         # changing a later match changes nothing
def test_shipped_settings_match_the_backtest_file():
```

- [ ] **Step 2:** Implement with a sparse matrix; run tests; expect pass. A full fit must take under 60 seconds.
- [ ] **Step 3:** Run the contest once and record every number, including failures, in `docs/signing-accuracy.md`. Apply the rule.
- [ ] **Step 4: Commit** "Estimate what each player is worth"

### Task 3: Weak positions, the shortlist and points added

**Files:** Create `united/signings.py`; modify `united/season.py`, `united/jobs.py`; test `tests/test_signings.py`

**Consumes:** `Value`, `Target`, `simulate`, `Strengths`

**Produces:**
- `weak_roles(values, matches) -> list[Weakness]`; `Weakness(role, gap, players)`: United's minutes-weighted value this season minus the median Premier League club's, in goals per match, worst first
- `shifted(s: Strengths, team, attack, defence) -> Strengths` in `season.py`
- `Pick(player, role, points, low, high, survival, confidence, strengths, doubts)`
- `shortlist(..., include_top_clubs: bool) -> list[Pick]`
- Job `signings`: after `league_matches` or `rosters` changes, saves a `signings` snapshot with both lists

**Points added:** the candidate takes 80% of the minutes from United's current players in that role. Simulate 38 matches against this season's clubs before and after with the same random draws, so luck cancels out. `low` and `high` repeat this across the value's 80% range. Survival uses the real remaining fixtures.

**Evidence:** the three best and one worst of his figures as percentiles against the same role in the big five, each beside United's current player. Defensive figures use 2025/26 onwards only.

- [ ] **Step 1: Failing tests**

```python
def test_weakest_role_is_found():                        # a poor left-back in an average team
def test_identical_player_adds_nothing():                # points == 0 exactly
def test_better_player_adds_points_and_survival():
def test_no_more_than_two_per_role_and_five_in_all():
def test_filters():                                      # age 29, 899 minutes, top-four club, United: all left out
def test_united_loanee_is_not_a_signing():               # matched by name to an FPL squad entry with status "u"
def test_top_club_players_appear_when_included():
def test_too_few_candidates_gives_a_shorter_list():
```

- [ ] **Step 2:** Implement; run; expect pass.
- [ ] **Step 3:** Run on real data and sanity-check by hand: each pick's club, age, role and minutes against ESPN. Record any surprise.
- [ ] **Step 4: Commit** "Rank signings for United"

### Task 4: The Signings page

**Files:** Create `united/web_signings.py`, `united/templates/signings.html`; modify `united/web.py`, `base.html`, `home.html`, `style.css`, `accuracy.html`, `README.md`, `docs/concepts.md`; test `tests/test_web_signings.py`

**Page:** a chart of United's gap in all seven roles; five ranked players with club, age, points added with its range, survival before and after, confidence, how he helps and one doubt; the top-clubs switch; a note on what is not known (fee, wages, willingness, fitness abroad). Home gains one line with the weakest role and the top pick.

- [ ] **Step 1: Failing tests**

```python
def test_page_lists_five_with_evidence_and_doubts():
def test_switch_includes_top_clubs():                    # /signings?top=1
def test_unknowns_are_stated():                          # "fee", "wages"
def test_collecting_state_shows_progress():              # "2,400 of 7,800 matches"
def test_no_points_figure_when_a_part_failed_its_test():
def test_page_carries_the_current_version():             # no reload loop
```

- [ ] **Step 2:** Implement; run; expect pass.
- [ ] **Step 3:** Add to `docs/concepts.md`: plus-minus, sparse matrices, collinearity, common random numbers, transfer between groups, and anything else the build used.
- [ ] **Step 4:** Check in a real browser at 1440 and 390 px: no overflow, no console errors, one load in 45 seconds, and real clicks on the switch and links.
- [ ] **Step 5: Commit** "Add the Signings page"
