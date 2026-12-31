# IREN research: product improvements and measured results

18 November 2026 · isolated local public-data pilot

The result is an [independently corrected BIT-oriented IREN brief](briefs/IREN_BIT_CAPITAL_RESEARCH_BRIEF.md), backed by actual retained issuer documents, agent discovery and structured specialist review. The system found a decision-relevant financing-scope distinction. It did **not** pass unattended end-to-end acceptance: its final narrative introduced material numerical and citation errors even after a mechanical completion gate passed. The corrected deliverable and the rejected model draft are separate artifacts.

This work covers the research product, data path and agent harness. It is broader than defect repair. No unit tests were written or run. Ruff and targeted native integration, source, arithmetic and data-invariant checks were used.

## What a portfolio manager gets

| Product feature | User-visible value | Current proof |
|---|---|---|
| Question-led investigation | A research goal specifies funding, delay and dilution outputs rather than asking for an earnings summary | Actual supervisor plans and a private research conversation |
| Primary-source queue | Current filing, earnings exhibit and prior annual filing are available with dates and lineage | Eight retained source items, original raw hashes checked; duplicate annual-document representations collapse in the reading catalogue |
| Relevant reading order | The agent can prioritize readable primary documents and change topic relevance | Transparent scores and before/after topic-ranked outputs retained |
| Footnote search | Search the whole retained document before requesting bounded excerpts | Actual searches found funding scope, conditions and ATM disclosures |
| Investigating and verifying specialists | Investigators retrieve evidence; verifiers audit a bounded evidence pack | Both configured financial and thesis verifiers returned five cited findings and explicit missing inputs |
| Typed scenario tables | Separate incremental ARR, remaining financing authority, share growth and ownership dilution | New native tool boundary and independent Decimal cross-check passed; canonical tables used in corrected brief |
| Research completion record | Questions, source lineage, calculations and independent reviews remain inspectable | Mechanical gate passed in staged synthesis; final semantic acceptance explicitly failed |
| Dated portfolio relevance | Use the disclosed IREN weight without implying full coverage or current holdings | Accepted 8.7% weight exposed in the existing summary read model |

Everything remains invokable through the existing chat tool catalogue. There is no new manual portfolio operation picker or separate workflow engine. Existing supervisor, specialist roster, `task`, LangChain agent graph, middleware, gateway, source services, private evidence store and approval boundaries are reused.

## Architecture

```mermaid
flowchart TD
    Chat[Chat request and fund context] --> Supervisor[Existing supervisor: goal and plan]
    SEC[SEC public filings and selected exhibits] --> Raw[Native raw ingestion and original hashes]
    Raw --> Normalize[Visible text, identities and dates]
    Normalize --> Queue[Filter, deduplicate and reading priority]
    Supervisor --> Queue
    Queue --> Read[Bounded literal search and source excerpts]
    Read --> Evidence[Private retained evidence and source ancestry]
    Evidence --> Investigate[Configured specialist: investigate mode]
    Evidence --> Verify[Configured specialist: evidence-only verify mode]
    Investigate --> Supervisor
    Verify --> Supervisor
    Supervisor --> Calc[Native arithmetic and typed scenario tables]
    Calc --> Evidence
    Supervisor --> Gate[Mechanical source and completion gate]
    Gate --> Draft[Generated PM brief]
    Draft --> Review[Final semantic review]
    Review --> Accepted[Corrected brief or explicit rejection]
    Gateway[Existing model gateway and global spend cap] -.-> Supervisor
    Gateway -.-> Investigate
    Gateway -.-> Verify
```

`verify` narrows tools; it grants no authority. It has no retrieval or filesystem tools and uses the existing structured `SpecialistResult` output. Findings, contradictions, missing inputs and proposed actions remain distinct. A proposed action is never an executed action. The completion gate checks lineage and required work; final prose review is a separate acceptance boundary.

## Backend implementation

### Source discovery, scraping and ingestion

`backend/infra/connectors/sources/edgar.py` supports an explicit bounded list of selected SEC documents. CIKs, accession numbers and plain HTML filenames are validated, and URLs are built against SEC Archives. This adds earnings exhibits without allowing arbitrary-URL fetching. The connection remains disabled for recurring collection; explicit native syncs populated the pilot.

Original HTML remains in native raw storage with a SHA-256 identity. Visible-text extraction removes hidden inline-XBRL material and handles comment nodes. Native raw-to-normalized-to-cursor behavior, conditional retrieval and source withdrawal semantics remain intact. The repeat sync created zero new items. Eight source-item raw hashes passed reconstruction checks; a duplicate representation of the annual filing is retained historically but collapsed during reading.

This is a bounded primary-source queue, not a claim of complete issuer coverage or a new general web crawler. SEC identity uses the contact the user supplied. No WAF bypass or paid data subscription was introduced.

### Filtering and re-scoring

`backend/services/agents_v2/tools/filings.py` excludes deleted and sample items, matches ticker metadata, and collapses filing/document duplicates while preferring substantive text over metadata stubs. Lists expose document status and retain both filing identity and selected-document read identity.

Reading priority combines primary-source status, available readable body, age and question-topic hits, with an explicit basis. Topic changes can produce a new reading order. This score is **reading priority**, not investment priority, probability, predictive confidence or a trained alpha model. The pilot retains actual ranking output; autonomous critique-driven re-scoring is not yet a completed release gate.

### Retrieval and tool contracts

`data_filings_search` performs bounded literal matches over the full retained document, reports locations and match counts, and returns source-backed snippets. Search absence does not establish absence of an obligation. `data_filings_text` reads bounded windows with offsets and content hashes.

The native tool wrapper normalizes nested Pydantic arguments to JSON before policy hashing and execution. This supports structured calculation lists and specialist requests across the LangChain boundary. Evidence payload paths are documented as `output.*`, reducing accidental reads of nonexistent `data` or `value` wrappers.

### Planning, prompts and delegation

The supervisor receives the actual configured specialist roster. Deep-research guidance specifies source cutoff, subquestions, required quantitative outputs, counterevidence, falsifiers, dated portfolio context and honest novelty limits. Existing round limits are unchanged.

Progressive schema exposure keeps deferred operations out of the model until loaded. A deep-investigation checkpoint encourages delegation after bounded source reading. It is not a durable workflow state machine, and earlier runs still exhausted their rounds.

The existing `task` tool now accepts `mode="investigate"` or `mode="verify"`. Verification builds the configured specialist with no ordinary tools or filesystem middleware and requests the existing structured output contract. Bounded, complete, currently authorized evidence payloads are handed over directly; oversized payloads are explicitly omitted rather than truncated into broken JSON. This enabled two useful independent reviews in the measured staged run. Both returned `needs_input`, accurately preserving unavailable market, financing-detail and PM inputs.

### Calculation and report integrity

`research_calculate` provides ordered restricted-AST arithmetic, source dependencies and explicit assumptions. It prevents calculation-name collisions and supports chaining. A calculator proves arithmetic over the inputs; it does not prove that a model selected the right accounting column or baseline.

The new `research_risk_scenarios` addresses that recurring product need with named units and formulas:

- Funding scope uses remaining capex and a separately labelled combined funding bucket.
- ATM capacity uses original authority less cumulative gross sales.
- Timing uses target ARR less the operating ARR base.
- Share growth and fixed-holder ownership reduction use different denominators.
- Hypothetical issuance prices produce canonical tables directly from Decimal results.

The tool returns explicit qualifications: gross proceeds, no fees or conversions, unchanged operating base, and an ARR timing proxy rather than revenue or cash. It rejects inconsistent authority/sales scopes and invalid scenario prices/delays. Its canonical tables are embedded verbatim in the corrected brief. This tool was verified through the native tool boundary, not through another paid agent run.

### Hooks and final acceptance

`research_review_gate` retains required questions, source ancestry, numeric calculation lineage, distinct financial and critical reviews, and unresolved inputs. Omitted or incomplete gates remain visible. New metadata explicitly says semantic truth is unchecked and delivery needs final-answer review. Final-answer citation checks flag unknown or malformed citations separately from the mechanical gate.

That distinction is evidence-driven: the measured staged run passed the gate while still producing a wrong ARR baseline, a misplaced scenario cell and unsupported narrative comparisons. The gate must not become a marketing claim that the final brief is correct.

### Provider and cost controls

For the exact selected DeepSeek model, configured reasoning `none` is now sent explicitly. Previously omission allowed the provider's default reasoning behavior. The affected cache contract is versioned. Observed receipts include zero-reasoning calls after this change; this does not establish universal provider behavior.

The model remains `deepseek/deepseek-v4.1-flash-1017`. No model/round-limit configuration activation or budget reset was performed. The global ledger is **€9.58**, including **€0.43 of uncertain reservations**. It is a conservative liability measure, not an invoice; scoped recorded model cost for the retained investigation runs is approximately **US$0.147**. These metrics differ because global history, reservation policy and rounding differ. No further paid runs were launched after the rejected final draft. No chat turns or background tasks were active at the final check.

## Frontend and chat

This investigation reuses the current chat interface, progressive execution details, private evidence and specialist status presentation. Product navigation names are unchanged. Source operations and scenario tools are discoverable from chat; no new portfolio tool picker was added.

There were no frontend edits in this investigation and no new browser acceptance claim. The earlier Ather-derived DynamicForm, attachments, stop behavior and chat management remain existing functionality. The corrected portable brief is linked from this report; the [actual agent chat](http://127.0.0.1:5188/w/ws_72496b45594b4099/intel/ask/chat_c1a53c3eff38430380572df9afdb1c25) is labelled “Rejected draft” and remains an evidence trace, not an accepted research deliverable.

## Measured outcome and remaining work

The actual research found the funded-program versus expansion-funding distinction and relevant source clauses. Bounded verification succeeded where open-ended specialists had repeatedly looped. Typed native scenarios now preserve the relevant units and denominators. The corrected brief quantifies funding, timing and dilution and supplies counterevidence and falsifiers.

The remaining end-to-end acceptance work is substantive:

1. Have the supervisor use the new typed scenario tool and preserve its tables in a fresh live run when further paid execution is authorized within a defined budget. This acceptance was not run under the nearly exhausted cap.
2. Review the **final** proposed prose and tables after synthesis, rather than assuming pre-synthesis specialist review covers later generation errors. Make delivery acceptance separate from source-lineage completion.
3. Improve durable goal/evidence checkpoints so a continuation resumes the specific missing work without repeating evidence inventories or losing the last source-reading plan. Current staged handoffs are operator-assisted.
4. Demonstrate autonomous re-prioritization when critique exposes a missing source, including successful retrieval and closure of that specific gap.
5. Expand source coverage only where it answers the outstanding deployment/funding questions. Validate financial-period mappings before using ticker-keyed XBRL, and obtain pricing/FX/NAV only when the analysis requires them.
6. Ask an actual PM whether the finding is new and useful compared with the fund's existing research. Until then, claim a source-backed lead, not alpha or institutional acceptance.

No trade, shared publication, financial-record mutation, notification delivery or recurring source activation occurred. Main report hashes and active configuration revision were checked unchanged. Full source hashes, model receipts, attempts, reviewer statuses, corrections and limitations are in [the acceptance ledger](IREN_AGENT_HARNESS_ACCEPTANCE.json).

## Final research-deliverable audit

The requested investigation is delivered with explicit independent corrections. Actual supervisor and specialist executions, public issuer source lineage, dated BIT relevance, all three quantitative risk dimensions, counterevidence and falsifiers are present. Source and arithmetic checks are recorded in the [independent audit](IREN_SOURCE_AND_CALCULATION_AUDIT.json): eight raw-source hashes, fourteen filing-input checks, rational-arithmetic verification of the scenario results, and verbatim canonical tables. The accepted IREN weight was rechecked at 8.7%. Full budget reconciliation includes zero legacy unreserved cost and €9.58 conservative liability; routine model-dispatch headroom is zero.

This delivers the research objective using the existing agents and actual data. It does not certify unattended product autonomy: the original generated final answer remains rejected, and a fresh live acceptance run of the new typed scenario tool remains unperformed. BIT has not evaluated novelty or usefulness. These limitations are part of the delivered result, not passed checks.
