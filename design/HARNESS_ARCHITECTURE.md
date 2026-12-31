# ather v2: an agent harness for fund insights (draft v0.1, 2026-11-13)

**Review update (2026-11-15):** [REVIEW_V5.md](REVIEW_V5.md) records the gaps and changes. The [v5 execution contracts](ARCHITECTURE_V3.md#v5-execution-contracts-2026-11-15) govern recovery, time, budget, publication, config, evidence and evaluation where older text conflicts. Full v3 scope is preserved. Status claims below refer to upstream history unless verified in the target repo.

**What this is.** A redesign of the ather agent harness, based on the code-level benchmark of 20 popular repos in [../research/14_harness_benchmark.md](../research/14_harness_benchmark.md). It replaces the "supervisor + sub-agents + connectors" shape with a harness built around **evidence, a clock, a gateway and outcome-scored insights**. Frontier Lab Intelligence ([ARCHITECTURE.md](ARCHITECTURE.md)) becomes the first *domain pack* on top of it.

**Scope (confirmed 2026-11-13: own book first).** "Insights on funds" means insights for a fund's investment team about the items below. The first three are in scope for H1–H6; peer funds come later as a pack:
- its **book** (positions, exposures, P&L drivers);
- its **universe and themes** (issuers, private companies, labs, people, supply chains);
- its **theses** (pillars, falsifiers, conviction);
- **other funds** (13F / N-PORT holdings, crowding, flows) as a later pack.

It is research and monitoring, not trading: the harness never places orders and never gives personal advice.

---

## 1. Design principles (each one earned by a repo in the benchmark)

| # | Principle | Learned from |
|---|---|---|
| 1 | **Code owns the flow; agents own judgement.** Pipelines are typed steps; an agent appears only where open-ended reading, synthesis or tool use pays for itself. | ai-hedge-fund rewrite, FinRobot V2, OpenAI FRA |
| 2 | **The harness owns time.** One `Clock` (`as_of`) is injected into every step, tool and prompt; no component reads "now" itself. | TradingAgents `date_window`, ai-hedge-fund clock |
| 3 | **The harness owns identity of evidence.** Every fetched fact becomes an immutable `Evidence` row with an ID the harness assigns. Writers cite IDs; code renders numbers and quotes. | Trading-R1 evidence store, FinRobot, paper-qa |
| 4 | **Untrusted text is read by agents that can do nothing else.** Readers have no tools and return capped, schema-validated JSON; only writers write; only operators cause side effects, behind HITL. | anthropic financial-services |
| 5 | **Every LLM call goes through one gateway** that caches, meters, budgets, validates and traces. A rerun of the same inputs costs $0. | ai-hedge-fund cache, changedetection budgets |
| 6 | **Fail loud on data, abstain on judgement.** Data errors raise; LLM/parse failures return an explicit abstention that downstream code excludes. | ai-hedge-fund, Vibe-Trading truncation handling |
| 7 | **"Nothing material" is a valid output.** Sentinels, refusal on empty evidence, no filler. | Dexter heartbeat, paper-qa refusal, morning-note skill |
| 8 | **Every insight is a dated, falsifiable forecast** that is settled later against outcomes, and those outcomes reweight sources, insight types and agents. | TradingAgents settlement, ai-hedge-fund scorecard, Prophet-Arena-style Brier |
| 9 | **Code decides promotion.** Prompt, model, feature or threshold changes ship only when an eval gate computed in code passes. | RD-Agent (anti-pattern), daily_stock_analysis calibration gate |
| 10 | **Small, typed, auditable surfaces.** Tools declare read/write; tool lists are discovered progressively; outputs are hashed into a ledger. | OpenBB discovery, changedetection MCP, ai-hedge-fund ledger |
| 11 | **High-stakes calls are argued, not asserted.** A bull and a bear argue over the same cited evidence; a judge from another model family scores the evidence, not the rhetoric; the cruxes become watch conditions. | TradingAgents bull⇄bear debate (with the missing ablation added) |
| 12 | **Score with rules you can read until there is data to fit.** LLMs supply typed facts; versioned decision tables assign tiers; labels validate, they never tune. | Brief's "no arbitrary weighted sum", ai-hedge-fund ≥30-sample gate |

---

## 2. Architecture at a glance

> The combined diagram (these planes with the Frontier pipeline running through them) is in [ARCHITECTURE_V3.md](ARCHITECTURE_V3.md).

```mermaid
flowchart TB
  subgraph DP["1. Data plane"]
    CON["Connectors P3<br/>about 20 types, cursors, DLQ"] --> RAW[("raw_items<br/>hash, fetched_at")]
    RAW --> NORM["normalise<br/>standard models per family<br/>published_at, available_at"]
    NORM --> ER["entity resolution"]
    ER --> KG[("Fund knowledge graph<br/>funds, positions, issuers,<br/>labs, people, themes, theses")]
    NORM --> FS[("Point-in-time features<br/>prices, fundamentals, KPIs")]
    NORM --> EV[("Evidence store<br/>ev-ids, provenance, lineage")]
  end

  subgraph WF["2. Workflow engine"]
    CLK["Clock: as_of"] -.-> STEPS["Typed steps<br/>deterministic, llm, agent"]
    STEPS --> PRE["YAML presets<br/>compiled to LangGraph"]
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
    MW --> TP["Tool plane<br/>operators, MCP, discovery"]
  end

  subgraph VG["5. Verification and governance"]
    BB["Bull vs bear review<br/>high-stakes calls only<br/>bull, bear, cross-family judge"] --> V1
    V1["citation, quote, number checks"] --> V2["cross-family verifier"]
    V2 --> V3["publish gate"]
    V3 --> LED[("hash-chained ledger")]
  end

  subgraph IP["6. Insight products"]
    INS[("insights<br/>forecast, falsifier, thesis impact")] --> ALR["alerts"]
    INS --> DIG["morning notes"]
    INS --> MEMO["deep-dive memos"]
    INS --> BOOK["book and thesis reviews"]
    INS --> CHAT["analyst chat"]
    ALR --> DEL["Delivery<br/>Inbox, email, Slack, REST, MCP out"]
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

  KG --> STEPS
  FS --> STEPS
  EV --> STEPS
  PRE --> G1
  PRE --> SPEC
  MW --> G1
  TP --> FS
  TP --> EV
  PRE --> V1
  PRE -->|"high-stakes"| BB
  BB -.->|"cruxes to watch conditions"| INS
  BB -.->|"bull, bear, judge p"| DL
  LED --> INS
  ALR --> DL
  FB["feedback: thumbs, mute, acted-on"] --> DL
  REW -.-> PRE
  GATE -.-> SK
  OPS["Ops: freshness, lag, DLQ, budget"] -.-> DEL
```

**Processes** (unchanged from ather P7): `backend` (FastAPI, SSE, MCP out), `worker` (Procrastinate queues `scheduler`, `connectors`, `pipelines`, `agents`, `ml`, `evals`), `mlflow`, `postgres` (+pgvector), `redis`, `browser-service`.

---

## 3. The seven planes in detail

### 3.1 Data plane

**Keep:** the P3 connector framework (spec → check → discover → incremental read, raw capture, cursors after commit, DLQ, budgets, capability profiles). It already beats every connector layer in the benchmark.

**Add:**
1. **Three timestamps on every item:** `published_at` (source claims), `first_seen_at` (we fetched it), `available_at` (earliest time a replay may see it). Filings use the *filed* time, never the period (Trading-R1's SEC mapping bug). Undated items are dropped from historical replays (TradingAgents, daily_stock_analysis).
2. **Standard models per data family** (OpenBB TET): `PriceBar`, `Filing`, `FilingItem`, `Holding13F`, `Fundamental`, `NewsItem`, `Post`, `Paper`, `Repo`, `JobPosting`, `PageChange`, `Person`, `Org`. Connectors map into them, so providers are swappable (Stooq/Tiingo/Yahoo/Massive prices already are).
3. **Fall-through on empty, typed errors** (TradingAgents router, daily_stock_analysis): `Unavailable` → next provider, `NotConfigured` → skip, `NoData` → recorded as a **coverage gap** ("source X unavailable for a..b; not evidence of absence") that agents see.
4. **Fund knowledge graph** (bitemporal, every edge with `valid_from/valid_to` and `recorded_at`):

   | Node | Examples | Key edges |
   |---|---|---|
   | `fund`, `mandate` | the user's fund, peer funds | `holds(position)`, `benchmark` |
   | `position` | ticker, shares, weight, cost, as_of | `in(instrument)` |
   | `instrument`, `issuer` | NVDA, CRWV; CIK, LEI | `issued_by`, `listed_on` |
   | `private_company`, `lab` | Anthropic, OpenAI | `exposure_edge(direction, weight, disclosed)` → issuer |
   | `person` | researchers, executives | `affiliated_with`, `identity(github, x, orcid…)` |
   | `theme` | "AI capex", "inference pricing" | `member`, `sensitivity` |
   | `thesis`, `pillar` | "Long NVDA: inference demand" | `about(issuer)`, `falsifier` |

   Entity resolution reuses the register design in ARCHITECTURE §4.1 (declared links first, Splink for fuzzy matches, register agent with HITL for merges).
5. **Point-in-time feature store:** a `features(entity, name, value, as_of, available_at, source_ev)` table plus price panels. Every number an agent may quote is computed here by code (ai-hedge-fund snapshot, FinRobot operators). Fundamentals come from edgartools with as-filed semantics (RC2, RC3).
6. **Evidence store** (Trading-R1 RC48 + paper-qa RC11):

   ```
   evidence(id 'ev-<sha256>', kind quote|number|table|tool_result, value, unit,
            source_item_id, span(start,end), url, published_at, available_at,
            producer step|tool, inputs[ev-ids], run_id)
   ```
   IDs are content-addressed and assigned by the harness. `lineage(ev)` walks `inputs` back to raw items. Compaction in agents replaces evidence with a pointer, never deletes it.
7. **Data as files:** every stage (raw bytes in object storage, then items, stories, extractions, evidence, entities, features, insights, runs, and Parquet snapshots) is also mounted read-only at `/data/` for agents, with the clock and reader isolation enforced on read. The DB stays primary. See [ARCHITECTURE_V3.md](ARCHITECTURE_V3.md), Data as files.

### 3.2 Workflow engine (code owns the flow)

- **Step model** (FinRobot `PipelineStep` + ai-hedge-fund failure contract):

  ```python
  @step(kind="deterministic" | "llm" | "agent", critical=bool, retries=n,
        reads=[...], writes=[...], budget_usd=..., prompt="triage@3")
  async def triage(ctx: StepContext, batch: list[Story]) -> list[TriageResult | Abstain]
  ```
  Retry by error class under v5 C1: bounded transient transport/DB retries, permanent input failures to DLQ, one LLM repair then abstain; `critical` aborts the run. A step's `kind` is pack config: any block can be swapped between code, an LLM call and an agent (inline, compile or repair mode) under the same contract; see [ARCHITECTURE_V3.md](ARCHITECTURE_V3.md), Blocks.
- **Workflows as YAML presets compiled to LangGraph** (Vibe-Trading schema, LangGraph checkpointing instead of threads): `steps`, `depends_on`, `input_from`, `fan_out` (`Send`), `caps` (max fan-out, max rounds), `clock` (`live` | `replay(window)`).
- **Clock:** `ctx.clock.as_of`, `ctx.clock.window(days)`, `ctx.clock.visible(item)`. Tools take the clock through `InjectedState`; model-supplied dates are clamped (RC1).
- **Idempotency ledgers:** `alert_sends UNIQUE(replay_namespace, insight_id, revision, audience, channel)` with transactional outbox (v5 C2), `digest_runs UNIQUE(date, digest_key)` (TrendRadar RC25).
- **Run fingerprint** per run: sha256 of source snapshot IDs, prompt versions, model IDs, config, code version (RC24). Printed on every report and eval.
- Registered through the existing `register_pipeline` and Scheduler v2, so schedules, retries, DLQ and run history are reused as they are.

### 3.3 LLM gateway (one choke point)

All LLM traffic, from steps and agents alike, goes through `services/llm/gateway.py`:

| Function | Design | Source |
|---|---|---|
| **Roles and tiers** | `role → model` map in config: `triage` (cheap), `extract` (strong), `writer`, `orchestrator`, `judge_a`/`judge_b` (two families other than the writer's), `embed`. Env override per role. Blocks and agents override model, reasoning, token limits and timeout per their `llm` section, within policy caps ([ARCHITECTURE_V3.md](ARCHITECTURE_V3.md), Model settings). | TradingAgents quick/deep, ARCHITECTURE §6 |
| **Routing** | OpenRouter for interactive and cross-family; Anthropic Message Batches for backfill triage/extract (50% off) | ARCHITECTURE §6 |
| **Response cache** | Key `sha256(role │ model │ prompt_id@version │ system │ user)`; prompts omit irrelevant run IDs; judgment-relevant clock/window is included in inputs and cache identity (v5 C3); only parsed successes count as hits | ai-hedge-fund RC41 |
| **Budget ledger** | `budgets(scope global│workflow│source│agent, period, cap_usd)`; on cap: `skip_llm` (degrade to deterministic path) or `hold` (queue for next period); every switch logged | changedetection RC43 |
| **Cost metering** | OpenRouter `usage.cost` first, price table fallback, cached tokens discounted | GPT-Researcher RC42 |
| **Structured output** | Pydantic schema validated **in our code**, one repair retry with the parse error appended, then `Abstain(reason)` | paper-qa retry, anthropic FS lesson |
| **Truncation** | `finish_reason=length` → failure, tool calls from that reply never run; missing finish reason → error | Vibe-Trading RC15 |
| **Prompt caching** | Our own `cache_control` middleware for Anthropic models behind OpenRouter | deepagents caveat (RC32) |
| **Tracing** | `llm_calls` row + MLflow trace span: role, model, prompt version, tokens, $, latency, cache hit, outcome | GPT-Researcher, MLflow |

### 3.4 Agent runtime

**Base:** LangGraph + langchain `create_agent` middleware, which ather already uses (`agents/supervisor.py`). Adopt **deepagents** for `task` sub-agents, virtual FS, offload, HITL and the rubric grader (RC32). This needs a dependency upgrade: ather pins `langchain==1.2.6` / `langgraph==1.0.7`, while `deepagents==0.7.37` requires `langchain>=1.5`. Pin deepagents exactly; it shipped 37 patch releases in 0.7.x.

**AgentSpec** (extends the existing agent registry and `seed_data/agents/*.md` front-matter):

```yaml
id: filing_reader
trust_tier: reader            # reader | analyst | writer | operator
model_role: extract
prompt: filing_reader@4       # prompt registry ref
response_format: FilingFacts  # Pydantic, validated by gateway
tools: []                     # readers get none
max_tool_rounds: 0
budget_usd: 0.05
interrupt_on: {}
skills: [earnings-analysis]
```

**Trust tiers** (anthropic FS, generalised):

| Tier | Sees | Tools | Writes | Output |
|---|---|---|---|---|
| `reader` | One untrusted document (page, filing, post, transcript) | **None** | Nothing | Capped JSON: facts with verbatim quotes, checked as exact substrings |
| `analyst` | Evidence IDs, features, KG queries | Read-only native tools + read-only MCP | Scratch files (state backend) | Structured findings citing `ev-` IDs |
| `writer` | Findings + evidence packs only (never raw docs) | None or render helpers | Draft insight/digest/memo | Text citing `ev-` IDs; numbers rendered by code |
| `operator` | Drafts | Side-effect tools: `publish`, `notify`, `register_write`, `request_deep_dive` | Behind `interrupt_on` or deterministic route rules | Audit event |

**Middleware stack** (order matters for cache hits):
1. `ClockMiddleware`: injects `as_of`, clamps dates in tool args.
2. `BudgetMiddleware`: per-run $ and token cap from AgentSpec; hard stop with partial answer.
3. `LoopGuardMiddleware`: ≤3 calls per tool, near-duplicate query warning (Dexter RC35, with a numeric-token-aware similarity).
4. `BackgroundTaskMiddleware`: before each model call, appends `task-notification` messages for background tasks that finished on this thread ([ARCHITECTURE_V3.md](ARCHITECTURE_V3.md), Background tasks).
5. `EvidenceMiddleware`: wraps tool results as `Evidence` rows, returns `ev-` IDs; supports `prev:ev-x.path`.
6. `OffloadMiddleware`: tool results > N tokens → file + pointer (deepagents, Vibe-Trading).
7. `CompactionMiddleware`: 9-section summary that must keep every number and every `ev-` ID (Dexter RC36).
8. `CacheControlMiddleware`: prompt caching for Anthropic via OpenRouter.
9. `RubricMiddleware`: cross-family grader loop ≤2 revisions (deepagents).
10. `HumanInTheLoopMiddleware`: `interrupt_on` for operator tools; resumes from the Postgres checkpoint via the Inbox.
11. `HandleToolErrorsMiddleware` (existing).

**Tool plane** (full catalog with arguments, outputs, providers, callers and skills: [TOOLS.md](TOOLS.md)):
- **Contract** (Trading-R1 shape): each tool is a typed `ToolSpec` with a request model, an output model and `Provenance{source, subject, view, as_of, available_at, method}`. A `core` tier is always visible; the rest are deferred and loaded with `load_tool`, or preloaded by a skill's `requires_tools`. The dispatcher assigns `ev-` IDs and resolves `prev:ev-x.path` references.
- **69 tools in 8 families:** `core` (plan, load_tool, evidence, task, calc), `data.market`, `data.filings` (edgartools, as-filed), `data.labs` (frontier pack), `data.news`, `kg` (resolve, exposure_path, positions, thesis_state), `insight` (search, story, decisions), `compute` (abnormal return, factor exposure, attribution, novelty, trend z; pure code, FinRobot rule: no I/O inside operators), `web` (search is never evidence; visit goes through a reader), `rules` (explain, simulate), `action` (publish, notify, watch, deep dive, register write; operator tier only). Plus 16 platform operations in `connector`, `workflow` and `schedule`, 4 `bg` background-task tools and 10 `config` tools for agent-editable domain packs (99 in all), each also served as an API route and MCP tool; see [ARCHITECTURE_V3.md](ARCHITECTURE_V3.md), Operations.
- **MCP registry** (existing P4): category tags, read-only flag, progressive discovery tools `available_categories` / `available_tools` (OpenBB), LLM pre-selection of k tools when a server exposes many (GPT-Researcher).
- **Meta-tools** (Dexter): `ask_data(question)` routes internally to the right operators, keeping the visible tool list short.
- **`run_pipeline` tool** (OpenBB): chain operators server-side so rows never pass through the model.
- Every tool declares `read_only`, `concurrency_safe`, `returns_evidence`.

**Skills and prompt registry:**
- Prompts and skills are markdown with front-matter `{id, version, schema, owner, eval_suite}` (anthropic FS single source + drift check).
- `prompt_id@version` is part of the cache key (ai-hedge-fund contract version).
- A new version is promoted only when its eval suite passes in CI (§7).
- Seed skills: morning note, thesis tracker, catalyst calendar, earnings analysis, write-memo with falsifiers, idea generation (value-chain sweep).

**Memory:**

| Kind | Store | Used by |
|---|---|---|
| Episodic: what we said and how it turned out | `decision_log` (§3.7) | Writers get as-of-filtered lessons (TradingAgents RC19) |
| Semantic: entities, theses, exposures | Knowledge graph | All |
| Working: scratch for one run | deepagents `StateBackend` (checkpointed) | Deep dive, chat |
| Preferences: per user/team (muted topics, format) | deepagents `StoreBackend` on Postgres + existing `memory_manager` | Chat, digests |

### 3.5 Verification and governance

**T0 (high-stakes calls only): bull vs bear review** (§3.6.1). A bull and a bear argue over the frozen evidence pack, and a judge from another model family returns a lean, probability, cruxes and falsifiers. Each side's arguments go through T1–T2 below before the judge sees them.

Then four tiers, cheapest first, all before anything is published:

| Tier | Check | Type | Source |
|---|---|---|---|
| T1 | Every claim cites ≥1 `ev-` ID; unknown IDs stripped; empty evidence → refuse without an LLM call | Code | paper-qa RC11, RC34 |
| T2 | Quotes are exact substrings of the stored raw text; numbers within 1% of an evidence/feature value (10% → review, beyond → redact); dates ≤ `as_of` and publish order respected ("cause before move"); every ticker is on an exposure path | Code | FinRobot RC12, Trading-R1 RC49 |
| T3 | Cross-family typed verifier: `unsupported / contradicted / stale / other` per claim, one revision, then the claim is dropped | LLM (judge roles) | OpenAI FRA RC13 |
| T4 | Publish gate: `publishable / caveated / blocked`, per field (a blocked forecast still ships the event, without the call); digest lint (required sections, falsifier per PM item, ≥1 `ev-` per bullet) | Code | FinRobot gate, Trading-R1 RC50 |

**Governance records:** `suppression_log` (what was dropped and why), `why_flagged` (features, rule, exposure path, score version), hash-chained `insight_ledger` (`prev_hash`, `row_hash`, prompt keys; RC28), `audit_log` (who saw or exported what), run cards (§3.7). Risk vetoes follow daily_stock_analysis's one-way table: a risk check can **downgrade** severity or confidence, never raise it; caps only shrink and every clamp is logged (ai-hedge-fund RC27).

### 3.6 Insight products

**The `Insight` contract** (one schema for every product):

```python
class Insight(BaseModel):
    id: str; type: InsightType            # event, kpi_shift, thesis_impact, crowding, hiring_shift, filing, ...
    one_sentence: constr(max_length=200)
    entities: list[EntityRef]              # KG ids
    exposure: list[ExposurePath]           # entity -> ticker, direction, weight, disclosed
    thesis_impacts: list[PillarImpact]     # thesis_id, pillar_id, strengthen|weaken|neutral, rationale
    forecast: Forecast | None              # direction, target (ticker|basket), horizon_days, p, frozen_at
    falsifier: str | None                  # what would prove this wrong
    swing_factor: str | None               # load-bearing assumption (FinRobot judge)
    time_sensitivity: Literal["intraday", "days", "weeks"]
    audience_takes: dict[Audience, str]    # PM vs AI team vs risk
    data_limitations: list[str]
    coverage_gaps: list[CoverageGap]
    evidence: list[EvidenceId]             # min 1
    severity: Severity; score: float; score_version: str
    status: Literal["publishable", "caveated", "blocked"]
    abstained: bool = False; abstain_reason: str | None = None
    debate: DebateRef | None = None        # bull/bear record when §3.6.1 ran
```

**Products and who builds them:**

| Product | Trigger | Built by | Notes |
|---|---|---|---|
| **Event alert** | ZEN routing table fires for an audience (tier × lens, §3.6.2) | Workflow; `alert_writer` (writer tier) for the text | Capped per ticker/lab/channel; idempotent send ledger |
| **Morning note** per audience | Cron, trading days | `morning_note` agent (writer) over a prefetched evidence pack | Top call, overnight developments with "our take", today's catalysts, thesis impacts, "what would make this wrong"; `NOTHING_MATERIAL` sentinel |
| **Book review** (daily) | Cron after close | Workflow computes P&L attribution, factor and exposure moves; writer explains | Every number computed; agent explains, never calculates |
| **Thesis review** (weekly) | Cron, or on a `weaken` impact | `thesis_analyst` (analyst) + writer | Pillar scorecard, conviction H/M/L, disconfirming evidence first; bull/bear review per `weaken` pillar (§3.6.1) |
| **Deep-dive memo** | Alert action, chat, or `request_deep_dive` operator tool | Orchestrator + ≤3 parallel analysts (ODR shape) + writer + rubric grader | Brief built from the KG, not from chat alone; bull/bear review before the writer (§3.6.1) |
| **Peer-fund / crowding review** (quarterly, later pack) | 13F filing window | Workflow (holdings deltas, overlap, crowding) + writer | edgartools 13F/N-PORT |
| **Analyst chat** | User | Orchestrator with analyst sub-agents and tools | Clarify via `interrupt()`; cites `ev-` IDs |
| **Watch conditions** | User ("tell me when…") | Stored rule evaluated by workflow; agent only for fuzzy conditions | Dexter `once/keep` fulfilment |

**Delivery:** Inbox (existing P6) first; Apprise for email/Slack/Teams (RC29); REST + webhooks; Parquet export; **MCP out** with JSON envelope, read/write flags, `cap_rows`, host guard (RC44). Footer: "research, not investment advice".

### 3.6.1 Bull/bear review (two agents argue, a judge settles)

The bull and the bear argue over the same frozen evidence, and a judge from a different model family turns the argument into a calibrated call. The PM sees both cases side by side, plus where they disagree and what would settle it. TradingAgents uses a similar debate but never measured whether it helps. Here the debate is a typed workflow step that is measured on its own, and it stays on only for products where it beats a single pass.

**When it runs** (a code gate, never the agent's choice):

| Trigger | Why |
|---|---|
| `thesis_impact` insight with severity ≥ high on a held position | Highest cost of being wrong |
| Weekly thesis review, one debate per pillar flagged `weaken` | Disconfirming evidence needs an advocate |
| Deep-dive memo | Replaces the single counter-reading |
| Top call of the morning note | One debate per note, not per item |
| User asks in chat ("argue both sides") | On demand, budgeted |

Routine event alerts get **no** debate. A single pass plus the `risk_reviewer` veto is enough there, and running a debate on every alert would multiply cost by about 5.

**Protocol** (workflow `review.bull_bear`, about 5 LLM calls, capped by the gateway budget):

```mermaid
flowchart LR
  P[("Frozen evidence pack<br/>ev-ids, as_of, positions, thesis")] --> B1["bull: opening case"]
  P --> R1["bear: opening case"]
  B1 --> V1["verify T1-T2<br/>strike uncited or wrong claims"]
  R1 --> V1
  V1 --> B2["bull: rebuttal"]
  V1 --> R2["bear: rebuttal"]
  B2 --> V2["verify T1-T2"]
  R2 --> V2
  V2 --> J["judge, other model family<br/>DebateVerdict"]
  J --> RR["risk_reviewer<br/>one-way veto"]
  RR --> INS[("Insight + debate record")]
  INS --> DL[("decision log<br/>bull, bear, judge p")]
```

1. **Shared, frozen pack.** Both sides get the same `ev-` pack at the same `as_of`. Each side may fetch at most N extra items with read tools. Anything one side fetches is added to the pack for both, so neither side has evidence the other can't see.
2. **Openings in parallel, written blind.** Neither side sees the other's opening, which prevents anchoring. Each returns `Argument[]` with these fields: `{claim, mechanism, ev_ids (min 1), magnitude, horizon_days, confidence}`. Each side must also state the strongest point for the other side.
3. **Verification before rebuttal.** T1–T2 code checks (citations, quotes, numbers, dates) strike unsupported arguments. Struck arguments are shown to the judge as struck, never as evidence.
4. **One rebuttal round.** Each side must answer every surviving opposing argument with `concede`, `rebut(ev_ids)` or `unresolved`. A second round runs only if the first one added new evidence. There are never more than 2 rounds.
5. **The judge scores evidence, not rhetoric.** It uses the `judge_a` role from a different model family. Bull and bear are presented in random order to cancel position bias. It returns:

```python
class DebateVerdict(BaseModel):
    lean: Literal["bull", "bear", "balanced"]
    p: float                         # probability for the forecast direction
    surviving_args: list[ArgScore]   # per argument: weight, evidence strength
    conceded: list[str]              # points one side gave up
    cruxes: list[Crux]               # the 1-3 facts the outcome hinges on
    falsifiers: dict[Side, str]      # what would prove each side wrong
    swing_factor: str                # the load-bearing assumption
    abstain: bool                    # evidence too thin to lean either way
```

6. **Mapping into the `Insight`:**
   - `p` and `lean` feed `forecast`.
   - The top crux becomes `swing_factor`.
   - The losing side's falsifier becomes `falsifier`.
   - Each crux is saved as a **watch condition**, so the harness alerts when the fact that would settle the debate arrives.
   - The `risk_reviewer` can still only downgrade the result.

**What the PM sees:** sections headed "Bull case", "Bear case", "Where they disagree" (the cruxes), "What would settle it" (the watch conditions) and "Our lean" (`p`, plus the conceded points). Every line cites `ev-` IDs.

**Guards against the usual failure modes:**

| Failure mode | Guard |
|---|---|
| Sycophantic convergence (both sides agree) | The bear must give at least one cited argument, or a typed `NO_CREDIBLE_BEAR_CASE` with evidence. That outcome is itself logged as a signal |
| Rhetoric beats evidence | Uncited or wrong claims are struck by code before the judge sees them. The judge scores each argument's `ev_ids` |
| Capability asymmetry | Bull and bear use the same model and prompt template, with only the side swapped |
| Judge bias toward its own family | The judge comes from a different model family. A weekly audit runs the same debates with bull and bear swapped |
| Cost creep | Code-gated triggers, per-debate token cap, response cache, budget `skip_llm` falls back to a single pass and labels it |

**Learning from the debate** (§3.7):
- Settlement scores the bull, the bear and the judge separately (Brier on each side's implied `p`). That shows whether the bear is systematically too gloomy, and which side to trust on which insight type.
- **Disagreement width** (bull `p` − bear `p`) is stored as an uncertainty feature. The check is that wide disagreement predicts a lower hit rate. If it does, it narrows confidence bands and sets alert severity.
- **Ablation built in:** each product starts in **shadow mode**, with the debate running beside the single-pass baseline. A trial row compares them on as-of replay and forward settlement, using Brier, precision, groundedness, rubric score and $ per kept insight. `debate.enabled` per product is flipped by the trial ledger's code verdict, not by preference.


### 3.6.2 Scoring: rules in a decision engine, no trained model

We don't have the labels to train a scoring model: about 10–15 material positives in the gold set. Hand-set weights would be an arbitrary weighted sum. So scoring is **tier rules** run by GoRules ZEN (JDM decision tables, MIT, Python `zen-engine`), and the labels are used only to validate.

| Step | Done by | Output |
|---|---|---|
| Facts | LLM readers and analysts; bull/bear review on high-stakes items | Typed facts and a debate lean. **Never a score** |
| Checks | Code, T1–T2 | Struck claims; abstentions stay missing, never 0 |
| Features | Code | Source authority, corroboration, novelty (embedding distance from the last 90 days), exposure hit (holding / theme / none) |
| Gates | ZEN `gates.json` | Drop with reason → `suppression_log` |
| Tier | ZEN `materiality.json` | critical / high / medium / low; each row has a one-line rationale |
| Order | Code | Fixed tie-break order: corroboration, then novelty, then recency |
| Route | ZEN `routing.json` | Tier × audience → alert / digest / suppress; caps; downgrade-only risk table |

- **The same inputs always give the same output, with a real explanation.** Rules files are hashed into `score_version`, and the engine's trace (rows fired) is stored as `why_flagged`.
- **Debate output enters as facts**, not as a probability: the judge's lean, the disagreement width and the cruxes are table inputs (for example, a high-tier item with a wide disagreement is held at high and shown as contested). Judge probabilities stay uncalibrated until enough forecasts have settled.
- **Validation:**
  - precision@10 and NDCG@10 on hand labels, against recency, engagement and seed-similarity baselines;
  - tier-vs-proxy Spearman correlation, using mainstream-coverage lead time, event-study |AR| on partners and suppliers, and adoption velocity;
  - a **sensitivity check**: Kendall τ of the top-20 when each rule boundary moves one level.
- **Changes** to rows or cut-offs are trials, and code decides. A fitted model becomes a trial only after enough feedback and settled outcomes exist.
- **Fallback:** the same tables as YAML in about 50 lines of Python.

### 3.7 Learning and eval lab

**Outcome loop (online):**
1. Every forecast is frozen at send time into `decision_log` (hash-chained).
2. **Settlement** job resolves it after `horizon_days` using a volatility-scaled, strictly forward abnormal-return label `S_h = AR_h / σ20,t` against a benchmark, with fixed buckets (RC46). Partial windows stay pending.
3. Metrics per source, insight type, agent and prompt version: Brier, reliability, PM-cost matrix (RC47), hit rate on excess return, rank IC and its t-stat (ai-hedge-fund).
4. **Reweight** with shrinkage: `mult = clamp(1 + 0.25·t, 0.25, 2.0)`, 1.0 below the minimum sample (ai-hedge-fund RC21; daily_stock_analysis ≥30-sample gate). Until a source or type reaches that sample, the multiplier stays 1.0, and the tier rules alone decide. Above it, changes are proposed as trials, never applied silently.
5. Lessons for writers are filtered `resolved_at ≤ as_of` (TradingAgents).

**Eval suite (offline), five levels:**

| Level | What | Method | Gate |
|---|---|---|---|
| L1 Unit | Clock clamps, as-filed facts, citation stripper, drift check, schema caps, lookahead tests | pytest, offline fixtures | Must pass |
| L2 Stage replay | Triage, extract, verify, score on **frozen inputs** over an as-of window after each model's training cutoff | GPT-Researcher replay method, run cards with cutoff-overlap warning (Vibe-Trading) | No regression vs champion beyond CI |
| L3 Agent trajectory | Deep dive / chat / register agent call the right tools in the right order; budget respected | ADK trajectory format, ≥3 runs each (with real cases, unlike ADK's) | Trajectory score ≥ threshold |
| L4 Product quality | Digests, memos, alerts | Atomic rubric judge (contradiction ⇒ 0; Dexter RC38), claim-level groundedness (ODR RC39), pairwise in both orders (GPT-Researcher), precision vs accuracy (paper-qa) | Groundedness ≥ 0.95; rubric ≥ champion |
| L5 Forward test | Live frozen alerts settled against outcomes | Decision log, event study + permutation test (ARCHITECTURE §8.7) | Reported, never tuned on |

**Trial ledger** (RD-Agent shape, code verdict): `trials(id, parent_id, hypothesis, spec, config_hash, metrics, ci, decision, decided_by='code')`. A proposer agent may write hypotheses and observations; promotion is decided by code (CI excludes 0 and beats champion on held-out data); the trial count feeds multiple-testing corrections.

**Probes:** blind mode (names/dates masked, RC23) and source dropout (RC51) measure reliance on memorised knowledge.

### 3.8 Ops and security
- Ops page: source freshness, connector lag, DLQ depth, budget burn by scope, cache hit rate, abstention rate, verifier drop rate. Self-alerts to the `ops` audience (existing watchdog).
- Secrets stay in the connector Fernet store; MCP stdio off by default (existing).
- Agents never get shell or host filesystem backends (deepagents threat model); `StateBackend` / `StoreBackend` only.
- Prompt-injection posture: untrusted text only reaches readers; readers have no tools; their output is schema-capped; quotes are verified against stored text.

---

## 4. Sub-agent roster for fund insights

| Agent | Tier | Model role | Tools | Output |
|---|---|---|---|---|
| `orchestrator` (chat + deep dive) | analyst | orchestrator | `task`, native read tools, discovery | Plan, delegation, final hand-off to writer |
| `filing_reader`, `news_reader`, `page_reader`, `post_reader`, `transcript_reader` | reader | extract (triage for posts) | none | `Facts{claim, quote, entity, date}[]` |
| `exposure_analyst` | analyst | writer | `exposure_path`, KG, features | Which positions/themes an event touches, with direction and weight |
| `fundamentals_analyst` | analyst | writer | edgartools operators, features | Computed KPIs and changes, `ev-` cited |
| `market_analyst` | analyst | triage | `event_window_returns`, `factor_exposure`, prices | Price/vol/factor context (computed) |
| `thesis_analyst` | analyst | writer | `thesis_state`, `search_insights` | Pillar impacts, disconfirming evidence |
| `peer_fund_analyst` (later) | analyst | writer | 13F/N-PORT operators | Crowding, overlap, flows |
| `domain analysts` (packs) | analyst | writer | pack tools | e.g. frontier: talent moves, model releases, compute deals |
| `bull_analyst`, `bear_analyst` | analyst | writer (same model for both) | read tools on the shared pack, ≤N fetches | `Argument[]` openings and rebuttals, `ev-` cited (§3.6.1) |
| `debate_judge` | analyst | judge_a (other family) | none | `DebateVerdict`: lean, p, cruxes, falsifiers |
| `risk_reviewer` | analyst | judge_a | read tools | Downgrade or veto only (one-way table) |
| `alert_writer`, `note_writer`, `memo_writer` | writer | writer | none | Drafts citing `ev-` IDs |
| `grader` | analyst | judge_b | none | Rubric verdict (RubricMiddleware) |
| `register_agent` | operator | writer | KG write tools (HITL on merges) | Entity changes with evidence |
| `calibration_researcher` | analyst | orchestrator | trial ledger read, eval runs | Hypotheses only; code decides |

Bull/bear review (§3.6.1) replaces the earlier single `counter_reading` idea. It is code-gated to high-stakes products, capped at 2 rounds, and kept per product only if its shadow-mode trial beats the single pass. Still no persona agents ("think like Buffett").

---

## 5. End-to-end flows

**A. Event → alert (every 15 min, workflow `fund.events`):**
`sync connectors` → `normalise + available_at` → `dedup/cluster into stories` → `keyword DSL + BM25 pre-filter` (code) → `triage` (LLM step, batched, cached) → `reader extract` (reader agents, schema JSON) → `verify T1–T2` (code) → `features` (code) → `gates + tier` (ZEN rules, §3.6.2) → `route` (ZEN: tier × audience lens, shrink-only caps) → `alert_writer` → `verify T3–T4` → `ledger + send` → `decision_log`.

**B. Morning note (cron 07:00 local, trading days):** `prefetch evidence pack` (top-scored insights since last note, positions, catalysts, prices; Vibe-Trading RC37) → `note_writer` → `T1–T4 + digest lint` → Inbox / email. Empty pack → `NOTHING_MATERIAL` note.

**C. Deep dive (on demand):** brief from KG (lab/issuer, people, exposure, theses) → orchestrator fans out ≤3 analysts in parallel (ODR shape, `Send` so each is checkpointed) → bull/bear review over their findings → memo_writer → grader loop ≤2 → T1–T4 → optional HITL publish.

**D. Settlement and learning (daily after close):** settle due forecasts → update scorecards → reweight (shrinkage) → weekly calibration report (Brier, reliability, PM-cost, $ per kept insight).

**E. Change promotion (CI):** new prompt/model/feature → L1–L4 on frozen sets → trial row → code verdict → promote or reject.

**F. Bull/bear review (on trigger, §3.6.1):** code gate → freeze evidence pack → bull ∥ bear openings → T1–T2 strike → rebuttals → T1–T2 → judge → risk veto → `Insight.debate` + watch conditions from cruxes → decision log (bull, bear, judge p).

---

## 6. Metrics catalogue

| Family | Metric | Definition |
|---|---|---|
| **Product value** | Lead time | `alert_sent_at − first_mainstream_coverage_at` (GDELT/news) |
| | Kept-insight rate | Insights not muted / thumbs-down within 7 days ÷ sent |
| | Acted-on rate | Insights linked to a PM action or thesis update ÷ sent |
| | Coverage | Gold events detected ÷ gold events (recall) |
| **Quality** | Groundedness | Grounded claims ÷ total claims (judge, ODR) |
| | Citation validity | Claims with valid `ev-` IDs ÷ claims (code) |
| | Number fidelity | Numbers within 1% of evidence ÷ numbers (code) |
| | Rubric score | Atomic rubric; contradiction ⇒ 0 |
| | Precision vs accuracy | Correct ÷ answered vs correct ÷ all (refusal rewarded) |
| **Calibration / outcome** | Brier + reliability | On settled forecasts, by type and agent |
| | PM-cost | Asymmetric 5×5 cost matrix (RC47) |
| | Hit rate on excess return; rank IC; IC t-stat | ai-hedge-fund scorecard |
| | Event-study CAR | With permutation test |
| **Debate** | Side Brier | Brier of bull, bear and judge `p` separately, by insight type |
| | Disagreement → error | Hit rate by disagreement-width bucket (wide should mean lower hit rate) |
| | Debate lift | Debate vs single pass on Brier, precision, groundedness, $ per kept insight (trial ledger) |
| | Strike and concede rates | Arguments struck by T1–T2; points conceded in rebuttal |
| **Efficiency** | $ per kept insight | LLM + paid-data spend ÷ kept insights |
| | Cache hit rate, abstention rate, verifier drop rate | Gateway / verifier |
| **Ops** | Source freshness, connector lag, DLQ depth, budget burn | Existing watchdog + gateway |

---

## 7. ather today → v2 delta

| Area | ather today (`feature/frontier`) | v2 | Action |
|---|---|---|---|
| Scheduler, jobs, DLQ | P1/P2 built (`services/scheduler/`, `services/jobs/`) | Same | **Keep** |
| Connectors, MCP registry | P3/P4 built, ~20 types (`services/connectors/`) | + `available_at`, standard models, typed empty/fallback, coverage gaps | **Extend** |
| Inbox | P6 built (`services/notifications.py`) | + Apprise channels, digest/alert cards from `Insight` | **Extend** |
| ML / MLflow | P8 built (`services/ml/`) | Reused for event study, scorecards, trial tracking | **Keep** |
| Orchestration | `agents/supervisor.py`: one ReAct supervisor with delegation tools | Workflow engine for pipelines; orchestrator agent only for chat/deep dive | **Replace (pipelines) / keep (chat)** |
| Sub-agents | `agents/registry.py` + `agents/sub_agents.py` (2.2k lines, browser logic mixed in) | AgentSpec with trust tier, response_format, budget; deepagents `task` | **Refactor**: split browser agent out, add spec fields |
| Middleware | `HandleToolErrors`, `Summarization`, compatibility shim | 11-layer stack (§3.4) | **Extend** |
| LLM access | `utils/models.py` `chat_model()` catalog, OpenRouter switch | LLM gateway: roles, cache, budget, validation, tracing | **New** (`services/llm/`) |
| Prompts / skills | `seed_data/agents/*.md`, `services/skills.py` | Prompt registry with versions + eval gates | **Extend** |
| Guardrails | `services/guardrails.py` output text filter | Verification layer T1–T4 + publish gate | **New** (`services/verify/`) |
| Evidence | none | Evidence store + lineage | **New** |
| Knowledge graph | none (planned register in ARCHITECTURE §4.1) | Fund KG, bitemporal | **New** |
| Memory | `services/memory_manager.py` (extracted memories) | + decision log, as-of lessons, store backend | **Extend** |
| Evals | `services/evals.py` prompt-list runner | Eval lab L1–L5, trial ledger, run cards | **Replace** |
| Scoring | none in ather (frontier design had a planned logistic model) | ZEN tier rules + fixed tie-break, validated by labels and proxies, no training | **New** (`services/insights/rules.py`, `config/rules/*.json`, `zen-engine` pinned) |
| Cost | `token_credits.py`, per-run cost on schedules, connector `budget.py` | Gateway budget ledger (global/workflow/source/agent) | **New** (connector budgets stay) |
| Dependencies | `langchain==1.2.6`, `langgraph==1.0.7` | `langchain>=1.5`, langgraph 1.2.x, `deepagents==0.7.x` pinned, `edgartools~=6.1`, `apprise`, `zen-engine` (pinned) | **Upgrade** (inside the backend container, not the host venv) |

Proposed package layout:

```
backend/services/
  llm/        gateway.py roles.py cache.py budget.py tracing.py
  workflow/   step.py preset.py clock.py fingerprint.py ledgers.py
  evidence/   store.py lineage.py render.py
  kg/         models.py resolve.py queries.py
  features/   store.py operators/ (returns, factors, fundamentals, holdings)
  verify/     citations.py quotes.py numbers.py dates.py judge.py gate.py lint.py
  insights/   schema.py features.py rules.py (ZEN adapter) route.py products/ (alert, note, memo, book, thesis)
  agents_v2/  spec.py tiers.py middleware/ roster/ tools/
  evals/      replay.py rubric.py groundedness.py trajectory.py settle.py scorecard.py trials.py
  files/      data_backend.py (DataBackend for /data/) blobs.py (object storage for raw and task outputs) export_parquet.py
  config/     store.py schemas/ backend.py (ConfigBackend for /packs/) lifecycle.py (propose, test, publish, rollback) import_export.py
  packs/      # seed layout only; live config is in config_objects (ARCHITECTURE_V3.md, Packs as configuration)
    frontier/ (ARCHITECTURE.md domain package)
    funds13f/ (later)
```

---

## 8. Build order (backend first)

| Phase | Deliverable | Depends on | Size |
|---|---|---|---|
| **H1 Foundations** | LLM gateway (roles, cache, budget, validation, tracing); Clock; Step model + YAML presets; run fingerprint | — | M |
| **H2 Evidence + verify** | Evidence store, `Insight` schema, verification T1–T2, publish gate, insight ledger; ZEN rules adapter (gates, materiality, routing) with trace into `why_flagged` | H1 | M |
| **H3 KG + features** | Fund KG (positions, issuers, exposure edges, theses), point-in-time features, edgartools as-filed | H1 | M–L |
| **H4 Agent runtime v2** | Dependency upgrade, AgentSpec + trust tiers, middleware stack, readers/analysts/writers, deepagents `task` | H1, H2 | M |
| **H5 Products** | Event→alert workflow, morning note, deep dive, chat on v2; T3 judge; Apprise; bull/bear review step in shadow mode | H2–H4 | M |
| **H6 Learning + eval lab** | Decision log + settlement, scorecards/reweight, L1–L4 suites in CI, trial ledger, calibration report; debate-vs-single-pass verdict flips `debate.enabled` per product | H2, H5 | M |
| **H7 Packs** | Frontier pack on v2 (ARCHITECTURE §4); peer-fund 13F pack | H5 | L |

Each phase ships with offline fixtures and unit tests; full end-to-end runs only when requested.

---

## 9. Risks and open decisions

| # | Item | Recommendation |
|---|---|---|
| 1 | **deepagents churn** (37 patches in 0.7.x, breaking defaults) and the langchain 1.2 → 1.5 upgrade | Pin exactly; wrap behind `agents_v2/`; if the upgrade breaks ather chat, port only the `task`/offload/HITL ideas onto the current `create_agent` stack |
| 2 | **Alternative runtimes** (Claude Managed Agents, OpenAI Agents SDK, Google ADK, pydantic-ai) | Keep LangGraph as the core (checkpointing, HITL, existing code). Offer an **export** of skills + agent specs to Managed Agents as an interface, not as the runtime |
| 3 | **Debate / persona agents** | **Decided 2026-11-13:** bull/bear review is in (§3.6.1), on high-stakes products only, in shadow mode until its trial beats the single pass. Persona agents stay out |
| 4 | **Look-ahead in LLM knowledge** | Only report outcome metrics on windows after each model's training cutoff; run cards warn on overlap; blind probe |
| 5 | **Budget** | Global cap enforced by the gateway from H1; cache + batches; agents only at judgement points |
| 6 | **Licences** | Copy only MIT/Apache code with NOTICE (TradingAgents date_window, ai-hedge-fund cache/limits, FinRobot drift, paper-qa citations, Trading-R1 evidence store, changedetection gate). GPL/AGPL (TrendRadar, zotero) and Dexter (no LICENSE): ideas only |
| 7 | **Scope of "funds"** | **Decided 2026-11-13:** the fund's own book, universe and theses first (H1–H6). Peer funds (13F / N-PORT) are a later pack in H7, after the frontier pack |
