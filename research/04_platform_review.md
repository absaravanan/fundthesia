# Platform review: explai, ather, asendia_jam, and missing capabilities

Date: 2026-11-11. This file supports [../design/ARCHITECTURE.md](../design/ARCHITECTURE.md).

## explai (company context)
- explai GmbH (Berlin) sells a **Data Advisor**: business questions answered against the customer's own data, with evidence and risk shown. https://explai.com/de/for-business
- It also sells a **Workbench**, where data teams train, test, release and monitor agents, business definitions and a "Wiki Knowledge Graph", and evaluate against a **Golden Set**. https://explai.com/de/for-data-teams
- The Workbench mock-up hints at the stack:
  - Postgres and Redis.
  - Workers for data ingestion, data knowledge, evaluation and project jobs.
  - LLM providers: Bedrock, OpenAI, DeepSeek and Google.
  - Deployment in the cloud or on-premise.
- **Takeaway:** the platform work this case needs (ingestion workers, schedules, connectors, golden-set evals, knowledge graph) is the same work explai's product needs. Build it into ather as generic capabilities, and keep the BIT-specific logic in a separate domain package.

## ather (the harness we build on)
Root: `../../ather`. Python 3.12 with uv, FastAPI, LangChain 1.2 `create_agent` on LangGraph 1.0 (a custom supervisor), Postgres 17 with pgvector, Redis, a React 19 admin UI, and an nginx proxy.

**What we reuse as-is**

| Capability | Where |
|---|---|
| Agents as seeded Markdown (TOML front-matter: tools, runtime kind, background flag) | `backend/seed_data/agents/*.md`, `services/agents.py` |
| Supervisor that delegates to sub-agents (one delegation tool per agent) | `agents/supervisor.py`, `agents/sub_agents.py` |
| Tool registry (`_code_tool_specs`, `_local_tool_resolver_map`) | `services/agents.py` |
| MCP client via `langchain-mcp-adapters` `MultiServerMCPClient`. GitHub and ClickUp are wired in, set by env vars | `agents/tools.py` |
| Skills (Markdown rulebooks loaded into prompts) | `seed_data/skills`, `services/skills.py` |
| Model catalog that routes through OpenRouter, plus per-call token accounting | `utils/models.py`, `llm_token_usage_events` |
| Memory extraction, wiki compiler, pgvector document search | `services/memory_manager.py`, `wiki_compiler.py`, `document_search.py` |
| Eval service (prompt sets run against agents) | `services/evals.py`, `evals*` tables |
| Automations: a prompt sent to an agent on a schedule, with run history and an inbox | `services/automations.py`, `automations`, `automation_runs`, `automation_inbox_items` |
| HITL `interrupt()` and SSE streaming | `endpoints/agents.py`, `services/sse_manager.py` |
| browser-service (wraps browser-use, noVNC, proxies, persistent profiles) | `browser-service/app/*`, `services/browser_session.py` |
| Channels (Slack, Teams, Telegram and others, reply-only) and SMTP email | `services/channel_*.py`, `email_service.py` |
| Domain-service template (pure modules + thin `@tool` wrappers + seeded agents) | `services/rfq/`, `tools/rfq_tools.py` |

**Gaps, verified in the code**
1. **Schedules are coarse.** They allow HOURLY, DAILY, WEEKLY or MONTHLY only, with no cron and no sub-hourly runs (`cruds/db.py:372`, `services/automations.py:98`). An automation can only send a prompt to an agent; it cannot call a Python pipeline.
2. **The job runner is not durable.**
   - `agent_jobs` increments `attempts_count` but never retries. A failed job stays FAILED (`services/agent_jobs.py:143,207`).
   - There is no backoff, no timeout, no dead-letter queue and no concurrency limit.
   - Jobs run inside every uvicorn worker, where they compete with chat traffic.
3. **There are no source connectors** for RSS, arXiv, GitHub REST, Hugging Face, X or YouTube. The MCP servers are fixed in env vars, and agents cannot choose them per schedule.
4. **Delivery is reply-only.** There is no proactive Slack post or digest email.
5. **There are no migrations.** The alembic directory is empty and the schema is created with `create_all`.
6. **Background runs consume user credits** and create conversations, so a system user is needed.
7. The image is heavy: CAD/FEA dependencies pin it to amd64.

## asendia_jam: patterns we reuse
- **Agents orchestrate and explain; deterministic code does the heavy lifting.** Tools write files or rows and return a short JSON summary. `rerun_from` re-runs the steps without an LLM.
- **Connector protocol**:
  - Methods: `capabilities / list_changes(since, cursor) / fetch / map / classify_error`.
  - The shared runtime owns retries, rate limits, raw capture and watermarks.
  - Each source has a YAML capability profile.
  - Every limit is tagged C/O/S/U/A (confirmed / observed / secondary / unverified / assumption).
- **Ingestion rules**:
  - Store the raw payload before parsing.
  - Upsert idempotently on (source, external_id) with a content hash.
  - Use overlapping windows, and advance the watermark only after commit.
  - Send failures to a dead-letter queue, and reconcile nightly.
- **Verifier**: deterministic flags first (a quote must appear verbatim in its source, plus required fields and cross-model disagreement). An LLM then reviews only the flagged items, giving a reason for each.
- **Hot / warm / cold paths**:
  - Hot: alert within minutes.
  - Warm: digest.
  - Cold: backfill and rescoring.
- **Evaluation**:
  - Separate SLOs per component from end-to-end success.
  - **As-of replay** with no peeking at later data.
  - Recall measured stage by stage.
  - Kappa between two raters as the ceiling.
  - Report lift over a baseline.
- **Cost model**: a dependency-free `cost_model.py` with sourced unit prices, workload assumptions, scenarios and a table of cost levers.
- **Document habits**: a 45-second summary up front, an edge-case table (ID / detection / handling / what the user sees), and a competitor benchmark with "changes adopted".
- **Pitfalls**:
  - Price the steady state, not only the backfill.
  - Never guess rate limits; keep them in config and tag them.
  - Treat missing data as unknown, not as a failure.
  - Make no claim without a quote.
  - Run sub-agents' pipeline tools one at a time.

## Missing capabilities: what to use (research, Nov 2026)

| Capability | Choice | Why | Fallback |
|---|---|---|---|
| Durable schedules | **Procrastinate** (Postgres job queue: retries, queueing locks, jobs table as history) + croniter + ather `schedules`/`schedule_runs` | Reuses existing Postgres. Async and FastAPI-native. No new broker. | Hatchet; APScheduler 4 once it is GA (still alpha in Nov 2026) |
| Schedule UX | Modelled on Claude Code **Routines** / Codex **Automations**: cron+tz, a prompt or pipeline target, a tool/MCP allow-list, a catch-up policy, run history, notify-on-findings, run-now, pause, fresh or continue context | Users already think this way | — |
| MCP | `mcp` SDK 2.x (spec 2026-07-28) through ather's existing `langchain-mcp-adapters`; a DB registry of servers with per-agent and per-schedule allow-lists | Generalises the existing GitHub MCP wiring | FastMCP 3 Client; Anthropic MCP connector |
| MCP servers | GitHub official remote (`/readonly`), Hugging Face official (`hf.co/mcp`, paper search), X official XMCP (pay-per-use, agent drill-down only), Playwright MCP | Official and maintained | Community arXiv and Semantic Scholar MCPs |
| Bulk ingestion | **Direct connectors**, not MCP: feedparser RSS, arXiv API/RSS, GitHub REST with ETag, HF API, S2/OpenAlex, X API v2 with `since_id`, Bluesky, YouTube RSS + transcripts | Deterministic and cheap, no tool-schema tokens, replayable | The matching MCP server |
| Pages with no RSS (Anthropic, Meta AI, xAI) | **Crawl4AI** (Apache-2.0): diff the index page, then convert new posts to markdown | €0 and Python-native | trafilatura+httpx; self-hosted Firecrawl |
| Agentic or gated browsing | ather's existing **browser-service (browser-use, MIT)**, opt-in and low volume | Already in the harness | Playwright MCP; Steel; nodriver/Camoufox |
| X budget | About 20 curated accounts, `since_id` deltas, a hard monthly cap (≈ €25) | $0.005 per read is the most expensive source | Bluesky and researchers' own blogs |

Still to verify before committing: the XMCP price and caps on docs.x.com, compatibility of langchain-mcp-adapters with mcp 2.x, and the date of the latest Procrastinate release.
