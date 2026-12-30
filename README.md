# United command centre

A personal, always-updating Manchester United analytics platform. It runs on your own laptop, tracks the
Premier League season, and re-estimates where United will finish every time a result changes.

**All four planned stages are built.**

## What it does

- **Next match:** win, draw and lose chances, and what each result would do to United's season.
- **Season odds:** the chance of every finishing position, how the odds have moved, and a what-if picker.
- **Players:** each player's expected rating before a match, the actual one after it with what stood out, and who is out.
- **Signings:** where United are weakest, and up to five players from Europe's big five leagues, with evidence and doubts.
- **Team lab:** start from United's last line-up, swap players or shape, see the odds move, and play out a simulated
  match in the current manager's measured style.
- **My calls:** predict each score before kick-off and keep a running tally against the model.
- **News:** official stories from the club first, then United headlines from BBC Sport, The Guardian, Sky Sports and ESPN.
- **Accuracy:** the model against bookmakers and against simple guessing, including when it loses.

## Run it

Needs Windows and Python 3.13. In this folder, run `python start.py`. The first start installs
the app and downloads six seasons of results; after that the page opens at http://127.0.0.1:8717. Ctrl+C stops it.

To start it at login, run `python start.py --at-login on` (`off` undoes it).

It refreshes while the laptop is awake and catches up after sleep. Its data and log are in
`%USERPROFILE%\.united`; deleting that folder resets everything.

## How it works

1. **Data:** fixtures and results (Fantasy Premier League), live scores and the official table (ESPN), past player
   statistics (vaastav/Fantasy-Premier-League, MIT licence), and past
   results, expected goals and bookmaker odds (football-data.co.uk).
2. **Match model:** a time-weighted Poisson goals model with a Dixon-Coles low-score correction. It learns attack and
   defence strengths from the Premier League and Championship together, so promoted clubs start at a fair level.
3. **Players:** a regression trained on four seasons of appearances forecasts each rating from form, position and
   opponent. It beat boosted trees and plain form; see [docs/rating-accuracy.md](docs/rating-accuracy.md).
4. **Season:** the remaining matches are simulated 20,000 times, each with a fresh draw of the uncertain strengths.

5. **Signings:** each position is compared with the middle Premier League club, then players are ranked by their average
   percentile against others in the same position, from ESPN's line-ups and player statistics. An attempt to estimate
   points added failed its test, so no such figure is shown; see [docs/signing-accuracy.md](docs/signing-accuracy.md).

6. **Team lab:** a change of line-up moves the odds by an amount learned from past absences, and one match is drawn from
   the new odds. How chances arise follows both teams' styles this season. When tested, line-up changes made the odds
   slightly worse, so this is for exploring only; see [docs/lab-accuracy.md](docs/lab-accuracy.md).

Every idea is explained in simple words in [docs/concepts.md](docs/concepts.md).

## How accurate is it?

Log loss, lower is better. Details in [docs/model-accuracy.md](docs/model-accuracy.md).

| Season | Model | Bookmakers | Always guess the averages |
|---|---|---|---|
| 2025/26, held out (380 matches) | 1.039 | **1.015** | 1.085 |

## Limits

- Injuries are shown but do not change the odds, because they did not clearly improve predictions when tested.
- Signings know nothing of fees, wages, contracts or injuries abroad, and defenders and goalkeepers are hard to judge.
- The first start also collects two seasons of line-ups for signings, which takes about ten minutes in the background.
- When United change manager, update the name and start date on the `MANAGER` line in `united/config.py`.
- No knowledge of transfers, and the odds do not react to a new manager. Head-to-head tie-breaks are not modelled.
- Club names are mapped for 2026/27. Promoted clubs must be added in `united/domain.py` each summer; until then the
  app says the fixtures update failed.
- The sources are free and unofficial, so any of them can change or stop. The app then keeps its last good data and
  shows its age.

## Development

```
%USERPROFILE%\.united\venv\Scripts\python -m pytest
%USERPROFILE%\.united\venv\Scripts\python -m united.evaluate
%USERPROFILE%\.united\venv\Scripts\python -m united.forecast
%USERPROFILE%\.united\venv\Scripts\python -m united.availability
%USERPROFILE%\.united\venv\Scripts\python -m united.lab_check
```

An unofficial fan project, not connected to Manchester United.
