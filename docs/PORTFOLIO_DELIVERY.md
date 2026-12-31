# Public portfolio delivery and verification

Verified against an isolated database on 28 November 2026. This is functional delivery evidence, not a ranking or investment-performance evaluation.

## Public holdings

**Basis qualification:** the accepted catalogue imports use a curated, operator-declared total-NAV interpretation. The later [automated disclosure review](PUBLIC_DISCLOSURE_REFRESH.md) confirmed the GTL name/percentage pairings but found the denominator implied rather than explicitly stated in the PDF, and row-level asset classes absent. It created no replacement import. Existing fund outputs depend on that declared portfolio basis; they are not proof of an explicit source denominator or complete holdings.

The importer checked six pinned BIT factsheet PDFs against the catalogue SHA-256 values, declared 30 October 2026 holdings date, security names, and disclosed percentages. It accepted six immutable snapshots with ten positions each through the normal staged import workflow. Re-import was idempotent. Three funds have no public holdings in the catalogue and are skipped; the Global Technology Leaders ETF is treated as a share class, not a seventh independent portfolio.

The source catalogue was captured on 15 November; actual snapshot acceptance is recorded on 28 November. Neither date establishes the original publication time. Source URLs, PDF hashes, page references, unknown publication timing, and the distinction between effective and observed time are retained.

For Global Technology Leaders, the disclosed sleeve totals 56.1% of NAV; 43.9% remains undisclosed. Amazon is 9.4%, IREN 8.7%, and Microsoft and TSMC each 4.8% in this dated disclosure. These are not claims about today's private book. EUR is the fund's reporting currency, not an assertion about each security's trading currency. Unresolved bond/fund names retain their asset class and disclosure-only identity rather than being assigned an equity ticker.

Source: the [pinned factsheet source](https://documents.anevis-solutions.com/bitcap/BIT_Global_Technology_Leaders_R-I_EN_ultimo.pdf), page 2. The URL can later change content; the local pinned hash is the import authority.

## Model-owned fund research

`services.investments.llm_relevance` reads the active pack's `research_decisions.mode`. In `llm` mode, fund-relevance GETs read an exact-context retained assessment or return pending. They never compute research priority using the legacy rules or silently call a model.

Explicit generation assembles an eligible finding, source-backed evidence spans, an accepted holdings snapshot, and candidate instruments. Derived graph/model outputs are expanded to their primary evidence lineage rather than treated as independent proof. The response contract separates instrument direction, fund direction, priority, evidence support, mechanism, horizon, next action, and falsifier. Disclosed membership and weights are copied from the accepted snapshot; the economic judgment is the model's.

The input fingerprint includes the source context, holdings, prompt, response schema, and resolved model settings. A change leaves the old retained decision intact but makes the current view pending. Unsupported citation IDs or instrument identities cannot be saved. A provider failure or malformed output leaves work pending, without a rule-based semantic fallback.

Configuration knobs are `research_decisions.fund_prompt` (default `fund_implication`) and `fund_profile` (default `orchestrator`), plus `fund_review_prompt` (default `fund_review`) and `fund_review_profile` (default `judge_a`). The prompt is versioned in the frontier pack. Current delivered prompts: `fund_implication@7` and `fund_review@4`; decision contract `llm-fund-relevance/v2`. A separate LLM support/consistency review gates retention, with one bounded repair and full re-review. Both prompts and model profiles are fingerprinted. Current configured profiles share a model family; a separate call does not establish diverse-model independence.

## Earlier prompt observations

| Case | Actual retained result | Receipt |
|---|---|---|
| NVIDIA Nemotron dataset generated with DeepSeek targets; Global Technology Leaders | Low priority, no exposure asserted. Dataset generation does not establish adoption, revenue, or a disclosed NVDA holding. | Finding `ins_5c51652052fc4e5b`; impact `ffi_fa3bf9f9d59048f5`; call `llm_6a4fc1f0520141d2`; $0.0004688394 |
| OpenAI chip-design finding represented by one short stored quotation; same fund | Low priority, no exposure asserted. Next action seeks named counterparties and commercial evidence. | Finding `ins_714bba8c989240b6`; impact `ffi_9e3f611b74414ee6`; call `llm_36815a2184d34b94`; $0.000434736 |

These earlier v1 decisions remain historical examples; the current v2 reviewer contract does not reuse them as current assessments. Both calls used `deepseek/deepseek-v4.1-flash-1017` through the configured budget gateway. Their input payloads were inspected as public-only before external processing. The figures above are these calls' recorded costs, not total project expenditure.

The NVIDIA primary [dataset card](https://huggingface.co/datasets/nvidia/Nemotron-SFT-Long-Context-Translation-PG19-v1) was checked live and supports the narrow data-generation fact. The [OpenAI article](https://openai.com/index/advancing-chip-design-with-our-models/) contains more detail than the existing stored blurb. That is an evidence-depth limitation, not permission for the model to invent the missing commercial context. Neither case is advertised as a valuable trading signal.

An earlier prompt revision added explicitly speculative cloud-company associations. That result was not hidden: it remains a versioned historical assessment. Prompt 4 explicitly removes exposures whose own rationale admits no evidence of a connection, and both current cases returned no exposure. This demonstrates a configurable correction loop; it does not establish general false-positive precision.

## API, CLI, and UI

- `GET /api/workspaces/frontier/intel/portfolio/research?fund_id=...&snapshot_id=...` reads current eligible assessments and pending candidates.
- `POST /api/workspaces/frontier/intel/portfolio/research/generate` accepts `fund_id`, `finding_id`, and optional `snapshot_id`; an operator is required for shared generation.
- `python -m services.portfolio.research --workspace frontier --user admin --fund ... --finding ... --inspect` prints exact context without a model call.
- The same command without `--inspect` reads retained state; `--generate` explicitly invokes the configured gateway.
- Portfolio shows dated holdings, reporting currency, partial disclosure, source evidence, next actions, and unknown publication timing. Selecting a snapshot also scopes the implication panel.
- The finding detail view supports model generation and source inspection without displaying legacy threshold fields for a model-owned result.

The production UI build and Python compilation passed. Browser verification signed in through the read-only reviewer view, opened Portfolio, confirmed the 56.1%/43.9% disclosure split, opened a retained low-priority result, and inspected the exact quote and raw-item lineage in the Evidence drawer. Reviewer mutation controls were disabled. A visual check found a misleading generic “Local currency” heading; public NAV disclosures now explicitly label the fund reporting currency.

Local demo sign-in exposes explicit analyst/reviewer buttons only when demo users are enabled and the standard public demo tokens are configured. It never exposes custom credentials or an administrator token. Live email/Google configuration remains separate.
