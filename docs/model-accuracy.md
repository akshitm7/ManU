# How accurate is the model?

Average log loss on home/draw/away results; lower is better. Reproduce with `python -m united.evaluate`.

| Matches | Model | Bookmakers | Always guess the averages |
|---|---|---|---|
| 2025/26, held out (380) | 1.039 | 1.015 | 1.085 |
| 2026/27 so far, not used for tuning (160) | 1.024 | 1.031 | 1.087 |

- Settings were chosen on 2023/24 and 2024/25 only: results lose half their weight after 240 days, shrinkage 2.
  Shrinkage 2 is the lowest value tried, so a slightly lower one might do marginally better.
- **Bookmakers are better.** On the held-out season their lead is 0.009 to 0.038 (95% interval).
  The model's small lead this season covers too few matches to mean anything.
- Every prediction uses only matches played before that week.
- **Expected goals are not in the model.** They exist here for this season only, and mixing them in changed log
  loss by -0.009 to +0.004 (95% interval): no clear benefit.
- Season odds ignore injuries, transfers and managers for now. Head-to-head tie-breaks are not modelled.
