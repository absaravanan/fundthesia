# Retrospective simulation: 90-day research window

Completed 29 November 2026. Results are in **Quality & evaluation → Forecast outcomes** in the Frontier workspace.

## Result

The frozen 20-event AI-only pilot produced **20 abstentions and zero directional trades**. Forecast accuracy, strategy returns and the always-long comparison on directional signals are **not measured**, not zero percent. The research did not establish a defensible five-session issuer-outperformance hypothesis in this sample.

A separate descriptive event study has 17 complete windows and three incomplete windows. Mean observed stock return was **−3.43%**, mean SPY return **−1.04%**, and mean stock-minus-SPY return **−2.39 percentage points**. These are overlapping event observations, not AI investment performance, evidence of causality, or BIT Capital portfolio P&L.

## Method and retained evidence

- Research window: 30 August–27 November 2026, the retained 90-day research window. This is a bounded 20-event pilot, not exhaustive scoring of every article.
- A seeded sample selected 20 issuer/day groups from 108 eligible groups derived from 1,833 accepted historical findings. Candidate issuer retrieval can contain false matches; the AI reader can abstain. One Meta method-name match was correctly rejected as an issuer signal.
- Public Yahoo Finance adjusted closes were retained for MSFT, GOOGL, AMZN, META, NVDA, AMD, ORCL, IREN and benchmark SPY: 64 sessions each, 28 August–27 November, 576 rows. Raw responses, normalized prices, retrieval timestamps and hashes are preserved.
- A fresh-context AI reader saw the frozen research packet and protocol, without price data or tools. Its exact model snapshot is unavailable. Labels were locked before outcome computation and never revised.
- Event date is the latest publication date among all cited evidence. Entry is the first common stock/SPY close strictly after that date; exit is five common-session intervals later. Missing horizons are not shortened or imputed.
- The original directional calculation uses direction × (stock return − SPY return), minus an assumed 20 basis points round-trip friction. With no directional signals, all these performance metrics remain null.
- After all abstentions were locked, but before event returns were inspected or calculated, a separately locked amendment added unconditional observed price context for the same 20 events. This was a post-signal methodological addition, not the original primary endpoint. Its gross observations carry no fictional trades or costs.
- Three incomplete context windows remain visible: S0006 AMZN (19 November), S0011 NVDA (25 November), S0018 AMZN (23 November).

## Limitations and what remains unevaluated

Historical research was generated after the event dates. Source edits, retrospective capture, issuer selection and model prior knowledge can introduce hindsight. A price-blind reader does not eliminate these risks. Public adjusted prices can be revised and were not reconciled against a second provider. Event-date precision is daily, and the conservative next-close entry misses earlier reactions. The sample is small, concentrated and overlapping; no independence or statistical significance is claimed.

No genuine advance forecasts, probability calibration, human judgment, capital allocation, position sizing, borrow availability, execution model or portfolio accounting are supplied. No CAGR, Sharpe ratio, cumulative strategy wealth or BIT Capital portfolio impact is claimed. Prospective forecasting remains unevaluated. The earlier readiness audit is preserved as an earlier snapshot; the new public price retrieval does not turn retrospective hypotheses into advance forecasts.

## Reproduce without network or model calls

```bash
python3 scripts/retrospective-simulate.py
backend/.venv/bin/python -m pytest scripts/tests/test_retrospective_simulate.py -q
```

The scorer checks input, label, protocol, amendment, selection and price hashes before calculating. Outputs: `eval/retrospective/results.json`, `trades.json`, and `market-context.json`. Nine synthetic tests cover directional arithmetic, costs, session selection, incomplete horizons, abstention and separate market context. Four UI tests check study rendering and historical-audit labeling.

To load the immutable study into a local demo, use `scripts/import-supplemental-evaluation.py --file eval/retrospective/results.json --workspace frontier --source-workspace frontier` with its explicit demo DATABASE_URL. Identical imports are no-ops. No backdated forecast or human observation is created.

Public source: [Yahoo Finance historical prices](https://finance.yahoo.com/quote/SPY/history/). Full method and frozen amendment are in `eval/retrospective/protocol.md` and `event-study-amendment.md`.
