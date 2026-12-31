# Fundthesia: system design

29 November 2026

## 01 / Executive summary

Public AI research, interpreted for investment analysts and the AI team.

Fundthesia tracks what frontier AI labs and their researchers publish. For investment analysts, it connects developments to public companies and disclosed fund holdings. For the AI team, it identifies models and techniques worth testing. Both audiences use the same sources and extracted findings, with different rankings and reports.

### How it works

The pipeline collects and saves sources, groups related publications, extracts claims, checks their support and ranks them for each audience. An investigation agent can read further saved sources when a question needs several steps. Reports include the finding, its implications, a proposed action and what would change the conclusion.

### Deployment

A React interface talks to one FastAPI application; a separate worker runs scheduled collection and research, using PostgreSQL for application data and queued jobs, a blob store for captured files, and one gateway for model calls and budgets.

### Current implementation

| Working in the demo | Limitations |
| --- | --- |
| Shared research pipeline, cited findings, both audience reports and a browsable Directory. | Source and contributor coverage are partial. Processing is unresolved for 670 source versions. |
| 26 historical audience reports, four substantive examples and dated fund comparisons. | The reports were produced retrospectively. Fund analysis uses partial, dated public disclosures. |
| Scheduler and recovery checks, in-app alert delivery, and an AI-reviewed evaluation sample. | The alert test used simulated model responses. Human review, contributor-score validation and extended operation remain to be tested. |

### Main trade-off

Separate extraction, review and publication steps make failures easier to inspect and retry. They also create more state and validation code to maintain. The deployment stays small: one API, one worker and PostgreSQL.

## 02 / System architecture

![Full Fundthesia platform architecture](diagrams/fundthesia-platform-architecture.svg)

The API serves the UI; the worker runs collection and research jobs. Both use PostgreSQL, saved source files and the model gateway. The boxes show modules within this application. Dashed boxes are optional services.

## 03 / Research pipeline

![Research flow with review, repair and delivery](diagrams/fundthesia-research-flow.svg)

Intake removes background material before extraction. Claims that fail review are repaired or left pending. An investigation can add a synthesis, which must pass the same review. Supported findings feed audience rankings, fund assessments, reports and alerts. A finding can also be retained without sending a notification.

## 04 / Design decisions

Models interpret the sources. Code checks references, permissions, dates and spending limits.

| Decision | Alternative not taken | Consequence |
| --- | --- | --- |
| Fixed pipeline with optional investigation | One autonomous agent controlling collection through publication | Failed steps can be retried independently. More intermediate state and validation code must be maintained. |
| Models group events, assess support and rank findings | Keyword rules or similarity scores deciding relevance | Handles differences in meaning, but adds cost and model errors. Retrieval can still miss related sources. |
| Saved source versions and separate publication, capture and decision times | Mutable latest documents or publication date alone | Makes historical inputs auditable. A source captured later cannot prove the system knew it at the time. |
| Separate report fields for facts, interpretation and proposed tests | Free prose checked only for citation existence | Facts need source support. Proposed experiments are reviewed as suggestions, rather than mistaken for source claims. |
| Save fund assessments against their exact inputs | Generate fresh implications on every page read | Opening a page makes no model calls. Changes to holdings, sources or model configuration require a new assessment. |
| Keep disclosed holdings at their reported weights | Normalize top-ten weights to 100% or infer absent positions | Undisclosed positions remain unknown. Whole-fund risk and returns cannot be calculated. |
| PostgreSQL for data and queued jobs | Require the full optional service stack | Fewer services to operate and restore. Throughput at larger volumes still needs testing. |


<!-- page break -->

## 05 / Models and investigation

Model selection followed cost and observed failures; it has not been benchmarked systematically.

| Task | Choice | Why / limitation |
| --- | --- | --- |
| Intake, attribution, event membership, extraction, support, ranking, fund review | DeepSeek v4.1 Flash (1017) | Low-cost structured calls for the high-volume stages. Writers and reviewers use the same model family, so errors may be correlated. |
| Reader-facing report writing + review | anthropic/claude-sonnet-5.5 | Selected after cheaper report attempts misattributed claims and failed to correct them reliably. |
| Candidate retrieval | BGE-small-en-v1.5; hash-based fallback in the offline demo | Finds candidate sources; the model decides whether they describe the same event. The hash fallback keeps offline retrieval available but loses semantic matching. |
| Coding and offline AI evaluation | Codex assistants | Used for implementation and the initial evaluation. The evaluation model snapshot was unavailable, limiting reproducibility. |

### When investigation uses an agent

```mermaid
flowchart LR
  N0["Search / read: eligible captured evidence"] --> N1
  N1["Capture quote: exact source text"] --> N2
  N2["Finish: synthesis / no finding"]
```

The agent chooses its next source after reading the previous one. It can search saved material and capture quotes, but cannot browse the network. Default limits are 6 rounds, 60 sources and $0.05. Its conclusions pass through the same checks as other findings.

### Failure handling

Provider errors, invalid responses and failed source checks leave work pending. Claims and reports allow one repair attempt, followed by the same checks. In the offline demo, an exact cached response is reused when available; otherwise the request remains pending.

Prompts distinguish facts from implications and allow a no-finding result. Repair instructions preserve qualifications such as planned versus completed releases and the scope of a benchmark.


<!-- page break -->

## 06 / Research examples

Four examples of how a source becomes a research question or a proposed experiment.

| Finding | Suggested action | Qualification |
| --- | --- | --- |
| IREN: $20.3bn backlog; one five-year contract has 90% GPU-capex prepayment. | Check how much financing is still needed and when capacity must be delivered. GTL has disclosed IREN exposure; Global Multi Asset has no supported exposure in the available disclosures. | Prepayment applies to one contract. GTL lists IREN at 8.7%; the import assumes a total-NAV denominator that the PDF does not explicitly confirm. Other holdings may be undisclosed. |
| Mistral ML4: October article describes 1T total / 52bn active parameters and promises weights by month-end. | Check whether the weights and licence are available, then compare quality and cost on a fixed set of internal tasks. | A release promise is not proof of delivery. Vendor benchmarks do not establish production suitability. |
| Fortran migration: reported first sprint converts 40k of 300k lines with human-supervised coder/tester/reviewer agents. | Pilot one self-contained module with behavioral parity checks and measured human review effort. | Mistral reports this result from one engagement. Repeatability and the amount of human review still need testing. |
| Sakana symposium: planned Sawara Small pre-training and conditional spring 2027 release. | Watch for released weights and technical results before planning a trial. Track Robert Tjarko Lange separately for his own contributions. | The release is conditional. The Sawara announcement is attributed to Takuya Akiba; Lange is tracked separately as a symposium contributor. |


<!-- page break -->

## 07 / Evaluation

The initial evaluation used AI reviewers. Human review is still pending.

```mermaid
flowchart LR
  N0["Freeze: code + config + sources"] --> N1
  N1["Blind review: opaque IDs; AI proxy"] --> N2
  N2["Score: locked labels + checks"]
```

| Question | Observed result | What this changes |
| --- | --- | --- |
| Extraction: 30 random accepted findings | 27/30 fully supported; 3 partly. Dates/numbers: 30/30. Attribution: 29 yes, 1 unclear. | Review the wording of claims as well as their citations, especially scope, attribution and timing. |
| Ranking: top 10 vs random eligible 10 | Investment useful: 9/10 vs 0/10. AI team: 10/10 vs 10/10. Useful = rubric ≥2/3. | The investment ranking separated the samples. The AI-team ranking did not at this threshold. |
| Missed useful inputs | Excluded: 3 useful /20, 5 unclear. Unresolved: 5 useful /10, 4 unclear. | Some useful material is being lost. Examine exclusions and processing failures separately; these samples do not measure overall recall. |
| Novelty | 28/30 unclear; only 2 resolved positives | Reviewers need earlier event history to judge whether a finding is new. |
| Report value: 6 paired AI reviews | Brief preferred 6/6; fully supported 4/6 vs evidence digest 6/6 | Keep source qualifications when turning a digest into an actionable brief. |

### Ground truth and hallucination controls

The evaluation contains 94 items, 128 sources and 374 quotes. Three AI reviewers each rated a different subset against the same fixed rubric, giving one judgment per item. This checks neither human agreement nor agreement between reviewers. The next evaluation needs two human raters and a review of their disagreements.

Code checks the source, exact quotation and whether it was eligible at the decision time. A model checks whether the claim follows from it. Failures included dropping a benchmark qualification, presenting a planned rollout as completed, and confusing CLI and Action timeout flags.

### Repair experiment

In a ten-item offline comparison, AI reviewers rated 8/10 claims supported with the old repair prompt and 10/10 with the revised prompt. The revised answer was always shown first, which may have biased the result. Repeat with randomized order and an untouched sample before drawing a conclusion.


<!-- page break -->

## 08 / Cost and spending controls

Recorded model spend was $23.70. Including an estimated $25 for the X (Twitter) API brings the subtotal to about $48.70. The X charge still needs receipt confirmation; coding-tool charges are excluded.

| Service / workflow | Cost | What the number covers |
| --- | --- | --- |
| X (Twitter) API | $25 estimated | Source access; amount pending receipt confirmation. |
| 28 Nov 10:47 → 29 Nov 04:51 UTC | $23.6973 | 16,206 calls; 306 app-cache hits. 85.854M input + 9.542M output tokens on non-cache calls. |
| Weekly sampling: 39 items | $0.11279 | $0.00289 per sampled item in this 39-item run. |
| Investigation ending no finding | $0.00265 | One investigation. Including an earlier attempt, the test series cost $0.01620. |
| Actionable-report development series | $0.85447 | Earlier development and rejected attempts; not the cost of one accepted report. |
| Final two-fund refresh attempts | $0.00977 | Two fund-assessment refreshes, including retries. |

The workflow examples above are included in the model-spend total; they are not additional charges.

### Token planning assumptions per workflow

| Workflow | Approximate input / output | Basis; not measured per-run usage |
| --- | --- | --- |
| Six-call structured research path | 32k / 3.6k | 6 × corpus-wide non-cache mean: 5.4k input + 600 output per call. Different stages vary. |
| Report writer + reviewer | 20k / up to 6.5k | Assume 12k writer + 8k reviewer input; configured output caps 4k + 2.5k. Repairs add calls. |
| Fund writer + reviewer | 10.8k / 1.2k | 2 × observed all-model mean; planning proxy only. |

Per-workflow token totals were not recorded reliably. These estimates use average call sizes and configured output limits; actual usage varies with source length and repairs.

```mermaid
flowchart LR
  N0["Reserve: before dispatch"] --> N1
  N1["Record: actual usage / errors"] --> N2
  N2["Settle: or keep uncertain"]
```

Batching intake and caching identical requests reduce repeated calls. More expensive models are used for reports, after extraction and ranking. Filtering more aggressively could lower cost, but the missed-input evaluation shows why that needs a quality check first.


<!-- page break -->

## 09 / Implementation and verification

An isolated database kept collection and verification separate from the demo.

Three coding-agent tasks shared a checkout. A coordinator checked their interfaces and built the combined application from a clean checkout. API reads, browser checks and source comparisons then exercised the report and portfolio workflows.

| Agents / checks | What they established | What they did not establish |
| --- | --- | --- |
| Focused existing checks, compile and UI build | Compatible code paths and buildable UI | Research quality or production reliability |
| Bounded real calls, API reads, source comparisons and browser inspection | Working reports and fund assessments with inspectable sources | Complete coverage or unattended stability |
| Saved-result audit | Saved reports and fund assessments still match their reviewed inputs | That every accepted claim is true |
| Offline evaluation audit and reproduction | 123 arithmetic, schema, baseline and holdout checks; reproducible result files | Correctness of AI judgments or independent human agreement |

### Failures that changed the implementation

| Failure | Change |
| --- | --- |
| A role override selected the wrong report model | Separate writer and reviewer profiles, and record the model actually used. |
| Exact extracts lost table units and footnotes | Retain headers and qualifications. Exact matching alone cannot detect missing context. |
| Review approved a claim attributed to the wrong team | Require source text supporting the attribution; retain the rejected version and correction. |
| Historical processing repeatedly retried the same failed inputs | Track completion per source version and move unresolved failures to a separate retry list. |
| A provider spending limit rejected calls with reserved budgets | Record reservations before dispatch, stop on account-limit errors, and release funds only when rejection is confirmed. |


<!-- page break -->

## 10 / Remaining work

Reports and fund assessments work; incomplete source processing and unvalidated rankings limit their usefulness.

| Implemented | Still incomplete |
| --- | --- |
| Processing attempted for 6,524 source versions; 5,854 reached a final processing state. | 670 remain unresolved. The completed total includes 2,042 intake decisions and 3,812 downstream completions, not just accepted findings. |
| Audience reports, dated fund comparisons, person-linked research and recurring scheduler checks. | Full channel coverage, general transcription and extended unattended operation. |
| Alert path: publication proof, send ledger and duplicate-send prevention. | Delivery was tested with simulated model responses. The real IREN example was routed for investigation rather than an alert. |
| Restorable demo with sources, published findings and rejected versions. | The demo uses cached responses and has collection disabled. |

The evaluation does not yet measure investment returns or the accuracy of advance forecasts.

### Next steps

1. Have an investment analyst and an AI engineer review the saved evaluation sample. Check claim support, useful actions and missed findings. Add earlier event history for novelty judgments and validate contributor rankings separately.

2. Diagnose the 670 unresolved source versions, recover missing text where possible, and retry failures. Run collection unattended and measure failed jobs, recovery time and delay from publication to a usable finding.

3. Compare a weekly briefing with the raw-source workflow: time to identify useful developments, unsupported claims, and actions the reader would take. This tests whether the product saves research effort.

### Planned simplification

The next refactor would organize the 19-step preset into five modules: collection, event grouping, extraction, review and delivery. Individual steps would keep their retry points. Shared source checks would replace duplicated validation, while claim, report and fund-review policies would remain separate.
