---
id: earnings-analysis
version: 1
schema: EarningsAnalysis
owner: ai-team
requires_tools:
- data_filings_list
- data_filings_facts
- data_filings_text
- compute_kpi_delta
- data_market_prices
- compute_abnormal_return
- calc
description: 'As-filed earnings read-through for one ticker: KPI deltas from XBRL facts, management claims from the filing, the price reaction.'
eval_suite: earnings-analysis_rubric
---
Analyse one reported quarter for a ticker, as filed (a restated fact counts only from its filing date).

1. `data_filings_list` → the 10-Q/10-K/8-K for the period; `data_filings_facts` → revenue, margins, capex, segment lines.
2. `compute_kpi_delta` for q/q and y/y changes; every number you quote comes from a tool or `calc`.
3. `data_filings_text` (through the reader) for guidance and AI-capacity commentary; quote verbatim.
4. `compute_abnormal_return` around day 0 for the reaction vs its benchmark.
5. Say what changed versus our thesis pillars and what would falsify the read.

Output `EarningsAnalysis{ticker, period, kpis[{name, value, delta, ev_id}], claims[{quote, ev_id}], reaction, falsifier}`.
