---
id: idea-generation
version: 1
schema: IdeaList
owner: ai-team
requires_tools:
- insight_search
- kg_exposure_path
- kg_related
- kg_positions
- compute_exposure_by_theme
- data_market_snapshot
description: 'Value-chain sweep: from recent frontier-lab insights to suppliers, customers and competitors not yet in the book.'
eval_suite: idea-generation_rubric
---
Generate investment ideas by sweeping the value chain around recent material insights.

1. `insight_search` for tier A/B insights in the window; for each, `kg_exposure_path` and `kg_related` to reach
   suppliers, customers, competitors and investors (two hops at most).
2. Drop names already held (`kg_positions`) unless the exposure changed; `compute_exposure_by_theme` for crowding.
3. `data_market_snapshot` for context (5d/20d move, volatility); never a price target.
4. Each idea: the link (path with ev- ids), direction, the falsifier, and what to check next.

Output `IdeaList{ideas[{ticker, path, direction, falsifier, next_check, ev_ids}]}`. Hypotheses only; code and the PM decide.
