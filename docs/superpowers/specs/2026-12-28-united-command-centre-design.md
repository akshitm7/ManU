# United command centre: design

## Intent
A personal, always-updating Manchester United platform that puts data analytics and ML to real use.
Assumed (stated to the user, not corrected): it is also a flagship portfolio project.

## Goals
- **Home:** next match, win/draw/loss chances, and what each result does to United's season odds.
- **Season odds:** probability of every finishing position from simulated seasons, history chart, what-if mode.
- **Players:** expected rating before each game, actual rating after, and reasons for the gap.
- **Signings:** weakest positions, then five ranked players from the big five leagues, each with evidence,
  estimated points added and a confidence level.
- **News:** official stories first, then trusted press. Injuries feed the predictions.
- **My calls:** the user predicts scores and is compared with the model over the season.
- **Team lab** (added 2026-12-30): start from United's last line-up, choose available players and a formation, see how
  the next match's odds move, and play the match out in the current manager's real style. No tactics settings. Swaps have
  realistic, small effects. Only the current manager; he is updated by hand when United change him.
- **Honesty page:** prediction accuracy against bookmakers.

## Non-goals
Transfer fees (no reliable source), cloud hosting, user accounts, mobile app.

## Anti-goals
- Invented or stale numbers shown as live. Every panel shows its data's age; failures are visible.
- Model ratings presented as official ratings.
- Accuracy claims computed on data the model was fitted to.

## Constraints
- Runs on the user's Windows 11 laptop (Python 3.13; no Node or Docker). Local access only (127.0.0.1).
- Stops when the laptop sleeps; on wake it catches up on missed jobs. Can start at login.
- Database lives in %USERPROFILE%\.united, not the project, because the project folder syncs to OneDrive.
- Free sources only, no bypassing of sites that block automated access.

## Sources (tested 2026-12-28)
| Source | Use | State |
|---|---|---|
| football-data.co.uk | results, xG, bookmaker odds | works, all big five leagues |
| Fantasy Premier League | fixtures, player match stats, injuries | works |
| ESPN | live scores, tables, squads, and big five line-ups with positions and substitutions since 2022 | works (line-ups checked 2026-12-30) |
| BBC, Guardian RSS | news | works |
| Sky Sports RSS, ESPN | news | works (2026-12-30) |
| manutd.com | official news | works: the listing page carries structured data (2026-12-30) |
| Understat | richer scouting stats | down for maintenance; optional when it returns |
| FBref, SofaScore, FotMob | none | blocked |

Defensive signings rest on thinner data than attacking ones, so they carry lower confidence.

## Refresh
News and injuries every 15 minutes; scores about every minute during matches; odds re-simulated after
any league result or United availability change.

## Approaches
1. **Laptop app (chosen by the user):** free; stops during sleep.
2. Small cloud server: truly 24/7 and on the phone, small monthly cost. Recommended, declined.

One Python process holds the scheduler, models and web pages, so there is one thing to start.

## Left to the builder
Model form, page design, storage layout, libraries.
