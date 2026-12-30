# How far to trust the Team lab

The lab starts from the app's own odds for United's next match and moves them when you change the eleven. Repeat this test with `python -m united.lab_check`.

## The test

For 330 Premier League matches of 2025/26, each side's real starting eleven was compared with the eleven that started its previous match, much as the lab compares yours with United's last one. The test uses four broad positions for attack where the lab uses eight, and has no rule for players out of position. The size of the effect was fixed beforehand, from 2022/23 to 2024/25. Nothing was tuned on 2025/26.

| | Log loss (lower is better) |
|---|---|
| Odds without the line-up | 1.0397 |
| Odds moved by the line-up | 1.0434 |

That is 0.0037 worse a match, with a 95% range from 0.0081 worse to 0.0009 better. **Moving the odds with the line-up did not help, and probably hurt a little.**

This is the second version of the test. The first counted defenders by their Fantasy Premier League position and came out 0.0023 worse (0.0067 worse to 0.0021 better). It was replaced because Fantasy Premier League lists some full-backs as midfielders, which made them free to drop. The better definition scored slightly lower, and was kept because it is the right one.

## What that means

- The lab is for exploring ideas. No other page uses its odds.
- A typical real change of line-up moved a team's expected goals by about 2%. The largest moved them by about a quarter.
- One reason it may not help: managers mostly change teams for reasons the results already reflect, such as tired players against weaker opponents.

## What it leaves out

- **Shape.** A formation has no effect of its own. It matters only when it puts players out of position.
- **Reserves.** A player with few minutes is treated as average for his position across the big five leagues, which probably flatters youngsters.
- **Defending further forward.** Midfielders and forwards add nothing to the defence.
- **A forward in defence** costs no more than any other player who has not defended lately. In real life he would cost more.
- **Substitutes, red cards and tactics during the match.**
- **Styles** change how chances come and who has the ball, not how many goals to expect. The odds already hold how good the teams are.
