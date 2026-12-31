# Fundthesia product, UX, and architecture proposal

Date: 2026-11-17  
Status: Implemented locally; functional acceptance verified. Human usability validation remains open.

## Assessment and scope

Fundthesia has a useful research workflow, but its navigation asks a new user to learn too much before getting value. Simplify how users move through the app while preserving the distinctions that protect research quality, privacy, and history.

Most overlap should be resolved through navigation, shared components, and contextual actions. Only a few areas justify deeper consolidation.

This proposal is based on the UI code and product documentation reviewed during the discussion. It is not a rendered-screen usability study, a complete backend audit, or a statement that the proposed behavior already exists. Validate implementation details against the current checkout before development.

## 1. Product model

Describe the product as:

> Follow important developments, investigate the evidence, and turn findings into shared research.

Organize the experience around five questions:

| User question | Destinations |
|---|---|
| What changed? | Overview |
| What does it mean? | Research, Directory, Trends, Theses |
| How does it affect my holdings? | Portfolio, when enabled |
| What needs follow-up? | Monitoring, Research tasks |
| What have we prepared or shared? | Drafts, Reports, published findings |

The underlying workflow is:

**Discover → investigate → check evidence → prepare → publish → follow up**

Users can enter at any point. They should not need to visit every section to complete useful work. The first session should deliver one useful outcome: understand one relevant development and its evidence.

## 2. What to merge and what to keep separate

| Areas | Decision | Reason |
|---|---|---|
| Research + Research tasks | Integrate closely; preserve separate destinations | A conversation can launch several jobs. Each job needs status, cancellation, results, and execution history. |
| Overview + Trends | Show a compact Trends preview in Overview; keep full Trends separate | Recent developments and patterns over time answer different questions. |
| Overview + Monitoring | Show monitoring items requiring attention in Overview | Overview summarizes attention; Monitoring manages ongoing conditions. |
| Directory + legacy lab/person screens | Converge on one Directory experience with explicitly configured panels | Record types belong inside Directory. Specialized data and stable IDs remain intact. |
| Directory + Portfolio | Share record components and links; keep sections separate | A company record and a dated holding in a fund have different meaning and history. |
| Theses + Monitoring | Connect them; preserve separate models | A thesis is an argument. A monitor evaluates a particular condition relevant to it. |
| Drafts + Reports | Share editor patterns and navigation between related outputs; preserve distinct objects | An unpublished finding and a saved report have different lifecycles. |
| Personal finding monitors + structured monitors | Unify the list and creation entry point; retain different evaluators | Keyword matching and structured condition evaluation produce different kinds of results. |
| Research tasks + console Activity | Share status components; keep audience-specific views | Researchers need outcomes. Operators need diagnostics. |
| Sources & integrations + Knowledge library | Cross-link; keep separate | Connections collect material; the library manages available knowledge. |
| Workspace settings + Research configuration | Remove duplicate editing surfaces where they exist; retain clear ownership | Workspace capabilities and detailed research behavior are different configuration levels. |

Do not combine all research objects into one generic table or turn every section into a tab inside Research. Those changes would hide useful distinctions without removing their complexity.

## 3. Navigation

Keep established section names identical across workspaces. Add consistent sidebar grouping:

| Group | Destinations |
|---|---|
| Start | Overview, Research |
| Explore | Directory, Portfolio, Theses, Trends |
| Follow up | Monitoring, Research tasks |
| Outputs | Drafts, Reports |

Only enabled capabilities appear. Group headings organize navigation; they do not introduce new capability names.

Specific changes:

- Keep **New research chat** as the prominent creation action.
- Keep recent conversations inside the Research area or a collapsible sidebar block.
- Give Research tasks an active count when work is running.
- Give Drafts a relevant review count where permissions allow. Use the actual selected-submission reviewer policy; do not count other members’ private drafts.
- Count owned top-level executions; keep specialist/tool children in Details. Clear recent chats when workspace changes and hide them when Research is disabled.
- Keep administration in the console.
- Preserve direct URLs and browser navigation when destinations are grouped.

The reviewed frontend manually appends Drafts and Research tasks while other destinations come from workspace navigation. Consolidate navigation metadata so ordering, grouping, visibility, and active states are defined consistently. This does not mean adding new capability switches without a product decision.

Keep UI vocabulary in `ui/src/product.ts` aligned with the backend capability catalog in `backend/services/workspaces/settings.py`. Preserve compatibility identifiers such as `labs`, `book`, `radar`, and saved `/intel/labs` links.

## 4. Feature changes

### 4.1 Overview: the daily starting point

Lead with:

1. Important developments.
2. Why they matter to the selected research context.
3. Items requiring a decision or follow-up.
4. A compact preview of relevant trends.

Each finding should show:

- What happened.
- Why it matters.
- Related records.
- Evidence status and date.
- Coverage limitations where relevant.
- One primary next action.

Use **Investigate** as the main action on a finding, with secondary actions such as opening evidence or creating a monitor.

Move lengthy source-update lists and operational information below research content or into explicit details.

An empty Overview must distinguish the following situations and provide an appropriate next action:

| Situation | Appropriate direction |
|---|---|
| No relevant findings | Broaden the period or research context |
| No sources configured | Direct an authorized administrator to source setup |
| Collection has not run | Explain collection status and the permitted next step |
| Filters exclude available findings | Offer to clear or adjust filters |
| Only sample data is available | Label samples and explain how real coverage is established |

### 4.2 Research: continue an investigation

When launched from a finding, record, thesis, or portfolio position, open with an editable context summary:

> Investigating this finding, concerning these records, using evidence available through this date.

Add or standardize:

- Suggested questions based on available workspace data.
- Visible links to jobs launched from the conversation.
- Clear partial results and unresolved questions.
- Actions to save selected material to Drafts.
- Links back to the originating subject.

Keep detailed execution traces behind **Details**.

A chat answer must not silently become a published finding. Saving, verification, review, and publication remain explicit steps. Clearly show that the conversation stays private and identify exactly what would be shared.

### 4.3 Research tasks: show work in human terms

The reviewed screen leads with task IDs, kinds, targets, and run traces. Change the default presentation:

| Show first | Put in details |
|---|---|
| Investigation title | Task ID |
| Requested outcome | Internal kind |
| Current status | Workflow identifiers |
| Result or reason it stopped | Raw output |
| Open result / return to conversation | Execution trace |

Preserve cancellation behavior and execution history. Explain whether cancellation is requested or complete.

Use the same job summary inside Research and Research tasks so users recognize the work wherever they encounter it. Preserve each native execution type, identifier, cancellation handler, and terminal state. Associate answers by their retained turn ID rather than timestamp guesses. Keep user-facing investigation status distinct from low-level execution status.

### 4.4 Directory: consolidate the record experience

Use one record layout containing:

- Summary.
- Recent developments.
- Evidence and sources.
- Relationships.
- Relevant, explicitly configured research panels.
- Actions to investigate or monitor.

Companies, people, labs, funds, and other configured types remain records and filters inside Directory. Do not infer specialized behavior from a section or type name.

Converge generic and specialized screens incrementally. Reuse specialized panels where they carry useful domain behavior. Preserve legacy URLs through compatibility routing and preserve existing record IDs.

For record creation, generate identifiers automatically and place manual editing under advanced options. The reviewed form exposes identifiers early, adding unnecessary work for most users.

### 4.5 Monitoring: one entry point, truthful result types

Bring finding matching, structured conditions, and retained follow-ups into one list with clear types:

| Type | Meaning of a result |
|---|---|
| Finding match | A collected finding matched selected subjects or keywords |
| Structured condition | Specified inputs were evaluated against an explicit condition |
| Follow-up | A retained question, milestone, or accountable follow-up with its own result and history; it is not automatically proof of a condition |

Use one creation entry point that asks what the user wants to watch, then presents the appropriate supported configuration. Do not promise unrestricted natural-language evaluation when matching is based on explicit keywords or subjects.

Always show:

- What is checked and which material is checked.
- Last check and next expected check, when known.
- Active, paused, or blocked state.
- Privacy scope.
- Latest result and supporting evidence.
- Relevant follow-up.

A keyword match must never be displayed as proof that a condition is true. Missing data remains unknown. Keep lifecycle state, evaluation result, and human review status separate.

Keep monitor creation distinct from starting collection, enabling a schedule, publishing a finding, or sending a notification. Make the effect of each action explicit.

### 4.6 Drafts, publication, and Reports

Drafts currently includes unpublished findings plus private investment review material. Give these clear type filters and separate creation choices without forcing distinct domain objects into one storage model.

For finding drafts, make progression visible:

**Prepare → verify → submit for review when required → publish**

For Reports:

- Explain report types in plain language.
- Lead with title, purpose, date, and publication status.
- Move format checks into details unless they block an action.
- Show purpose, privacy, and publication/storage status separately: a privately saved meeting brief is not a published finding.
- Link to findings and evidence used.
- Preserve frozen inputs for immutable meeting records.
- Make revisions create the appropriate new version rather than silently changing historical outputs.

A report can reference several published findings. Publishing a finding should not automatically create a report. Avoid suggesting that all reports pass through the finding-draft lifecycle.

### 4.7 First-use experience

For a configured workspace, guide the user through a short useful sequence:

1. Choose a relevant finding from Overview.
2. Read its meaning and inspect its evidence.
3. Continue in Research with a suggested follow-up question.
4. Save selected useful material or create an appropriate follow-up.

For a workspace still in setup, explain that an administrator must finish configuration. Starting workspace research opens research routes; it must not be presented as automatically starting ingestion or notifications.

## 5. Architecture

### 5.1 Retain the existing backend services

Consolidate incrementally within the existing system. The reviewed evidence does not justify splitting it into new microservices.

The application already has useful boundaries for workspaces, publication, conversations, workflows, evidence, and investment functionality. Improve the interfaces between those areas.

### 5.2 Preserve core object boundaries

| Object | Owns |
|---|---|
| Directory record | Stable subject identity, fields, relationships |
| Conversation | Private exploration and messages |
| Research task | User-facing progress referencing native background tasks, conversation turns, scheduled reviews, workflow lifecycle, and results |
| Finding draft | Selected unpublished claim and publication preparation |
| Published insight | Shared finding, evidence, attribution, revisions |
| Thesis | Argument being evaluated |
| Monitor | Condition or matching definition and its evaluations |
| Report | Composed research output and its input/version contract |
| Portfolio snapshot | Holdings at a particular point in time |
| Evidence record | Source material and provenance |

Connect these objects through stable references. Avoid copying entire objects into each other except where a deliberate historical snapshot is required.

User-facing findings may continue to use existing insight identifiers internally. Presentation changes are not a reason to rename database identities.

### 5.3 Add shared read models where needed

A read model combines existing information for display without becoming a new source of truth.

| Candidate read model | Combines |
|---|---|
| Overview | Findings, relevance, attention items, coverage |
| Record research | Record details, related findings, theses, monitors |
| Investigation progress | Conversation, launched tasks, available outputs |
| Monitoring list | Common summary across evaluator types |

These can reduce frontend coordination across unrelated endpoints while preserving underlying ownership boundaries. Introduce them only where existing APIs do not already serve the need.

Apply workspace and resource permissions before assembling responses. A combined screen must not expose private chats, restricted evidence, or private relationships through aggregates, counts, links, or cached responses.

### 5.4 Standardize contextual actions

Give actions a consistent contract containing only the context required:

- Originating record and type.
- Related record IDs.
- Selected evidence references.
- Applicable historical cutoff.
- Configuration revision where required.

Recheck authorization and current state when executing the action. Editable focus text is untrusted intent. A link or frontend payload is not authority to publish, share evidence, or access private material. Retained context excerpts and answers must inherit current source access, including after withdrawal.

Keep private origin references out of shared payloads unless the existing access model explicitly permits them. Use existing idempotency and revision controls where applicable rather than creating parallel mechanisms.

### 5.5 Consolidate shared frontend components

Prioritize reusable components for:

- Finding summaries.
- Evidence status.
- Coverage notices.
- Privacy scope.
- Research actions.
- Task progress.
- Record references.
- Revision history.

Keep these concepts visibly distinct:

| Concept | Meaning |
|---|---|
| Priority | Deserves attention |
| Evidence status | What supports the claim |
| Confidence | Uncertainty in an assessment or prediction |
| Coverage | What information is available |

A single colored score must not replace these distinctions.

### 5.6 Monitoring consolidation strategy

Start with presentation adapters over existing evaluators:

1. Define a common list summary that identifies monitor type and scope.
2. Map existing monitor systems into that summary.
3. Keep creation and evaluation delegated to the appropriate domain service.
4. Link results to their original evidence and history.
5. Consider a shared definition model only if demonstrated maintenance duplication justifies migration.

Do not flatten keyword matches, structured evaluations, lifecycle events, and human reviews into one ambiguous status field.

## 6. Boundaries to preserve

The reviewed publication model explicitly separates private draft provenance from shared insights. Preserve that design.

Also preserve:

- Private conversations versus workspace publications.
- Publication verification versus independent review.
- Monitoring evaluation versus notification delivery.
- Research task status versus workflow execution details.
- Current records versus point-in-time snapshots.
- Workspace configuration versus personal preferences.
- Configured technical panels versus generic workspace defaults.

Do not broaden administrator access to private research as a side effect of combining screens. Historical outputs retain their saved content and applicable execution configuration.

## 7. Delivery plan

| Phase | Deliverables | Completion evidence |
|---|---|---|
| 1. Clarity | Sidebar grouping, descriptions, human task titles, improved empty states, clearer sharing labels | New users can identify where to start and explain each major section |
| 2. Continuity | Contextual investigation actions, linked tasks and results, related-record navigation | Users move from a finding to research and an output without manually rebuilding context |
| 3. Consolidation | Shared record layout, monitoring list adapters, common status/evidence components | Less duplicated UI with equivalent permissions and behavior |
| 4. Backend refinement | Read models and any justified schema changes | Simpler clients, stable historical behavior, no access regressions |

Ship reviewable increments. A broad database migration must not be a prerequisite for improving onboarding and navigation.

### Verification and migration requirements

For each affected increment, verify:

- Relevant saved URLs, query parameters, and browser navigation.
- Stable capability and record identifiers.
- Workspace isolation and private-resource access.
- Historical views and saved snapshot behavior.
- Publication verification, review, and evidence-sharing rules.
- Cancellation requests, terminal task states, and output links.
- Monitor result semantics and notification behavior.
- Accurate sample-data and incomplete-coverage labels.

Use additive migrations and compatibility routing where necessary. Preserve existing identities. Establish rollback steps before any schema migration and verify backfills before switching reads. UI-only changes should not alter publication, ingestion, or notification behavior.

## 8. Success measures

Measure:

- Time to understand the first relevant finding.
- Whether users inspect its evidence.
- Completion of finding → investigation → saved output.
- Ability to predict where an action will lead.
- Understanding of who can see a draft or publication.
- Ability to distinguish a monitoring match from a confirmed condition.

Establish a baseline before setting numeric targets. The implemented private baseline derives contextual investigations, saved finding drafts, and selected publications from native records. Time to understanding, evidence inspection, action predictability, privacy understanding, and monitor-semantics understanding require observed usability sessions; leave those measures and numeric targets unknown until observed. Combine behavioral measurements with short usability sessions; section visits alone do not demonstrate research value.

## 9. Recommended first implementation

Start with navigation grouping, a clearer Overview, and a connected finding-to-Research-to-task journey.

These changes address first-time confusion, improve the core workflow, and provide a foundation for deeper consolidation without requiring immediate database changes.

## 10. Source references

The proposal draws on these repository sources reviewed during the discussion:

- [Product instructions](../AGENTS.md)
- [Workspace usage](WORKSPACE_USAGE.md)
- [Product vocabulary](../ui/src/product.ts)
- [Shell and navigation](../ui/src/layout/Shell.tsx)
- [Navigation helpers](../ui/src/navigation.ts)
- [Application routes](../ui/src/App.tsx)
- [Console sections](../ui/src/layout/ConsoleSections.tsx)
- [Overview](../ui/src/pages/intel/Today.tsx)
- [Research](../ui/src/components/chat/ChatScreen.tsx)
- [Research tasks](../ui/src/pages/system/Tasks.tsx)
- [Directory](../ui/src/pages/intel/Entities.tsx)
- [Monitoring](../ui/src/pages/intel/Watch.tsx)
- [Trends](../ui/src/pages/intel/Radar.tsx)
- [Drafts](../ui/src/pages/intel/Drafts.tsx)
- [Reports](../ui/src/pages/intel/Reports.tsx)
- [Workspace capability catalog](../backend/services/workspaces/settings.py)
- [Configured Directory panels](../backend/services/workspaces/directory.py)
- [Publication models](../backend/db/publication_models.py)
- [Conversation models](../backend/db/chat_models.py)
- [Structured monitoring models](../backend/db/investment_monitor_models.py)


## 11. Accepted implementation clarifications — 2026-11-18

1. **Monitoring includes follow-ups.** Finding matches and structured conditions retain their evaluators. Questions, milestones and shared follow-ups remain identifiable follow-up objects; they are not falsely presented as evaluated conditions.
2. **Research progress preserves execution identity.** Background tasks, conversation turns, scheduled runs and workflows keep their native identifiers, cancellation handlers and terminal states. Shared summaries connect related work without counting each specialist/tool call as a separate user investigation.
3. **Context is resolved on the server.** Contextual actions carry stable subject/evidence references and a cutoff. The backend rechecks workspace, resource, source and historical access on creation and execution. Editable descriptions are untrusted user intent, never authorization. Private origin references stay out of shared publication payloads.
4. **Counts and expected checks are permission-aware.** Navigation badges use the same private-resource/reviewer boundaries as their destinations. A configured cadence alone does not establish a next actual check; unavailable scheduler timing is shown as unknown.

Reuse the existing supervisor, structured specialists, owned conversations, SSE, Ather forms/composer, native queue, schedule executor, publication services and evidence controls. Preserve fixed section names, capability IDs, saved URLs, filters and replay behavior. No unit tests or optimization work are requested; verification uses relevant builds, actual local API flows and rendered browser journeys. No automatic ingestion, schedule activation, publication or notification delivery is implied by these UI changes.

### Implementation ledger

- [x] Central navigation metadata, grouping and permission-aware badges.
- [x] Overview attention/trends, context-aware actions and truthful empty/setup/sample states.
- [x] Backend-resolved finding/record/thesis/portfolio research context and editable summary.
- [x] Shared progress summaries, conversation/result links and truthful cancellation across execution types.
- [x] Directory layout/actions and generated identifiers under Advanced.
- [x] Monitoring summary adapters and a unified creation entry with truthful evaluator/follow-up types.
- [x] Draft type filters, explicit creation choices and preparation/review/publication progression.
- [x] Report purpose/privacy/status hierarchy, evidence/version links and nonblocking format details.
- [x] First-use guidance and local baseline measurement without invented numeric targets.
- [x] Actual permission/history/URL/cancellation/publication checks, production frontend build and browser acceptance.

No broad schema migration is planned. Add read models only where current endpoints cannot support the connected experience. The ledger is completed only after the corresponding behavior is implemented and verified.


## 12. Local implementation and acceptance — 2026-11-18

The existing UI and backend now implement the clarified proposal. No broad migration, microservice split, new workflow engine, unit tests, or optimization project was introduced. Existing supervisor, structured specialists, Ather composer/forms, owned chat, SSE, original domain endpoints, publication controls, native queue, and scheduler remain in use.

| Area | Implemented behavior | Evidence |
|---|---|---|
| Navigation | Shared product metadata; Start, Explore, Follow up, Outputs; owned active execution and permitted reviewer badges; workspace-scoped recent chats | Main and rehearsal browser navigation; native count/cancellation acceptance |
| Overview | Clear setup/filter/collection/sample states, evidence status and related-record actions, attention rail, first-use guidance, scoped Trends preview | Actual filtered API reads and main browser rendering |
| Contextual Research | Server-resolved finding/record/thesis/position references, editable focus, exact fund/snapshot links, private source-aware context and bounded evidence handoff | Actual finding → supervisor answer → selected private draft journey; source withdrawal/restoration checks |
| Research tasks | Shared human summaries for background tasks, conversation turns and scheduled reviews; outcome/result links; native IDs and traces in Details; original cancellation handlers | Actual queued fixture cancellation, terminal cancellation, exact-turn result projection and browser task view |
| Directory | Existing generic/configured layout, source references and relationships; one native creation path with generated identifier under Advanced; lifecycle management in Details | Browser created `organization:14df74fe` using the configured Organization type; unconfigured instrument panels remained unavailable |
| Monitoring | Common summary and creation chooser for finding matches, structured conditions and follow-ups; independent lifecycle/result/privacy; unknown next checks; original evaluators and histories | Three actual private synthetic definitions; structured unknown result; browser filtering/chooser |
| Drafts and Reports | Draft type filters and distinct creation choices; Prepare/Verify/Review/Publish labels; private save separate from sharing; report purpose/privacy/status and nonblocking checks in Details | Browser private draft save, finding filter and immutable report list; no publication performed |
| Console/configuration | Permission-aware source/library cross-links; clear separation of workspace settings and detailed Research configuration; original ownership unchanged | Source review and compiled permission-bound controls |
| Compatibility | Stable record/capability identities, legacy URLs and query filters, historical cutoff protection, original frozen reports and workspace configuration | Browser `/intel/labs?kind=lab` → Directory; settled Back/Forward preserved the filter; main revision 7 and original report hashes unchanged |

Read models extend existing endpoints and stores: `/intel/navigation-summary`, `/intel/investigation-progress`, `/intel/monitoring-summary`, `/intel/journey-baseline`, existing feed/record research, and context-aware Trends. Context is retained in owned conversation messages rather than a parallel object store. Scheduled/background execution, source eligibility, and independent publication/review policies remain native. Trend filters apply before counts/calculations; ordinary periodic trend generation keeps its existing default calculation.

The first broad finding explanation reached the existing supervisor round limit. The bounded context handoff was corrected without changing that limit; a fresh one-task-prompt run then read the selected evidence, answered with citations, identified the absent prior assumption, and saved a private selected-evidence draft through the browser. Broad unattended reliability is not established by that bounded check. Context/answer retention and exact-turn summary issues found during verification were fixed and rechecked against actual data.

Acceptance records: `docs/PRODUCT_UX_IMPLEMENTATION_ACCEPTANCE.json`, `docs/PRODUCT_UX_TASK_ACCEPTANCE.json`, `docs/PRODUCT_UX_TRENDS_MAIN_ACCEPTANCE.json`, and `docs/PRODUCT_UX_TRENDS_SYNTHETIC_ACCEPTANCE.json`. Production frontend build and relevant Ruff checks pass. Browser proof images are recorded in the acceptance manifest. Main preview: http://127.0.0.1:5186/w/frontier/intel. Verified synthetic investigation: http://127.0.0.1:5188/w/ws_5d91ed4f0be14650/intel/ask/chat_1f6f265be8464786b5b4b64e01c8ddf9.

The main preview stays cache-only. Live acceptance used only approved synthetic data with the selected DeepSeek model; conservative global provider liability is €3.44 against the €10 cap. No collection, periodic scheduling, shared publication, or external notification delivery was activated by these changes. Fixtures added for this acceptance remain only in the isolated rehearsal; pre-existing main sample records were preserved. Human usability sessions and the original portfolio-manager usefulness/release gates are separate and remain open; local functional evidence does not establish user comprehension, production reliability, or production deployment. Responsive/mobile viewport behavior was not independently resized or studied in this pass; existing responsive controls/styles were retained.


### Rendered chat layout acceptance

Visual review found that expanded context and portfolio setup could collapse the message viewport. Existing conversations keep context editing in a compact disclosure, move investigation progress into the message scroll region, and retain the original Ather multiline composer/attachments/stop behavior without duplicate outer chrome. The subsequent chat simplification below removes the portfolio-tools disclosure entirely. The selected subject and private scope stay visible; editing remains available by expanding context. At the existing 1280×720 desktop viewport, the response region measured approximately 296 pixels and the complete cited answer plus Save to Drafts could be read through normal scrolling. No mobile resize or performance target is inferred from this layout check.


### Chat suggestions and internal portfolio guidance — 2026-11-18

The persistent Portfolio tools panel is removed. Chat does not expose a fund picker, paged operation catalogue, exact input contracts or JSON editor. Portfolio review, assumption challenges and missing valuation/scenario inputs are ordinary starter suggestions, also offered after the first answer. When there is one permitted fund, the review suggestion uses its human name. Existing conversation fund context remains readable without a setup form.

The existing supervisor receives versioned portfolio guidance: briefly introduce Fundthesia, avoid an unrequested specialist identity, resolve named funds internally, and use the existing Ather dynamic form only for missing business choices. A bounded, workspace-scoped `portfolio.funds.get` operation returns fund IDs and names without member or assignee metadata. The supervisor discovers schemas and builds exact tool arguments internally. Structured specialist work, deterministic financial calculations, source controls, permissions, and action-bound approvals remain in the existing runtime. No additional skill runner or workflow engine is introduced.

Local verification used the approved public BIT workspace. A fresh live greeting said “Hi — I'm the Fundthesia research assistant. What would you like to look into?” A subsequent request to name the available fund invoked fund discovery and answered BIT Global Technology Leaders R-I (EUR) with a tool evidence citation, without asking for an ID. The browser shows suggestions and the original composer; the operation panel is absent. Existing conversation messages were preserved. Production frontend build and relevant Ruff checks pass; no unit tests were written or run. Narrow acceptance is recorded in `docs/CHAT_PORTFOLIO_SUGGESTIONS_ACCEPTANCE.json`.


### Sidebar chat controls — 2026-11-18

Removed duplicate Manage my chats and New research chat buttons from the conversation header. The existing sidebar retains the single new-chat entry. A compact three-dot control beside Recent chats opens the existing owned-chat management functions in a focus-managed drawer with Current/Archived, rename, archive confirmation and restore. The drawer uses the original APIs and permissions, closes when opening a conversation, and remounts on workspace change. Local browser verification confirmed the drawer lists owned chats and the sidebar new-chat action opens the clean starter screen. Production frontend build passes; no unit tests or provider calls were needed for this presentation change. Screenshot: `/private/tmp/fundthesia-chat-sidebar-controls.png`.


### Actual-data pilot follow-through — 2026-11-18

A bounded SEC ingestion-to-chat run and its useful observations, provider receipts and quality failures are documented in `docs/ACTUAL_DATA_PILOT_RESULTS.md` and `docs/ACTUAL_DATA_PILOT_ACCEPTANCE.json`. The pilot retained three actual primary filings and source lineage; one structured specialist completed qualified findings while the skeptical specialist remained incomplete. This evidence does not close production, performance or human usefulness gates.


## IREN research-path validation — 18 November 2026

The scope includes source acquisition, ingestion, filtering, reading-priority re-scoring, tools, prompts, planning, specialist modes, hooks and final deliverable quality. It is not limited to bug fixes. Reuse the existing supervisor and subagents through chat; separate investigation from bounded evidence-only verification. Typed scenario tables preserve units and formulas. Source-lineage completion is separate from semantic acceptance of the final answer.

The actual public-data pilot found a financing-scope research lead but did not pass unattended end-to-end acceptance. See the [implementation and architecture report](IREN_AGENT_HARNESS_IMPLEMENTATION_REPORT.md), [independently corrected PM brief](briefs/IREN_BIT_CAPITAL_RESEARCH_BRIEF.md) and [measured acceptance ledger](IREN_AGENT_HARNESS_ACCEPTANCE.json). Final global conservative liability is €9.58 against the unchanged €10 total cap. Further live agent acceptance of the new scenario tool was not run.
