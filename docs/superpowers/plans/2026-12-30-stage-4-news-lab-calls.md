# Stage 4: News, My calls and Team lab Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Show United news with official stories first, let the user predict United's scores against the model, and let them rebuild the line-up and play out the next match in the current manager's style.

**Architecture:** Three pages on the existing single process. News is a scheduled job that stores headlines. Team lab changes the match model's goal rates by a small tested amount for the chosen eleven, draws a score from the same probabilities the page shows, then tells that match as a feed shaped by each side's measured style. My calls saves the user's score, line-up and the model's pick, and locks them at kick-off.

**Tech Stack:** Python 3.13, httpx, numpy, scipy, SQLite, FastAPI, Jinja2, plain JavaScript. No new dependencies.

**Spec:** `docs/superpowers/specs/2026-12-28-united-command-centre-design.md`, including "Team lab", added 2026-12-30.

## Global Constraints
- Free sources only; no bypassing of sites that block automated access. Runs on 127.0.0.1 only.
- News shows the headline, source, time and a link. Article text is never copied.
- Lab results are labelled an experiment and never change the season odds, stored predictions or accuracy page.
- Simulated matches use the word "simulated", so they cannot be taken for real results.
- Only the current manager is included. Changing him is one line in `united/config.py`.
- Every page carries the version stamp, and never reloads while the user has unsaved choices.
- Every new idea goes into `docs/concepts.md` in simple words.

## Decisions for the user
1. **Swaps move the odds by the size found in the injury test:** losing 10% of the attack means about 3% fewer goals, and the same for the defence. That test could not rule out luck, and the page says so.
2. **Style decides how goals come, not how many.** There is no evidence here that a style wins more by itself.
3. **My calls covers United's matches only.** 3 points for the exact score, 1 for the right result, for the user and for the model.
4. **No substitutions in the simulated match,** in this version.

## Review Focus
1. A line-up holding a player who is then injured, sold or suspended: the page opens, removes him and says so (Task 4).
2. Kick-off passes while the lab or a call is open: saving is refused with a clear message (Tasks 2 and 5).
3. A manager with no or few matches: his style falls back towards the league average, and the count is shown (Task 3).
4. A postponed or rearranged match: the call stays open until the new kick-off (Task 2).
5. A news site is down, or a headline contains HTML: the others still show, and the text is escaped (Task 1).

---

### Task 1: News

**Files:** Create `united/news.py`, `united/web_news.py`, `united/templates/news.html`, `tests/test_news.py`, `tests/fixtures/news_*.{html,xml,json}`. Modify `united/jobs.py`, `united/store.py`, `united/web.py`, `base.html`, `home.html`, `player.html`.

**Interfaces:**
- `Story(link: str, title: str, source: str, official: bool, at: datetime | None)`
- `parse_club(raw) -> list[Story]` from the JSON-LD list on `https://www.manutd.com/en/news/listing/mens-news`; `parse_rss(raw, source) -> list[Story]` for BBC, Guardian and Sky; `parse_espn(raw) -> list[Story]`
- `about(story, squad) -> list[int]`: codes of the United players named in the title
- `Store.save_stories(list[Story])`, `Store.stories(since) -> list[Story]`; kept 30 days; the first time a link was seen stands in for a missing date
- Job `news`, every 15 minutes. It fails only if every source fails.

- [ ] **Step 1: Write the failing tests:** `test_official_stories_come_first`, `test_each_source_is_parsed`, `test_same_link_is_kept_once_ignoring_tracking_codes`, `test_one_source_down_keeps_the_others`, `test_html_in_a_headline_is_escaped`, `test_only_web_links_are_kept` (no `javascript:`), `test_player_page_lists_his_stories`, `test_fernandes_and_fletcher_are_not_confused` (B.Fernandes, J.Fletcher and Fletcher)
- [ ] **Step 2: Run them.** Expected: FAIL, no module `united.news`.
- [ ] **Step 3: Implement.** Page: "From the club", then "From the press" by day. Home shows the two newest official stories.
- [ ] **Step 4: Run the full suite.** Expected: all pass. Check the live page shows stories from all five sources.
- [ ] **Step 5: Commit** "Add the News page"

### Task 2: My calls

**Files:** Create `united/calls.py`, `united/web_calls.py`, `united/templates/calls.html`, `tests/test_calls.py`. Modify `united/store.py`, `united/web.py`, `base.html`, `app.js`.

**Interfaces:**
- `Call(season, fixture, goals: tuple[int, int], model: tuple[int, int], lineup: dict | None, saved_at)`; goals are home then away, 0 to 10
- `likeliest(strengths, home, away) -> tuple[int, int]`: the model's most likely score
- `save_call(store, season, fixture, goals, lineup, now)`; raises `Closed` from kick-off
- `standings(store, season) -> {"you": int, "model": int, "played": int, "rows": [...]}`: 3 exact, 1 result
- `POST /api/call`; rejects a request whose `Origin` is not this app

- [ ] **Step 1: Write the failing tests:** `test_exact_result_and_wrong_score_3_1_0`, `test_call_can_change_until_kick_off_then_is_refused`, `test_postponed_match_stays_open`, `test_model_pick_is_saved_with_the_call`, `test_other_sites_cannot_save_a_call`, `test_scores_outside_0_to_10_are_refused`, `test_calls_survive_a_fixture_refresh`
- [ ] **Step 2: Run them.** Expected: FAIL, no module `united.calls`.
- [ ] **Step 3: Implement.** Page: the next match's call, then the running total and each past call beside the model's and the real score.
- [ ] **Step 4: Run the full suite.** Expected: all pass.
- [ ] **Step 5: Commit** "Add My calls"

### Task 3: How the manager plays

**Files:** Create `united/styles.py`, `tests/test_styles.py`. Modify `united/config.py` (`MANAGER = ("Mauricio Pochettino", date(2026, 11, 13))`), `united/jobs.py`, `united/store.py`.

**Interfaces:**
- `TeamMatch(match, team, kickoff, formation, possession, passes, long_balls, crosses, shots, kinds: dict[str, int], minutes: list[int])`; kinds are cross, through ball, fast break, set piece, long shot and other, read from ESPN's shot descriptions
- `parse_style(raw) -> list[TeamMatch]`; a team whose numbers ESPN left empty is dropped (12 of 169 United matches)
- `Style(formation, matches: int, measures: dict[str, Measure])`; `Measure(value, league, low, high)`
- `style_of(rows, team, since: date | None) -> Style`. Each measure is pulled towards the league average by the ratio of match-to-match spread to the spread between clubs, so few matches means close to average. Shares use shots, not matches, as their count.
- Job `styles`: this season's Premier League matches not yet held, every 6 hours, never while a match is live

- [ ] **Step 1: Write the failing tests:** `test_real_match_is_read`, `test_empty_numbers_are_dropped_not_zero`, `test_only_matches_since_the_manager_arrived_count`, `test_no_matches_gives_the_league_average`, `test_more_matches_move_further_from_average`, `test_formation_is_the_most_used`
- [ ] **Step 2: Run them.** Expected: FAIL, no module `united.styles`.
- [ ] **Step 3: Implement, then collect the real season** (about 170 matches).
- [ ] **Step 4: Check by hand.** Pochettino's 4-2-3-1 and match count agree with ESPN; print how far each measure is pulled.
- [ ] **Step 5: Run the full suite, commit** "Measure how teams play"

### Task 4: The lab's engine

**Files:** Create `united/lab.py`, `tests/test_lab.py`.

**Interfaces:**
- `FORMATIONS: dict[str, list[Slot]]`; `Slot(role, x, y)`; 4-2-3-1, 4-3-3, 4-4-2, 4-1-4-1, 3-4-2-1, 3-4-3, 3-5-2, 5-3-2, using the eight roles in `united.lineups.ROLES`
- `last_eleven(store) -> dict[int, int]` (slot to player code), from ESPN's last United line-up matched to the squad by name; unavailable players are left out and named
- `arrange(codes, formation) -> dict[int, int]`: the assignment with the least total distance between usual and new roles (`scipy.optimize.linear_sum_assignment`)
- `rates(eleven, base_eleven, players, lam, mu) -> tuple[float, float]`. Attack: the eleven's expected goals plus assists per 90, pulled towards the position's average for low minutes; own rate × exp(0.3 × relative change), using `united.availability`'s fitted size. Defence: the share of recent goalkeeping and defending minutes, same form. The last line-up gives exactly the app's own odds.
- `play(lam, mu, rho, ours: Style, theirs: Style, elevens, rng) -> SimulatedMatch(score, events)`. The score is drawn from `score_grid`, so many plays agree with the shown odds. Goal minutes follow real goal minutes. Other shots, their kinds and possession follow the styles. Shooters are drawn by expected goals, creators by expected assists.
- `repeat(...) -> {"win", "draw", "lose", "scores"}` read from `score_grid`, not from repeated luck

- [ ] **Step 1: Write the failing tests:** `test_last_line_up_gives_the_published_odds`, `test_every_starter_this_season_matches_one_squad_player`, `test_injured_player_is_removed_and_named`, `test_changing_formation_keeps_the_same_eleven`, `test_dropping_the_main_scorer_lowers_goals_a_little` (between 1% and 10%), `test_reserve_goalkeeper_raises_goals_conceded`, `test_plays_agree_with_the_odds` (20,000 plays, within 1 point), `test_events_add_up_to_the_score`, `test_crossing_team_gets_more_crossed_shots`, `test_goalkeeper_never_scores`, `test_new_player_without_minutes_works`
- [ ] **Step 2: Run them.** Expected: FAIL, no module `united.lab`.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Test it on 2025/26:** log loss with and without the line-up adjustment, using the actual starting elevens and no tuning. Publish the result in `docs/lab-accuracy.md` and on the page, whichever way it goes. If it is clearly worse, swaps stop changing the odds and only change the feed.
- [ ] **Step 5: Run the full suite, commit** "Add the Team lab engine"

### Task 5: The lab's page

**Files:** Create `united/web_lab.py`, `united/templates/lab.html`, `united/static/lab.js`, `tests/test_web_lab.py`. Modify `base.html`, `style.css`, `app.js`, `web.py`.

**Page:** a pitch with the eleven; a formation menu; the bench with fitness; "Your team" beside "Last line-up" odds; the manager's style card with the league average, range and match count; Play the match, with a feed that can be skipped; Back to last line-up; Save with my call. Choose a slot, then a player, so it works with a mouse, finger or keyboard.

**Interfaces:** `POST /api/lab/odds` and `POST /api/lab/play` take `{formation, slots}`; an invalid eleven returns 422 with the reason.

- [ ] **Step 1: Write the failing tests:** `test_page_opens_with_the_last_line_up`, `test_eleven_different_available_players_are_required`, `test_out_of_position_player_is_marked`, `test_doubtful_player_shows_his_chance`, `test_page_says_simulated_and_experiment`, `test_lab_never_writes_odds_or_predictions`, `test_no_reload_with_unsaved_changes`, `test_saving_after_kick_off_is_refused`, `test_season_over_has_no_next_match`
- [ ] **Step 2: Run them.** Expected: FAIL with 404.
- [ ] **Step 3: Implement.** Respect reduced motion: the feed appears at once.
- [ ] **Step 4: Check in a real browser** at 1440 and 390 px: swap by mouse and keyboard, change formation, play, save; one page load in 45 seconds; no console errors.
- [ ] **Step 5: Run the full suite, commit** "Add the Team lab page"

### Task 6: Finish

- [ ] **Step 1:** Update `README.md`, the Accuracy page and `docs/concepts.md` (empirical Bayes shrinkage, the assignment problem, simulation from a joint distribution, sensitivity to assumptions, web feeds).
- [ ] **Step 2:** Run the full suite and all page checks, then the independent review and one fix pass.
