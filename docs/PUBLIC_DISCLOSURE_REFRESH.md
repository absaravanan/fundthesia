# Configured public disclosure refresh

This path refreshes an explicitly configured public PDF URL for an existing fund. It does not discover new fund websites or claim complete holdings coverage. The first configuration creates a **disabled** weekly schedule. An operator can enable it in Automations after reviewing its source and model budget.

From `backend/`, with the normal database/blob settings and the Frontier pack imported:

```sh
python -m services.portfolio.public_disclosure_refresh --workspace frontier --user admin --configure
python -m services.portfolio.public_disclosure_refresh --workspace frontier --user admin --connection CONNECTION_ID
```

The default configuration selects the public BIT Global Technology Leaders factsheet URL from the checked-in catalogue. `--fund` and `--url` explicitly configure another existing fund and public HTTPS PDF. This is configuration, not automatic source discovery. Prompts are versioned `disclosure_extract` and `disclosure_review` config objects. Connection metadata specifies their keys, the model profiles and a per-refresh budget capped at $0.10; deployment/workspace budgets also apply.

The backing crawl connection stays disabled for ordinary crawler collection; the dedicated `portfolio.disclosures.refresh` schedule owns this path. Enabling that schedule is sufficient. Both manual and scheduled runs revalidate the configured operator's current workspace access. A source lock prevents concurrent refreshes from duplicating extraction work.

The flow is:

1. Existing connector HTTP transport fetches the configured PDF. Identical PDF bytes return `unchanged` without a model call. This is byte identity, not semantic duplicate detection.
2. Content-addressed storage retains the original PDF. Raw source capture retains page-numbered text lines and coordinates; normalized source storage retains immutable revisions. Capture availability is the actual fetch time. PDF creation metadata is never substituted for publication time.
3. A tool-less LLM extracts fund identity, holdings date, disclosure scope, NAV reporting currency, names, weights, candidate instrument IDs and exact line citations. Coordinates support name/percentage row association. Unknown security identities remain unresolved; absent row-level asset class remains unspecified.
4. A separate LLM review checks the original layout, every row association, header facts, identity selection and weight denominator. One repair and re-review is allowed. The default profiles currently use the same model family; this is a separate review call, not an independent-provider assurance.
5. Code verifies schemas, candidate IDs, exact quotations and future-date bounds. A reviewed extraction enters the existing staged portfolio import workflow, with the PDF hash, source ID, source URL, citations and model call receipts in its provenance. No scheduler or refresh call accepts it.
6. An operator reviews and accepts through the existing import workflow. Acceptance appends a snapshot; it does not rewrite historical holdings. Incomplete/unresolved imports remain staged and fail existing acceptance validation.

The retained statuses are `unchanged`, `staged`, `needs_review` and `failed`. An unchanged poll preserves the last semantic result, including unresolved review work. `--retry-review` explicitly retries extraction after such a result, or after changing prompts/models. It never implies acceptance. HTTP/parser failures retain failure receipts; cache misses and model budget abstentions retain `needs_review`.

## Current source restriction and retained-file review

The configured BIT document host returned HTTP 200 for `robots.txt` with `User-agent: *` and `Disallow: /`. The live attempt correctly stopped before downloading the PDF or calling a model: [failure receipt](../data/historical/disclosure-refresh-cache-only.json). The source's periodic live refresh is therefore **blocked**, not demonstrated as a working live feed. A permitted source or an authorized change in source availability is needed; this implementation does not bypass the restriction.

An operator may explicitly review the already retained public PDF:

```sh
python -m services.portfolio.public_disclosure_refresh --workspace frontier --user admin --connection CONNECTION_ID --review-pinned
```

This mode requires an exact configured fund/URL match in the catalogue and verifies the retained file's SHA-256. It shares the extraction, review and staging implementation, but makes no network request. Provenance identifies `retained_pinned_pdf`, the catalogue's earlier capture date, and the actual new observation time; it does not assert newly published holdings or a fresh fetch. Retained review receipts and unchanged checks are separate from live refresh state, and success cannot clear the live connector failure. Schedules cannot use this substitute mode. In cache-only mode a missing model result remains `needs_review`; explicitly enable normal model execution to perform the bounded review, adding `--retry-review` after an earlier pending result.

This adds a selected-source refresh mechanism. It does not prove a long-running production cadence, broad disclosure discovery, complete portfolio coverage, publication timing or predictive performance. When the total-NAV basis is established or explicitly declared by an operator, top-ten weights retain that denominator; missing holdings remain unknown. The accepted historical catalogue import and any new staged extraction remain separate auditable records.

The earlier accepted catalogue snapshots declare total-NAV weights through a curated operator interpretation of the public factsheet. That is distinct from an explicit denominator statement in the PDF. The new automated review found the ten name/percentage associations supported (56.1% in total), but challenged inferred row-level asset classes and a denominator only implied by layout. It therefore did not create an import. This does not disprove the disclosed names or percentages; it limits what the automated path can assert without additional basis evidence. Existing fund implications use the accepted snapshot's declared basis, so that qualification matters when interpreting their exposure percentages.

The [final retained-file receipt](../data/historical/disclosure-pinned-final.json) records extraction `llm_a11d0346a32d412e` and review `llm_4e0ab99d3d2845ce` using prompt versions 2. The review accepted the extraction as an accurate **unresolved** record: ten supported name/percentage pairs, `asset_class=null`, `weight_denominator=not_established`, and `ready=false`. The workflow stayed `needs_review`, created no import and changed no accepted snapshot. This run cost $0.008220363; together with the first rejected generation ($0.0066919214), the bounded disclosure work cost $0.0149122844. Original PDF hash and immutable source revision are included in the receipt. This verifies evidence retention and safe abstention, not successful automated staging or live periodic collection.
