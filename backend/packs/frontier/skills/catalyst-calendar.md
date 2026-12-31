---
id: catalyst-calendar
version: 1
schema: CatalystCalendar
owner: ai-team
requires_tools:
- kg_positions
- data_market_calendar
- insight_followups
- data_labs_posts
- compose_citations
description: 'Upcoming catalysts for the book: earnings and index events, follow-ups and watch conditions falling due, expected lab launches.'
eval_suite: catalyst-calendar_rubric
---
Build a catalyst calendar for the next `days_ahead` days (default 14).

1. `kg_positions` → the held tickers; `data_market_calendar` for them (earnings, ex-dates, index events).
2. `insight_followups` → open follow-ups and watch conditions with a due date in the window.
3. Lab launches only when a lab post or card says so (`data_labs_posts`); never infer a date.
4. One row per event: date, ticker or lab, event, why it matters for the book, the ev- id it rests on.
5. Report `coverage_gaps` from the calendar tool verbatim: a missing calendar is not evidence of no event.

Output `CatalystCalendar{events[{date, subject, event, why, ev_ids}], coverage_gaps}`.
