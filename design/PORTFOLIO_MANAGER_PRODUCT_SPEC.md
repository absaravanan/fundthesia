# Fundthesia portfolio manager product and implementation specification

Blueprint dated 16 November 2026. Local implementation handoff updated 17 November 2026. The numbered sections retain the original design and acceptance requirements. The implementation map below identifies the current local modules; detailed verification and outstanding release requirements are tracked in [implementation status](../docs/INVESTMENT_IMPLEMENTATION_STATUS.md). Local availability is not a production-release claim.

Fundthesia should connect material developments to investment assumptions, valuation, portfolio exposure, and an accountable review or decision. Its existing research, evidence, workspace, and workflow foundations should remain the platform. Extend the current modular backend and React application rather than introducing a separate investment application.

The first release should serve a fundamental equity team with multiple funds. Deliver reliable portfolio context, thesis assumptions, expectation comparisons, structured monitoring, and a human decision journal before advanced risk models or forecast claims. Domain panels remain explicitly configured: a new workspace inherits no AI research assumptions.

## Local implementation handoff

The selected pilot is **BIT Global Technology Leaders R-I (EUR)**, ISIN **DE000A2N8127**. Its accepted 30 October 2026 top-ten disclosure covers **56.1%**, leaving **43.9% undisclosed**. The original source PDFs, dated security mapping and immutable snapshot/report history are retained. Prices, exact NAV, reconciled FX and official fund performance have not been invented. See [pilot provenance](../docs/BIT_CAPITAL_LOCAL_PILOT.md).

- [Open the local portfolio](http://127.0.0.1:5186/w/frontier/intel/book?fund=fund%3Abit_global_technology_leaders_r_i).
- [Open the private BIT Capital holdings review](http://127.0.0.1:5186/w/frontier/intel/reports/ibr_70e0d7e3a62b4085).
- [Feature verification and remaining release work](../docs/INVESTMENT_IMPLEMENTATION_STATUS.md).

### Implemented module map

| Product feature | Backend implementation | Frontend implementation |
|---|---|---|
| F01 Accepted portfolio context | `backend/services/portfolio/imports.py`, `import_jobs.py`; portfolio import/snapshot models and scoped API | Portfolio context, accepted holdings, source-console reconciliation |
| F02 Financial expectations | `backend/services/investments/metrics.py`, `assumption_checks.py`; typed observations, revisions and comparisons | `FinancialMetrics`, `FindingExpectationComparison`, `AssumptionChecks` |
| F03 Thesis assumptions | `reviews.py`, `assumption_reviews.py`; private financial/event revisions, independent review and approved projections | `InvestmentReviewWorkspace`, `AssumptionReviewPanel` |
| F04 Fund relevance | `economic.py`, `fund_relevance.py`; sourced relationships, attributable assessments and fund rules | `FundRelevancePanel`, `FundResearchEditors` |
| F05 Structured monitoring | `monitoring.py`, `conditions.py`, `maintenance.py`; approved event/deadline links, explicit schedules and immutable evaluations/occurrences | `StructuredMonitoring`, `ResearchReviewQueue` |
| F06 Human decisions | `reviews.py`; private originals, consented participant selection, independent approval and outcome reviews | `InvestmentRevisionEditor`, `InvestmentReviewWorkspace` |
| F07 Valuation | `valuation.py`, `valuation_compute.py`; multiple/FCFF DCF, frozen inputs, FX and sensitivities | `ValuationPanel`, `DCFValuation`, `ValuationOverview` |
| F08 Portfolio consequences | `scenarios.py`, `scenario_compute.py`, `risk.py`; explicit funding, mandates, user stresses and qualified covariance | `PortfolioScenarios`, `HistoricalRisk`, `RiskDatasets` |
| F09 Provider performance | `performance.py`, `performance_csv.py`, `performance_compute.py`; accepted provider files, conventions and separate display/export rights | `PerformancePanel`, `PerformanceConfiguration` |
| F10 Frozen meeting reviews | `reports.py`, `report_inputs.py`, `report_render.py`, `workqueue.py`; selected records, numeric provenance, revision links and exports | `InvestmentReportBuilder`, saved report reader, assigned review queue |
| F11 Evaluation | `backend/services/evals/research.py`, `forecast.py`, `forecast_metrics.py`, `workflow_value.py`; preregistered cohorts, human labels, agreed workflow measurements and qualified outcomes | `ResearchEvaluation`, `ForecastEvaluation`, `WorkflowValue` in Quality & evaluation; exact-capture evaluation context and uncertainty shown in research |
| F12 Workspace/fund controls | `backend/services/workspaces/settings.py`; scoped investment configuration, reviewer policies, model methods, mandates and provider revisions | Existing research configuration, access, automations and source-console forms |

### Runtime architecture

The local React/TypeScript application calls the workspace-scoped FastAPI API. Services enforce executing-user membership, current/pinned capabilities, visibility, typed financial dimensions and current source rights. PostgreSQL stores immutable accepted portfolio/research/calculation records and versioned settings. Original files use content-addressed local blob storage. Deterministic Python services calculate financial results; source claims and analyst judgments retain their provenance.

Long-running reconciliation and preview requests use durable background-task records and the existing PostgreSQL queue/workflow runtime. Native-worker rehearsals cover process interruption, owner-controlled restart, cancellation completion and late-commit rejection. Preview completion creates private research artifacts; portfolio acceptance, financial-run/report saving, sharing and human approvals remain explicit actions. The current BIT browser API now uses a dedicated native PostgreSQL queue under the foreground local supervisor; its handover preserved original data and reports. No boot service or global scheduler/delivery worker is enabled.

The [local runtime launcher](../docs/INVESTMENT_LOCAL_RUNTIME.md) provides explicit-database preflight and foreground API/UI/native-worker startup with a dedicated durable queue. Its restore-copy rehearsal verified stop/restart and queued persistence, followed by a backed-up handover of the actual BIT browser preview on its original ports.

The detailed table design, API contracts, workflow steps, frontend state rules and permissions are in sections 6–10 below. Source/provider adapters beyond reviewed files are conditional integration projects requiring an actual selected source and its permissions. Further optimization work is deferred per the user's instruction. Release gates and manager usefulness acceptance remain explicitly open where the implementation-status evidence does not prove them; no unit tests are added or run.

## 1 Product outcome and scope

The core user journey is:

1. Review a development relevant to a selected fund.
2. Inspect evidence, dates, coverage, and the economic relationship.
3. Compare the observation with the team's prior expectation.
4. Assess which thesis assumption and valuation inputs change.
5. Review the portfolio consequences under explicit scenarios.
6. Record a decision or assign a follow-up.
7. Review the expected outcome later using the information available at the original decision time.

The application supports human investment decisions. Initial releases do not place orders, infer trade approval from research publication, or claim authoritative accounting performance from snapshot holdings.

### Product constraints

- Keep research sections identical across workspaces: Overview, Research, Directory, Portfolio, Theses, Trends, Monitoring, Reports, Drafts, Research tasks.
- Keep console destinations identical: System health, Usage & costs, Sources & integrations, Automations, Activity, Research configuration, Knowledge library, Coverage management, Quality & evaluation, Members & access.
- Add panels and detail routes inside those destinations; do not add competing top-level names for valuation, decisions, or risk.
- Preserve existing capability IDs and URLs, including `book`, `radar`, and `labs`. New functionality must not require old links to change.
- Keep priority, evidence status, predictive confidence, analyst conviction, and workflow approval distinct.
- Respect private research ownership. Workspace administrators do not automatically gain access to personal models, decisions, evidence, or derived calculations.

### Fund-manager assessment and product value

The features are useful for a fundamental equity team when they shorten the path from a development to a documented, reviewable investment judgment. The most immediate value is maintaining the reasoning behind a position: what was expected, what changed, which assumption is affected, who will review it and what was decided. An attractive research feed alone does not establish that this process improves.

For the selected BIT Global Technology Leaders R-I pilot, the available data supports a dated review of the disclosed holdings. It does not support a complete portfolio construction or official performance service. The accepted ten-name disclosure represents 56.1% of published rounded fund weight; 43.9% is undisclosed. Current prices, exact NAV, quantities, cash, reconciled FX and official performance have not been supplied. These limits change which features can provide useful answers today.

| Feature | Manager's practical question | Product value | Required inputs and present limitation |
|---|---|---|---|
| F01 Accepted portfolio context | Which positions and reporting date am I actually reviewing? | Gives every discussion a reproducible holdings baseline and exposes incomplete coverage. | Accepted dated holdings and identifiers. The BIT pilot has ten disclosed positions with stale/partial qualifications; it cannot establish the rest of the portfolio. |
| F02 Expectations | Is this development different from what we believed beforehand? | Separates a surprise from an already anticipated result and retains the original belief. | Comparable metric, period, accounting basis, currency, evidence and a genuinely prior expectation. Missing or incompatible inputs cannot be turned into a surprise score. |
| F03 Thesis assumptions | Which part of the investment case needs attention? | Turns an investment thesis into an argument with owners, invalidation conditions and review dates. | Explicit human assumptions and approved revisions. The number of supporting articles is evidence activity, not a conviction probability. |
| F04 Fund relevance | Why does this matter for this fund, and why now? | Connects developments to held positions, economic mechanisms and accountable review priority. | Selected holdings, attributable relationships and assessments. Undisclosed holdings and unmapped mechanisms make coverage incomplete; a different fund can legitimately receive a different priority. |
| F05 Structured monitoring | What specific change should cause another review? | Supports repeatable threshold/event checks and separates a candidate occurrence from a human conclusion. | Exact observations or cited event statuses, freshness, cadence and ownership. In the current local pilot, on-demand checks work; scheduled sweeps are not enabled. Missing evidence remains Unknown. |
| F06 Decision journal | What did we decide, why, and what should we learn later? | Preserves original rationale, alternatives, risks, deliberate no-action decisions and later process lessons. | An attributable human decision, accepted snapshot and any required independent review. Recording or approving research does not authorize a trade. |
| F07 Valuation | How does a changed assumption affect an explicit model? | Makes earnings/multiple or FCFF DCF sensitivities reproducible and helps structure disagreement about assumptions. | Reviewed model inputs, eligible dated prices, FX where needed and model conventions. The BIT disclosure alone supplies none of these financial model inputs. |
| F08 Portfolio consequences | What does a proposed change imply under declared funding, limits and stresses? | Forces hypothetical changes to reconcile and separates known-sleeve consequences from unknown exposure. | NAV/cash, prices/FX, complete enough holdings, mandate and explicit shocks; covariance additionally needs qualified common-period returns. A stress is an assumption, not a forecast. |
| F09 Performance context | What actually happened, according to which accounting record? | Places research discussion beside a qualified provider record and explicit benchmark conventions. | Accepted entitled provider files and reconciled conventions. The BIT pilot has no imported official performance; weight-times-return estimates cannot replace it. |
| F10 Meeting reviews | Can the team reach a clear next action and reproduce this meeting later? | Freezes selected findings, assumptions, decisions, actions and numerical provenance into a readable brief. | Explicit permitted selections and owners. The real BIT brief currently contains a qualified holdings review; it does not pretend to include a manager's investment decision or complete risk review. |
| F11 Evaluation | Is the research useful, and are any predictive claims supported? | Separates workflow value, research relevance and forecast skill so a positive impression cannot stand in for evidence. | Agreed protocols, human observations/labels, frozen cohorts and qualified outcomes. Existing developer samples prove behavior, not realized manager benefit or investment alpha. |
| F12 Controls and integrations | Who can change inputs, share research and enable automation? | Makes the workflow governable across funds while preserving personal research ownership and stable product navigation. | Explicit configuration, membership/reviewer authority and source/use/export rights. Paid/live adapters require an actual selected provider; no vendor access is assumed. |

**Priority for this pilot.** Use F01, F02–F06 and F10 as the core recurring review workflow. F01 and the coverage-qualified F10 holdings brief can be inspected immediately with the public disclosure. F02–F06 become useful when the team records its real expectations, assumptions, mechanisms, review conditions and decisions. Keep F07–F09 available as input-dependent tools: numerical sophistication adds little if the source inputs are absent or the portfolio is incomplete. F11 should measure the workflow from the beginning; it should not be used to advertise an improvement before observations exist. F12 supports every stage.

**A concrete manager journey.** Begin with the dated accepted snapshot and the disclosed/undisclosed split. Select a material development and inspect its evidence and dates. For an earnings-related development, choose a compatible observation and the expectation that existed before it became available. Link the resulting change to a specific approved assumption and explain the economic channel to the held instrument. Assign the review or record a decision, including no action. If enough financial inputs exist, run and inspect a valuation or funded scenario; otherwise retain the unavailable state. Save the selected review brief and return on the recorded review date to append an outcome assessment. Each step should leave its original inputs readable under the applicable ownership, source and publication policy.

**Backend implementation.** The current module map above is the authoritative code map. FastAPI validates typed requests; workspace-scoped SQLAlchemy services enforce current membership, capability pins, visibility and source rights. PostgreSQL retains accepted snapshots, immutable revisions, reviews, calculation inputs/results and protocol records. Original files and evidence retain content fingerprints in local storage. Decimal-based deterministic services calculate deltas, valuation, funding and stresses; agents may draft explanations or proposed research, while human acceptance, saving, sharing and approvals remain explicit. Long-running previews use retained background tasks, native PostgreSQL jobs and workflow commit fences. The current local launcher runs the API/UI and a dedicated worker without enabling global scheduled ingestion or delivery.

**Frontend implementation.** Keep the team's daily workflow inside Overview, Directory, Portfolio, Theses, Monitoring and Reports. Lead with the development, fund relevance, evidence, missing inputs and next action. Portfolio's Holdings, Valuations, Decisions, Reviews, Scenarios and Performance views share explicit fund/snapshot context. A saved calculation or report keeps its own frozen inputs when the surrounding live context changes. Quality & evaluation separates research usefulness, workflow measurements and forecast outcomes. Administrative settings, source rights and task traces stay in their existing console destinations. Detailed component names are in the module map; fixed product section names remain identical across workspaces.

**How to judge whether adoption is worthwhile.** Agree timing start/stop rules for comparable research reviews and report preparation, record eligible review opportunities and material misses, assess monitor false positives, and record pseudonymous observed session returns. Register a prospective baseline/pilot protocol before the pilot begins, or explicitly label a retrospective study. Record missing timings and incomplete denominators as unknown and exclude known samples unless deliberately demonstrating the feature. Compare descriptive results alongside the manager's assessment of decision quality and missed developments. The implemented unpaired medians and recorded fractions do not establish causal savings, exhaustive recall, product retention or alpha. No economic ROI number is asserted without actual usage, costs and an agreed method.

**Manager acceptance that remains external.** A designated manager must complete a representative permitted workflow, agree ownership and collection definitions, and assess whether the output supports the investment process. The implementation, local operational checks and developer sample flows are delivered separately from that human acceptance. Credentials, complete holdings or licensed market/accounting data are needed only if those integrations are selected for the pilot. This report evaluates product usefulness and readiness; it does not evaluate whether the fund or any holding is an attractive investment.

### Proposed releases

| Release | User-visible outcome | Included features |
|---|---|---|
| R1 Reliable review | A manager can trust portfolio context, inspect assumption changes, assign monitoring, and record a decision | F01–F06, baseline F09 corrections, and basic F10–F12 |
| R2 Allocation support | A manager can evaluate valuation and transparent proposed-position scenarios | F07–F09 and expanded F10 |
| R3 Measured improvement | A team can assess usefulness prospectively and connect external risk or accounting providers | Expanded F11–F12 |

Feature IDs identify engineering scope, not navigation labels. R1 ranking uses exposure and expectation change; valuation sensitivity enters ranking only after R2 makes comparable calculations available.

## 2 Existing architecture and reuse

| Existing area | Reuse | Required extension |
|---|---|---|
| `backend/api/intel/` | Research-facing FastAPI routers | Typed contracts for portfolio snapshots, expectations, monitors, models, scenarios, and decisions |
| `backend/services/workspaces/` | Workspace configuration, capabilities, audiences, runtime, monitoring | Optional investment settings, per-fund mandates, explicit review grants |
| `backend/db/workspace.py` | Scoped SQLAlchemy sessions and private resource handling | Register new models and guard indirect access through derived records |
| `backend/services/kg/` | Stable entities, bitemporal edges, holdings and exposure links | Authoritative snapshot references and quantitative relationship revisions |
| `backend/services/evidence/` | Immutable evidence, lineage, source snapshots | Typed references to financial observations and calculation inputs |
| `backend/services/features/` | Prices, fundamentals, deterministic operators | Units, periods, FX, reconciliation, valuation and scenario operators |
| `backend/services/insights/` | Findings, verification, ranking, reports, frozen forecasts | Separate fund relevance from canonical findings and attach assumption changes |
| `backend/services/workflow/` | Steps, execution clock, checkpoints, failure handling | Investment workflow blocks and input fingerprints |
| `backend/services/agents_v2/` | Policy-controlled tools and grounded writing | Narrow tools over approved investment services |
| `backend/infra/` | Connectors, scheduler, queues, delivery outbox | Snapshot import adapters and durable recomputation events |
| `ui/src/pages/intel/` | Existing research destinations | Portfolio tabs, assumption editors, structured monitoring, decision review |
| `ui/src/hooks.ts` | Resource loading, actions, URL state | Workspace-aware keys and typed resource hooks where needed |

Important current limitations to address explicitly:

- Portfolio displays holdings-linked findings and follow-ups; it is not a complete portfolio construction interface.
- Thesis scorecards count evidence impacts. Preserve them as activity counts rather than converting them into probabilities or automatic conviction.
- Personal monitoring currently matches entities and keywords in newly published findings. Preserve that mode separately from structured numerical or event conditions.
- Return contribution uses snapshot weights times period returns. Its active-return comparison uses QQQ and can substitute zero when benchmark data is unavailable. Remove that substitution for new analytics: missing benchmarks must produce unavailable relative results.
- `DecisionLog` stores frozen model forecasts. A human decision journal requires a separate model.
- Public top-ten holdings and sample prices cannot support complete live portfolio analytics.

## 3 Target architecture

```mermaid
flowchart TD
    A[Configured sources and portfolio imports] --> B[Immutable captures and import staging]
    B --> C[Identity unit period and coverage validation]
    C --> D[Accepted portfolio snapshots and metric observations]
    C --> E[Verified research findings]
    D --> F[Expectations and thesis assumptions]
    E --> F
    F --> G[Fund relevance and review queue]
    D --> H[Valuation and scenario calculations]
    F --> H
    G --> I[Overview Portfolio Theses and Monitoring]
    H --> I
    I --> J[Human decisions and assigned follow-ups]
    J --> K[Reports and outcome reviews]
    E --> K
    K --> L[Quality and evaluation]
```

Use the current FastAPI application, PostgreSQL, SQLAlchemy, Alembic, worker runtime, and React/TypeScript frontend. Keep computation in Python services and pure operators. Use existing evidence storage and file abstractions for imported files and frozen calculation inputs. A graph database, separate microservices, new event broker, and frontend state framework are unnecessary for the initial scope.

### Service boundaries

| Proposed package | Owns | Must not own |
|---|---|---|
| `services/portfolio/` | Imports, reconciled snapshots, valuation coverage, portfolio read models | Research publication or order execution |
| `services/investments/metrics.py` | Metric definitions, compatible observations, period and unit normalization | Source credentials |
| `services/investments/expectations.py` | Expectation revisions and comparisons | Analyst conviction changes |
| `services/investments/theses.py` | Assumptions, thesis revisions, accountable reviews | Automatic trades |
| `services/investments/relevance.py` | Fund-specific relevance, explanations, review queue projections | Canonical fact verification |
| `services/investments/monitoring.py` | Structured conditions, evaluations, occurrences, review states | Free-form code execution |
| `services/investments/valuation.py` | Versioned models and deterministic valuation runs | Inventing missing inputs |
| `services/investments/scenarios.py` | Hypothetical portfolio changes and risk adapters | Claiming simulated results are forecasts |
| `services/investments/decisions.py` | Human rationale, approval records, reviews | Replacing frozen model forecasts |

Routers validate inputs and invoke services. Services enforce scope, lifecycle, input compatibility, and transactions. Operators perform deterministic arithmetic. Agents may draft explanations or proposed links; they cannot approve their own outputs or change accepted numerical inputs.

### Durable update flow

Commit an accepted domain revision and a recomputation event in one database transaction. Reuse existing outbox infrastructure if it supports internal event consumption; otherwise add a small PostgreSQL `investment_events` table consumed by the current worker. Do not reuse an external transport record as an internal event without verifying its contract.

The local investment services now emit transactional markers for accepted snapshots, financial/event observations, expectations, assumptions, decisions, approved selections, monitor evaluations, valuation/scenario results and reports. Scheduled monitor checks retain immutable receipts per event, monitor and consumer version; output-only markers cannot feed back into the monitoring input trigger. Existing canonical finding history stays in its own ledger. Historical acquisition events are not invented. See [durable update verification](../docs/INVESTMENT_DOMAIN_EVENTS_ACCEPTANCE.json).

Proposed event types include `portfolio.snapshot_accepted`, `metric.observation_recorded`, `expectation.revised`, `thesis.revised`, `finding.revised`, `monitor.evaluated`, `valuation.completed`, and `decision.recorded`.

Consumers deduplicate on `(workspace_id, event_id, consumer_version)`. Calculation keys also include input revision hashes, code version, effective time, knowledge cutoff, and visibility scope. Replays write into their own namespace and never send live notifications. Before delayed work executes, revalidate current membership and intersect its grants with the original authority.

## 4 Shared data and numerical contracts

### Ownership and references

All new domain tables use explicit workspace ownership. Local IDs are unique within `(workspace_id, id)` and every domain foreign key includes `workspace_id`. Instruments, funds, theses, and directory entities reference existing graph identities; do not create parallel company or ticker registries.

Personal artifacts also use the existing private-resource pattern, explicit `owner_id`, and an allowed visibility value. An artifact derived from private inputs remains private. A public aggregate must not reveal that another member has a private model, position scenario, monitor, or decision.

Sharing creates an explicit shareable revision after evidence review. It is not a direct `visibility` field update. A proposed decision-review submission includes only selected content and consented evidence. Extend the existing review visibility mechanism for the new model rather than assuming an administrator can inspect it.

### Time semantics

Store business time and knowledge time separately:

| Field | Meaning |
|---|---|
| `effective_at` or a fiscal period | When the position or financial fact applies |
| `published_at` | When the source says it published the information, if known |
| `recorded_at` | When Fundthesia acquired this revision |
| `knowledge_cutoff` | Latest acquired information eligible for a read or run |
| `superseded_at` | When Fundthesia recorded a replacement |

Eligibility requires both valid business time and knowledge time. A late-acquired historical filing must not appear in a replay before acquisition. Backdated edits create new revisions. Freeze input revisions for decisions and reports; current live tables cannot reconstruct a decision's historical assumptions reliably by themselves.

### Numeric conventions

- Monetary values, quantities, exchange rates, and weights use bounded PostgreSQL `NUMERIC` and Python `Decimal` at authoritative boundaries. Send decimals as JSON strings with explicit units. Convert only chart coordinates to JavaScript numbers.
- Store weights and returns as fractions: `0.08` is 8%. A percentage-point delta uses a distinct unit. Never mix 8 and 0.08 implicitly.
- Financial observations specify currency, scale, fiscal period, period kind, accounting basis, and consolidation scope. Distinguish a quarterly flow, annual flow, period-end stock, run rate, and forward estimate.
- Use stable instrument identity. Shares, bonds, derivatives, and share classes remain distinct even if their issuer is the same. Tickers are aliases with venue and effective dates.
- Missing values remain null with reason codes. Do not convert missing prices, benchmarks, or unknown directions to zero.
- Proposed enumerations use checked strings or constrained schema fields; do not allow arbitrary client-supplied status values.

### Coverage envelope

Every portfolio, valuation, scenario, and report response carries coverage separately from its analytical result:

```json
{
  "knowledge_cutoff": "2026-11-16T08:00:00Z",
  "coverage": {
    "holdings_scope": "partial_disclosure",
    "known_weight_fraction": "0.63",
    "priced_weight_fraction": "0.59",
    "unpriced_weight_fraction": "0.04",
    "undisclosed_weight_fraction": "0.37",
    "sample_inputs": false,
    "freshness_status": "stale",
    "limitations": ["Partial holdings disclosure", "One instrument lacks an eligible price"]
  }
}
```

This example assumes disclosed weights are fractions of a known total NAV. Without that denominator, the weight fractions are null, with a reason. For leveraged or short portfolios, report signed net exposure and absolute gross exposure separately; these must not be interpreted as long-only NAV coverage. Never normalize partial holdings to 100%.

## 5 Product feature specifications

### F01 Reconciled portfolio context

**User outcome:** the manager sees which fund and holdings snapshot the application is analyzing, how complete it is, and which records need attention.

**Existing foundation:** graph holdings, fund selection, configured connections, position detail, and public disclosure metadata.

**Backend implementation:**

1. Add a staged CSV import using an existing file upload reference. Define a provider adapter interface for later portfolio-system feeds.
2. Store the original file checksum and import mapping revision. Validate instruments, units, dates, currencies, duplicate rows, totals, and snapshot semantics.
3. Require the import to declare `complete_snapshot`, `partial_disclosure`, or a later explicitly supported transaction/delta format. R1 accepts snapshots only.
4. Quarantine ambiguous identities rather than guessing tickers. Permit a stable source disclosure identity where a verified market identifier is unavailable.
5. Show a reconciliation preview. Acceptance atomically creates an immutable accepted snapshot and projects holdings edges for compatibility.
6. A complete snapshot can close omitted positions under its declared scope; a partial disclosure cannot imply omitted positions were sold. Block contradictory overlapping snapshot scopes pending review.
7. Deduplicate retried imports using workspace, source, file checksum, mapping revision, and effective date. Corrections reference the prior snapshot.

**Proposed data:** `portfolio_imports`, `portfolio_snapshots`, `portfolio_positions`; existing graph nodes and edges remain the relationship index. Cash is an explicit position type. A snapshot records NAV, base currency, gross/net semantics, reconciliation result, source coverage, and accepted revision.

**Frontend:** Sources & integrations owns upload, field mapping, validation, and acceptance. Portfolio shows the accepted date, completeness, price coverage, sample state, and a holdings table. Operators resolve import problems in the console; PMs see their investment consequence and a link to details.

**Acceptance:** repeating an import creates no duplicate positions; incomplete disclosures do not erase holdings; ambiguous identifiers block acceptance; fund switches immediately clear prior fund data; imports acquired later are unavailable to earlier replay cutoffs.

### F02 Financial observations and expectation comparisons

**User outcome:** a manager can see whether a development differs from the team's prior assumption and any separately licensed external expectation.

**Backend implementation:** add metric definitions with dimensional schemas. Normalize source observations into versioned facts referencing evidence. Retain reported, management-guidance, analyst-estimate, consensus, and valuation-implied values as separate categories. Never silently substitute one for another.

`compare(observation_revision, expectation_revision)` requires compatible entity, metric, fiscal period, currency, scale, accounting basis, and consolidation scope. Return explicit incompatibility reasons. For a prior expectation, require that it was recorded before the compared observation became known. A subsequently created estimate is a retrospective comparison and must be labeled accordingly.

An explicit FX selection may convert an observation into the expectation currency. Require matching input periods, a positive exact rate, rate basis (period average, period end or analyst selected), eligible citation and rationale. Freeze the original amount/currencies and selected conversion with the comparison. Different selections create separate immutable comparisons; no conversion is inferred. This is a cited analyst comparison convention, not an independently verified rate or accounting restatement.

For compatible numbers calculate absolute delta and relative delta; when the expectation is zero, relative delta is unavailable. Preserve the observed metric's sign. Whether higher is favorable belongs to a configured financial interpretation, not the arithmetic operator.

**Proposed data:** `metric_definitions`, `metric_observations`, `expectation_revisions`, `expectation_comparisons`. Reuse eligible fundamental and KPI stores through adapters. Existing records without enough period or unit metadata remain unqualified observations until reviewed.

**Frontend:** Directory contains entity financial metrics; Theses contains the team's assumption table; Insight detail contains a comparison card with reported value, prior expectation, delta, date, and economic interpretation. Consensus is hidden or unavailable when the workspace lacks a source entitlement.

**Acceptance:** quarterly and annual values cannot be compared accidentally; USD and EUR require a frozen FX conversion; zero denominators remain undefined; a later estimate cannot appear as the team's prior belief; every numerical output links to its inputs.

### F03 Thesis assumptions and review history

**User outcome:** a thesis is a maintained investment argument with explicit assumptions, rather than a stream of positive and negative articles.

**Backend implementation:** keep the existing thesis and pillar identities. Add immutable thesis revisions and structured assumptions referencing metric definitions or observable events. Each assumption has an owner, importance, expected range or event, horizon, invalidation condition, and review date. Fund-specific implementation links allow one shared thesis to affect several funds differently.

Store evidence impacts as reviewable associations: supporting, challenging, neutral, or unresolved. Source repetition does not increase independent corroboration. An agent may propose an impact, but material assumption changes and analyst conviction revisions require attributable human action.

Conviction is an explicitly configured ordinal or numeric analyst judgment with rationale; it is never computed as the ratio of supportive articles. One important contradiction can open an urgent review regardless of activity counts.

**Proposed data:** `thesis_revisions`, `thesis_assumptions`, `thesis_review_events`, plus revisioned links to findings and expectations. Approved shared revisions update compatible graph projections without rewriting historical revisions.

**Frontend:** extend Theses with assumption rows, owner, review date, latest observation, prior expectation, change, and evidence. Show material challenges first. Preserve existing four- and twelve-week counters with the label Evidence activity.

**Acceptance:** thesis list and detail agree; editing creates a revision; a shared thesis retains separate fund implications; private draft assumptions do not appear in shared reports; replay displays the eligible revision and conviction.

### F04 Economic relationships and relevance to each fund

**User outcome:** a manager understands why a development matters for a holding and why it was prioritized.

**Backend implementation:** enrich exposure relationships with revisioned mechanism, revenue/cost/capital channel, time horizon, estimate range, evidence, and valid dates. A proposed coefficient must declare its unit and method. A relationship can remain qualitative when numerical sensitivity is unavailable.

Compute fund-specific relevance separately from the canonical `Insight`. A finding does not change truth or verification status when another fund holds a different position. Relevance uses a selected snapshot, directional relationship, affected assumptions, novelty, urgency, and analyst feedback.

Start with versioned deterministic rules. For example, a critical review can require a material invalidation condition affecting a held position; a high review can require a significant expectation change or a near-term unresolved catalyst. Exact thresholds are configurable and validated against pilot labels. Avoid a weighted formula that treats all missing sensitivity inputs as zero.

Store rationale facts and rule contributions. Do not ask an LLM to invent the reason a deterministic rule fired. Keep off-portfolio candidates available so holdings filters do not prevent idea generation.

**Proposed data:** `economic_relationship_revisions`, `fund_finding_impacts`, `research_review_items`. Cache keys include fund and snapshot revision. Neutral, unknown, positive, negative, and mixed directions remain distinct; fix the existing downward-count shortcut.

**Frontend:** Overview defaults to material developments for an explicitly selected fund. Cards show the development, affected assumption, exposure, reason for priority, evidence status, and useful action. Keep raw feature contributions behind details. Add Review assumption, Assign follow-up, and Record decision actions.

**Acceptance:** the same finding can have different relevance in two funds without duplicating the canonical finding; unknown direction is not bearish; source duplication does not inflate materiality; missing holdings show unknown relevance rather than no relevance.

### F05 Structured monitoring and catalyst tracking

**User outcome:** users can monitor explicit financial conditions and dated events, with a clear distinction between a source match and a verified condition.

**Backend implementation:** retain current keyword monitors. Add typed modes: `keyword_match`, `metric_threshold`, `metric_change`, `dated_event`, and `thesis_condition`. Store rules as a validated expression tree with an allowlist of operators; do not execute Python, SQL, or arbitrary client expressions.

An expression includes a metric or event identity, comparison operator, compatible unit, period selector, evaluation cadence, freshness limit, owner, evidence policy, and due date. Numeric evaluation is deterministic. Event extraction may propose an occurrence but requires suitable evidence and any configured review.

Separate three states:

- Monitor lifecycle: active, paused, archived.
- Evaluation result: met, not met, unknown, error.
- Occurrence review: proposed, confirmed, dismissed.

A missing observation yields unknown. A numerical condition not being met does not refute the overall investment thesis. A due date passing with incomplete coverage creates a review-needed state, not proof the event failed.

**Proposed data:** `monitor_definitions`, `monitor_evaluations`, `monitor_occurrences`, with an explicit adapter to existing `FollowUp` records. Preserve old IDs and history; do not relabel legacy keyword matches as validated metric conditions.

Use change-triggered evaluation after eligible observations and a scheduled sweep for deadlines and freshness. Deduplicate alerts per monitor revision, occurrence, and recipient. Apply re-arm/hysteresis policies so a fluctuating metric does not send the same alert repeatedly.

**Frontend:** Monitoring offers a plain-language rule builder, preview of the precise rule, historical dry run, evidence, latest evaluated time, next check, owner, and due date. Private monitors remain private; shared follow-ups use existing grants. JSON is an advanced console detail.

**Acceptance:** stale or missing data yields unknown; corrections create a revised evaluation; a confirmed occurrence remains auditable after dismissal or correction; retries do not duplicate alerts; monitoring stops after access revocation or archive.

### F06 Human investment decision journal

**User outcome:** the investment team records what it decided, why, and what it expects to learn later, including deliberate decisions to take no action.

**Backend implementation:** create human decisions separately from forecast `DecisionLog`. A decision references a fund, instrument or thesis, immutable evidence bundle, portfolio snapshot, rationale, alternatives, risks, expected outcome, owner, and review date. Optional current/proposed weights must specify whether they are hypothetical.

Lifecycle: private draft → submitted shareable revision → approved or returned → superseded. Approval is a research decision record, not a trading permission. A submitted revision is frozen; further editing creates another draft. A policy may require an independent reviewer. Select a reviewer through explicit grants; existing operator/admin roles do not imply investment authority automatically.

Decision reviews append observations, outcomes, and lessons without rewriting original rationale. Separate thesis validity, price outcome, and process quality. A favorable price move alone does not establish that the rationale was right.

**Proposed data:** `investment_decisions`, `investment_decision_revisions`, `investment_decision_reviews`, `investment_approvals`. All records derived from private evidence remain private until an explicit publication path creates a shareable revision.

**Frontend:** Portfolio includes a Decisions tab and a Record decision drawer from findings, thesis detail, and position detail. Show review dates and unresolved decisions on Overview. The form supports add, trim, hold, exit, initiate, hedge-review, and no-action records without generating orders.

**Acceptance:** approved versions are immutable; self-review is rejected when independence is required; original assumptions remain readable after models change; another member cannot infer private decisions through counts or notifications.

### F07 Valuation models and sensitivity analysis

**User outcome:** a manager can assess how an assumption change affects an explicit valuation model.

**Backend implementation:** implement a narrow equity multiple model first: future earnings per diluted share × exit multiple, plus modeled interim distributions, compared with current eligible price over a declared horizon. Define earnings basis, share count assumptions, currency, distributions, and annualization precisely. Reject unsupported instrument types instead of applying equity formulas to bonds or derivatives.

Add a DCF template only after testing cash-flow basis, discounting convention, enterprise-to-equity bridge, terminal value, net debt, diluted shares, and horizon handling. Template schemas are versioned and permit bounded arithmetic expression trees rather than arbitrary formulas with code execution.

Each run freezes model revision, inputs, source evidence, FX, market-price time, calculation version, and cutoff. Bull/base/bear cases are analyst assumptions; weights are optional and require an explicit rationale. Do not label those weights calibrated probabilities.

Sensitivity calculations vary explicitly selected inputs across bounded ranges. Show separate isolated sensitivities unless the user selects a joint scenario. An agent can explain computed changes but cannot fill absent financial assumptions invisibly.

**Proposed data:** `valuation_models`, `valuation_model_revisions`, `valuation_runs`, with immutable result JSON and content-addressed input bundles.

**Frontend:** Portfolio position detail contains Valuation, assumptions, scenario cases, and a sensitivity table. Theses links assumptions to affected model inputs. Changes show before/after valuation and the assumptions responsible. A missing critical input produces an incomplete model state.

**Acceptance:** deterministic financial fixtures match independently calculated values; changes in earnings and multiple reproduce the expected result; currency mismatch blocks execution without explicit FX; terminal growth at or above discount rate is rejected for the relevant DCF formula; private models never enter shared relevance or reports silently.

### F08 Portfolio scenario and sizing review

**User outcome:** a manager can compare the current accepted portfolio with a hypothetical change under transparent assumptions.

**Backend implementation:** start with supported listed-equity and cash scenarios. Require an accepted snapshot, frozen prices, explicit NAV/base currency, and a complete proposed funding change. Increasing one position must identify a cash reduction or offsetting positions. Distinguish long-only weights from signed long/short exposure.

For a fully covered simple scenario, portfolio return is `sum(weight_i × scenario_return_i)`. Report contributions and known exposure. For partial holdings, show the known-sleeve contribution and unknown remainder; do not call it total portfolio loss. Do not equate economic relationship strength with price-return sensitivity.

For historical covariance risk, align total-return observations, calendars, and FX; report sample size, missing assets, estimation window, and method. Missing covariance blocks a full-portfolio estimate. Initial stress assumptions are user-defined shocks, not predicted outcomes.

Validate proposed changes against configured position, sector/theme, gross/net, cash, and liquidity constraints. A sizing comparison returns consequences and breaches; it does not produce an unexplained optimal size. External risk adapters can later return provider method, timestamp, scope, and raw evidence.

**Proposed data:** `portfolio_scenarios`, `portfolio_scenario_revisions`, `portfolio_scenario_runs`, and versioned mandate/risk configuration.

**Frontend:** Portfolio includes Scenarios and a Compare proposed change drawer. Show current versus hypothetical weights, funding source, risk/exposure differences, constraint results, coverage, and assumptions. Use tables before adding complex graphics.

**Acceptance:** weights and funding reconcile; short exposure is signed correctly; missing holdings remain unknown; price shocks use compatible units; a simple two-position fixture reproduces exact contribution arithmetic; a saved scenario never changes when the live portfolio changes.

### F09 Performance context and attribution

**User outcome:** a manager can distinguish approximate research contribution analysis from an authoritative performance record.

**Backend implementation:** R1 retains snapshot-based calculations with explicit method labels. Remove fallback benchmark zeroes. Configure benchmark and base currency per fund; require compatible time windows and corporate-action/FX treatment. Include missing-price and missing-weight coverage in report text as well as structured data.

R2 supports imported authoritative performance series and position contributions through a provider adapter. Build transaction-aware performance internally only as separate scope requiring transactions, cash flows, fees, corporate actions, valuation policies, and reconciliation fixtures. A period return attached to a current weight is not sufficient.

Use names such as Snapshot contribution estimate and Imported official performance. Do not imply Brinson allocation/selection attribution or factor attribution when the method calculates only weight × return.

**Frontend:** Portfolio Performance panel shows method, source, benchmark, coverage, timestamp, and contribution table. Reports repeat those qualifications adjacent to numerical claims.

**Acceptance:** no benchmark data produces unavailable active comparison; partial snapshots never produce an unlabeled full-fund return; selected fund is passed explicitly to every calculation and report generator.

### F10 Accountable research reviews and investment reports

**User outcome:** findings become assigned reviews, decisions, and concise investment-meeting material.

**Backend implementation:** extend `research_review_items` with owner, due date, selected fund, finding/thesis links, priority, resolution, and resolution references. Distinguish a background Research task that executes work from the accountable human review item it serves.

Reports freeze the selected snapshot, relevant finding revisions, assumption comparisons, eligible models, decision revisions, coverage, and cutoff. A report writer receives only permitted frozen inputs. Verification checks every numerical claim against computed results. A blocked writer can fall back to a deterministic report with the same coverage and selected scope.

Suggested report structure: material developments; challenged assumptions; portfolio exposure; decisions made; unresolved reviews; near-term catalysts; coverage limitations. Operational traces remain linked details.

**Frontend:** Reports provides meeting briefs and review archives using current navigation and export patterns. Overview and Portfolio show personal assigned work and permitted shared work. An analyst can mark a finding as understood with no action and a reason, preventing repeated review requests.

**Acceptance:** every material item has a decision, an assigned follow-up, or an explicit no-action resolution; exports preserve sample/coverage labels; a corrected finding marks dependent reports as containing a superseded input rather than rewriting the saved report.

### F11 Prospective usefulness and prediction evaluation

**User outcome:** the team can distinguish engineering correctness, research usefulness, and predictive skill.

**Backend implementation:** create independent evaluation datasets for each question. Research labels include relevance, novelty, materiality, duplication, missed development, and required follow-up. Record evaluator, fund, point in time, and label revision. Freeze the eligible universe and evaluation protocol before calculating ranking metrics.

Forecast evaluation continues to use frozen forecast records. Evaluate calibration, discrimination, base rates, horizon, confidence intervals, and out-of-sample periods. A minimum sample count is only an eligibility check. Unknown or unobservable outcomes are not losses or wins. Overlapping forecasts for the same story require cluster-aware analysis.

For workflow value, measure review time, report preparation time, material misses, monitor false positives, and retention with an agreed pilot protocol. Do not infer investment alpha from positive feedback, a few correct calls, or developer fixture tests.

**Local implementation:** Workflow value now registers immutable prospective or explicitly retrospective baseline/pilot windows and collection definitions, requires the designated evaluator’s agreement, records timed or unknown human observations and immutable corrections, and freezes descriptive medians, recorded miss/false-positive fractions and pseudonymous observed return participation. Samples are excluded by default. Private/shared authorization, current evidence access, point-in-time reads and EvalRun fingerprints are enforced. Observed session returns do not establish product retention or abandonment. The [local console](http://127.0.0.1:5186/w/frontier/admin/evals?tab=workflow) provides registration, agreement, recording, correction and finalization. See [functional acceptance](../docs/INVESTMENT_WORKFLOW_VALUE_ACCEPTANCE.json); actual manager usefulness remains unestablished.

**Proposed data:** `research_evaluation_labels`, `research_evaluation_runs`, and aggregate usage events respecting visibility. Reuse current evaluation infrastructure rather than create another scoring runtime.

**Frontend:** Quality & evaluation separates coverage, usefulness, workflow value, and prediction results. PM-facing forecasts show uncertainty and applicable sample context; detailed evaluation machinery stays in the console.

**Acceptance:** metrics exclude sample research by default; a held-out evaluation cannot be tuned in the same run; unreadable private labels do not leak through totals; no calibration badge is triggered solely by reaching thirty observations.

### F12 Investment configuration and integrations

**User outcome:** each workspace and fund uses explicit investment settings without changing product names or inheriting unrelated research defaults.

**Backend implementation:** extend validated settings with an optional investment module, enabled model templates, reviewer policy, metric definitions, relevance rule revision, monitor limits, and allowed data providers. Store fund mandate and benchmark revisions with fund identity, not as a single global default. Explicit fund IDs are required for new analytical writes and runs.

Sources & integrations configures portfolio and market-data adapters with encrypted credentials and entitlement metadata. Research configuration defines financial conventions and templates. Members & access grants decision-review permissions. Automations defines schedules; activation does not silently start ingestion or publication.

R1 uses staged files and available sources. A portfolio-system connector, external consensus provider, risk provider, or trading integration is a separate adapter project with a concrete schema and license review. No specific paid vendor is assumed.

**Frontend:** enhance existing console forms with validated controls and preview. Hide disabled investment panels while retaining authorized historical reads according to existing capability policy. Keep `ui/src/product.ts` and the backend catalog aligned.

**Acceptance:** new generic workspaces stay generic; a capability toggle cannot grant data access; changing a fund benchmark does not rewrite historical reports; disabling a provider stops future use but preserves permitted historical lineage.

## 6 Proposed persistence design

Implement tables by release, not all at once. This inventory groups related tables; physical indexes and exact migration names must be finalized against the then-current migration head.

| Aggregate | Proposed tables | Essential fields and constraints |
|---|---|---|
| Portfolio import | `portfolio_imports` | source/file reference, checksum, mapping revision, effective date, status, validation report, accepted snapshot; unique dedupe key |
| Portfolio snapshot | `portfolio_snapshots`, `portfolio_positions` | fund, source scope, NAV/currency, coverage, recorded time, positions with quantity/value/weight/instrument; immutable after acceptance |
| Financial facts | `metric_definitions`, `metric_observations` | dimension schema, entity, fiscal period, basis, decimal value, evidence, revision/supersession |
| Expectations | `expectation_revisions`, `expectation_comparisons` | owner/visibility, applicable fund/thesis, metric period, range, input revisions, compatibility result |
| Theses | `thesis_revisions`, `thesis_assumptions`, `thesis_review_events` | existing thesis ID, revision, owner, falsifier, importance, conviction rationale, review date |
| Relevance | `economic_relationship_revisions`, `fund_finding_impacts`, `research_review_items` | mechanism evidence, fund/snapshot/finding revision, rule version, rationale, assignment/resolution |
| Monitoring | `monitor_definitions`, `monitor_evaluations`, `monitor_occurrences` | typed AST, lifecycle, input revisions, evaluation result, occurrence review, dedupe identity |
| Decisions | `investment_decisions`, `investment_decision_revisions`, `investment_decision_reviews`, `investment_approvals` | fund, action, snapshot and evidence references, private/shareable revision, approver, outcome review |
| Valuation | `valuation_models`, `valuation_model_revisions`, `valuation_runs` | template/version, instrument, unit-checked input map, scenarios, immutable input/output hash |
| Scenarios | `portfolio_scenarios`, `portfolio_scenario_revisions`, `portfolio_scenario_runs` | snapshot, hypothetical changes, shock set, mandate revision, computed coverage and results |
| Evaluation | `research_evaluation_labels`, `research_evaluation_runs` | frozen population, labels, protocol, evaluation version and visibility |

Use relational fields for identity, ownership, periods, status, dates, and queryable metrics. Use validated JSONB for expression trees, frozen result payloads, and bounded metadata. Do not put the entire domain into unvalidated JSON.

Required index families: workspace/fund/effective date for snapshots; workspace/entity/metric/fiscal period/recorded time for observations; workspace/owner/due date for reviews and monitors; workspace/fund/recorded time for decisions; workspace/input fingerprint for runs. Include visibility filters in query planning, then confirm indexes with measured query plans.

Every calculation run records input references, canonical input hash, operator/template version, cutoff, namespace, actor scope, coverage, status, and output hash. Errors preserve a user-safe reason plus operator diagnostics in the console. Enforce append-only accepted revisions through database constraints/triggers where necessary, not only UI controls.

## 7 Backend API contracts

Routes below are proposed suffixes under `/api/workspaces/{workspace_id}`. The existing router registration supports this workspace-qualified pattern. Register new router modules in `backend/api/__init__.py`; preserve existing compatibility routes. Resolve workspace ownership from authenticated route context, not a body-supplied workspace ID.

| Route | Purpose | Mutation protection |
|---|---|---|
| `POST /intel/portfolio/imports` | Stage a permitted uploaded file | operator, idempotency key |
| `GET /intel/portfolio/imports/{id}` | Validation preview | permitted import reader |
| `POST /intel/portfolio/imports/{id}/accept` | Accept reconciled snapshot | operator, expected revision |
| `GET /intel/portfolio/snapshots?fund_id=...` | Eligible snapshots and coverage | fund/workspace access |
| `GET /intel/portfolio/review?fund_id=...` | Holdings and material reviews | permitted shared and personal inputs only |
| `GET /intel/entities/{id}/metrics` | Financial observations | source entitlement and visibility |
| `POST /intel/expectations` | Create expectation revision | analyst, evidence validation |
| `POST /intel/expectation-comparisons` | Compare eligible frozen inputs | analyst; private if any input is private |
| `POST /intel/theses/{id}/revisions` | Save a thesis draft | analyst, expected revision |
| `POST /intel/theses/{id}/reviews` | Record attributable review | configured review grant |
| `POST /intel/monitors` | Create typed monitor | analyst; shared rules require allowed grant |
| `POST /intel/monitors/{id}/dry-run` | Evaluate without delivery | same read authority as inputs |
| `POST /intel/monitors/{id}/transitions` | Pause, resume, archive | owner or authorized shared operator |
| `POST /intel/decisions` | Create private decision draft | analyst |
| `POST /intel/decisions/{id}/submit` | Create reviewable selected revision | explicit sharing and evidence consent |
| `POST /intel/decisions/{id}/reviews` | Approve, return, or append outcome review | action-specific grants and revision guard |
| `POST /intel/valuation-models` | Create draft model | analyst |
| `POST /intel/valuation-models/{id}/runs` | Run frozen model | analyst; bounded run |
| `POST /intel/portfolio/scenarios` | Save hypothetical revision | analyst, explicit fund/snapshot |
| `POST /intel/portfolio/scenarios/{id}/runs` | Compute scenario | analyst; bounded run |
| `POST /intel/reports/investment-review` | Generate frozen review | analyst and publication policy |
| `GET /intel/investment-runs/{id}` | Read calculation status and permitted result | original visibility scope |

Reads and list routes for each new aggregate follow the same scoped pattern and use stable cursor pagination. All historical reads accept explicit business time and knowledge cutoff; the frontend replay adapter supplies them consistently. Legacy `as_of` semantics remain supported without silently changing their meaning.

Short deterministic validation can return synchronously. Imports, large scenarios, model generation, and report generation return `202` with a durable run reference. Reuse existing task polling and cancellation. Cancellation of one subscriber must not cancel a shared cached result used by another authorized run.

### Example structured monitor request

```json
{
  "title": "Review quarterly margin below our assumption",
  "visibility": "private",
  "fund_id": "fund:example",
  "kind": "metric_threshold",
  "condition": {
    "operator": "lt",
    "metric": "operating_margin",
    "entity_id": "issuer:example",
    "period": {"fiscal_year": 2027, "fiscal_quarter": 1},
    "accounting_basis": "gaap",
    "threshold": {"value": "0.18", "unit": "fraction"}
  },
  "freshness": {"max_source_age_days": 120},
  "due_at": "2027-05-15T16:00:00Z",
  "expected_revision": 0
}
```

The period end is interpreted using the issuer's configured fiscal calendar. Source freshness is separate from fiscal period selection. A dry run explains which observation qualified, or why no eligible comparison exists.

Core financial success responses now have explicit Pydantic/OpenAPI schemas, including decimal strings, revision metadata and legacy/page envelopes. The financial editor uses TypeScript types generated from the backend serialization schemas; `scripts/generate-investment-metric-types.py --check` verifies parity. See [financial contract verification](../docs/INVESTMENT_FINANCIAL_CONTRACT_ACCEPTANCE.json).

### Error and concurrency contract

Return structured errors with `code`, `message`, optional `field_errors`, `current_revision`, and `retryable`. Use `409` for stale revision/idempotency mismatch, `422` for unit or period incompatibility, `403` for a known permitted resource with a forbidden operation, and the existing concealed-resource convention for inaccessible private/cross-workspace IDs. A create retry with the same idempotency key and different body is a conflict.

The local implementation now exposes typed error envelopes and field locations in OpenAPI and the frontend API layer. Validation responses omit submitted private values and context. Authentication/workspace failures use the same contract for investment routes; existing `detail` remains compatible. See [error contract verification](../docs/INVESTMENT_API_ERROR_ACCEPTANCE.json).

Reject unauthorized replay mutations and archived-workspace writes server-side. UI-disabled buttons are not authorization. Keep decimals as strings in OpenAPI schemas and generate or validate matching TypeScript contracts rather than duplicating permissive `any` shapes.

## 8 Workflow and agent implementation

Register new blocks in the existing workflow loader. Suggested deterministic steps:

```text
portfolio.stage_import → portfolio.validate_import → portfolio.accept_snapshot
metrics.normalize → expectations.compare → investments.compute_relevance
monitoring.evaluate → monitoring.record_occurrence → existing delivery outbox
valuation.freeze_inputs → valuation.compute → valuation.verify
scenarios.freeze_inputs → scenarios.compute → scenarios.check_constraints
reports.freeze_review_inputs → optional grounded writer → existing product checks
```

Snapshot acceptance is an explicit authorized transition, not an automatically chained action after an unreviewed upload. Similar explicit gates apply to shared publication and decision approval.

Add tools such as `get_portfolio_snapshot`, `compare_expectation`, `get_thesis_assumptions`, `run_valuation`, `run_portfolio_scenario`, and `draft_investment_decision` through the existing tool registry. Each tool calls the same scoped service as HTTP, returns evidence/provenance, and narrows rather than expands authority.

LLMs may extract candidate facts into strict schemas, propose economic mechanisms, draft interpretations, and explain computed results. Deterministic code validates identity/units/periods, computes financial values, evaluates thresholds, enforces limits, and writes audit records. Human reviewers approve substantive shared thesis changes and investment decisions under workspace policy.

## 9 Frontend architecture and interaction design

Extend React, TypeScript, React Router, existing UI components, and resource hooks. Keep product state in APIs and URL parameters; do not create a second client-side investment datastore.

### Information architecture

| Destination | Proposed user-facing additions |
|---|---|
| Overview | Fund selector, material assumption changes, assigned reviews, due decisions, compact coverage status |
| Research | Grounded questions over selected fund, assumptions, and permitted models; launch bounded tasks |
| Directory | Financial metric history, counterparties, economic mechanisms, source dates |
| Portfolio | Holdings, Decisions, Valuation, Scenarios, Performance panels and linked detail views |
| Theses | Assumptions, falsifiers, conviction revisions, owner, reviews, fund implications |
| Trends | Evidence patterns with links to assumptions and affected holdings |
| Monitoring | Typed rule builder, condition/evidence status, ownership, deadlines, occurrence review |
| Reports | Frozen investment reviews, meeting briefs, correction dependencies, exports |
| Drafts | Proposed thesis updates, decision revisions, and findings with publication preview |
| Research tasks | Durable analysis runs linked to the human review they serve |

These panel names do not replace the section names or capability IDs. Capability gating and optional model templates must be explicit in backend configuration.

### Proposed component modules

```text
ui/src/components/investments/
  PortfolioContext.tsx          snapshot date, selected fund, scope and price coverage
  ExpectationComparison.tsx     prior expectation and compatible actual observation
  ThesisAssumptionTable.tsx     assumptions, owners, invalidators and update actions
  EconomicImpact.tsx            mechanism, evidence and financial sensitivity
  ReviewAssignment.tsx          owner, due date and resolution
  MonitorRuleBuilder.tsx        bounded typed conditions and dry-run preview
  DecisionEditor.tsx            draft rationale, alternatives and frozen references
  DecisionTimeline.tsx          immutable decisions and outcome reviews
  ValuationEditor.tsx           versioned financial inputs and scenario cases
  SensitivityTable.tsx          computed variations and coverage
  ScenarioComparison.tsx        current versus hypothetical portfolio
  CalculationStatus.tsx         pending, incomplete, failed, cancelled, complete
```

Extend `Book.tsx`, `Position.tsx`, `Theses.tsx`, `Thesis.tsx`, `Today.tsx`, `Insight.tsx`, `Watch.tsx`, and existing report pages. Add nested detail routes as needed in `App.tsx`; keep saved legacy routes valid. Models and decisions must be directly linkable through workspace-qualified URLs.

### State and request behavior

- Key reads by workspace, principal/authority revision, fund, snapshot, knowledge cutoff, resource revision, and filters. The current generic hook keys path/as-of/token; extend it if an investment read can change scope without changing those values.
- Persist selected fund, tab, filters, and detail context in URLs. Clear old data on scope change; do not show a previous fund's positions while loading.
- Keep unsaved editor state local to its resource revision. A concurrent update prompts reload/merge while preserving the draft.
- Use optimistic updates only for reversible preferences. Snapshot acceptance, model runs, approvals, and publication await server confirmation.
- Use bounded polling for durable calculations and stop on terminal states. Abort/ignore stale requests when the user changes resource or fund.
- Render null, zero, stale, partial, estimated, and sample as distinct states. Format percentage points separately from percentages.
- Give every table keyboard navigation, labeled controls, and a readable mobile detail form. Sensitivity tables require a text/table interpretation even if charts are added.

### Example Portfolio layout

```text
Portfolio                       Fund [selected fund]
Snapshot: 15 Nov | Partial disclosure | Priced weight: 59%

[Holdings] [Decisions] [Valuation] [Scenarios] [Performance]

Needs review
Development | Affected assumption | Position exposure | Owner | Due

Holdings
Instrument | Weight | Thesis change | Valuation status | Open review

Selected position
Why we own it → What changed → Evidence → Assumption comparison
[Review model] [Create monitor] [Assign follow-up] [Record decision]
```

Keep workflow traces, raw JSON, configuration hashes, and provider diagnostics in explicit details or the console. A PM-facing action describes the review it enables, not an internal pipeline operation.

## 10 Permissions and lifecycle

Reuse current role enforcement and add narrow investment grants. Do not introduce PM as an implicit superuser role.

| Action | Proposed default |
|---|---|
| Read published investment research | authorized workspace member with capability access |
| Create personal expectation/model/monitor/decision | writable analyst |
| Edit someone else's private artifact | denied, including administrators |
| Accept a portfolio import | operator/admin with portfolio-import grant |
| Publish a thesis revision | configured research publisher; independent review when required |
| Review a submitted decision | explicitly assigned decision reviewer |
| Approve own submitted revision | denied when independent review applies |
| Change mandate/benchmark/provider settings | authorized administrator |
| Execute an automated condition check | narrowed service authority over configured shared inputs |

Apply the same rules through REST, tools, MCP, CLI, exports, worker tasks, search, caches, and notifications. Retention or deletion of a private source cannot leave its content accessible through a calculation output or report. Approved shared material follows the existing explicit publication lifecycle and retains its provenance according to policy.

## 11 Implementation sequence and backlog

The dependency chain is: identity and time contracts → accepted portfolio snapshots and financial observations → expectations and thesis assumptions → relevance and structured monitors → decisions and reports → valuation → portfolio scenarios → prospective evaluation and optional provider integrations.

| Phase | Concrete work packages | Exit condition |
|---|---|---|
| 0 Contracts | Define decimal/unit/time/coverage schemas; explicit fund scoping; review grants; migration plan | Typed contracts and golden numerical fixtures reviewed |
| 1 Portfolio foundation | Staged imports; identity resolution; snapshot acceptance; compatibility graph projection; coverage UI | One complete and one partial snapshot behave correctly through replay |
| 2 Thesis review | Metrics and expectation comparisons; thesis revisions; fund-specific relevance; assignment UI | A finding changes an assumption and creates an accountable review |
| 3 Monitoring and decisions | Typed rules; dry runs; occurrence reviews; private decisions; submission and review | A condition creates one alert and a permitted manager records a reviewed decision |
| 4 Reporting and pilot | Frozen review report; export coverage; usefulness labels; read-only pilot | Team completes its recurring review with all material items resolved or assigned |
| 5 Valuation | Multiple model; frozen inputs; sensitivity; linked assumptions; DCF only after separate formula review | Analyst can reproduce every displayed valuation |
| 6 Portfolio consequences | Fund constraints; hypothetical funding; simple stresses; provider performance adapter | Proposed changes reconcile and incomplete coverage cannot appear complete |
| 7 Evidence of value | Prospective ranking study; missed-event sampling; forecast cohorts; integration expansion | Measured usefulness and limitations documented against a frozen protocol |

Each phase includes backend, frontend, authorization, meaningful fixtures, and deployment checks. Do not complete all backend phases before beginning the corresponding user journey.

### First ten implementation tickets

1. Define `InvestmentContext`, `DecimalValue`, `MetricPeriod`, and `Coverage` request/response schemas and OpenAPI types.
2. Add portfolio import/snapshot models and migrations with composite workspace references.
3. Implement a CSV adapter, staged reconciliation, explicit acceptance, and graph compatibility projection.
4. Add PortfolioContext and import acceptance UI in the existing destinations.
5. Correct unknown/neutral direction classification and require explicit benchmark availability for new contribution results.
6. Implement metric observation normalization and expectation comparison with incompatible-period fixtures.
7. Add thesis revision/assumption models and the assumption table UI.
8. Introduce fund-specific relevance and human review assignment without changing canonical insight verification.
9. Add numerical structured monitors, dry-run preview, unknown-data handling, and idempotent occurrences.
10. Implement private human decisions, consented submission, independent review policy, and frozen report inclusion.

No reliable delivery-date estimate follows from feature counts alone. Size these tickets after confirming source schemas, data entitlements, identity quality, and the required review workflow. Live portfolio-provider adapters and transaction-aware attribution have separate acceptance work and must not be hidden inside a small UI estimate.

## 12 Testing and release acceptance

### Meaningful automated coverage

| Test layer | Required cases |
|---|---|
| Pure arithmetic | Decimal rounding, unit/scale conversion, zero denominators, valuation identities, weighted contributions, signed exposure, FX direction |
| Persistence | Immutable accepted revisions, composite foreign keys, duplicate imports, correction chains, atomic snapshot acceptance |
| Point in time | Late-acquired filings, restatements, backdated edits, future prices, historic fund benchmark, pinned private input revisions |
| Authority | Two workspaces and two users; administrator versus private owner; tools/MCP/CLI/worker parity; revoked membership before delayed execution |
| Monitoring | Unknown data, stale facts, fiscal periods, threshold crossings, hysteresis, corrected sources, dry run without delivery |
| API | Stale revisions, idempotency conflicts, incompatible financial inputs, explicit fund IDs, unauthorized transitions, replay write rejection |
| Frontend | Fund-switch races, preserved drafts, URL state, missing/zero distinction, keyboard use, loading/partial/error states |
| Reporting | Every numeric claim matches frozen results; sample labels survive export; private inputs cannot enter shared artifacts |
| Evaluation | Sample exclusion, frozen cohorts, base-rate comparison, unresolved outcomes and duplicate-story clustering |

Use existing pytest and Vitest infrastructure; no new test platform is required. Add independent numerical fixtures rather than tests that repeat the implementation formula verbatim.

### Complete release acceptance scenario

In an isolated database, import a complete equity portfolio and a partial public disclosure into two funds. Record an analyst expectation and thesis assumption. Ingest a later compatible observation with evidence. Confirm that fund-specific relevance differs, create a structured monitor occurrence, assign a review, record a private decision, submit selected evidence, independently review the decision, and generate a frozen report. Change the live assumption, then replay before and after the observation. Verify that original decision content remains stable, partial coverage remains visible, no private content leaks, and each permitted alert is sent once logically despite transport retries.

R2 adds a valuation sensitivity, a funded hypothetical position change, and a stress calculation. A manager must be able to trace each output to a snapshot, formula, and source value. Missing data must prevent unsupported full-portfolio claims.

### Proposed performance targets

Use representative pilot data to validate provisional targets: common Portfolio/Overview reads below one second at p95; large calculations asynchronous with immediate run acknowledgement; accepted inputs reflected in review projections within two minutes under normal load. These are engineering targets, not measured current performance. Benchmark a defined population of funds, positions, observations, and concurrent users before setting a production SLO.

### Deployment sequence

1. Add tables and nullable metadata without changing existing reads.
2. Backfill legacy references as explicitly legacy/partial with unknown dates or units left unknown.
3. Run new calculations alongside old outputs in isolated or shadow mode, without delivery.
4. Compare graph projections, numerical fixtures, coverage, and visibility.
5. Enable one pilot workspace through explicit configuration, then expand after acceptance.
6. Keep old routes and saved links functioning. On rollback, disable new entry points and workers while preserving accepted revisions; do not drop investment data.

Use the next available Alembic revision at implementation time. The documented chain currently reaches `0035_watch_history`, but other work may advance it. Back up persisted sources and snapshots before any real migration.

## 13 Decisions to settle during implementation

| Decision | Proposed starting choice | What would change it |
|---|---|---|
| Initial mandate | Fundamental listed equities and cash | Confirmed pilot requirement for another instrument type |
| Portfolio inputs | Reviewed snapshot imports | Access to a well-defined portfolio-system API |
| Initial valuation | Versioned earnings-multiple template | Validated need for a specific DCF or sector model |
| Portfolio risk | Transparent user-defined stresses and configured limits | Reliable external risk adapter or sufficiently complete internal data |
| Performance | Labeled snapshot estimates plus provider imports | Explicitly funded accounting/transaction scope |
| Consensus | Optional entitled source | Licensed coverage for the pilot universe |
| Review authority | Explicit per-workspace grants | Existing organizational approval policy |
| Event transport | Current worker plus durable PostgreSQL events/outbox | Measured throughput or isolation requirement |

These choices allow a useful first release while retaining a path to deeper analytics. They must remain visible assumptions in implementation tickets, rather than becoming undisclosed product defaults.

## 14 Repository reference map

- Product language: [AGENTS.md](../AGENTS.md), [UI vocabulary](../ui/src/product.ts), [capability settings](../backend/services/workspaces/settings.py).
- Workspace behavior and privacy: [usage guide](../docs/WORKSPACE_USAGE.md), [implementation status](../docs/WORKSPACE_IMPLEMENTATION_STATUS.md), [scoped sessions](../backend/db/workspace.py).
- Existing portfolio and exposure: [Portfolio API](../backend/api/intel/book.py), [graph queries](../backend/services/kg/queries.py), [graph models](../backend/db/kg_models.py).
- Existing computations and reports: [compute tools](../backend/services/agents_v2/tools/compute.py), [operators](../backend/services/features/operators/__init__.py), [product steps](../backend/services/insights/product_steps.py).
- Existing theses and monitoring: [thesis API](../backend/api/intel/theses.py), [Monitoring UI](../ui/src/pages/intel/Watch.tsx), [workspace monitor](../backend/services/workspaces/monitor.py).
- Existing execution and API registration: [workflow steps](../backend/services/workflow/step.py), [API module registration](../backend/api/__init__.py), [resource hooks](../ui/src/hooks.ts).
- Readiness limits: [sample data](../docs/SAMPLE_DATA.md), [checked-in evaluation results](../docs/eval_numbers.json), [browser audit](../docs/UI_WORKFLOW_AUDIT.md).

The specification defines implementation work. It does not change the application, claim completed migrations, or establish live investment performance.
