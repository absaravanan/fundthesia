---
id: event-study
version: 1
schema: EventStudy
owner: ai-team
requires_tools:
- data_market_prices
- data_market_benchmark
- compute_abnormal_return
- compute_statistics
description: 'Measure the market reaction to an event: day 0 per exchange, CAR over
  [0,+1] and 5d, t-stat, and whether the cause was public first.'
eval_suite: event-study_rubric
---
Measure the market reaction to an event: day 0 per exchange, CAR over [0,+1] and 5d, t-stat, and whether the cause was public first.
