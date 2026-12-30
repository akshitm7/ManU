# How far to trust the signings

**The Signings page is a list of names to watch.** An attempt to work out how many points each player adds failed its
test, so the app shows none. Players are ranked on published numbers instead, and that ranking has not been shown to
pick good signings.

## The player value test

**Idea:** split 7,826 big five league matches since 2022/23 into the stretches between substitutions, then estimate what
each player adds to goals scored and prevents in goals conceded (regularised adjusted plus-minus).

**Rival:** the same model with clubs only, tuned separately.

**Rule, fixed beforehand:** use a part only if it beats the rival on 2025/26, a season kept aside, with a 95% interval
entirely above zero. The test covers matches with at least one newcomer, because those are what a signing is about.

| Improvement per match over clubs alone | First test | Repeat with corrected positions |
|---|---|---|
| Attack and defence | −0.0196 (−0.033 to −0.005) | −0.0193 (−0.033 to −0.005) |
| Attack only | −0.0032 (−0.013 to +0.007) | −0.0027 (−0.012 to +0.007) |
| Defence only | −0.0211 (−0.032 to −0.010) | −0.0209 (−0.032 to −0.010) |

Below zero is worse than the rival, whose loss was about 6.2. Player values made predictions worse, and attack alone made
no clear difference.

- **Tuning:** three rounds, all on 2023/24 and 2024/25. The best player model scored 6.164 there against 6.170 for clubs, a
  lead that did not survive the test.
- **Why there was a repeat:** some positions were first read without the formation. The settings stayed the same, and it
  was decided before running it that a pass would not be accepted, because a second look at a test season is weaker evidence.

## What the ranking uses

A player's score is his average percentile in his position, pulled towards 50 if he has played little. Numbers were chosen
by how they go with a club's goal difference this season, across 96 clubs (41 to 96 per position):

| Position | Used, with correlation | Left out |
|---|---|---|
| Goalkeeper | saves +0.54, passing +0.46 | |
| Right-back | passing +0.49, carries +0.26, key passes +0.21, assists +0.17, recoveries +0.01 | tackles −0.26, interceptions −0.09, clearances −0.32 |
| Left-back | passing +0.42, assists +0.34, recoveries +0.29, key passes +0.26, carries +0.16 | tackles 0.00, interceptions −0.08, clearances −0.23 |
| Centre-back | passing +0.47, carries +0.36, recoveries +0.29, duels +0.20 | tackles −0.11, interceptions −0.08, clearances −0.33 |
| Central midfielder | goals +0.57, passing +0.43, carries +0.42, assists +0.38, key passes +0.30 | tackles 0.00, interceptions −0.04, clearances −0.28 |
| Attacking midfielder | passing +0.36, box touches +0.31, goals +0.27, assists +0.21, shots on target +0.20, key passes +0.08, carries +0.07 | tackles +0.03, interceptions +0.02, clearances +0.03 |
| Winger | box touches +0.61, assists +0.60, goals +0.58, key passes +0.54, shots on target +0.45, carries +0.38 | tackles −0.20, interceptions −0.24, clearances −0.18 |
| Striker | goals +0.56, box touches +0.56, assists +0.52, shots on target +0.51, key passes +0.43, duels +0.30 | tackles −0.07, interceptions −0.09, clearances −0.05 |

This is a link, not proof of cause: a good team also makes its players' numbers look better.

## Checks on the data

- Eight of 7,834 matches had unusable line-ups and were skipped.
- Minutes worked out from line-ups were within 3% of ESPN's own totals for 95.2% of players.
- On 30 December 2026, the ten suggested players' ages, goals and assists matched ESPN's separate records.

Repeat the test with `python -m united.value`. It downloads every season first, which takes about 15 minutes, and tunes again.
