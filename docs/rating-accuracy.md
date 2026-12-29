# How good are the expected ratings?

Average miss in rating points; lower is better. Reproduce with `python -m united.forecast`.

| Method | Choosing seasons (2023/24, 2024/25) | 2025/26, held out (9,589 appearances) |
|---|---|---|
| Always say 6.5 | 0.797 | 0.796 |
| Recent form | 0.782 | 0.789 |
| Boosted trees | 0.771 | not entered |
| **Regression (used)** | **0.769** | **0.775** |

- **Single matches are mostly unpredictable.** The forecast is only about 3% closer than always saying 6.5, though
  the gain is real: 0.017 to 0.025 points (95% interval).
- **The range is honest.** It aims to contain 80% of real ratings and contained 79.7% on the held-out season.
- Trees did slightly worse than regression on the choosing seasons, so the simpler method was used.
- After that one test, the saved numbers were refitted on all four finished seasons.
- Ratings are this app's own. They rank FPL's performance score against the same season, position and time on the
  pitch. Passing and positioning are not in the available data, so they cannot appear among the reasons.
