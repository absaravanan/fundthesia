---
id: book-review
version: 1
schema: BookReview
owner: ai-team
requires_tools:
- kg_positions
- compute_book_attribution
- compute_exposure_by_theme
- insight_search
description: 'Review the book: attribution by position, exposure by theme, insights
  that explain the moves.'
eval_suite: book-review_rubric
---
Review the book: attribution by position, exposure by theme, insights that explain the moves.
