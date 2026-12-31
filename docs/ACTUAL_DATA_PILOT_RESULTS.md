# Actual-data pilot results

18 November 2026. Local, isolated public BIT workspace. The source-to-chat journey ran on actual SEC filings with the approved DeepSeek model. This is a completed bounded evaluation with quality failures recorded below; it does not establish production readiness, a complete portfolio feed, or successful independent thesis review.

[Open the private actual-data review](http://127.0.0.1:5188/w/ws_72496b45594b4099/intel/ask/chat_fc8ae2e3a17f48499799d545cadbc89b). The last response contains clickable evidence citations; older attempts remain in history. The evidence drawer was opened in the browser and displayed the issuer source link and normalized-item → raw-record lineage.

## Accepted observations

All statement figures below are reported USD millions, for the three months ended 30 September, comparing 2026 with 2025. These are research observations about dated disclosed holdings, not valuation conclusions.

| Issuer | Source-supported observation | Useful next investigation |
|---|---|---|
| Amazon | Net sales rose from 180,169 to 201,944 and operating income from 17,422 to 28,076, while net income fell from 21,187 to 20,685. | Reconcile operating momentum with non-operating items before treating headline earnings as an operating signal. |
| Microsoft | Service and other revenue rose from 61,751 to 77,648; product revenue fell from 15,922 to 14,631. Total revenue rose from 77,673 to 92,279. | Investigate segment detail and cash conversion. A rise in PP&E alongside lower cash does not alone prove what caused the cash change. |
| IREN Limited | AI Cloud revenue rose from 7 to 200, while Bitcoin Mining fell from 233 to 28. Total revenue fell from 240 to 228. | Evaluate the transition between businesses, contract economics, commissioning, funding and dilution. Do not equate ARR with recognized revenue or infer loss causality without a reconciliation. |

Sources: [Amazon 10-Q](https://www.sec.gov/Archives/edgar/data/1018724/000101872426000040/amzn-20260930.htm), [Microsoft 10-Q](https://www.sec.gov/Archives/edgar/data/789019/000119312526436133/msft-20260930.htm), [IREN 10-Q](https://www.sec.gov/Archives/edgar/data/1878848/000187884826000066/iren-20260930.htm). Each observation's primary/comparative figures were matched to its retained financial-statement excerpt and the table's units/period columns were inspected. The final chat's dollar figures also matched the corresponding retained excerpt; this is not an independent audit of the issuers' filings.

The BIT disclosure is dated 30 October 2026 and covers 56.1% of fund weight; 43.9% remains undisclosed. The three reviewed issuers account for 22.9% of that dated fund-weight disclosure. Their current ownership/weights are not established. Do not renormalize the disclosed sleeve to 100%. The latest chat's phrase “normalized weights” under missing inputs is a quality defect: full holdings/current weights are missing; renormalizing partial disclosure is not an appropriate substitute.

## Actual execution evidence

| Stage | Observed result |
|---|---|
| SEC metadata | Nine non-sample filings across the three issuers; native sync succeeded. |
| Primary documents | Three actual 10-Q bodies, retained through the native connector with original HTML and SHA-256 fingerprints. Opt-in fetching is bounded; legacy metadata-only behavior remains the default. |
| Repeat sync | Zero new records on the identical second pass for both metadata and document connections. |
| Visible text | Replayed the retained raw payloads through the corrected extractor. All three original document hashes verified. Hidden inline-XBRL contexts were excluded from reader excerpts. |
| Filing reader | Prefers retained document bodies over metadata duplicates; rejects metadata-only text; bounded excerpt reads with source IDs and hashes. |
| SEC XBRL | Original installed-library call failed; corrected fetch uses the public companyfacts JSON API. Retrieved 3,294 fact rows and stored 2,497 unique rows. These facts were excluded from the accepted review pending ticker/fiscal-duration validation. |
| First supervisor attempt | Partial: existing 12-round limit reached during an oversized/offloaded-file handoff. Preserved as a failed attempt. |
| Corrected supervisor attempt | Finished normally, with three actual filing excerpts and dated fund context. |
| Structured fundamentals specialist | Eventually returned three cited findings and five missing-input entries (`needs_input`), after earlier truncated attempts. |
| Structured thesis specialist | Three attempts remained incomplete. Recorded model receipts show 4,000-token output truncation; reasoning consumed part of that envelope despite requested reasoning effort `none`. No result is falsely counted as a completed independent check. |
| Final restatement | Finished normally, not abstained; four inline evidence IDs retained. Browser verified a citation opens the actual SEC evidence and raw lineage. |
| Numeric inspection | Eighteen primary/comparative values used in the three accepted observations matched the retained excerpts. Dollar amounts in the final restatement were also checked for source presence. |
| Main data | Original main configuration revision and frozen-report hash checks passed before and after API reload. Main remains cache-only. |
| Verification | Relevant Ruff and diff checks passed. No unit tests were written or run. No frontend change was needed in this pilot. |

The connections were run as bounded one-off service calls in the isolated workspace; no recurring sources or global scheduler were enabled. No subscriptions were purchased, no trades executed, no shared publication performed, and no external notifications were activated. Private conversation persistence is the delivered research artifact; a separate saved investment report was not requested in this run.

## Costs

The pilot's three parent runs and their specialists recorded 35 model calls, 868,027 input tokens and 39,456 output tokens, including the failed and formatting attempts. All receipts used `deepseek/deepseek-v4.1-flash-1017`.

Recorded provider usage cost for these runs: **US$0.06243**. This excludes account funding fees, taxes and currency conversion. It is not a vendor invoice.

Conservative global provider liability moved from **€3.49 to €3.85** during this pilot, against the unchanged **€10** cap. The nominal remaining allowance is €6.15; the gateway still applies its existing contingency and reservation rules. The difference between usage receipts and liability reflects conservative reservation/accounting rules; reservations were not reset or reduced for this report.

No new data-vendor fee was incurred.

## Evaluation verdict and next stage

Actual ingestion, retained evidence and a source-linked supervisor review work for this bounded cohort. Financially useful distinctions emerged from the filings. The system correctly surfaced missing portfolio coverage and a failed specialist instead of claiming a completed critique.

The following release gaps remain:

1. Reliable structured specialist completion within the configured output envelope; measure retries/truncation, then propose any configuration change through the existing review process. This evaluation did not raise limits or bypass activation approval.
2. Default citation formatting and brevity: the broad answer used unlinked numbered footnotes and required a follow-up for inline evidence citations; the final restatement exceeded its requested length.
3. Research wording: distinguish a source-backed observation from a causal claim, and never request normalization of incomplete holdings as a remedy for undisclosed positions.
4. Broader issuer coverage and actual PM expectations; public guidance is not a manager's approved investment assumption.
5. Licensed prices, typed price/FX handoff and official administrator NAV/full holdings before performance, attribution or full-fund valuation. Prospective +5/+20-session outcomes require future observations; retrospective reading is not forecast validation.
6. Actual PM usefulness assessment. No human ratings, alpha, production reliability or full workflow acceptance are inferred from this run.

These are findings and the next-stage implementation backlog. The delivered evaluation must not be presented as all release gates passing.

Machine-readable record: [ACTUAL_DATA_PILOT_ACCEPTANCE.json](ACTUAL_DATA_PILOT_ACCEPTANCE.json).
