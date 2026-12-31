# Retrospective 90-day research-to-price simulation

Declared before signal generation or outcome calculation. This is an exploratory reconstruction made after events, not a record of advance forecasts, a trading recommendation, a causal test, or demonstrated live performance.

## Frozen scope and sampling

Use the assignment's retained historical research window, 30 August–27 November 2026. Fixed issuer universe: MSFT, GOOGL, AMZN, META, NVDA, AMD, ORCL and IREN; SPY is the benchmark. Require an explicit issuer mention in the retained claim/evidence, not an inferred OpenAI-to-Microsoft holding relationship. Form distinct issuer/event-day groups. Draw at most 20 groups deterministically with seed 20261129 before looking at returns; retain the full candidate population, exclusions and sample order. The fixed hand-selected universe and accepted research cohort introduce selection bias and are not a complete investable universe.

Use the latest publication date among all cited sources, in UTC, as the hypothetical event date. Exclude records without dated supporting evidence. This date is only a simulation convention: actual research generation and source capture occurred later. Full retained pages can contain later edits.

## AI reconstruction

A fresh-context AI reader receives only the sampled research and evidence, this fixed target and the relevant dates—no fetched prices, returns, stored ratings or outcome-based selection. For each item choose `long` (hypothesized outperformance versus SPY), `short` (hypothesized underperformance) or `abstain` over the next five trading sessions, and give an evidence-linked rationale. Abstain when there is no defensible issuer-specific directional mechanism. Preserve every judgment and freeze its hash before outcome calculation. Do not revise directions after seeing prices. The model may already know later events; input separation does not eliminate knowledge contamination. No probability calibration is evaluated.

## Prices and execution convention

Retain raw public Yahoo Finance daily chart responses and normalized adjusted-close prices, request URLs, retrieval time, currency, available dates and SHA-256 hashes. Fetch 28 August–29 November 2026, using completed sessions only. Do not fill missing prices or substitute another year/provider silently. Adjusted close incorporates provider adjustments; this study does not independently reconstruct corporate actions or point-in-time vendor revisions.

For each non-abstained signal, enter at the adjusted close of the first common stock/SPY session strictly after the event date. Exit at the common-session close five session intervals later. If either price or the completed horizon is unavailable, retain the signal as unresolved with an explicit reason. Do not shorten the horizon. Both asset and benchmark must have usable positive prices on the same dates.

Let d=+1 for long and -1 for short; Rs and Rb are stock and SPY adjusted-close returns. Report stock and benchmark returns, signed relative return d*(Rs-Rb), and signed relative return minus 0.002 (20 basis points assumed round-trip friction). Primary descriptive statistic: mean net signed relative return across resolved directional events. Also report gross directional hit rate (signed relative return >0), net-positive count, median and range. Flat outcomes are not wins. Compare with an always-long relative-return baseline on the exact same resolved events and costs.

These are independent event calculations, not a capital-constrained portfolio equity curve or an executable dollar-neutral portfolio. Overlapping windows and repeated issuers are dependent. The friction assumption is illustrative and excludes actual spread variation, market impact, borrow costs, financing and margin requirements. No Sharpe ratio, CAGR, portfolio drawdown or compound wealth claim is made. Report all exclusions, abstentions, unresolved horizons and denominators. Never select dates or directions to improve results.

## Interpretation

Historical reconstruction can describe how these reconstructed signals line up with later observed prices. It cannot establish that the system could have issued them in real time, that the model lacked knowledge of outcomes, or that gains would survive costs, a different universe or prospective testing. Existing empty genuine-forecast records remain empty. Preserve this simulation as a separate workspace evaluation in Forecast outcomes, alongside the earlier readiness audit and prospective-study form.
