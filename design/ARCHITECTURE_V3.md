# Architecture v3: ather v2 harness + Frontier pack, one diagram (2026-11-14)

**Review update (2026-11-15):** [REVIEW_V5.md](REVIEW_V5.md) records the gaps and changes. The [v5 execution contracts](ARCHITECTURE_V3.md#v5-execution-contracts-2026-11-15) govern recovery, time, budget, publication, config, evidence and evaluation where older text conflicts. Full v3 scope is preserved. Status claims below refer to upstream history unless verified in the target repo.

This merges two diagrams into one:
- the **Frontier Lab Intelligence system view** ([ARCHITECTURE.md](ARCHITECTURE.md) §2)
- the **ather v2 harness "at a glance"** view ([HARNESS_ARCHITECTURE.md](HARNESS_ARCHITECTURE.md) §2)

The seven harness planes are the frame. The Frontier pipeline (register → ingest → dedupe/cluster → triage → extract → verify → score → route → alert/digest) runs through them as the first domain pack.

```mermaid
flowchart TB
  subgraph DP["1. Data plane"]
    SCH["Scheduler v2<br/>cron on Procrastinate"] --> CON
    REG[("register<br/>labs, people, identities,<br/>exposure map")] -->|"sources, handles"| SCH
    CON["Connectors, about 20 types<br/>cursors, DLQ<br/>RSS, Crawl4AI, arXiv, GitHub ETag,<br/>HF Hub, X since_id, SEC EDGAR,<br/>jobs, pricing, changelogs, GDELT,<br/>S2 / OpenAlex enrichment"] --> RAW[("raw_items<br/>payload, hash, fetched_at")]
    RAW --> NORM["normalise<br/>standard models per family<br/>published_at, available_at"]
    NORM --> ER["entity resolution"]
    ER --> KG[("Fund knowledge graph<br/>funds, positions, issuers,<br/>labs, people, themes, theses")]
    REG --> KG
    NORM --> FS[("Point-in-time features<br/>prices, fundamentals, lab KPIs")]
    NORM --> EV[("Evidence store<br/>ev-ids, provenance, lineage")]
  end

  subgraph WF["2. Workflow engine"]
    CLK["Clock: as_of"] -.-> STEPS["Typed steps<br/>deterministic, llm, agent"]
    STEPS --> PRE["YAML presets<br/>compiled to LangGraph"]
    subgraph FP["Frontier pack pipeline"]
      DD["dedupe + cluster<br/>hash, URL, embeddings"] --> TR["triage<br/>cheap LLM, batch"]
      TR -->|relevant| EX["extract<br/>Insight + quotes<br/>isolated reader"]
      SC["score<br/>decision tables"] --> RT["route<br/>exposure map to audiences"]
    end
    PRE --> DD
  end

  subgraph GW["3. LLM gateway"]
    G1["roles and tiers<br/>provider routing"] --> G2["response cache"]
    G2 --> G3["budget ledger<br/>skip_llm degrade"]
    G3 --> G4["schema validation<br/>truncation, abstain"]
    G4 --> G5[("llm_calls and traces")]
  end

  subgraph AR["4. Agent runtime"]
    SPEC["AgentSpec registry<br/>trust tier, tools, budget"] --> MW["Middleware stack<br/>budget, loop guard, offload,<br/>evidence ids, grader, HITL"]
    SK["Skills and prompt registry"] --> MW
    MW --> TP["Tool plane<br/>operators, MCP: GitHub, HF, X,<br/>Playwright, browser-service"]
  end

  subgraph VG["5. Verification and governance"]
    BB["Bull vs bear review<br/>high-stakes calls only<br/>bull, bear, cross-family judge"] --> V1
    V1["citation, quote, number,<br/>entity, date checks"] --> V2["cross-family verifier<br/>on flags only"]
    V2 --> V3["publish gate"]
    V3 --> LED[("hash-chained ledger")]
  end

  subgraph IP["6. Insight products"]
    INS[("insights, scores, evidence,<br/>why_flagged, forecast,<br/>falsifier, thesis impact")] --> ALR["alert rules"]
    INS --> DIG["digest agents<br/>PM morning note, AI team"]
    INS --> MEMO["deep-dive memos"]
    INS --> BOOK["book and thesis reviews"]
    INS --> TRD["trend radar +<br/>lab KPI tracker"]
    INS --> CHAT["analyst chat"]
    INS --> UI["web UI<br/>Today, why-flagged, lab page,<br/>register, reports, filtered, ops"]
    ALR --> FU[("follow-ups<br/>confirm, refute, expire")]
    ALR --> DEL["Delivery<br/>Inbox, email, Slack,<br/>REST, webhook, MCP out, Parquet"]
    DIG --> DEL
    MEMO --> DEL
    BOOK --> DEL
  end

  subgraph LE["7. Learning and eval lab"]
    DL[("decision log<br/>settled vs outcomes")] --> SCR["scorecards"]
    SCR --> REW["reweight with floor and cap"]
    RPL["as-of replay and gold sets"] --> GATE["promotion gates in CI"]
    TRI[("trial ledger")] --> GATE
  end

  SUP[("suppression_log<br/>dropped + reason")]

  RAW --> DD
  KG --> STEPS
  FS --> STEPS
  EV --> STEPS
  PRE --> G1
  PRE --> SPEC
  MW --> G1
  TR --> G1
  EX --> G1
  TP --> FS
  TP --> EV
  EX --> V1
  PRE -->|"high-stakes"| BB
  V3 --> SC
  RT --> INS
  LED --> INS
  TRD --> RT
  CHAT --> SPEC
  BB -.->|"cruxes to watch conditions"| INS
  BB -.->|"bull, bear, judge p"| DL
  TR -.-> SUP
  V3 -.-> SUP
  ALR -.-> SUP
  SUP --> UI
  ALR --> DL
  FU --> DL
  FB["feedback: thumbs, mute,<br/>reason, acted-on"] --> DL
  REW -.-> PRE
  REW -.-> SC
  GATE -.-> SK
  OPS["Ops: freshness, lag, DLQ,<br/>errors, LLM traces, budget"] -.->|"self-alerts"| DEL
```

**How the Frontier flow maps onto the planes:**

| Frontier step | Plane |
|---|---|
| register, scheduler, connectors, raw_items | 1. Data plane |
| dedupe/cluster, triage, extract, score, route | 2. Workflow engine (Frontier preset); LLM steps go through 3. LLM gateway |
| verify (quote, entity, date; judge on flags only) | 5. Verification and governance |
| alerts, digests, trend radar + lab KPIs, follow-ups, UI, chat, MCP/REST out | 6. Insight products |
| feedback, settled follow-ups | 7. Learning and eval lab |
| suppression_log | shared: written by triage, verify and alert rules; shown in the UI |

**v4 improvements (2026-11-14). They add to v3; nothing in v3 is removed (decided 2026-11-14).**

| Area | v3 | v4 |
|---|---|---|
| Batch pipeline | YAML presets compiled to LangGraph | Unchanged, **plus a unit ledger**: each step records per-item status, version and cost in `item_stages`. Gives exact resume, re-run after a prompt or rules change, and the noise funnel |
| First gate | Keyword DSL + BM25 pre-filter, then LLM triage | Pre-filter also uses **registered-entity match and source authority**, and writes a suppression row per drop |
| Insights | One insight per story, 24 h duplicate guard | **Revisions**: `supersedes`, `change_kind`; alerts on material change; corrections log |
| Register | Agent bootstraps from an empty register | Agent still owns it; a **frozen snapshot** in git is what a clone loads |
| Deployment | One stack | Same services, with profiles **`core`** (postgres, api, worker, ui: enough to browse the demo data) and **`full`** |
| Monitoring | Watchdog inside the worker | Plus an **external dead-man ping** and a **daily canary item** through every stage |
| PM forecast | `p` on the `Insight` | Unchanged; the UI **adds historical analogues**. Whether `p` is shown before 30 forecasts settle is an open decision |
| New signal jobs | — | Card-cohort attrition, silence signals, hiring-intent themes, price–performance frontier (all deterministic over data already ingested) |
| Scope | All seven planes | **All seven planes and every v3 section stay in scope.** The order builds one thin thread through all planes first, then widens each |

```mermaid
flowchart LR
  RAW[("raw_items")] --> PT["pre-filter<br/>code"]
  PT --> TR["triage<br/>cheap LLM"]
  TR --> EX["extract<br/>tool-less reader"]
  EX --> VF["verify<br/>code, judge on flags"]
  VF --> SC["score<br/>ZEN tiers"]
  SC --> RV["revise<br/>new, update, correction"]
  RV --> RT["route<br/>two lenses"]
  LED[("item_stages<br/>stage, version, status, cost")]
  PT -.-> LED
  TR -.-> LED
  EX -.-> LED
  VF -.-> LED
  SC -.-> LED
  LED --> FUN["noise funnel + Ops"]
  SIG["signal jobs<br/>attrition, silence,<br/>hiring themes, frontier"] --> SC
  CAN["daily canary"] --> RAW
  RT -.->|"canary arrived?"| OPSA["ops alert"]
```

**Processes** (docker-compose, one image): `backend` (FastAPI, SSE, MCP out), `worker` (Procrastinate queues `scheduler`, `connectors`, `pipelines`, `agents`, `ml`, `evals`, `bg`), `mlflow`, `postgres` (+pgvector), `redis` (rate-limit buckets, SSE), `browser-service`, `minio`, `ui`. Core uses the explicit fallback adapters in v5 C10.

---

## Operations: one capability, three surfaces (agent tool, API, MCP)

**Principle.** Every capability is defined once as an *operation* and exposed three ways: as a tool agents can call, as a REST endpoint for the UI, and as an MCP tool for outside clients. Connectors, workflows and schedules are operations like any data tool. So the supervisor can do anything the UI can, through tools and sub-agents, and the UI can do anything an agent can, through the API.

```mermaid
flowchart LR
  subgraph REG["Operation registry"]
    OP["Operation<br/>request model, output model,<br/>handler, read_only, trust_tiers,<br/>needs_approval, async"]
  end
  OP --> AT["as_tool()<br/>LangChain tool"]
  OP --> AR["as_route()<br/>FastAPI endpoint"]
  OP --> AM["as_mcp()<br/>frontier MCP server"]
  AT --> SUP["supervisor and sub-agents"]
  AR --> UI["web UI"]
  AM --> EXT["outside MCP clients"]
  SUP --> POL
  UI --> POL
  EXT --> POL
  POL["Policy layer, same for all three<br/>authz, trust tier, budget,<br/>HITL interrupt, audit event"] --> H["handler"]
  H --> Q["Procrastinate job<br/>for async operations"]
  H --> DB[("Postgres")]
```

- **Registry, not middleware.** The `ToolSpec` contract in [TOOLS.md](TOOLS.md) §1 is the operation contract. Adapters generate the LangChain tool, the FastAPI route and the MCP tool from it. A single policy layer runs behind all three: auth, trust tier, budget, approval, audit. So an agent acting for a user can never do more than that user could in the UI.
- **Operation families** beyond the data tools (catalog in [TOOLS.md](TOOLS.md) §2.12–2.14):
  - `connector_*`: list, status, run, test
  - `workflow_*`: list, run, status, cancel, resume
  - `schedule_*`: list, create, update, pause, resume, run now, history
  - Sub-agents are invoked with the existing `task` tool.

**Three limits:**
1. **Agents trigger connectors; they don't pull through them.** `connector_run` enqueues a job and returns a `run_id`. Data lands in `raw_items` → evidence. Agents read it through the data and evidence tools, so untrusted-reader isolation and shared rate limits still hold.
2. **Long work is asynchronous.** `workflow_run` and `connector_run` return a `run_id` right away. The agent checks `workflow_status` or gets an Inbox notification. It never blocks a chat turn on a 10-minute pipeline.
3. **The supervisor does not replace the pipelines.** Scheduled pipelines stay code-owned presets. The supervisor handles ad-hoc requests ("backfill Lab A for March, then deep-dive the compute deal"). Side effects (creating or changing a schedule, cancelling a run, resuming past an approval) are operator-tier and go through `interrupt_on`.

---

## Run viewer and schedule monitoring

**LangGraph's own viewers, and where each fits:**

| Viewer | What it shows | Use |
|---|---|---|
| LangGraph Studio (`langgraph dev`) | Graph, node-by-node progress, state, rerun from a checkpoint | Developers only. Opens through LangSmith's web UI (account needed) |
| LangSmith | Hosted traces | Not used by default: traces leave our infrastructure |
| MLflow tracing (already in the stack) or Langfuse (self-hosted) | LLM- and tool-level traces | Debugging a step |
| **Our run viewer** | Steps, status, durations, items, cost, approvals | Users and ops |

**Run viewer** (built from data the harness already produces):
- The `@step` wrapper writes `workflow_runs(id, preset, clock, fingerprint, status, cost, started_at, ended_at, trigger: schedule|agent|ui|api)` and `step_runs(run_id, step, status, started_at, ended_at, items_in, items_out, abstained, cost, error, trace_id)`.
- Live progress: LangGraph `astream(stream_mode="updates")` → SSE → UI.
- The graph comes from `graph.get_graph().draw_mermaid()`, with each node coloured by status: done, running, failed, waiting for approval, skipped.
- Actions: cancel; resume from the Postgres checkpoint; approve a waiting `interrupt`. They call the same `workflow_*` operations an agent would.
- Each step links to its MLflow trace, its evidence rows, and its suppression-log entries.

**Schedule monitoring:**
- `schedule_runs` (P1, built) gains a `workflow_run_id`, so each schedule fire opens in the run viewer.
- The **Schedules page** shows, per schedule:
  - next fire time and last status
  - success rate, p95 duration, cost to date
  - missed or caught-up fires, and DLQ count
  - run-now, pause and resume buttons
- The **watchdog** (P7/P9) alerts the `ops` audience when:
  - a schedule fails N times in a row
  - a run takes longer than `timeout_s`
  - a fire is missed
  - a source stays silent longer than its expected cadence
  - a budget cap trips
- Agents answer "what failed overnight?" with `schedule_history` and `workflow_status`.
- Procrastinate has no usable viewer for this, so monitoring lives in our own tables.

---

## Background tasks (non-blocking tool calls, like Claude Code background tasks)

**What it is.** Any agent can start work in the background with `bg_spawn` and keep going. The call returns a `task_id` at once. The agent can start several tasks, keep talking to the user, or end its turn. When a task finishes, its result is **injected into the agent's conversation** as a `task-notification` message, and the agent acts on it.

**What can run in the background** (`kind`):
- `tool`: any registered tool or operation, e.g. a slow `data_filings_text`, `compute_statistics` over a long window, or a backfill.
- `workflow`: a preset run. This unifies `workflow_run`, `connector_run` and `schedule_run_now`: all async operations report back through the same mechanism.
- `agent`: a sub-agent `task` that runs detached instead of inline.
- `cmd`: a shell command or script. It runs **only in a sandbox container** (no network except the allow-list, no secrets, a CPU, memory and time cap, a scratch volume). The command must match an allow-list. `cmd` is for the operator tier only, behind HITL by default.

```mermaid
sequenceDiagram
  participant A as Agent (thread T)
  participant BG as bg_spawn tool
  participant Q as Procrastinate queue "bg"
  participant W as Worker / sandbox
  participant N as Notifier
  A->>BG: bg_spawn(kind, target, args)
  BG->>Q: enqueue job (task_id, thread T)
  BG-->>A: {task_id, status: queued} (returns at once)
  A->>A: continues: more tools, more spawns, or ends turn
  Q->>W: run
  W->>N: done: status, summary, output pointer, ev-ids
  alt thread T is mid-turn
    N->>A: BackgroundTaskMiddleware drains it before the next model call
  else thread T is idle
    N->>A: enqueue a new turn on T with the task-notification (per-thread lock)
  end
  A->>A: reads result, decides next step
```

**How the result reaches the conversation:**
1. **Task table:** `background_tasks(id, thread_id, run_id, spawned_by, kind, target, args, status queued|running|done|failed|cancelled|timed_out, started_at, ended_at, summary, output_ref, ev_ids[], cost, error, notified_at)`.
2. **Mid-turn delivery:** `BackgroundTaskMiddleware` (a `before_model` hook, slot 4 in the middleware stack, after `LoopGuard`) consumes the durable completion inbox (v5 C8). Append the message and consume its unique notification in one transaction; `notified_at` is audit metadata:
   ```
   <task-notification task_id="bg-7f3a" kind="workflow" status="done">
   frontier_backfill lab-a 2026-03: 412 items, 9 insights (3 tier A). Output: file://runs/bg-7f3a/summary.json. Evidence: ev-1a2b, ev-9c04
   </task-notification>
   ```
3. **Idle delivery (wakes the agent):** if the thread has no active turn, the notifier enqueues a new agent turn on that thread. It uses a per-thread execution lease/fence plus queue deduplication (v5 C8); `queueing_lock=thread_id` alone is insufficient to prove turn exclusivity. The LangGraph Postgres checkpointer restores the conversation, the notification is the new input, and the agent continues. Several tasks finishing close together are batched into one wake-up.
4. **Large output is never inlined.** The notification carries a summary (capped), an `output_ref` pointer and evidence IDs. The agent reads more with `bg_output` or `evidence`. Output from `cmd` and untrusted fetches is marked untrusted and goes through a reader before an analyst sees it.

**Rules:**
- **Caps:** at most N concurrent tasks per thread and per user, and a per-task `timeout_s`. The cost counts against the spawning agent's budget, checked at spawn time.
- **Never fabricate:** the prompt and a lint check forbid the agent from stating a result before its notification arrives.
- **Wake-up guard:** at most K automatic wake-ups in a row without a user message, then notifications wait for the user's next turn, so agents cannot loop forever.
- **Cancellation:** `bg_cancel`, the user's stop button and the thread's deletion all cancel running tasks. A task outlives its turn, but not its thread.
- **Visibility:** the UI shows a tasks panel per conversation (running, done, failed, with output links). Background workflows also appear in the run viewer, with `trigger=agent`.

---

## Packs as configuration (agent-editable, no code change)

**Principle.** A *domain pack* (AI labs today, anything else tomorrow) is a versioned bundle of configuration stored in the database. Code provides generic building blocks: connector types, step types, compute operators. A pack decides **what is tracked, how it is read, how it is scored, and what is reported**. Agents and the UI change a pack through the same `config_*` operations, with validation, a dry run and approval.

### What is config and what stays code

| Configurable (agent or UI) | Code (developer) |
|---|---|
| **Entity types and entities:** what is tracked (lab, person, cell maker, …), fields, the register | New connector *types* (a new protocol or API) |
| **Sources:** instances of existing connector types (RSS URL, X handles, EDGAR CIKs, pages to diff), cadence | New step *types* and compute operators |
| **Insight types:** name, extraction schema (JSON Schema → Pydantic at runtime), examples | The verifier, trust tiers, the policy layer |
| **Prompts and skills:** markdown with front-matter | The LLM gateway; budget hard caps |
| **Rules:** materiality, routing and alert gates as ZEN decision-table JSON | |
| **Exposure map and theses:** entity → ticker links, pillars, falsifiers | |
| **Workflow presets:** steps, order, schedule | |
| **Products:** digest templates, audiences, channels, alert rules | |

**Consequence for the Frontier package:** steps become generic and config-driven. `triage`, `extract`, `score` and `route` load the active pack's insight types, prompts and rules; they hold no AI-lab logic in Python. Lab-specific pieces (compute-contract ledger, lab KPIs) become frontier-pack config plus reusable compute operators. This refactor belongs with H1 (workflow engine), before more frontier-specific code is written.

### Storage: database is the source of truth

```
config_objects(pack, kind, key, version, body jsonb|text, schema_version,
               status draft|shadow|active|retired, parent_version,
               author user|agent, change_note, eval_result, approved_by, created_at)
```
- **Kinds:** `pack`, `entity_type`, `entity`, `source`, `insight_type`, `prompt`, `skill`, `rules`, `exposure`, `thesis`, `preset`, `block`, `model_profile`, `digest`, `alert_rule`.
- **Resolution:** a run pins one atomic pack-release manifest (v5 C5), including all object versions, before execution. It never resolves independently moving active objects mid-run. The release digest and prompt versions enter the run/cache identity (C3).
- **Seed and export:** `packs/<name>/**` in git is the seed (`pack import` on first boot). `pack export` writes the DB state back in the same layout for review in git; local edits re-import as drafts.

### Files for agents: a virtual filesystem over the DB

Agents work best with files (`ls`, `glob`, `grep`, `read_file`, `edit_file`), so config is **projected** as files, not copied. A `ConfigBackend` is mounted at `/packs/` in the deepagents `CompositeBackend`, next to the existing state and store backends. No sync job, so nothing goes stale, and several workers see the same thing.

```
/packs/
  frontier/
    pack.yaml                      # name, status, owner, active version set
    entity_types/lab.yaml
    entities/labs/anthropic.yaml
    sources/anthropic_blog.yaml
    insight_types/compute_deal.md  # schema + extraction notes + examples
    prompts/triage.md              # front-matter: id, version, status, eval_suite
    skills/lab-deep-dive.md
    rules/materiality.json
    presets/frontier_hourly.yaml
    digests/pm_morning_note.md
    _drafts/…                      # this agent's open drafts
  ev_batteries/…
```

| File operation | What `ConfigBackend` does |
|---|---|
| `ls`, `glob`, `read_file` | Renders the **active** rows as YAML/MD, with `version` and `status` in front-matter. `path@3` reads version 3 |
| `grep` | Regex over the rendered files (hundreds of objects, so cheap). `config_search` adds Postgres full-text and pgvector search over the same rows |
| `write_file`, `edit_file` | **Never changes live config.** Parses and schema-validates the file and saves a **draft** (= `config_propose`). Validation errors come back as the tool error, like a lint failure |
| delete | A draft that retires the object |

The mount only shows packs this user or agent may see; read-only agents get a read-only mount. The same tree exists in three places (virtual FS, git seed, export), so an agent, a developer and a reviewer all see the same layout.

### Change lifecycle

draft → `config_test` → (shadow) → `config_publish` (HITL) → active, with every step in the audit log; `config_rollback` reactivates any earlier version.

- **Dry run:** `connector_test` for sources; extraction and scoring on a replay sample for prompts, insight types and rules ("with this change, these 12 items would have been flagged, these 3 dropped").
- **Eval gate:** prompt and rule changes on a pack with a gold set must pass it (principle 9).
- **Shadow mode** for a new pack, which has no gold set yet: it runs live for N days, output goes to a preview audience, and the user's thumbs-up/down build the first gold set. It is promoted once that set passes.

### Example: "track the EV battery supply chain"

A `pack_builder` agent (a skill + `config_*` tools + the `/packs/` mount):
1. Clarifies scope, then writes files under `/packs/ev_batteries/`: entity types (cell maker, miner, OEM), seed entities, sources using existing connector types (RSS, crawl, EDGAR, news), insight types (supply deal, capacity change, price move), rules, and an exposure map to the fund's tickers.
2. Runs `connector_test` per source and a 30-day replay (`bg_spawn` workflow), then shows sample insights.
3. Publishes to **shadow** after the user approves; promotes to active once the gold set passes.

### What agents can never change

- The policy layer, trust tiers and their own permissions.
- Verifier gates and untrusted-reader isolation.
- Budget hard caps.
- Packs they are not shared on.

These live in code or admin-only config, so a bad prompt cannot switch the safety checks off.

---

## Blocks: code, LLM or agent

**Principle.** Every block in the data plane and the workflows (connector, normalise, entity resolution, triage, extract, score, route, digest…) has one **contract**, whatever implements it. Its implementation `kind` (`deterministic`, `llm` or `agent`) is pack config, so a pack can move a block from code to an agent, or back, without a code change. The default is **code on the hot path, agents that compile and repair it, and agents inline only where judgement pays for itself.**

### The block contract

```yaml
block: normalise.page_to_item
input: RawItem
output: Item | Abstain
impl:
  kind: agent                 # deterministic | llm | agent
  agent: source_mapper        # AgentSpec: trust tier, tools, budget
  mode: compile               # inline | compile | repair (agent only)
  fallback: deterministic:normalise.generic_html
  llm:                        # for llm and agent kinds; every field optional
    profile: extract          # named model profile (role); fields below override it
    model: anthropic/claude-sonnet-5-5
    fallback_models: [openai/gpt-5.2]
    reasoning: {effort: medium, max_tokens: 4000}
    max_output_tokens: 2000
    max_context_tokens: 60000 # inputs above this are offloaded or truncated, never silently cut
    temperature: 0
    timeout_s: 60
    batch: false              # true: Message Batches for backfills (cheaper, slower)
    max_tool_rounds: 8        # agent kind only
budget_usd: 0.02
cache: by_input_hash
```
- Output is schema-validated; on failure the block abstains or uses its `fallback`.
- An `agent` block is a step whose LangGraph node is a `create_agent` subgraph. The run viewer, budgets, LLM cache, version pinning, evidence rules and background-task notifications apply unchanged.
- Blocks are `config_objects` of kind `block`, editable through `/packs/` like other config.

### Model settings per block and per agent

Every LLM-using block and every `AgentSpec` has an `llm` section: model, fallback models, reasoning effort and budget, output and context token limits, temperature, timeout, batch mode, tool rounds. The LLM gateway resolves it, most specific wins:

1. **Global profiles** (`config/models.yaml`, kind `model_profile`): named roles such as `triage` (cheap), `extract` (strong), `writer`, `orchestrator`, `judge_a`, `judge_b`, `embed`, each with full settings. Env vars still override a profile per deployment.
2. **Pack** overrides per profile (e.g. the EV pack uses a different `extract` model).
3. **Block or agent** `llm` section.
4. **Per-run override** from the API, the UI or a calling agent, only within what policy allows.

**Policy limits, checked by the gateway on every resolution** (admin config, not pack config):
- An allow-list of models and providers, per tier.
- Hard caps on output tokens, reasoning tokens and cost per call.
- Judges and verifiers must come from a different model family than the writer they check; a config that breaks this fails validation.
- Readers stay tool-less, whatever `max_tool_rounds` says.

**Effects:**
- The gateway translates the settings to each provider's parameters (OpenRouter, Anthropic), so config stays provider-neutral.
- The **resolved** settings, not the requested ones, are logged in `llm_calls`, pinned in the run fingerprint and included in the LLM cache key. A change in model or reasoning effort never hits an old cache entry.
- Changing a block's model is a normal config change: draft → `config_test` on a replay sample (quality, cost and latency side by side) → eval gate → publish. This is how "use a cheaper model for triage" gets tested before it ships.

### Three agent modes

| Mode | How | Cost | Use for |
|---|---|---|---|
| **Inline** | The agent loop runs on every input | High, scales with volume | Low-volume judgement: deep dives, hard entity merges, bull vs bear review, source discovery |
| **Compile** | The agent writes config once (source config, selectors, field mapping, rule) → saved as a pack draft → code runs it on every item | One-off | New sources, normalise mappings, crawl recipes, new insight types |
| **Repair** | Code runs; on failure, schema drift or a quiet source, an agent proposes a config fix → draft → `config_test` → publish | Only on failure | Self-healing connectors and scrapers |

Compile and repair give most of the flexibility at a fraction of the cost, and keep replays reproducible: what runs on each item is versioned config, not model behaviour.

### Defaults per block

| Block | Default | Why |
|---|---|---|
| Scheduler, queue, cursors, rate limits | Code only, not configurable | Infrastructure; must be exact |
| Connector fetch | Code; **agent compiles and repairs** the source config | Hot path; agents are good at working out how to read a new site |
| Source discovery | Agent, inline | Open-ended, low volume (ARCHITECTURE §4.1b) |
| Normalise | Code with an agent-compiled mapping; agent fallback for unmappable items | The same shape repeats per source |
| Dedupe, cluster | Code (hash, embeddings) | Cheap and exact |
| Entity resolution | Code + Splink; agent for low-confidence cases (HITL on merges) | Most cases are easy |
| Triage, extract | `llm`: tool-less readers | Untrusted text (see hard limit below) |
| Verify | Code; cross-family judge only on flags | An agent cannot be the only check on an agent |
| Score, route | Code (ZEN rules); an agent may *propose* rule changes as drafts | Readable and auditable |
| Digests, memos, chat, deep dive | Agent, inline | Judgement and synthesis |

**Hard limits (policy layer, not pack config):**
- Any block that reads untrusted text runs as a tool-less reader, whatever its `impl` says. An agent with tools reading a crawled page is a prompt-injection hole.
- Verify and the publish gate always keep their deterministic checks; config can add an agent, not remove the code.
- Infrastructure blocks (scheduler, queue, cursors, rate limits, ledgers) cannot be agents.

### Whole workflows as agents: the planner preset

For open-ended goals ("assess the impact of this compute deal on the book"), a `planner` preset lets an agent build the workflow:
1. The planner agent sees the block catalog (contracts only) and emits a DAG of blocks with their inputs.
2. Code validates it: types line up, blocks exist, budget fits, the hard limits hold.
3. The workflow engine compiles and runs it like any preset: run viewer, checkpoints, HITL, replay.
4. A useful plan can be saved as a new preset (a `config_propose` draft).

This is plan-then-execute: flexible, but the graph stays inspectable and replayable, which a free-running agent loop is not.

---

## Data as files: every stage mirrored under `/data/`

**Principle.** The database is primary. Every piece of data the harness holds, from raw bytes to published insight, is **also** visible as a file in one predictable tree, so agents analyse it with `ls`, `glob`, `grep` and `read_file` (and code in the sandbox) instead of learning a query API per table. Like `/packs/`, it is mostly a projection rendered from the DB on read, not a copy kept in sync.

### Directory layout

```
/data/
  sources/<source_id>/
    source.yaml                              # config, cursor, health (from /packs/)
    raw/YYYY/MM/DD/<item_id>.<html|pdf|json|txt>   # original bytes, as fetched
    items/YYYY/MM/DD/<item_id>.md            # normalised: front-matter (published_at,
                                             #   available_at, entities, hash) + clean text
  stories/YYYY/MM/DD/<story_id>.md           # cluster: member items, timeline, corroboration
  extracted/<insight_type>/YYYY/MM/DD/<item_id>.json   # reader output: facts + quotes, or abstain
  evidence/<ev-id>.json                      # evidence row + lineage pointers
  entities/<kind>/<entity_id>.md             # knowledge-graph card: identities, edges, timeline
  features/<entity_id>/<feature>.csv         # point-in-time series (value, as_of, available_at)
  insights/YYYY/MM/DD/<insight_id>.md        # published insight: forecast, falsifier, why-flagged
  suppressed/YYYY/MM/DD/<item_id>.md         # dropped items + reason
  products/<digest|memo|alert>/YYYY/MM/DD/<id>.md
  runs/<run_id>/run.yaml, steps/<step>.json, outputs/…
  tasks/<task_id>/summary.json, stdout.log, outputs/…
  tables/<table>/snapshot=<ts>/*.parquet     # bulk snapshots for sandbox analysis
```

Each `.md` has front-matter with its IDs, pack, timestamps and links to the files it came from (`raw` → `item` → `extracted` → `evidence` → `insight`), so lineage can be followed by reading files.

### How it is stored

| Path | Backing | Real file? |
|---|---|---|
| `raw/` | Bytes in object storage (MinIO / S3, or a local volume in dev), keyed by content hash; `raw_items` holds metadata and the hash | **Yes**: raw bytes are blobs, not DB rows |
| `items/`, `stories/`, `extracted/`, `evidence/`, `entities/`, `features/`, `insights/`, `suppressed/`, `products/`, `runs/` | Rendered from Postgres on read by a `DataBackend`, mounted at `/data/` in the deepagents `CompositeBackend` | No: projection, never stale |
| `tasks/` | Background task outputs in object storage | Yes |
| `tables/` | Parquet snapshots written by a scheduled export job (and on demand); each snapshot is immutable and named by time | Yes: generated mirror for bulk analysis |

`/data/` is **read-only** for agents. Data changes only through the pipeline and operations, never by editing files.

### Rules that still apply

- **Point in time.** The clock filters the tree: in a replay at `as_of`, files with `available_at > as_of` do not exist. Agents cannot see the future by browsing.
- **Untrusted text stays isolated.** `raw/` and `items/` hold untrusted text. An analyst or writer with tools that calls `read_file` there gets metadata plus the reader's extracted facts and quotes (as with `web_visit`), not the raw text. Only tool-less readers and sandboxed `cmd` tasks (no network, no secrets) read raw content directly; their output comes back marked untrusted.
- **Scope.** The mount shows only packs and sources the user or agent may see.
- **Size.** `grep` and `glob` are capped per call (paths and match counts, with a "narrow your pattern" error). Anything bigger goes to the sandbox: `bg_spawn(kind="cmd")` running DuckDB or pandas on `tables/*.parquet`, with results written to `tasks/<id>/outputs/`.
- **Evidence.** Reading a file is not evidence. Facts an agent cites must come from `evidence/` (or tools that create evidence rows), so `ev-` IDs and lineage keep working.

---

## v5 execution contracts (2026-11-15)

These contracts resolve the gaps in [REVIEW_V5.md](REVIEW_V5.md). They govern cross-cutting behavior where earlier text conflicts. All v3 capabilities remain in scope. These are specifications, not claims of implemented behavior.

### C1. Work ownership, retries and resume

LangGraph owns the workflow graph and checkpoints; the unit ledger owns committed per-unit results. A checkpoint alone does not prove that a side effect committed.

- Unit identity is `(pack_id, unit_kind, unit_id, step_key, input_digest, execution_digest, replay_namespace)`, with a unique constraint. `execution_digest` includes code, schema, prompt, resolved model settings and pinned config dependencies. An integer `version < current` alone cannot detect all invalidations.
- Claim in a short transaction with `FOR UPDATE SKIP LOCKED`; set `lease_owner`, `lease_expires_at`, `attempt_token`, `attempt_count`, `heartbeat_at`. Release the transaction before external work. Every completion checks the attempt token and cancellation state, then commits the output pointer, evidence and terminal stage state atomically. An expired worker cannot commit after a new owner claims the unit.
- States: `pending -> running -> succeeded | suppressed | abstained | retry_wait | failed | cancelled`. Expired leases are reclaimable; `retry_wait` has `next_attempt_at`; malformed permanent inputs go to DLQ. Successful immutable outputs are reused by digest. Invalidating a parent selects downstream units through dependency links.
- Retry by error class, not by implementation kind: network timeouts, 429 (respect `Retry-After`), 5xx and transaction conflicts get capped jittered backoff; schema/business errors do not get blind retries. One bounded LLM repair is distinct from a transport retry. A call with an unknown billing outcome stays reserved (C4).
- Queue delivery is at least once. Side-effect handlers use their own durable keys. Avoid stacked retry multipliers across queue, graph, gateway and SDK: one owner per boundary and a shared attempt/deadline budget.

### C2. Publication, revisions and delivery

`story_id` groups related documents; it is not a sufficient insight identity. One story can have several independently supported developments. Store immutable `insight_revisions(insight_id, revision, supersedes_id, change_kind, content_digest, evidence_set_digest, gate_result, material_delta, created_at)`; corrections reference the exact prior revision. Enforce one current revision with optimistic concurrency. Store versioned story membership so clustering changes do not rewrite historical reports.

Publication is one Postgres transaction: validate T1–T4 for the exact revision, write its gate result and ledger entry, update the current pointer, create the Inbox alert and delivery-outbox intent. A separate dispatcher retries delivery. The gate cannot be bypassed by direct API, MCP, chat, background task or replay paths.

- Delivery key: `(replay_namespace, insight_id, revision, audience, channel)`. Rule version is audit metadata, not a new delivery identity. Ordinary resends need an explicit audited request. Digest identity includes audience, period, template and release, with replacement revisions visible in the archive.
- Publish `new`, `update`, `correction`, `retraction`; material-delta rules decide updates, not time alone. Corrections/retractions reach prior recipients even during ordinary duplicate suppression; they are labelled corrections and have their own bounded channel policy. Quiet-hour holds are durable rows with a due time.
- Internal Inbox uniqueness is enforceable. External email/Slack/webhooks are at least once unless the recipient supports idempotency keys; record attempts and acknowledgements and expose uncertain delivery. Do not claim exactly-once external delivery.
- Replays write into a separate namespace and sink. They never send live alerts, change the live register or settle production forecasts.
- Serialize ledger-head updates per pack/namespace. Canonical payload hashing excludes mutable fields. Hash chains detect alteration relative to a trusted head; they do not establish source truth or prevent a database administrator rewriting the whole chain. Export heads in release manifests for later comparison.

### C3. Time and historical evidence

Keep `published_at` (source claim), `first_seen_at` (our observation), `public_available_at` (verified earliest public availability), `available_at` (eligibility under the run mode), and `availability_basis` with its evidence. Normalize to UTC, preserve original precision/timezone, and record unknown times explicitly.

| Run mode | Eligibility | Permitted claim |
|---|---|---|
| Live / operational replay | `available_at = max(public_available_at, first_seen_at)` when public time is known, otherwise `first_seen_at` | What this system could actually see; measured alert latency only from recorded live runs |
| Historical simulation | Exact archived version with an evidenced public time no later than `as_of`; unknown availability is ineligible | What the configured pipeline could have surfaced from archived public evidence; simulated lead time |

Never date today's page bytes using an older page header. Store immutable raw revisions (`source_id`, upstream ID, content digest, fetch time, archive/publication evidence), normalization version and extracted-text digest. A deletion creates a tombstone and triggers review; it does not silently remove past citations. No archive means a coverage gap for that historical window.

The visibility predicate applies to every dependency: items, register claims, positions, theses, exposure edges, features, embeddings/novelty corpus, source-independence groups, lessons, chat retrieval, caches and Parquet exports. Historical simulations need a dated register snapshot or evidenced reconstruction; today's frozen seed is not a historical register. Corrections recorded later remain invisible in operational replay. Derived values are eligible no earlier than all their inputs under the selected mode. Price adjustments need a pinned vintage or explicit retrospective labeling.

A cache hit must use eligible inputs, exact settings and the same namespace semantics. The frozen replay manifest includes source/text digests, dependency release, register head, code and lockfile digest, model settings, captured responses, clock, seed and locale. Clock/window is included whenever it affects model judgment; omit only irrelevant wall-clock run IDs. `cache_only` misses fail explicitly and never reach a provider. Compare canonical domain outputs, excluding run IDs, timestamps and trace timing; live model reruns are not promised byte-identical.

### C4. A total budget with concurrent reservations

The €100 limit covers the pilot, not each month. Record all spend in EUR minor units plus original currency, conversion rate/basis and receipt. Include LLMs, paid connectors, hosting, storage, taxes and fees where applicable. The gateway meters LLMs; a shared spend ledger also gates paid connector calls and records external commitments.

Before any paid dispatch, atomically reserve a conservative maximum across all applicable scopes (pilot, workflow, source, actor, run). Concurrent calls cannot spend the same remainder. Every fallback, repair, batch release and background wake-up uses the same ledger. Settle reservations using actual usage; delayed or ambiguous provider charges retain a liability until reconciled. Batches reserve the full submitted envelope. Unknown-price calls are held, not treated as free. Expiring a worker lease does not erase financial liability.

No hard-cap implementation can prevent an unbounded external invoice: configure provider account limits where available, disable automatic purchases/upgrades and leave a contingency envelope. Warn at 50%/80%; deny new paid work before uncommitted funds fall below its upper bound. `hold` cannot silently reset the pilot cap next day. Degrade only to an allowed model that still satisfies the task and writer/judge-family policy; otherwise abstain or queue visibly.

### C5. Atomic config releases and approvals

Add `pack_releases(id, pack_id, manifest_digest, object_versions, schema_version, status, parent_release, eval_artifacts, approved_by)` and a single active-release pointer per pack. A release validates its complete dependency graph (schemas, rules, prompts, tools, blocks and profiles). Activation is an atomic compare-and-swap; in-flight runs keep their pinned release. Rollback creates a new activation event referencing the earlier manifest. It neither mutates history nor resends alerts.

Approval is bound to `(principal, operation, canonical_args_digest, resource_version, release_digest, policy_version, expiry)`. Editing a draft invalidates its test and approval. Recheck permissions and preconditions at execution/resume, not only enqueue time; one-use consumption is durable. Config files and API/MCP writes share this path. Register-agent autonomous writes keep their existing caps; approval rules apply only where already required.

One effective principal flows across tools, API, MCP, schedules, children and filesystem projections: user/service identity, pack scope, audience permissions, clock and budget account. Child execution intersects its capabilities with the parent's. Deferred discovery does not grant authority. An opaque ID or `prev:` reference never bypasses resource authorization. Generate the tool inventory and exposure matrix from the registry; the prose count of 99 is a checklist to reconcile, not permission to expose every operation externally.

### C6. Evidence and verification bind claims to sources

Persist full SHA-256 identifiers (`ev-<64 hex>`) over canonical evidence payloads; short labels are display-only and must resolve uniquely. Bind quotes to immutable source revision and normalized-text digest, normalization version and offsets; PDF evidence also retains page location. Exact matching occurs in that pinned representation, with a reproducible path back to raw bytes. Repeated spans use explicit offsets.

Represent generated output as claims with `evidence_ids`, subject/entity, predicate/metric, value/unit/currency, period and provenance type (`reported`, `estimate`, `computed`, `inference`). Numeric checks match these fields, not the nearest number in prose. Unit conversions and rounding are deterministic and recorded. Unknown fields or an unsupported same-valued number for another company fail. Qualitative investment implications are labelled hypotheses with their source premises and falsifier.

An invalid citation blocks or removes the entire unsupported claim, followed by linting; stripping its ID while retaining the claim is forbidden. Every published factual claim must pass; a 98% extraction quote-pass target measures candidate quality, not permission to publish the failing 2%. Different model families provide a second opinion, not proof of independent truth. Judges can request repair but cannot override a failed deterministic gate.

### C7. Untrusted content and execution boundaries

Tool-less readers constrain capabilities, not the meaning of their returned strings. Preserve trust labels and lineage through extraction, search snippets, quotations, tool errors, compaction, memories, file projections, Parquet and sandbox stdout. Do not promote strings to instructions because a schema or quote check passed. Config proposals derived from external text remain drafts.

Privileged agents receive bounded fact records and quoted data sections; their permissions and side-effect arguments are enforced by policy. Operators cannot execute a command, change a source or publish merely because quoted text requested it. Fetches enforce URL/host policy including redirects, resolved addresses, private/loopback/metadata destinations, size/decompression limits, MIME checks and deadlines. Browser and MCP responses use the same reader boundary. Source configuration cannot expand network policy.

Render source/LLM text as escaped text or sanitized Markdown, never executable HTML. Artifacts and task output have no host filesystem or secret access. `/data/` projections, bulk exports, `grep`/`glob`, signed object links and background outputs apply identical pack, clock and trust filters. Sandboxed output is untrusted input to another tool-less reader before a privileged agent consumes its prose. Test malicious instructions that survive accurate quoting and appear through each of these paths.

### C8. Background completion and cancellation

Persist completion notifications with unique `(task_id, terminal_version, recipient_thread)` keys in a durable inbox. In the transaction that appends a notification to thread state, mark it consumed. Wake-up jobs may be delivered more than once; the consumer deduplicates them. A `notified_at` update outside that transaction is insufficient. Use a per-thread execution lease/fence for active turns; a queue-enqueue lock alone is not the proof of mutual exclusion.

Tasks inherit the initiating principal, pack release, clock, deadline and budget scope. Cancellation propagates to children, pending deliveries and wake-ups; queued work checks it before dispatch and long work before commit. Record `cancel_requested` separately from terminal `cancelled`; acknowledged external side effects and paid calls cannot be undone. Completion racing with cancellation must have one durable terminal outcome. Thread deletion revokes access immediately and starts retention/purge cleanup, rather than deleting audit evidence accidentally.

### C9. Evaluation that can return inconclusive

Create a versioned dataset manifest at M3, before rule refinement. Group all versions and near-duplicate stories of the same event into one split. For a roughly 150-story set, start with 90 development, 30 validation and 30 locked test stories, stratified by source/type and labelled separately for both audiences; report actual counts and missing strata. If a split cannot support a metric, report insufficient data. Keep all aliases/identities of a contributor together; hold out an entire card and related credits for contributor evaluation.

Humans label facts, materiality and actions blind to system rank where feasible. The cross-family jury is assistance, not independent human ground truth. Store disagreements and adjudication. Inspect a reproducible random sample of suppressed items at each gate, including pre-filtering, to estimate recall loss; keep the sampling probabilities for aggregate estimates.

Tune on development, select trials on validation and open the locked test once per reported release. Repeated validation trials need a declared test budget or fresh holdout; report trial count and paired event-level confidence intervals. Small samples can be inconclusive; non-inferiority tolerances apply to routine changes, while superiority is required for claims of improvement. Citation validity, authorization and budget invariants are unconditional gates regardless of statistical uncertainty.

Cutoff dates may be unknown or unreliable. A failed recall probe cannot prove absence of memorization. Mark retrospective outcome metrics as contamination-sensitive when provenance is unknown; forward-frozen forecasts provide the stronger evidence. Store benchmark choice, exchange calendar, forecast target, sign/horizon, probability semantics and settlement policy before outcomes. A binary Brier score requires a binary target; a five-class score requires a five-probability vector summing to one. Neutral, missing-price, delisting and immature-horizon cases are reported explicitly. Relevance and return magnitude are separate metrics, neither proves causal investment value.

Primary-source URLs, exact snapshots, event dates and eligibility must validate each named showcase candidate before it becomes a real-data acceptance case. Historical names in prior docs are candidates, not established facts. Unverified candidates are recorded as gaps, never fabricated to pass the demo. Time-to-BIT compares simulated alerts with public publication dates, not BIT's internal awareness.

### C10. Profiles, startup and recovery

`core` runs Postgres, backend, worker and UI with local content-addressed blobs, Postgres rate limits, durable DB run events (SSE reads with reconnect cursors), and `llm_calls` tracing without MLflow. `full` adds Redis, MLflow, browser-service and MinIO through adapters. No missing optional client may prevent core startup. Secrets and paid schedulers are off by default in the reviewer/demo profile; audience/viewer access is enforced on the server.

Ship a checksummed, sanitized demo dataset, register release and response-cache manifest with schema/code versions. Import validates compatibility and provenance. `make demo` needs no API key, network ingestion or model download: ship required embedding artifacts lawfully or disable live embedding computation in demo mode. A live readiness check is separate from fixture browsing. Apply migrations as one explicit task before service startup; CI exercises upgrade from the previous demo schema. Backup DB and blob manifests together and rehearse restoration with a citation/lineage integrity check.

Core startup, restored data and live-source health are distinct acceptance evidence. Introduce heartbeat, canary and freshness instrumentation with the first running pipeline; M9 completes the console and external checks. Canary records are labelled synthetic, kept out of user reports and eval totals, and use a reserved ops route through the same processing gates. An independent dead-man monitor tests worker/scheduler failure; it cannot depend on the stopped worker to send its own failure alert.

### C11. Signal coverage and comparability

Silence needs successful collection with adequate baseline coverage; missing fetches, rate limits or an unavailable provider create a coverage warning, never a departure claim. Card-contributor attrition is an observation about credit lists, not proof of employment change. Confirm moves using dated affiliation evidence. Hiring counts deduplicate reposted roles and distinguish stock of open roles from new openings. Trend baselines require enough successful observation periods; otherwise abstain.

Corroboration counts independent primary origins, not domains repeating the same press release. Preserve repost, quotation and syndication links. Novelty uses only the eligible historical corpus. Model frontier comparisons share benchmark/version, evaluation protocol, units, context settings, licensing and dated price basis; incomparable or missing measurements remain unknown. Proposed stack trials name a reproducible evaluation, threshold and budget instead of asserting adoption superiority.

### C12. Evidence of implementation

For every feature/tool/coverage row, record `spec_id`, target path, owner/milestone, state (`planned`, `ported`, `verified`), target commit, fixture/test result and acceptance artifact. Upstream `built` claims are not target completion. Preserve copy attribution and check redistribution terms for code, model artifacts, cached responses and raw demo data before the public-repo step.

All tools remain in scope. Inventory authorization, asynchronous behavior, evidence generation and API/MCP exposure in the registry and generated contract tests; aliases and filesystem operations are explicit. Report missing operations instead of reconciling a prose count by dropping capabilities. Product smoke evidence covers both audiences, alerts, periodic digests and historical archives. The final <=10-page design document describes only observed implementation and measured results, with incomplete v3 work disclosed separately.
