# Workflow value and backtest readiness

29 November 2026. The AI-only workflow artifact comparison is complete. The forecast/backtest readiness audit is complete, but a return or forecast-accuracy backtest **could not be run with the retained data**. These are different outcomes.

## Workflow value: AI-only proxy

Six unchanged, published weekly briefs were selected deterministically from the 26 audited reports: three investment and three AI-team reports. Each was compared with a chronological digest of exactly its cited evidence. Neither side was truncated; both had the same 10,000-word ceiling. The report occupied position A in three tasks and B in three. One fresh-context AI judge reviewed opaque pairs against retained source material before the pairing key was revealed.

| Measure | Retained brief | Evidence-only digest |
|---|---:|---:|
| Preferred in paired review | 6/6 | 0/6 |
| Fully supported | 4/6 | 6/6 |
| Mean relevance, 0–3 | 2.50 | 2.50 |
| Mean actionability, 0–3 | 3.00 | 1.50 |
| Mean caveat quality, 0–3 | 2.17 | 2.00 |
| Mean overall usefulness, 0–3 | 2.83 | 2.00 |
| Median whitespace-delimited words | 933 | 1,003 |

The judge preferred the briefs for bounded follow-up guidance, but the evidence-only packets preserved factual support more consistently. In W0001 and W0006, the brief confused the July 30 date on which incidents were reported with when they occurred. Other notes identify missing benchmark scope, omitted evaluation context and insufficiently specified falsifiers. A useful brief is not automatically fully accurate.

This evaluates synthesis over already-selected evidence, not retrieval, discovery recall, full-week coverage or a human-written competing brief. Formatting makes blinding partial. Seven sources overlap the earlier research pilot, so this is not a fresh held-out pipeline-improvement test. Retrospective capture and model prior knowledge can introduce hindsight. One AI judge and six pairs do not establish significance or human ground truth.

**Human time saved, analyst productivity, adoption, decision outcomes and investment returns remain unmeasured.** Word counts are document-volume observations, not inferred minutes.

Artifacts: [protocol](../eval/workflow/protocol.md), [frozen inputs](../eval/workflow/frozen.json), [raw AI judgments](../eval/workflow/labels-ai.json), [results](../eval/workflow/results.json). Reproduce the arithmetic without database or model calls:

```bash
python3 scripts/workflow-pilot-score.py
```

## Forecast outcomes and backtesting

Read-only checks of both the demo and original research databases found:

| Required input | Available |
|---|---:|
| Actual forecast objects | 0 |
| Frozen forecast/trading-decision captures | 0 |
| Market price bars | 0 |
| Retained outcome-price observations | 0 |

The 2,037 retained insights contain 2,008 JSON-null forecast fields and 29 SQL-null fields, not 2,008 forecasts. All 1,936 historical research insights were generated after their recorded event-availability dates. Their historical dates must not be treated as the times the system issued advance predictions.

Accordingly, return, drawdown, Sharpe ratio, hit rate and calibration remain **not measured**, rather than zero. AI judgments cannot replace missing market outcomes. Fetching historical prices alone cannot recreate forecasts that were never recorded before those outcomes.

A valid future test needs timestamped instrument-specific forecasts with declared direction, horizon and probability; market and benchmark prices with corporate-action handling; and a frozen protocol covering eligible signals, entry timing after capture, exits, costs and an untouched evaluation period. The existing prospective forecast registration flow supports a separate study. A reconstructed historical simulation would need an explicit retrospective label and would not demonstrate real-time predictive skill.

Artifacts: [readiness audit with queries and chronology](../eval/backtest/coverage-audit.json), [console result](../eval/backtest/results.json).

## Console and reproducibility

Workflow value shows the AI proxy beside the separate, unfilled human-measurement flow. Forecast outcomes shows the code-based readiness audit and the unavailable prospective outcomes. Imports use workspace-scoped, hash-bound evaluation records; they do not create human observations or backdated forecasts. The database is cache-only and no application model API calls were needed.

For a fresh demo, import each supplementary artifact using the explicit demo database:

```bash
DATABASE_URL=postgresql+psycopg://frontier:frontier@127.0.0.1:5435/frontier LLM_MODE=cache_only \
  backend/.venv/bin/python scripts/import-supplemental-evaluation.py \
  --file eval/workflow/results.json --workspace frontier --source-workspace frontier
```

Repeat with `--file eval/backtest/results.json` for the readiness audit. Identical imports are no-ops. Human observations and prospective forecasting studies remain separate.

A subsequent [90-day retrospective simulation](RETROSPECTIVE_SIMULATION.md) now appears in Forecast outcomes: 20 AI abstentions, plus separate observed price context for 17 complete event windows. Genuine advance forecast accuracy and portfolio returns remain unevaluated.
